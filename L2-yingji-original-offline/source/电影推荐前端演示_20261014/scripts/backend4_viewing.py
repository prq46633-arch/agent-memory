"""Personal film state and viewing events; independent of decaying memories."""
from datetime import date
from contextlib import closing
import hashlib
import json
import sqlite3

from fastapi import APIRouter, Body, Request
from starlette.responses import JSONResponse
from storage_memory.db import transaction
from strategy_recommendation.api.routes import _runtime
from strategy_recommendation.user_guard import acquire_user_guard

VERSION = 'personal-viewing-v1'


class ViewingError(Exception):
    def __init__(self, code, status=400):
        self.code, self.status = code, status


def initialize_viewing(conn):
    with transaction(conn):
        conn.execute('''CREATE TABLE IF NOT EXISTS app_film_state (
            user_id INTEGER NOT NULL REFERENCES users(user_id), movie_id INTEGER NOT NULL,
            wanted INTEGER NOT NULL DEFAULT 0, sentiment TEXT NOT NULL DEFAULT 'neutral',
            version INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL,
            PRIMARY KEY(user_id,movie_id))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS app_viewings (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(user_id),
            movie_id INTEGER NOT NULL, watched_on TEXT, created_at TEXT NOT NULL,
            voided_at TEXT, source TEXT NOT NULL, source_key TEXT,
            UNIQUE(user_id,source_key))''')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_app_viewings_owner ON app_viewings(user_id,movie_id)')
        conn.execute('''CREATE TABLE IF NOT EXISTS app_viewing_operations (
            user_id INTEGER NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
            response TEXT NOT NULL, before_json TEXT NOT NULL, after_version INTEGER NOT NULL,
            movie_id INTEGER NOT NULL, action TEXT NOT NULL, PRIMARY KEY(user_id,request_id))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS app_viewing_imports (
            user_id INTEGER NOT NULL, memory_id INTEGER NOT NULL, PRIMARY KEY(user_id,memory_id))''')


def positive(value):
    if type(value) is not int or value <= 0:
        raise ViewingError('invalid_viewing_id')
    return value


def owner(value):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ViewingError('invalid_viewing_id') from None
    if str(parsed) != str(value):
        raise ViewingError('invalid_viewing_id')
    return positive(parsed)


def query(request, allowed):
    p = request.query_params
    if set(p) - set(allowed) or any(len(p.getlist(k)) != 1 for k in p):
        raise ViewingError('invalid_viewing_request')


def film(resources, mid):
    movie = resources.movies.get_movie(mid)
    if movie is None:
        raise ViewingError('viewing_movie_not_found', 404)
    return movie


def state(conn, uid, mid):
    row = conn.execute('SELECT * FROM app_film_state WHERE user_id=? AND movie_id=?', (uid, mid)).fetchone()
    return dict(row) if row else dict(user_id=uid, movie_id=mid, wanted=0, sentiment='neutral', version=0, updated_at=None)


def events(conn, uid, mid):
    return [dict(r) for r in conn.execute('SELECT * FROM app_viewings WHERE user_id=? AND movie_id=? ORDER BY event_id DESC', (uid, mid))]


def item(resources, uid, mid):
    row = state(resources.store.conn, uid, mid)
    active = [e for e in events(resources.store.conn, uid, mid) if e['voided_at'] is None]
    return {**film(resources, mid), 'wanted': bool(row['wanted']), 'sentiment': row['sentiment'],
            'version': row['version'], 'updated_at': row['updated_at'], 'watch_count': len(active),
            'viewings': [{k: e[k] for k in ('event_id', 'watched_on', 'created_at', 'source')} for e in active]}


def save(conn, row, now):
    conn.execute('''INSERT INTO app_film_state(user_id,movie_id,wanted,sentiment,version,updated_at)
        VALUES (?,?,?,?,?,?) ON CONFLICT(user_id,movie_id) DO UPDATE SET
        wanted=excluded.wanted,sentiment=excluded.sentiment,version=excluded.version,updated_at=excluded.updated_at''',
        (row['user_id'], row['movie_id'], int(row['wanted']), row['sentiment'], row['version'], now))


