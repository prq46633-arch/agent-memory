"""Run as a standalone script: isolated child, no member-3 or real network.

--regression selects existing Fake/Mock tests with the existing direct ASGI
driver, NOT production thread-pool or Uvicorn/TCP scheduling.
"""
import sys


def child(mode):
    from contextlib import ExitStack
    from dataclasses import replace
    import hashlib
    import io
    import json
    import logging
    import os
    from pathlib import Path
    import socket
    import ssl
    import tempfile
    import unittest
    from unittest.mock import patch

    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "src"))
    sys.path.insert(0, str(root / "tests"))
    stats = {"socket_constructor_blocks": 0, "network_blocker_calls": 0,
             "connection_dns_blocks": 0, "fake_sends": 0}
    class IsolationViolation(BaseException):
        pass
    def network(*a, **k):
        stats["network_blocker_calls"] += 1
        stats["connection_dns_blocks"] += 1
        raise IsolationViolation("network_forbidden")
    def no_socket(*a, **k):
        stats["socket_constructor_blocks"] += 1
        stats["network_blocker_calls"] += 1
        raise OSError("socket_unavailable")
    def forbidden(*a, **k):
        raise IsolationViolation("sensitive_discovery_forbidden")
    def audit(event, args):
        if event.startswith(("socket.", "winreg.")):
            network()
        if event == "import":
            name = args[0]
            if name.startswith(("src.memory_extractor", "dotenv")):
                raise IsolationViolation("producer_import_forbidden")
            if mode == "--import-only" and name.startswith("requests"):
                raise IsolationViolation("requests_import_forbidden")
        if event == "open" and isinstance(args[0], (str, bytes)):
            name = Path(os.fsdecode(args[0])).name.lower()
            if name.startswith(".env") or name in (".netrc", "_netrc"):
                raise IsolationViolation("sensitive_file_forbidden")

    if any(n.startswith(("src.memory_extractor", "dotenv", "requests"))
           for n in sys.modules):
        raise IsolationViolation("preloaded_dependency")
    sys.addaudithook(audit)
    tempfile.tempdir = tempfile.gettempdir()  # Resolve before import-only guards.
    class DeniedSocket(socket.socket):
        def __new__(cls, *args, **kwargs):
            return no_socket(*args, **kwargs)
    with ExitStack() as stack:
        stack.enter_context(patch.object(socket, "socket", DeniedSocket))
        for name in ("create_connection", "getaddrinfo", "gethostbyname",
                     "gethostbyname_ex", "gethostbyaddr"):
            stack.enter_context(patch.object(socket, name, network))
        if mode == "--import-only":
            stack.enter_context(patch.object(os, "getenv", forbidden))
            stack.enter_context(patch.object(type(os.environ), "__getitem__", forbidden))
            from strategy_recommendation.api.safe_transport import (
                TransportPolicy, SafeTransportFactory)
            p = TransportPolicy(("https://model.example.invalid/chat",))
            SafeTransportFactory(p).create()
            if "requests" in sys.modules:
                raise IsolationViolation("early_requests_import")
            print(json.dumps({"import_and_factory_probe": "passed", **stats}))
            return 0
        import requests
        from requests.adapters import BaseAdapter, HTTPAdapter
        from requests.models import Response
        stack.enter_context(patch.object(requests, "post", forbidden))
        stack.enter_context(patch.object(HTTPAdapter, "send", network))
        stack.enter_context(patch.object(requests.utils, "get_netrc_auth", forbidden))
        stack.enter_context(patch.object(requests.sessions, "get_netrc_auth", forbidden))
        stack.enter_context(patch.object(requests.sessions, "get_environ_proxies", forbidden))
        original_resolve = requests.sessions.resolve_proxies
        def controlled_resolve(request, proxies, trust_env=True):
            if trust_env is not False:
                forbidden()
            return original_resolve(request, proxies, trust_env=False)
        stack.enter_context(patch.object(requests.sessions, "resolve_proxies", controlled_resolve))
        if hasattr(requests.utils, "proxy_bypass_registry"):
            stack.enter_context(patch.object(requests.utils, "proxy_bypass_registry", forbidden))
        captured = io.StringIO()
        handler = logging.StreamHandler(captured)
        logging.getLogger().addHandler(handler)
        stack.callback(logging.getLogger().removeHandler, handler)

        if mode == "--regression":
            from offline_asgi import direct_asgi_scheduling
            stack.enter_context(direct_asgi_scheduling())
            modules = (
                "test_api_infrastructure", "test_http_chat_history",
                "test_http_sessions", "test_http_memories",
                "test_mock_dependencies", "test_user_guard",
                "test_request_dependency_binding", "test_dependency_hardening",
                "test_real_extractor_adapter", "test_real_recommender_adapter",
                "test_real_loaders", "test_request_coordinator",
            )
            suite = unittest.TestSuite(
                unittest.defaultTestLoader.loadTestsFromName(n) for n in modules)
        else:
            from strategy_recommendation.api.safe_transport import (
                TransportPolicy, SafePost, SafeTransportFactory, SafeTransportError)
            url = "https://model.example.invalid/chat"
            headers = {"Authorization": "Bearer synthetic-private-marker",
                       "Content-Type": "application/json"}
            body = b'{"prompt":"synthetic-prompt-marker"}'
            policy = TransportPolicy((url,))
            original_post = requests.post
            original_session = requests.Session
            class FakeAdapter(BaseAdapter):
                def __init__(self, status=200, fail=False):
                    self.calls = []
                    self.status, self.fail = status, fail
                    self.closed = 0
                def send(self, request, **kwargs):
                    stats["fake_sends"] += 1
                    self.calls.append((request, kwargs))
                    if self.fail:
                        raise requests.ConnectionError("synthetic-private-marker")
                    response = Response()
                    response.status_code = self.status
                    response.request = request
                    response.url = request.url
                    response._content = b'{"synthetic":true}'
                    response.raw = io.BytesIO(response._content)
                    if self.status in (301, 302, 303, 307, 308):
                        response.headers["Location"] = "http://other.example.invalid/steal"
                    return response
                def close(self):
                    self.closed += 1

            class TrackedSession(requests.Session):
                def __init__(self):
                    super().__init__()
                    self.closed = 0
                def close(self):
                    self.closed += 1
                    super().close()

            class SafeTransportTests(unittest.TestCase):
                def setUp(self):
                    self.sessions, self.adapters = [], []
                def transport(self, p=policy, mutation=None, status=200, fail=False,
                              session_mutation=None):
                    owner = self
                    class Session(TrackedSession):
                        def prepare_request(self, request):
                            prepared = super().prepare_request(request)
                            if mutation:
                                mutation(prepared)
                            return prepared
                    def session_factory():
                        s = Session()
                        if session_mutation:
                            session_mutation(s)
                        owner.sessions.append(s)
                        return s
                    def adapter_factory():
                        a = FakeAdapter(status, fail)
                        owner.adapters.append(a)
                        return a
                    return SafePost(p, session_factory=session_factory,
                                    adapter_factory=adapter_factory)
                def call(self, transport=None, **options):
                    args = {"headers": dict(headers), "data": body, "timeout": 120}
                    args.update(options)
                    return (transport or self.transport())(url, **args)
                def rejected(self, function):
                    with self.assertRaises(SafeTransportError) as caught:
                        function()
                    self.assertNotIn("synthetic-private-marker", str(caught.exception))
                    self.assertNotIn("synthetic-prompt-marker", str(caught.exception))
                    return caught.exception
                def test_approved_request_and_response(self):
                    response = self.call()
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.json()["synthetic"])
                    r, k = self.adapters[0].calls[0]
                    self.assertTrue(r.url == url and r.method == "POST")
                    self.assertTrue(r.body == body)
                    self.assertTrue(r.headers["Authorization"] == headers["Authorization"])
                    self.assertTrue(k == {"stream": False, "timeout": (120, 120),
                                          "verify": True, "cert": None, "proxies": {}})
                    self.assertEqual(self.sessions[0].closed, 1)
                    self.assertEqual(self.adapters[0].closed, 1)
                def test_policy_is_frozen_and_digest_deterministic(self):
                    from dataclasses import FrozenInstanceError
                    with self.assertRaises(FrozenInstanceError):
                        policy.allow_redirects = True
                    self.assertEqual(policy.digest, TransportPolicy((url,)).digest)
                    self.assertNotEqual(policy.digest, replace(policy, read_timeout=60).digest)
                def test_factory_and_call_do_not_patch_requests(self):
                    self.assertIs(requests.post, original_post)
                    self.assertIs(requests.Session, original_session)
                    self.call()
                    self.assertIs(requests.post, original_post)
                    self.assertIs(requests.Session, original_session)
                    self.assertTrue(callable(SafeTransportFactory(policy).create()))
                def test_target_attack_matrix(self):
                    bad = (
                        "http://model.example.invalid/chat", url + "?x=1", url + "#x",
                        "https://demo:password@model.example.invalid/chat",
                        "https://model.example.invalid:443/chat",
                        "https://model.example.invalid:444/chat",
                        "https://other.example.invalid/chat", url + "/extra",
                        "https://MODEL.example.invalid/chat", url + " ",
                        "https://model.example.invalid/%63hat",
                        "https://model.example.invalid/a/../chat",
                        "https://model.example.invalid//chat", url + "?",
                        "https://127.0.0.1/chat", "https://2130706433/chat",
                        "https://model.example.invalid\\@other.example.invalid/chat",
                    )
                    for candidate in bad:
                        with self.subTest(index=bad.index(candidate)):
                            self.rejected(lambda: self.transport()(candidate,
                                headers=headers, data=body, timeout=120))
                    self.assertFalse(self.adapters)
                def test_noncanonical_policy_rejected(self):
                    for endpoint in ("https://MODEL.example.invalid/chat",
                                     "https://model.example.invalid:443/chat",
                                     "https://127.0.0.1/chat", url + "?"):
                        self.rejected(lambda: TransportPolicy((endpoint,)))
                def test_invalid_policy_types(self):
                    for endpoints in ([], [url], (), (url, url), ({},)):
                        self.rejected(lambda: TransportPolicy(endpoints))
                    for changes in ({"allow_redirects": True}, {"allow_redirects": 0},
                                    {"proxy_mode": "auto"}, {"ca_mode": "auto"}):
                        self.rejected(lambda: replace(policy, **changes))
                def test_environment_and_netrc_are_never_queried(self):
                    synthetic = {"HTTPS_PROXY": "http://proxy.example.invalid:8080",
                                 "NETRC": "synthetic-no-file",
                                 "REQUESTS_CA_BUNDLE": "synthetic-no-file"}
                    with patch.dict(os.environ, synthetic):
                        self.call()
                    self.assertIs(self.sessions[0].trust_env, False)
                    self.assertEqual(self.adapters[0].calls[0][1]["proxies"], {})
                def test_explicit_proxy_is_exact(self):
                    p = replace(policy, proxy_mode="explicit",
                                approved_proxy="http://proxy.example.invalid:8080")
                    self.call(self.transport(p))
                    self.assertEqual(self.adapters[0].calls[0][1]["proxies"],
                                     {"https": "http://proxy.example.invalid:8080"})
                def test_proxy_credentials_and_invalid_configuration_rejected(self):
                    for proxy in ("http://demo:secret@proxy.example.invalid:8080",
                                  "http://proxy.example.invalid:8080/path", "socks5://proxy.invalid:8"):
                        self.rejected(lambda: replace(policy, proxy_mode="explicit",
                                                       approved_proxy=proxy))
                    self.rejected(lambda: replace(policy, approved_proxy="http://proxy.invalid:8"))
                def test_extra_parameters_cannot_disable_security(self):
                    for key, value in (("verify", False), ("allow_redirects", True),
                                       ("proxies", {}), ("auth", ("x", "y")),
                                       ("cookies", {}), ("method", "GET"),
                                       ("cert", "synthetic")):
                        self.rejected(lambda: self.call(**{key: value}))
                    self.assertFalse(self.adapters)
                def test_header_allowlist(self):
                    for key in ("Cookie", "Proxy-Authorization", "Host", "X-Api-Key"):
                        h = dict(headers, **{key: "synthetic"})
                        self.rejected(lambda: self.call(headers=h))
                    h = dict(headers, authorization="Bearer another")
                    self.rejected(lambda: self.call(headers=h))
                def test_header_type_and_control_characters(self):
                    for h in (None, [], {"Authorization": "Bearer x\nx",
                                         "Content-Type": "application/json"},
                              {"Authorization": "Basic synthetic",
                               "Content-Type": "application/json"}):
                        self.rejected(lambda: self.call(headers=h))
                def test_body_must_be_unchanged_bytes(self):
                    for value in ("synthetic", bytearray(b"synthetic"), b""):
                        self.rejected(lambda: self.call(data=value))
                def test_invalid_timeout_matrix(self):
                    for value in (None, True, 0, -1, float("inf"), float("nan"),
                                  121, 60, [120, 120], (120, True)):
                        self.rejected(lambda: self.call(timeout=value))
                    self.assertFalse(self.adapters)
                def test_policy_timeout_ranges(self):
                    for value in (True, 0, float("inf"), -1, 121):
                        self.rejected(lambda: replace(policy, read_timeout=value))
                    self.call(self.transport(replace(policy, connect_timeout=5)),
                              timeout=(5, 120))
                    self.assertEqual(self.adapters[0].calls[0][1]["timeout"], (5, 120))
                def test_all_redirects_have_one_delegate_send(self):
                    for status in (301, 302, 303, 307, 308):
                        response = self.call(self.transport(status=status))
                        self.assertEqual(response.status_code, status)
                        self.assertEqual(response.history, [])
                    self.assertEqual(sum(len(a.calls) for a in self.adapters), 5)
                def test_final_prepared_request_tampering_is_blocked(self):
                    mutations = (
                        lambda r: setattr(r, "url", "http://other.example.invalid/chat"),
                        lambda r: setattr(r, "method", "GET"),
                        lambda r: setattr(r, "body", b"changed"),
                        lambda r: r.headers.update({"Authorization": "Basic changed"}),
                        lambda r: r.headers.update({"Cookie": "synthetic"}),
                        lambda r: r.headers.update({"Proxy-Authorization": "synthetic"}),
                        lambda r: r.headers.update({"X-Api-Key": "synthetic"}),
                        lambda r: r.hooks["response"].append(lambda *a, **k: None),
                    )
                    for mutation in mutations:
                        self.rejected(lambda: self.call(self.transport(mutation=mutation)))
                    self.assertTrue(all(not a.calls for a in self.adapters))
                    self.assertTrue(all(s.closed == 1 for s in self.sessions))
                def test_session_auth_cookie_proxy_and_hooks_are_rejected(self):
                    mutations = (
                        lambda s: setattr(s, "auth", ("synthetic", "synthetic")),
                        lambda s: s.cookies.set("cookie", "synthetic"),
                        lambda s: s.proxies.update({"https": "http://proxy.invalid:8"}),
                        lambda s: setattr(s, "verify", False),
                        lambda s: setattr(s, "cert", "synthetic"),
                        lambda s: s.hooks["response"].append(lambda *a, **k: None),
                    )
                    for mutation in mutations:
                        self.rejected(lambda: self.call(self.transport(session_mutation=mutation)))
                    self.assertFalse(self.adapters)
                    self.assertTrue(all(s.closed == 1 for s in self.sessions))
                def test_send_kwargs_tampering_blocked_before_fake(self):
                    for key, value in (("verify", False), ("proxies", {"https": "http://bad.invalid:8"}),
                                       ("timeout", (1, 1)), ("stream", True), ("cert", "synthetic")):
                        class Session(TrackedSession):
                            def send(self, request, **kwargs):
                                kwargs[key] = value
                                return super().send(request, **kwargs)
                        a = FakeAdapter()
                        transport = SafePost(policy, session_factory=Session,
                                             adapter_factory=lambda: a)
                        self.rejected(lambda: self.call(transport))
                        self.assertFalse(a.calls)
                def test_guard_prevents_second_delegate_even_if_session_misbehaves(self):
                    class Session(TrackedSession):
                        def send(self, request, **kwargs):
                            first = super().send(request, **kwargs)
                            super().send(request, **kwargs)
                            return first
                    a = FakeAdapter()
                    self.rejected(lambda: self.call(SafePost(policy,
                        session_factory=Session, adapter_factory=lambda: a)))
                    self.assertEqual(len(a.calls), 1)
                def test_network_exception_has_no_retry_and_is_sanitized(self):
                    error = self.rejected(lambda: self.call(self.transport(fail=True)))
                    self.assertEqual(error.code, "transport_failed")
                    self.assertEqual(len(self.adapters[0].calls), 1)
                    self.assertEqual(self.sessions[0].closed, 1)
                    self.assertEqual(self.adapters[0].closed, 1)
                    self.assertTrue(error.__suppress_context__)
                def test_each_attempt_uses_fresh_session_and_adapter(self):
                    post = self.transport()
                    self.call(post)
                    self.call(post)
                    self.assertEqual(len(self.sessions), 2)
                    self.assertIsNot(self.sessions[0], self.sessions[1])
                    self.assertTrue(all(s.closed == 1 for s in self.sessions))
                def test_ca_approved_and_revalidated(self):
                    with tempfile.TemporaryDirectory() as td:
                        p = Path(td) / "synthetic.pem"
                        p.write_bytes(b"synthetic-ca-marker")
                        approved = replace(policy, ca_mode="approved", approved_ca_path=p,
                            approved_ca_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
                        self.call(self.transport(approved))
                        self.assertEqual(self.adapters[0].calls[0][1]["verify"], str(p))
                        p.write_bytes(b"changed")
                        self.rejected(lambda: self.call(self.transport(approved)))
                        self.assertEqual(len(self.adapters), 1)
                def test_ca_missing_or_invalid_hash_rejected(self):
                    self.rejected(lambda: replace(policy, ca_mode="approved",
                        approved_ca_path=Path("relative"), approved_ca_sha256="0" * 64))
                    with tempfile.TemporaryDirectory() as td:
                        p = replace(policy, ca_mode="approved",
                                    approved_ca_path=Path(td) / "missing.pem",
                                    approved_ca_sha256="0" * 64)
                        self.rejected(lambda: self.call(self.transport(p)))
                    self.assertFalse(self.sessions)
                def test_ca_changed_during_prepare_rejected_at_send(self):
                    with tempfile.TemporaryDirectory() as td:
                        p = Path(td) / "synthetic.pem"
                        p.write_bytes(b"synthetic")
                        approved = replace(policy, ca_mode="approved", approved_ca_path=p,
                            approved_ca_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
                        self.rejected(lambda: self.call(self.transport(
                            approved, mutation=lambda r: p.write_bytes(b"changed"))))
                    self.assertFalse(self.adapters[0].calls)
                def test_close_failure_does_not_leak_exception(self):
                    class Session(TrackedSession):
                        def close(self):
                            super().close()
                            raise RuntimeError("synthetic-private-marker")
                    a = FakeAdapter()
                    self.rejected(lambda: self.call(SafePost(policy,
                        session_factory=Session, adapter_factory=lambda: a)))
                    self.assertEqual(a.closed, 1)
                def test_parallel_attempts_have_independent_state(self):
                    from concurrent.futures import ThreadPoolExecutor
                    # Trusted factories own each attempt; no shared Session.
                    def invoke(index):
                        a = FakeAdapter()
                        s = TrackedSession()
                        post = SafePost(policy, session_factory=lambda: s,
                                        adapter_factory=lambda: a)
                        response = post(url, headers=headers, data=body, timeout=120)
                        return response.status_code, s.closed, len(a.calls)
                    with ThreadPoolExecutor(max_workers=2) as executor:
                        self.assertEqual(list(executor.map(invoke, range(2))),
                                         [(200, 1, 1), (200, 1, 1)])

            suite = unittest.defaultTestLoader.loadTestsFromTestCase(SafeTransportTests)
        result = unittest.TextTestRunner(verbosity=1).run(suite)
        logs = captured.getvalue()
        if any(marker in logs for marker in (
            "synthetic-private-marker", "synthetic-prompt-marker",
            "Authorization", "raw_parsed")) and mode != "--regression":
            raise IsolationViolation("sensitive_log")
        if any(n.startswith(("src.memory_extractor", "dotenv")) for n in sys.modules):
            raise IsolationViolation("producer_imported")
        print(json.dumps({"run": result.testsRun, "failures": len(result.failures),
                          "errors": len(result.errors), "skipped": len(result.skipped),
                          **stats}, sort_keys=True))
        return int(not result.wasSuccessful() or stats["connection_dns_blocks"] != 0)


if __name__ == "__main__":
    if sys.argv[1:] and sys.argv[1] == "--child":
        raise SystemExit(child(sys.argv[2]))
    import subprocess
    from pathlib import Path
    mode = sys.argv[1] if len(sys.argv) == 2 else "--specialist"
    if mode not in ("--specialist", "--regression", "--import-only"):
        raise SystemExit("invalid_test_group")
    from offline_process import run_isolated
    result = run_isolated(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--child", mode])
    print(result.stdout, end="")
    print(result.stderr, end="", file=sys.stderr)
    raise SystemExit(result.returncode)
