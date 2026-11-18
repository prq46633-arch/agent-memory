"""Structural and reference validation of parsed recommendations; no I/O."""

from typing import TypedDict

from .adapters.movies import Movie
from .contracts import Memory, RelevantMemory, Strategy


class ValidatedRecommendation(TypedDict):
    movie_id: int
    reason: str
    used_memory_ids: list[int]


class RecommendationValidationError(ValueError):
    """Stable code with a fixed message, never including private input data."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def _provided_ids(records: object, field: str, code: str) -> set[int]:
    """Fail closed on malformed authorization IDs; do not validate full records."""
    if not isinstance(records, list):
        raise RecommendationValidationError(code, "Authorization records must be a list.")
    ids: set[int] = set()
    for record in records:
        if not isinstance(record, dict):
            raise RecommendationValidationError(code, "Authorization record must be a dictionary.")
        value = record.get(field)
        if type(value) is not int or value <= 0:
            raise RecommendationValidationError(code, "Authorization ID must be a positive integer.")
        ids.add(value)
    return ids


def validate_recommendations(
    parsed: object,
    *,
    strategy: Strategy | str,
    candidates: list[Movie],
    memories: list[Memory | RelevantMemory],
    max_recommendations: int = 5,
) -> list[ValidatedRecommendation]:
    """Reject the whole result on any invalid entry, preserving valid order.

    Supplied candidates/memories are the caller's authorized current-turn set;
    ownership, session scope, factual support of reasons and rewatch semantics
    cannot be established here. No database, model or movie service is queried.
    Required fields are checked without coercion or repair. Additional input
    fields are not part of the returned three-field recommendation projection.
    """
    if not isinstance(strategy, (str, Strategy)):
        raise RecommendationValidationError("invalid_strategy", "Unknown recommendation strategy.")
    try:
        selected_strategy = Strategy(strategy)
    except ValueError:
        raise RecommendationValidationError("invalid_strategy", "Unknown recommendation strategy.") from None
    if type(max_recommendations) is not int or max_recommendations <= 0:
        raise RecommendationValidationError("invalid_max_recommendations", "Recommendation limit must be a positive integer.")
    movie_ids = _provided_ids(candidates, "movie_id", "invalid_candidates")
    memory_ids = _provided_ids(memories, "memory_id", "invalid_memories")
    if selected_strategy == Strategy.NO and memories:
        raise RecommendationValidationError("no_memory_violation", "No Memory requires empty memories.")
    if not isinstance(parsed, dict) or not isinstance(parsed.get("recommendations"), list):
        raise RecommendationValidationError("invalid_recommendations", "Expected a dictionary with a recommendations list.")
    recommendations = parsed["recommendations"]
    if len(recommendations) > max_recommendations:
        raise RecommendationValidationError("too_many_recommendations", "Recommendation count exceeds the supplied limit.")
    validated: list[ValidatedRecommendation] = []
    seen_movies: set[int] = set()
    for recommendation in recommendations:
        if not isinstance(recommendation, dict):
            raise RecommendationValidationError("invalid_recommendations", "Each recommendation must be a dictionary.")
        movie_id = recommendation.get("movie_id")
        if type(movie_id) is not int or movie_id <= 0:
            raise RecommendationValidationError("invalid_movie_id", "Movie ID must be a positive integer.")
        if movie_id not in movie_ids:
            raise RecommendationValidationError("movie_not_in_candidates", "Movie was not provided in the candidate pool.")
        if movie_id in seen_movies:
            raise RecommendationValidationError("duplicate_movie", "A movie cannot be recommended twice.")
        reason = recommendation.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise RecommendationValidationError("invalid_reason", "Recommendation reason must be nonblank text.")
        used = recommendation.get("used_memory_ids")
        if not isinstance(used, list) or any(type(mid) is not int or mid <= 0 for mid in used):
            raise RecommendationValidationError("invalid_used_memory_ids", "Memory references must be a list of positive integers.")
        if selected_strategy == Strategy.NO and used:
            raise RecommendationValidationError("no_memory_violation", "No Memory cannot reference historical memories.")
        if len(set(used)) != len(used):
            raise RecommendationValidationError("duplicate_memory_id", "A memory reference cannot be repeated within one recommendation.")
        if any(mid not in memory_ids for mid in used):
            raise RecommendationValidationError("memory_not_provided", "Referenced memory was not provided for this turn.")
        seen_movies.add(movie_id)
        validated.append({"movie_id": movie_id, "reason": reason, "used_memory_ids": list(used)})
    return validated