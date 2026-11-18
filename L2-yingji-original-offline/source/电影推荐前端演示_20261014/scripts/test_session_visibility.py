"""Visibility integration tests use temporary SQLite databases and model doubles."""
import importlib.util
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

PROJECT = Path(__file__).resolve().parents[1]
BACKEND = PROJECT / 'local-real/backend-runtime'
sys.path[:0] = [str(BACKEND / 'src'), str(BACKEND), str(PROJECT / 'scripts')]
from fastapi.testclient import TestClient
from backend4_policy import create_app
from strategy_recommendation.api.config import AppConfig
from strategy_recommendation.api.mock_dependencies import MOCK_DEPENDENCIES
from strategy_recommendation.request_coordinator import ExecutionConfig
from strategy_recommendation.user_guard import acquire_user_guard


class VisibilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.db = root / 'memory.db'
        movies = root / 'movies.db'
        with closing(sqlite3.connect(movies)) as c, c:
            c.execute('CREATE TABLE movies(movie_id INTEGER PRIMARY KEY,title TEXT,year INTEGER,genres TEXT)')
            c.executemany('INSERT INTO movies VALUES (?,?,?,?)',
                          [(n, f'Film {n}', 2000+n, '["Comedy"]') for n in range(1, 8)])
        spec = importlib.util.spec_from_file_location('visibility_catalog', BACKEND / 'movie_matcher.py')
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.config = AppConfig(self.db, movies, ExecutionConfig(5, 7, 3, 10, MOCK_DEPENDENCIES.profile),
                                cors_origins=('http://127.0.0.1:8765',))
        self.client = self.add_client()
        self.sid = self.client.post('/api/v1/sessions', json={'user_id': 7, 'request_id': 'first'}).json()['session_id']
        self.other = self.client.post('/api/v1/sessions', json={'user_id': 8, 'request_id': 'other'}).json()['session_id']

    def add_client(self):
        client = TestClient(create_app(self.config, movie_module=self.module, dependencies=MOCK_DEPENDENCIES))
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    def listed(self, visibility=None, user=7, client=None):
        q = {'user_id': user}
        if visibility is not None:
            q['visibility'] = visibility
        response = (client or self.client).get('/api/v1/sessions', params=q)
        self.assertEqual(response.status_code, 200, response.text)
        return [s['session_id'] for s in response.json()['sessions']]

    def change(self, action, user=7, sid=None):
        return self.client.post(f'/api/v1/sessions/{sid or self.sid}/{action}', json={'user_id': user})

    def snapshot(self):
        with closing(sqlite3.connect(self.db)) as c:
            return {table: c.execute(f'SELECT * FROM {table} ORDER BY rowid').fetchall()
                    for table in ('users', 'sessions', 'messages', 'memories', 'memory_log',
                                  'processed_turns', 'turn_requests', 'sqlite_sequence')}

    def test_session_labels_skip_greetings_and_never_include_another_users_text(self):
        def seed(r):
            r.store.append_message(7, self.sid, 1, 'user', '你好！')
            r.store.append_message(7, self.sid, 2, 'user', '我想看科幻电影，不要恐怖片')
            r.store.append_message(8, self.other, 1, 'user', 'Other user private topic')
        self.client.app.state.runtime.run_sync(seed)
        before = self.snapshot()
        response = self.client.get('/api/v1/sessions/labels', params={'user_id': 7})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {'labels': [{'session_id': self.sid, 'preview': '我想看科幻电影，不要恐怖片'}]})
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.client.get('/api/v1/sessions/labels?user_id=7&extra=1').status_code, 400)

    def test_empty_and_hidden_session_labels_keep_the_original_ids(self):
        self.change('hide')
        response = self.client.get('/api/v1/sessions/labels', params={'user_id': 7})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {'labels': [{'session_id': self.sid, 'preview': ''}]})

    def test_hide_restore_repeated_calls_preserve_all_business_rows_and_history(self):
        body = {'user_id': 7, 'session_id': self.sid, 'request_id': 'chat-one',
                'message': 'Recommend one movie', 'strategy': 'no'}
        result = self.client.post('/api/v1/chat', json=body)
        self.assertEqual(result.status_code, 200, result.text)
        with closing(sqlite3.connect(self.db)) as c, c:
            for layer, kind, value in [('long', 'genre', 'sci-fi'), ('short', 'context', 'tonight'),
                                       ('event', 'movie', 'toy story')]:
                c.execute('INSERT INTO memories(user_id,layer,type,value,sentiment,confidence,session_id,source_text) '
                          'VALUES (?,?,?,?,?,?,?,?)', (7, layer, kind, value, 'like', .8, self.sid, 'Original source'))
        before = self.snapshot()
        history_path = f'/api/v1/sessions/{self.sid}/messages?user_id=7'
        history = self.client.get(history_path).json()
        for _ in range(2):
            response = self.change('hide')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), {'session_id': self.sid, 'hidden': True})
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.listed('hidden'), [self.sid])
        self.assertEqual(self.listed('all'), [self.sid])
        self.assertEqual(self.listed(user=8), [self.other])
        self.assertEqual(self.client.get(history_path).json(), history)
        self.assertEqual(self.client.post('/api/v1/chat', json=body).json(), result.json())
        self.assertEqual(self.snapshot(), before)
        self.assertIsNone(self.client.get(f'/api/v1/sessions/{self.sid}?user_id=7').json()['ended_at'])
        for _ in range(2):
            self.assertEqual(self.change('restore').json(), {'session_id': self.sid, 'hidden': False})
        self.assertEqual(self.listed(), [self.sid])
        self.assertEqual(self.listed('hidden'), [])
        self.assertEqual(self.snapshot(), before)

    def test_visibility_survives_new_app_instance(self):
        self.change('hide')
        second = self.add_client()
        self.assertEqual(self.listed(client=second), [])
        self.assertEqual(self.listed('hidden', client=second), [self.sid])

    def test_ownership_missing_session_and_validation(self):
        for action in ('hide', 'restore'):
            self.assertEqual(self.change(action, user=8).status_code, 404)
            self.assertEqual(self.change(action, sid=99999).status_code, 404)
            for body in ({'user_id': True}, {'user_id': '7'}, {'user_id': 7, 'hidden': True}, {}):
                self.assertEqual(self.client.post(f'/api/v1/sessions/{self.sid}/{action}', json=body).status_code, 400)
        for query in ('user_id=7&visibility=invalid', 'user_id=7&visibility=all&visibility=hidden',
                      'user_id=7&user_id=8', 'user_id=7&unknown=true'):
            self.assertEqual(self.client.get('/api/v1/sessions?' + query).status_code, 400)
        self.assertEqual(self.listed(), [self.sid])

    def test_busy_user_does_not_change_visibility_and_cors_allows_hide(self):
        with acquire_user_guard(7):
            response = self.change('hide')
        self.assertEqual((response.status_code, response.json()['code']), (409, 'user_busy'))
        self.assertEqual(self.listed(), [self.sid])
        response = self.client.options(f'/api/v1/sessions/{self.sid}/hide', headers={
            'Origin': 'http://127.0.0.1:8765', 'Access-Control-Request-Method': 'POST',
            'Access-Control-Request-Headers': 'Content-Type'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['access-control-allow-origin'], 'http://127.0.0.1:8765')


if __name__ == '__main__':
    unittest.main()
