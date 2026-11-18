"""Credential-free static gate, deliberately NOT connected to app lifespan.

This checks trusted local project code and caller-supplied expectations. It does
not authorize Real mode, attest arbitrary callables/import hooks, inspect secrets,
or test a model/transport. Never call FixedSourceProvider.__call__ here.
"""
from collections.abc import Mapping
from dataclasses import replace
from importlib import metadata
from importlib.machinery import PathFinder, SourceFileLoader
from pathlib import Path
import struct
import sys
from types import ModuleType

from .safe_transport import TransportPolicy, SafeTransportFactory
from ..request_coordinator import ExecutionConfig
from .dependency_binding import DependencyConfigurationError, RealDependencyConfig
from .fixed_source_provider import (
    FixedSourceProvider, SOURCE_COMMIT, SOURCE_HASHES, _MODULE_PATHS,
)

DEPENDENCIES = ("requests", "python-dotenv", "charset-normalizer",
                "urllib3", "idna", "certifi")
_CODES = frozenset({
    "invalid_preflight_input", "invalid_real_configuration",
    "execution_profile_mismatch", "source_verification_failed",
    "module_resolution_failed", "dependency_missing",
    "dependency_version_mismatch", "python_mismatch", "preflight_internal_error",
})


class RealPreflightError(RuntimeError):
    """Only fixed codes leave this boundary; never echo exceptions or inputs."""

    def __init__(self, code):
        self.code = code if code in _CODES else "preflight_internal_error"
        super().__init__(self.code)


def _resolution(provider):
    # Reuse the provider's existing cached origin/file checks without importing.
    provider._validate_cache()
    paths = dict(_MODULE_PATHS)
    paths["strategy_recommendation"] = "src/strategy_recommendation/__init__.py"
    locations = {}
    for name, relative in paths.items():
        expected = provider._path(relative)
        parent = name.rpartition(".")[0]
        search = locations[parent] if parent else sys.path
        # util.find_spec(qualified_name) imports parents; PathFinder with explicit
        # locations does not. Custom meta_path finders are intentionally not run.
        spec = PathFinder.find_spec(name, search)
        if (spec is None or not isinstance(spec.origin, str)
                or Path(spec.origin).resolve() != expected
                or type(spec.loader) is not SourceFileLoader):
            raise RealPreflightError("module_resolution_failed")
        if spec.submodule_search_locations is not None:
            found = tuple(Path(p).resolve() for p in spec.submodule_search_locations)
            if found != (expected.parent,):
                raise RealPreflightError("module_resolution_failed")
            locations[name] = spec.submodule_search_locations
        if name in sys.modules:
            module = sys.modules[name]
            if (not isinstance(module, ModuleType)
                    or not isinstance(getattr(module, "__file__", None), str)
                    or Path(module.__file__).resolve() != expected
                    or getattr(getattr(module, "__spec__", None), "origin", None) != spec.origin):
                raise RealPreflightError("module_resolution_failed")
            if name in locations:
                cached = getattr(module, "__path__", ())
                if tuple(Path(p).resolve() for p in cached) != (expected.parent,):
                    raise RealPreflightError("module_resolution_failed")


def preflight_real_dependencies(
    repo_root: Path,
    config: RealDependencyConfig,
    execution: ExecutionConfig,
    *,
    expected_dependency_versions: Mapping[str, str],
    expected_python: tuple[int, int, int],
    expected_bits: int,
    transport_policy: TransportPolicy | None = None,
) -> dict:
    """Return a static report or raise RealPreflightError, with no repair/import.

    Versions are exact caller-supplied deployment expectations, NOT an assertion
    of member-3 approval. No dependency is imported to inspect its version.
    Existing v2 profile/Prompt algorithms and provider checks remain authoritative.
    Failure never changes mode or reconstructs a mismatched execution profile.
    """
    try:
        return _preflight(repo_root, config, execution,
                          expected_dependency_versions, expected_python, expected_bits, transport_policy)
    except RealPreflightError:
        raise
    except Exception:
        # Pure preflight boundary: unknown inspection/configuration failures are
        # rejected, never accepted or exposed. Business exception policy is unchanged.
        raise RealPreflightError("preflight_internal_error") from None


def _preflight(repo_root, config, execution, versions, python, bits, policy):
    if (not isinstance(repo_root, Path) or not repo_root.is_absolute()
            or not isinstance(versions, Mapping) or set(versions) != set(DEPENDENCIES)
            or any(not isinstance(value, str) or not value.strip() or len(value) > 64
                   for value in versions.values())
            or type(python) is not tuple or len(python) != 3
            or any(type(value) is not int or value < 0 for value in python)
            or type(bits) is not int or bits not in (32, 64)):
        raise RealPreflightError("invalid_preflight_input")
    if (type(config) is not RealDependencyConfig or type(execution) is not ExecutionConfig
            or type(policy) is not TransportPolicy):
        raise RealPreflightError("invalid_real_configuration")
    try:
        # Re-run existing constructors on independent copies, never mutate inputs.
        checked = replace(config, extractor=replace(config.extractor),
                          recommender=replace(config.recommender))
        checked_execution = replace(execution)
        provider = FixedSourceProvider(repo_root, checked, SafeTransportFactory(policy))
        provider._validate_config()
        profile = checked.profile
    except (AttributeError, TypeError, ValueError):
        raise RealPreflightError("invalid_real_configuration") from None
    if checked_execution.dependency_profile != profile:
        raise RealPreflightError("execution_profile_mismatch")
    if tuple(sys.version_info[:3]) != python or struct.calcsize("P") * 8 != bits:
        raise RealPreflightError("python_mismatch")
    try:
        provider.validate_sources()
    except (DependencyConfigurationError, OSError):
        raise RealPreflightError("source_verification_failed") from None
    try:
        _resolution(provider)
    except (DependencyConfigurationError, ImportError, OSError, ValueError):
        raise RealPreflightError("module_resolution_failed") from None
    installed = {}
    for package in DEPENDENCIES:
        try:
            version = metadata.version(package)
        except metadata.PackageNotFoundError:
            raise RealPreflightError("dependency_missing") from None
        if version != versions[package]:
            raise RealPreflightError("dependency_version_mismatch")
        installed[package] = version
    return {
        "status": "static_preflight_passed",
        "source_commit": SOURCE_COMMIT,
        "source_files_verified": len(SOURCE_HASHES),
        "transport_policy_digest": policy.digest,
        "module_resolution": "approved_filesystem_paths",
        "python": {"version": list(python), "implementation": sys.implementation.name,
                   "pointer_bits": bits},
        "dependency_versions": installed,
        "dependency_expectations": "caller_supplied_exact_versions_matched",
        "profile": profile,
        # Policy/protocol labels are covered by the existing profile but are not
        # echoed or promoted to approval. Never output arbitrary config strings.
        "declared_model": "deepseek-chat",
        "prompt_and_declared_policies": "checked_against_existing_configuration",
        "contract_approval": "not_checked",
        "model_availability": "not_checked",
        "transport_availability": "not_checked",
        "real_activation": "not_performed",
    }
