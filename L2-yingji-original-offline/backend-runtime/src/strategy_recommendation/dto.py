"""Pure public recommendation projections; no storage, service or model calls."""

from typing import TypedDict

from .adapters.movies import Movie
from .validation import ValidatedRecommendation


class RecommendationCard(TypedDict):
    movie_id: int
    title: str
    year: int | None
    genres: list[str]
    reason: str
    used_memory_ids: list[int]


class DTOConsistencyError(ValueError):
    """Safe internal data-contract error; messages never include input contents."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _positive_id(value: object) -> bool:
    return type(value) is int and value > 0


def _check_recommendations(recommendations: list[ValidatedRecommendation]) -> None:
    # TypedDict cannot establish provenance at runtime. Callers must first use
    # validate_recommendations with the authorized candidates and memories.
    # Reject raw LLM envelopes and fields outside the validator's projection.
    if not isinstance(recommendations, list):
        raise DTOConsistencyError("invalid_recommendations")
    seen = set()
    for item in recommendations:
        if not isinstance(item, dict) or set(item) != {"movie_id", "reason", "used_memory_ids"}:
            raise DTOConsistencyError("invalid_recommendation")
        if not _positive_id(item["movie_id"]):
            raise DTOConsistencyError("invalid_movie_id")
        if item["movie_id"] in seen:
            raise DTOConsistencyError("duplicate_recommendation")
        seen.add(item["movie_id"])
        if not isinstance(item["reason"], str) or not item["reason"].strip():
            raise DTOConsistencyError("invalid_reason")
        ids = item["used_memory_ids"]
        if not isinstance(ids, list) or any(not _positive_id(mid) for mid in ids):
            raise DTOConsistencyError("invalid_used_memory_ids")
        if len(set(ids)) != len(ids):
            raise DTOConsistencyError("duplicate_memory_id")


def project_recommendation_cards(
    recommendations: list[ValidatedRecommendation], movies: list[Movie],
) -> list[RecommendationCard]:
    """Join validated results to same-turn movies by ID, preserving result order.

    Reject every duplicate candidate ID, even identical records, rather than
    silently choosing one. Validate required Movie fields as in filtering.
    This does not replace strategy/reference authorization in Validation.
    Returned mutable lists are independent of inputs and sibling cards.
    """
    _check_recommendations(recommendations)
    if not isinstance(movies, list):
        raise DTOConsistencyError("invalid_movies")
    indexed = {}
    for movie in movies:
        if not isinstance(movie, dict) or not all(k in movie for k in ("movie_id", "title", "year", "genres")):
            raise DTOConsistencyError("invalid_movie")
        mid = movie["movie_id"]
        if not _positive_id(mid):
            raise DTOConsistencyError("invalid_movie_id")
        if mid in indexed:
            raise DTOConsistencyError("duplicate_candidate_id")
        if not isinstance(movie["title"], str):
            raise DTOConsistencyError("invalid_title")
        if movie["year"] is not None and type(movie["year"]) is not int:
            raise DTOConsistencyError("invalid_year")
        if not isinstance(movie["genres"], list) or any(not isinstance(g, str) for g in movie["genres"]):
            raise DTOConsistencyError("invalid_genres")
        indexed[mid] = movie
    cards = []
    for item in recommendations:
        if item["movie_id"] not in indexed:
            raise DTOConsistencyError("movie_not_in_candidates")
        movie = indexed[item["movie_id"]]
        cards.append({"movie_id": item["movie_id"], "title": movie["title"],
                      "year": movie["year"], "genres": list(movie["genres"]),
                      "reason": item["reason"], "used_memory_ids": list(item["used_memory_ids"])})
    return cards


def collect_used_memory_ids(recommendations: list[ValidatedRecommendation]) -> list[int]:
    """Stable union of validated references, independent of usage-write success."""
    _check_recommendations(recommendations)
    return list(dict.fromkeys(mid for item in recommendations for mid in item["used_memory_ids"]))
