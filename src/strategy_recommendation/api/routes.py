"""Thin chat, history and session HTTP boundaries; SQLite stays in one sync thread."""
from fastapi import APIRouter, Body, Request

from ..http_dto import HTTPDTOError, validate_chat_request
from ..snapshots import project_history_message
from .runtime import RuntimeUnavailableError

router = APIRouter(prefix="/api/v1")
_HISTORY_UNKNOWN_FIELDS = ("status", "recommendation_status", "usage_feedback_status",
                           "write_status", "failed_steps")


def _runtime(request: Request):
    runtime = request.app.state.runtime
    if runtime is None or not runtime.ready:
        raise RuntimeUnavailableError()
    return runtime


def _positive_query_id(value: str | None, code: str) -> int:
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise HTTPDTOError(code)
    try:
        result = int(value)
    except ValueError:
        raise HTTPDTOError(code) from None
    if result <= 0:
        raise HTTPDTOError(code)
    return result


@router.post("/chat")
def post_chat(request: Request, payload: object = Body(...)) -> dict:
    # Keep raw JSON types: bool/string/float IDs must not be coerced by models.
    validated = validate_chat_request(payload)
    runtime = _runtime(request)
    # Coordinator owns the user guard and response registration. No outer guard,
    # duplicate turn allocation, result reconstruction, retry or background task.
    return runtime.run_sync(lambda resources: resources.coordinator.execute(
        validated, storage=resources.storage, movies=resources.movies,
        extractor=resources.extractor, recommender=resources.recommender))


@router.get("/sessions/{sid}/messages")
def get_history(request: Request, sid: str, user_id: str | None = None,
                last_n: str | None = None) -> dict:
    params = request.query_params
    if (set(params) - {"user_id", "last_n"}
            or any(len(params.getlist(key)) != 1 for key in params)):
        raise HTTPDTOError("invalid_request")
    session_id = _positive_query_id(sid, "invalid_session_id")
    owner_id = _positive_query_id(user_id, "invalid_user_id")
    count = None if last_n is None else _positive_query_id(last_n, "invalid_value")
    runtime = _runtime(request)
    def read(resources):
        # get_messages performs real ownership validation, including ended
        # sessions. It does not reconstruct the request's final execution state.
        messages = resources.storage.get_messages(owner_id, session_id, last_n=count)
        projected = []
        for message in messages:
            item = project_history_message(message)
            item.update({field: None for field in _HISTORY_UNKNOWN_FIELDS})
            projected.append(item)
        return {"messages": projected}
    return runtime.run_sync(read)


# Lifecycle writes share Coordinator's registry, never its outer execution lock.
from starlette.responses import JSONResponse
from storage_memory.store import MemoryStoreError
from ..user_guard import acquire_user_guard


def _body(payload, fields):
    if not isinstance(payload, dict) or set(payload) != fields:
        raise HTTPDTOError("invalid_request")
    if type(payload["user_id"]) is not int or payload["user_id"] <= 0:
        raise HTTPDTOError("invalid_user_id")
    return payload["user_id"]


def _owner_query(request, user_id):
    params = request.query_params
    if set(params) != {"user_id"} or len(params.getlist("user_id")) != 1:
        raise HTTPDTOError("invalid_request")
    return _positive_query_id(user_id, "invalid_user_id")


@router.post("/sessions")
def create_session(request: Request, payload: object = Body(...)):
    owner = _body(payload, {"user_id", "request_id"})
    key = payload["request_id"]
    if not isinstance(key, str) or not key.strip() or len(key) > 128:
        raise HTTPDTOError("invalid_request_id")
    def create(resources):
        with acquire_user_guard(owner):
            try:
                existing = {s["session_id"] for s in resources.store.list_sessions(owner)}
            except MemoryStoreError as error:
                if error.code != "user_not_found":
                    raise
                existing = set()
            sid = resources.store.start_session(owner, key)
            session = resources.store.get_session(owner, sid)
            return JSONResponse(session, status_code=200 if sid in existing else 201)
    return _runtime(request).run_sync(create)


@router.post("/sessions/{sid}/end")
def end_session(request: Request, sid: str, payload: object = Body(...)) -> dict:
    owner = _body(payload, {"user_id"})
    session_id = _positive_query_id(sid, "invalid_session_id")
    def end(resources):
        with acquire_user_guard(owner):
            return {"session_id": session_id,
                    "changes": resources.store.end_session(owner, session_id)}
    return _runtime(request).run_sync(end)


@router.get("/sessions")
def list_sessions(request: Request, user_id: str | None = None) -> dict:
    owner = _owner_query(request, user_id)
    return _runtime(request).run_sync(
        lambda resources: {"sessions": resources.store.list_sessions(owner)})


@router.get("/sessions/{sid}")
def get_session(request: Request, sid: str, user_id: str | None = None) -> dict:
    owner = _owner_query(request, user_id)
    session_id = _positive_query_id(sid, "invalid_session_id")
    return _runtime(request).run_sync(
        lambda resources: resources.store.get_session(owner, session_id))
