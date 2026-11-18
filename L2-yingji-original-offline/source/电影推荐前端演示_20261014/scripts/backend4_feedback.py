"""Explicit, reversible recommendation decisions and conservative scoped learning.

Feedback is neither a viewing fact nor an extracted memory. Only completed,
persisted recommendation exposures can be voted on. One current vote per film
and recipient context contributes to the model, irrespective of click count.
"""
from collections import defaultdict
import hashlib
import json
import re

from fastapi import APIRouter, Body, Request
from starlette.responses import JSONResponse
from storage_memory.db import transaction
from storage_memory.models import Message
from strategy_recommendation.api.routes import _runtime, _positive_query_id
from strategy_recommendation.snapshots import parse_assistant_snapshot
from strategy_recommendation.user_guard import acquire_user_guard
from backend4_subjects import SUBJECTS
from backend4_semantics import canonical_genres

VERSION = 'recommendation-feedback-v1'


class FeedbackError(Exception):
    def __init__(self, message, code='invalid_feedback', status=400):
        self.message, self.code, self.status = message, code, status


def reject(message, code='invalid_feedback', status=400):
    raise FeedbackError(message, code, status)


def scope(values):
    if (not isinstance(values, (list, tuple)) or not 1 <= len(values) <= len(SUBJECTS)
            or any(not isinstance(x, str) or x not in SUBJECTS for x in values)
            or len(set(values)) != len(values)):
        reject('Choose the recipients this feedback applies to.')
    return [x for x in SUBJECTS if x in values]


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def initialize_feedback(conn):
    with transaction(conn):
        conn.execute('''CREATE TABLE IF NOT EXISTS app_recommendation_contexts (
            user_id INTEGER NOT NULL, session_id INTEGER NOT NULL, turn_id INTEGER NOT NULL,
            subjects TEXT NOT NULL, strategy TEXT NOT NULL, ranking_snapshot TEXT NOT NULL,
            created_at TEXT NOT NULL, PRIMARY KEY(user_id,session_id,turn_id))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS app_recommendation_feedback (
            user_id INTEGER NOT NULL, context_key TEXT NOT NULL, movie_id INTEGER NOT NULL,
            value TEXT NOT NULL CHECK(value IN ('none','accepted','not_interested')),
            version INTEGER NOT NULL, session_id INTEGER NOT NULL, turn_id INTEGER NOT NULL,
            genres TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY(user_id,context_key,movie_id))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS app_feedback_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            context_key TEXT NOT NULL, movie_id INTEGER NOT NULL, previous_value TEXT NOT NULL,
            value TEXT NOT NULL, session_id INTEGER NOT NULL, turn_id INTEGER NOT NULL,
            request_id TEXT NOT NULL, created_at TEXT NOT NULL)''')
        conn.execute('''CREATE TABLE IF NOT EXISTS app_feedback_operations (
            user_id INTEGER NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
            response TEXT NOT NULL, PRIMARY KEY(user_id,request_id))''')


