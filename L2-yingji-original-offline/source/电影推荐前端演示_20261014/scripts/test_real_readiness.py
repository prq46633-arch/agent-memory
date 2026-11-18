"""Offline startup-readiness checks; no real network, key, or business DB I/O."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_backend4_real as launcher


class Reply:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self.body = body if body is not None else {'choices': [{'message': {'content': '{"ok":true}'}, 'finish_reason': 'stop'}]}
    def json(self):
        return self.body


class RealReadiness(unittest.TestCase):
    def test_restricted_environment_is_blocked_and_normal_environment_passes(self):
        with patch.object(launcher.sys, 'platform', 'win32'):
            with patch.object(launcher, 'windows_token_is_restricted', return_value=True):
                with self.assertRaises(launcher.ReadinessBlocked) as caught:
                    launcher.check_launch_environment()
                self.assertEqual(caught.exception.code, 'restricted_network_environment')
            with patch.object(launcher, 'windows_token_is_restricted', return_value=False):
                launcher.check_launch_environment()

    def test_restricted_start_stops_before_credentials_model_and_business_workspace(self):
        with patch.object(launcher, 'compose', return_value=({'static': 'passed'}, None, None)), \
             patch.object(launcher, 'check_launch_environment', side_effect=launcher.ReadinessBlocked('restricted_network_environment', 'normal terminal required')), \
             patch.object(launcher, 'credential') as key, patch.object(launcher, 'probe_model_connection') as probe, \
             patch.object(launcher, 'prepare_workspace') as workspace, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(launcher.ReadinessBlocked):
                launcher.main(['--backend-root', 'unused', '--work-dir', 'unused', '--movie-source', 'unused'])
            key.assert_not_called(); probe.assert_not_called(); workspace.assert_not_called()

    def test_check_only_succeeds_without_opening_workspace_or_exporting_key(self):
        captured = io.StringIO()
        with patch.object(launcher, 'compose', return_value=({'static': 'passed'}, None, None)), \
             patch.object(launcher, 'check_launch_environment'), patch.object(launcher, 'credential', return_value='offline-secret'), \
             patch.object(launcher, 'probe_model_connection', return_value={'status': 'model_connection_passed'}) as probe, \
             patch.object(launcher, 'prepare_workspace') as workspace, \
             patch.dict(os.environ, {}, clear=True), contextlib.redirect_stdout(captured):
            self.assertEqual(launcher.main(['--backend-root', 'unused', '--check-only']), 0)
            probe.assert_called_once_with('offline-secret'); workspace.assert_not_called()
            self.assertNotIn('DEEPSEEK_API_KEY', os.environ)
        self.assertNotIn('offline-secret', captured.getvalue())

    def test_failed_model_check_stops_before_business_workspace(self):
        with patch.object(launcher, 'compose', return_value=({'static': 'passed'}, None, None)), \
             patch.object(launcher, 'check_launch_environment'), patch.object(launcher, 'check_service_port'), \
             patch.object(launcher, 'credential', return_value='offline-secret'), \
             patch.object(launcher, 'probe_model_connection', side_effect=launcher.ReadinessBlocked('model_connection_failed', 'network required')), \
             patch.object(launcher, 'prepare_workspace') as workspace, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(launcher.ReadinessBlocked):
                launcher.main(['--backend-root', 'unused', '--work-dir', 'unused', '--movie-source', 'unused'])
            workspace.assert_not_called()

    def test_default_start_checks_readiness_before_resuming_workspace_and_listening(self):
        order = []
        fake_app = types.ModuleType('backend4_policy')
        fake_app.POLICY_VERSION = 'offline-policy'
        fake_dialogue = types.ModuleType('backend4_dialogue')
        fake_dialogue.DIALOGUE_VERSION = 'offline-dialogue'
        fake_config = types.ModuleType('strategy_recommendation.api.config')
        fake_server = types.ModuleType('uvicorn')
        fake_app.create_app = Mock(side_effect=lambda *args, **kwargs: order.append('app') or 'app')
        fake_config.AppConfig = Mock(return_value='config')
        fake_server.run = Mock(side_effect=lambda *args, **kwargs: order.append('listen'))
        with patch.object(launcher, 'compose', return_value=({'static': 'passed'}, 'execution', 'dependencies')), \
             patch.object(launcher, 'check_launch_environment', side_effect=lambda: order.append('environment')), \
             patch.object(launcher, 'check_service_port', side_effect=lambda port: order.append('port')), \
             patch.object(launcher, 'credential', side_effect=lambda path: order.append('credential') or 'offline-secret'), \
             patch.object(launcher, 'probe_model_connection', side_effect=lambda key: order.append('model') or {'status': 'model_connection_passed'}), \
             patch.object(launcher, 'prepare_workspace', side_effect=lambda *args: order.append('workspace') or (Path('existing'), Path('existing/movies.db'))) as workspace, \
             patch.dict(sys.modules, {'backend4_policy': fake_app, 'backend4_dialogue': fake_dialogue,
                                     'strategy_recommendation.api.config': fake_config, 'uvicorn': fake_server}), \
             patch.dict(os.environ, {}, clear=True), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(launcher.main(['--backend-root', 'unused', '--work-dir', 'existing', '--movie-source', 'source', '--resume']), 0)
            self.assertTrue(workspace.call_args.args[-1])
            self.assertEqual(order, ['environment', 'port', 'credential', 'model', 'workspace', 'app', 'listen'])
            self.assertEqual(fake_server.run.call_args.kwargs['workers'], 1)

    def test_successful_probe_uses_one_generic_request_with_production_transport_parameters(self):
        post = Mock(return_value=Reply())
        self.assertEqual(launcher.probe_model_connection('offline-secret', post=post)['status'], 'model_connection_passed')
        post.assert_called_once()
        args, kwargs = post.call_args
        self.assertEqual(args, (launcher.MODEL_ENDPOINT,))
        self.assertEqual(kwargs['timeout'], 120)
        payload = json.loads(kwargs['data'])
        self.assertEqual(payload['model'], 'deepseek-chat'); self.assertEqual(payload['max_tokens'], 8192)
        self.assertEqual(payload['temperature'], 0); self.assertFalse(payload['stream'])
        self.assertEqual(payload['messages'], [{'role': 'user', 'content': 'Return only the JSON object {"ok":true}.'}])

    def test_non_success_status_is_sanitized_and_never_retried(self):
        expected = {401: 'model_auth_failed', 403: 'model_auth_failed', 402: 'model_account_unavailable',
                    429: 'model_rate_limited', 503: 'model_http_error'}
        for status, code in expected.items():
            with self.subTest(status=status):
                post = Mock(return_value=Reply(status, {'error': 'private provider detail'}))
                with self.assertRaises(launcher.ReadinessBlocked) as caught:
                    launcher.probe_model_connection('offline-secret', post=post)
                self.assertEqual(caught.exception.code, code); self.assertEqual(caught.exception.provider_status, status)
                self.assertNotIn('private', caught.exception.hint); post.assert_called_once()

    def test_nested_windows_permission_error_is_identified_without_raw_messages(self):
        denied = PermissionError(13, 'offline-secret must never be emitted')
        denied.winerror = 10013
        outer = RuntimeError('private connection detail'); outer.__context__ = denied
        with self.assertRaises(launcher.ReadinessBlocked) as caught:
            launcher.probe_model_connection('offline-secret', post=Mock(side_effect=outer))
        self.assertEqual(caught.exception.code, 'model_network_permission_denied')
        self.assertNotIn('offline-secret', str(caught.exception)); self.assertNotIn('private', caught.exception.hint)

    def test_generic_transport_error_has_safe_code(self):
        with self.assertRaises(launcher.ReadinessBlocked) as caught:
            launcher.probe_model_connection('offline-secret', post=Mock(side_effect=OSError('private endpoint detail')))
        self.assertEqual(caught.exception.code, 'model_connection_failed'); self.assertNotIn('private', caught.exception.hint)

    def test_invalid_empty_or_truncated_probe_response_is_not_ready(self):
        cases = [{}, {'choices': []}, {'choices': [{'message': {'content': ''}}]},
                 {'choices': [{'message': {'content': '{"ok":true}'}, 'finish_reason': 'length'}]},
                 {'choices': [{'message': {'content': 'not JSON'}}]},
                 {'choices': [{'message': {'content': '{"ok":1}'}}]}]
        for body in cases:
            with self.subTest(body=body), self.assertRaises(launcher.ReadinessBlocked) as caught:
                launcher.probe_model_connection('offline-secret', post=Mock(return_value=Reply(body=body)))
            self.assertEqual(caught.exception.code, 'model_probe_invalid_response')

    def test_json_fence_is_accepted_without_logging_model_content(self):
        post = Mock(return_value=Reply(body={'choices': [{'message': {'content': '```json\n{"ok":true}\n```'}}]}))
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            self.assertEqual(launcher.probe_model_connection('offline-secret', post=post)['provider_http_status'], 200)
        self.assertEqual(captured.getvalue(), '')

    def test_occupied_port_is_reported_without_touching_business_data(self):
        import socket
        with patch.object(socket, 'socket') as factory:
            factory.return_value.__enter__.return_value.bind.side_effect = OSError('occupied')
            with self.assertRaises(launcher.ReadinessBlocked) as caught:
                launcher.check_service_port(8002)
            self.assertEqual(caught.exception.code, 'service_port_unavailable')


if __name__ == '__main__':
    unittest.main()
