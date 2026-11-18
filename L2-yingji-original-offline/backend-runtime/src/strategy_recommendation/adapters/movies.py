"""Module 4's proposed movie boundary; no query or matching implementation.

Movie and method semantics follow round 6A. Match metadata representation is
provisional until member 2 confirms its actual interface. TypedDict describes
static types and does not validate returned payloads at runtime.

All movie_id values use the system-wide movie-library ID supplied by member 2's
movie database. IDs are not LLM-generated, are not original ReDial IDs, and must
not be matched or assigned independently by the recommendation module. Member 2
owns matching; this boundary only describes its query results.
"""

from typing import Literal, Protocol, TypedDict


class Movie(TypedDict):
    movie_id: int
    title: str
    year: int | None
    genres: list[str]


class MatchResult(TypedDict):
    """Only a reliable matched result has a non-null top-level movie_id.

    ambiguous and none require movie_id=None. Provisional representation:
    match_type is nullable text (no invented enum); match_score is nullable
    float with no prescribed range; candidates are Movie records. Member 2
    must confirm these choices. No score threshold or matching rule is set.
    """

    match_status: Literal["matched", "ambiguous", "none"]
    movie_id: int | None
    match_type: str | None
    match_score: float | None
    candidates: list[Movie]


class MovieQuery(Protocol):
    """Member 2 supplies the implementation; all functions are read queries."""

    def match_movie(self, name: str, year_hint: int | None = None) -> MatchResult:
        ...

    def get_movie(self, movie_id: int) -> Movie | None:
        ...

    def get_movies_by_ids(self, ids: list[int]) -> list[Movie | None]:
        """One result per input position, preserving order, missing and duplicates."""
        ...

    def search_movies(
        self,
        genres: list[str] | None = None,
        exclude_genres: list[str] | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        limit: int = 10,
        seed: int | None = None,
    ) -> list[Movie]:
        """Combination-genre encoding remains pending; no parsing rules here."""
        ...