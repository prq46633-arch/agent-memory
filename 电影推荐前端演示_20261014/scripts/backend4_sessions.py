"""Application-level session visibility; never deletes data or ends sessions."""
from fastapi import APIRouter, Body, Request

from storage_memory.db import transaction
from strategy_recommendation.api.routes import _positive_query_id, _runtime, _body
from strategy_recommendation.http_dto import HTTPDTOError
from strategy_recommendation.user_guard import acquire_user_guard


def initialize_visibility(conn):
    # Separate application metadata keeps the pinned storage schema unchanged.
    with transaction(conn):
        conn.execute("""CREATE TABLE IF NOT EXISTS app_hidden_sessions (
            session_id INTEGER PRIMARY KEY REFERENCES sessions(session_id),
            user_id INTEGER NOT NULL REFERENCES users(user_id),
            hidden_at TEXT NOT NULL
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_app_hidden_sessions_user "
                     "ON app_hidden_sessions(user_id)")


def install_visibility_routes(app):
    # Application routes take precedence without mutating the shared pinned router.
    router = APIRouter(prefix='/api/v1')

    @router.get('/sessions')
    def list_sessions(request: Request, user_id: str | None = None,
                      visibility: str = 'visible'):
        params = request.query_params
        if (set(params) - {'user_id', 'visibility'}
                or any(len(params.getlist(key)) != 1 for key in params)
                or visibility not in ('visible', 'hidden', 'all')):
            raise HTTPDTOError('invalid_request')
        owner = _positive_query_id(user_id, 'invalid_user_id')

        def read(resources):
            sessions = resources.store.list_sessions(owner)
            hidden = {row[0] for row in resources.store.conn.execute(
                'SELECT session_id FROM app_hidden_sessions WHERE user_id=?', (owner,))}
            return {'sessions': [s for s in sessions if visibility == 'all'
                                 or ((s['session_id'] in hidden) == (visibility == 'hidden'))]}
        return _runtime(request).run_sync(read)

    def change(request, sid, payload, hidden):
        if request.query_params:
            raise HTTPDTOError('invalid_request')
        owner = _body(payload, {'user_id'})
        session_id = _positive_query_id(sid, 'invalid_session_id')

        def write(resources):
            with acquire_user_guard(owner), transaction(resources.store.conn):
                resources.store.get_session(owner, session_id)  # Ownership before metadata writes.
                if hidden:
                    resources.store.conn.execute(
                        'INSERT OR IGNORE INTO app_hidden_sessions(session_id,user_id,hidden_at) '
                        'VALUES (?,?,?)', (session_id, owner, resources.store.clock()))
                else:
                    resources.store.conn.execute(
                        'DELETE FROM app_hidden_sessions WHERE session_id=? AND user_id=?',
                        (session_id, owner))
                return {'session_id': session_id, 'hidden': hidden}
        return _runtime(request).run_sync(write)

    @router.post('/sessions/{sid}/hide')
    def hide_session(request: Request, sid: str, payload: object = Body(...)):
        return change(request, sid, payload, True)

    @router.post('/sessions/{sid}/restore')
    def restore_session(request: Request, sid: str, payload: object = Body(...)):
        return change(request, sid, payload, False)

    count = len(app.router.routes)
    app.include_router(router)
    added = app.router.routes[count:]
    del app.router.routes[count:]
    app.router.routes[0:0] = added
