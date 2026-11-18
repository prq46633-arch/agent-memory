"""Unwired model-loader boundary. No imports of member 3, SDKs or credentials.

The injected provider is responsible for an approved, deferred import and for
checking fixed producer settings. FixedSourceProvider supplies an explicitly bound safe single-attempt transport.
Mapped-field and settings checks verify declarations, not callable honesty.
Use factories() with AppRuntime: dependency construction then stays inside
Coordinator -> chat_turn -> extract/generate, never in a replay/read path.
"""
from dataclasses import dataclass
from typing import Callable, Literal, Protocol

from ..chat_turn import DependencyFailure
from .dependency_binding import (
    DependencyConfigurationError, LoadedCall, ModelSettings,
    RealDependencyConfig, RealDependencyFactories,
)

# These fields cannot be silently ignored just because the producer function
# signature does not expose them. A future provider must verify fixed constants
# or demonstrate configuration at its own approved initialization boundary.
EXECUTION_FIELDS = frozenset({"model", "temperature", "max_tokens", "timeout_seconds", "max_attempts"})


class ModelLoaderUnavailable(DependencyFailure):
    def __init__(self):
        super().__init__("model_loader_unavailable")


@dataclass(frozen=True)
class ProviderExports:
    settings: ModelSettings
    mapped_fields: frozenset[str]
    extract_memories: Callable | None = None
    call_llm: Callable | None = None
    binding_profile: str | None = None
    transport_digest: str | None = None

    def __post_init__(self):
        if (type(self.settings) is not ModelSettings or type(self.mapped_fields) is not frozenset
                or self.mapped_fields != EXECUTION_FIELDS):
            raise DependencyConfigurationError()


class ModuleProvider(Protocol):
    def __call__(self, *, operation: Literal["extractor", "recommender"],
                 settings: ModelSettings) -> ProviderExports: ...


@dataclass(frozen=True)
class RealModelLoaders:
    config: RealDependencyConfig
    provider: ModuleProvider | None = None

    def __post_init__(self):
        if type(self.config) is not RealDependencyConfig or (self.provider is not None and not callable(self.provider)):
            raise DependencyConfigurationError()

    def factories(self) -> RealDependencyFactories:
        return RealDependencyFactories(self.config, self.load_extractor, self.load_recommender)

    def _exports(self, operation, settings, expected):
        if type(settings) is not ModelSettings or settings != expected:
            raise DependencyConfigurationError()
        if self.provider is None:
            raise ModelLoaderUnavailable()
        exports = self.provider(operation=operation, settings=settings)
        if (type(exports) is not ProviderExports or exports.settings != expected
                or exports.mapped_fields != EXECUTION_FIELDS):
            raise DependencyConfigurationError()
        # Generic injected Fake providers remain trusted declarations. The
        # production fixed provider must attest the same approved binding.
        if getattr(self.provider, "requires_safe_transport", False):
            factory = getattr(self.provider, "transport_factory", None)
            if (factory is None or exports.binding_profile != self.config.profile
                    or exports.transport_digest != factory.policy.digest):
                raise DependencyConfigurationError()
        return exports

    def load_extractor(self, settings: ModelSettings) -> LoadedCall:
        exports = self._exports("extractor", settings, self.config.extractor)
        if not callable(exports.extract_memories):
            raise DependencyConfigurationError()
        def extract(*, user_id, session_id, current_message, recent_dialogue=None):
            if recent_dialogue is not None:
                raise DependencyConfigurationError()
            # The provider wrapper supplies approved attempts and llm_call_func.
            return exports.extract_memories(user_id=user_id, session_id=session_id,
                current_message=current_message, recent_dialogue=None)
        return LoadedCall(settings, extract)

    def load_recommender(self, settings: ModelSettings) -> LoadedCall:
        exports = self._exports("recommender", settings, self.config.recommender)
        if not callable(exports.call_llm):
            raise DependencyConfigurationError()
        def generate(*, prompt, system_prompt=None, temperature=0.0):
            if type(temperature) not in (int, float) or temperature != settings.temperature:
                raise DependencyConfigurationError()
            # Pass the existing max_attempts value explicitly, without an outer
            # retry loop. The provider still owns fixed model/token/timeout checks.
            return exports.call_llm(prompt=prompt, system_prompt=system_prompt,
                temperature=temperature, max_attempts=settings.max_attempts)
        return LoadedCall(settings, generate)
