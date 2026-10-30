"""Isolated Windows Mock integration server; no Real mode and no installs.

Run with an approved venv Python and -I -B. Only 127.0.0.1 TCP is allowed.
The new work directory is retained after exit, including failures. This is a
guard for reviewed Python code, not an OS sandbox for malicious native code.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
from urllib.parse import unquote, urlsplit
import uuid

REPO = Path(__file__).resolve().parents[1]
MOVIE_SHA256 = "c16ee024d811fc8701aa28276d31f3114a6bf9425ac3eeea47452e94d3c5217d"
DEMO_USER_ID = 15002
DEFAULT_ORIGIN = "http://127.0.0.1:8765"


class LauncherError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class BoundaryViolation(BaseException):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise LauncherError("invalid_arguments")


def validate_port(value):
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise LauncherError("invalid_port") from None
    if isinstance(value, bool) or str(port) != str(value) or not 1 <= port <= 65535:
        raise LauncherError("invalid_port")
    return port


def validate_origin(value):
    if not isinstance(value, str):
        raise LauncherError("invalid_origin")
    try:
        parsed = urlsplit(value)
        port = parsed.port
        valid = (parsed.scheme == "http" and parsed.hostname == "127.0.0.1"
                 and port is not None and 1 <= port <= 65535
                 and value == "http://127.0.0.1:" + str(port))
    except ValueError:
        valid = False
    if not valid:
        raise LauncherError("invalid_origin")
    return value


def checked_path(value):
    path = Path(value)
    if not path.is_absolute():
        raise LauncherError("absolute_path_required")
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise LauncherError("linked_path_rejected")
    return path.resolve()


def validate_inputs(work_dir, movie_source, port, origins):
    work = checked_path(work_dir)
    source = checked_path(movie_source)
    if work.exists():
        raise LauncherError("work_dir_exists")
    if not work.parent.is_dir() or not source.is_file():
        raise LauncherError("invalid_path")
    if (work.is_relative_to(REPO) or REPO.is_relative_to(work)
            or work.is_relative_to(Path(sys.prefix).resolve())
            or source.is_relative_to(work)):
        raise LauncherError("unsafe_work_dir")
    selected = tuple(validate_origin(x) for x in origins)
    if len(set(selected)) != len(selected) or not selected:
        raise LauncherError("invalid_origin")
    selected_port = validate_port(port)
    if any(urlsplit(x).port == selected_port for x in selected):
        raise LauncherError("frontend_api_port_collision")
    return {"work_dir": str(work), "movie_source": str(source),
            "port": selected_port, "origins": list(selected)}


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def child_environment(work):
    """No os.environ copy; only operational fields and OS directory metadata."""
    root = str(Path(work).resolve())
    env = {"TEMP": root, "TMP": root, "TMPDIR": root, "HOME": root,
           "USERPROFILE": root, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
           "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    if os.name != "nt":
        raise LauncherError("windows_only")
    import ctypes
    from ctypes import wintypes
    function = ctypes.windll.kernel32.GetWindowsDirectoryW
    function.argtypes = [wintypes.LPWSTR, wintypes.UINT]
    function.restype = wintypes.UINT
    buffer = ctypes.create_unicode_buffer(32768)
    length = function(buffer, len(buffer))
    if not length or length >= len(buffer):
        raise LauncherError("system_directory_unavailable")
    env["SYSTEMROOT"] = env["WINDIR"] = buffer.value
    return env


class Boundary:
    """Process-lifetime Python guards, installed before application imports."""
    def __init__(self, work_dir, *, server=False):
        self.work = Path(work_dir).resolve()
        self.server = server
        self.counts = {name: 0 for name in (
            "blocked_connection", "blocked_dns", "blocked_model_import",
            "blocked_requests_import", "blocked_credential_file",
            "blocked_credential_environment", "blocked_write", "blocked_registry",
            "blocked_subprocess", "allowed_connect", "allowed_bind", "numeric_resolution")}

    def deny(self, code):
        self.counts[code] += 1
        raise BoundaryViolation(code)

    def find_spec(self, fullname, path=None, target=None):
        if fullname == "requests" or fullname.startswith("requests."):
            self.deny("blocked_requests_import")
        if (fullname in ("src", "dotenv", "memory_extractor", "src.memory_extractor")
                or fullname.startswith(("dotenv.", "memory_extractor.", "src.memory_extractor."))
                or fullname in (
                    "strategy_recommendation.api.fixed_source_provider",
                    "strategy_recommendation.api.real_loaders",
                    "strategy_recommendation.api.real_preflight",
                    "strategy_recommendation.api.transport_binding")):
            self.deny("blocked_model_import")
        return None

    def writable(self, value):
        if isinstance(value, (str, bytes)):
            path = Path(os.fsdecode(value)).resolve()
            if not path.is_relative_to(self.work):
                self.deny("blocked_write")

    def address(self, sock, address):
        if (sock.family != socket.AF_INET
                or (sock.type & 15) != socket.SOCK_STREAM
                or not isinstance(address, tuple) or len(address) != 2
                or address[0] != "127.0.0.1"):
            self.deny("blocked_connection")

    def audit(self, event, args):
        if event in ("socket.connect", "socket.bind"):
            self.address(args[0], args[1])
            self.counts["allowed_connect" if event == "socket.connect" else "allowed_bind"] += 1
        elif event.startswith(("socket.gethost", "socket.getname", "socket.getaddrinfo")):
            self.deny("blocked_dns")
        elif event in ("socket.sendto", "socket.sendmsg"):
            self.deny("blocked_connection")
        elif event.startswith("winreg."):
            self.deny("blocked_registry")
        elif self.server and event in ("subprocess.Popen", "os.system", "os.posix_spawn"):
            self.deny("blocked_subprocess")
        elif event == "open":
            name = Path(os.fsdecode(args[0])).name.lower() if isinstance(args[0], (str, bytes)) else ""
            if name.startswith(".env") or name in (".netrc", "_netrc"):
                self.deny("blocked_credential_file")
            mode, flags = args[1], args[2]
            if ((isinstance(mode, str) and any(x in mode for x in "wax+"))
                    or (isinstance(flags, int) and flags & (
                        os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))):
                self.writable(args[0])
        elif event in ("os.mkdir", "os.remove", "os.rmdir", "os.chmod", "os.utime", "os.truncate"):
            self.writable(args[0])
        elif event in ("os.rename", "os.link", "os.symlink"):
            self.writable(args[0])
            self.writable(args[1])
        elif event == "sqlite3.connect":
            database = args[0]
            if database == ":memory:":
                return
            if isinstance(database, str) and database.startswith("file:"):
                parsed = urlsplit(database)
                if parsed.netloc:
                    self.deny("blocked_write")
                database = unquote(parsed.path)
                if os.name == "nt" and len(database) > 2 and database[0] == "/" and database[2] == ":":
                    database = database[1:]
            self.writable(database)

    def numeric(self, host, port, family=0, type=0, proto=0, flags=0):
        if (host not in ("127.0.0.1", b"127.0.0.1")
                or family not in (0, socket.AF_INET)
                or type not in (0, socket.SOCK_STREAM) or proto not in (0, socket.IPPROTO_TCP)):
            self.deny("blocked_dns")
        self.counts["numeric_resolution"] += 1
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
                 ("127.0.0.1", int(port)))]

    def install(self):
        for name in tuple(sys.modules):
            self.find_spec(name)
        sys.meta_path.insert(0, self)
        sys.addaudithook(self.audit)
        socket.getaddrinfo = self.numeric
        def no_dns(*args, **kwargs):
            self.deny("blocked_dns")
        for name in ("gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getnameinfo", "getfqdn"):
            setattr(socket, name, no_dns)
        environment_type = type(os.environ)
        original = environment_type.__getitem__
        def safe_item(environment, key):
            name = os.fsdecode(key).upper()
            if (any(word in name for word in (
                    "API_KEY", "SECRET", "TOKEN", "PASSWORD", "CREDENTIAL", "AUTHORIZATION"))
                    or name in ("NETRC", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
                                "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE")):
                self.deny("blocked_credential_environment")
            return original(environment, key)
        environment_type.__getitem__ = safe_item
        return self


def port_available(port):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", port))
    except OSError:
        return False
    return True


def record(work, event, **fields):
    data = {"event": event, **fields}
    with (Path(work) / "events.jsonl").open("a", encoding="utf-8") as output:
        output.write(json.dumps(data, ensure_ascii=True) + "\n")
    print(json.dumps(data, ensure_ascii=True), flush=True)


def prepare_work(settings, *, seed=False):
    work = Path(settings["work_dir"])
    source = Path(settings["movie_source"])
    if source.stat().st_size != 16240640 or sha256(source) != MOVIE_SHA256:
        raise LauncherError("movie_source_mismatch")
    work.mkdir(exist_ok=False)
    target = work / "movies.sqlite3"
    with source.open("rb") as incoming, target.open("xb") as outgoing:
        for chunk in iter(lambda: incoming.read(1024 * 1024), b""):
            outgoing.write(chunk)
    if sha256(target) != MOVIE_SHA256 or sha256(source) != MOVIE_SHA256:
        raise LauncherError("movie_copy_mismatch")
    with (work / "memory.sqlite3").open("xb"):
        pass
    manifest = {**settings, "schema_version": 1, "ticket": uuid.uuid4().hex,
                "movie_sha256": MOVIE_SHA256, "seed": bool(seed)}
    with (work / "run.json").open("x", encoding="utf-8") as output:
        json.dump(manifest, output, ensure_ascii=True, indent=2)
    return manifest


def check_child_environment(work):
    expected = set(child_environment(work))
    if set(os.environ) != expected:
        raise LauncherError("unsanitized_child_environment")
    for name in ("TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE"):
        if Path(os.environ[name]).resolve() != work:
            raise LauncherError("unsanitized_child_environment")


def load_manifest(work, ticket):
    manifest = json.loads((work / "run.json").read_text(encoding="utf-8"))
    if (set(manifest) != {"work_dir", "movie_source", "port", "origins", "schema_version",
                         "ticket", "movie_sha256", "seed"}
            or manifest["schema_version"] != 1 or manifest["ticket"] != ticket
            or Path(manifest["work_dir"]) != work or manifest["movie_sha256"] != MOVIE_SHA256
            or type(manifest["seed"]) is not bool):
        raise LauncherError("invalid_run_manifest")
    validate_port(manifest["port"])
    for origin in manifest["origins"]:
        validate_origin(origin)
    if (work / "child.started").exists() or (work / "memory.sqlite3").stat().st_size != 0:
        raise LauncherError("run_already_started")
    if (checked_path(work / "movies.sqlite3") != work / "movies.sqlite3"
            or sha256(work / "movies.sqlite3") != MOVIE_SHA256):
        raise LauncherError("movie_copy_mismatch")
    with (work / "child.started").open("x"):
        pass
    return manifest


def seed_demo(work):
    from storage_memory.db import connect, init_db
    from storage_memory.store import MemoryStore
    conn = connect(str(work / "memory.sqlite3"))
    try:
        init_db(conn)
        store = MemoryStore(conn)
        sid = store.start_session(DEMO_USER_ID, "mock-local-fixture-v1")
        for turn, genre in enumerate(("comedy", "action"), 1):
            text = "synthetic demo preference " + genre
            store.apply_candidates(DEMO_USER_ID, sid, turn, {
                "status": "ok", "source_text": text, "candidates": [{
                    "intent": "assert", "about": "self", "layer": "long", "type": "genre",
                    "value": genre, "seen": "unknown", "sentiment": "like",
                    "strength": "medium", "evidence": text}]})
        return {"user_id": DEMO_USER_ID, "session_id": sid, "memory_count": 2,
                "scope": "synthetic long genre preferences only"}
    finally:
        conn.close()


def stdin_shutdown(callback):
    """Pipe control without a daemon thread holding a buffered-stdin lock."""
    if sys.stdin.isatty():
        return
    def read():
        pending = b""
        while True:
            try:
                chunk = os.read(sys.stdin.fileno(), 512)
            except OSError:
                return
            if not chunk:
                return
            pending += chunk
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                if line.strip() == b"shutdown":
                    callback()
                    return
            if len(pending) > 4096:
                pending = b""
    threading.Thread(target=read, daemon=True).start()


@contextmanager
def draining_signals(server):
    """SIGINT/TERM/BREAK request draining; repeated signals do not force exit."""
    previous = {}
    def stop(signum, frame):
        server.should_exit = True
    for kind in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGBREAK", signal.SIGINT)):
        if kind not in previous:
            previous[kind] = signal.signal(kind, stop)
    try:
        yield
    finally:
        for kind, handler in previous.items():
            signal.signal(kind, handler)


def serve_child(work, ticket):
    check_child_environment(work)
    boundary = Boundary(work, server=True).install()
    server = None
    prepared = False
    try:
        manifest = load_manifest(work, ticket)
        prepared = True
        if not port_available(manifest["port"]):
            raise LauncherError("port_in_use")
        sys.path[:0] = [str(REPO / "src"), str(REPO)]
        # Application dependencies are imported only after environment/network guards.
        import asyncio
        import uvicorn
        from strategy_recommendation.api.app import create_app
        from strategy_recommendation.api.config import AppConfig
        from strategy_recommendation.api.mock_dependencies import MOCK_DEPENDENCIES
        from strategy_recommendation.request_coordinator import ExecutionConfig
        fixture = seed_demo(work) if manifest["seed"] else None
        config = AppConfig(memory_db_path=work / "memory.sqlite3",
            movie_db_path=work / "movies.sqlite3",
            execution=ExecutionConfig(10, 31, 3, 10, MOCK_DEPENDENCIES.profile),
            cors_origins=tuple(manifest["origins"]), workers=1)
        app = create_app(config, dependencies=MOCK_DEPENDENCIES)
        class LocalServer(uvicorn.Server):
            @contextmanager
            def capture_signals(self):
                with draining_signals(self):
                    yield

            async def startup(self, sockets=None):
                await super().startup(sockets)
                if self.started:
                    record(work, "ready", pid=os.getpid(), host="127.0.0.1",
                        port=manifest["port"], url="http://127.0.0.1:" + str(manifest["port"]),
                        mode="mock", workers=1, reload=False, fixture=fixture)

        server = LocalServer(uvicorn.Config(app, host="127.0.0.1", port=manifest["port"],
            workers=1, reload=False, http="h11", ws="none", lifespan="on",
            access_log=False, log_level="info", timeout_graceful_shutdown=None))
        def stop_server():
            server.should_exit = True
        stdin_shutdown(stop_server)
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(server.serve())
        if not server.started:
            raise LauncherError("startup_failed")
        record(work, "stopped", pid=os.getpid(), boundary=boundary.counts)
        return 0
    except (Exception, BoundaryViolation, SystemExit) as error:
        code = error.code if isinstance(error, (LauncherError, BoundaryViolation)) else "startup_failed"
        if prepared:
            record(work, "failed", code=code, boundary=boundary.counts)
        else:
            print(json.dumps({"event": "error", "code": code}), file=sys.stderr, flush=True)
        return 2


def run_parent(settings, *, seed=False):
    work = Path(settings["work_dir"])
    boundary = Boundary(work).install()
    if not port_available(settings["port"]):
        raise LauncherError("port_in_use")
    manifest = prepare_work(settings, seed=seed)
    record(work, "prepared", mode="mock", work_dir=str(work), movie_sha256=MOVIE_SHA256)
    command = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()),
               "_serve", "--work-dir", str(work), "--ticket", manifest["ticket"]]
    # This process never imports the API; the child receives no inherited secrets.
    proc = subprocess.Popen(command, env=child_environment(work), cwd=work,
                            stdin=subprocess.PIPE, text=True, encoding="utf-8")
    stop_lock = threading.Lock()
    def stop():
        with stop_lock:
            if proc.poll() is None:
                try:
                    proc.stdin.write("shutdown\n")
                    proc.stdin.flush()
                except (OSError, ValueError):
                    pass
    stdin_shutdown(stop)
    try:
        while True:
            try:
                code = proc.wait()
                break
            except KeyboardInterrupt:
                stop()
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass
    released = port_available(settings["port"])
    source_unchanged = sha256(settings["movie_source"]) == MOVIE_SHA256
    copy_unchanged = sha256(work / "movies.sqlite3") == MOVIE_SHA256
    record(work, "finished", child_exit=code, port_released=released,
           source_unchanged=source_unchanged, movie_copy_unchanged=copy_unchanged,
           boundary=boundary.counts, work_dir_retained=True)
    return 0 if code == 0 and released and source_unchanged and copy_unchanged else 2


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if os.name != "nt":
            raise LauncherError("windows_only")
        if argv[:1] == ["_serve"]:
            parser = Parser(add_help=False)
            parser.add_argument("--work-dir", required=True)
            parser.add_argument("--ticket", required=True)
            args = parser.parse_args(argv[1:])
            work = checked_path(args.work_dir)
            if (work.is_relative_to(REPO) or REPO.is_relative_to(work)
                    or work.is_relative_to(Path(sys.prefix).resolve())):
                raise LauncherError("unsafe_work_dir")
            return serve_child(work, args.ticket)
        parser = Parser(description=__doc__)
        parser.add_argument("--work-dir", required=True, help="New absolute directory; retained on exit.")
        parser.add_argument("--movie-source", required=True, help="Approved v3.3 movie database; read/copy only.")
        parser.add_argument("--port", required=True, help="Free API TCP port, 1..65535; host is fixed.")
        parser.add_argument("--frontend-origin", action="append",
                            help="Exact http://127.0.0.1:PORT; repeatable. Default: " + DEFAULT_ORIGIN)
        parser.add_argument("--seed-demo-memories", action="store_true",
                            help="Seed user 15002 with two synthetic genre memories.")
        args = parser.parse_args(argv)
        settings = validate_inputs(args.work_dir, args.movie_source, args.port,
                                   args.frontend_origin or (DEFAULT_ORIGIN,))
        return run_parent(settings, seed=args.seed_demo_memories)
    except (LauncherError, BoundaryViolation) as error:
        print(json.dumps({"event": "error", "code": error.code}), file=sys.stderr, flush=True)
        return 2
    except (OSError, ValueError):
        print(json.dumps({"event": "error", "code": "launcher_failed"}), file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
