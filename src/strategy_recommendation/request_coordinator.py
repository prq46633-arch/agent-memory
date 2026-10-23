"""Single-process/user-serialized request coordination; no takeover or retries.

All coordinators share a process-local lock registry. Lifecycle and other write
entry points are not covered unless they use this same guard. No multi-worker,
restart recovery, cancellation of background work or write-fencing guarantee.
Dependencies must finish synchronously: never return while child writers run.
"""
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from threading import Lock
from typing import Protocol

from storage_memory.store import MemoryStoreError
from .chat_turn import chat_turn
from .http_dto import HTTPDTOError, project_chat_response, validate_chat_request


class RequestStore(Protocol):
    def begin_turn(self, user_id: int, session_id: int, request_id: str, fingerprint: str) -> dict: ...
    def complete_turn(self, user_id: int, session_id: int, request_id: str, attempt: int, response: dict) -> dict: ...
    def fail_turn(self, user_id: int, session_id: int, request_id: str, attempt: int,
                  error_code: str, retryable: bool = True) -> dict: ...


class CoordinatorError(Exception):
    """Fixed control error, deliberately separate from ChatTurnResult/HTTP codes."""
    def __init__(self, code: str):
        self.code = code
        self.context = {}  # Safe internal coordinates only; not an HTTP payload.
        super().__init__(code)


@dataclass(frozen=True)
class ExecutionConfig:
    candidate_limit: int
    candidate_seed: int | None
    max_recommendations: int
    k: int
    dependency_profile: str

    def __post_init__(self):
        for value in (self.candidate_limit, self.max_recommendations, self.k):
            if type(value) is not int or value <= 0:
                raise CoordinatorError("invalid_execution_config")
        if self.candidate_seed is not None and type(self.candidate_seed) is not int:
            raise CoordinatorError("invalid_execution_config")
        if not isinstance(self.dependency_profile, str) or not self.dependency_profile.strip():
            raise CoordinatorError("invalid_execution_config")

    def values(self):
        return {"candidate_limit": self.candidate_limit, "candidate_seed": self.candidate_seed,
                "max_recommendations": self.max_recommendations, "k": self.k,
                "dependency_profile": self.dependency_profile}


_REGISTRY_GUARD = Lock()
_USER_LOCKS = {}  # Stable lock identities; no removal/recreation race. Grows per user.
_SAFE_STORAGE_CODES = frozenset({"invalid_value", "request_in_progress", "request_needs_recovery",
    "request_failed", "request_conflict", "session_not_found", "session_ended", "stale_attempt",
    "request_not_found", "request_state_invalid", "assistant_message_missing", "response_too_large"})


def _user_lock(user_id):
    with _REGISTRY_GUARD:
        if user_id not in _USER_LOCKS:
            _USER_LOCKS[user_id] = Lock()
        return _USER_LOCKS[user_id]


def fingerprint_chat_request(payload: object, config: ExecutionConfig) -> str:
    request = validate_chat_request(payload)
    if type(config) is not ExecutionConfig:
        raise CoordinatorError("invalid_execution_config")
    data = {"fingerprint_version": 1, **{k: request[k] for k in ("user_id", "session_id", "strategy", "message")},
            "execution": config.values()}
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _token(value):
    return type(value) is int and value > 0


def _safe_error(error, fallback):
    if isinstance(error, MemoryStoreError) and isinstance(error.code, str) and error.code in _SAFE_STORAGE_CODES:
        return error.code
    return fallback


