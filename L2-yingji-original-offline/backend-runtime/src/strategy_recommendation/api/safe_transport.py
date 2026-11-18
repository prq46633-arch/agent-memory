"""Independent single-attempt transport, not wired into Real dependencies.

Importing this module uses only the standard library. Session/adapter factories
are trusted application/test injection points, never HTTP request parameters.
A policy is an approval declaration, not supplier/TLS availability evidence.
"""
from dataclasses import dataclass
import hashlib
import ipaddress
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit


class SafeTransportError(Exception):
    """Only fixed, non-sensitive codes leave this transport boundary."""
    def __init__(self, code="transport_failed"):
        allowed = {"invalid_transport_policy", "invalid_transport_request",
                   "transport_policy_violation", "invalid_approved_ca",
                   "transport_failed"}
        self.code = code if code in allowed else "transport_failed"
        super().__init__(self.code)


def _reject(code):
    raise SafeTransportError(code) from None


def _canonical_url(value, *, proxy=False):
    code = "invalid_transport_policy"
    if (type(value) is not str or not value or not value.isascii()
            or any(ord(c) <= 32 or ord(c) == 127 for c in value)
            or any(c in value for c in ("\\", "%", "?", "#"))):
        _reject(code)
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        _reject(code)
    if (parsed.scheme not in (("http", "https") if proxy else ("https",))
            or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment):
        _reject(code)
    host = parsed.hostname
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        _reject(code)  # This first policy version supports DNS names only.
    labels = host.split(".")
    if (len(labels) < 2 or len(host) > 253 or host != host.lower()
            or not re.fullmatch(r"[a-z][a-z0-9-]*", labels[-1])
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x)
                   for x in labels)
            or any(x.startswith("0x") for x in labels)):
        _reject(code)
    if port is not None and not 1 <= port <= 65535:
        _reject(code)
    default = 443 if parsed.scheme == "https" else 80
    authority = host + (":" + str(port) if port is not None and port != default else "")
    path = parsed.path
    if proxy:
        if path:
            _reject(code)
    elif (not path.startswith("/") or "//" in path
          or not re.fullmatch(r"/[a-zA-Z0-9._~/-]*", path)
          or any(part in (".", "..") for part in path.split("/"))):
        _reject(code)
    # Do not silently canonicalize confusable inputs, case or explicit defaults.
    if value != parsed.scheme + "://" + authority + path:
        _reject(code)
    return value


def _positive_timeout(value):
    return (type(value) in (int, float) and math.isfinite(value)
            and 0 < value <= 120)


