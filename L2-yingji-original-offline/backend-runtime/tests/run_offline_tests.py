"""Fresh-child offline runner; sanitizes environment BEFORE any producer import.

fixed/http/all/helper/storage/movie select overlapping suites, not additive totals.
Actual producer functions run with no-op dotenv, virtual key and Fake bottom
adapters. Default requests.post/request/send are fail-closed sentinels.
"""
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import re
import runpy
import socket
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
VIRTUAL_KEY = "offline-virtual-credential"


class IsolationViolation(BaseException):
    pass


def producer_cached():
    return any(n == "src.memory_extractor" or n.startswith("src.memory_extractor.")
               for n in sys.modules)


def child(group, step=None):
    if producer_cached():
        raise IsolationViolation("preloaded_producer")
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests"), str(ROOT)]
    tempfile.tempdir = tempfile.gettempdir()  # Parent-owned sanitized root.
    stats = {"socket_constructor_blocks": 0, "connection_dns_blocks": 0,
             "network_blocker_calls": 0, "fake_http_calls": 0,
             "default_transport_calls": 0}
    def deny(*a, **k):
        stats["connection_dns_blocks"] += 1
        stats["network_blocker_calls"] += 1
        raise IsolationViolation("network_forbidden")
    class DeniedSocket(socket.socket):
        def __new__(cls, *a, **k):
            stats["socket_constructor_blocks"] += 1
            stats["network_blocker_calls"] += 1
            raise OSError("socket_unavailable")
    def audit(event, args):
        if event.startswith(("socket.", "winreg.")):
            deny()
        if event == "open" and isinstance(args[0], (str, bytes)):
            name = Path(os.fsdecode(args[0])).name.lower()
            if name.startswith(".env") or name in (".netrc", "_netrc"):
                raise IsolationViolation("credential_file_forbidden")
    sys.addaudithook(audit)
    environment_type = type(os.environ)
    original_item = environment_type.__getitem__
    def safe_item(environment, key):
        name = os.fsdecode(key).upper()
        if "API_KEY" in name:
            return VIRTUAL_KEY.encode() if isinstance(key, bytes) else VIRTUAL_KEY
        if any(word in name for word in ("SECRET", "TOKEN", "PASSWORD", "CREDENTIAL")):
            raise KeyError(key)
        return original_item(environment, key)

    with ExitStack() as stack:
        stack.enter_context(patch.object(environment_type, "__getitem__", safe_item))
        stack.enter_context(patch.object(socket, "socket", DeniedSocket))
        for name in ("create_connection", "getaddrinfo", "gethostbyname",
                     "gethostbyname_ex", "gethostbyaddr"):
            stack.enter_context(patch.object(socket, name, deny))
        import dotenv
        import requests
        stack.enter_context(patch.object(dotenv, "load_dotenv", return_value=False))
        def default_transport(*a, **k):
            stats["default_transport_calls"] += 1
            raise IsolationViolation("default_transport_forbidden")
        stack.enter_context(patch.object(requests, "post", default_transport))
        stack.enter_context(patch.object(requests.Session, "request", default_transport))
        stack.enter_context(patch.object(requests.adapters.HTTPAdapter, "send", default_transport))
        from offline_asgi import direct_asgi_scheduling
        stack.enter_context(direct_asgi_scheduling())
        if producer_cached():
            raise IsolationViolation("early_producer_import")

        if group == "storage-step":
            allowed = {p.name: p for p in (ROOT / "tests/storage_memory").glob("check_step*.py")}
            if step not in allowed:
                raise IsolationViolation("invalid_storage_step")
            try:
                runpy.run_path(str(allowed[step]), run_name="__main__")
            except SystemExit as done:
                code = int(done.code or 0)
            else:
                code = 0
        elif group == "storage":
            total_ok = total_fail = step_errors = 0
            for p in sorted((ROOT / "tests/storage_memory").glob("check_step*.py")):
                r = subprocess.run([sys.executable, "-B", "-X", "utf8", __file__,
                                    "storage-step", "--step", p.name],
                                   capture_output=True, text=True, encoding="utf-8")
                matches = re.findall(r"通过\s+(\d+)，失败\s+(\d+)", r.stdout)
                if matches:
                    ok, fail = map(int, matches[-1])
                    total_ok += ok
                    total_fail += fail
                else:
                    step_errors += 1
                print(p.name, "exit", r.returncode, "counts", matches[-1:] or "unknown")
                if r.returncode:
                    print(r.stdout[-3000:], r.stderr[-3000:])
                    step_errors += 1
            print("STORAGE_SUMMARY", json.dumps({"passed": total_ok,
                  "failures": total_fail, "step_errors": step_errors, "skipped": 0}))
            code = int(bool(total_fail or step_errors))
        elif group == "movie":
            import pytest
            code = int(pytest.main(["-q", "-p", "no:cacheprovider",
                                   str(ROOT / "tests/movie_matching/test_movie_matcher_v33.py")]))
        else:
            import test_fixed_source_provider as fixed
            original_setup = fixed.FixedSourceBusinessLogicTests.setUp
            def guarded_setup(test):
                if producer_cached():
                    raise IsolationViolation("preloaded_producer_fixture")
                original_setup(test)
                original_post = test.post.side_effect
                def strict(url, *, headers, data, timeout):
                    if (url != "https://api.deepseek.com/chat/completions"
                            or type(data) is not bytes or timeout != 120
                            or headers != {"Authorization": "Bearer " + VIRTUAL_KEY,
                                           "Content-Type": "application/json"}):
                        raise IsolationViolation("fake_transport_mismatch")
                    body = json.loads(data)
                    if (body.get("model") != "deepseek-chat"
                            or body.get("max_tokens") != 8192
                            or body.get("stream") is not False):
                        raise IsolationViolation("fake_model_mismatch")
                    stats["fake_http_calls"] += 1
                    return original_post(url, headers=headers, data=data, timeout=timeout)
                test.stack.enter_context(patch.object(test.post, "side_effect", strict))
            stack.enter_context(patch.object(fixed.FixedSourceBusinessLogicTests,
                                            "setUp", guarded_setup))
            from offline_fixed_source_cases import FixedSourceEndToEndTests, observations
            loader = unittest.defaultTestLoader
            if group == "fixed":
                suite = unittest.TestSuite([
                    loader.loadTestsFromModule(fixed),
                    loader.loadTestsFromName("test_offline_asgi"),
                    loader.loadTestsFromTestCase(FixedSourceEndToEndTests),
                    loader.loadTestsFromName("test_bound_safe_provider"),
                ])
            elif group == "http":
                suite = unittest.TestSuite(loader.loadTestsFromName(n) for n in (
                    "test_api_infrastructure", "test_http_chat_history",
                    "test_http_sessions", "test_http_memories"))
            elif group == "helper":
                suite = loader.loadTestsFromName("test_offline_asgi")
            else:
                suite = loader.discover(str(ROOT / "tests"), pattern="test_*.py")
                suite.addTests(loader.loadTestsFromTestCase(FixedSourceEndToEndTests))
            result = unittest.TextTestRunner(verbosity=1).run(suite)
            print("OBSERVED_SCENARIOS", json.dumps(observations))
            print("TEST_SUMMARY", json.dumps({"run": result.testsRun,
                  "failures": len(result.failures), "errors": len(result.errors),
                  "skipped": len(result.skipped)}))
            code = int(not result.wasSuccessful())
        print("ISOLATION_SUMMARY", json.dumps(stats))
        if stats["connection_dns_blocks"] or stats["default_transport_calls"]:
            raise IsolationViolation("unexpected_network_or_default_transport")
        return code


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=("fixed", "http", "all", "helper",
                                        "storage", "storage-step", "movie"))
    parser.add_argument("--step")
    parser.add_argument("--child", action="store_true")
    args = parser.parse_args()
    if args.child:
        raise SystemExit(child(args.group, args.step))
    command = [sys.executable, "-B", "-X", "utf8", __file__, args.group, "--child"]
    if args.step:
        command += ["--step", args.step]
    from offline_process import run_isolated
    result = run_isolated(command)
    print(result.stdout, end="")
    print(result.stderr, end="", file=sys.stderr)
    raise SystemExit(result.returncode)
