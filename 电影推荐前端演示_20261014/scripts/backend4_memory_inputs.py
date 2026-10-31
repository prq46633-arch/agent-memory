"""Explicit manual/import writes, separate from chat turns and model previews."""
from copy import deepcopy
import hashlib
import json
import math

from fastapi import APIRouter, Body, Request
from starlette.responses import JSONResponse
from storage_memory.db import transaction
from storage_memory import rules
from strategy_recommendation.adapters.real_extractor import _candidate, ExtractorContractError
from strategy_recommendation.api.routes import _positive_query_id, _runtime
from strategy_recommendation.user_guard import acquire_user_guard

VERSION = 'manual-memory-input-v1'


class MemoryInputError(Exception):
    def __init__(self, code, message, status=400):
        self.code, self.message, self.status = code, message, status


def reject(message, code='invalid_memory_input', status=400):
    raise MemoryInputError(code, message, status)


def text(value, name, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        reject(f'{name} must be non-empty text, up to {limit} characters.')
    return value


def initialize_memory_inputs(conn):
    with transaction(conn):
        conn.execute('''CREATE TABLE IF NOT EXISTS app_memory_input_operations (
            user_id INTEGER NOT NULL REFERENCES users(user_id), request_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL, body TEXT NOT NULL, response TEXT NOT NULL,
            created_at TEXT NOT NULL, PRIMARY KEY(user_id,request_id))''')


def candidate(value, source, config):
    allowed = {'intent','about','layer','type','value','movie_title','movie_year',
               'seen','sentiment','strength','certainty','evidence'}
    if not isinstance(value, dict) or set(value) - allowed:
        reject('Unsupported memory fields.')
    result = {'intent':'assert', 'seen':'unknown', 'strength':'medium', 'certainty':1.0,
              'evidence':source, **deepcopy(value)}
    if result['intent'] != 'assert':
        reject('Only adding or updating asserted memories is supported here.')
    for key in ('value','movie_title','evidence'):
        if result.get(key) is not None:
            text(result[key], key, 10000 if key == 'evidence' else 500)
    certainty = result.get('certainty')
    if type(certainty) not in (int, float) or not math.isfinite(certainty) or not 0 <= certainty <= 1:
        reject('certainty must be a number from 0 to 1.')
    try:
        _candidate(result)
    except ExtractorContractError:
        reject('Check the subject, layer, type, value, attitude and viewing status.')
    problem = rules.check_candidate(result, config)
    if problem:
        reject(problem)
    return result


def session_context(resources, owner, sid, *, needs_open=False):
    if sid is None:
        if needs_open:
            reject('Short-term memories require an open session.', 'memory_input_session_required')
        return
    if type(sid) is not int or sid <= 0:
        reject('session_id must be a positive integer or null.')
    session = resources.store.get_session(owner, sid)
    if needs_open and session['ended_at'] is not None:
        reject('Choose an open session for short-term memories.', 'memory_input_session_required')


def save_memories(resources, owner, body):
    if (not isinstance(body, dict) or set(body) - {'request_id','session_id','source_text','candidates'}
            or not {'request_id','source_text','candidates'} <= set(body)):
        reject('Request fields do not match the memory input protocol.')
    rid = text(body['request_id'], 'request_id', 128)
    source = text(body['source_text'], 'source_text', 10000)
    values = body['candidates']
    if not isinstance(values, list) or not 1 <= len(values) <= 20:
        reject('Select between 1 and 20 memories to save.')
    checked = [candidate(v, source, resources.store.cfg) for v in values]
    sid = body.get('session_id')
    encoded = json.dumps(body, sort_keys=True, separators=(',',':'), ensure_ascii=False, allow_nan=False)
    fingerprint = hashlib.sha256(encoded.encode('utf-8')).hexdigest()
    store, conn = resources.store, resources.store.conn
    with acquire_user_guard(owner), transaction(conn):
        prior = conn.execute('SELECT fingerprint,response FROM app_memory_input_operations '
                             'WHERE user_id=? AND request_id=?', (owner,rid)).fetchone()
        if prior:
            if prior['fingerprint'] != fingerprint:
                reject('This request ID already belongs to different memory content.', 'memory_input_conflict', 409)
            return json.loads(prior['response'])
        session_context(resources, owner, sid, needs_open=any(v['layer']=='short' for v in checked))
        conn.execute('INSERT OR IGNORE INTO users(user_id,created_at) VALUES (?,?)', (owner,store.clock()))
        changes = []
        store._manual_input=True
        try:
            for index, item in enumerate(checked):
                additions = store._apply_one(owner, sid, index, item, source)
                if any(change['op'] == 'rejected' for change in additions):
                    reject('A memory could not be accepted; no entries were saved.')
                changes.extend(additions)
        finally:store._manual_input=False
        ids = list(dict.fromkeys(c['memory_id'] for c in changes if c.get('memory_id') is not None))
        result = {'request_id':rid, 'memories':[store._snapshot(mid) for mid in ids], 'changes':changes}
        conn.execute('INSERT INTO app_memory_input_operations VALUES(?,?,?,?,?,?)',
                     (owner,rid,fingerprint,encoded,json.dumps(result,ensure_ascii=False),store.clock()))
        return result


def extract_preview(runtime, resources, owner, sid, source):
    dependencies = runtime.dependencies
    if dependencies.mode != 'real':
        reject('Text preview requires the real model service. Manual entry is available.',
               'memory_preview_unavailable', 503)
    session_context(resources, owner, sid)
    # Standalone preview has no session; the audited extractor only uses the text.
    # No chat coordinator, turn registration, candidate write or history read runs.
    try:
        settings = dependencies.config.extractor
        loaded = dependencies.load_extractor(settings)
        if loaded.settings != settings:
            raise ValueError()
        result = loaded.call(user_id=owner, session_id=sid, current_message=source, recent_dialogue=None)
        if isinstance(result, dict) and 'seen=yes无证据' in str(result.get('error_message','')):
            from backend4_dialogue import recover_chinese_seen
            from src.memory_extractor.extractor import validate_candidate
            result = recover_chinese_seen(result, source, validate_candidate)
        if (not isinstance(result, dict) or result.get('status') not in ('ok','empty')
                or result.get('source_text') != source or not isinstance(result.get('candidates'), list)
                or len(result['candidates']) > 20):
            raise ValueError()
    except Exception:
        reject('The model could not produce a valid preview. Nothing was saved.', 'memory_preview_failed', 502)
    from backend4_semantics import normalize_extraction
    result = normalize_extraction(result,source)
    checked, warnings = [], []
    for i, value in enumerate(result['candidates']):
        try:
            checked.append(candidate(value, source, resources.store.cfg))
        except MemoryInputError as error:
            warnings.append(f'Candidate {i+1}: {error.message}')
    return {'source_text':source,'candidates':checked,'warnings':warnings}


def install_memory_input_routes(app):
    router = APIRouter(prefix='/api/v1')

    async def error_handler(request, error):
        return JSONResponse({'code':error.code,'message':error.message}, status_code=error.status)
    app.add_exception_handler(MemoryInputError, error_handler)

    @router.get('/memory-input/capabilities')
    def capabilities(request: Request):
        return {'version':VERSION,'manual':True,'preview':_runtime(request).dependencies.mode=='real'}

    def owner(request, uid):
        if request.query_params:
            reject('Query parameters are not supported.')
        return _positive_query_id(uid, 'invalid_user_id')

    @router.post('/users/{uid}/memories')
    def save(request: Request, uid: str, payload: object = Body(...)):
        user = owner(request, uid)
        return _runtime(request).run_sync(lambda r: save_memories(r,user,payload))

    @router.post('/users/{uid}/memories/preview')
    def preview(request: Request, uid: str, payload: object = Body(...)):
        user = owner(request, uid)
        if (not isinstance(payload, dict) or set(payload) - {'text','session_id'} or 'text' not in payload):
            reject('Preview requires text and an optional session_id.')
        source = text(payload['text'], 'text', 10000)
        runtime = _runtime(request)
        return runtime.run_sync(lambda r: extract_preview(runtime,r,user,payload.get('session_id'),source))

    app.include_router(router)
