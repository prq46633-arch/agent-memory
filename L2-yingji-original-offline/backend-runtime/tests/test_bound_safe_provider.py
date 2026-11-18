"""319ab0f + SafePost tests; run only under run_offline_tests.py isolation."""
from copy import deepcopy
from dataclasses import replace
import importlib
import inspect
import io
import json
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch
import unittest

import test_fixed_source_provider as fixed
from strategy_recommendation.api.fixed_source_provider import FixedSourceProvider
from strategy_recommendation.api.safe_transport import SafeTransportFactory, SafePost
from strategy_recommendation.api.transport_binding import (
    approved_real_configuration, check_attempts, SOURCE_COMMIT,
)
from strategy_recommendation.api.dependency_binding import DependencyConfigurationError
from strategy_recommendation.api.real_loaders import RealModelLoaders
from strategy_recommendation.api.app import create_app


class BoundSafeProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.movie_module = fixed.infrastructure.fresh_movie_module()

    def setUp(self):
        fixed.FixedSourceBusinessLogicTests.setUp(self)

    def test_missing_transport_rejected_before_import(self):
        with patch("importlib.import_module", side_effect=AssertionError("early import")):
            with self.assertRaises(DependencyConfigurationError):
                FixedSourceProvider(fixed.ROOT, self.config)(
                    operation="extractor", settings=self.config.extractor)

    def test_missing_post_binding_cannot_fall_back(self):
        with patch.object(SafeTransportFactory, "create", return_value=None):
            with self.assertRaises(DependencyConfigurationError):
                self.provider(operation="extractor", settings=self.config.extractor)
        self.assertEqual(self.calls, [])

    def test_attempts_reject_invalid_or_over_approved_limit(self):
        exports = self.provider(operation="recommender", settings=self.config.recommender)
        for value in (True, False, 0, -1, 1, 4, 1.5, None, "3"):
            with self.subTest(type=type(value).__name__):
                with self.assertRaises(DependencyConfigurationError):
                    exports.call_llm("synthetic", max_attempts=value)
                with self.assertRaises(DependencyConfigurationError):
                    approved_real_configuration(fixed.POLICY, max_attempts=value)
        self.assertEqual(self.calls, [])

    def test_profile_covers_source_protocol_and_transport(self):
        self.assertEqual(self.config.extractor.source_revision, SOURCE_COMMIT)
        self.assertEqual(self.config.extractor.output_protocol_version, "v0.6")
        changed_policy = replace(fixed.POLICY, proxy_mode="explicit",
                                 approved_proxy="http://proxy.example.invalid:8080")
        changed = approved_real_configuration(changed_policy)
        self.assertNotEqual(changed.profile, self.config.profile)
        wrong = replace(self.config, extractor=replace(
            self.config.extractor, call_policy_version="wrong"))
        with self.assertRaises(DependencyConfigurationError):
            FixedSourceProvider(fixed.ROOT, wrong, SafeTransportFactory(fixed.POLICY))(
                operation="extractor", settings=wrong.extractor)

    def test_source_text_and_raw_are_independent(self):
        self.packet["source_text"] = "model-original-source"
        exports = self.provider(operation="extractor", settings=self.config.extractor)
        result = exports.extract_memories(7, self.sid, self.message)
        self.assertEqual(result["source_text"], self.message)
        self.assertEqual(result["raw_parsed"]["source_text"], "model-original-source")
        projected = self.factories.bind(fixed.RequestContext(7, self.sid))[0].extract(
            message=self.message)
        self.assertNotIn("raw_parsed", projected)

    def test_certainty_missing_bool_nan_inf_range_and_types(self):
        exports = self.provider(operation="extractor", settings=self.config.extractor)
        for value in (None, True, False, float("nan"), float("inf"),
                      -float("inf"), -1, 2, "0.9", [], {}):
            self.packet["candidates"][0]["certainty"] = value
            result = exports.extract_memories(7, self.sid, self.message)
            self.assertEqual(result["candidates"][0]["certainty"], 0.5)
        del self.packet["candidates"][0]["certainty"]
        self.assertEqual(exports.extract_memories(7, self.sid, self.message)
                         ["candidates"][0]["certainty"], 0.5)

    def test_parsed_non_dict_returns_error_not_unknown_exception(self):
        original = self.post.side_effect
        for parsed in ([1], "text", 1, True):
            def response(url, **kw):
                original(url, **kw)
                return fixed.SimpleNamespace(status_code=200, json=lambda: {
                    "choices": [{"message": {"content": json.dumps(parsed)},
                                 "finish_reason": "stop"}]})
            with patch.object(self, "post", side_effect=response):
                exports = self.provider(operation="extractor", settings=self.config.extractor)
                self.assertEqual(exports.extract_memories(7, self.sid, self.message)
                                 ["status"], "error")

    def test_incorrect_signature_is_rejected(self):
        self.provider(operation="recommender", settings=self.config.recommender)
        module = sys.modules["src.memory_extractor.llm_utils"]
        wrong = inspect.Signature([inspect.Parameter("prompt", inspect.Parameter.POSITIONAL_OR_KEYWORD)])
        before = len(self.calls)
        with patch.object(module.call_llm, "__signature__", wrong, create=True):
            with self.assertRaises(DependencyConfigurationError):
                self.provider(operation="recommender", settings=self.config.recommender)
        self.assertEqual(len(self.calls), before)

    def test_old_source_declaration_rejected(self):
        old = replace(self.config, extractor=replace(self.config.extractor,
            source_revision="62fe36d7aba77cc42cf8c0fd9eb233c670ba1af7"))
        with self.assertRaises(DependencyConfigurationError):
            FixedSourceProvider(fixed.ROOT, old, SafeTransportFactory(fixed.POLICY))(
                operation="extractor", settings=old.extractor)
        self.assertEqual(self.calls, [])

    def test_both_operations_use_safe_post_no_shared_session(self):
        first = self.client.post("/api/v1/chat", json=self.request)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(len(self.adapter_calls), 2)
        self.assertEqual(len(self.factory_calls), 2)
        self.assertEqual([x["timeout"] for x in self.adapter_calls], [(120, 120)] * 2)
        second = self.client.post("/api/v1/chat", json={
            **self.request, "request_id": "another"})
        self.assertEqual(second.status_code, 200)
        self.assertEqual(len(self.factory_calls), 4)
        self.assertEqual(len({id(x) for x in self.post_instances}), 4)
        self.assertEqual(len({id(x) for x in self.session_instances}), 4)
        self.assertTrue(all(x.closed and x.auth is None and not x.cookies
                            and "Authorization" not in x.headers
                            for x in self.session_instances))

    def test_completed_replay_no_factories_or_side_effects(self):
        first = self.client.post("/api/v1/chat", json=self.request)
        self.assertEqual(first.status_code, 200)
        counts = (len(self.calls), len(self.factory_calls), len(self.adapter_calls))
        again = self.client.post("/api/v1/chat", json=self.request)
        self.assertEqual(again.json(), first.json())
        self.assertEqual((len(self.calls), len(self.factory_calls), len(self.adapter_calls)), counts)

    def test_changed_execution_profile_conflicts_without_loading(self):
        first = self.client.post("/api/v1/chat", json=self.request)
        self.assertEqual(first.status_code, 200)
        policy = replace(fixed.POLICY, proxy_mode="explicit",
                         approved_proxy="http://proxy.example.invalid:8080")
        config = approved_real_configuration(policy)
        provider = FixedSourceProvider(fixed.ROOT, config, SafeTransportFactory(policy))
        app_config = replace(self.app.state.runtime.config,
            execution=replace(self.app.state.runtime.config.execution,
                              dependency_profile=config.profile))
        app = create_app(app_config, movie_module=fixed.infrastructure.fresh_movie_module(),
                         dependencies=RealModelLoaders(config, provider).factories())
        counts = (len(self.calls), len(self.factory_calls))
        with fixed.TestClient(app, raise_server_exceptions=False) as client:
            response = client.post("/api/v1/chat", json=self.request)
        self.assertEqual((response.status_code, response.json()["code"]),
                         (409, "request_conflict"))
        self.assertEqual((len(self.calls), len(self.factory_calls)), counts)

    def test_selective_keeps_relevant_negative_preference(self):
        self.packet["current_request"] = {"genres": ["comedy"]}
        self.packet["candidates"][0].update(sentiment="dislike", strength="strong")
        response = self.client.post("/api/v1/chat", json={
            **self.request, "strategy": "selective"})
        self.assertEqual(response.status_code, 200)
        payload = json.loads(self.calls[-1]["body"]["messages"][-1]["content"])
        selected = payload["memories"]
        self.assertTrue(any(m["sentiment"] == "dislike" and
                            "负面" in m["match_reason"] for m in selected))

    def test_nonchat_paths_never_create_safe_post(self):
        for path in (f"/api/v1/sessions/{self.sid}/messages?user_id=7",
                     f"/api/v1/sessions/{self.sid}?user_id=7",
                     "/api/v1/users/7/memories", "/api/v1/health"):
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.factory_calls, [])
        self.assertEqual(self.calls, [])

    def test_redirect_uses_three_attempts_without_any_follow(self):
        self.mode = "http_error"
        # Bottom adapter emits a 3xx as a response; SafePost must never follow.
        original = self.post.side_effect
        def redirect(url, **kw):
            original(url, **kw)
            return fixed.SimpleNamespace(status_code=307)
        with patch.object(self, "post", side_effect=redirect):
            response = self.client.post("/api/v1/chat", json=self.request)
        self.assertEqual(response.json()["code"], "chat_turn_failed")
        self.assertEqual(len(self.adapter_calls), 3)

    def test_deterministic_policy_denial_has_zero_bottom_sends(self):
        from strategy_recommendation.api.safe_transport import SafeTransportError
        class DenySession(self.requests.Session):
            def prepare_request(self, request):
                prepared = super().prepare_request(request)
                prepared.headers["Cookie"] = "synthetic"
                return prepared
        def denied(factory):
            return SafePost(factory.policy, session_factory=DenySession)
        sleeps = []
        with patch.object(SafeTransportFactory, "create", denied), \
                patch("time.sleep", side_effect=sleeps.append):
            response = self.client.post("/api/v1/chat", json=self.request)
        self.assertEqual(response.json()["code"], "chat_turn_failed")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.adapter_calls, [])
        self.assertEqual(sleeps, [1, 1])