def validate_action(body):
    if not isinstance(body, dict) or set(body) - {'request_id','movie_id','action','version','watched_on','sentiment','event_id','target_request_id'}:
        raise ViewingError('invalid_viewing_request')
    if not {'request_id','movie_id','action','version'} <= set(body):
        raise ViewingError('invalid_viewing_request')
    rid = body['request_id']
    if not isinstance(rid, str) or not 1 <= len(rid) <= 128 or not rid.isascii() or any(c.isspace() for c in rid):
        raise ViewingError('invalid_viewing_request')
    positive(body['movie_id'])
    if type(body['version']) is not int or body['version'] < 0:
        raise ViewingError('invalid_viewing_request')
    action = body['action']
    optional = {'want':set(), 'unwant':set(), 'watched':{'watched_on'}, 'rewatch':{'watched_on'},
                'rate':{'sentiment'}, 'void':{'event_id'}, 'date':{'event_id','watched_on'}, 'undo':{'target_request_id'}}
    if not isinstance(action, str) or action not in optional or set(body) - {'request_id','movie_id','action','version'} - optional[action]:
        raise ViewingError('invalid_viewing_request')
    if action == 'rate' and body.get('sentiment') not in ('like','dislike','neutral'):
        raise ViewingError('invalid_viewing_request')
    if action in ('void','date'):
        positive(body.get('event_id'))
    if action == 'undo' and (not isinstance(body.get('target_request_id'), str) or not 1 <= len(body['target_request_id']) <= 128):
        raise ViewingError('invalid_viewing_request')
    value = body.get('watched_on')
    if value is not None:
        if not isinstance(value, str):
            raise ViewingError('invalid_watching_date')
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            raise ViewingError('invalid_watching_date') from None
        # The product uses Beijing calendar dates, independent of host timezone.
        from datetime import datetime, timezone, timedelta
        if parsed.isoformat() != value or parsed > datetime.now(timezone(timedelta(hours=8))).date():
            raise ViewingError('invalid_watching_date')


def change(resources, uid, body):
    validate_action(body)
    mid, action, rid = body['movie_id'], body['action'], body['request_id']
    fingerprint = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',',':')).encode()).hexdigest()
    conn, now = resources.store.conn, resources.store.clock()
    with acquire_user_guard(uid), transaction(conn):
        prior = conn.execute('SELECT * FROM app_viewing_operations WHERE user_id=? AND request_id=?', (uid,rid)).fetchone()
        if prior:
            if prior['fingerprint'] != fingerprint:
                raise ViewingError('viewing_request_conflict', 409)
            return json.loads(prior['response'])
        film(resources, mid)
        row = state(conn, uid, mid)
        if body['version'] != row['version']:
            raise ViewingError('viewing_version_conflict', 409)
        before = {'state':dict(row), 'events':events(conn,uid,mid)}
        conn.execute('INSERT OR IGNORE INTO users(user_id) VALUES (?)', (uid,))
        if action in ('want','unwant'):
            row['wanted'] = int(action == 'want')
        elif action == 'rate':
            row['sentiment'] = body['sentiment']
        elif action in ('watched','rewatch'):
            if action == 'rewatch' or not any(e['voided_at'] is None for e in before['events']):
                conn.execute('INSERT INTO app_viewings(user_id,movie_id,watched_on,created_at,source,source_key) VALUES(?,?,?,?,?,?)',
                             (uid,mid,body.get('watched_on'),now,'manual','request:'+rid))
            row['wanted'] = 0
        elif action in ('void','date'):
            event = next((e for e in before['events'] if e['event_id'] == body['event_id'] and e['voided_at'] is None), None)
            if event is None:
                raise ViewingError('viewing_event_not_found', 404)
            if action == 'void':
                conn.execute('UPDATE app_viewings SET voided_at=? WHERE event_id=? AND user_id=?', (now,event['event_id'],uid))
            else:
                conn.execute('UPDATE app_viewings SET watched_on=? WHERE event_id=? AND user_id=?', (body.get('watched_on'),event['event_id'],uid))
        else:
            target = conn.execute('SELECT * FROM app_viewing_operations WHERE user_id=? AND request_id=? AND movie_id=?',
                                  (uid,body['target_request_id'],mid)).fetchone()
            if target is None or target['action'] == 'undo' or target['after_version'] != row['version']:
                raise ViewingError('viewing_undo_conflict',409)
            snapshot = json.loads(target['before_json'])
            row['wanted'], row['sentiment'] = snapshot['state']['wanted'], snapshot['state']['sentiment']
            conn.execute('UPDATE app_viewings SET voided_at=? WHERE user_id=? AND movie_id=?', (now,uid,mid))
            for e in snapshot['events']:
                conn.execute('UPDATE app_viewings SET voided_at=?,watched_on=? WHERE event_id=? AND user_id=?',
                             (e['voided_at'],e['watched_on'],e['event_id'],uid))
        row['version'] += 1
        save(conn,row,now)
        response = {'request_id':rid, 'item':item(resources,uid,mid)}
        conn.execute('INSERT INTO app_viewing_operations VALUES(?,?,?,?,?,?,?,?)',
                     (uid,rid,fingerprint,json.dumps(response),json.dumps(before),row['version'],mid,action))
        return response


