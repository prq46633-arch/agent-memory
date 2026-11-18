"""Approved producer and transport declarations; no producer import or I/O."""
import hashlib
import json

from .dependency_binding import (
    DependencyConfigurationError, ModelSettings, RealDependencyConfig,
    recommendation_prompt_digest,
)
from .safe_transport import TransportPolicy, SafeTransportFactory

SOURCE_COMMIT = "319ab0fcc77953d7f890bc125fe75036278d949e"
SOURCE_HASHES = (
    ("src/__init__.py", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
    ("src/memory_extractor/__init__.py", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
    ("src/memory_extractor/extractor.py", "ce02f7ccef1cfeb80275cfc6f1de40ee84a2a70ba285a8843ca39cae998f649f"),
    ("src/memory_extractor/llm_utils.py", "fcb29de0fded03a9098c40a8d6e927128129527743507e131ab4421b77315372"),
)
API_URL = "https://api.deepseek.com/chat/completions"
TRANSPORT_VERSION = "safe-post-v1"
MAX_ATTEMPTS = 3


def check_attempts(value):
    if type(value) is not int or value != MAX_ATTEMPTS:
        raise DependencyConfigurationError()


def transport_revision(policy):
    if (type(policy) is not TransportPolicy or API_URL not in policy.allowed_endpoints
            or policy.connect_timeout != 120 or policy.read_timeout != 120):
        raise DependencyConfigurationError()
    # Include both producer hashes without changing the existing v2 profile
    # algorithm. Credential-bearing URLs are rejected by TransportPolicy.
    payload = {"source_commit": SOURCE_COMMIT, "source_files": dict(SOURCE_HASHES),
               "output_protocol": "v0.6", "max_attempts": MAX_ATTEMPTS,
               "transport_version": TRANSPORT_VERSION, "transport_digest": policy.digest}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                      allow_nan=False).encode("utf-8")).hexdigest()
    return TRANSPORT_VERSION + "-" + digest


def approved_real_configuration(policy, *, max_attempts=3, recommender_temperature=0.0):
    """Build declarations only; no secrets, CA reads, imports or transport creation."""
    check_attempts(max_attempts)
    revision = transport_revision(policy)
    prompt_digest = recommendation_prompt_digest()
    def settings(prompt, temperature):
        return ModelSettings("deepseek-chat", SOURCE_COMMIT, "sha256:" + prompt,
                             temperature, MAX_ATTEMPTS, 120, 8192, "v0.6", revision)
    return RealDependencyConfig(
        settings(dict(SOURCE_HASHES)["src/memory_extractor/extractor.py"], 0.0),
        settings(prompt_digest, recommender_temperature), prompt_digest)


def validate_binding(config, factory):
    if type(config) is not RealDependencyConfig or type(factory) is not SafeTransportFactory:
        raise DependencyConfigurationError()
    expected = approved_real_configuration(
        factory.policy, recommender_temperature=config.recommender.temperature)
    if config != expected or config.profile != expected.profile:
        raise DependencyConfigurationError()
    for item in (config.extractor, config.recommender):
        check_attempts(item.max_attempts)
