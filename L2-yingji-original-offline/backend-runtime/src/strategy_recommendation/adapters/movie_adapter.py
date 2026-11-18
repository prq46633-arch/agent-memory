"""Strict MovieQuery boundary over member 2's immutable, process-global catalog.

Initialize once at startup, before serving requests. Never call the injected
module's configure directly afterwards. Each injected module owns one cache;
this wrapper does not provide multi-path cache isolation or reload support.
"""
from math import isfinite
from pathlib import Path
import sqlite3
from threading import RLock
from typing import Protocol

from ..chat_turn import DependencyFailure
from .movies import MatchResult, Movie


class MovieInputError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class MovieConfigurationError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class MovieContractError(ValueError):
    def __init__(self, code: str = "invalid_movie_result"):
        self.code = code
        super().__init__(code)


class MovieDependencyError(DependencyFailure):
    def __init__(self, code: str = "movie_database_unavailable"):
        self.code = code
        super().__init__(code)


class MovieModule(Protocol):
    def configure(self, db_path: str) -> None: ...
    def match_movie(self, name: str, year_hint: int | None = None) -> dict: ...
    def get_movie(self, movie_id: int) -> dict | None: ...
    def get_movies_by_ids(self, ids: list[int]) -> list: ...
    def search_movies(self, genres=None, exclude_genres=None, year_from=None,
                      year_to=None, limit=10, seed=None) -> list: ...


_STARTUP_LOCK = RLock()
# Strong module references keep identities stable. No removal/recreation race.
_CATALOGS: dict[int, tuple[MovieModule, Path]] = {}


def _absolute_path(value) -> Path:
    if not isinstance(value, (str, Path)) or not Path(value).is_absolute():
        raise MovieConfigurationError("absolute_database_path_required")
    return Path(value).resolve()


def _external(call, *args, **kwargs):
    try:
        return call(*args, **kwargs)
    except (OSError, sqlite3.OperationalError):
        raise MovieDependencyError() from None
    except sqlite3.DatabaseError as error:
        # Corrupt SQLite files raise the base class. ProgrammingError,
        # IntegrityError and other unclassified subclasses are not hidden.
        if type(error) is sqlite3.DatabaseError:
            raise MovieDependencyError() from None
        raise


def initialize_movie_adapter(module: MovieModule, *, db_path: str | Path,
                             memory_db_path: str | Path) -> "MovieAdapter":
    """Configure/preload once, with an explicitly separate memory database.

    Repeating startup with the same resolved catalog is harmless; a different
    catalog for the same injected module is rejected before configure is called.
    Existing files are checked for hard-link aliases as well as resolved paths.
    The catalog is inspected read-only and must stay immutable after startup.
    """
    path, memory_path = _absolute_path(db_path), _absolute_path(memory_db_path)
    if path == memory_path or (path.exists() and memory_path.exists() and path.samefile(memory_path)):
        raise MovieConfigurationError("movie_memory_database_collision")
    with _STARTUP_LOCK:
        entry = _CATALOGS.get(id(module))
        if entry is not None:
            if entry[1] != path:
                raise MovieConfigurationError("movie_database_path_locked")
            return MovieAdapter(module)
        if not path.is_file():
            raise MovieDependencyError()
        def inspect_catalog():
            conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            try:
                columns = {row[1] for row in conn.execute("PRAGMA table_info(movies)")}
                if not {"movie_id", "title", "year", "genres"} <= columns:
                    raise MovieDependencyError("movie_database_schema_invalid")
            finally:
                conn.close()
        _external(inspect_catalog)
        _external(module.configure, str(path))
        # The public empty batch query triggers member 2's real loader without
        # selecting random movies, touching global random state or keeping SQL open.
        if _external(module.get_movies_by_ids, []) != []:
            raise MovieContractError()
        _CATALOGS[id(module)] = (module, path)
        return MovieAdapter(module)


def _positive_id(value):
    if type(value) is not int or value <= 0:
        raise MovieInputError("invalid_movie_id")


def _year(value):
    if value is not None and type(value) is not int:
        raise MovieInputError("invalid_year")


def _genres(value, *, exclude=False):
    if value is None:
        return
    if not isinstance(value, list) or any(not isinstance(g, str) or not g.strip() for g in value):
        raise MovieInputError("invalid_genres")
    if any(("|" in g if exclude else any(not part.strip() for part in g.split("|"))) for g in value):
        raise MovieInputError("invalid_genres")


