"""Stage traces and read-only ledger lookup. No request takeover or model retry."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import json
import time
import uuid
from functools import wraps

from fastapi import APIRouter, Request
from starlette.responses import JSONResponse
from strategy_recommendation.api.routes import _runtime, _positive_query_id
from strategy_recommendation.http_dto import HTTPDTOError

VERSION = 'request-stages-v1'
ACTIVE = ContextVar('backend4_trace', default=None)
SINK = ContextVar('backend4_trace_sink', default=None)
STAGES = ('registration','user_message','extraction','intent','memory_write','memory_retrieval','recall','selection','validation','reply','assistant_message','memory_usage','receipt')


def observed(name):
    def decorate(function):
        @wraps(function)
        def run(*args,**kwargs):
            with stage(name):
                return function(*args,**kwargs)
        return run
    return decorate


def initialize_traces(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS app_request_traces (
        trace_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, session_id INTEGER NOT NULL,
        request_id TEXT NOT NULL, status TEXT NOT NULL, duration_ms REAL NOT NULL,
        stages TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')))''')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_request_trace ON app_request_traces(user_id,session_id,request_id,created_at)')


@contextmanager
def stage(name):
    trace = ACTIVE.get()
    start = time.perf_counter()
    item = {'stage':name,'status':'running','duration_ms':None,'error_code':None}
    if trace is not None:
        trace.append(item)
    if SINK.get() is not None:
        SINK.get()()
    try:
        yield item
    except BaseException as error:
        item.update(status='failed', error_code=getattr(error,'code',None) if isinstance(getattr(error,'code',None),str) and len(error.code)<80 else type(error).__name__)
        raise
    else:
        if item['status']=='running':
            item['status'] = 'confirmed'
    finally:
        item['duration_ms'] = round((time.perf_counter()-start)*1000,3)
        if SINK.get() is not None:
            SINK.get()()


class TracedProvider:
    def __init__(self, original, kind):
        self.original, self.kind = original, kind

    def __getattr__(self, name):
        original = getattr(self.original,name)
        names = {'begin_turn':'registration','complete_turn':'receipt','fail_turn':'receipt',
                 'apply_candidates':'memory_write','mark_used':'memory_usage','get_messages':'history'}
        if name == 'generate':
            def generate(**kwargs):
                task = json.loads(kwargs['user_prompt']).get('task')
                with stage({'dialogue_intent':'intent','dialogue_reply':'reply'}.get(task,'selection')):
                    return original(**kwargs)
            return generate
        if name == 'append_message':
            def append(*args, **kwargs):
                role = kwargs.get('role',args[3] if len(args)>3 else None)
                with stage('user_message' if role=='user' else 'assistant_message'):
                    return original(*args,**kwargs)
            return append
        if name in names and callable(original):
            def call(*args, **kwargs):
                with stage(names[name]):
                    return original(*args,**kwargs)
            return call
        return original


def execute_traced(resources, request, config, runner):
    from strategy_recommendation.request_coordinator import RequestCoordinator
    trace, started, status = [], time.perf_counter(), 'failed'
    trace_id = uuid.uuid4().hex
    def flush(current='in_progress'):
        try:
            resources.store.conn.execute('''INSERT INTO app_request_traces(trace_id,user_id,session_id,request_id,status,duration_ms,stages)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(trace_id) DO UPDATE SET status=excluded.status,duration_ms=excluded.duration_ms,stages=excluded.stages''',
                (trace_id,request['user_id'],request['session_id'],request['request_id'],current,
                 round((time.perf_counter()-started)*1000,3),json.dumps(trace)))
        except Exception:
            pass
    token = ACTIVE.set(trace)
    sink_token = SINK.set(flush)
    try:
        result = RequestCoordinator(TracedProvider(resources.store,'ledger'), config=config, turn_runner=runner).execute(
            request, storage=TracedProvider(resources.storage,'storage'), movies=resources.movies,
            extractor=resources.extractor, recommender=TracedProvider(resources.recommender,'model'))
        status = result['status']
        for failure in result['failed_steps']:
            trace.append({'stage':failure['step'],'status':'failed','duration_ms':0,'error_code':failure['code']})
        return result
    except Exception as error:
        trace.append({'stage':'orchestration','status':'failed','duration_ms':0,
                      'error_code':getattr(error,'code',type(error).__name__)})
        raise
    finally:
        ACTIVE.reset(token)
        SINK.reset(sink_token)
        # Diagnostics must never change an acknowledged business result. A
        # telemetry failure cannot turn an already committed receipt into 500.
        recorded={s['stage'] for s in trace}
        trace.extend({'stage':name,'status':'skipped','duration_ms':0,'error_code':None} for name in STAGES if name not in recorded)
        flush(status)


def install_trace_routes(app):
    router = APIRouter(prefix='/api/v1')

    @router.get('/users/{uid}/requests/{rid}')
    def request_status(request:Request,uid:str,rid:str,session_id:str=None):
        if set(request.query_params) != {'session_id'} or len(request.query_params.getlist('session_id')) != 1 or not 1<=len(rid)<=128:
            raise HTTPDTOError('invalid_request')
        owner = _positive_query_id(uid,'invalid_user_id')
        sid = _positive_query_id(session_id,'invalid_session_id')
        def read(r):
            r.store.get_session(owner,sid)
            row = r.store.conn.execute('SELECT * FROM turn_requests WHERE user_id=? AND session_id=? AND request_id=?',(owner,sid,rid)).fetchone()
            if not row:
                return JSONResponse({'code':'request_not_found','message':'request_not_found'},status_code=404)
            traces = r.store.conn.execute('''SELECT t.* FROM app_request_traces t WHERE user_id=? AND session_id=? AND request_id=?
                ORDER BY (SELECT count(*) FROM json_each(t.stages) WHERE json_extract(value,'$.status')!='skipped') DESC,t.rowid DESC LIMIT 1''',(owner,sid,rid)).fetchone()
            return {'user_id':owner,'session_id':sid,'request_id':rid,'turn_id':row['turn_id'],'status':row['status'],
                'error_code':row['error_code'],'updated_at':row['updated_at'],
                'response':json.loads(row['response']) if row['status']=='completed' and row['response'] else None,
                'stages':json.loads(traces['stages']) if traces else [],'duration_ms':traces['duration_ms'] if traces else None,
                'automatic_retry_allowed':False}
        return _runtime(request).run_sync(read)
    app.include_router(router)
