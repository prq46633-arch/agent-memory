"""Safe fixed HTTP control errors; never serialize exception text or details."""
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from storage_memory.store import MemoryStoreError
from ..http_dto import HTTPDTOError
from ..request_coordinator import CoordinatorError
from ..user_guard import UserGuardError
from .runtime import RuntimeUnavailableError


_BAD_REQUEST = {"invalid_request", "missing_request_fields", "unknown_request_fields", "invalid_user_id",
                "invalid_session_id", "invalid_request_id", "invalid_message", "invalid_strategy",
                "invalid_value", "invalid_field"}
_NOT_FOUND = {"user_not_found", "memory_not_found", "session_not_found", "request_not_found"}
_CONFLICT = {"not_active", "duplicate_memory", "session_ended", "turn_conflict", "request_conflict",
             "request_in_progress", "request_failed", "request_needs_recovery", "stale_attempt",
             "request_state_invalid", "user_busy", "retry_disabled"}
_INTERNAL = {"assistant_message_missing", "invalid_stored_response", "invalid_chat_result",
             "chat_turn_error", "chat_turn_failed"}


def safe_error(error: Exception) -> tuple[int, dict[str, str]]:
    if isinstance(error, RequestValidationError):
        return 400, {"code": "invalid_request", "message": "请求参数不合法。"}
    if isinstance(error, HTTPException):
        if error.status_code == 404:
            return 404, {"code": "not_found", "message": "接口不存在。"}
        if error.status_code == 405:
            return 405, {"code": "method_not_allowed", "message": "请求方法不支持。"}
        return 500, {"code": "internal_error", "message": "服务暂时无法完成请求。"}
    if isinstance(error, (HTTPDTOError, CoordinatorError, UserGuardError, MemoryStoreError,
                          RuntimeUnavailableError)):
        code = error.code
        if isinstance(code, str):
            if code in _BAD_REQUEST:
                return 400, {"code": code, "message": "请求参数不合法。"}
            if code in _NOT_FOUND:
                return 404, {"code": code, "message": "记录不存在。"}
            if code in _CONFLICT:
                return 409, {"code": code, "message": "当前状态不允许执行此请求。"}
            if code == "response_too_large":
                return 413, {"code": code, "message": "响应超过持久化上限。"}
            if code in ("registration_unknown", "service_unavailable"):
                return 503, {"code": code, "message": "状态尚未确认，请勿自动重新生成。"}
            if code in _INTERNAL:
                return 500, {"code": code, "message": "服务暂时无法完成请求。"}
    return 500, {"code": "internal_error", "message": "服务暂时无法完成请求。"}


def install_error_handlers(app):
    async def handler(request, error):
        status, body = safe_error(error)
        return JSONResponse(status_code=status, content=body)
    for error_type in (HTTPDTOError, CoordinatorError, UserGuardError, MemoryStoreError,
                       RuntimeUnavailableError, RequestValidationError, HTTPException, Exception):
        app.add_exception_handler(error_type, handler)
