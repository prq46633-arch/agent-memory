"""Approved 319ab0f source with bound safe transport and Fake bottom adapter.

Loaded only by run_offline_tests.py after process-wide safety isolation.
These are the additional assertions from the 14B-3C-5 temporary runner.
"""
import sys
import io
import contextlib
import json
import sqlite3
import types
import unittest
from unittest.mock import patch
import requests
import test_fixed_source_provider as fixed
observations = []

class FixedSourceEndToEndTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.movie_module = fixed.infrastructure.fresh_movie_module()

    def setUp(self):
        fixed.FixedSourceBusinessLogicTests.setUp(self)

    def test_extra_strategy_context_and_replay_storage(self):
        contexts = []
        provider_calls = []
        oldprofile = sys.getprofile()

        def profile(frame, event, arg):
            if event == 'call' and frame.f_code.co_name == '__call__' and frame.f_code.co_filename.endswith('fixed_source_provider.py'):
                provider_calls.append(1)
            if event == 'call' and frame.f_code.co_name == 'extract_memories' and frame.f_code.co_filename.endswith('extractor.py'):
                contexts.append(tuple((frame.f_locals.get(k) for k in ('user_id', 'session_id', 'current_message', 'recent_dialogue'))))
        sys.setprofile(profile)
        try:
            for strategy in ('no', 'all', 'selective'):
                request = {**self.request, 'request_id': 'extra-' + strategy, 'strategy': strategy}
                before = len(self.calls)
                first = self.client.post('/api/v1/chat', json=request)
                self.assertEqual(first.status_code, 200, first.text)
                self.assertEqual(len(self.calls) - before, 2)

                def state(r):
                    return ([tuple(x) for x in r.store.conn.execute('SELECT * FROM messages ORDER BY message_id')], [tuple(x) for x in r.store.conn.execute('SELECT * FROM processed_turns ORDER BY rowid')], [tuple(x) for x in r.store.conn.execute('SELECT * FROM turn_requests ORDER BY rowid')])
                saved = self.runtime.run_sync(state)
                count = len(self.calls)
                provider_count = len(provider_calls)
                again = self.client.post('/api/v1/chat', json=request)
                self.assertEqual(again.json(), first.json())
                self.assertEqual(len(self.calls), count)
                self.assertEqual(self.runtime.run_sync(state), saved)
                self.assertEqual(len(provider_calls), provider_count)
            self.assertEqual(contexts, [(7, self.sid, self.message, None)] * 3)
        finally:
            sys.setprofile(oldprofile)

    def test_extra_failure_state_guard_connections(self):
        from strategy_recommendation.api import runtime as rm
        original_connect = rm.connect
        for mode in ('invalid_json', 'http_error', 'candidate', 'invalid_movie', 'invalid_memory', 'recommender', 'unknown_candidate'):
            with self.subTest(mode=mode):
                self.mode = mode if mode in ('invalid_json', 'http_error', 'invalid_movie', 'invalid_memory') else 'success'
                self.packet['candidates'] = [None] if mode == 'candidate' else [{'intent': 'assert', 'about': 'self', 'layer': 'long', 'type': 'genre', 'value': 'comedy', 'seen': 'unknown', 'sentiment': 'like', 'strength': 'medium', 'evidence': 'like comedy'}]
                if mode == 'unknown_candidate':
                    self.packet['candidates'][0].update(seen='yes', evidence=None)
                original_post = self.post.side_effect

                def post(url, *, headers, data, timeout):
                    response = original_post(url, headers=headers, data=data, timeout=timeout)
                    if mode == 'recommender' and json.loads(data)['messages'][0]['content'].startswith('You recommend'):
                        return types.SimpleNamespace(status_code=503)
                    return response
                connections = []

                def connect(*a, **k):
                    c = original_connect(*a, **k)
                    connections.append(c)
                    return c
                request = {**self.request, 'request_id': 'failure-' + mode}
                before = len(self.calls)
                with patch.object(self, 'post', side_effect=post), patch.object(rm, 'connect', side_effect=connect):
                    r = self.client.post('/api/v1/chat', json=request)
                self.assertEqual((r.status_code, r.json()['code']), (500, 'chat_turn_error' if mode in ('candidate', 'unknown_candidate') else 'chat_turn_failed'), r.text)
                expected = {'invalid_json': 3, 'http_error': 3, 'candidate': 1, 'invalid_movie': 2, 'invalid_memory': 2, 'recommender': 4, 'unknown_candidate': 1}[mode]
                self.assertEqual(len(self.calls) - before, expected)
                self.assertEqual(len(connections), 1)
                with self.assertRaises(sqlite3.ProgrammingError):
                    connections[0].execute('SELECT 1')
                status = self.runtime.run_sync(lambda r: r.store.conn.execute('SELECT status FROM turn_requests WHERE request_id=?', (request['request_id'],)).fetchone()[0])
                self.assertEqual(status, 'failed')
                tid = self.runtime.run_sync(lambda r: r.store.conn.execute('SELECT turn_id FROM turn_requests WHERE request_id=?', (request['request_id'],)).fetchone()[0])
                messages = self.runtime.run_sync(lambda r: r.store.get_messages(7, self.sid))
                self.assertEqual([m['role'] for m in messages if m['turn_id'] == tid], ['user'])
                count = len(self.calls)
                again = self.client.post('/api/v1/chat', json=request)
                self.assertEqual(again.json()['code'], 'request_failed')
                self.assertEqual(len(self.calls), count)
                self.assertEqual(self.client.post('/api/v1/sessions', json={'user_id': 7, 'request_id': 'after-' + mode}).status_code, 201)
                observations.append({'mode': mode, 'calls': expected, 'state': status, 'closed_connections': len(connections), 'replay_code': again.json()['code']})

    def test_extra_success_empty_privacy_and_snapshot(self):
        import logging
        for empty in (False, True):
            self.packet.update(status='empty' if empty else 'ok', candidates=[] if empty else [{'intent': 'assert', 'about': 'self', 'layer': 'long', 'type': 'genre', 'value': 'comedy', 'seen': 'unknown', 'sentiment': 'like', 'strength': 'medium', 'evidence': 'like comedy'}])
            request = {**self.request, 'request_id': 'privacy-' + str(empty)}
            stream = io.StringIO()
            handler = logging.StreamHandler(stream)
            logging.getLogger().addHandler(handler)
            try:
                with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                    result = self.client.post('/api/v1/chat', json=request)
            finally:
                logging.getLogger().removeHandler(handler)
            self.assertEqual(result.status_code, 200, result.text)
            state = self.runtime.run_sync(lambda r: r.store.conn.execute('SELECT status FROM turn_requests WHERE request_id=?', (request['request_id'],)).fetchone()[0])
            self.assertEqual(state, 'completed')
            messages = self.runtime.run_sync(lambda r: r.store.get_messages(7, self.sid))
            history = self.client.get(f'/api/v1/sessions/{self.sid}/messages?user_id=7')
            text = result.text + str(messages) + history.text + stream.getvalue()
            for forbidden in ('raw_parsed', 'offline-virtual-credential', 'synthetic-sensitive-exception', 'finish_reason', 'Authorization', 'choices'):
                self.assertNotIn(forbidden, text)
            assistants = [m for m in messages if m['role'] == 'assistant']
            self.assertTrue(assistants)
            self.assertEqual(assistants[-1]['meta']['snapshot_version'], 1)
            observations.append({'mode': 'empty' if empty else 'normal', 'state': state, 'snapshot_version': 1})

    def test_observed_transport_failure_attempts_and_sleep(self):
        import time
        exports = self.provider(operation='recommender', settings=self.config.recommender)
        base_post = self.post.side_effect
        for mode in ('normal', 'invalid_json', '503', 'empty', 'none', 'length', 'connection', 'envelope_json'):
            with self.subTest(mode=mode):

                def fake(url, *, headers, data, timeout):
                    original = base_post(url, headers=headers, data=data, timeout=timeout)
                    if mode == 'connection':
                        raise requests.exceptions.ConnectionError('synthetic-sensitive-exception')
                    if mode == '503':
                        return types.SimpleNamespace(status_code=503)

                    def response():
                        if mode == 'envelope_json':
                            raise ValueError('synthetic-sensitive-exception')
                        content = {'invalid_json': '{bad', 'empty': '', 'none': None}.get(mode, json.dumps({'recommendations': []}))
                        return {'choices': [{'message': {'content': content}, 'finish_reason': 'length' if mode == 'length' else 'stop'}]}
                    return types.SimpleNamespace(status_code=200, json=response)
                before = len(self.calls)
                sleeps = []
                logs = io.StringIO()
                with patch.object(self, 'post', side_effect=fake), patch.object(time, 'sleep', side_effect=sleeps.append), contextlib.redirect_stdout(logs):
                    result = exports.call_llm('synthetic-user', system_prompt='synthetic-system')
                self.assertEqual(result['success'], mode == 'normal')
                self.assertEqual(len(self.calls) - before, 1 if mode == 'normal' else 3)
                self.assertEqual(sleeps, [1, 1] if mode in ('connection', 'envelope_json') else [])
                self.assertEqual(self.calls[-1]['body']['messages'], [{'role': 'system', 'content': 'synthetic-system'}, {'role': 'user', 'content': 'synthetic-user'}])
                if mode != 'normal':
                    self.assertIsNone(result['parsed'])
                for forbidden in ('offline-virtual-credential', 'synthetic-sensitive-exception', 'Authorization'):
                    self.assertNotIn(forbidden, logs.getvalue())
                observations.append({'mode': mode, 'calls': len(self.calls) - before, 'sleep': sleeps, 'success': result['success']})

    def test_observed_intent_seen_repairs_preserve_original_raw(self):
        self.packet['candidates'][0].update(intent='invalid', seen='yes')
        exports = self.provider(operation='extractor', settings=self.config.extractor)
        result = exports.extract_memories(7, self.sid, self.message, recent_dialogue=None)
        self.assertEqual(result['candidates'][0]['intent'], 'assert')
        self.assertEqual(result['candidates'][0]['seen'], 'unknown')
        self.assertEqual(result['raw_parsed']['candidates'][0]['intent'], 'invalid')
        self.assertEqual(result['raw_parsed']['candidates'][0]['seen'], 'yes')
