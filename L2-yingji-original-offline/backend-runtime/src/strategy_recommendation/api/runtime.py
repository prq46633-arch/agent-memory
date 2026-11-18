"""Thread-local synchronous SQLite work for chat, session and memory HTTP routes.

Use run_sync (or execution) entirely in the route's one synchronous worker thread.
Never retain resources after the context or return while background writers run.
Shutdown is called after the ASGI server has drained active requests.
"""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
import importlib
import inspect
import sqlite3
from threading import Lock
from typing import Callable

from storage_memory.config import DEFAULT_CONFIG
from storage_memory.db import connect, init_db
from storage_memory.store import MemoryStore
from ..adapters.movie_adapter import (initialize_movie_adapter, MovieConfigurationError,
                                      MovieContractError, MovieDependencyError)
from ..adapters.storage import StorageAdapter
from ..request_coordinator import RequestCoordinator
from .config import AppConfig, AppConfigurationError
from .mock_dependencies import DependencyFactories, MOCK_DEPENDENCIES
from .dependency_binding import RealDependencyFactories, DeferredExtractor, DeferredRecommender
from ..adapters.real_extractor import RequestContext
from ..http_dto import validate_chat_request


class RuntimeUnavailableError(RuntimeError):
    code = "service_unavailable"
    def __init__(self):
        super().__init__(self.code)


class AppStartupError(RuntimeError):
    code = "startup_failed"
    def __init__(self):
        super().__init__(self.code)


@dataclass(frozen=True)
class ExecutionResources:
    store: MemoryStore
    storage: StorageAdapter
    movies: object
    extractor: object
    recommender: object
    coordinator: RequestCoordinator


class AppRuntime:
    def __init__(self, config: AppConfig, *, movie_module=None,
                 dependencies: DependencyFactories | RealDependencyFactories = MOCK_DEPENDENCIES):
        if type(config) is not AppConfig or type(dependencies) not in (DependencyFactories, RealDependencyFactories):
            raise AppConfigurationError("invalid_runtime_configuration")
        if config.execution.dependency_profile != dependencies.profile:
            raise AppConfigurationError("dependency_profile_mismatch")
        self.config, self.dependencies = config, dependencies
        self._module = movie_module
        self._movies = None
        self._ready = False
        self._closed = False
        self._state_lock = Lock()
        self._active = 0

    @property
    def ready(self):
        with self._state_lock:
            return self._ready and not self._closed

    def start(self):
        # Startup happens once, before the runtime is published to app.state.
        if self._closed or self._ready:
            raise AppConfigurationError("invalid_runtime_lifecycle")
        try:
            module = self._module if self._module is not None else importlib.import_module("movie_matcher")
            movies = initialize_movie_adapter(module, db_path=self.config.movie_db_path,
                                              memory_db_path=self.config.memory_db_path)
            # Do not share this startup connection with request threads.
            # connect + init_db allows explicit close even if migration fails.
            conn = connect(str(self.config.memory_db_path))
            try:
                init_db(conn)
            finally:
                conn.close()
        except (MovieConfigurationError, MovieContractError, MovieDependencyError,
                OSError, sqlite3.OperationalError):
            raise AppStartupError() from None
        self._movies = movies
        with self._state_lock:
            self._ready = True

    def close(self):
        with self._state_lock:
            self._ready = False
            self._closed = True
            if self._active:
                raise RuntimeError("runtime_has_active_executions")
            self._movies = None

    @contextmanager
    def execution(self, *, request_context: RequestContext | None = None):
        # No guard here: Coordinator owns its acquisition. Lifecycle and
        # memory write routes explicitly use acquire_user_guard instead.
        with self._state_lock:
            if not self._ready or self._closed:
                raise RuntimeUnavailableError()
            self._active += 1
        conn = None
        try:
            conn = connect(str(self.config.memory_db_path))
            def match_id(name, year):
                match = self._movies.match_movie(name, year)
                return match["movie_id"] if match["match_status"] == "matched" else None
            store = MemoryStore(conn, config=deepcopy(DEFAULT_CONFIG), movie_matcher=match_id)
            if type(self.dependencies) is RealDependencyFactories:
                # Read/lifecycle operations never initialize model dependencies.
                extractor, recommender = ((None, None) if request_context is None
                    else self.dependencies.bind(request_context))
            elif request_context is not None:
                extractor = DeferredExtractor(self.dependencies.extractor)
                recommender = DeferredRecommender(self.dependencies.recommender)
            else:
                # Preserve existing mock run_sync/execution fixture semantics.
                extractor = self.dependencies.extractor()
                recommender = self.dependencies.recommender()
            yield ExecutionResources(store, StorageAdapter(store), self._movies,
                extractor, recommender, RequestCoordinator(store, config=self.config.execution))
        finally:
            try:
                if conn is not None:
                    conn.close()
            finally:
                with self._state_lock:
                    self._active -= 1

    def run_sync(self, operation: Callable, *, request_context: RequestContext | None = None):
        with self.execution(request_context=request_context) as resources:
            result = operation(resources)
            if inspect.isawaitable(result):
                if inspect.iscoroutine(result):
                    result.close()
                raise TypeError("async_operation_not_supported")
            return result

    def run_chat(self, payload: object) -> dict:
        request = validate_chat_request(payload)
        context = RequestContext(request["user_id"], request["session_id"])
        return self.run_sync(lambda resources: resources.coordinator.execute(
            request, storage=resources.storage, movies=resources.movies,
            extractor=resources.extractor, recommender=resources.recommender),
            request_context=context)
