"""Explicit immutable startup configuration; no developer-specific paths."""
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from ..request_coordinator import ExecutionConfig


class AppConfigurationError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class AppConfig:
    memory_db_path: Path
    movie_db_path: Path
    execution: ExecutionConfig
    cors_origins: tuple[str, ...] = ()
    workers: int = 1

    def __post_init__(self):
        for field in ("memory_db_path", "movie_db_path"):
            value = getattr(self, field)
            if not isinstance(value, (str, Path)) or not Path(value).is_absolute():
                raise AppConfigurationError("absolute_database_path_required")
            object.__setattr__(self, field, Path(value).resolve())
        if (self.memory_db_path == self.movie_db_path
                or (self.memory_db_path.exists() and self.movie_db_path.exists()
                    and self.memory_db_path.samefile(self.movie_db_path))):
            raise AppConfigurationError("database_path_collision")
        if type(self.workers) is not int or self.workers != 1:
            raise AppConfigurationError("single_worker_required")
        if type(self.execution) is not ExecutionConfig:
            raise AppConfigurationError("invalid_execution_config")
        if not isinstance(self.cors_origins, tuple):
            raise AppConfigurationError("invalid_cors_origins")
        for origin in self.cors_origins:
            if not isinstance(origin, str):
                raise AppConfigurationError("invalid_cors_origins")
            try:
                url = urlsplit(origin)
                valid = (url.scheme in ("http", "https") and url.hostname and url.port != 0
                         and not url.username and not url.password and not url.path
                         and not url.query and not url.fragment and "*" not in origin
                         and not any(ch.isspace() for ch in origin))
            except ValueError:
                valid = False
            if not valid:
                raise AppConfigurationError("invalid_cors_origins")