@dataclass(frozen=True)
class TransportPolicy:
    allowed_endpoints: tuple[str, ...]
    proxy_mode: str = "disabled"
    approved_proxy: str | None = None
    ca_mode: str = "default"
    approved_ca_path: Path | None = None
    approved_ca_sha256: str | None = None
    connect_timeout: float = 120
    read_timeout: float = 120
    allow_redirects: bool = False

    def __post_init__(self):
        if (type(self.allowed_endpoints) is not tuple or not self.allowed_endpoints
                or any(type(x) is not str for x in self.allowed_endpoints)
                or len(set(self.allowed_endpoints)) != len(self.allowed_endpoints)):
            _reject("invalid_transport_policy")
        for endpoint in self.allowed_endpoints:
            _canonical_url(endpoint)
        if type(self.allow_redirects) is not bool or self.allow_redirects:
            _reject("invalid_transport_policy")
        if not all(_positive_timeout(v) for v in
                   (self.connect_timeout, self.read_timeout)):
            _reject("invalid_transport_policy")
        if self.proxy_mode == "disabled":
            if self.approved_proxy is not None:
                _reject("invalid_transport_policy")
        elif self.proxy_mode == "explicit":
            _canonical_url(self.approved_proxy, proxy=True)
        else:
            _reject("invalid_transport_policy")
        if self.ca_mode == "default":
            if self.approved_ca_path is not None or self.approved_ca_sha256 is not None:
                _reject("invalid_transport_policy")
        elif self.ca_mode == "approved":
            if (not isinstance(self.approved_ca_path, Path)
                    or not self.approved_ca_path.is_absolute()
                    or type(self.approved_ca_sha256) is not str
                    or not re.fullmatch("[0-9a-f]{64}", self.approved_ca_sha256)):
                _reject("invalid_transport_policy")
        else:
            _reject("invalid_transport_policy")

    @property
    def digest(self):
        # Secrets cannot enter these fields: credential-bearing URLs are rejected.
        data = dict(vars(self))
        if self.approved_ca_path is not None:
            data["approved_ca_path"] = str(self.approved_ca_path)
        encoded = json.dumps(data, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


def _verify(policy):
    if policy.ca_mode == "default":
        return True
    try:
        path = policy.approved_ca_path
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != policy.approved_ca_sha256:
            _reject("invalid_approved_ca")
    except OSError:
        _reject("invalid_approved_ca")
    return str(path)


def _proxies(policy):
    return {} if policy.proxy_mode == "disabled" else {"https": policy.approved_proxy}


class _SendGuard:
    def __init__(self, adapter, session, policy, url, headers, body, timeout, verify):
        self.adapter, self.session, self.policy = adapter, session, policy
        self.url, self.headers, self.body = url, headers, body
        self.timeout, self.verify = timeout, verify
        self.sent = False
        self.closed = False

    def send(self, request, **kwargs):
        expected = {"stream": False, "timeout": self.timeout,
                    "verify": self.verify, "cert": None,
                    "proxies": _proxies(self.policy)}
        if (self.sent or request.url != self.url
                or request.url not in self.policy.allowed_endpoints
                or request.method != "POST" or type(request.body) is not bytes
                or request.body != self.body
                or {k.lower(): v for k, v in request.headers.items()} != self.headers
                or getattr(request, "_cookies", None)
                or request.hooks != {"response": []}
                or set(kwargs) != set(expected)
                or kwargs != expected
                or type(kwargs.get("verify")) is not type(self.verify)
                or self.session.trust_env is not False
                or self.session.auth is not None or self.session.cookies
                or self.session.proxies or self.session.params
                or self.session.cert is not None
                or self.session.verify is not True
                or self.session.hooks != {"response": []}):
            _reject("transport_policy_violation")
        # Recheck CA at the last local boundary; file replacement after this
        # check still requires filesystem/deployment controls.
        if _verify(self.policy) != self.verify:
            _reject("invalid_approved_ca")
        self.sent = True  # Even a failing delegate never gets an automatic retry.
        return self.adapter.send(request, **kwargs)

    def close(self):
        if not self.closed:
            self.closed = True
            self.adapter.close()


@dataclass(frozen=True)
class SafeTransportFactory:
    policy: TransportPolicy

    def __post_init__(self):
        if type(self.policy) is not TransportPolicy:
            _reject("invalid_transport_policy")

    def create(self):
        """Create a callable. No Session/import/credential/filesystem I/O here."""
        return SafePost(self.policy)


class SafePost:
    def __init__(self, policy, *, session_factory=None, adapter_factory=None):
        if type(policy) is not TransportPolicy:
            _reject("invalid_transport_policy")
        self.policy = policy
        self._session_factory = session_factory
        self._adapter_factory = adapter_factory

    def __call__(self, url, *, headers, data, timeout, **extra):
        session = None
        guard = None
        adapter = None
        try:
            if (extra or type(url) is not str or url not in self.policy.allowed_endpoints
                    or type(headers) is not dict or type(data) is not bytes or not data):
                _reject("invalid_transport_request")
            normalized = {}
            for key, value in headers.items():
                if (type(key) is not str or type(value) is not str
                        or key.lower() in normalized
                        or not key.isascii() or not value.isascii()
                        or any(ord(c) < 32 or ord(c) == 127 for c in key + value)):
                    _reject("invalid_transport_request")
                normalized[key.lower()] = value
            if (set(normalized) != {"authorization", "content-type"}
                    or not normalized["authorization"].startswith("Bearer ")
                    or not normalized["authorization"][7:].strip()
                    or normalized["content-type"] != "application/json"):
                _reject("invalid_transport_request")
            expected_timeout = (self.policy.connect_timeout, self.policy.read_timeout)
            if type(timeout) in (int, float):
                actual_timeout = (timeout, timeout)
            elif type(timeout) is tuple and len(timeout) == 2:
                actual_timeout = timeout
            else:
                _reject("invalid_transport_request")
            if (not all(_positive_timeout(v) for v in actual_timeout)
                    or actual_timeout != expected_timeout):
                _reject("invalid_transport_request")
            verify = _verify(self.policy)
            # Delayed third-party import; default application/Mock never imports
            # this module unless explicitly used.
            import requests
            from requests.adapters import HTTPAdapter
            session = (self._session_factory or requests.Session)()
            if (not isinstance(session, requests.Session) or session.auth is not None
                    or session.cookies or session.params or session.proxies
                    or session.cert is not None or session.verify is not True
                    or session.hooks != {"response": []}):
                _reject("transport_policy_violation")
            session.trust_env = False
            session.headers.clear()
            prepared_headers = dict(normalized)
            prepared_headers.update({"accept": "application/json",
                                     "accept-encoding": "identity",
                                     "connection": "close",
                                     "user-agent": "agent-memory-safe-transport/1"})
            prepared = session.prepare_request(requests.Request(
                "POST", url, headers=prepared_headers, data=data))
            expected_headers = dict(prepared_headers)
            expected_headers["content-length"] = str(len(data))
            # Close unused stock adapters, then replace only this local Session.
            for old_adapter in session.adapters.values():
                old_adapter.close()
            session.adapters.clear()
            adapter = (self._adapter_factory or
                       (lambda: HTTPAdapter(max_retries=0)))()
            guard = _SendGuard(adapter, session, self.policy, url,
                               expected_headers, data, expected_timeout, verify)
            session.mount("https://", guard)
            session.mount("http://", guard)
            response = session.send(prepared, stream=False, timeout=expected_timeout,
                                    verify=verify, cert=None,
                                    proxies=_proxies(self.policy), allow_redirects=False)
            if not guard.sent or response.history:
                _reject("transport_policy_violation")
            return response
        except SafeTransportError:
            raise
        except Exception:
            # Intentional I/O boundary: never expose raw requests/path/key text.
            raise SafeTransportError("transport_failed") from None
        finally:
            # A close failure is also sensitive; never replace it with raw text.
            try:
                if session is not None:
                    session.close()
            except Exception:
                raise SafeTransportError("transport_failed") from None
            finally:
                if guard is not None:
                    try:
                        guard.close()
                    except Exception:
                        raise SafeTransportError("transport_failed") from None
                elif adapter is not None:
                    try:
                        adapter.close()
                    except Exception:
                        raise SafeTransportError("transport_failed") from None
