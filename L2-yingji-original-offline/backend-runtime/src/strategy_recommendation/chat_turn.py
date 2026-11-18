"""Internal three-strategy memory turn orchestration with explicit failure/write states."""

from collections.abc import Mapping
from sqlite3 import IntegrityError, OperationalError
from typing import Any, Literal, Protocol, TypedDict

from storage_memory.store import MemoryStoreError

from .adapters.movies import MovieQuery
from .adapters.storage import StorageAdapter
from .contracts import Strategy
from .filtering import filter_movie_candidates
from .dto import DTOConsistencyError, RecommendationCard, project_recommendation_cards
from .snapshots import SnapshotConsistencyError, build_assistant_snapshot
from .prompt import build_recommendation_prompt
from .strategies import select_all_memories, select_no_memories, select_selective_memories
from .validation import (
    RecommendationValidationError, ValidatedRecommendation, validate_recommendations,
)


class DependencyFailure(Exception):
    """Explicit operational failure of an injected dependency.

    This is module 4's internal boundary, not a claim about member 2/3 SDKs.
    A future adapter may wrap only failures it can reliably identify. Unknown
    exceptions must propagate; neither raw text nor arbitrary codes are exposed.
    """


class MemoryExtractor(Protocol):
    """Current-message extraction; known external failures use DependencyFailure."""
    def extract(self, *, message: str) -> dict[str, object]:
        ...


class RecommendationGenerator(Protocol):
    """Parsed recommendation generation; known failures use DependencyFailure."""
    def generate(self, *, system_prompt: str, user_prompt: str) -> object:
        ...


