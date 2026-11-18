"""No producer imports, credentials, third-party dependency imports or network."""
from copy import deepcopy
from dataclasses import asdict, replace
from importlib import metadata
from importlib.machinery import PathFinder
import importlib.util
import builtins
import contextlib
import io
import json
import os
from pathlib import Path
import socket
import struct
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from strategy_recommendation.api import real_preflight as subject
from strategy_recommendation.api.dependency_binding import (
    ModelSettings, RealDependencyConfig, recommendation_prompt_digest,
)
from strategy_recommendation.api.fixed_source_provider import (
    SOURCE_COMMIT, SOURCE_HASHES, FixedSourceProvider,
)
from strategy_recommendation.request_coordinator import ExecutionConfig
from strategy_recommendation.api.safe_transport import TransportPolicy
from strategy_recommendation.api.transport_binding import approved_real_configuration, API_URL

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {"requests": "2.34.2", "python-dotenv": "1.2.4",
            "charset-normalizer": "3.5.2", "urllib3": "2.8.0",
            "idna": "3.20", "certifi": "2026.10.19"}
PRODUCER_NAMES = ("src.memory_extractor", "src.memory_extractor.extractor",
                  "src.memory_extractor.llm_utils")


class RealPreflightTests(unittest.TestCase):
    def setUp(self):
        if any(name in sys.modules for name in PRODUCER_NAMES):
            self.fail("run preflight tests without producer module caches")
        self.policy = TransportPolicy((API_URL,))
        self.config = approved_real_configuration(self.policy)
        self.execution = ExecutionConfig(3, 31, 1, 10, self.config.profile)

    def call(self, **changes):
        arguments = {
            "repo_root": ROOT, "config": self.config, "execution": self.execution,
            "expected_dependency_versions": EXPECTED,
            "expected_python": tuple(sys.version_info[:3]),
            "expected_bits": struct.calcsize("P") * 8,
            "transport_policy": self.policy,
        }
        arguments.update(changes)
        return subject.preflight_real_dependencies(**arguments)

    def reject(self, code, **changes):
        with self.assertRaises(subject.RealPreflightError) as caught:
            self.call(**changes)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), code)
        self.assertTrue(caught.exception.__suppress_context__ or
                        caught.exception.__context__ is None)
        return caught.exception

    def test_actual_fixed_sources_metadata_and_configuration_pass(self):
        before = {name: sys.modules.get(name) for name in PRODUCER_NAMES}
        inputs = deepcopy((asdict(self.config), asdict(self.execution)))
        report = self.call()
        self.assertEqual(report["status"], "static_preflight_passed")
        self.assertEqual(report["source_files_verified"], 4)
        self.assertEqual(report["source_commit"], SOURCE_COMMIT)
        self.assertEqual(report["dependency_versions"], EXPECTED)
        self.assertEqual(report["profile"], self.execution.dependency_profile)
        self.assertEqual(report["model_availability"], "not_checked")
        self.assertEqual(report["contract_approval"], "not_checked")
        self.assertEqual(report["real_activation"], "not_performed")
        self.assertEqual(before, {name: sys.modules.get(name) for name in PRODUCER_NAMES})
        self.assertEqual(inputs, (asdict(self.config), asdict(self.execution)))
        json.dumps(report)

    def test_missing_source_is_rejected_without_creating_any_files(self):
        with TemporaryDirectory(prefix="preflight_missing_") as temporary:
            root = Path(temporary)
            self.reject("source_verification_failed", repo_root=root)
            self.assertEqual(list(root.iterdir()), [])

    def test_tampered_source_is_rejected_without_repair(self):
        with TemporaryDirectory(prefix="preflight_tamper_") as temporary:
            root = Path(temporary)
            for relative, _ in SOURCE_HASHES:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as output:
                    output.write((ROOT / relative).read_bytes())
            target = root / "src/memory_extractor/extractor.py"
            target.write_bytes(target.read_bytes() + b"\n# synthetic tamper\n")
            before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            self.reject("source_verification_failed", repo_root=root)
            self.assertEqual(before, {p: p.read_bytes() for p in root.rglob("*") if p.is_file()})

    def test_path_escape_is_rejected_by_existing_provider_boundary(self):
        original = Path.resolve
        target = ROOT / "src/memory_extractor/extractor.py"
        def resolve(path, *args, **kwargs):
            if path == target:
                return ROOT.parent / "synthetic-outside-source.py"
            return original(path, *args, **kwargs)
        with patch.object(Path, "resolve", autospec=True, side_effect=resolve):
            self.reject("source_verification_failed")

    def test_foreign_or_missing_module_specs_are_rejected_without_import(self):
        original = PathFinder.find_spec
        for replacement in (None, SimpleNamespace(
                origin=str(ROOT / "foreign.py"), loader=None)):
            def find(name, path=None, target=None):
                if name == "src.memory_extractor.llm_utils":
                    return replacement
                return original(name, path, target)
            with self.subTest(spec=replacement), patch.object(
                    PathFinder, "find_spec", side_effect=find):
                self.reject("module_resolution_failed")

    def test_foreign_and_originless_cache_entries_are_rejected(self):
        name = "src.memory_extractor.llm_utils"
        for origin in (None, str(ROOT / "foreign.py")):
            fake = ModuleType(name)
            fake.__file__ = str(ROOT / "src/memory_extractor/llm_utils.py")
            fake.__spec__ = SimpleNamespace(origin=origin)
            with self.subTest(origin=origin), patch.dict(sys.modules, {name: fake}):
                self.reject("module_resolution_failed")
        self.assertNotIn(name, sys.modules)

    def test_cached_package_search_path_pollution_is_rejected(self):
        name = "src.memory_extractor"
        fake = ModuleType(name)
        fake.__file__ = str(ROOT / "src/memory_extractor/__init__.py")
        fake.__spec__ = SimpleNamespace(origin=fake.__file__)
        fake.__path__ = [str(ROOT / "foreign")]
        with patch.dict(sys.modules, {name: fake}):
            self.reject("module_resolution_failed")
        self.assertNotIn(name, sys.modules)

    def test_project_package_shadowing_is_rejected(self):
        original = PathFinder.find_spec
        def find(name, path=None, target=None):
            if name == "strategy_recommendation":
                return SimpleNamespace(origin=str(ROOT / "foreign/__init__.py"),
                                       loader=None)
            return original(name, path, target)
        with patch.object(PathFinder, "find_spec", side_effect=find):
            self.reject("module_resolution_failed")

    def test_missing_dependency_uses_fixed_safe_code(self):
        with patch.object(subject.metadata, "version",
                          side_effect=metadata.PackageNotFoundError("synthetic private")):
            self.reject("dependency_missing")

    def test_every_dependency_version_is_checked(self):
        for package in EXPECTED:
            with self.subTest(package=package), patch.object(
                    subject.metadata, "version",
                    side_effect=lambda name: "0.0" if name == package else EXPECTED[name]):
                self.reject("dependency_version_mismatch")

    def test_python_and_architecture_mismatch_are_rejected(self):
        self.reject("python_mismatch", expected_python=(0, 0, 0))
        self.reject("python_mismatch", expected_bits=64 if struct.calcsize("P") == 4 else 32)

    def test_missing_or_malformed_expectations_are_rejected(self):
        for changes in (
            {"expected_dependency_versions": {}}, {"expected_bits": True},
            {"expected_python": (3, 13)}, {"repo_root": Path("relative")},
            {"expected_dependency_versions": {**EXPECTED, "requests": None}},
        ):
            with self.subTest(changes=tuple(changes)):
                self.reject("invalid_preflight_input", **changes)

    def test_missing_configuration_and_illegal_fields_are_rejected(self):
        self.reject("invalid_real_configuration", config={})
        for name, value in (("temperature", True), ("max_attempts", 4),
                            ("timeout_seconds", 0), ("max_tokens", "8192"),
                            ("output_protocol_version", ""), ("call_policy_version", ""),
                            ("model", "synthetic-private-model"), ("source_revision", "wrong")):
            forged = deepcopy(self.config)
            object.__setattr__(forged.extractor, name, value)
            with self.subTest(field=name):
                self.reject("invalid_real_configuration", config=forged)

    def test_missing_model_field_is_rejected_without_echo(self):
        forged = deepcopy(self.config)
        object.__delattr__(forged.extractor, "model")
        self.reject("invalid_real_configuration", config=forged)

    def test_prompt_digest_drift_is_rejected_not_rebuilt(self):
        before = asdict(self.config)
        with patch("strategy_recommendation.api.dependency_binding.recommendation_prompt_digest",
                   return_value="0" * 64):
            self.reject("invalid_real_configuration")
        self.assertEqual(before, asdict(self.config))

    def test_wrong_prompt_revision_is_rejected(self):
        forged = replace(self.config, recommender=replace(
            self.config.recommender, prompt_revision="wrong"))
        self.reject("invalid_real_configuration", config=forged)

    def test_execution_profile_mismatch_is_not_fixed(self):
        execution = replace(self.execution, dependency_profile="wrong-private-profile")
        self.reject("execution_profile_mismatch", execution=execution)
        self.assertEqual(execution.dependency_profile, "wrong-private-profile")

    def test_arbitrary_policy_labels_rejected_without_echo_or_authorizing_real(self):
        config = replace(self.config, extractor=replace(
            self.config.extractor, output_protocol_version="synthetic-private-label"))
        execution = replace(self.execution, dependency_profile=config.profile)
        caught = self.reject("invalid_real_configuration", config=config, execution=execution)
        self.assertNotIn("synthetic-private-label", str(caught))
        report = self.call()
        self.assertNotIn("synthetic-private-label", json.dumps(report))
        self.assertEqual(report["contract_approval"], "not_checked")
        self.assertEqual(report["model_availability"], "not_checked")

    def test_missing_transport_policy_is_rejected(self):
        self.reject("invalid_real_configuration", transport_policy=None)

    def test_mismatched_transport_policy_is_rejected(self):
        changed = replace(self.policy, proxy_mode="explicit",
                          approved_proxy="http://proxy.example.invalid:8080")
        self.reject("invalid_real_configuration", transport_policy=changed)

    def test_no_import_environment_socket_dotenv_or_provider_execution(self):
        original_import = builtins.__import__
        attempts = []
        def guarded(name, *args, **kwargs):
            if name.startswith(("src.memory_extractor", "memory_extractor", "requests", "dotenv")):
                attempts.append(name)
                raise AssertionError("forbidden dependency import")
            return original_import(name, *args, **kwargs)
        with patch("builtins.__import__", side_effect=guarded), \
                patch("importlib.import_module", side_effect=AssertionError("dynamic import")) as importer, \
                patch.object(os.environ, "get", side_effect=AssertionError("environment")) as environment, \
                patch.object(os, "getenv", side_effect=AssertionError("environment")) as getenv, \
                patch.object(socket, "create_connection", side_effect=AssertionError("network")) as network, \
                patch.object(socket.socket, "connect", side_effect=AssertionError("network")) as connect, \
                patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS")) as dns, \
                patch.object(FixedSourceProvider, "__call__", side_effect=AssertionError("execution")) as execution, \
                patch.object(subject.metadata, "version", side_effect=EXPECTED.__getitem__):
            report = self.call()
        self.assertEqual(report["status"], "static_preflight_passed")
        self.assertEqual(attempts, [])
        for spy in (importer, environment, getenv, network, connect, dns, execution):
            spy.assert_not_called()
        self.assertFalse(any(name in sys.modules for name in PRODUCER_NAMES))

    def test_module_import_has_no_model_dependency_side_effect(self):
        original_import = builtins.__import__
        def guarded(name, *args, **kwargs):
            if name.startswith(("src.memory_extractor", "memory_extractor", "requests", "dotenv")):
                raise AssertionError("forbidden dependency import")
            return original_import(name, *args, **kwargs)
        name = "strategy_recommendation.api._preflight_import_probe"
        spec = importlib.util.spec_from_file_location(name, subject.__file__)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {name: module}), \
                patch("builtins.__import__", side_effect=guarded), \
                patch.object(os.environ, "get", side_effect=AssertionError("environment")), \
                patch.object(socket, "create_connection", side_effect=AssertionError("network")):
            spec.loader.exec_module(module)
        self.assertFalse(any(name in sys.modules for name in PRODUCER_NAMES))

    def test_internal_error_is_safe_and_silent(self):
        output = io.StringIO()
        with patch.object(subject.metadata, "version", side_effect=RuntimeError(
                "Authorization synthetic-private-user-message")), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            error = self.reject("preflight_internal_error")
        self.assertEqual(output.getvalue(), "")
        self.assertNotIn("Authorization", str(error))
        self.assertNotIn("synthetic-private", str(error))
