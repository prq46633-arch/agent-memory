"""Deterministic candidate validation and explicit current-turn hard constraints."""

from collections.abc import Mapping

from .adapters.movies import Movie
from .contracts import CurrentRequest


def filter_movie_candidates(
    candidates: list[Movie],
    current_request: CurrentRequest,
) -> list[Movie]:
    """Preserve first ID occurrence and input order, without changing records.

    Only year_from/year_to inside constraints and exclude_genres are used.
    Positive preferences, watching history and other request fields are ignored.
    A duplicate's first occurrence owns the ID even if it fails a constraint.
    IDs must be positive integers excluding bool.
    Year bounds may be absent or None; other values must be integers, not bool.
    """
    if not isinstance(candidates, list):
        raise TypeError("candidates must be a list")
    if not isinstance(current_request, Mapping):
        raise TypeError("current_request must be a Mapping")
    constraints = current_request.get("constraints", {})
    if not isinstance(constraints, Mapping):
        raise TypeError("constraints must be a Mapping")
    for field in ("year_from", "year_to"):
        if constraints.get(field) is not None and type(constraints[field]) is not int:
            raise TypeError(f"{field} must be an integer or None")
    year_from = constraints.get("year_from")
    year_to = constraints.get("year_to")
    if year_from is not None and year_to is not None and year_from > year_to:
        raise ValueError("year_from must not exceed year_to")
    excluded = current_request.get("exclude_genres", [])
    if not isinstance(excluded, list):
        raise TypeError("exclude_genres must be a list of strings")
    for genre in excluded:
        if not isinstance(genre, str):
            raise TypeError("exclude_genres entries must be strings")
        if "|" in genre:
            raise ValueError("combination exclude_genres format requires protocol confirmation")
    excluded_keys = {genre.casefold() for genre in excluded}
    result: list[Movie] = []
    encountered_ids: set[int] = set()
    for movie in candidates:
        if not isinstance(movie, Mapping):
            raise TypeError("each candidate must be a Movie mapping")
        if not all(field in movie for field in ("movie_id", "title", "year", "genres")):
            raise ValueError("candidate is missing a required Movie field")
        if type(movie["movie_id"]) is not int:
            raise TypeError("movie_id must be an integer (not bool)")
        if movie["movie_id"] <= 0:
            raise ValueError("movie_id must be positive")
        if not isinstance(movie["title"], str):
            raise TypeError("title must be a string")
        year = movie["year"]
        if year is not None and type(year) is not int:
            raise TypeError("movie year must be an integer or None")
        if not isinstance(movie["genres"], list) or not all(
            isinstance(genre, str) for genre in movie["genres"]
        ):
            raise TypeError("movie genres must be a list of strings")
        movie_id = movie["movie_id"]
        if movie_id in encountered_ids:
            continue
        encountered_ids.add(movie_id)
        if year_from is not None or year_to is not None:
            if year is None:
                continue
            if year_from is not None and year < year_from:
                continue
            if year_to is not None and year > year_to:
                continue
        if any(genre.casefold() in excluded_keys for genre in movie["genres"]):
            continue
        result.append(movie)
    return result