class ChatTurnError(ValueError):
    """Safe parameter/duplicate rejection; deliberately propagated to caller."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


WriteState = Literal["not_attempted", "confirmed", "unknown"]


class WriteStatus(TypedDict):
    user_message: WriteState
    candidates: WriteState
    assistant_message: WriteState
    memory_usage: WriteState


class FailedStep(TypedDict):
    step: str
    code: str


class ChatTurnResult(TypedDict):
    status: Literal["success", "failed", "partial_success"]
    user_id: int
    session_id: int
    turn_id: int
    strategy: str
    recommendations: list[ValidatedRecommendation]
    recommendation_cards: list[RecommendationCard]
    reply: str | None
    recommendation_status: Literal["not_started", "failed", "generated", "saved"]
    # False means success is not confirmed, never proof that a write rolled back.
    user_message_saved: bool
    assistant_message_saved: bool
    write_status: WriteStatus
    memory_write_result: dict[str, Any] | None
    usage_feedback_status: Literal["skipped", "confirmed", "unknown"]
    failed_steps: list[FailedStep]


# Catch only published storage business errors and SQLite operational/constraint
# failures at storage calls. SQLite ProgrammingError, unknown SDK errors,
# generic built-in exceptions and all control exceptions are not classified here.
_STORAGE_ERRORS = (MemoryStoreError, OperationalError, IntegrityError)
_VALIDATION_CODES = frozenset({
    "invalid_strategy", "invalid_max_recommendations", "invalid_candidates",
    "invalid_memories", "invalid_recommendations", "invalid_movie_id",
    "movie_not_in_candidates", "invalid_reason", "invalid_used_memory_ids",
    "memory_not_provided", "no_memory_violation", "duplicate_movie",
    "duplicate_memory_id", "too_many_recommendations",
})
_STORAGE_CODES = frozenset({
    "invalid_value", "session_not_found", "session_ended", "user_not_found",
    "turn_conflict", "memory_not_found", "invalid_field", "not_active",
    "duplicate_memory",
})


def _positive_integer(value: object, name: str) -> None:
    if type(value) is not int or value <= 0:
        raise ChatTurnError(f"invalid_{name}")


def _failure(result: ChatTurnResult, step: str, code: str) -> ChatTurnResult:
    if (result["recommendation_status"] == "generated"
            or (step == "memory_usage" and result["recommendation_status"] == "saved")):
        result["status"] = "partial_success"
    else:
        result["status"] = "failed"
        if step in ("prompt_build", "recommendation_generate", "recommendation_validate", "reply_build",
                    "recommendation_project", "snapshot_build"):
            result["recommendation_status"] = "failed"
    result["failed_steps"] = [{"step": step, "code": code}]
    return result


def _storage_code(error: Exception) -> str:
    if (isinstance(error, MemoryStoreError) and isinstance(error.code, str)
            and error.code in _STORAGE_CODES):
        return error.code
    return "dependency_error"


def _message_ack(value: object) -> bool:
    return (isinstance(value, dict) and type(value.get("duplicate")) is bool
            and isinstance(value.get("message"), dict))


def chat_turn(
    *,
    user_id: int,
    session_id: int,
    turn_id: int,
    message: str,
    strategy: Strategy | str,
    storage: StorageAdapter,
    movies: MovieQuery,
    extractor: MemoryExtractor,
    recommender: RecommendationGenerator,
    candidate_limit: int = 10,
    candidate_seed: int | None = None,
    max_recommendations: int = 5,
    k: int = 10,
) -> ChatTurnResult:
    """Run an authorized memory-strategy turn without retries or historical messages.

    No never retrieves memories. All uses the provider's entire selected list.
    Selective uses member 1's selected list, with a strict total k including
    negative preferences. All/Selective report validated references only after
    assistant persistence is confirmed.
    No always skips usage feedback. Known feedback failures preserve the saved
    reply and return partial_success with feedback state unknown.

    Caller owns session authorization and serialization of turns. Parameter and
    duplicate errors propagate. Expected business/dependency errors return safe
    results. No whole-turn transaction, rollback or safe replay is promised.
    A write is unknown from invocation until a valid success acknowledgement;
    even an exception after commit leaves it unknown. Saved booleans mean only
    confirmed success. Full memory_write_result is INTERNAL, not an HTTP payload.
    Extractor/generator must independently ensure no hidden history is injected.
    """
    for name, value in (("user_id", user_id), ("session_id", session_id),
                        ("turn_id", turn_id), ("candidate_limit", candidate_limit),
                        ("max_recommendations", max_recommendations)):
        _positive_integer(value, name)
    if not isinstance(message, str) or not message.strip():
        raise ChatTurnError("invalid_message")
    if not isinstance(strategy, (str, Strategy)) or strategy not in (Strategy.NO, Strategy.ALL, Strategy.SELECTIVE):
        raise ChatTurnError("unsupported_strategy")
    selected_strategy = Strategy(strategy)
    if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
        raise ChatTurnError("invalid_k")
    if candidate_seed is not None and type(candidate_seed) is not int:
        raise ChatTurnError("invalid_candidate_seed")

    result: ChatTurnResult = {
        "status": "failed", "user_id": user_id, "session_id": session_id,
        "turn_id": turn_id, "strategy": selected_strategy.value, "recommendations": [],
        "recommendation_cards": [],
        "reply": None, "recommendation_status": "not_started",
        "user_message_saved": False, "assistant_message_saved": False,
        "write_status": {"user_message": "not_attempted", "candidates": "not_attempted",
                         "assistant_message": "not_attempted", "memory_usage": "not_attempted"},
        "memory_write_result": None, "usage_feedback_status": "skipped", "failed_steps": [],
    }
    result["write_status"]["user_message"] = "unknown"
    try:
        user_result = storage.append_message(user_id, session_id, turn_id, "user", message)
    except _STORAGE_ERRORS as error:
        return _failure(result, "user_message_save", _storage_code(error))
    if not _message_ack(user_result):
        return _failure(result, "user_message_save", "invalid_storage_result")
    if user_result["duplicate"]:
        raise ChatTurnError("duplicate_user_message")
    result["write_status"]["user_message"] = "confirmed"
    result["user_message_saved"] = True

    try:
        payload = extractor.extract(message=message)
    except DependencyFailure:
        return _failure(result, "extraction", "dependency_error")
    if not isinstance(payload, dict) or payload.get("status") not in ("ok", "empty"):
        return _failure(result, "extraction", "invalid_extraction_status")
    request = payload.get("current_request")
    if request is None:
        request = {}
    elif not isinstance(request, Mapping):
        return _failure(result, "extraction", "invalid_current_request")

    # Validate current-turn hard bounds before Candidate writes or retrieval.
    constraints = request.get("constraints", {})
    if not isinstance(constraints, Mapping):
        return _failure(result, "extraction", "invalid_current_request")
    year_from = constraints.get("year_from")
    year_to = constraints.get("year_to")
    if any(value is not None and type(value) is not int for value in (year_from, year_to)):
        return _failure(result, "extraction", "invalid_year_constraints")
    if year_from is not None and year_to is not None and year_from > year_to:
        return _failure(result, "extraction", "invalid_year_constraints")

    result["write_status"]["candidates"] = "unknown"
    try:
        write_result = storage.apply_candidates(user_id, session_id, turn_id, payload)
    except _STORAGE_ERRORS as error:
        return _failure(result, "apply_candidates", _storage_code(error))
    if (not isinstance(write_result, dict) or type(write_result.get("duplicate")) is not bool
            or not isinstance(write_result.get("changes"), list)):
        return _failure(result, "apply_candidates", "invalid_storage_result")
    if write_result["duplicate"]:
        raise ChatTurnError("duplicate_candidate_write")
    result["memory_write_result"] = write_result
    result["write_status"]["candidates"] = "confirmed"

    if selected_strategy == Strategy.NO:
        # No retains its separate branch with no storage reads.
        memories = select_no_memories(selected_strategy, message, request)
    elif selected_strategy == Strategy.ALL:
        try:
            memories = select_all_memories(selected_strategy, user_id, session_id, storage)
        except _STORAGE_ERRORS as error:
            return _failure(result, "memory_selection", _storage_code(error))
    else:
        try:
            memories = select_selective_memories(
                selected_strategy, user_id, session_id, request, storage, k=k,
            )
        except _STORAGE_ERRORS as error:
            return _failure(result, "memory_selection", _storage_code(error))
        # The existing strategy's k-contract ValueError propagates explicitly;
        # never truncate or reinterpret a provider's oversized result.
    try:
        raw_candidates = movies.search_movies(
            year_from=year_from, year_to=year_to, limit=candidate_limit, seed=candidate_seed,
        )
    except DependencyFailure:
        return _failure(result, "movie_query", "dependency_error")
    # These two public functions explicitly signal invalid supplied data and
    # JSON serialization failures with TypeError/ValueError. Catch only their
    # calls, not state updates, acknowledgement checks or reply formatting.
    try:
        candidates = filter_movie_candidates(raw_candidates, request)
    except (TypeError, ValueError):
        return _failure(result, "candidate_filter", "dependency_error")
    if candidates:
        try:
            prompt = build_recommendation_prompt(
                selected_strategy, message, request, memories, candidates, max_recommendations,
            )
        except (TypeError, ValueError):
            return _failure(result, "prompt_build", "dependency_error")
        system_prompt = prompt["system_prompt"]
        user_prompt = prompt["user_prompt"]
        try:
            parsed = recommender.generate(system_prompt=system_prompt, user_prompt=user_prompt)
        except DependencyFailure:
            return _failure(result, "recommendation_generate", "dependency_error")
        try:
            recommendations = validate_recommendations(
                parsed, strategy=selected_strategy, candidates=candidates, memories=memories,
                max_recommendations=max_recommendations,
            )
        except RecommendationValidationError as error:
            code = error.code if isinstance(error.code, str) and error.code in _VALIDATION_CODES else "dependency_error"
            return _failure(result, "recommendation_validate", code)
        titles = {movie["movie_id"]: movie["title"] for movie in candidates}
        reply = "\n".join(
            f"{index}. {titles[item['movie_id']]}：{item['reason']}"
            for index, item in enumerate(recommendations, 1)
        ) if recommendations else "本轮未生成合适的推荐。"
    else:
        recommendations = []
        reply = "当前候选中没有符合本轮明确条件的电影。"
    try:
        cards = project_recommendation_cards(recommendations, candidates)
    except DTOConsistencyError:
        return _failure(result, "recommendation_project", "invalid_recommendation_cards")
    try:
        meta = build_assistant_snapshot(selected_strategy, cards)
    except SnapshotConsistencyError:
        return _failure(result, "snapshot_build", "invalid_snapshot")
    result["recommendations"] = recommendations
    result["recommendation_cards"] = cards
    result["reply"] = reply
    result["recommendation_status"] = "generated"

    result["write_status"]["assistant_message"] = "unknown"
    try:
        assistant_result = storage.append_message(user_id, session_id, turn_id, "assistant", reply, meta=meta)
    except _STORAGE_ERRORS as error:
        return _failure(result, "assistant_message_save", _storage_code(error))
    if not _message_ack(assistant_result):
        return _failure(result, "assistant_message_save", "invalid_storage_result")
    if assistant_result["duplicate"]:
        raise ChatTurnError("duplicate_assistant_message")
    result["write_status"]["assistant_message"] = "confirmed"
    result["assistant_message_saved"] = True
    result["recommendation_status"] = "saved"
    if selected_strategy in (Strategy.ALL, Strategy.SELECTIVE):
        used_ids = list(dict.fromkeys(
            memory_id for recommendation in recommendations
            for memory_id in recommendation["used_memory_ids"]
        ))
        if used_ids:
            # No commitment is inferred until the provider acknowledges with
            # None. An exception or invalid return cannot prove rollback.
            result["write_status"]["memory_usage"] = "unknown"
            result["usage_feedback_status"] = "unknown"
            try:
                feedback_result = storage.mark_used(user_id, used_ids)
            except _STORAGE_ERRORS as error:
                return _failure(result, "memory_usage", _storage_code(error))
            if feedback_result is not None:
                return _failure(result, "memory_usage", "invalid_usage_feedback_result")
            result["write_status"]["memory_usage"] = "confirmed"
            result["usage_feedback_status"] = "confirmed"
    result["status"] = "success"
    return result
