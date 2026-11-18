"""Socket-free ASGI test driver, derived from the 14B-3C-5 temporary runner.

Only finite, immediately completing ASGI operations are supported. Synchronous
endpoints run in the calling test thread, NOT the production AnyIO thread pool.
This is not a server, TCP/disconnect/cancellation or event-loop scheduling test.
"""
from contextlib import contextmanager, ExitStack
import types
from unittest.mock import patch

import httpx


class UnsupportedASGISuspension(AssertionError):
    """Never suppress an unsupported scheduling operation as an HTTP 500."""


def finish(coroutine):
    """Reject a real suspension instead of simulating an event loop."""
    try:
        yielded = coroutine.send(None)
    except StopIteration as done:
        return done.value
    coroutine.close()
    raise UnsupportedASGISuspension("ASGI operation suspended: " + type(yielded).__name__)


@contextmanager
def direct_asgi_scheduling():
    """Test-only scheduling substitution; no endpoint/business code changes."""
    import fastapi.routing
    import fastapi.dependencies.utils
    import starlette.routing
    import starlette.concurrency
    import starlette.testclient
    import fastapi.testclient

    async def inline(function, /, *args, **kwargs):
        return function(*args, **kwargs)

    with ExitStack() as stack:
        for module in (fastapi.routing, fastapi.dependencies.utils,
                       starlette.routing, starlette.concurrency):
            if hasattr(module, "run_in_threadpool"):
                stack.enter_context(patch.object(module, "run_in_threadpool", inline))
        for module in (starlette.testclient, fastapi.testclient):
            stack.enter_context(patch.object(module, "TestClient", DirectASGIClient))
        yield


class DirectASGIClient:
    """Minimal TestClient-compatible facade for the repository's finite routes."""

    def __init__(self, app, raise_server_exceptions=True, base_url="http://testserver"):
        self.app = app
        self.raise_server_exceptions = raise_server_exceptions
        self.base_url = base_url
        self.life = None
        self.state = {}

    def __enter__(self):
        if self.life is not None:
            raise AssertionError("lifespan already entered")

        @types.coroutine
        def incoming():
            event = yield "lifespan-receive"
            return event

        async def receive():
            return await incoming()

        self.life_messages = []

        async def send(message):
            self.life_messages.append(dict(message))

        self.life = self.app(
            {"type": "lifespan", "asgi": {"version": "3.0", "spec_version": "2.0"},
             "state": self.state}, receive, send)
        try:
            if self.life.send(None) != "lifespan-receive":
                raise AssertionError("invalid lifespan receive")
            if self.life.send({"type": "lifespan.startup"}) != "lifespan-receive":
                raise AssertionError("invalid startup suspension")
            if self.life_messages[-1]["type"] != "lifespan.startup.complete":
                raise AssertionError("lifespan startup failed")
        except BaseException:
            self.life.close()
            self.life = None
            raise
        return self

    def __exit__(self, *exception):
        if self.life is None:
            return
        coroutine, self.life = self.life, None
        try:
            try:
                coroutine.send({"type": "lifespan.shutdown"})
            except StopIteration:
                pass
            else:
                raise AssertionError("lifespan did not finish")
            if self.life_messages[-1]["type"] != "lifespan.shutdown.complete":
                raise AssertionError("lifespan shutdown failed")
        finally:
            coroutine.close()

    def close(self):
        self.__exit__(None, None, None)

    def request(self, method, url, **kwargs):
        request = httpx.Request(
            method, self.base_url + url if url.startswith("/") else url, **kwargs)
        messages = []
        read = False

        async def receive():
            nonlocal read
            if read:
                return {"type": "http.disconnect"}
            read = True
            return {"type": "http.request", "body": request.content, "more_body": False}

        async def send(message):
            messages.append(dict(message))

        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1", "method": method.upper(),
            "scheme": request.url.scheme, "path": request.url.path,
            "raw_path": request.url.raw_path.split(b"?")[0],
            "query_string": request.url.query, "root_path": "",
            "headers": [(key.lower(), value) for key, value in request.headers.raw],
            "client": ("testclient", 50000),
            "server": (request.url.host, request.url.port or 80),
            "state": dict(self.state),
        }

        def complete():
            starts = [m for m in messages if m["type"] == "http.response.start"]
            bodies = [m for m in messages if m["type"] == "http.response.body"]
            return (len(starts) == 1 and bool(bodies)
                    and not bodies[-1].get("more_body", False))

        try:
            finish(self.app(scope, receive, send))
        except Exception as error:
            if (isinstance(error, UnsupportedASGISuspension)
                    or self.raise_server_exceptions or not complete()):
                raise
        if not complete():
            raise AssertionError("incomplete or duplicate ASGI response")
        start = next(m for m in messages if m["type"] == "http.response.start")
        content = b"".join(m.get("body", b"") for m in messages
                           if m["type"] == "http.response.body")
        return httpx.Response(start["status"], headers=start.get("headers", []),
                              content=content, request=request)


for _method in ("get", "post", "patch", "delete", "options", "put"):
    setattr(DirectASGIClient, _method,
            lambda self, url, _name=_method, **kwargs:
            self.request(_name.upper(), url, **kwargs))
