"""Internal No Memory turn orchestration, with explicit injected dependencies."""

from collections.abc import Mapping
from typing import Any, Literal, Protocol, TypedDict

from .adapters.movies import MovieQuery
from .adapters.storage import StorageAdapter
from .contracts import Strategy
from .filtering import filter_movie_candidates
from .prompt import build_recommendation_prompt
from .strategies import select_no_memories
from .validation import ValidatedRecommendation, validate_recommendations


class MemoryExtractor(Protocol):
    def extract(self, *, message: str) -> dict[str, object]:
        ...


class RecommendationGenerator(Protocol):
    def generate(self, *, system_prompt: str, user_prompt: str) -> object:
        ...


class ChatTurnError(ValueError):
    """Fixed safe error code; no prompt or user text is included."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class ChatTurnResult(TypedDict):
    status: Literal["success"]
    user_id: int
    session_id: int
    turn_id: int
    strategy: str
    recommendations: list[ValidatedRecommendation]
    reply: str
    recommendation_status: Literal["saved"]
    user_message_saved: bool
    assistant_message_saved: bool
    memory_write_result: dict[str, Any]
    usage_feedback_status: Literal["skipped"]
    failed_steps: list[str]


def _positive_integer(value: object, name: str) -> None:
    if type(value) is not int or value <= 0:
        raise ChatTurnError(f"invalid_{name}")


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
) -> ChatTurnResult:
    """Run one No Memory turn; failures propagate and are never retried.

    Internal use only: the caller must already authorize the session/user pair.
    No ownership validation, historical reads, whole-turn atomicity or safe
    replay is provided. Earlier writes remain committed if later steps fail.
    Injected extractor/generator must be stateless with respect to user history;
    their internals and current_request provenance cannot be verified here.
    Candidate persistence may perform member 1's internal memory updates, but
    its result is never included in recommendation context.
    """
    for name, value in (("user_id", user_id), ("session_id", session_id),
                        ("turn_id", turn_id), ("candidate_limit", candidate_limit),
                        ("max_recommendations", max_recommendations)):
        _positive_integer(value, name)
    if not isinstance(message, str) or not message.strip():
        raise ChatTurnError("invalid_message")
    if not isinstance(strategy, (str, Strategy)) or strategy != Strategy.NO:
        raise ChatTurnError("unsupported_strategy")
    if candidate_seed is not None and type(candidate_seed) is not int:
        raise ChatTurnError("invalid_candidate_seed")

    user_result = storage.append_message(session_id, turn_id, "user", message)
    if user_result["duplicate"]:
        raise ChatTurnError("duplicate_user_message")

    payload = extractor.extract(message=message)
    if not isinstance(payload, dict) or payload.get("status") not in ("ok", "empty"):
        raise ChatTurnError("invalid_extraction_status")
    request = payload.get("current_request")
    if request is None:
        request = {}
    elif not isinstance(request, Mapping):
        raise ChatTurnError("invalid_current_request")
    # The original complete payload is passed unchanged; member 1 owns its
    # required source_text/candidates validation and per-Candidate rules.
    memory_write_result = storage.apply_candidates(user_id, session_id, turn_id, payload)
    if memory_write_result["duplicate"]:
        raise ChatTurnError("duplicate_candidate_write")

    memories = select_no_memories(strategy, message, request)
    candidates = filter_movie_candidates(
        movies.search_movies(limit=candidate_limit, seed=candidate_seed), request,
    )
    if candidates:
        prompt = build_recommendation_prompt(
            strategy, message, request, memories, candidates, max_recommendations,
        )
        parsed = recommender.generate(
            system_prompt=prompt["system_prompt"], user_prompt=prompt["user_prompt"],
        )
        recommendations = validate_recommendations(
            parsed, strategy=strategy, candidates=candidates, memories=memories,
            max_recommendations=max_recommendations,
        )
        titles = {movie["movie_id"]: movie["title"] for movie in candidates}
        reply = "\n".join(
            f"{index}. {titles[item['movie_id']]}：{item['reason']}"
            for index, item in enumerate(recommendations, 1)
        ) if recommendations else "本轮未生成合适的推荐。"
    else:
        recommendations = []
        reply = "当前候选中没有符合本轮明确条件的电影。"

    assistant_result = storage.append_message(
        session_id, turn_id, "assistant", reply,
        meta={"strategy": Strategy.NO.value, "recommendations": recommendations},
    )
    if assistant_result["duplicate"]:
        # An existing assistant message may have different first-write meta.
        raise ChatTurnError("duplicate_assistant_message")
    return {
        "status": "success", "user_id": user_id, "session_id": session_id,
        "turn_id": turn_id, "strategy": Strategy.NO.value,
        "recommendations": recommendations, "reply": reply,
        "recommendation_status": "saved", "user_message_saved": True,
        "assistant_message_saved": True, "memory_write_result": memory_write_result,
        "usage_feedback_status": "skipped", "failed_steps": [],
    }