def import_memories(resources, uid):
    """Explicit, one-time adoption of resolved self movie facts; never others' facts."""
    conn, imported, unresolved = resources.store.conn, 0, 0
    with acquire_user_guard(uid), transaction(conn):
        rows = conn.execute("SELECT * FROM memories WHERE user_id=? AND about='self' AND type='movie' AND status='active'",(uid,)).fetchall()
        for memory in rows:
            if conn.execute('SELECT 1 FROM app_viewing_imports WHERE user_id=? AND memory_id=?',(uid,memory['memory_id'])).fetchone():
                continue
            mid = memory['movie_id']
            if mid is None or resources.movies.get_movie(mid) is None:
                unresolved += 1
                continue
            row, now = state(conn,uid,mid), resources.store.clock()
            # Existing manual decisions always take precedence over imported facts.
            if row['version'] == 0:
                row['wanted'] = int(memory['sentiment'] == 'want' and memory['seen'] != 'yes')
                row['sentiment'] = memory['sentiment'] if memory['sentiment'] in ('like','dislike') else 'neutral'
                if memory['seen'] == 'yes':
                    conn.execute('INSERT OR IGNORE INTO app_viewings(user_id,movie_id,created_at,source,source_key) VALUES(?,?,?,?,?)',
                                 (uid,mid,now,'memory','memory:'+str(memory['memory_id'])))
                row['version'] = 1
                save(conn,row,now)
                imported += 1
            conn.execute('INSERT INTO app_viewing_imports VALUES(?,?)',(uid,memory['memory_id']))
    return {'imported':imported, 'unresolved':unresolved}


def recommendation_state(storage, uid):
    """Read self viewing facts and explicit corrections without changing rows."""
    result = dict(seen=set(), disliked=set(), voided_memories={}, corrected_seen={})
    conn = getattr(getattr(storage,'_store',None),'conn',None)
    if conn is None or not conn.execute("SELECT 1 FROM sqlite_master WHERE name='app_film_state'").fetchone():
        return result
    events_by_movie = {}
    for row in conn.execute('SELECT * FROM app_viewings WHERE user_id=?', (uid,)):
        events_by_movie.setdefault(row['movie_id'], []).append(row)
        key = row['source_key'] or ''
        if row['source'] == 'memory' and key.startswith('memory:'):
            memory_id = int(key.split(':', 1)[1])
            if row['voided_at'] is not None:
                result['voided_memories'][memory_id] = row['voided_at']
            else:
                # A direct correction of the source fact also corrects this
                # derived event for filtering, without rewriting viewing data.
                memory = conn.execute('SELECT seen,status FROM memories WHERE user_id=? AND memory_id=?', (uid, memory_id)).fetchone()
                if memory and memory['status'] == 'active' and memory['seen'] == 'no':
                    continue
        if row['voided_at'] is None:
            result['seen'].add(row['movie_id'])
    for row in conn.execute('SELECT * FROM app_film_state WHERE user_id=?', (uid,)):
        mid = row['movie_id']
        if row['sentiment'] == 'dislike':
            result['disliked'].add(mid)
        if mid in events_by_movie and all(e['voided_at'] is not None for e in events_by_movie[mid]):
            result['corrected_seen'][mid] = row['updated_at']
    return result


def recommendation_exclusions(storage, uid):
    """Compatibility reader for personal viewing exclusions."""
    facts = recommendation_state(storage, uid)
    return facts['seen'] | facts['disliked']


