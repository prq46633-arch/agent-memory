"""Fake-only loader tests: no member-3 imports, dotenv, credentials or network."""
import builtins
from copy import deepcopy
from dataclasses import asdict, replace
import importlib.util
import os
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

import test_request_dependency_binding as binding
from strategy_recommendation.adapters.real_extractor import RequestContext, ExtractorContractError
from strategy_recommendation.adapters.real_recommender import RecommenderContractError
from strategy_recommendation.api.dependency_binding import DependencyConfigurationError
from strategy_recommendation.api.real_loaders import (
    EXECUTION_FIELDS, ModelLoaderUnavailable, ProviderExports, RealModelLoaders,
)
from strategy_recommendation.chat_turn import DependencyFailure
from strategy_recommendation.validation import RecommendationValidationError, validate_recommendations


class FakeTransport:
    """Records configured execution parameters; does not send or parse HTTP."""
    def __init__(self):
        self.calls = []
        self.extract_result = None
        self.llm_result = None
        self.error = None

    def submit(self, *, operation, settings, **kwargs):
        self.calls.append({"operation": operation, "settings": asdict(settings), **deepcopy(kwargs)})
        if self.error is not None: raise self.error
        if operation == "extractor":
            result = self.extract_result
            return deepcopy(result if result is not None else {
                "status": "empty", "source_text": kwargs["current_message"],
                "candidates": [], "current_request": None,
                "raw_parsed": {"offline": "evaluation metadata"}})
        result = self.llm_result
        if result is None:
            result = {"success": True, "content": "offline wrapper", "error": None,
                      "parsed": {"recommendations": []}}
        return deepcopy(result)


class FakeModuleProvider:
    """Test module/configuration boundary, not a claim about the real producer."""
    def __init__(self):
        self.loads = []
        self.transport = FakeTransport()
        self.errors = {}
        self.exports_settings = None
        self.mapped_fields = EXECUTION_FIELDS

    def __call__(self, *, operation, settings):
        self.loads.append((operation, settings))
        if operation in self.errors: raise self.errors[operation]
        def extract_memories(*, user_id, session_id, current_message, recent_dialogue=None):
            return self.transport.submit(operation="extractor", settings=settings,
                user_id=user_id, session_id=session_id, current_message=current_message,
                recent_dialogue=recent_dialogue)
        def call_llm(*, prompt, system_prompt=None, temperature=0.0, max_attempts=3):
            return self.transport.submit(operation="recommender", settings=settings,
                prompt=prompt, system_prompt=system_prompt, temperature=temperature,
                max_attempts=max_attempts)
        return ProviderExports(self.exports_settings or settings, self.mapped_fields,
                               extract_memories, call_llm)


