"""Pinned-source verification and dependency-gated real business logic tests.

Producer imports require installed requests/python-dotenv. Missing dependencies
skip those tests rather than substituting SDK modules or installing packages.
When enabled, real producer functions run only with blocked dotenv, a virtual
credential and intercepted HTTP. No test_run.py execution.
"""
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import replace
import hashlib
import importlib
from importlib import metadata
import json
import os
from pathlib import Path
import sqlite3
import socket
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch, Mock

from fastapi.testclient import TestClient
from strategy_recommendation.api.app import create_app
from strategy_recommendation.api.config import AppConfig
from strategy_recommendation.api.dependency_binding import (
    DependencyConfigurationError, RealDependencyConfig, recommendation_prompt_digest,
)
from strategy_recommendation.api.fixed_source_provider import (
    FixedSourceProvider, ModelDependenciesUnavailable, SOURCE_COMMIT, SOURCE_HASHES,
)
from strategy_recommendation.api.real_loaders import RealModelLoaders
from strategy_recommendation.api.safe_transport import TransportPolicy, SafeTransportFactory, SafePost
from strategy_recommendation.api.transport_binding import approved_real_configuration, API_URL
import io
from strategy_recommendation.adapters.real_extractor import RequestContext, ExtractorContractError
from strategy_recommendation.chat_turn import DependencyFailure
from strategy_recommendation.request_coordinator import ExecutionConfig
from strategy_recommendation.validation import RecommendationValidationError, validate_recommendations
import test_api_infrastructure as infrastructure
import test_request_dependency_binding as binding

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("src", "src.memory_extractor", "src.memory_extractor.llm_utils", "src.memory_extractor.extractor")


POLICY = TransportPolicy((API_URL,))

def candidate_config():
    return approved_real_configuration(POLICY)


def dependencies_available():
    for distribution in ("requests", "python-dotenv"):
        try: metadata.version(distribution)
        except metadata.PackageNotFoundError: return False
    return True