def install_viewing_routes(app):
    router = APIRouter(prefix='/api/v1')

    async def error_handler(request,error):
        return JSONResponse(status_code=error.status,content={'code':error.code,'message':error.code})
    app.add_exception_handler(ViewingError,error_handler)

    @router.get('/viewing/capabilities')
    def capabilities():
        return {'version':VERSION, 'actions':['want','unwant','watched','rewatch','rate','void','date','undo']}

    @router.get('/viewing/catalog')
    def catalog(request:Request, q:str='', offset:int=0, limit:int=24):
        query(request,{'q','offset','limit'})
        if len(q)>100 or offset<0 or not 1<=limit<=100:
            raise ViewingError('invalid_viewing_request')
        def read(r):
            # This is the immutable movie catalog, not the user's memory database.
            with closing(sqlite3.connect(r.movies._path.as_uri()+'?mode=ro',uri=True)) as catalog:
                escaped=q.strip().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
                where="WHERE title LIKE ? ESCAPE '\\'"
                pattern='%'+escaped+'%'
                total=catalog.execute('SELECT count(*) FROM movies '+where,(pattern,)).fetchone()[0]
                ids=[x[0] for x in catalog.execute('SELECT movie_id FROM movies '+where+' ORDER BY title,movie_id LIMIT ? OFFSET ?',
                                                  (pattern,limit,offset))]
            return {'movies':r.movies.get_movies_by_ids(ids),'total':total,'offset':offset,'limit':limit}
        return _runtime(request).run_sync(read)

    @router.get('/users/{uid}/viewing')
    def listing(request:Request,uid:str,q:str='',filter:str='all',genre:str='',sort:str='updated',offset:int=0,limit:int=24):
        query(request,{'q','filter','genre','sort','offset','limit'})
        user=owner(uid)
        if filter not in ('all','wanted','watched','rated') or len(q)>100 or len(genre)>60 or sort not in ('updated','title','watched') or offset<0 or not 1<=limit<=100:
            raise ViewingError('invalid_viewing_request')
        def read(r):
            conn=r.store.conn
            rows=conn.execute('SELECT * FROM app_film_state WHERE user_id=? ORDER BY updated_at DESC,movie_id',(user,)).fetchall()
            # Project only existing catalog entries; no invented metadata.
            result=[]
            all_genres=set()
            counts={'wanted':0,'watched':0,'rated':0}
            for row in rows:
                movie=film(r,row['movie_id'])
                all_genres.update(movie['genres'])
                seen=conn.execute('SELECT count(*) FROM app_viewings WHERE user_id=? AND movie_id=? AND voided_at IS NULL',(user,row['movie_id'])).fetchone()[0]
                flags={'wanted':bool(row['wanted']),'watched':seen>0,'rated':row['sentiment']!='neutral'}
                for key in counts:
                    counts[key]+=int(flags[key])
                if ((filter=='all' and any(flags.values()) or filter!='all' and flags[filter])
                        and q.strip().casefold() in movie['title'].casefold()
                        and (not genre or genre.casefold() in [g.casefold() for g in movie['genres']])):
                    result.append((row['movie_id'],movie['title'],seen))
            if sort=='title':result.sort(key=lambda x:(x[1].casefold(),x[0]))
            elif sort=='watched':result.sort(key=lambda x:-x[2])
            return {'items':[item(r,user,mid) for mid,_,_ in result[offset:offset+limit]],'genres':sorted(all_genres),'counts':counts,'total':len(result),'offset':offset,'limit':limit}
        return _runtime(request).run_sync(read)

    @router.get('/users/{uid}/viewing/movies/{mid}')
    def detail(request:Request,uid:str,mid:str):
        query(request,set())
        return _runtime(request).run_sync(lambda r:item(r,owner(uid),owner(mid)))

    @router.post('/users/{uid}/viewing/actions')
    def action(request:Request,uid:str,payload:object=Body(...)):
        query(request,set())
        return _runtime(request).run_sync(lambda r:change(r,owner(uid),payload))

    @router.post('/users/{uid}/viewing/import')
    def adopt(request:Request,uid:str,payload:object=Body(...)):
        query(request,set())
        if payload != {'confirm':True} or type(payload.get('confirm')) is not bool:
            raise ViewingError('invalid_viewing_request')
        return _runtime(request).run_sync(lambda r:import_memories(r,owner(uid)))

    app.include_router(router)