class RequestCoordinator:
    def __init__(self, request_store: RequestStore, *, config: ExecutionConfig, turn_runner=chat_turn):
        if type(config) is not ExecutionConfig:
            raise CoordinatorError("invalid_execution_config")
        self.request_store, self.config, self.turn_runner = request_store, config, turn_runner

    def _fail(self, request, attempt, code):
        # Called only after synchronous execution exited. Never enables retry.
        try:
            ack = self.request_store.fail_turn(request["user_id"], request["session_id"], request["request_id"],
                                               attempt, code, retryable=False)
        except Exception:
            raise CoordinatorError("registration_unknown") from None
        if (not isinstance(ack, dict) or ack.get("status") not in ("failed", "needs_recovery")
                or ack.get("retryable") is not False):
            raise CoordinatorError("registration_unknown")
        return "request_needs_recovery" if ack["status"] == "needs_recovery" else code

    def execute(self, payload: object, *, storage, movies, extractor, recommender) -> dict:
        request = validate_chat_request(payload)
        fingerprint = fingerprint_chat_request(request, self.config)
        lock = _user_lock(request["user_id"])
        if not lock.acquire(blocking=False):
            raise CoordinatorError("user_busy")
        turn = attempt = None
        try:
            try:
                registration = self.request_store.begin_turn(request["user_id"], request["session_id"],
                                                             request["request_id"], fingerprint)
            except Exception as error:
                raise CoordinatorError(_safe_error(error, "registration_unknown")) from None
            if (not isinstance(registration, dict) or not _token(registration.get("turn_id"))
                    or not _token(registration.get("attempt"))):
                raise CoordinatorError("registration_unknown")
            turn, attempt = registration["turn_id"], registration["attempt"]
            state = registration.get("status")
            if state == "completed":
                response = registration.get("response")
                try:
                    if not isinstance(response, dict):
                        raise HTTPDTOError("invalid_result")
                    checked = project_chat_response(request["request_id"], {**response,
                                                       "recommendation_cards": response.get("recommendations")})
                    json.dumps(response, allow_nan=False)
                    if (response != checked or response.get("request_id") != request["request_id"]
                            or response.get("session_id") != request["session_id"] or response.get("turn_id") != turn
                            or response.get("strategy") != request["strategy"]):
                        raise HTTPDTOError("invalid_result")
                except (HTTPDTOError, TypeError, ValueError):
                    raise CoordinatorError("invalid_stored_response") from None
                return deepcopy(response)  # Validate, do not regenerate or enrich persisted response.
            if state == "retry":
                raise CoordinatorError(self._fail(request, attempt, "retry_disabled"))
            if state != "new" or registration.get("response") is not None:
                raise CoordinatorError("registration_unknown")
            options = self.config.values()
            del options["dependency_profile"]
            try:
                result = self.turn_runner(user_id=request["user_id"], session_id=request["session_id"],
                    turn_id=turn, message=request["message"], strategy=request["strategy"],
                    storage=storage, movies=movies, extractor=extractor, recommender=recommender, **options)
            except Exception:
                # Intentional synchronous orchestration boundary, unlike internal
                # chat_turn catches: sanitize programming/dependency errors alike.
                raise CoordinatorError(self._fail(request, attempt, "chat_turn_error")) from None
            try:
                response = project_chat_response(request["request_id"], result)
                if any(result.get(k) != v for k, v in (("user_id", request["user_id"]),
                        ("session_id", request["session_id"]), ("turn_id", turn), ("strategy", request["strategy"]))):
                    raise HTTPDTOError("invalid_result")
            except (HTTPDTOError, AttributeError):
                raise CoordinatorError(self._fail(request, attempt, "invalid_chat_result")) from None
            if (result["status"] not in ("success", "partial_success")
                    or result["write_status"]["assistant_message"] != "confirmed"):
                raise CoordinatorError(self._fail(request, attempt, "chat_turn_failed"))
            try:
                ack = self.request_store.complete_turn(request["user_id"], request["session_id"],
                                                       request["request_id"], attempt, response)
            except Exception as error:
                # May have committed: never overwrite with fail_turn or rerun.
                raise CoordinatorError(_safe_error(error, "registration_unknown")) from None
            if not isinstance(ack, dict) or type(ack.get("duplicate")) is not bool:
                raise CoordinatorError("registration_unknown")
            return response
        except CoordinatorError as error:
            error.context = {"user_id": request["user_id"], "session_id": request["session_id"],
                             "turn_id": turn, "attempt": attempt, "fingerprint": fingerprint}
            raise
        finally:
            lock.release()  # No detached workers or time-based early unlock.