def _movie(raw) -> Movie:
    if not isinstance(raw, dict) or not {"movie_id", "title", "year", "genres"} <= raw.keys():
        raise MovieContractError()
    if (type(raw["movie_id"]) is not int or raw["movie_id"] <= 0
            or not isinstance(raw["title"], str)
            or (raw["year"] is not None and type(raw["year"]) is not int)
            or not isinstance(raw["genres"], list)
            or not all(isinstance(g, str) for g in raw["genres"])):
        raise MovieContractError()
    return {"movie_id": raw["movie_id"], "title": raw["title"],
            "year": raw["year"], "genres": list(raw["genres"])}


class MovieAdapter:
    """Preserves matching decisions; a year hint is not proof of a known year."""
    def __init__(self, module: MovieModule):
        with _STARTUP_LOCK:
            entry = _CATALOGS.get(id(module))
            if entry is None or entry[0] is not module:
                raise MovieConfigurationError("movie_adapter_not_initialized")
            self._module, self._path = entry
        self._check_path()

    def _check_path(self):
        # Detect unsupported direct reconfiguration of member 2's real module.
        # These optional cache attributes are diagnostic guards, not loader APIs.
        for attr in ("_db_path", "_loaded_path"):
            value = getattr(self._module, attr, None)
            if value is not None and Path(value).resolve() != self._path:
                raise MovieConfigurationError("movie_database_path_changed")

    def _call(self, method, *args, **kwargs):
        self._check_path()
        return _external(getattr(self._module, method), *args, **kwargs)

    def get_movie(self, movie_id: int) -> Movie | None:
        _positive_id(movie_id)
        raw = self._call("get_movie", movie_id)
        if raw is None:
            return None
        movie = _movie(raw)
        if movie["movie_id"] != movie_id:
            raise MovieContractError()
        return movie

    def get_movies_by_ids(self, ids: list[int]) -> list[Movie | None]:
        if not isinstance(ids, list):
            raise MovieInputError("invalid_movie_ids")
        for movie_id in ids:
            _positive_id(movie_id)
        raw = self._call("get_movies_by_ids", list(ids))
        if not isinstance(raw, list) or len(raw) != len(ids):
            raise MovieContractError()
        movies = [None if item is None else _movie(item) for item in raw]
        if any(movie is not None and movie["movie_id"] != movie_id for movie_id, movie in zip(ids, movies)):
            raise MovieContractError()
        return movies

    def search_movies(self, genres: list[str] | None = None,
                      exclude_genres: list[str] | None = None,
                      year_from: int | None = None, year_to: int | None = None,
                      limit: int = 10, seed: int | None = None) -> list[Movie]:
        _genres(genres)
        _genres(exclude_genres, exclude=True)
        _year(year_from)
        _year(year_to)
        if year_from is not None and year_to is not None and year_from > year_to:
            raise MovieInputError("invalid_year_range")
        if type(limit) is not int or limit <= 0:
            raise MovieInputError("invalid_limit")
        if seed is not None and type(seed) is not int:
            raise MovieInputError("invalid_seed")
        raw = self._call("search_movies", genres=None if genres is None else list(genres),
                         exclude_genres=None if exclude_genres is None else list(exclude_genres),
                         year_from=year_from, year_to=year_to, limit=limit, seed=seed)
        if not isinstance(raw, list):
            raise MovieContractError()
        return [_movie(item) for item in raw]

    def match_movie(self, name: str, year_hint: int | None = None) -> MatchResult:
        if not isinstance(name, str) or not name.strip():
            raise MovieInputError("invalid_movie_name")
        _year(year_hint)
        raw = self._call("match_movie", name, year_hint)
        fields = {"match_status", "movie_id", "match_type", "match_score", "candidates"}
        if not isinstance(raw, dict) or not fields <= raw.keys():
            raise MovieContractError()
        state, movie_id, score = raw["match_status"], raw["movie_id"], raw["match_score"]
        if state not in ("matched", "ambiguous", "none"):
            raise MovieContractError()
        if state == "matched":
            if type(movie_id) is not int or movie_id <= 0:
                raise MovieContractError()
        elif movie_id is not None:
            raise MovieContractError()
        if (raw["match_type"] is not None and not isinstance(raw["match_type"], str)) or (
                score is not None and (type(score) not in (int, float) or not isfinite(score))):
            raise MovieContractError()
        if not isinstance(raw["candidates"], list):
            raise MovieContractError()
        return {"match_status": state, "movie_id": movie_id,
                "match_type": raw["match_type"], "match_score": None if score is None else float(score),
                "candidates": [_movie(item) for item in raw["candidates"]]}
