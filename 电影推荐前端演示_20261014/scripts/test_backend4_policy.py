"""Offline regression: real SQLite/coordinator/HTTP, recording model doubles."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import random
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
BACKEND = PROJECT/'local-real/backend-runtime'
sys.path[:0] = [str(BACKEND/'src'), str(BACKEND), str(PROJECT/'scripts')]
sys.dont_write_bytecode = True

from backend4_policy import policy_chat_turn, requested_count, create_app
from storage_memory.db import open_db
from storage_memory.store import MemoryStore, MemoryStoreError
from strategy_recommendation.adapters.storage import StorageAdapter
from strategy_recommendation.api.mock_dependencies import MockExtractor, MockRecommender, DependencyFactories
from strategy_recommendation.request_coordinator import RequestCoordinator, ExecutionConfig, CoordinatorError
from strategy_recommendation.snapshots import parse_assistant_snapshot


class Catalog:
    def __init__(self, size=30):
        self.movies = [{'movie_id': n, 'title': f'Film {n}', 'year': 2000+n,
                        'genres': ['Comedy' if n % 2 else 'Horror']} for n in range(1, size+1)]
        self.calls = []

    def search_movies(self, *, limit, seed, year_from=None, year_to=None, **kwargs):
        self.calls.append({'limit': limit, 'seed': seed})
        result = [x for x in self.movies if (year_from is None or x['year'] >= year_from)
                  and (year_to is None or x['year'] <= year_to)]
        random.Random(seed).shuffle(result)
        return deepcopy(result[:limit])

    def match_movie(self, name, year_hint=None):
        found = [x for x in self.movies if x['title'].casefold() == name.casefold()]
        return {'match_status': 'matched' if len(found) == 1 else 'none',
                'movie_id': found[0]['movie_id'] if len(found) == 1 else None}


class RecordingRecommender(MockRecommender):
    def __init__(self):
        self.prompts = []
        self.override = None

    def generate(self, *, system_prompt, user_prompt):
        data = json.loads(user_prompt)
        self.prompts.append(data)
        if self.override:
            return self.override(data)
        return super().generate(system_prompt=system_prompt, user_prompt=user_prompt)


class CountTests(unittest.TestCase):
    def test_explicit_counts_and_non_counts(self):
        cases = {'再推荐一部电影，并说明理由。': 1, '推荐2部': 2, '给我两部电影': 2,
                 '推荐十二部电影': 12, '推荐一百部电影': 100, '不要三部，只要一部': 1,
                 '只要零部': 0, '一部就好': 1, '推荐2000年以后的电影': None,
                 '不要超过120分钟，推荐电影': None, '这些三部我都不喜欢，换一些': None,
                 '第一部我不喜欢': None, 'recommend one movie': 1, 'Recommend 2 films please': 2,
                 'Only one, please.': 1, 'just 2': 2, 'movies after 2000': None,
                 'I watched three movies. Recommend one film.': 1}
        for message, expected in cases.items():
            with self.subTest(message=message):
                self.assertEqual(requested_count(message), expected)


class TurnTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.conn = open_db(str(Path(self.temp.name)/'memory.db'))
        self.addCleanup(self.conn.close)
        self.store = MemoryStore(self.conn)
        self.sid = self.store.start_session(7, 'create-7')
        self.storage = StorageAdapter(self.store)
        self.movies = Catalog()
        self.extractor = MockExtractor()
        self.model = RecordingRecommender()
        self.config = ExecutionConfig(5, 7, 3, 10, 'offline-policy-model')
        self.next_id = 0

    def request(self, message='推荐几部电影', strategy='all', **changes):
        self.next_id += 1
        return {'user_id': 7, 'session_id': self.sid, 'request_id': str(self.next_id),
                'strategy': strategy, 'message': message, **changes}

    def execute(self, request):
        return RequestCoordinator(self.store, config=self.config, turn_runner=policy_chat_turn).execute(
            request, storage=self.storage, movies=self.movies, extractor=self.extractor, recommender=self.model)

    def chat(self, message='推荐几部电影', strategy='all', **changes):
        return self.execute(self.request(message, strategy, **changes))

    def ids(self, response):
        return {r['movie_id'] for r in response['recommendations']}

    def test_all_and_selective_three_turn_replacements_never_repeat(self):
        for strategy in ('all', 'selective'):
            with self.subTest(strategy=strategy):
                sid = self.store.start_session(7, 'create-'+strategy)
                results = [self.chat(text, strategy, session_id=sid) for text in
                           ('推荐三部电影', '这些电影我都不喜欢，换一些', '全部更换')]
                sets = [self.ids(x) for x in results]
                self.assertTrue(all(len(x) == 3 for x in sets))
                self.assertFalse(sets[0] & sets[1] or sets[0] & sets[2] or sets[1] & sets[2])

    def test_one_and_inherited_replacement_count_are_saved_consistently(self):
        first = self.chat('再推荐一部电影，并说明理由。')
        second = self.chat('这些电影我都不喜欢，换一些')
        self.assertEqual(len(first['recommendations']), 1)
        self.assertEqual(len(second['recommendations']), 1)
        self.assertFalse(self.ids(first) & self.ids(second))
        saved = self.store.get_messages(7, self.sid)[-1]
        self.assertEqual(saved['text'], second['reply'])
        self.assertEqual(parse_assistant_snapshot(saved['meta'])['recommendations'], second['recommendations'])

    def test_surplus_model_output_is_authorized_then_limited_to_one(self):
        self.model.override = lambda p: {'recommendations': [
            {'movie_id': x['movie_id'], 'reason': 'A grounded test reason', 'used_memory_ids': []}
            for x in p['candidates'][:3]]}
        result = self.chat('推荐一部电影')
        self.assertEqual(len(result['recommendations']), 1)
        self.assertEqual(self.model.prompts[-1]['max_recommendations'], 1)
        self.assertEqual(len(self.model.prompts), 1)

    def test_invalid_discarded_tail_is_not_silently_accepted(self):
        self.model.override = lambda p: {'recommendations': [
            {'movie_id': p['candidates'][0]['movie_id'], 'reason': 'valid', 'used_memory_ids': []},
            {'movie_id': 999999, 'reason': 'not in catalog', 'used_memory_ids': []}]}
        result = self.chat('推荐一部电影')
        self.assertEqual(result['recommendations'], [])
        self.assertIn('未采用', result['reply'])
        self.assertEqual(result['status'], 'partial_success')
        self.assertEqual(self.conn.execute("SELECT status FROM turn_requests").fetchone()[0], 'completed')

    def test_model_returning_old_ids_is_rejected_without_locking_user(self):
        prior = self.chat()
        old = next(iter(self.ids(prior)))
        self.model.override = lambda p: {'recommendations': [{'movie_id': old, 'reason': 'not new', 'used_memory_ids': []}]}
        response = self.chat('全部更换')
        self.assertEqual(response['recommendations'], [])
        self.assertIn('未采用', response['reply'])
        self.model.override = None
        self.assertTrue(self.chat('推荐一部其他电影')['recommendations'])

    def test_no_memory_reads_neither_history_nor_memories(self):
        self.chat()
        with (patch.object(self.storage, 'get_messages', side_effect=AssertionError('No history')),
             patch.object(self.storage, 'get_all_memories', side_effect=AssertionError('No memories')),
             patch.object(self.storage, 'get_relevant_memories', side_effect=AssertionError('No memories'))):
            result = self.chat('推荐一部电影', 'no')
            self.assertEqual(len(result['recommendations']), 1)
            self.assertEqual(self.model.prompts[-1]['recommendation_policy']['previous_picks'], [])
            count = len(self.model.prompts)
            clarification = self.chat('这些电影我都不喜欢，换一些', 'no')
            self.assertEqual(clarification['recommendations'], [])
            self.assertIn('注明', clarification['reply'])
            self.assertEqual(len(self.model.prompts), count)

    def test_no_memory_explicit_titles_and_ids_can_be_excluded(self):
        with patch.object(self.storage, 'get_messages', side_effect=AssertionError('No history')):
            response = self.chat('排除《Film 1》，排除电影ID: 2,3，推荐一部其他电影', 'no')
            self.assertEqual(len(response['recommendations']), 1)
            self.assertFalse(self.ids(response) & {1, 2, 3})
            self.assertFalse({x['movie_id'] for x in self.model.prompts[-1]['candidates']} & {1, 2, 3})

    def test_explicit_exclusions_persist_in_session_after_restarting_store(self):
        self.chat('排除电影ID: 1,2,3，推荐一部电影')
        self.conn.close()
        self.conn = open_db(str(Path(self.temp.name)/'memory.db'))
        self.addCleanup(self.conn.close)
        self.store = MemoryStore(self.conn)
        self.storage = StorageAdapter(self.store)
        response = self.chat('推荐一部电影')
        self.assertTrue(response['recommendations'])
        self.assertFalse(self.ids(response) & {1, 2, 3})

    def test_existing_memory_selection_and_usage_feedback_are_preserved(self):
        payload = {'status': 'ok', 'source_text': 'I like comedy', 'current_request': {}, 'candidates': [
            {'intent': 'assert', 'about': 'self', 'layer': 'long', 'type': 'genre', 'value': 'Comedy',
             'seen': 'unknown', 'sentiment': 'like', 'strength': 'strong', 'evidence': 'I like comedy'}]}
        self.store.apply_candidates(7, self.sid, 100, payload)
        memories = self.store.get_all_memories(7, self.sid)
        self.assertEqual(len(memories), 1)
        memory_id = memories[0]['memory_id']
        self.model.override = lambda p: {'recommendations': [
            {'movie_id': p['candidates'][0]['movie_id'], 'reason': 'Matches supplied memory',
             'used_memory_ids': [p['memories'][0]['memory_id']]}]}
        result = self.chat('推荐一部电影')
        self.assertEqual(result['used_memory_ids'], [memory_id])
        self.assertEqual(result['usage_feedback_status'], 'confirmed')
        self.assertEqual(result['write_status']['memory_usage'], 'confirmed')

    def test_unmatched_exclusion_is_a_saved_clarification(self):
        result = self.chat('排除《Unknown film》，推荐一部其他电影', 'no')
        self.assertFalse(result['recommendations'])
        self.assertIn('未能唯一匹配', result['reply'])
        self.assertFalse(self.model.prompts)

    def test_more_than_service_cap_and_model_underfill_are_explained(self):
        response = self.chat('推荐五部电影')
        self.assertEqual(len(response['recommendations']), 3)
        self.assertIn('最多推荐 3 部', response['reply'])
        self.model.override = lambda p: {'recommendations': []}
        response = self.chat('推荐两部电影')
        self.assertEqual(len(response['recommendations']),2)
        self.assertTrue(all('本轮候选补充' in c['reason'] for c in response['recommendations']))

    def test_zero_skips_movie_query_and_model(self):
        response = self.chat('只要零部')
        self.assertEqual(response['recommendations'], [])
        self.assertFalse(self.movies.calls)
        self.assertFalse(self.model.prompts)

    def test_years_and_positive_quoted_titles_are_not_exclusion_ids(self):
        response = self.chat('不喜欢恐怖片，推荐《Film 1》，只要一部2000年之后的电影', 'no')
        self.assertTrue(response['recommendations'])
        # Explicit positive mention must not be reinterpreted as dislike.
        with patch.object(self.movies, 'match_movie', side_effect=AssertionError('positive title must not be excluded')):
            self.chat('不要恐怖片，推荐《Film 1》，只要一部', 'no')

    def test_exhausted_catalog_is_not_filled_with_old_movies(self):
        self.movies = Catalog(4)
        first = self.chat('推荐三部电影')
        second = self.chat('全部更换')
        third = self.chat('全部更换')
        self.assertEqual(len(first['recommendations']), 3)
        self.assertEqual(len(second['recommendations']), 1)
        self.assertFalse(self.ids(first) & self.ids(second))
        self.assertFalse(third['recommendations'])
        self.assertIn('少于目标', third['reply'])

    def test_refill_goes_beyond_first_query_after_genre_filter(self):
        class Extractor(MockExtractor):
            def extract(self, **kwargs):
                value = super().extract(**kwargs)
                value['current_request'] = {'exclude_genres': ['Horror']}
                return value
        self.extractor = Extractor()
        self.movies = Catalog(100)
        response = self.chat('推荐三部电影，不要恐怖片')
        self.assertTrue(response['recommendations'])
        self.assertTrue(all('Horror' not in x['genres'] for x in response['recommendations']))
        self.assertGreaterEqual(len(self.movies.calls), 2)

    def test_scopes_are_isolated_and_rewatch_is_an_explicit_exception(self):
        self.movies = Catalog(3)
        first = self.chat()
        sid2 = self.store.start_session(7, 'session2')
        other = self.chat(session_id=sid2)
        self.assertEqual(self.ids(first), self.ids(other))
        user2sid = self.store.start_session(8, 'user8')
        self.assertEqual(self.ids(first), self.ids(self.chat(user_id=8, session_id=user2sid)))
        rewatch = self.chat('我想重看一部电影')
        self.assertEqual(len(rewatch['recommendations']), 1)
        self.assertTrue(self.ids(rewatch) <= self.ids(first))

    def test_replay_survives_upgrade_and_new_requests_do_not_take_over_pending(self):
        from strategy_recommendation.chat_turn import chat_turn
        request = self.request()
        old = RequestCoordinator(self.store, config=self.config, turn_runner=chat_turn).execute(
            request, storage=self.storage, movies=self.movies, extractor=self.extractor, recommender=self.model)
        with patch.object(self.storage, 'get_messages', side_effect=AssertionError('Replay read history')):
            before = len(self.model.prompts)
            self.assertEqual(self.execute(request), old)
            self.assertEqual(len(self.model.prompts), before)
        pending = self.request()
        from strategy_recommendation.request_coordinator import fingerprint_chat_request
        self.store.begin_turn(7, self.sid, pending['request_id'], fingerprint_chat_request(pending, self.config))
        with self.assertRaises(CoordinatorError) as caught:
            self.execute(pending)
        self.assertEqual(caught.exception.code, 'request_in_progress')

    def test_seed_is_stable_for_same_turn_and_changes_between_turns(self):
        self.chat()
        seed = self.movies.calls[0]['seed']
        self.chat()
        self.assertNotEqual(seed, self.movies.calls[-1]['seed'])
        # A second independent store with identical user/session/turn coordinates.
        second_conn = open_db(str(Path(self.temp.name)/'second.db'))
        try:
            second = MemoryStore(second_conn)
            sid = second.start_session(7, 'create-7')
            RequestCoordinator(second, config=self.config, turn_runner=policy_chat_turn).execute(
                {'user_id': 7, 'session_id': sid, 'request_id': 'fresh', 'strategy': 'all', 'message': '推荐几部电影'},
                storage=StorageAdapter(second), movies=self.movies, extractor=self.extractor, recommender=self.model)
            self.assertEqual(seed, self.movies.calls[-1]['seed'])
        finally:
            second_conn.close()


class HTTPTests(unittest.TestCase):
    def test_real_asgi_routes_lifespan_history_and_replay(self):
        from fastapi.testclient import TestClient
        from strategy_recommendation.api.config import AppConfig
        with TemporaryDirectory() as directory:
            root = Path(directory)
            movie_path = root/'movies.db'
            c = sqlite3.connect(movie_path)
            c.execute('CREATE TABLE movies(movie_id INTEGER PRIMARY KEY,title TEXT,year INTEGER,genres TEXT)')
            c.executemany('INSERT INTO movies VALUES (?,?,?,?)', [(n, f'Film {n}', 2000+n, '["Comedy"]') for n in range(1, 21)])
            c.commit(); c.close()
            spec = importlib.util.spec_from_file_location('http_policy_catalog', BACKEND/'movie_matcher.py')
            module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
            model = RecordingRecommender()
            deps = DependencyFactories('http-policy-offline', MockExtractor, lambda: model)
            config = AppConfig(root/'memory.db', movie_path, ExecutionConfig(5, 7, 3, 10, deps.profile))
            app = create_app(config, movie_module=module, dependencies=deps)
            with TestClient(app) as client:
                self.assertEqual(client.get('/api/v1/health').json()['dependency_mode'], 'mock')
                sid = client.post('/api/v1/sessions', json={'user_id': 7, 'request_id': 'create'}).json()['session_id']
                request = {'user_id': 7, 'session_id': sid, 'request_id': 'one', 'strategy': 'all', 'message': '推荐一部电影'}
                one = client.post('/api/v1/chat', json=request)
                self.assertEqual(one.status_code, 200, one.text)
                first = one.json()
                self.assertEqual(len(first['recommendations']), 1)
                two = client.post('/api/v1/chat', json={**request, 'request_id': 'two', 'message': '这些电影我都不喜欢，换一些'})
                self.assertEqual(two.status_code, 200, two.text)
                self.assertNotEqual(first['recommendations'][0]['movie_id'], two.json()['recommendations'][0]['movie_id'])
                self.assertEqual(client.post('/api/v1/chat', json=request).json(), first)
                history = client.get(f'/api/v1/sessions/{sid}/messages', params={'user_id': 7}).json()['messages']
                self.assertEqual(len(history), 4)
                self.assertEqual(history[-1]['snapshot_status'], 'complete')
                self.assertEqual(history[-1]['text'], two.json()['reply'])


if __name__ == '__main__':
    unittest.main()
