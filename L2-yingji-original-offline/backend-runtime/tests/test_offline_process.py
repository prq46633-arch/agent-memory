"""Portable child environment tests: no producer imports or real network."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import offline_process


class OfflineProcessTests(unittest.TestCase):
    def test_only_explicit_nonsecret_environment_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            env = offline_process.child_environment(directory)
            allowed = {"TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
                       "PYTHONDONTWRITEBYTECODE", "PYTHONUTF8",
                       "PYTEST_DISABLE_PLUGIN_AUTOLOAD", "SYSTEMROOT", "WINDIR"}
            self.assertLessEqual(set(env), allowed)
            for key in ("TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE"):
                self.assertEqual(Path(env[key]), Path(directory).resolve())
            self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")

    def test_temp_lives_until_child_exit_then_closes(self):
        seen = []
        def fake_run(command, **kwargs):
            root = Path(kwargs["env"]["TEMP"])
            self.assertTrue(root.is_dir())
            seen.append(root)
            self.assertEqual(command, ["synthetic-command"])
            return subprocess.CompletedProcess(command, 0, "synthetic", "")
        with patch.object(offline_process.subprocess, "run", side_effect=fake_run):
            result = offline_process.run_isolated(["synthetic-command"])
        self.assertEqual(result.returncode, 0)
        self.assertFalse(seen[0].exists())

    def test_failed_child_result_and_cleanup(self):
        seen = []
        def fake_run(command, **kwargs):
            seen.append(Path(kwargs["env"]["TEMP"]))
            return subprocess.CompletedProcess(command, 7, "", "synthetic")
        with patch.object(offline_process.subprocess, "run", side_effect=fake_run):
            result = offline_process.run_isolated(["synthetic-command"])
        self.assertEqual(result.returncode, 7)
        self.assertFalse(seen[0].exists())

    def test_missing_temp_root_is_not_created(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing"
            with self.assertRaises(FileNotFoundError):
                offline_process.child_environment(missing)
            self.assertFalse(missing.exists())
