"""Subject regressions through SQLite, coordinator, saved snapshots and HTTP."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
BACKEND = PROJECT / 'local-real/backend-runtime'
sys.path[:0] = [str(BACKEND / 'src'), str(BACKEND), str(PROJECT / 'scripts')]
sys.dont_write_bytecode = True

from backend4_policy import policy_chat_turn, create_app
from backend4_subjects import resolve_subjects, SubjectScopeError
from storage_memory.db import open_db
from storage_memory.store import MemoryStore
from strategy_recommendation.adapters.storage import StorageAdapter
from strategy_recommendation.api.mock_dependencies import MockExtractor, DependencyFactories
from strategy_recommendation.request_coordinator import RequestCoordinator, ExecutionConfig
from strategy_recommendation.snapshots import parse_assistant_snapshot
from test_backend4_policy import Catalog, RecordingRecommender


class Targets(unittest.TestCase):
    def test_explicit_recipient_overrides_wrong_or_missing_extraction(self):
        cases = {
            '今天替我的伴侣选电影，请参考伴侣已保存的长期口味，推荐两部并说明依据。': ('partner',),
            '现在改为给我自己选电影，请参考我本人的长期口味，推荐两部并说明依据。': ('self',),
            '为我和伴侣选电影，参考双方已保存的偏好。': ('self', 'partner'),
            '为伴侣和我选电影，推荐两部。': ('self', 'partner'),
            'Recommend two films for my partner.': ('partner',),
            'Recommend two films for my partner and me.': ('self', 'partner'),
            'Recommend a film for my child.': ('child',),
            '我的伴侣喜欢爱情片，现在给我自己推荐一部电影。': ('self',),
            '为我的伴侣选电影，不是给我推荐。': ('partner',),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(resolve_subjects(text, {'for_whom': ['self']}), expected)
        self.assertEqual(resolve_subjects('推荐一部电影', {'for_whom': ['friend']}), ('friend',))
        with self.assertRaises(SubjectScopeError):
            resolve_subjects('推荐一部电影', {'for_whom': ['account-owner']})

    def test_unspecified_group_does_not_invent_a_partner(self):
        self.assertEqual(resolve_subjects('我们一起看电影', {'for_whom': ['self', 'child']}), ('self', 'child'))
        self.assertNotIn('partner', resolve_subjects('Recommend a movie for both of us.', {}))


class SubjectTurns(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.conn = open_db(str(Path(self.temp.name) / 'memory.db'))
        self.addCleanup(self.conn.close)
        self.store = MemoryStore(self.conn)
        self.sid = self.store.start_session(7, 'subject-fixture')
        self.storage = StorageAdapter(self.store)
        self.movies = Catalog(50)
        # These tests isolate subject attribution; positive cited genres must
        # also be verifiable now that semantic evidence checks are enforced.
        for film in self.movies.movies:
            film['genres'].extend(['Sci-Fi','Romance'])
        self.model = RecordingRecommender()
        self.extractor = MockExtractor()  # Deliberately omits for_whom.
        self.config = ExecutionConfig(10, 7, 3, 1, 'subject-policy-offline')
        self.number = 0

    def seed(self, about, value, confidence=0.8, layer='long', sentiment='like'):
        cursor = self.conn.execute(
            'INSERT INTO memories(user_id,about,layer,type,value,seen,sentiment,confidence,session_id,source_text) VALUES (?,?,?,?,?,?,?,?,?,?)',
            (7, about, layer, 'genre', value, 'unknown', sentiment, confidence, self.sid, f'{about}: {value}'))
        self.conn.commit()
        return cursor.lastrowid

    def chat(self, message, strategy='selective', request=None):
        self.number += 1
        body = request or {'user_id': 7, 'session_id': self.sid, 'request_id': f'subject-{self.number}',
                           'strategy': strategy, 'message': message}
        result = RequestCoordinator(self.store, config=self.config, turn_runner=policy_chat_turn).execute(
            body, storage=self.storage, movies=self.movies, extractor=self.extractor, recommender=self.model)
        return result

    def cite(self, ids=None, reason='你的伴侣长期偏好科幻片。'):
        def result(payload):
            references = ids if ids is not None else [m['memory_id'] for m in payload['memories']]
            return {'recommendations': [{'movie_id': payload['candidates'][0]['movie_id'],
                                        'reason': reason, 'used_memory_ids': references}]}
        self.model.override = result

    def test_no_partner_memory_gives_saved_clarification_without_model_call(self):
        own = self.seed('self', 'sci-fi')
        result = self.chat('今天替我的伴侣选电影，请参考伴侣已保存的长期口味，推荐两部并说明依据。')
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['recommendations'], [])
        self.assertEqual(result['used_memory_ids'], [])
        self.assertIn('未找到伴侣', result['reply'])
        self.assertFalse(self.model.prompts)
        self.assertIsNone(self.conn.execute('SELECT last_used_at FROM memories WHERE memory_id=?', (own,)).fetchone()[0])
        saved = self.store.get_messages(7, self.sid)[-1]
        self.assertEqual(saved['text'], result['reply'])
        self.assertEqual(parse_assistant_snapshot(saved['meta'])['recommendations'], [])

    def test_subject_filter_precedes_top_k_even_when_wrong_subjects_dominate(self):
        for value in ('sci-fi', 'comedy', 'horror', 'action', 'drama', 'crime', 'war', 'thriller', 'fantasy', 'animation', 'western'):
            self.seed('self', value, 0.99)
        partner = self.seed('partner', 'romance', 0.4)
        self.cite()
        result = self.chat('替我的伴侣选电影，请参考已保存的长期口味，推荐一部电影。')
        self.assertEqual(result['used_memory_ids'], [partner])
        self.assertEqual([m['about'] for m in self.model.prompts[-1]['memories']], ['partner'])
        self.assertEqual(self.model.prompts[-1]['current_request']['for_whom'], ['partner'])
        self.assertIn('伴侣的长期记录：喜欢爱情电影', result['reply'])
        self.assertNotIn('偏好科幻', result['reply'])

    def test_switch_back_to_self_changes_scope_without_changing_old_snapshots(self):
        own = self.seed('self', 'sci-fi')
        partner = self.seed('partner', 'romance')
        self.cite()
        first = self.chat('今天替我的伴侣选电影，参考已保存口味，推荐一部电影。')
        second = self.chat('现在改为给我自己选电影，请参考我本人的长期口味，推荐一部电影。')
        self.assertEqual(first['used_memory_ids'], [partner])
        self.assertEqual(second['used_memory_ids'], [own])
        self.assertIn('本人的长期记录：喜欢科幻电影', second['reply'])
        self.assertNotIn('伴侣长期偏好', second['reply'])
        saved = [m for m in self.store.get_messages(7, self.sid) if m['role'] == 'assistant']
        self.assertEqual(saved[0]['text'], first['reply'])

    def test_joint_viewing_preserves_each_person_and_preference(self):
        own = self.seed('self', 'sci-fi')
        partner = self.seed('partner', 'romance')
        self.config = ExecutionConfig(10, 7, 3, 10, 'subject-policy-offline')
        self.cite(reason='你的伴侣喜欢科幻，你喜欢爱情。')
        result = self.chat('为我和伴侣选电影，参考双方已保存的偏好，推荐一部电影。')
        self.assertEqual(set(result['used_memory_ids']), {own, partner})
        self.assertIn('本人的长期记录：喜欢科幻电影', result['reply'])
        self.assertIn('伴侣的长期记录：喜欢爱情电影', result['reply'])
        self.assertNotIn('伴侣喜欢科幻', result['reply'])
        self.assertNotIn('你喜欢爱情', result['reply'])

    def test_invalid_cross_subject_reference_is_rejected_before_usage_feedback(self):
        own = self.seed('self', 'sci-fi')
        self.seed('partner', 'romance')
        self.cite(ids=[own])
        result = self.chat('为我的伴侣选电影，推荐一部电影。')
        self.assertEqual(result['recommendations'], [])
        self.assertEqual(result['used_memory_ids'], [])
        self.assertIn('未采用', result['reply'])
        self.assertIsNone(self.conn.execute('SELECT last_used_at FROM memories WHERE memory_id=?', (own,)).fetchone()[0])

    def test_uncited_remembered_preference_is_rejected(self):
        self.seed('partner', 'romance')
        self.cite(ids=[], reason='你的伴侣长期偏好科幻片。')
        result = self.chat('为我的伴侣选电影，推荐一部电影。')
        self.assertEqual(result['recommendations'], [])
        self.assertIn('未采用', result['reply'])

    def test_unrelated_short_term_priority_cannot_cross_subject_boundary(self):
        self.seed('self', 'horror', layer='short', sentiment='dislike')
        partner = self.seed('partner', 'romance', 0.4)
        self.cite()
        result = self.chat('为我的伴侣选电影，推荐一部电影。')
        self.assertEqual(result['used_memory_ids'], [partner])
        self.assertEqual({m['about'] for m in self.model.prompts[-1]['memories']}, {'partner'})

    def test_child_scope_and_negative_preference_are_not_reassigned(self):
        self.seed('self', 'sci-fi')
        self.seed('partner', 'romance')
        child = self.seed('child', 'horror', sentiment='dislike')
        self.cite(reason='你长期喜欢恐怖片。')
        result = self.chat('Recommend one movie for my child.')
        self.assertEqual(result['used_memory_ids'], [child])
        self.assertIn('your child', result['reply'])
        self.assertIn('dislikes horror', result['reply'])
        self.assertNotIn('你长期喜欢', result['reply'])

    def test_uncited_preference_without_long_term_word_is_rejected(self):
        self.cite(ids=[], reason='这符合你的伴侣对科幻的口味。')
        result = self.chat('为我的伴侣选电影，推荐一部电影。')
        self.assertEqual(result['recommendations'], [])
        self.assertIn('未采用', result['reply'])

    def test_all_memory_obeys_recipient_scope_too(self):
        self.seed('self', 'sci-fi')
        partner = self.seed('partner', 'romance')
        self.cite()
        result = self.chat('为我的伴侣选电影，参考已保存偏好，推荐一部电影。', 'all')
        self.assertEqual(result['used_memory_ids'], [partner])
        self.assertEqual({m['about'] for m in self.model.prompts[-1]['memories']}, {'partner'})

    def test_no_memory_never_reads_but_still_saves_new_partner_preference(self):
        class ExplicitExtractor(MockExtractor):
            def extract(self, *, message):
                return {'status': 'ok', 'source_text': message, 'current_request': {'for_whom': ['partner']},
                        'candidates': [{'intent': 'assert', 'about': 'partner', 'layer': 'long', 'type': 'genre',
                          'value': 'romance', 'seen': 'unknown', 'sentiment': 'like', 'strength': 'strong', 'evidence': message}]}
        self.extractor = ExplicitExtractor()
        with (patch.object(self.storage, 'get_all_memories', side_effect=AssertionError('No memory reads')),
              patch.object(self.storage, 'get_relevant_memories', side_effect=AssertionError('No memory reads')),
              patch.object(self.storage, 'get_messages', side_effect=AssertionError('No history reads'))):
            result = self.chat('我的伴侣长期喜欢爱情电影，请记住。为我的伴侣选电影，推荐一部。', 'no')
        self.assertTrue(result['recommendations'])
        self.assertEqual(result['used_memory_ids'], [])
        self.assertEqual(self.model.prompts[-1]['memories'], [])
        memory = self.store.get_all_memories(7, self.sid)[0]
        self.assertEqual((memory['about'], memory['value']), ('partner', 'romance'))

    def test_replay_returns_original_receipt_without_running_subject_policy_again(self):
        self.seed('partner', 'romance')
        self.cite()
        request = {'user_id': 7, 'session_id': self.sid, 'request_id': 'replay-subject',
                   'strategy': 'selective', 'message': '为我的伴侣选电影，推荐一部电影。'}
        first = self.chat('', request=request)
        count = len(self.model.prompts)
        second = self.chat('', request=request)
        self.assertEqual(first, second)
        self.assertEqual(len(self.model.prompts), count)
        self.assertEqual(len(self.store.get_messages(7, self.sid)), 2)


class SubjectHTTP(unittest.TestCase):
    def test_actual_routes_save_empty_reference_clarification_and_allow_followup(self):
        from fastapi.testclient import TestClient
        from strategy_recommendation.api.config import AppConfig
        import importlib.util
        with TemporaryDirectory() as directory:
            root = Path(directory)
            movie_path = root / 'movies.db'
            c = sqlite3.connect(movie_path)
            c.execute('CREATE TABLE movies(movie_id INTEGER PRIMARY KEY,title TEXT,year INTEGER,genres TEXT)')
            c.execute('INSERT INTO movies VALUES (1,\'Film 1\',2001,\'["Comedy"]\')')
            c.commit(); c.close()
            spec = importlib.util.spec_from_file_location('subject_http_catalog', BACKEND / 'movie_matcher.py')
            module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
            model = RecordingRecommender()
            deps = DependencyFactories('subject-http-offline', MockExtractor, lambda: model)
            app = create_app(AppConfig(root / 'memory.db', movie_path, ExecutionConfig(5, 7, 3, 10, deps.profile)), movie_module=module, dependencies=deps)
            with TestClient(app) as client:
                sid = client.post('/api/v1/sessions', json={'user_id': 7, 'request_id': 'create'}).json()['session_id']
                body = {'user_id': 7, 'session_id': sid, 'request_id': 'missing', 'strategy': 'selective',
                        'message': '替我的伴侣选电影，请参考已保存的长期口味。'}
                first = client.post('/api/v1/chat', json=body)
                self.assertEqual(first.status_code, 200)
                result = first.json()
                self.assertIn('未找到伴侣', result['reply'])
                self.assertEqual(result['used_memory_ids'], [])
                self.assertEqual(client.post('/api/v1/chat', json=body).json(), result)
                followup = client.post('/api/v1/chat', json={**body, 'request_id': 'generic', 'message': '为我的伴侣选电影，推荐一部通用喜剧。'})
                self.assertEqual(followup.status_code, 200)
                self.assertEqual(len(followup.json()['recommendations']), 1)
                history = client.get(f'/api/v1/sessions/{sid}/messages?user_id=7').json()['messages']
                self.assertEqual(len(history), 4)
                self.assertEqual(history[1]['recommendations'], [])
                self.assertEqual(history[1]['text'], result['reply'])


if __name__ == '__main__':
    unittest.main()
