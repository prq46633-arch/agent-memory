"""Launcher unit/isolation tests; standalone --tcp enables real loopback tests.

Run: approved-python -I -B tests/test_mock_local_launcher.py --tcp
unittest discovery runs pure/guarded subprocess cases, but explicitly skips the
TCP class: tests/run_offline_tests.py intentionally forbids every socket.
"""
from contextlib import redirect_stderr
import hashlib
import http.client
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/run_mock_local.py"
spec = importlib.util.spec_from_file_location("mock_local_launcher_under_test", SCRIPT)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)
SOURCE = ROOT / "data/movie_matching/redial_v33.db"
TCP = __name__ == "__main__" and "--tcp" in sys.argv


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="mock-launcher-case-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.work = self.root / "run"

    def settings(self):
        return launcher.validate_inputs(self.work, SOURCE, 18080, (launcher.DEFAULT_ORIGIN,))

    def probe(self, operation, before=""):
        work = self.root / "probe"
        work.mkdir()
        code = (
            "import importlib.util,json,sys,os,socket\n"
            "from pathlib import Path\n"
            f"s=importlib.util.spec_from_file_location('launcher_probe',{str(SCRIPT)!r})\n"
            "m=importlib.util.module_from_spec(s);s.loader.exec_module(m)\n"
            f"work=Path({str(work)!r})\n" + before + "\n"
            "g=m.Boundary(work).install()\n"
            "try:\n"
            + "".join("    " + line + "\n" for line in operation.splitlines())
            + "except m.BoundaryViolation as e:\n"
              "    print(json.dumps({'blocked':e.code,'counts':g.counts}))\n"
              "else:\n"
              "    print(json.dumps({'blocked':None,'counts':g.counts}))\n")
        result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", code],
            env=launcher.child_environment(work), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_port_types_and_range(self):
        for value in (True, 0, -1, 65536, 1.5, "08000", "bad"):
            with self.subTest(value=value), self.assertRaises(launcher.LauncherError):
                launcher.validate_port(value)
        self.assertEqual(launcher.validate_port("8000"), 8000)

    def test_origin_strict_loopback(self):
        for value in ("*", "http://localhost:8765", "http://127.0.0.1:8765/",
                      "http://user:synthetic@127.0.0.1:8765", "https://127.0.0.1:8765",
                      "http://example.invalid:8765", "http://127.0.0.1:0"):
            with self.subTest(value=value), self.assertRaises(launcher.LauncherError):
                launcher.validate_origin(value)
        self.assertEqual(launcher.validate_origin(launcher.DEFAULT_ORIGIN), launcher.DEFAULT_ORIGIN)

    def test_no_host_or_real_switch(self):
        for option in ("--host", "--real", "--reload", "--workers"):
            with self.subTest(option=option), redirect_stderr(io.StringIO()) as captured:
                self.assertEqual(launcher.main([option, "synthetic"]), 2)
                self.assertIn("invalid_arguments", captured.getvalue())

    def test_existing_directory_is_not_changed(self):
        self.work.mkdir()
        marker = self.work / "preserve.txt"
        marker.write_text("synthetic", encoding="utf-8")
        with self.assertRaises(launcher.LauncherError) as caught:
            self.settings()
        self.assertEqual(caught.exception.code, "work_dir_exists")
        self.assertEqual(marker.read_text(), "synthetic")
        self.assertEqual(list(self.work.iterdir()), [marker])

    def test_relative_and_repository_work_paths_rejected(self):
        with self.assertRaises(launcher.LauncherError):
            launcher.validate_inputs(Path("relative"), SOURCE, 18080, (launcher.DEFAULT_ORIGIN,))
        with self.assertRaises(launcher.LauncherError):
            launcher.validate_inputs(ROOT / "synthetic-never-created", SOURCE, 18080, (launcher.DEFAULT_ORIGIN,))

    def test_origin_port_collision_rejected(self):
        with self.assertRaises(launcher.LauncherError):
            launcher.validate_inputs(self.work, SOURCE, 8765, (launcher.DEFAULT_ORIGIN,))

    def test_hash_mismatch_creates_no_work_directory(self):
        source = self.root / "synthetic.db"
        source.write_bytes(b"synthetic-not-the-approved-database")
        settings = launcher.validate_inputs(self.work, source, 18080, (launcher.DEFAULT_ORIGIN,))
        with self.assertRaises(launcher.LauncherError) as caught:
            launcher.prepare_work(settings)
        self.assertEqual(caught.exception.code, "movie_source_mismatch")
        self.assertFalse(self.work.exists())

    def test_copy_and_new_memory_are_isolated(self):
        before = launcher.sha256(SOURCE)
        manifest = launcher.prepare_work(self.settings())
        self.assertEqual(launcher.sha256(self.work / "movies.sqlite3"), before)
        self.assertEqual(launcher.sha256(SOURCE), before)
        self.assertFalse((self.work / "movies.sqlite3").samefile(SOURCE))
        self.assertEqual((self.work / "memory.sqlite3").stat().st_size, 0)
        self.assertEqual(manifest["origins"], [launcher.DEFAULT_ORIGIN])
        self.assertNotEqual(self.work / "memory.sqlite3", self.work / "movies.sqlite3")

    def test_preparation_never_reuses_previous_run(self):
        first = launcher.prepare_work(self.settings())
        before = launcher.sha256(self.work / "run.json")
        second_work = self.root / "second"
        second = launcher.prepare_work(launcher.validate_inputs(second_work, SOURCE, 18080, (launcher.DEFAULT_ORIGIN,)))
        self.assertNotEqual(first["ticket"], second["ticket"])
        self.assertEqual(launcher.sha256(self.work / "run.json"), before)
        with self.assertRaises(launcher.LauncherError):
            self.settings()

    def test_environment_is_explicit_and_has_no_credentials(self):
        self.work.mkdir()
        env = launcher.child_environment(self.work)
        self.assertEqual(set(env), {"TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR",
            "PYTHONDONTWRITEBYTECODE", "PYTHONUTF8", "PYTEST_DISABLE_PLUGIN_AUTOLOAD"})
        self.assertEqual(Path(env["HOME"]), self.work)

    def test_sigint_drains_without_forcing_and_restores_handler(self):
        operation = (
            "import signal\n"
            "class Server:\n should_exit=False\n force_exit=False\n"
            "server=Server();old=signal.getsignal(signal.SIGINT)\n"
            "with m.draining_signals(server):\n"
            " signal.raise_signal(signal.SIGINT)\n"
            " signal.raise_signal(signal.SIGINT)\n"
            " assert server.should_exit and not server.force_exit\n"
            "assert signal.getsignal(signal.SIGINT)==old")
        self.assertIsNone(self.probe(operation)["blocked"])

    def test_external_connect_is_blocked_before_kernel(self):
        result = self.probe("s=socket.socket();s.connect(('192.0.2.1',443))")
        self.assertEqual(result["blocked"], "blocked_connection")

    def test_wildcard_bind_blocked(self):
        self.assertEqual(self.probe("s=socket.socket();s.bind(('0.0.0.0',0))")["blocked"], "blocked_connection")

    def test_external_dns_blocked(self):
        self.assertEqual(self.probe("socket.getaddrinfo('model.example.invalid',443)")["blocked"], "blocked_dns")

    def test_real_source_import_blocked(self):
        self.assertEqual(self.probe("import src.memory_extractor.llm_utils")["blocked"], "blocked_model_import")

    def test_requests_import_blocked(self):
        self.assertEqual(self.probe("import requests")["blocked"], "blocked_requests_import")

    def test_dotenv_import_blocked(self):
        self.assertEqual(self.probe("import dotenv")["blocked"], "blocked_model_import")

    def test_dotenv_file_read_blocked(self):
        result = self.probe("(work/'.env').read_text()", "(work/'.env').write_text('synthetic')")
        self.assertEqual(result["blocked"], "blocked_credential_file")

    def test_netrc_file_read_blocked(self):
        result = self.probe("(work/'.netrc').read_text()", "(work/'.netrc').write_text('synthetic')")
        self.assertEqual(result["blocked"], "blocked_credential_file")

    def test_credential_environment_query_blocked(self):
        result = self.probe("os.getenv('DEEPSEEK_API_KEY')", "os.environ['DEEPSEEK_API_KEY']='synthetic-not-real'")
        self.assertEqual(result["blocked"], "blocked_credential_environment")

    def test_writes_outside_owned_directory_blocked(self):
        result = self.probe("(work.parent/'outside.txt').write_text('synthetic')")
        self.assertEqual(result["blocked"], "blocked_write")
        self.assertFalse((self.root / "outside.txt").exists())

    def test_fixture_uses_public_store_and_closes_connection(self):
        work = self.root / "fixture"
        work.mkdir()
        code = (
            "import importlib.util,sys,json\nfrom pathlib import Path\n"
            f"s=importlib.util.spec_from_file_location('launcher_fixture',{str(SCRIPT)!r})\n"
            "m=importlib.util.module_from_spec(s);s.loader.exec_module(m)\n"
            f"work=Path({str(work)!r});m.Boundary(work).install()\n"
            f"sys.path[:0]=[{str(ROOT/'src')!r},{str(ROOT)!r}]\n"
            "fixture=m.seed_demo(work)\n"
            "from storage_memory.db import connect\nfrom storage_memory.store import MemoryStore\n"
            "c=connect(str(work/'memory.sqlite3'))\n"
            "try:\n rows=MemoryStore(c).list_memories(m.DEMO_USER_ID)\n"
            "finally:\n c.close()\n"
            "assert len(rows)==2 and all(x['user_id']==m.DEMO_USER_ID for x in rows)\n"
            "print(json.dumps(fixture))\n")
        result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", code],
            env=launcher.child_environment(work), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["user_id"], 15002)