class RealLoaderUnitTests(unittest.TestCase):
    def setUp(self):
        from strategy_recommendation.api.dependency_binding import RealDependencyConfig, recommendation_prompt_digest
        self.config = RealDependencyConfig(binding.settings(),
            replace(binding.settings(), temperature=0.25), recommendation_prompt_digest())
        self.provider = FakeModuleProvider()
        self.loaders = RealModelLoaders(self.config, self.provider)

    def bound(self, user_id=7, session_id=3):
        return self.loaders.factories().bind(RequestContext(user_id, session_id))

    def test_module_import_and_construction_have_no_provider_env_or_network_access(self):
        import strategy_recommendation.api.real_loaders as source
        name = "strategy_recommendation.api._offline_loader_import_test"
        spec = importlib.util.spec_from_file_location(name, source.__file__)
        module = importlib.util.module_from_spec(spec)
        original_import = builtins.__import__
        def restricted_import(name, *args, **kwargs):
            if name.startswith(("src.memory_extractor", "memory_extractor", "requests", "dotenv")):
                raise AssertionError("forbidden model import")
            return original_import(name, *args, **kwargs)
        with patch.dict(sys.modules, {name: module}), patch("builtins.__import__", side_effect=restricted_import), \
                patch.object(os, "getenv", side_effect=AssertionError("environment access")) as getenv, \
                patch.object(os.environ, "get", side_effect=AssertionError("environment access")) as envget, \
                patch("socket.create_connection", side_effect=AssertionError("network access")) as network, \
                patch("socket.socket.connect", side_effect=AssertionError("network access")) as connect:
            spec.loader.exec_module(module)
            loaders = module.RealModelLoaders(self.config, self.provider)
            factories = loaders.factories()
            factories.bind(RequestContext(7, 3))
            self.assertEqual(self.provider.loads, [])
            getenv.assert_not_called()
            envget.assert_not_called()
            network.assert_not_called()
            connect.assert_not_called()

    def test_first_extract_and_generate_are_the_loading_boundary_once_per_proxy(self):
        extractor, recommender = self.bound()
        self.assertEqual(self.provider.loads, [])
        extractor.extract(message="offline one")
        self.assertEqual([op for op, _ in self.provider.loads], ["extractor"])
        recommender.generate(system_prompt="system", user_prompt="user")
        self.assertEqual([op for op, _ in self.provider.loads], ["extractor", "recommender"])
        self.assertEqual(len(self.provider.transport.calls), 2)

    def test_execution_settings_and_existing_function_parameters_reach_fake_transport(self):
        extractor, recommender = self.bound()
        extractor.extract(message="original message")
        parsed = recommender.generate(system_prompt=" system ", user_prompt=" user ")
        first, second = self.provider.transport.calls
        self.assertEqual(first["settings"], asdict(self.config.extractor))
        self.assertEqual(second["settings"], asdict(self.config.recommender))
        for record, expected in ((first, self.config.extractor), (second, self.config.recommender)):
            for field in EXECUTION_FIELDS:
                self.assertEqual(record["settings"][field], getattr(expected, field))
        self.assertEqual(first["recent_dialogue"], None)
        self.assertEqual((first["user_id"], first["session_id"], first["current_message"]), (7, 3, "original message"))
        self.assertEqual((second["prompt"], second["system_prompt"], second["temperature"], second["max_attempts"]),
                         (" user ", " system ", 0.25, 3))
        self.assertEqual(parsed, {"recommendations": []})
        self.assertNotIn("content", parsed)
        self.assertEqual(self.loaders.factories().profile, self.config.profile)

    def test_request_identity_is_not_cached_in_loaders(self):
        for uid, sid, message in ((7, 3, "first"), (8, 4, "second")):
            self.bound(uid, sid)[0].extract(message=message)
        self.assertEqual([(c["user_id"], c["session_id"], c["current_message"]) for c in self.provider.transport.calls],
                         [(7, 3, "first"), (8, 4, "second")])
        self.assertEqual(len(self.provider.loads), 2)
        self.assertTrue(all(c["recent_dialogue"] is None for c in self.provider.transport.calls))

    def test_unwired_provider_is_an_explicit_failure(self):
        loaders = RealModelLoaders(self.config)
        proxy = loaders.factories().bind(RequestContext(7, 3))[0]
        with self.assertRaises(ModelLoaderUnavailable): proxy.extract(message="offline")
        self.assertEqual(self.provider.loads, [])

    def test_wrong_profile_settings_rejected_before_provider_or_transport(self):
        for load, expected in ((self.loaders.load_extractor, self.config.extractor),
                               (self.loaders.load_recommender, self.config.recommender)):
            with self.assertRaises(DependencyConfigurationError): load(replace(expected, model="wrong"))
        self.assertEqual(self.provider.loads, [])
        self.assertEqual(self.provider.transport.calls, [])

    def test_unknown_or_unmapped_parameters_are_not_silently_ignored(self):
        for fields in (EXECUTION_FIELDS - {"timeout_seconds"}, EXECUTION_FIELDS | {"unconfirmed_option"}):
            with self.subTest(fields=fields):
                self.provider.mapped_fields = fields
                with self.assertRaises(DependencyConfigurationError): self.bound()[0].extract(message="offline")
        self.assertEqual(self.provider.transport.calls, [])

    def test_provider_declaration_mismatch_or_missing_function_is_rejected(self):
        self.provider.exports_settings = replace(self.config.extractor, output_protocol_version="wrong")
        with self.assertRaises(DependencyConfigurationError): self.bound()[0].extract(message="offline")
        for export in (None, {}, ProviderExports(self.config.extractor, EXECUTION_FIELDS)):
            bad = RealModelLoaders(self.config, lambda **kw: export)
            with self.assertRaises(DependencyConfigurationError): bad.factories().bind(RequestContext(7, 3))[0].extract(message="offline")
        self.assertEqual(self.provider.transport.calls, [])

    def test_no_hidden_history_or_temperature_override(self):
        extract = self.loaders.load_extractor(self.config.extractor).call
        with self.assertRaises(DependencyConfigurationError):
            extract(user_id=7, session_id=3, current_message="offline", recent_dialogue=[{"content": "history"}])
        generate = self.loaders.load_recommender(self.config.recommender).call
        for temperature in (True, None, 0.9):
            with self.subTest(temperature=temperature), self.assertRaises(DependencyConfigurationError):
                generate(prompt="p", system_prompt="s", temperature=temperature)
        self.assertEqual(self.provider.transport.calls, [])

    def test_extraction_error_never_becomes_empty_and_raw_does_not_escape(self):
        self.provider.transport.extract_result = {"status": "error", "source_text": "offline", "candidates": [],
            "current_request": None, "error_message": "PRIVATE fake error", "raw_parsed": {"private": "raw"}}
        with self.assertRaises(DependencyFailure) as caught: self.bound()[0].extract(message="offline")
        self.assertEqual(str(caught.exception), "extractor_dependency_failed")
        self.provider.transport.extract_result = None
        result = self.bound()[0].extract(message="offline")
        self.assertNotIn("raw_parsed", result)
        self.assertEqual(result["current_request"], {})

    def test_json_failure_wrapper_and_illegal_return_are_not_success(self):
        # No duplicate JSON parser: simulate the producer's parse-failure wrapper.
        self.provider.transport.llm_result = {"success": False, "content": None, "parsed": None, "error": "invalid JSON"}
        with self.assertRaises(DependencyFailure): self.bound()[1].generate(system_prompt="s", user_prompt="p")
        self.provider.transport.llm_result = {"success": True, "content": "[]", "parsed": [], "error": None}
        with self.assertRaises(RecommenderContractError): self.bound()[1].generate(system_prompt="s", user_prompt="p")
        self.provider.transport.extract_result = {"bad": "shape"}
        with self.assertRaises(ExtractorContractError): self.bound()[0].extract(message="offline")

    def test_only_parsed_is_delivered_to_existing_validation(self):
        parsed = {"recommendations": [{"movie_id": 42, "reason": "offline reason", "used_memory_ids": []}]}
        self.provider.transport.llm_result = {"success": True, "content": "not forwarded", "error": None, "parsed": parsed}
        output = self.bound()[1].generate(system_prompt="s", user_prompt="p")
        checked = validate_recommendations(output, strategy="no", candidates=[{"movie_id": 42}], memories=[])
        self.assertEqual(checked, parsed["recommendations"])
        self.assertEqual(output, parsed)
        self.provider.transport.llm_result["parsed"] = {"wrong_schema": []}
        output = self.bound()[1].generate(system_prompt="s", user_prompt="p")
        with self.assertRaises(RecommendationValidationError):
            validate_recommendations(output, strategy="no", candidates=[{"movie_id": 42}], memories=[])

    def test_unknown_errors_propagate_and_no_outer_retry(self):
        for error in (TypeError("PRIVATE"), NotImplementedError("PRIVATE")):
            self.provider.transport.error = error
            before = len(self.provider.transport.calls)
            with self.assertRaises(type(error)) as caught: self.bound()[1].generate(system_prompt="s", user_prompt="p")
            self.assertIs(caught.exception, error)
            self.assertEqual(len(self.provider.transport.calls), before + 1)


