"""Infrastructure tests; fault routes exist exclusively in tests."""
from dataclasses import replace
import importlib.util
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import get_ident, Thread
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from storage_memory.store import MemoryStoreError
from strategy_recommendation.api.app import create_app
from strategy_recommendation.api.config import AppConfig, AppConfigurationError
from strategy_recommendation.api.errors import safe_error
from strategy_recommendation.api.mock_dependencies import MOCK_DEPENDENCIES, MOCK_DEPENDENCY_PROFILE
from strategy_recommendation.api.runtime import AppRuntime, AppStartupError, RuntimeUnavailableError
from strategy_recommendation.request_coordinator import CoordinatorError, ExecutionConfig
from strategy_recommendation.user_guard import acquire_user_guard

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data/movie_matching/redial_v33.db"


def fresh_movie_module():
    spec = importlib.util.spec_from_file_location("api_test_movie_module", ROOT / "movie_matcher.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class APIInfrastructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = fresh_movie_module()

    def setUp(self):
        self.temp = TemporaryDirectory(prefix="api_infrastructure_")
        self.addCleanup(self.temp.cleanup)
        self.config = AppConfig(Path(self.temp.name) / "memory.db", CATALOG,
            ExecutionConfig(5, 31, 3, 10, MOCK_DEPENDENCY_PROFILE), ("http://frontend.example:4500",))

    def app(self, **kwargs):
        return create_app(self.config, movie_module=self.module, **kwargs)

    def test_lifespan_initializes_health_and_clears_runtime_after_shutdown(self):
        app = self.app()
        self.assertIsNone(app.state.runtime)
        with TestClient(app) as client:
            runtime = app.state.runtime
            self.assertTrue(runtime.ready)
            response = client.get("/api/v1/health")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"status": "ok", "dependency_mode": "mock"})
            self.assertNotIn(self.temp.name, response.text)
            self.assertEqual(runtime.run_sync(lambda r: r.store.conn.execute("PRAGMA user_version").fetchone()[0]), 3)
        self.assertIsNone(app.state.runtime)
        self.assertFalse(runtime.ready)

    def test_health_before_lifespan_and_after_shutdown_is_unavailable(self):
        app = self.app()
        client = TestClient(app)
        response = client.get("/api/v1/health")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "service_unavailable")
        with TestClient(app):
            pass
        self.assertEqual(client.get("/api/v1/health").status_code, 503)
        client.close()

    def test_only_approved_chat_history_health_routes_are_registered(self):
        app = self.app()
        self.assertEqual(set(app.openapi()["paths"]), {"/api/v1/health", "/api/v1/chat", "/api/v1/sessions/{sid}/messages", "/api/v1/sessions", "/api/v1/sessions/{sid}", "/api/v1/sessions/{sid}/end", "/api/v1/users/{uid}/memories", "/api/v1/memories/{mid}"})
        with TestClient(app) as client:
            for path in ("/api/v1/memories", "/docs"):
                response = client.post(path)
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json(), {"code": "not_found", "message": "接口不存在。"})

    def test_cors_allowed_origin_preflight(self):
        with TestClient(self.app()) as client:
            response = client.options("/api/v1/health", headers={"Origin": self.config.cors_origins[0],
                "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "Content-Type"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["access-control-allow-origin"], self.config.cors_origins[0])
            self.assertNotIn("access-control-allow-credentials", response.headers)
            response = client.get("/api/v1/health", headers={"Origin": self.config.cors_origins[0]})
            self.assertEqual(response.headers["access-control-allow-origin"], self.config.cors_origins[0])

    def test_cors_unlisted_origin_is_not_granted(self):
        with TestClient(self.app()) as client:
            response = client.options("/api/v1/health", headers={"Origin": "http://unlisted.example",
                "Access-Control-Request-Method": "GET"})
            self.assertEqual(response.status_code, 400)
            self.assertNotIn("access-control-allow-origin", response.headers)

    def test_global_cors_preserves_fastapi_surface_and_known_response_contracts(self):
        from fastapi import FastAPI
        app = self.app()
        self.assertIsInstance(app, FastAPI)
        self.assertIsNone(app.state.runtime)
        self.assertIn("/api/v1/chat", app.openapi()["paths"])
        cases = [("GET", "/api/v1/health", 200, None),
                 ("GET", "/api/v1/sessions/999?user_id=7", 404, "session_not_found"),
                 ("POST", "/api/v1/chat", 400, "missing_request_fields")]
        with TestClient(app) as client:
            for method, path, status, code in cases:
                kwargs = {"json": {}} if method == "POST" else {}
                response = client.request(method, path, headers={"Origin": self.config.cors_origins[0]}, **kwargs)
                self.assertEqual(response.status_code, status, response.text)
                self.assertEqual(response.headers["access-control-allow-origin"], self.config.cors_origins[0])
                self.assertIn("Origin", response.headers["vary"])
                self.assertNotIn("access-control-allow-credentials", response.headers)
                if code is not None:
                    self.assertEqual(response.json()["code"], code)
            self.assertTrue(app.state.runtime.ready)
        self.assertIsNone(app.state.runtime)

    def test_global_cors_covers_real_unexpected_sqlite_500_with_safe_json(self):
        from storage_memory.store import MemoryStore
        app = self.app()
        with TestClient(app, raise_server_exceptions=False) as client:
            sid = app.state.runtime.run_sync(lambda r: r.store.start_session(7, "cors-create"))
            with patch.object(MemoryStore, "end_session", side_effect=sqlite3.OperationalError("SECRET database path")) as end:
                response = client.post(f"/api/v1/sessions/{sid}/end", json={"user_id": 7},
                                       headers={"Origin": self.config.cors_origins[0]})
            self.assertEqual(end.call_count, 1)
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json(), {"code": "internal_error", "message": "服务暂时无法完成请求。"})
            self.assertIn("application/json", response.headers["content-type"])
            self.assertEqual(response.headers["access-control-allow-origin"], self.config.cors_origins[0])
            self.assertNotIn("access-control-allow-credentials", response.headers)
            self.assertNotIn("SECRET", response.text)
            self.assertNotIn(self.temp.name, response.text)
            self.assertNotIn("Traceback", response.text)
            self.assertEqual(client.post(f"/api/v1/sessions/{sid}/end", json={"user_id": 7}).status_code, 200)

    def test_global_cors_rejects_unlisted_origin_even_for_unexpected_500(self):
        app = self.app()
        def fail():
            raise RuntimeError("SECRET unexpected error")
        app.add_api_route("/test-global-cors-error", fail, methods=["GET"])
        with TestClient(app, raise_server_exceptions=False) as client:
            for path, status in (("/api/v1/health", 200), ("/test-global-cors-error", 500)):
                response = client.get(path, headers={"Origin": "http://unlisted.example"})
                self.assertEqual(response.status_code, status)
                self.assertNotIn("access-control-allow-origin", response.headers)
                self.assertNotIn("access-control-allow-credentials", response.headers)
                self.assertNotIn("SECRET", response.text)

    def test_global_cors_allows_requests_without_origin_including_safe_500(self):
        app = self.app()
        def fail():
            raise RuntimeError("SECRET unexpected error")
        app.add_api_route("/test-no-origin-error", fail, methods=["GET"])
        with TestClient(app, raise_server_exceptions=False) as client:
            healthy = client.get("/api/v1/health")
            self.assertEqual(healthy.status_code, 200)
            self.assertEqual(healthy.json(), {"status": "ok", "dependency_mode": "mock"})
            response = client.get("/test-no-origin-error")
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json()["code"], "internal_error")
            self.assertNotIn("access-control-allow-origin", response.headers)
            self.assertNotIn("access-control-allow-origin", healthy.headers)
            self.assertNotIn("SECRET", response.text)

    def test_global_cors_keeps_allowed_preflight_and_busy_unavailable_errors(self):
        app = self.app()
        origin = {"Origin": self.config.cors_origins[0]}
        with TestClient(app) as client:
            preflight = client.options("/api/v1/memories/1", headers={**origin,
                "Access-Control-Request-Method": "PATCH", "Access-Control-Request-Headers": "Content-Type"})
            self.assertEqual(preflight.status_code, 200)
            self.assertEqual(preflight.headers["access-control-allow-origin"], origin["Origin"])
            sid = app.state.runtime.run_sync(lambda r: r.store.start_session(7, "cors-busy"))
            with acquire_user_guard(7):
                busy = client.post(f"/api/v1/sessions/{sid}/end", json={"user_id": 7}, headers=origin)
            self.assertEqual((busy.status_code, busy.json()["code"]), (409, "user_busy"))
            self.assertEqual(busy.headers["access-control-allow-origin"], origin["Origin"])
        unavailable = client.get("/api/v1/health", headers=origin)
        self.assertEqual((unavailable.status_code, unavailable.json()["code"]), (503, "service_unavailable"))
        self.assertEqual(unavailable.headers["access-control-allow-origin"], origin["Origin"])

    def test_configuration_rejects_multiworker_wildcards_and_colliding_paths(self):
        for changes in ({"workers": 2}, {"workers": True}, {"cors_origins": ("*",)},
                        {"cors_origins": ("http://frontend.example/path",)},
                        {"cors_origins": ["http://frontend.example"]},
                        {"memory_db_path": CATALOG}, {"memory_db_path": Path("relative.db")}):
            with self.subTest(changes=changes), self.assertRaises(AppConfigurationError):
                replace(self.config, **changes)

    def test_dependency_profile_must_match_injected_factories(self):
        config = replace(self.config, execution=ExecutionConfig(5, 31, 3, 10, "wrong-profile"))
        with self.assertRaises(AppConfigurationError):
            AppRuntime(config, movie_module=self.module)

    def test_missing_catalog_startup_never_publishes_runtime(self):
        config = replace(self.config, movie_db_path=Path(self.temp.name) / "SECRET_missing.db")
        app = create_app(config, movie_module=fresh_movie_module())
        with self.assertRaises(AppStartupError) as caught:
            with TestClient(app):
                self.fail("startup must not succeed")
        self.assertNotIn("SECRET", str(caught.exception))
        self.assertIsNone(app.state.runtime)
        self.assertFalse(config.memory_db_path.exists())

    def test_corrupt_catalog_startup_rejected(self):
        path = Path(self.temp.name) / "broken.db"
        path.write_bytes(b"SECRET corrupt database")
        config = replace(self.config, movie_db_path=path)
        app = create_app(config, movie_module=fresh_movie_module())
        with self.assertRaises(AppStartupError):
            with TestClient(app):
                pass
        self.assertIsNone(app.state.runtime)

    def test_memory_initialization_failure_closes_connection_and_no_runtime(self):
        from strategy_recommendation.api import runtime as runtime_module
        connections = []
        connect = runtime_module.connect
        def record(*args):
            conn = connect(*args); connections.append(conn); return conn
        app = self.app()
        with patch.object(runtime_module, "connect", side_effect=record),                 patch.object(runtime_module, "init_db", side_effect=sqlite3.OperationalError("SECRET")):
            with self.assertRaises(AppStartupError):
                with TestClient(app):
                    pass
        self.assertIsNone(app.state.runtime)
        self.assertEqual(len(connections), 1)
        with self.assertRaises(sqlite3.ProgrammingError):
            connections[0].execute("SELECT 1")

    def test_startup_fixed_movie_path_and_no_request_reconfiguration(self):
        with TestClient(self.app()) as client:
            with patch.object(self.module, "configure") as configure:
                peer = self.app()
                with TestClient(peer):
                    pass
                client.app.state.runtime.run_sync(lambda r: r.movies.search_movies(limit=1))
                configure.assert_not_called()
        changed = replace(self.config, movie_db_path=Path(self.temp.name) / "different.db")
        with self.assertRaises(AppStartupError):
            with TestClient(create_app(changed, movie_module=self.module)):
                pass

    def test_execution_connections_are_distinct_and_closed_success_or_exception(self):
        with TestClient(self.app()) as client:
            runtime = client.app.state.runtime
            first = runtime.run_sync(lambda r: r.store.conn)
            second = runtime.run_sync(lambda r: r.store.conn)
            self.assertIsNot(first, second)
            connections = []
            def fail(resources):
                connections.append(resources.store.conn)
                raise AssertionError("controlled failure")
            with self.assertRaises(AssertionError):
                runtime.run_sync(fail)
            for conn in [first, second, *connections]:
                with self.assertRaises(sqlite3.ProgrammingError):
                    conn.execute("SELECT 1")
            self.assertEqual(runtime.run_sync(lambda r: r.store.conn.execute("SELECT 1").fetchone()[0]), 1)

    def test_run_sync_uses_calling_thread_and_independent_thread_connections(self):
        with TestClient(self.app()) as client:
            runtime = client.app.state.runtime
            observed, errors = [], []
            def run():
                owner = get_ident()
                try:
                    runtime.run_sync(lambda r: observed.append((owner, get_ident(), r.store.conn.execute("SELECT 1").fetchone()[0])))
                except Exception as error:
                    errors.append(error)
            threads = [Thread(target=run) for _ in range(2)]
            for thread in threads: thread.start()
            for thread in threads: thread.join(5)
            self.assertTrue(all(not thread.is_alive() for thread in threads))
            self.assertEqual(errors, [])
            self.assertEqual(len(observed), 2)
            self.assertTrue(all(owner == actual and value == 1 for owner, actual, value in observed))

    def test_execution_rejects_coroutine_and_is_unavailable_after_close(self):
        runtime = AppRuntime(self.config, movie_module=self.module)
        runtime.start()
        try:
            async def operation(resources):
                return 1
            with self.assertRaises(TypeError):
                runtime.run_sync(operation)
        finally:
            runtime.close()
        with self.assertRaises(RuntimeUnavailableError):
            runtime.run_sync(lambda r: None)

    def test_mock_dependencies_execute_real_coordinator_and_validation_three_strategies(self):
        from strategy_recommendation import chat_turn as turn_module
        with TestClient(self.app()) as client:
            runtime = client.app.state.runtime
            def create(resources):
                with acquire_user_guard(7):
                    return resources.store.start_session(7, "create-session")
            sid = runtime.run_sync(create)
            with patch.object(turn_module, "validate_recommendations", wraps=turn_module.validate_recommendations) as validate:
                for strategy in ("no", "all", "selective"):
                    request = dict(user_id=7, session_id=sid, request_id=strategy, strategy=strategy, message=" 当前消息 ")
                    response = runtime.run_sync(lambda r: r.coordinator.execute(request, storage=r.storage,
                        movies=r.movies, extractor=r.extractor, recommender=r.recommender))
                    self.assertEqual(response["status"], "success")
                    self.assertTrue(response["recommendations"])
                    self.assertTrue(all("演示" in movie["reason"] for movie in response["recommendations"]))
                    self.assertEqual(response["used_memory_ids"], [])
                    self.assertEqual(response["usage_feedback_status"], "skipped")
                self.assertEqual(validate.call_count, 3)
            self.assertEqual(runtime.run_sync(lambda r: len(r.store.get_messages(7, sid))), 6)
            self.assertEqual(runtime.run_sync(lambda r: r.store.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]), 0)

    def test_http_error_handlers_do_not_leak_details_or_exception_text(self):
        cases = [(MemoryStoreError("session_not_found", "SECRET", {"prompt": "SECRET"}), 404, "session_not_found"),
                 (CoordinatorError("request_conflict"), 409, "request_conflict"),
                 (CoordinatorError("registration_unknown"), 503, "registration_unknown"),
                 (MemoryStoreError("SECRET", "SECRET"), 500, "internal_error"),
                 (RuntimeError("SECRET prompt and key"), 500, "internal_error")]
        for error, status, code in cases:
            with self.subTest(code=code):
                app = self.app()
                def fail():
                    raise error
                app.add_api_route("/test-error", fail, methods=["GET"])
                with TestClient(app, raise_server_exceptions=False) as client:
                    response = client.get("/test-error")
                    self.assertEqual(response.status_code, status)
                    self.assertEqual(response.json()["code"], code)
                    self.assertEqual(set(response.json()), {"code", "message"})
                    self.assertNotIn("SECRET", response.text)

    def test_validation_error_and_method_error_use_safe_format(self):
        app = self.app()
        def integer(number: int):
            return {"number": number}
        app.add_api_route("/test-validation", integer, methods=["GET"])
        with TestClient(app) as client:
            response = client.get("/test-validation?number=SECRET")
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["code"], "invalid_request")
            self.assertNotIn("SECRET", response.text)
            response = client.post("/api/v1/health")
            self.assertEqual(response.status_code, 405)
            self.assertEqual(response.json()["code"], "method_not_allowed")

    def test_safe_error_whitelist_preserves_only_fixed_codes(self):
        for code in ("request_in_progress", "request_needs_recovery", "stale_attempt", "retry_disabled", "user_busy"):
            status, body = safe_error(CoordinatorError(code))
            self.assertEqual((status, body["code"]), (409, code))
        self.assertEqual(safe_error(MemoryStoreError("response_too_large", "SECRET"))[0], 413)

    def test_dependency_factory_failure_closes_request_connection(self):
        from strategy_recommendation.api.mock_dependencies import DependencyFactories
        def fail():
            raise RuntimeError("controlled factory failure")
        dependencies = DependencyFactories(MOCK_DEPENDENCY_PROFILE, fail, MOCK_DEPENDENCIES.recommender)
        runtime = AppRuntime(self.config, movie_module=self.module, dependencies=dependencies)
        runtime.start()
        try:
            from strategy_recommendation.api import runtime as runtime_module
            connections = []
            connect = runtime_module.connect
            def record(*args):
                conn = connect(*args); connections.append(conn); return conn
            with patch.object(runtime_module, "connect", side_effect=record), self.assertRaises(RuntimeError):
                runtime.run_sync(lambda r: None)
            self.assertEqual(len(connections), 1)
            with self.assertRaises(sqlite3.ProgrammingError):
                connections[0].execute("SELECT 1")
        finally:
            runtime.close()

    def test_shutdown_rejects_new_work_without_closing_active_execution(self):
        runtime = AppRuntime(self.config, movie_module=self.module)
        runtime.start()
        with runtime.execution() as resources:
            conn = resources.store.conn
            with self.assertRaises(RuntimeError):
                runtime.close()
            self.assertFalse(runtime.ready)
            self.assertEqual(conn.execute("SELECT 1").fetchone()[0], 1)
            with self.assertRaises(RuntimeUnavailableError):
                runtime.run_sync(lambda r: None)
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")
        runtime.close()