class FixedSourceVerificationTests(unittest.TestCase):
    def setUp(self):
        self.config = candidate_config()
        self.provider = FixedSourceProvider(ROOT, self.config, SafeTransportFactory(POLICY))

    def test_manifest_sources_match_without_import(self):
        before = {name: sys.modules.get(name) for name in NAMES}
        self.provider.validate_sources()
        for relative, expected in SOURCE_HASHES:
            self.assertEqual(hashlib.sha256((ROOT / relative).read_bytes()).hexdigest(), expected)
        self.assertEqual({name: sys.modules.get(name) for name in NAMES}, before)

    def test_factory_and_binding_do_not_import_or_read_environment_or_network(self):
        with patch("importlib.import_module", side_effect=AssertionError("unexpected import")) as importer, \
                patch.object(os.environ, "get", side_effect=AssertionError("unexpected environment")) as environment, \
                patch.object(socket, "create_connection", side_effect=AssertionError("unexpected network")) as network:
            provider = FixedSourceProvider(ROOT, self.config, SafeTransportFactory(POLICY))
            factories = RealModelLoaders(self.config, provider).factories()
            factories.bind(RequestContext(7, 3))
        importer.assert_not_called()
        environment.assert_not_called()
        network.assert_not_called()

    def test_missing_dependency_fails_before_import_without_fallback(self):
        with patch("importlib.metadata.version", side_effect=metadata.PackageNotFoundError), \
                patch("importlib.import_module", side_effect=AssertionError("unexpected import")) as importer:
            with self.assertRaises(ModelDependenciesUnavailable) as caught:
                self.provider(operation="extractor", settings=self.config.extractor)
        self.assertEqual(str(caught.exception), "model_dependencies_unavailable")
        importer.assert_not_called()

    def test_wrong_settings_operation_and_declared_source_are_rejected(self):
        with patch("importlib.import_module", side_effect=AssertionError("unexpected import")) as importer:
            for operation, settings in (("unknown", self.config.extractor),
                    ("extractor", replace(self.config.extractor, source_revision="wrong"))):
                with self.subTest(operation=operation), self.assertRaises(DependencyConfigurationError):
                    self.provider(operation=operation, settings=settings)
            for field, value in (("model", "wrong-model"), ("source_revision", "wrong-source"),
                                 ("prompt_revision", "wrong-prompt")):
                config = replace(self.config, extractor=replace(self.config.extractor, **{field: value}))
                with self.subTest(field=field), self.assertRaises(DependencyConfigurationError):
                    FixedSourceProvider(ROOT, config, SafeTransportFactory(POLICY))(operation="extractor", settings=config.extractor)
        importer.assert_not_called()

    def test_foreign_or_originless_cached_module_is_rejected_before_dependency_loading(self):
        for filename, origin in ((str(ROOT / "foreign.py"), str(ROOT / "foreign.py")),
                                 (str(ROOT / "src/memory_extractor/llm_utils.py"), None)):
            module = ModuleType(NAMES[2])
            module.__file__ = filename
            module.__spec__ = SimpleNamespace(origin=origin)
            with patch.dict(sys.modules, {NAMES[2]: module}), \
                    patch("importlib.metadata.version", side_effect=AssertionError("too late")), \
                    patch("importlib.import_module", side_effect=AssertionError("unexpected import")):
                with self.assertRaises(DependencyConfigurationError):
                    self.provider(operation="recommender", settings=self.config.recommender)

    def test_tampered_source_is_rejected_in_isolated_temporary_copy(self):
        with TemporaryDirectory(prefix="source_verify_") as directory:
            root = Path(directory)
            for relative, _ in SOURCE_HASHES:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT / relative).read_bytes())
            provider = FixedSourceProvider(root, self.config, SafeTransportFactory(POLICY))
            provider.validate_sources()
            path = root / "src/memory_extractor/llm_utils.py"
            path.write_bytes(path.read_bytes() + b"\n# temporary tamper probe\n")
            with self.assertRaises(DependencyConfigurationError): provider.validate_sources()

    def test_dependency_failure_finishes_real_request_and_closes_connection(self):
        with TemporaryDirectory(prefix="source_missing_dependencies_") as directory:
            config = AppConfig(Path(directory) / "memory.db", ROOT / "data/movie_matching/redial_v33.db",
                ExecutionConfig(3, 31, 1, 10, self.config.profile))
            app = create_app(config, movie_module=infrastructure.fresh_movie_module(),
                dependencies=RealModelLoaders(self.config, self.provider).factories())
            with TestClient(app, raise_server_exceptions=False) as client:
                runtime = app.state.runtime
                sid = runtime.run_sync(lambda r: r.store.start_session(7, "create"))
                from strategy_recommendation.api import runtime as runtime_module
                connections = []
                connect = runtime_module.connect
                def record(*args):
                    connection = connect(*args)
                    connections.append(connection)
                    return connection
                request = dict(user_id=7, session_id=sid, request_id="no-dependencies", strategy="no", message="synthetic")
                with patch("importlib.metadata.version", side_effect=metadata.PackageNotFoundError), \
                        patch("importlib.import_module", side_effect=AssertionError("producer import forbidden")), \
                        patch.object(runtime_module, "connect", side_effect=record):
                    response = client.post("/api/v1/chat", json=request)
                self.assertEqual((response.status_code, response.json()["code"]), (500, "chat_turn_failed"))
                self.assertEqual(len(connections), 1)
                with self.assertRaises(sqlite3.ProgrammingError): connections[0].execute("SELECT 1")
                state = runtime.run_sync(lambda r: r.store.conn.execute(
                    "SELECT status FROM turn_requests WHERE request_id='no-dependencies'").fetchone()[0])
                self.assertEqual(state, "failed")
                self.assertEqual(client.post("/api/v1/sessions", json={"user_id": 7, "request_id": "after"}).status_code, 201)


