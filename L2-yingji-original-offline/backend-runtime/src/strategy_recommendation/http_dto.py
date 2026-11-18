"""Pure HTTP-boundary data, without routing, registration or recovery guarantees."""

from typing import Literal, TypedDict, get_args, get_type_hints

from .chat_turn import ChatTurnResult, FailedStep, WriteState, WriteStatus
from .contracts import Strategy
from .dto import DTOConsistencyError, RecommendationCard, collect_used_memory_ids, project_recommendation_cards

# Provisional DTO-only limits, measured in Python Unicode characters; not an
# agreed request-ID format, byte limit or persistence/uniqueness guarantee.
REQUEST_ID_MAX_LENGTH = 128
MESSAGE_MAX_LENGTH = 10000


class HTTPDTOError(ValueError):
    """Fixed safe error codes, never including supplied data."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class ChatRequest(TypedDict):
    user_id: int
    session_id: int
    request_id: str
    strategy: str
    message: str


class ChatResponse(TypedDict):
    request_id: str
    session_id: int
    turn_id: int
    strategy: str
    status: Literal["success", "partial_success", "failed"]
    reply: str | None
    recommendations: list[RecommendationCard]
    used_memory_ids: list[int]
    recommendation_status: Literal["not_started", "failed", "generated", "saved"]
    usage_feedback_status: Literal["skipped", "confirmed", "unknown"]
    write_status: WriteStatus
    failed_steps: list[FailedStep]


_SAFE_STEPS = frozenset({"user_message_save", "extraction", "apply_candidates", "memory_selection",
    "movie_query", "candidate_filter", "prompt_build", "recommendation_generate",
    "recommendation_validate", "recommendation_project", "snapshot_build", "reply_build",
    "assistant_message_save", "memory_usage"})
_SAFE_CODES = frozenset({"dependency_error", "invalid_storage_result", "invalid_extraction_status",
    "invalid_current_request", "invalid_year_constraints", "invalid_recommendation_cards",
    "invalid_snapshot", "invalid_usage_feedback_result", "invalid_value", "session_not_found",
    "session_ended", "user_not_found", "turn_conflict", "memory_not_found", "invalid_field",
    "not_active", "duplicate_memory", "invalid_strategy", "invalid_max_recommendations",
    "invalid_candidates", "invalid_memories", "invalid_recommendations", "invalid_movie_id",
    "movie_not_in_candidates", "invalid_reason", "invalid_used_memory_ids", "memory_not_provided",
    "no_memory_violation", "duplicate_movie", "duplicate_memory_id", "too_many_recommendations"})
_RESULT_TYPES = get_type_hints(ChatTurnResult)


def _id(value, code):
    if type(value) is not int or value <= 0:
        raise HTTPDTOError(code)


def _text(value, maximum, code):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise HTTPDTOError(code)


def _strategy(value):
    if not isinstance(value, str) or value not in ("no", "all", "selective"):
        raise HTTPDTOError("invalid_strategy")
    return Strategy(value).value


def validate_chat_request(payload: object) -> ChatRequest:
    """Reject unknown keys, including turn_id and client execution settings.
    Preserve message and request_id exactly, including nonblank outer spaces.
    """
    required = {"user_id", "session_id", "request_id", "strategy", "message"}
    if not isinstance(payload, dict):
        raise HTTPDTOError("invalid_request")
    if not required.issubset(payload):
        raise HTTPDTOError("missing_request_fields")
    if set(payload) != required:
        raise HTTPDTOError("unknown_request_fields")
    _id(payload["user_id"], "invalid_user_id")
    _id(payload["session_id"], "invalid_session_id")
    _text(payload["request_id"], REQUEST_ID_MAX_LENGTH, "invalid_request_id")
    _text(payload["message"], MESSAGE_MAX_LENGTH, "invalid_message")
    return {"user_id": payload["user_id"], "session_id": payload["session_id"],
            "request_id": payload["request_id"], "strategy": _strategy(payload["strategy"]),
            "message": payload["message"]}


def project_chat_response(request_id: str, result: ChatTurnResult) -> ChatResponse:
    """Whitelist only; never read raw recommendations or memory_write_result.
    No HTTP status mapping or assertion that request_id has been registered.
    """
    _text(request_id, REQUEST_ID_MAX_LENGTH, "invalid_request_id")
    fields = {"session_id", "turn_id", "strategy", "status", "reply", "recommendation_cards",
              "recommendation_status", "usage_feedback_status", "write_status", "failed_steps"}
    if not isinstance(result, dict) or not fields.issubset(result):
        raise HTTPDTOError("invalid_result")
    _id(result["session_id"], "invalid_session_id")
    _id(result["turn_id"], "invalid_turn_id")
    strategy = _strategy(result["strategy"])
    for field in ("status", "recommendation_status", "usage_feedback_status"):
        if not isinstance(result[field], str) or result[field] not in get_args(_RESULT_TYPES[field]):
            raise HTTPDTOError("invalid_result_state")
    if result["reply"] is not None and not isinstance(result["reply"], str):
        raise HTTPDTOError("invalid_reply")
    writes = result["write_status"]
    keys = set(WriteStatus.__annotations__)
    if not isinstance(writes, dict) or set(writes) != keys or any(
            not isinstance(v, str) or v not in get_args(WriteState) for v in writes.values()):
        raise HTTPDTOError("invalid_write_status")
    feedback = {"skipped": "not_attempted", "confirmed": "confirmed", "unknown": "unknown"}
    if feedback[result["usage_feedback_status"]] != writes["memory_usage"]:
        raise HTTPDTOError("inconsistent_result_state")
    steps = result["failed_steps"]
    if not isinstance(steps, list):
        raise HTTPDTOError("invalid_failed_steps")
    safe_steps = []
    for failure in steps:
        if (not isinstance(failure, dict) or not isinstance(failure.get("step"), str)
                or failure["step"] not in _SAFE_STEPS or not isinstance(failure.get("code"), str)
                or failure["code"] not in _SAFE_CODES):
            raise HTTPDTOError("invalid_failed_steps")
        safe_steps.append({"step": failure["step"], "code": failure["code"]})
    cards = result["recommendation_cards"]
    if not isinstance(cards, list):
        raise HTTPDTOError("invalid_recommendation_cards")
    recs, movies = [], []
    for card in cards:
        if not isinstance(card, dict) or set(card) != {"movie_id", "title", "year", "genres", "reason", "used_memory_ids"}:
            raise HTTPDTOError("invalid_recommendation_cards")
        recs.append({k: card[k] for k in ("movie_id", "reason", "used_memory_ids")})
        movies.append({k: card[k] for k in ("movie_id", "title", "year", "genres")})
    try:
        copied = project_recommendation_cards(recs, movies)
        used = collect_used_memory_ids(recs)
    except DTOConsistencyError:
        raise HTTPDTOError("invalid_recommendation_cards") from None
    if strategy == "no" and used:
        raise HTTPDTOError("no_memory_violation")
    status, recommendation = result["status"], result["recommendation_status"]
    if ((status == "success" and (steps or recommendation != "saved" or writes["assistant_message"] != "confirmed"
                                  or result["usage_feedback_status"] == "unknown"))
            or (status != "success" and not steps)
            or (status == "failed" and (copied or recommendation not in ("not_started", "failed")))
            or (status == "partial_success" and recommendation not in ("generated", "saved"))
            or (recommendation == "saved" and writes["assistant_message"] != "confirmed")):
        raise HTTPDTOError("inconsistent_result_state")
    return {"request_id": request_id, "session_id": result["session_id"], "turn_id": result["turn_id"],
            "strategy": strategy, "status": status, "reply": result["reply"], "recommendations": copied,
            "used_memory_ids": used, "recommendation_status": recommendation,
            "usage_feedback_status": result["usage_feedback_status"],
            "write_status": dict(writes), "failed_steps": safe_steps}
