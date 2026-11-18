"""Ten-route single-worker FastAPI factory with CORS around the entire ASGI app."""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.types import Receive, Scope, Send

from .config import AppConfig
from .errors import install_error_handlers
from .mock_dependencies import MOCK_DEPENDENCIES, DependencyFactories
from .runtime import AppRuntime, RuntimeUnavailableError
from .dependency_binding import RealDependencyFactories
from .routes import router
from .memory_routes import router as memory_router


class _GlobalCORSFastAPI(FastAPI):
    """Keep FastAPI's public surface while wrapping its complete ASGI call.

    add_middleware would place CORS inside ServerErrorMiddleware, missing its
    unhandled-500 responses. Wrap the bound parent call instead: lifespan and
    websocket scopes pass through, and HTTP headers cover the outer error layer.
    """
    def __init__(self, *, cors_origins: tuple[str, ...], **kwargs):
        super().__init__(**kwargs)
        self._cors_app = CORSMiddleware(
            super().__call__, allow_origins=list(cors_origins),
            allow_credentials=False, allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Content-Type"],
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self._cors_app(scope, receive, send)


def create_app(config: AppConfig, *, movie_module=None,
               dependencies: DependencyFactories | RealDependencyFactories = MOCK_DEPENDENCIES) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.runtime = None
        runtime = AppRuntime(config, movie_module=movie_module, dependencies=dependencies)
        try:
            runtime.start()
            app.state.runtime = runtime
            yield
        finally:
            app.state.runtime = None
            runtime.close()

    app = _GlobalCORSFastAPI(cors_origins=config.cors_origins, lifespan=lifespan,
                             docs_url=None, redoc_url=None, openapi_url=None)
    app.state.runtime = None
    install_error_handlers(app)
    app.include_router(router)
    app.include_router(memory_router)

    @app.get("/api/v1/health")
    def health():
        runtime = app.state.runtime
        if runtime is None or not runtime.ready:
            raise RuntimeUnavailableError()
        return {"status": "ok", "dependency_mode": runtime.dependencies.mode}

    return app