@unittest.skipUnless(dependencies_available(), "requests/python-dotenv absent; real producer imports not executed")
class FixedSourceBusinessLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.movie_module = infrastructure.fresh_movie_module()

    def setUp(self):
        self.stack = ExitStack()
        original_modules = {name: sys.modules[name] for name in NAMES if name in sys.modules}
        def restore_modules():
            for name in reversed(NAMES):
                if name in original_modules: sys.modules[name] = original_modules[name]
                else: sys.modules.pop(name, None)
        self.addCleanup(restore_modules)
        self.addCleanup(self.stack.close)
        # No system credential is read, even when real producer initialization runs.
        self.stack.enter_context(patch.object(os.environ, "get",
            side_effect=lambda key, default=None: "offline-virtual-credential" if key == "DEEPSEEK_API_KEY" else default))
        self.stack.enter_context(patch("socket.create_connection", side_effect=AssertionError("network forbidden")))
        self.stack.enter_context(patch("socket.socket.connect", side_effect=AssertionError("network forbidden")))
        self.stack.enter_context(patch("dotenv.load_dotenv", return_value=False))
        self.requests = importlib.import_module("requests")
        self.calls = []
        self.mode = "success"
        self.message = "I like comedy."
        self.packet = {"status": "ok", "source_text": self.message, "current_request": None,
            "candidates": [{"intent": "assert", "about": "self", "layer": "long", "type": "genre",
                "value": "comedy", "seen": "unknown", "sentiment": "like", "strength": "medium", "evidence": "like comedy"}]}
        def post(url, *, headers, data, timeout):
            body = json.loads(data)
            self.calls.append({"url": url, "body": body, "timeout": timeout})
            if self.mode == "http_error": return SimpleNamespace(status_code=503)
            if self.mode == "invalid_json": content = "{invalid json"
            elif body["messages"][0]["content"].startswith("You recommend"):
                prompt = json.loads(body["messages"][-1]["content"])
                mid = 999999999 if self.mode == "invalid_movie" else prompt["candidates"][0]["movie_id"]
                used = [999999] if self.mode == "invalid_memory" else []
                content = json.dumps({"recommendations": [{"movie_id": mid, "reason": "synthetic", "used_memory_ids": used}]})
            else: content = json.dumps(self.packet)
            response = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}
            return SimpleNamespace(status_code=200, json=lambda: deepcopy(response))
        # The producer must never use requests.post; intercept only the safe
        # transport's actual bottom adapter, after PreparedRequest validation.
        self.post = Mock(side_effect=post)
        self.adapter_calls = []
        self.factory_calls = []
        self.session_instances = []
        self.post_instances = []
        owner = self
        class FakeAdapter(self.requests.adapters.BaseAdapter):
            def send(self, request, **kwargs):
                if (request.url != API_URL or request.method != "POST"
                        or kwargs != {"stream": False, "timeout": (120, 120),
                                      "verify": True, "cert": None, "proxies": {}}
                        or request.headers.get("Cookie") is not None):
                    raise BaseException("unsafe_fake_adapter_arguments")
                owner.adapter_calls.append({"url": request.url, "timeout": kwargs["timeout"]})
                packet = owner.post(request.url,
                    headers={"Authorization": request.headers["Authorization"],
                             "Content-Type": request.headers["Content-Type"]},
                    data=request.body, timeout=kwargs["timeout"][1])
                response = owner.requests.Response()
                response.status_code = packet.status_code
                response.url = request.url
                response.request = request
                response._content = b"{}"
                response.raw = io.BytesIO(b"{}")
                if packet.status_code == 200:
                    response.json = packet.json
                return response
            def close(self):
                pass
        class LocalSession(self.requests.Session):
            def __init__(self):
                super().__init__()
                self.closed = False
                owner.session_instances.append(self)
            def close(self):
                self.closed = True
                super().close()
        def safe_create(factory):
            owner.factory_calls.append(factory.policy.digest)
            post = SafePost(factory.policy, session_factory=LocalSession,
                            adapter_factory=FakeAdapter)
            owner.post_instances.append(post)
            return post
        self.stack.enter_context(patch.object(SafeTransportFactory, "create", safe_create))
        self.config = candidate_config()
        self.provider = FixedSourceProvider(ROOT, self.config, SafeTransportFactory(POLICY))
        self.factories = RealModelLoaders(self.config, self.provider).factories()
        self.temp = self.stack.enter_context(TemporaryDirectory(prefix="fixed_business_"))
        app_config = AppConfig(Path(self.temp) / "memory.db", ROOT / "data/movie_matching/redial_v33.db",
            ExecutionConfig(3, 31, 1, 10, self.config.profile))
        self.app = create_app(app_config, movie_module=self.movie_module, dependencies=self.factories)
        self.client = self.stack.enter_context(TestClient(self.app, raise_server_exceptions=False))
        self.runtime = self.app.state.runtime
        self.sid = self.runtime.run_sync(lambda r: r.store.start_session(7, "new"))
        self.request = dict(user_id=7, session_id=self.sid, request_id="fixed-1", strategy="no", message=self.message)

    def test_app_and_nonchat_operations_do_not_import_producer(self):
        self.assertFalse(any(name in sys.modules for name in NAMES[2:]))
        self.assertEqual(self.client.get(f"/api/v1/sessions/{self.sid}/messages?user_id=7").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/users/7/memories").status_code, 200)
        self.assertEqual(self.calls, [])
        self.assertFalse(any(name in sys.modules for name in NAMES[2:]))

    def test_real_extractor_and_recommender_parameters(self):
        result = self.client.post("/api/v1/chat", json=self.request)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(len(self.calls), 2)
        for call in self.calls:
            self.assertEqual((call["body"]["model"], call["body"]["max_tokens"], call["body"]["temperature"], call["timeout"]),
                             ("deepseek-chat", 8192, 0.0, 120))
        self.assertIn(self.message, self.calls[0]["body"]["messages"][-1]["content"])
        self.assertNotIn("历史对话上下文", self.calls[0]["body"]["messages"][-1]["content"])

    def test_all_strategies_use_same_extraction_input(self):
        prompts = []
        for strategy in ("no", "all", "selective"):
            response = self.client.post("/api/v1/chat", json={**self.request, "request_id": strategy, "strategy": strategy})
            self.assertEqual(response.status_code, 200, response.text)
            prompts.append(self.calls[-2]["body"]["messages"])
        self.assertEqual(prompts, [prompts[0]] * 3)

    def test_empty_extraction_remains_success(self):
        self.packet.update(status="empty", candidates=[])
        self.assertEqual(self.client.post("/api/v1/chat", json=self.request).status_code, 200)

    def test_real_json_failure_uses_at_most_three_total_attempts(self):
        self.mode = "invalid_json"
        response = self.client.post("/api/v1/chat", json=self.request)
        self.assertEqual(response.json()["code"], "chat_turn_failed")
        self.assertEqual(len(self.calls), 3)

    def test_model_http_failure_uses_at_most_three_attempts(self):
        self.mode = "http_error"
        self.assertEqual(self.client.post("/api/v1/chat", json=self.request).json()["code"], "chat_turn_failed")
        self.assertEqual(len(self.calls), 3)

    def test_real_physical_repairs_and_raw_parsed_are_distinct(self):
        candidate = self.packet["candidates"][0]
        del candidate["strength"]
        candidate.update(type="movie", value="Synthetic Film", movie_title="Synthetic Film", layer="long")
        exports = self.provider(operation="extractor", settings=self.config.extractor)
        payload = exports.extract_memories(7, self.sid, self.message, recent_dialogue=None)
        self.assertEqual(payload["candidates"][0]["strength"], "medium")
        self.assertEqual(payload["candidates"][0]["layer"], "event")
        self.assertNotIn("strength", payload["raw_parsed"]["candidates"][0])
        self.assertEqual(payload["raw_parsed"]["candidates"][0]["layer"], "long")
        output = self.factories.bind(RequestContext(7, self.sid))[0].extract(message=self.message)
        self.assertNotIn("raw_parsed", output)

    def test_illegal_candidate_is_not_silently_successful(self):
        self.packet["candidates"] = [None]
        with self.assertRaises(ExtractorContractError):
            self.factories.bind(RequestContext(7, self.sid))[0].extract(message=self.message)

    def test_real_parsed_recommendations_still_fail_validation(self):
        for mode in ("invalid_movie", "invalid_memory"):
            self.mode = mode
            response = self.client.post("/api/v1/chat", json={**self.request, "request_id": mode})
            self.assertEqual(response.json()["code"], "chat_turn_failed")

    def test_completed_replay_has_zero_additional_model_calls_and_no_raw_response(self):
        first = self.client.post("/api/v1/chat", json=self.request)
        self.assertEqual(first.status_code, 200, first.text)
        before = deepcopy(self.calls)
        again = self.client.post("/api/v1/chat", json=self.request)
        self.assertEqual(again.json(), first.json())
        self.assertEqual(self.calls, before)
        self.assertNotIn("raw_parsed", first.text)
        self.assertNotIn("offline-virtual-credential", first.text)
        messages = self.runtime.run_sync(lambda r: r.store.get_messages(7, self.sid))
        self.assertNotIn("raw_parsed", str(messages))
