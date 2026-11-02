# Credential-free Real preflight (14B-3G)

This is a separate static gate, not a change to lifespan, HTTP routes or Mock
defaults. It neither enables Real nor authorizes model/credential/network access.

Public function: strategy_recommendation.api.real_preflight.preflight_real_dependencies

Inputs: absolute repo_root, existing RealDependencyConfig and ExecutionConfig,
plus explicit expected_dependency_versions (exact six-package mapping),
expected_python (major/minor/micro tuple), expected_bits (32 or 64), and
transport_policy (explicit TransportPolicy). The signature defaults policy to
None for compatibility, but missing policy is rejected: invalid_real_configuration.
Use approved_real_configuration(policy); execution.dependency_profile must equal
config.profile. Policy/config mismatch is rejected, never repaired.
Do not obtain inputs by importing the producer or calling a live loader.

The currently audited environment expectations are Python 3.13.7, 32 bits:
requests 2.34.2, python-dotenv 1.2.4, charset-normalizer 3.5.2, urllib3 2.8.0,
idna 3.20, certifi 2026.10.19. These are deployment expectations already reviewed,
not a statement that member 3 approved them. There are no implicit version
defaults, environment-based configuration, installations or upgrades.

## 当前状态（14B-3P，2026-10-27）

③最终批准提交为319ab0fcc77953d7f890bc125fe75036278d949e，Candidate采用v0.6。
③与④SafePost已完成受控离线绑定；默认仍为Mock，尚未进行真实API、
TLS握手、Uvicorn或供应商联调。当前实现依据为BOUND_SAFE_PROVIDER.md、
api/transport_binding.py和api/fixed_source_provider.py，不是旧计划。

## Checks

- Reuses FixedSourceProvider's four-file path/hash checks, cache-origin checks
  and declared fixed-model/source/Prompt checks. Never invokes the provider.
- Reuses existing constructors on independent copies to revalidate fields;
  compares the existing v2 profile against ExecutionConfig, without replacing
  either input. Reuses the actual recommendation Prompt digest implementation.
- Uses PathFinder with explicit parent search locations to inspect source specs,
  without importing producer parents. Requires approved file origins and source
  loaders; rejects cached package path pollution and project package shadowing.
- Reads only distribution version metadata for the six expected packages. No
  requests/dotenv/urllib3 imports, dependency execution or secret inspection.
- Reports interpreter version, implementation and pointer width.
- Returns a JSON-serializable report or RealPreflightError with a fixed safe code.
  No arbitrary configuration labels, paths, raw exception text or user data are
  echoed. Unknown inspection errors fail closed as preflight_internal_error.

Static success means local files, normal filesystem resolution, current metadata
and explicit caller expectations match. It does not mean:
- deployment/operator activation is authorized;
- a model or transport is available;
- an arbitrary Callable executes declared settings;
- custom meta_path hooks, bytecode, all runtime globals, installed package bytes
  or their supply chains are attested;
- installed dependency constraints have been independently resolved by this gate;
- TLS, proxies, redirects, netrc, credentials, quotas or billing are checked.

The result is informational, not an authorization token. Re-run after changes.
No-key preparation must remain separate from credential initialization and real
API authorization. The current approved module files still perform dotenv/key
initialization if later imported for execution, which this function never does.

## Running only the new unit tests

From repository root, with the existing independent venv:

~~~powershell
@'
import sys, unittest
sys.path[:0] = ['src', 'tests', '.']
suite = unittest.defaultTestLoader.loadTestsFromName('test_real_preflight')
result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(not result.wasSuccessful())
'@ | & '<approved-venv-python>' -B -X utf8 -
~~~

Tests use approved local files, temporary source copies, Fake metadata/spec/cache
objects and synthetic error strings. They never import producer code, read
credentials, clear actual producer caches or repair source/configuration files.

The separate offline fixed-source suite executes the producer under isolation.
Do not run that suite during a task that prohibits producer imports.

## Declaration-only setup (no producer import)

~~~python
from pathlib import Path
from strategy_recommendation.api.safe_transport import TransportPolicy
from strategy_recommendation.api.transport_binding import API_URL, approved_real_configuration
from strategy_recommendation.api.real_preflight import preflight_real_dependencies

policy = TransportPolicy((API_URL,))
config = approved_real_configuration(policy)
# Explicitly construct ExecutionConfig with candidate_limit, candidate_seed,
# max_recommendations, k and dependency_profile=config.profile.
# preflight_real_dependencies(Path.cwd().resolve(), config, execution,
#     expected_dependency_versions=approved_versions,
#     expected_python=(3, 13, 7), expected_bits=32, transport_policy=policy)
~~~

approved_versions is the six-package mapping in REAL_DEPENDENCY_MANIFEST.json.
Comments do not invent execution defaults or enable Real. Checks inspect only
approved files/specs and version metadata; they do not create a SafePost.
