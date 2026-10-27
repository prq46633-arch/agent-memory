# Fixed-source offline acceptance tests (14B-3D)

## Scope

Current source is approved commit
319ab0fcc77953d7f890bc125fe75036278d949e, Candidate v0.6. The suite now
covers the approved explicit SafePost binding (14B-3N-B), not the original
62fe36d candidate. Member 3 owns repairs; member 4 validates without repairing
again. Mock remains default; no real API or supplier verification.

Production files, prompts, fingerprints, Coordinator states, source hashes and
SQLite schemas are unchanged by the harness. Test data is synthetic and memory
databases are temporary. No server is started.

## Commands (PowerShell, from repository root)

Use the already prepared independent environment; these commands install nothing.

~~~powershell
$python = '<approved-venv-python>'
& $python -B -X utf8 tests/run_offline_tests.py fixed
& $python -B -X utf8 tests/run_offline_tests.py http
& $python -B -X utf8 tests/run_offline_tests.py all
& $python -B -X utf8 tests/run_offline_tests.py storage
& $python -B -X utf8 tests/run_offline_tests.py movie
~~~

Every invocation must be a fresh child process. Do not import the runner into a
running application. Missing requests/python-dotenv fails preparation rather
than silently skipping fixed-source execution. Existing test fixtures initialize
temporary SQLite through normal public interfaces. SQL assertions only SELECT.

The fixed group includes the existing fixed-source suite, executor contract checks
and additional full-route acceptance cases. The all group includes HTTP/fixed
tests; do not add overlapping counts to claim independent coverage. The helper
group runs executor checks only. Storage steps run in separate guarded child
processes. Movie tests disable pytest's cache writer.

## Why a direct ASGI driver

On this Windows/Python environment, TestClient's event loop initializes a local
TCP socketpair. Allowing loopback would weaken the zero-socket test rule.
offline_asgi.py reuses the 14B-3C-5 direct driver instead.

It supplies actual ASGI lifespan/HTTP events to the actual application. The real
middleware, JSON parsing, validation, routes, runtime, Coordinator, chat_turn,
producer Python functions and SQLite paths execute. Headers are lowercased,
duplicate response headers and body chunks are retained. Exceptions propagate
unless a complete response has been emitted and suppression is explicitly
requested. Real asynchronous suspension is rejected, not emulated.

**Scheduling difference:** sync endpoints execute in the calling test thread
instead of AnyIO's production worker pool. Tests that use explicit caller threads
still use those threads. These results do not prove Uvicorn behavior, production
thread-pool scheduling, cancellation, TCP disconnects or process-crash recovery.
Streaming/background tasks and truly asynchronous apps are unsupported.
The synthetic receive-after-body event is not a real disconnect test.

## Isolation before producer import

The runner rejects preloaded producer modules before setup and again before each
fixed-source fixture. Audit hooks and socket/DNS blockers are installed first.
The .env open path is denied, dotenv initialization is patched to a no-op, and
environment lookups for API keys return only a fixed virtual value. Sensitive
environment values are never read. API key values are not printed.

Default requests.post, Session.request and HTTPAdapter.send are fail-closed
sentinels. Fixed-source execution injects SafePost with deterministic Fake
bottom adapters; member 3 executes actual parsing, repairs and retries. The wrapper validates URL, data bytes, headers,
model, temperature, token limit, stream flag, system/user ordering and timeout.
Unconfigured requests.Session transport is rejected. Mismatches raise a
BaseException-derived isolation error, so the producer's broad exception handler
cannot turn them into a normal model failure.

ISOLATION_SUMMARY separately reports Fake calls, rejected transports and network
blocker calls. Passing requires connection/DNS and default transport calls of zero.
Socket-constructor blocks are separate: urllib3 may probe IPv6 by constructing
a socket, which is denied before creation. Do not call the total blocker count
zero when this denied constructor probe occurred. TEST_SUMMARY
reports test count, failures, errors and skips. Only synthetic scenario summaries
are printed; full transport responses and Authorization are never logged.

Audit hooks are process-scoped and intentionally remain until process exit.
All reversible patches and application resources close through ExitStack and
fixture cleanups. This is a guard for pinned, reviewed code, not an OS-level
sandbox for arbitrary malicious code.

## Acceptance assertions

- No/All/Selective use the same current message and explicit recent_dialogue=None,
  with exact identities; this is not a fair paired experiment.
- Normal and empty extraction complete, with version-1 assistant snapshots.
- Content JSON/503/empty/truncated/connection/envelope JSON failures execute the
  actual parsing/retry paths; sleep is intercepted.
- Strength, movie-layer, intent and seen repairs preserve pre-repair raw.
  Raw is inspected only in tests, never public/storage projections.
- Invalid Candidate/source/film/memory references are rejected.
- Completed replay does not change messages, processed_turns, turn_requests,
  Fake counts or provider invocation counts.
- Extraction/recommendation failures persist failed state, keep only the user
  message, close connections and release the guard. Original IDs return
  request_failed without model calls. Unknown producer errors are not empty.
- HTTP/messages/snapshots and captured logs exclude raw_parsed, virtual
  credentials, Authorization and complete transport-envelope markers.

When a test fails, distinguish driver errors, assertion errors and production
behavior. Do not remove assertions or change producer/Coordinator logic to make
this suite green. Changing approved producer source requires a separate version
review, not edits to hashes in this harness.


## Portable child environment (14B-3P)

tests/offline_process.py owns a standard temporary directory for each child
lifetime and supplies explicit synthetic TEMP/TMP/TMPDIR and HOME/USERPROFILE.
It never inherits credential or proxy values. Windows system-directory discovery
uses GetWindowsDirectoryW; child registry/proxy blockers remain. Other platforms
do not receive invented Windows paths. No loopback/DNS/socket permission added.
This does not prove every OS works; only executed platforms count.
Use an explicitly approved interpreter path in $python; no venv/home scanning.
See REAL_DEPENDENCY_MANIFEST.json and requirements-real-cp313-win32.txt.