class RealLoaderHTTPTests(unittest.TestCase):
    setUpClass = classmethod(binding.RequestDependencyBindingTests.setUpClass.__func__)
    post = binding.RequestDependencyBindingTests.post
    row = binding.RequestDependencyBindingTests.row

    def setUp(self):
        binding.RequestDependencyBindingTests.setUp(self)
        self.provider = FakeModuleProvider()
        self.loaders = RealModelLoaders(self.real_config, self.provider)
        # Test-side injection only; default app construction remains Mock.
        self.runtime.dependencies = self.loaders.factories()

    def test_completed_replay_does_not_enter_provider_or_transport(self):
        first = self.post()
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(self.row()["status"], "completed")
        loads, calls = self.provider.loads[:], self.provider.transport.calls[:]
        self.provider.errors = {"extractor": RuntimeError("must not load"), "recommender": RuntimeError("must not load")}
        again = self.post()
        self.assertEqual(again.json(), first.json())
        self.assertEqual(again.status_code, 200)
        self.assertEqual(self.provider.loads, loads)
        self.assertEqual(self.provider.transport.calls, calls)

    def test_nonchat_routes_do_not_enter_provider(self):
        created = self.client.post("/api/v1/sessions", json={"user_id": 7, "request_id": "loader-session"})
        self.assertEqual(created.status_code, 201)
        for path in ("/api/v1/health", "/api/v1/sessions?user_id=7", f"/api/v1/sessions/{self.sid}?user_id=7",
                     f"/api/v1/sessions/{self.sid}/messages?user_id=7", "/api/v1/users/7/memories"):
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.patch("/api/v1/memories/999", json={"user_id": 7, "fields": {"seen": "yes"}}).status_code, 404)
        self.assertEqual(self.client.delete("/api/v1/memories/999?user_id=7").status_code, 404)
        self.assertEqual(self.client.post(f"/api/v1/sessions/{self.sid}/end", json={"user_id": 7}).status_code, 200)
        self.assertEqual(self.provider.loads, [])
        self.assertEqual(self.provider.transport.calls, [])

    def test_http_new_request_maps_identity_and_excludes_raw_from_storage(self):
        response = self.post()
        self.assertEqual(response.status_code, 200, response.text)
        extraction = self.provider.transport.calls[0]
        self.assertEqual((extraction["user_id"], extraction["session_id"], extraction["current_message"], extraction["recent_dialogue"]),
            (7, self.sid, self.request["message"], None))
        self.assertEqual([op for op, _ in self.provider.loads], ["extractor", "recommender"])
        messages = self.runtime.run_sync(lambda r: r.store.get_messages(7, self.sid))
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
        self.assertNotIn("raw_parsed", str(messages))
        self.assertNotIn("evaluation metadata", response.text)

    def _failure(self, operation):
        from strategy_recommendation.api import runtime as runtime_module
        self.provider.errors[operation] = RuntimeError("PRIVATE initialization failure")
        connections = []
        connect = runtime_module.connect
        def recording_connect(*args):
            connection = connect(*args)
            connections.append(connection)
            return connection
        with patch.object(runtime_module, "connect", side_effect=recording_connect):
            response = self.post()
        self.assertEqual((response.status_code, response.json()["code"]), (500, "chat_turn_error"))
        self.assertNotIn("PRIVATE", response.text)
        self.assertEqual(self.row()["status"], "failed")
        self.assertEqual(len(connections), 1)
        with self.assertRaises(sqlite3.ProgrammingError): connections[0].execute("SELECT 1")
        before = self.provider.loads[:]
        self.assertEqual(self.post().json()["code"], "request_failed")
        self.assertEqual(self.provider.loads, before)
        self.assertEqual(self.client.post("/api/v1/sessions", json={"user_id": 7, "request_id": "after-loader-error"}).status_code, 201)
        ids = self.runtime.run_sync(lambda r: [row[0] for row in r.store.conn.execute("SELECT request_id FROM turn_requests")])
        self.assertEqual(ids, [self.request["request_id"]])

    def test_extractor_loader_failure_safely_finishes_and_releases_resources(self):
        self._failure("extractor")

    def test_recommender_loader_failure_safely_finishes_and_releases_resources(self):
        self._failure("recommender")

    def test_unwired_provider_does_not_silently_fall_back_to_mock(self):
        self.runtime.dependencies = RealModelLoaders(self.real_config).factories()
        response = self.post()
        self.assertEqual(response.json()["code"], "chat_turn_failed")
        self.assertEqual(self.row()["status"], "failed")
        self.assertEqual(self.provider.loads, [])