@unittest.skipUnless(TCP, "real loopback cases require standalone --tcp; offline suite keeps socket blocking")
class LauncherTCPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="mock-launcher-tcp-")
        self.root = Path(self.tmp.name)
        self.processes = []
        self.addCleanup(self.cleanup)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]

    def cleanup(self):
        for proc, work in self.processes:
            if proc.poll() is None:
                try:
                    proc.stdin.write("shutdown\n")
                    proc.stdin.flush()
                    proc.wait(timeout=30)
                except Exception:
                    ready = next((x for x in self.events(work) if x["event"] == "ready"), None)
                    if ready:
                        os.kill(ready["pid"], signal.SIGTERM)
                    proc.terminate()
                    proc.wait(timeout=10)
            if proc.stdin:
                proc.stdin.close()
            proc.stdout.close()
            proc.stderr.close()
        self.tmp.cleanup()

    def events(self, work):
        path = work / "events.jsonl"
        if not path.exists():
            return []
        result = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                result.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        return result

    def launch(self, work, seed=False):
        command = [sys.executable, "-I", "-B", "-X", "utf8", str(SCRIPT),
            "--work-dir", str(work), "--movie-source", str(SOURCE), "--port", str(self.port)]
        if seed:
            command.append("--seed-demo-memories")
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", env=launcher.child_environment(self.root))
        self.processes.append((proc, work))
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            ready = next((x for x in self.events(work) if x["event"] == "ready"), None)
            if ready:
                self.assertEqual(ready["host"], "127.0.0.1")
                self.assertEqual(ready["mode"], "mock")
                self.assertEqual(ready["workers"], 1)
                self.assertIs(ready["reload"], False)
                return proc, ready
            if proc.poll() is not None:
                self.fail("launcher exited before ready: " + proc.stderr.read())
            time.sleep(.05)
        self.fail("launcher startup timeout")

    def http(self, method, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            data = None if body is None else json.dumps(body).encode()
            connection.request(method, path, body=data, headers={"Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def stop(self, proc, work):
        proc.stdin.write("shutdown\n")
        proc.stdin.flush()
        proc.wait(timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr.read())
        finished = next(x for x in self.events(work) if x["event"] == "finished")
        self.assertTrue(finished["port_released"])
        self.assertTrue(finished["source_unchanged"] and finished["movie_copy_unchanged"])
        stopped = next(x for x in self.events(work) if x["event"] == "stopped")
        self.assertTrue(all(value == 0 for key, value in stopped["boundary"].items() if key.startswith("blocked_")))
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", self.port))
        self.assertTrue(work.is_dir())

    def test_normal_start_http_fixture_and_shutdown(self):
        work = self.root / "seeded"
        proc, ready = self.launch(work, seed=True)
        self.assertEqual(ready["fixture"]["user_id"], 15002)
        self.assertEqual(self.http("GET", "/api/v1/health"), (200, {"status": "ok", "dependency_mode": "mock"}))
        status, rows = self.http("GET", "/api/v1/users/15002/memories")
        self.assertEqual(status, 200)
        self.assertEqual(len(rows["memories"]), 2)
        status, session = self.http("POST", "/api/v1/sessions", {"user_id": 15001, "request_id": "synthetic-create"})
        self.assertEqual(status, 201)
        status, chat = self.http("POST", "/api/v1/chat", {
            "user_id": 15001, "session_id": session["session_id"], "request_id": "synthetic-chat",
            "strategy": "selective", "message": "synthetic movie request"})
        self.assertEqual(status, 200)
        self.assertEqual(chat["status"], "success")
        self.assertEqual(len(chat["recommendations"]), 3)
        self.stop(proc, work)

    def test_new_run_does_not_modify_first_run(self):
        first = self.root / "first"
        proc, _ = self.launch(first)
        self.stop(proc, first)
        before = launcher.sha256(first / "memory.sqlite3")
        second = self.root / "second"
        proc2, ready = self.launch(second)
        self.assertIsNone(ready["fixture"])
        self.assertEqual(self.http("GET", "/api/v1/users/15002/memories")[0], 404)
        self.stop(proc2, second)
        self.assertEqual(launcher.sha256(first / "memory.sqlite3"), before)

    def test_occupied_port_rejected_without_creating_work(self):
        work = self.root / "occupied"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", self.port))
            sock.listen()
            result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT),
                "--work-dir", str(work), "--movie-source", str(SOURCE), "--port", str(self.port)],
                env=launcher.child_environment(self.root), capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 2)
        self.assertIn("port_in_use", result.stderr)
        self.assertFalse(work.exists())

    def test_readonly_memory_startup_failure_releases_resources(self):
        work = self.root / "readonly"
        manifest = launcher.prepare_work(launcher.validate_inputs(
            work, SOURCE, self.port, (launcher.DEFAULT_ORIGIN,)))
        memory = work / "memory.sqlite3"
        memory.chmod(0o444)
        try:
            proc = subprocess.Popen([sys.executable, "-I", "-B", str(SCRIPT), "_serve",
                "--work-dir", str(work), "--ticket", manifest["ticket"]],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", env=launcher.child_environment(work))
            self.processes.append((proc, work))
            proc.wait(timeout=30)
            self.assertEqual(proc.returncode, 2)
            failed = next(x for x in self.events(work) if x["event"] == "failed")
            self.assertEqual(failed["code"], "startup_failed")
            self.assertTrue(all(v == 0 for k, v in failed["boundary"].items() if k.startswith("blocked_")))
            self.assertNotIn("ready", [x["event"] for x in self.events(work)])
            self.assertEqual(launcher.sha256(work / "movies.sqlite3"), launcher.MOVIE_SHA256)
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", self.port))
        finally:
            memory.chmod(0o666)

    def test_corrupt_copy_rejected_before_startup_and_kept(self):
        work = self.root / "corrupt"
        settings = launcher.validate_inputs(work, SOURCE, self.port, (launcher.DEFAULT_ORIGIN,))
        manifest = launcher.prepare_work(settings)
        (work / "movies.sqlite3").write_bytes(b"synthetic-corruption")
        result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "_serve",
            "--work-dir", str(work), "--ticket", manifest["ticket"]],
            env=launcher.child_environment(work), capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 2)
        self.assertIn("movie_copy_mismatch", result.stderr)
        self.assertFalse((work / "child.started").exists())
        self.assertTrue(work.exists())
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", self.port))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mock-launcher-suite-") as directory:
        tempfile.tempdir = directory
        launcher.Boundary(Path(directory)).install()
        suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        raise SystemExit(not result.wasSuccessful())
