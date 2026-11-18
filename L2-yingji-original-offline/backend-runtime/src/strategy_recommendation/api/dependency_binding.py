"""Request-scoped, synchronous deferred dependencies; no provider import or I/O.

Loaders receive immutable settings and must attest the effective settings in
LoadedCall. This checks configuration consistency, not the honesty of arbitrary
injected Python code. Provider wiring/credential loading is deliberately absent.
"""
from dataclasses import asdict, dataclass
import hashlib
import json
import inspect
import math
from typing import Callable

from .. import prompt as recommendation_prompt

from ..adapters.real_extractor import ExtractorAdapter, RequestContext
from ..adapters.real_recommender import RecommenderAdapter


class DependencyConfigurationError(ValueError):
    def __init__(self):
        self.code = "invalid_dependency_configuration"
        super().__init__(self.code)


@dataclass(frozen=True)
class ModelSettings:
    model: str
    source_revision: str
    prompt_revision: str
    temperature: float
    max_attempts: int
    timeout_seconds: int
    max_tokens: int
    output_protocol_version: str
    call_policy_version: str

    def __post_init__(self):
        for name in ("model", "source_revision", "prompt_revision", "output_protocol_version", "call_policy_version"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or len(value) > 128:
                raise DependencyConfigurationError()
        if type(self.temperature) not in (int, float) or not math.isfinite(self.temperature):
            raise DependencyConfigurationError()
        # Describe the audited producer's fixed policy; do not change its retry
        # implementation or invent extract_memories(max_attempts=...).
        for name, expected in (("max_attempts", 3), ("timeout_seconds", 120), ("max_tokens", 8192)):
            if type(getattr(self, name)) is not int or getattr(self, name) != expected:
                raise DependencyConfigurationError()
        object.__setattr__(self, "temperature", float(self.temperature))


def recommendation_prompt_digest() -> str:
    """Bind the revision declaration to the current local prompt implementation.

    Conservatively hash normalized module source AND deterministic rendered
    system/user prompts for all strategies. No user data, credentials or models
    are read. Source coverage includes field projection/serialization rules;
    probes also detect a replaced builder. Revision strings remain declarations.
    """
    source = inspect.getsource(recommendation_prompt).replace("\r\n", "\n")
    probes = [recommendation_prompt.build_recommendation_prompt(
        strategy, "offline-profile-probe", {}, [], [], 1)
        for strategy in ("no", "all", "selective")]
    encoded = json.dumps({"source": source, "probes": probes}, sort_keys=True,
                         separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class RealDependencyConfig:
    extractor: ModelSettings
    recommender: ModelSettings
    recommendation_prompt_sha256: str

    def __post_init__(self):
        if (type(self.extractor) is not ModelSettings or type(self.recommender) is not ModelSettings
                or self.extractor.temperature != 0.0):
            raise DependencyConfigurationError()
        self._check_prompt()

    def _check_prompt(self):
        digest = self.recommendation_prompt_sha256
        if (not isinstance(digest, str) or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)
                or digest != recommendation_prompt_digest()):
            raise DependencyConfigurationError()

    @property
    def profile(self) -> str:
        # Fail closed if local prompt code changed after configuration creation.
        self._check_prompt()
        data = {"binding_version": 2, **asdict(self)}
        encoded = json.dumps(data, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8")
        return "real-config-v2-" + hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class LoadedCall:
    settings: ModelSettings
    call: Callable

    def __post_init__(self):
        if type(self.settings) is not ModelSettings or not callable(self.call):
            raise DependencyConfigurationError()


class _Deferred:
    def __init__(self, factory):
        self._factory = factory
        self._attempted = False
        self._value = None

    def get(self):
        if not self._attempted:
            self._attempted = True
            self._value = self._factory()
        if self._value is None:
            # No automatic reconstruction after a failed construction.
            raise DependencyConfigurationError()
        return self._value


class DeferredExtractor(_Deferred):
    def extract(self, *, message):
        return self.get().extract(message=message)


class DeferredRecommender(_Deferred):
    def generate(self, *, system_prompt, user_prompt):
        return self.get().generate(system_prompt=system_prompt, user_prompt=user_prompt)


@dataclass(frozen=True)
class RealDependencyFactories:
    config: RealDependencyConfig
    load_extractor: Callable[[ModelSettings], LoadedCall]
    load_recommender: Callable[[ModelSettings], LoadedCall]

    def __post_init__(self):
        if (type(self.config) is not RealDependencyConfig or not callable(self.load_extractor)
                or not callable(self.load_recommender)):
            raise DependencyConfigurationError()

    @property
    def mode(self):
        return "real"

    @property
    def profile(self):
        return self.config.profile

    def bind(self, context: RequestContext):
        if type(context) is not RequestContext:
            raise DependencyConfigurationError()
        def load(loader, settings):
            loaded = loader(settings)
            if type(loaded) is not LoadedCall or loaded.settings != settings:
                raise DependencyConfigurationError()
            return loaded.call
        # New proxies and fresh identity-bound Adapter per chat execution. Only
        # stateless provider callables may be shared; never an identity Adapter.
        return (
            DeferredExtractor(lambda: ExtractorAdapter(
                load(self.load_extractor, self.config.extractor), context, self.profile)),
            DeferredRecommender(lambda: RecommenderAdapter(
                load(self.load_recommender, self.config.recommender), self.profile,
                self.config.recommender.temperature)),
        )