def available(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name='app_recommendation_feedback'").fetchone() is not None


def remember_context(storage, policy, uid, sid, turn):
    store = getattr(storage, '_store', None)
    if store is None:  # Structural test doubles do not persist a context.
        return
    if not available(store.conn):
        initialize_feedback(store.conn)
    with transaction(store.conn):
        store.conn.execute('''INSERT INTO app_recommendation_contexts VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(user_id,session_id,turn_id) DO UPDATE SET
            subjects=excluded.subjects,strategy=excluded.strategy,
            ranking_snapshot=excluded.ranking_snapshot,created_at=excluded.created_at
            WHERE NOT EXISTS (SELECT 1 FROM messages WHERE session_id=excluded.session_id
                AND turn_id=excluded.turn_id AND role='assistant')''', (uid, sid, turn, encode(scope(policy.subjects)),
            policy.options['strategy'], encode(policy.feedback), store.clock()))


def model(conn, uid, subjects):
    subjects = scope(subjects)
    result = dict(version=VERSION, subjects=subjects, revision=0, count=0,
                  accepted_ids=[], rejected_ids=[], genre_weights={}, genre_counts={})
    if not available(conn):
        return result
    key = encode(subjects)
    result['revision'] = conn.execute('SELECT COALESCE(MAX(event_id),0) FROM app_feedback_events '
                                     'WHERE user_id=? AND context_key=?', (uid, key)).fetchone()[0]
    stats = defaultdict(lambda: [0., 0., 0])
    for row in conn.execute("SELECT * FROM app_recommendation_feedback WHERE user_id=? AND context_key=? AND value!='none'", (uid, key)):
        result['count'] += 1
        result['accepted_ids' if row['value'] == 'accepted' else 'rejected_ids'].append(row['movie_id'])
        genres = canonical_genres(json.loads(row['genres']))
        for genre in genres:
            stats[genre][0 if row['value'] == 'accepted' else 1] += 1 / len(genres)
            stats[genre][2] += 1
    for genre, (positive, negative, count) in stats.items():
        result['genre_counts'][genre] = count
        if count >= 3:
            result['genre_weights'][genre] = round(.6 * (positive - negative) / (positive + negative + 4), 6)
    result['accepted_ids'].sort()
    result['rejected_ids'].sort()
    return result


def adjustment(movie, learned):
    return ((.8 if movie['movie_id'] in learned.get('accepted_ids', []) else 0)
            + sum(learned.get('genre_weights', {}).get(g, 0) for g in canonical_genres(movie['genres'])))


def exposures(store, uid, sid, last_n=200, *, turn=None):
    store.get_session(uid, sid)
    result = []
    messages = (store.get_messages(uid, sid, last_n=last_n) if turn is None else
                [Message.from_row(row).to_dict() for row in store.conn.execute(
                    "SELECT * FROM messages WHERE session_id=? AND turn_id=? AND role='assistant'", (sid, turn))])
    for message in messages:
        if message['role'] != 'assistant':
            continue
        parsed = parse_assistant_snapshot(message['meta'])
        if parsed['snapshot_status'] != 'complete':
            continue
        row = store.conn.execute("SELECT response FROM turn_requests WHERE user_id=? AND session_id=? AND turn_id=? AND status='completed'", (uid, sid, message['turn_id'])).fetchone()
        if not row:
            continue
        receipt = json.loads(row['response'])
        if (receipt.get('recommendations') != parsed['recommendations']
                or receipt.get('session_id') != sid or receipt.get('turn_id') != message['turn_id']
                or receipt.get('write_status', {}).get('assistant_message') != 'confirmed'):
            continue
        context = store.conn.execute('SELECT subjects FROM app_recommendation_contexts WHERE user_id=? AND session_id=? AND turn_id=?', (uid, sid, message['turn_id'])).fetchone()
        subjects = scope(json.loads(context['subjects'])) if context else None
        for card in parsed['recommendations']:
            result.append(dict(turn_id=message['turn_id'], movie_id=card['movie_id'], subjects=subjects, genres=card['genres']))
    return result


def state(conn, uid, subjects, mid):
    row = conn.execute('SELECT value,version,updated_at FROM app_recommendation_feedback WHERE user_id=? AND context_key=? AND movie_id=?', (uid, encode(scope(subjects)), mid)).fetchone()
    return dict(row) if row else dict(value='none', version=0, updated_at=None)


def listing(resources, uid, sid, last_n, legacy_subjects):
    rows = []
    for exposure in exposures(resources.store, uid, sid, last_n):
        subjects = exposure['subjects'] or legacy_subjects
        rows.append({k: v for k, v in exposure.items() if k != 'genres'} | dict(
            legacy=exposure['subjects'] is None, subjects=subjects,
            **state(resources.store.conn, uid, subjects, exposure['movie_id'])))
    return dict(user_id=uid, session_id=sid, version=VERSION, items=rows,
                model=model(resources.store.conn, uid, legacy_subjects))


def change(resources, uid, body):
    required = {'request_id', 'session_id', 'turn_id', 'movie_id', 'action', 'version', 'subjects'}
    if not isinstance(body, dict) or set(body) != required:
        reject('Request fields do not match the feedback protocol.')
    rid = body['request_id']
    if not isinstance(rid, str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', rid):
        reject('Invalid request ID.')
    for key in ('session_id', 'turn_id', 'movie_id', 'version'):
        if type(body[key]) is not int or body[key] < (0 if key == 'version' else 1):
            reject('Invalid feedback identity or version.')
    if body['action'] not in ('accepted', 'not_interested', 'clear'):
        reject('Choose accepted, not_interested or clear.')
    subjects = scope(body['subjects'])
    digest = hashlib.sha256(encode(body).encode()).hexdigest()
    store, conn = resources.store, resources.store.conn
    with acquire_user_guard(uid), transaction(conn):
        previous = conn.execute('SELECT fingerprint,response FROM app_feedback_operations WHERE user_id=? AND request_id=?', (uid, rid)).fetchone()
        if previous:
            if previous['fingerprint'] != digest:
                reject('This request ID belongs to different feedback.', 'feedback_request_conflict', 409)
            return json.loads(previous['response'])
        # Resolve the exact turn directly, even if it is older than the UI window.
        exposed = next((e for e in exposures(store, uid, body['session_id'], turn=body['turn_id'])
                        if e['turn_id'] == body['turn_id'] and e['movie_id'] == body['movie_id']), None)
        if exposed is None or resources.movies.get_movie(body['movie_id']) is None:
            reject('This is not a confirmed recommendation for this session.', 'feedback_exposure_not_found', 404)
        if exposed['subjects'] is not None and exposed['subjects'] != subjects:
            reject('Feedback must use the original recommendation recipients.', 'feedback_scope_conflict', 409)
        current = state(conn, uid, subjects, body['movie_id'])
        if current['version'] != body['version']:
            reject('Feedback changed in another page. Refresh and review before trying again.', 'feedback_version_conflict', 409)
        value = 'none' if body['action'] == 'clear' else body['action']
        # Repeated decisions are acknowledged without creating learning events.
        version, now = current['version'], current['updated_at']
        if value != current['value']:
            version += 1
            now = store.clock()
            conn.execute('''INSERT INTO app_recommendation_feedback VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(user_id,context_key,movie_id) DO UPDATE SET
                value=excluded.value,version=excluded.version,session_id=excluded.session_id,
                turn_id=excluded.turn_id,genres=excluded.genres,updated_at=excluded.updated_at''',
                (uid, encode(subjects), body['movie_id'], value, version, body['session_id'], body['turn_id'], encode(exposed['genres']), now))
            conn.execute('''INSERT INTO app_feedback_events
                (user_id,context_key,movie_id,previous_value,value,session_id,turn_id,request_id,created_at)
                VALUES (?,?,?,?,?,?,?,?,?)''', (uid, encode(subjects), body['movie_id'], current['value'], value,
                body['session_id'], body['turn_id'], rid, now))
        result = dict(request_id=rid, user_id=uid, session_id=body['session_id'], turn_id=body['turn_id'],
                      movie_id=body['movie_id'], subjects=subjects, value=value, version=version,
                      updated_at=now, model=model(conn, uid, subjects))
        conn.execute('INSERT INTO app_feedback_operations VALUES (?,?,?,?)', (uid, rid, digest, encode(result)))
        return result


def install_feedback_routes(app):
    router = APIRouter(prefix='/api/v1')

    async def error_handler(request, error):
        return JSONResponse(dict(code=error.code, message=error.message), status_code=error.status)
    app.add_exception_handler(FeedbackError, error_handler)

    @router.get('/recommendation-feedback/capabilities')
    def capabilities():
        return dict(version=VERSION, minimum_genre_films=3, reversible=True, no_memory_reads_feedback=False)

    @router.get('/users/{uid}/recommendation-feedback')
    def read(request: Request, uid: str):
        params = request.query_params
        if set(params) - {'session_id', 'last_n', 'subjects'} or any(len(params.getlist(k)) != 1 for k in params):
            reject('Invalid feedback query.')
        owner = _positive_query_id(uid, 'invalid_user_id')
        sid = _positive_query_id(params.get('session_id'), 'invalid_session_id')
        count = _positive_query_id(params.get('last_n', '200'), 'invalid_last_n')
        if count > 200:
            reject('Read at most 200 turns at a time.')
        subjects = scope(params.get('subjects', 'self').split(','))
        return _runtime(request).run_sync(lambda r: listing(r, owner, sid, count, subjects))

    @router.post('/users/{uid}/recommendation-feedback')
    def save(request: Request, uid: str, payload: object = Body(...)):
        if request.query_params:
            reject('Query parameters are not supported.')
        owner = _positive_query_id(uid, 'invalid_user_id')
        return _runtime(request).run_sync(lambda r: change(r, owner, payload))

    app.include_router(router)
