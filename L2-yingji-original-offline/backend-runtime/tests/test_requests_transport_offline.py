"""Standalone no-network requests behavior suite; run this file, not pytest import.

The parent launches a sanitized independent child. No member-3 imports.
Fake adapters observe real Session preparation/redirect logic, not TLS/network.
"""
import sys
import unittest


def run_child():
    import ast
    import builtins
    from contextlib import ExitStack
    import hashlib
    import inspect
    import io
    import json
    import logging
    import os
    from pathlib import Path
    import socket
    import tempfile
    import textwrap
    from unittest.mock import patch
    import urllib.request

    if any(n.startswith(("src.memory_extractor", "dotenv")) for n in sys.modules):
        raise RuntimeError("unexpected_preloaded_module")
    counts = {"network_blocker_calls": 0, "fake_adapter_calls": 0,
              "policy_rejections": 0, "socket_constructor_blocks": 0}
    class IsolationViolation(BaseException):
        pass

    def network(*args, **kwargs):
        counts["network_blocker_calls"] += 1
        raise IsolationViolation("network_forbidden")

    def no_socket(*args, **kwargs):
        counts["network_blocker_calls"] += 1
        counts["socket_constructor_blocks"] += 1
        raise OSError("synthetic_socket_unavailable")

    def audit(event, args):
        if event.startswith("socket.") or event.startswith("winreg."):
            network()
        if event == "import" and (args[0].startswith("src.memory_extractor")
                                  or args[0].startswith("dotenv")):
            raise IsolationViolation("producer_import_forbidden")
        if event == "open" and isinstance(args[0], (str, bytes)):
            name = Path(os.fsdecode(args[0])).name.lower()
            if name.startswith(".env"):
                raise IsolationViolation("dotenv_read_forbidden")
            if name in (".netrc", "_netrc", "synthetic.netrc"):
                p = Path(os.fsdecode(args[0])).resolve()
                if not p.is_relative_to(temp_root):
                    raise IsolationViolation("real_netrc_forbidden")

    # The child environment is synthetic from process creation, before imports.
    # No snapshot or lookup of parent environment values is performed.
    with tempfile.TemporaryDirectory(prefix="requests-offline-") as td, ExitStack() as stack:
        temp_root = Path(td).resolve()
        os.environ["HOME"] = td
        os.environ["USERPROFILE"] = td
        os.environ["NETRC"] = str(temp_root / "synthetic.netrc")
        sys.addaudithook(audit)
        import ssl  # Define SSL socket classes before replacing socket constructors.
        stack.enter_context(patch.object(socket, "socket", no_socket))
        for name in ("create_connection", "getaddrinfo", "gethostbyname",
                     "gethostbyname_ex", "gethostbyaddr"):
            stack.enter_context(patch.object(socket, name, network))
        # Prevent Windows registry discovery even when synthetic env has no proxy.
        # Only discovery is substituted, NOT Session request/redirect behavior.
        original_getproxies = urllib.request.getproxies
        stack.enter_context(patch.object(
            urllib.request, "getproxies", urllib.request.getproxies_environment))
        if hasattr(urllib.request, "proxy_bypass_registry"):
            stack.enter_context(patch.object(
                urllib.request, "proxy_bypass_registry", lambda *a, **k: False))
        import requests
        import requests.utils
        from requests.adapters import BaseAdapter, HTTPAdapter
        from requests.models import Response
        stack.enter_context(patch.object(
            requests.utils, "getproxies", urllib.request.getproxies_environment))
        original_adapter_send = HTTPAdapter.send
        if hasattr(requests.utils, "proxy_bypass_registry"):
            stack.enter_context(patch.object(requests.utils, "proxy_bypass_registry",
                                             lambda *a, **k: False))
        stack.enter_context(patch.object(HTTPAdapter, "send", network))
        captured = io.StringIO()
        handler = logging.StreamHandler(captured)
        logging.getLogger().addHandler(handler)
        stack.callback(logging.getLogger().removeHandler, handler)
        token = "synthetic-bearer-do-not-log"
        secret = "synthetic-password-do-not-log"
        body = b'{"synthetic":"body-do-not-log"}'
        origin = "https://model.example.invalid/chat"
        class PolicyDenied(Exception):
            pass

        class FakeAdapter(BaseAdapter):
            def __init__(self, responses=None, strict=False):
                self.responses = list(responses or [(200, None)])
                self.calls = []
                self.strict = strict

            def send(self, request, **kwargs):
                counts["fake_adapter_calls"] += 1
                if self.strict and (
                    request.url not in (origin, origin + "/next")
                    or kwargs.get("verify") is not True
                ):
                    counts["policy_rejections"] += 1
                    raise PolicyDenied("synthetic_policy_rejected")
                self.calls.append((request, dict(kwargs)))
                status, location = self.responses.pop(0)
                response = Response()
                response.status_code = status
                response.url = request.url
                response.request = request
                response._content = b"{}"
                response.raw = io.BytesIO(b"{}")
                if location:
                    response.headers["Location"] = location
                return response

            def close(self):
                pass

        class TransportTests(unittest.TestCase):
            def setUp(self):
                for name in list(os.environ):
                    if name.lower() in (
                        "http_proxy", "https_proxy", "all_proxy", "no_proxy",
                        "requests_ca_bundle", "curl_ca_bundle", "netrc"
                    ):
                        del os.environ[name]
                os.environ["NETRC"] = str(temp_root / "synthetic.netrc")
                for filename in ("synthetic.netrc", ".netrc", "_netrc"):
                    p = temp_root / filename
                    if p.exists():
                        p.unlink()  # Only files created by this isolated suite.
                self.sessions = []

            def tearDown(self):
                for session in self.sessions:
                    session.close()

            def session(self, responses=None, strict=False, trust=True):
                s = requests.Session()
                s.trust_env = trust
                a = FakeAdapter(responses, strict)
                s.mount("https://", a)
                s.mount("http://", a)
                self.sessions.append(s)
                return s, a

            def send(self, s, **kwargs):
                return s.post(origin, headers={"Authorization": "Bearer " + token},
                              data=body, timeout=120, **kwargs)

            def netrc(self, text, filename="synthetic.netrc"):
                p = temp_root / filename
                p.write_text(text, encoding="ascii")
                return p

            def test_final_prepared_request_defaults(self):
                s, a = self.session()
                self.send(s)
                r, k = a.calls[0]
                self.assertTrue(r.url == origin and r.method == "POST")
                self.assertTrue(r.body == body)
                self.assertTrue(r.headers["Authorization"] == "Bearer " + token)
                self.assertTrue(k["verify"] is True and k["timeout"] == 120)
                self.assertTrue(k["cert"] is None and not k["proxies"])
                self.assertTrue(s.trust_env and s.max_redirects == 30)

            def test_explicit_proxy_beats_environment(self):
                os.environ["HTTPS_PROXY"] = "http://env-proxy.example.invalid:8080"
                s, a = self.session()
                self.send(s, proxies={"https": "http://explicit.example.invalid:8080"})
                self.assertTrue(a.calls[0][1]["proxies"]["https"] ==
                                "http://explicit.example.invalid:8080")

            def test_environment_proxy_beats_session_proxy(self):
                os.environ["HTTPS_PROXY"] = "http://env-proxy.example.invalid:8080"
                s, a = self.session()
                s.proxies = {"https": "http://session.example.invalid:8080"}
                self.send(s)
                self.assertTrue(a.calls[0][1]["proxies"]["https"] ==
                                os.environ["HTTPS_PROXY"])

            def test_empty_proxy_dict_does_not_disable_environment(self):
                os.environ["HTTPS_PROXY"] = "http://env-proxy.example.invalid:8080"
                s, a = self.session()
                self.send(s, proxies={})
                self.assertTrue("https" in a.calls[0][1]["proxies"])

            def test_trust_env_false_ignores_proxy_netrc_and_ca(self):
                os.environ["HTTPS_PROXY"] = "http://env-proxy.example.invalid:8080"
                os.environ["REQUESTS_CA_BUNDLE"] = str(temp_root / "not-read.pem")
                self.netrc("machine model.example.invalid login demo password " + secret)
                s, a = self.session(trust=False)
                self.send(s)
                r, k = a.calls[0]
                self.assertTrue(not k["proxies"] and k["verify"] is True)
                self.assertTrue(r.headers["Authorization"] == "Bearer " + token)

            def test_windows_fallback_algorithm_with_synthetic_providers(self):
                # Actual installed stdlib function body, synthetic global providers.
                source = textwrap.dedent(inspect.getsource(original_getproxies))
                if "getproxies_registry" not in source:
                    self.skipTest("Windows fallback unavailable on this interpreter")
                visits = []
                namespace = {
                    "getproxies_environment": lambda: {},
                    "getproxies_registry": lambda: visits.append("synthetic") or
                    {"https": "http://system.example.invalid:8080"},
                }
                exec(compile(ast.parse(source), "<synthetic-proxy-discovery>", "exec"),
                     namespace)
                self.assertTrue("https" in namespace["getproxies"]())
                self.assertTrue(visits == ["synthetic"])
                namespace["getproxies_environment"] = lambda: {"https": "synthetic"}
                visits.clear()
                namespace["getproxies"]()
                self.assertTrue(not visits)

            def test_netrc_overrides_header(self):
                self.netrc("machine model.example.invalid login demo password " + secret)
                s, a = self.session()
                self.send(s)
                self.assertTrue(a.calls[0][0].headers["Authorization"].startswith("Basic "))

            def test_default_netrc_search_uses_only_synthetic_home(self):
                os.environ.pop("NETRC")
                self.netrc("machine model.example.invalid login demo password " + secret,
                           ".netrc")
                s, a = self.session()
                self.send(s)
                self.assertTrue(a.calls[0][0].headers["Authorization"].startswith("Basic "))

            def test_explicit_auth_beats_netrc(self):
                self.netrc("machine model.example.invalid login demo password " + secret)
                s, a = self.session()
                self.send(s, auth=("explicit-demo", "synthetic-explicit"))
                expected = requests.auth._basic_auth_str("explicit-demo", "synthetic-explicit")
                self.assertTrue(a.calls[0][0].headers["Authorization"] == expected)

            def test_malformed_netrc_is_silently_ignored_by_default(self):
                self.netrc("machine model.example.invalid unsupported_keyword value")
                s, a = self.session()
                self.send(s)
                self.assertTrue(a.calls[0][0].headers["Authorization"] == "Bearer " + token)
                from netrc import NetrcParseError
                with self.assertRaises(NetrcParseError):
                    requests.utils.get_netrc_auth(origin, raise_errors=True)

            def test_missing_netrc_does_not_fail_request(self):
                s, a = self.session()
                self.send(s)
                self.assertTrue(len(a.calls) == 1)

            def test_ca_environment_precedence(self):
                os.environ["REQUESTS_CA_BUNDLE"] = str(temp_root / "requests-ca.pem")
                os.environ["CURL_CA_BUNDLE"] = str(temp_root / "curl-ca.pem")
                s, a = self.session()
                self.send(s)
                self.assertTrue(a.calls[0][1]["verify"] == os.environ["REQUESTS_CA_BUNDLE"])

            def test_curl_ca_fallback(self):
                os.environ["CURL_CA_BUNDLE"] = str(temp_root / "curl-ca.pem")
                s, a = self.session()
                self.send(s)
                self.assertTrue(a.calls[0][1]["verify"] == os.environ["CURL_CA_BUNDLE"])

            def test_explicit_ca_wins(self):
                os.environ["REQUESTS_CA_BUNDLE"] = str(temp_root / "env-ca.pem")
                s, a = self.session()
                explicit = str(temp_root / "explicit-ca.pem")
                self.send(s, verify=explicit)
                self.assertTrue(a.calls[0][1]["verify"] == explicit)

            def test_missing_ca_fails_cert_configuration_without_tls(self):
                adapter = HTTPAdapter()
                class Connection:
                    pass
                with self.assertRaises(OSError):
                    adapter.cert_verify(Connection(), origin, str(temp_root / "missing.pem"), None)

            def test_malformed_proxy_rejected_without_connection(self):
                adapter = HTTPAdapter()
                from urllib3.exceptions import LocationParseError
                with self.assertRaises(ValueError):
                    adapter.proxy_manager_for("http://[")

            def test_redirect_method_and_body_matrix(self):
                for status in (301, 302, 303, 307, 308):
                    with self.subTest(status=status):
                        s, a = self.session([(status, origin + "/next"), (200, None)])
                        response = self.send(s)
                        r, k = a.calls[1]
                        retain = status in (307, 308)
                        self.assertTrue(r.method == ("POST" if retain else "GET"))
                        self.assertTrue(r.body == (body if retain else None))
                        self.assertTrue(r.headers["Authorization"] == "Bearer " + token)
                        self.assertTrue(k["verify"] is True and k["timeout"] == 120)
                        self.assertTrue(len(response.history) == 1)

            def test_cross_host_307_strips_auth_but_forwards_body(self):
                s, a = self.session([(307, "https://other.example.invalid/chat"), (200, None)])
                self.send(s)
                r, _ = a.calls[1]
                self.assertTrue("Authorization" not in r.headers and r.body == body)

            def test_downgrade_default_forwards_body_without_auth(self):
                s, a = self.session([(308, "http://other.example.invalid/chat"), (200, None)])
                self.send(s)
                r, _ = a.calls[1]
                self.assertTrue(r.url.startswith("http://") and r.body == body)
                self.assertTrue("Authorization" not in r.headers)

            def test_redirect_target_can_receive_its_own_netrc_auth(self):
                self.netrc("machine other.example.invalid login demo password " + secret)
                s, a = self.session([(307, "https://other.example.invalid/chat"), (200, None)])
                self.send(s)
                self.assertTrue(a.calls[1][0].headers["Authorization"].startswith("Basic "))

            def test_no_redirect_setting_prevents_second_send(self):
                s, a = self.session([(307, "https://other.example.invalid/chat")])
                response = self.send(s, allow_redirects=False)
                self.assertTrue(response.status_code == 307 and len(a.calls) == 1)

            def test_synthetic_policy_rejects_unknown_and_downgrade(self):
                for target in ("https://other.example.invalid/chat",
                               "http://model.example.invalid/chat"):
                    with self.subTest(target=target):
                        s, a = self.session([(307, target)], strict=True)
                        with self.assertRaises(PolicyDenied):
                            self.send(s)
                        self.assertTrue(len(a.calls) == 1)

            def test_synthetic_policy_requires_tls_verification(self):
                # Exercise guard directly, never perform a verify=False request.
                s, a = self.session(strict=True)
                prepared = requests.Request("POST", origin, data=body).prepare()
                with self.assertRaises(PolicyDenied):
                    a.send(prepared, verify=None)
                self.send(s)
                self.assertTrue(a.calls[0][1]["verify"] is True)

            def test_redirect_limit_fails_without_network(self):
                s, a = self.session([(307, origin)] * 3)
                s.max_redirects = 1
                with self.assertRaises(requests.TooManyRedirects):
                    self.send(s)
                self.assertTrue(len(a.calls) == 2)

            def test_scalar_timeout_maps_to_connect_and_read(self):
                source = inspect.getsource(original_adapter_send)
                self.assertTrue("TimeoutSauce(connect=timeout, read=timeout)" in source)
                # Static binding plus actual urllib3 object semantics; no send.
                from urllib3.util import Timeout
                timeout = Timeout(connect=120, read=120)
                self.assertTrue(timeout.connect_timeout == 120 and timeout.read_timeout == 120)
                self.assertTrue(timeout.total is None)

        result = unittest.TextTestRunner(verbosity=2).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(TransportTests))
        if token in captured.getvalue() or secret in captured.getvalue():
            raise IsolationViolation("captured_log_secret")
        if body.decode() in captured.getvalue() or "Authorization" in captured.getvalue():
            raise IsolationViolation("captured_log_payload")
        if any(n.startswith(("src.memory_extractor", "dotenv")) for n in sys.modules):
            raise IsolationViolation("producer_imported")
        print(json.dumps({"tests": result.testsRun, "failures": len(result.failures),
                          "errors": len(result.errors), "skipped": len(result.skipped),
                          **counts}, sort_keys=True))
        return 0 if (result.wasSuccessful() and counts["network_blocker_calls"] ==
                     counts["socket_constructor_blocks"]) else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--child"]:
        raise SystemExit(run_child())
    import subprocess
    from pathlib import Path
    from offline_process import run_isolated
    completed = run_isolated(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--child"])
    # Standard unittest output contains test names and fixed assertions only.
    print(completed.stdout, end="")
    print(completed.stderr, end="", file=sys.stderr)
    raise SystemExit(completed.returncode)
