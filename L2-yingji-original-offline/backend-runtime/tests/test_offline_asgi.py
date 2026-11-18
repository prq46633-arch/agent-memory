"""Protocol checks for the socket-free executor; no producer imports."""
import types
import unittest

from offline_asgi import DirectASGIClient, finish


class DirectASGIClientTests(unittest.TestCase):
    def test_scope_body_headers_and_response_serialization(self):
        async def app(scope, receive, send):
            self.assertEqual(scope["method"], "POST")
            self.assertEqual(scope["path"], "/sample")
            self.assertEqual(scope["query_string"], b"x=1")
            self.assertTrue(all(key == key.lower() for key, _ in scope["headers"]))
            self.assertIn((b"content-type", b"application/json"), scope["headers"])
            self.assertEqual((await receive())["body"], b'{"a":1}')
            await send({"type": "http.response.start", "status": 201,
                        "headers": [(b"x-test", b"value"), (b"set-cookie", b"a=1"),
                                    (b"set-cookie", b"b=2")]})
            await send({"type": "http.response.body", "body": b'{"ok":',
                        "more_body": True})
            await send({"type": "http.response.body", "body": b"true}"})
        response = DirectASGIClient(app).post("/sample?x=1", json={"a": 1})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), {"ok": True})
        self.assertEqual(response.headers.get_list("set-cookie"), ["a=1", "b=2"])
        self.assertEqual(response.headers["x-test"], "value")

    def test_lifespan_shared_state_and_shutdown(self):
        events = []
        async def app(scope, receive, send):
            if scope["type"] == "lifespan":
                events.append((await receive())["type"])
                scope["state"]["ready"] = True
                await send({"type": "lifespan.startup.complete"})
                events.append((await receive())["type"])
                await send({"type": "lifespan.shutdown.complete"})
            else:
                self.assertTrue(scope["state"]["ready"])
                await send({"type": "http.response.start", "status": 200})
                await send({"type": "http.response.body", "body": b"ok"})
        client = DirectASGIClient(app)
        with client:
            self.assertEqual(client.get("/").text, "ok")
        client.close()
        self.assertIsNone(client.life)
        self.assertEqual(events, ["lifespan.startup", "lifespan.shutdown"])

    def test_startup_exception_propagates_and_closes_coroutine(self):
        async def app(scope, receive, send):
            await receive()
            raise RuntimeError("synthetic startup")
        client = DirectASGIClient(app)
        with self.assertRaisesRegex(RuntimeError, "synthetic startup"):
            client.__enter__()
        self.assertIsNone(client.life)

    def test_shutdown_exception_propagates_and_clears_lifespan(self):
        async def app(scope, receive, send):
            await receive()
            await send({"type": "lifespan.startup.complete"})
            await receive()
            raise RuntimeError("synthetic shutdown")
        client = DirectASGIClient(app).__enter__()
        with self.assertRaisesRegex(RuntimeError, "synthetic shutdown"):
            client.close()
        self.assertIsNone(client.life)

    def test_exception_after_complete_500_obeys_flag(self):
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 500})
            await send({"type": "http.response.body", "body": b'{"code":"internal_error"}'})
            raise RuntimeError("synthetic internal")
        self.assertEqual(DirectASGIClient(app, False).get("/").json(),
                         {"code": "internal_error"})
        with self.assertRaises(RuntimeError):
            DirectASGIClient(app, True).get("/")

    def test_exception_after_incomplete_response_is_not_suppressed(self):
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 500})
            raise RuntimeError("synthetic partial")
        with self.assertRaises(RuntimeError):
            DirectASGIClient(app, False).get("/")

    def test_missing_or_duplicate_response_is_rejected(self):
        async def missing(scope, receive, send):
            pass
        async def duplicate(scope, receive, send):
            await send({"type": "http.response.start", "status": 200})
            await send({"type": "http.response.start", "status": 200})
            await send({"type": "http.response.body", "body": b""})
        for app in (missing, duplicate):
            with self.subTest(app=app), self.assertRaises(AssertionError):
                DirectASGIClient(app).get("/")

    def test_real_async_suspension_fails_closed(self):
        closed = []
        @types.coroutine
        def suspend():
            yield object()
        async def operation():
            try:
                await suspend()
            finally:
                closed.append(True)
        with self.assertRaisesRegex(AssertionError, "suspended"):
            finish(operation())
        self.assertEqual(closed, [True])

    def test_inline_scheduling_preserves_function_keyword_argument(self):
        from offline_asgi import direct_asgi_scheduling
        import fastapi.routing
        def endpoint_wrapper(*, function, arguments):
            return function, arguments
        with direct_asgi_scheduling():
            result = finish(fastapi.routing.run_in_threadpool(
                endpoint_wrapper, function="synthetic", arguments={"x": 1}))
        self.assertEqual(result, ("synthetic", {"x": 1}))

    def test_async_suspension_after_response_is_never_suppressed(self):
        from offline_asgi import UnsupportedASGISuspension
        @types.coroutine
        def suspend():
            yield object()
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 500})
            await send({"type": "http.response.body", "body": b"safe"})
            await suspend()
        with self.assertRaises(UnsupportedASGISuspension):
            DirectASGIClient(app, False).get("/")
