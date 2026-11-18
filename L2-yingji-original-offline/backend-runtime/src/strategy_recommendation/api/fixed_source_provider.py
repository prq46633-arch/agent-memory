"""Pinned member-3 module provider; imports only at the execution boundary.

Importing the producer executes its credential initialization. Applications must
separately authorize that initialization; this module never reads credential
values, configures dotenv, installs dependencies or changes producer algorithms.
Approved source and transport declarations are checked before credential import.
"""
import ast
from dataclasses import dataclass
import hashlib
import importlib
from importlib import metadata
import inspect
from pathlib import Path
import sys
from types import FunctionType

from ..chat_turn import DependencyFailure
from .dependency_binding import DependencyConfigurationError, ModelSettings, RealDependencyConfig
from .real_loaders import EXECUTION_FIELDS, ProviderExports

from .transport_binding import (
    SOURCE_COMMIT, SOURCE_HASHES, API_URL, validate_binding, check_attempts,
)
from .safe_transport import SafeTransportFactory, SafePost

_MODULE_PATHS = (
    ("src", "src/__init__.py"),
    ("src.memory_extractor", "src/memory_extractor/__init__.py"),
    ("src.memory_extractor.llm_utils", "src/memory_extractor/llm_utils.py"),
    ("src.memory_extractor.extractor", "src/memory_extractor/extractor.py"),
)


class ModelDependenciesUnavailable(DependencyFailure):
    def __init__(self):
        super().__init__("model_dependencies_unavailable")


@dataclass(frozen=True)
class FixedSourceProvider:
    repo_root: Path
    config: RealDependencyConfig
    transport_factory: SafeTransportFactory | None = None
    requires_safe_transport = True

    def __post_init__(self):
        if (not isinstance(self.repo_root, Path) or not self.repo_root.is_absolute()
                or type(self.config) is not RealDependencyConfig
                or (self.transport_factory is not None
                    and type(self.transport_factory) is not SafeTransportFactory)):
            raise DependencyConfigurationError()
        object.__setattr__(self, "repo_root", self.repo_root.resolve())

    def _path(self, relative):
        path = (self.repo_root / relative).resolve()
        if not path.is_relative_to(self.repo_root):
            raise DependencyConfigurationError()
        return path

    def validate_sources(self):
        """Read only the four approved sources, without importing any of them."""
        for relative, expected in SOURCE_HASHES:
            try:
                data = self._path(relative).read_bytes()
            except OSError:
                raise DependencyConfigurationError() from None
            if hashlib.sha256(data).hexdigest() != expected:
                raise DependencyConfigurationError()

    def _validate_cache(self):
        for name, relative in _MODULE_PATHS:
            if name not in sys.modules:
                continue
            module = sys.modules[name]
            filename = getattr(module, "__file__", None)
            origin = getattr(getattr(module, "__spec__", None), "origin", None)
            if (not isinstance(filename, str) or not isinstance(origin, str)
                    or Path(filename).resolve() != self._path(relative)
                    or Path(origin).resolve() != self._path(relative)):
                raise DependencyConfigurationError()

    def _validate_config(self):
        validate_binding(self.config, self.transport_factory)

    @staticmethod
    def _require_dependencies():
        for name in ("requests", "python-dotenv"):
            try:
                metadata.version(name)
            except metadata.PackageNotFoundError:
                raise ModelDependenciesUnavailable() from None

    def _function(self, module, name, relative, parameters):
        function = getattr(module, name, None)
        if (type(function) is not FunctionType or function.__module__ != module.__name__
                or function.__globals__ is not module.__dict__
                or Path(function.__code__.co_filename).resolve() != self._path(relative)
                or tuple(inspect.signature(function).parameters) != parameters):
            raise DependencyConfigurationError()
        return function

    def __call__(self, *, operation, settings):
        if operation not in ("extractor", "recommender"):
            raise DependencyConfigurationError()
        expected = getattr(self.config, operation)
        if type(settings) is not ModelSettings or settings != expected:
            raise DependencyConfigurationError()
        self.validate_sources()
        self._validate_config()
        self._validate_cache()  # Reject shadowed modules before executing imports.
        self._require_dependencies()
        try:
            llm = importlib.import_module("src.memory_extractor.llm_utils")
            extractor = (importlib.import_module("src.memory_extractor.extractor")
                         if operation == "extractor" else None)
        except (ImportError, OSError):
            raise ModelDependenciesUnavailable() from None
        self.validate_sources()
        self._validate_cache()
        call = self._function(llm, "call_llm", "src/memory_extractor/llm_utils.py",
                              ("prompt", "system_prompt", "temperature", "max_attempts", "post_func"))
        parameters = inspect.signature(call).parameters
        if (type(parameters["max_attempts"].default) is not int
                or parameters["max_attempts"].default != 3
                or parameters["post_func"].default is not None
                or getattr(llm, "API_URL", None) != API_URL):
            raise DependencyConfigurationError()
        extract = None
        if extractor is not None:
            extract = self._function(extractor, "extract_memories", "src/memory_extractor/extractor.py",
                                    ("user_id", "session_id", "current_message", "recent_dialogue",
                                     "max_attempts", "llm_call_func"))
            if getattr(extractor, "call_llm", None) is not call:
                raise DependencyConfigurationError()
            extract_parameters = inspect.signature(extract).parameters
            if (extract_parameters["recent_dialogue"].default is not None
                    or type(extract_parameters["max_attempts"].default) is not int
                    or extract_parameters["max_attempts"].default != 3
                    or extract_parameters["llm_call_func"].default is not None):
                raise DependencyConfigurationError()
            # Verify the loaded extraction system prompt without logging it.
            tree = ast.parse(self._path("src/memory_extractor/extractor.py").read_bytes())
            prompt = next(ast.literal_eval(node.value) for node in tree.body
                          if isinstance(node, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == "SYSTEM_PROMPT" for t in node.targets))
            if extractor.SYSTEM_PROMPT != prompt:
                raise DependencyConfigurationError()
        # Construction happens only after Coordinator's new-request decision.
        # SafePost retains policy only; each HTTP attempt owns a fresh Session.
        post = self.transport_factory.create()
        if type(post) is not SafePost:
            raise DependencyConfigurationError()

        def bound_call(prompt, system_prompt=None, temperature=0.0, max_attempts=3):
            check_attempts(max_attempts)
            if (type(temperature) not in (int, float)
                    or temperature != expected.temperature):
                raise DependencyConfigurationError()
            validate_binding(self.config, self.transport_factory)
            return call(prompt=prompt, system_prompt=system_prompt,
                        temperature=temperature, max_attempts=max_attempts,
                        post_func=post)

        bound_extract = None
        if extract is not None:
            def bound_extract(user_id, session_id, current_message, recent_dialogue=None):
                if recent_dialogue is not None:
                    raise DependencyConfigurationError()
                return extract(user_id=user_id, session_id=session_id,
                               current_message=current_message, recent_dialogue=None,
                               max_attempts=expected.max_attempts,
                               llm_call_func=bound_call)
        return ProviderExports(expected, EXECUTION_FIELDS,
                               extract_memories=bound_extract, call_llm=bound_call,
                               binding_profile=self.config.profile,
                               transport_digest=self.transport_factory.policy.digest)
