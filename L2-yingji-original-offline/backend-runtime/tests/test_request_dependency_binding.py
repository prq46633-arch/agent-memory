"""Offline request binding with real temporary request persistence and HTTP routes.

All real-mode loaders below are Fakes; no member 3 modules/credentials are loaded.
"""
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from storage_memory.store import MemoryStore
from strategy_recommendation.api.app import create_app
from strategy_recommendation.api.config import AppConfig, AppConfigurationError
from strategy_recommendation.api.dependency_binding import (
    DependencyConfigurationError, ModelSettings, RealDependencyConfig,
    LoadedCall, RealDependencyFactories, recommendation_prompt_digest,
)
from strategy_recommendation.api.mock_dependencies import MockRecommender, DependencyFactories
from strategy_recommendation.api.runtime import AppRuntime
from strategy_recommendation.adapters.real_extractor import RequestContext, ExtractorAdapter
from strategy_recommendation.chat_turn import DependencyFailure
from strategy_recommendation.request_coordinator import ExecutionConfig, fingerprint_chat_request
import test_api_infrastructure as fixtures

ROOT = Path(__file__).resolve().parents[1]


def settings():
    return ModelSettings("fake-offline-model", "audit-fixture-v1", "prompt-fixture-v1", 0.0, 3, 120, 8192, "offline-output-v1", "audited-call-policy-v1")


class RequestDependencyBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.movie_module = fixtures.fresh_movie_module()

    def setUp(self):
        self.temp = TemporaryDirectory(prefix="request_binding_")
        self.addCleanup(self.temp.cleanup)
        self.records = []
        self.extract_init_error = self.recommend_init_error = None
        self.loaded_settings = None
        self.block_load = False
        self.entered, self.release = Event(), Event()
        self.addCleanup(self.release.set)
        self.real_config = RealDependencyConfig(settings(), settings(), recommendation_prompt_digest())
        def load_extract(config):
            self.records.append(("load_extract", config))
            if self.block_load:
                self.entered.set()
                if not self.release.wait(10): raise RuntimeError("test loader timeout")
            if self.extract_init_error: raise self.extract_init_error
            def extract(**kw):
                self.records.append(("extract", kw))
                return {"status": "empty", "source_text": kw["current_message"],
                        "candidates": [], "current_request": None}
            return LoadedCall(self.loaded_settings or config, extract)
        def load_recommend(config):
            self.records.append(("load_recommend", config))
            if self.recommend_init_error: raise self.recommend_init_error
            def llm(**kw):
                self.records.append(("generate", kw))
                parsed = MockRecommender().generate(system_prompt=kw["system_prompt"], user_prompt=kw["prompt"])
                return {"success": True, "error": None, "content": "offline parsed fixture", "parsed": parsed}
            return LoadedCall(config, llm)
        self.dependencies = RealDependencyFactories(self.real_config, load_extract, load_recommend)
        self.config = AppConfig(Path(self.temp.name) / "memory.db", ROOT / "data/movie_matching/redial_v33.db",
            ExecutionConfig(4, 31, 2, 10, self.dependencies.profile), ("http://127.0.0.1:8765",))
        self.app = create_app(self.config, movie_module=self.movie_module, dependencies=self.dependencies)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.runtime = self.app.state.runtime
        self.sid = self.runtime.run_sync(lambda r: r.store.start_session(7, "create-7"))
        self.request = dict(user_id=7, session_id=self.sid, request_id="bound-1", strategy="no", message=" current ")

    def post(self, **changes):
        return self.client.post("/api/v1/chat", json={**self.request, **changes})

    def row(self):
        return self.runtime.run_sync(lambda r: dict(r.store.conn.execute(
            "SELECT * FROM turn_requests WHERE user_id=7 AND request_id='bound-1'").fetchone()))

    def test_http_context_matches_current_identity_and_three_strategies(self):
        sid2 = self.runtime.run_sync(lambda r: r.store.start_session(7, "second-session"))
        sid3 = self.runtime.run_sync(lambda r: r.store.start_session(8, "other-user"))
        expected = [(7, self.sid), (7, sid2), (8, sid3)]
        for index, ((uid, sid), strategy) in enumerate(zip(expected, ("no", "all", "selective"))):
            response = self.post(user_id=uid, session_id=sid, request_id=f"bound-{index}", strategy=strategy)
            self.assertEqual(response.status_code, 200, response.text)
        observed = [v for name, v in self.records if name == "extract"]
        self.assertEqual([(v["user_id"], v["session_id"]) for v in observed], expected)
        self.assertTrue(all(v["recent_dialogue"] is None and v["current_message"] == " current " for v in observed))
        self.assertEqual(sum(name == "load_extract" for name, _ in self.records), 3)

    def test_completed_returns_before_either_factory_even_when_factory_now_fails(self):
        first = self.post()
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(self.row()["status"], "completed")
        before = self.records[:]
        self.extract_init_error = RuntimeError("SECRET factory must not run")
        self.recommend_init_error = RuntimeError("SECRET factory must not run")
        again = self.post()
        self.assertEqual(again.json(), first.json())
        self.assertEqual(again.status_code, 200)
        self.assertEqual(self.records, before)

    def test_all_nonchat_routes_do_not_load_models(self):
        self.extract_init_error = RuntimeError("SECRET forbidden initialization")
        self.recommend_init_error = RuntimeError("SECRET forbidden initialization")
        created = self.client.post("/api/v1/sessions", json={"user_id": 7, "request_id": "new-session"})
        self.assertEqual(created.status_code, 201)
        for path in ("/api/v1/health", "/api/v1/sessions?user_id=7",
                     f"/api/v1/sessions/{self.sid}?user_id=7",
                     f"/api/v1/sessions/{self.sid}/messages?user_id=7", "/api/v1/users/7/memories"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertEqual(self.client.patch("/api/v1/memories/999", json={"user_id": 7, "fields": {"seen": "yes"}}).status_code, 404)
        self.assertEqual(self.client.delete("/api/v1/memories/999?user_id=7").status_code, 404)
        self.assertEqual(self.client.post(f"/api/v1/sessions/{self.sid}/end", json={"user_id": 7}).status_code, 200)
        self.assertEqual(self.records, [])

    def test_loader_receives_settings_and_new_adapters_cannot_be_supplied_as_singletons(self):
        a, b = self.dependencies.bind(RequestContext(7, self.sid))
        c, d = self.dependencies.bind(RequestContext(8, 99))
        self.assertEqual(self.records, [])
        self.assertIsNot(a.get(), c.get())
        self.assertEqual(a.get().context, RequestContext(7, self.sid))
        self.assertEqual(c.get().context, RequestContext(8, 99))
        singleton = ExtractorAdapter(lambda **kw: {}, RequestContext(7, self.sid), "fake")
        bad = RealDependencyFactories(self.real_config, lambda cfg: singleton, self.dependencies.load_recommender)
        with self.assertRaises(DependencyConfigurationError): bad.bind(RequestContext(8, 99))[0].get()

    def test_profile_derived_deterministically_and_changes_with_effective_config(self):
        self.assertEqual(RealDependencyConfig(settings(), settings(), recommendation_prompt_digest()).profile, self.dependencies.profile)
        for field, value in (("model", "other-model"), ("source_revision", "other-code"),
                             ("prompt_revision", "other-prompt"), ("temperature", 0.5)):
            config = replace(self.real_config, recommender=replace(settings(), **{field: value}))
            self.assertNotEqual(config.profile, self.dependencies.profile)
        with self.assertRaises(AppConfigurationError):
            AppRuntime(replace(self.config, execution=replace(self.config.execution, dependency_profile="arbitrary")),
                       dependencies=self.dependencies)
        self.assertNotIn("fake-offline-model", self.dependencies.profile)

    def test_loaded_config_mismatch_rejected_without_model_invocation(self):
        self.loaded_settings = replace(settings(), model="unexpected-model")
        response = self.post()
        self.assertEqual((response.status_code, response.json()["code"]), (500, "chat_turn_error"))
        self.assertEqual(self.row()["status"], "failed")
        self.assertFalse(any(name == "extract" for name, _ in self.records))

    def test_missing_real_config_or_loaders_never_falls_back(self):
        for config, loader in ((None, self.dependencies.load_extractor), (self.real_config, None)):
            with self.assertRaises(DependencyConfigurationError):
                RealDependencyFactories(config, loader, self.dependencies.load_recommender)
        with self.assertRaises(AppConfigurationError): AppRuntime(self.config, dependencies=None)
        self.assertEqual(self.client.get("/api/v1/health").json()["dependency_mode"], "real")
        for name, value in (("max_attempts", 1), ("timeout_seconds", 30), ("max_tokens", 100)):
            with self.assertRaises(DependencyConfigurationError): replace(settings(), **{name: value})

    def test_extractor_initialization_error_safely_finishes_failed_request(self):
        self.extract_init_error = TypeError("SECRET programming error")
        response = self.post()
        self.assertEqual((response.status_code, response.json()["code"]), (500, "chat_turn_error"))
        self.assertNotIn("SECRET", response.text)
        self.assertEqual(self.row()["status"], "failed")
        self.assertEqual(self.row()["error_code"], "chat_turn_error")
        messages = self.runtime.run_sync(lambda r: r.store.get_messages(7, self.sid))
        self.assertEqual([m["role"] for m in messages], ["user"])
        self.assertEqual(self.post().json()["code"], "request_failed")
        self.assertEqual(sum(name == "load_extract" for name, _ in self.records), 1)

    def test_recommender_initialization_error_does_not_become_empty_recommendations(self):
        self.recommend_init_error = NotImplementedError("SECRET")
        response = self.post()
        self.assertEqual(response.json()["code"], "chat_turn_error")
        self.assertEqual(self.row()["status"], "failed")
        self.assertFalse(any(name == "generate" for name, _ in self.records))
        self.assertEqual(self.runtime.run_sync(lambda r: [m["role"] for m in r.store.get_messages(7, self.sid)]), ["user"])

    def test_known_dependency_initialization_failure_uses_existing_failure_path(self):
        self.extract_init_error = DependencyFailure("SECRET")
        response = self.post()
        self.assertEqual(response.json()["code"], "chat_turn_failed")
        self.assertEqual(self.row()["status"], "failed")
        self.assertNotIn("SECRET", response.text)

    def test_fail_registration_unknown_stays_unknown_and_does_not_retry(self):
        self.extract_init_error = RuntimeError("SECRET")
        with patch.object(MemoryStore, "fail_turn", side_effect=sqlite3.OperationalError("SECRET")):
            response = self.post()
        self.assertEqual((response.status_code, response.json()["code"]), (503, "registration_unknown"))
        self.assertEqual(self.row()["status"], "in_progress")
        self.assertEqual(self.post().json()["code"], "request_in_progress")
        self.assertEqual(sum(name == "load_extract" for name, _ in self.records), 1)

    def test_recovery_and_conflict_do_not_initialize(self):
        def seed(resources):
            request = self.request
            reg = resources.store.begin_turn(7, self.sid, request["request_id"], fingerprint_chat_request(request, self.config.execution))
            resources.store.append_message(7, self.sid, reg["turn_id"], "assistant", "stored")
            resources.store.fail_turn(7, self.sid, request["request_id"], reg["attempt"], "controlled", retryable=False)
        self.runtime.run_sync(seed)
        self.assertEqual(self.post().json()["code"], "request_needs_recovery")
        self.assertEqual(self.post(message="different").json()["code"], "request_conflict")
        self.assertEqual(self.records, [])

    def test_initialization_holds_user_guard_and_other_user_can_execute(self):
        other_sid = self.runtime.run_sync(lambda r: r.store.start_session(8, "create-8"))
        self.block_load = True
        responses = []
        thread = Thread(target=lambda: responses.append(self.post()))
        thread.start()
        try:
            self.assertTrue(self.entered.wait(5))
            self.assertEqual(self.post(request_id="other-same-user").json()["code"], "user_busy")
            self.block_load = False
            other = self.post(user_id=8, session_id=other_sid, request_id="other-user")
            self.assertEqual(other.status_code, 200, other.text)
        finally:
            self.release.set()
            thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(responses[0].status_code, 200)

    def test_connection_closes_after_lazy_initialization_failure(self):
        from strategy_recommendation.api import runtime as runtime_module
        self.extract_init_error = RuntimeError("SECRET")
        connections = []
        connect = runtime_module.connect
        def record(*args):
            conn = connect(*args)
            connections.append(conn)
            return conn
        with patch.object(runtime_module, "connect", side_effect=record):
            self.assertEqual(self.post().json()["code"], "chat_turn_error")
        self.assertEqual(len(connections), 1)
        with self.assertRaises(sqlite3.ProgrammingError): connections[0].execute("SELECT 1")

    def test_completed_response_survives_runtime_reopen_without_loading(self):
        response = self.post()
        self.assertEqual(response.status_code, 200, response.text)
        before = self.records[:]
        app = create_app(self.config, movie_module=self.movie_module, dependencies=self.dependencies)
        with TestClient(app, raise_server_exceptions=False) as client:
            again = client.post("/api/v1/chat", json=self.request)
        self.assertEqual(again.json(), response.json())
        self.assertEqual(self.records, before)
