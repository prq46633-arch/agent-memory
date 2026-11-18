"""Offline checks of local launcher: no producer imports, model or network calls."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_backend4_real as launcher


class RealLauncher(unittest.TestCase):
    def test_credential_is_explicit_and_not_read_by_static_gate(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, 'credential_missing'):
                launcher.credential(None)
            with tempfile.TemporaryDirectory() as directory:
                env = Path(directory)/'explicit.env'
                env.write_text('DEEPSEEK_API_KEY=offline-unit-value\n')
                self.assertEqual(launcher.credential(env), 'offline-unit-value')
        with patch.dict(os.environ, {'DEEPSEEK_API_KEY':'sk-xxx'}):
            with self.assertRaisesRegex(ValueError, 'credential_missing'):
                launcher.credential(None)
        with patch.object(launcher, 'compose', return_value=({'static':'passed'}, None, None)), patch.object(launcher, 'credential', side_effect=AssertionError('must not read')):
            self.assertEqual(launcher.main(['--backend-root','unused','--preflight-only']), 0)

    def test_new_workspace_never_changes_sources_and_resume_preserves_memory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backend = root/'backend'
            backend.mkdir()
            source = backend/'movie.db'
            source.write_bytes(b'offline immutable movie fixture')
            report = {'profile':'offline unit profile'}
            work = root/'real'
            with patch.object(launcher, 'MOVIE_HASH', hashlib.sha256(source.read_bytes()).hexdigest()):
                actual, movie = launcher.prepare_workspace(work, backend, source, report)
                self.assertEqual(actual, work.resolve())
                self.assertEqual(movie.read_bytes(), source.read_bytes())
                memory = work/'memories.db'
                memory.write_bytes(b'prior sessions must survive')
                with self.assertRaisesRegex(ValueError, 'new_isolated'):
                    launcher.prepare_workspace(work, backend, source, report)
                launcher.prepare_workspace(work, backend, source, report, resume=True)
                self.assertEqual(memory.read_bytes(), b'prior sessions must survive')
                with self.assertRaisesRegex(ValueError, 'resume_manifest'):
                    launcher.prepare_workspace(work, backend, source, {'profile':'changed'}, resume=True)
                movie.write_bytes(b'wrong movie file')
                with self.assertRaisesRegex(ValueError, 'resume_manifest'):
                    launcher.prepare_workspace(work, backend, source, report, resume=True)
                with self.assertRaisesRegex(ValueError, 'new_isolated'):
                    launcher.prepare_workspace(backend/'unsafe', backend, source, report)
            self.assertEqual(source.read_bytes(), b'offline immutable movie fixture')


if __name__ == '__main__':
    unittest.main()
