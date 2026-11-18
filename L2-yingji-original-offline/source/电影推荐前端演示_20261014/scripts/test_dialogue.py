"""Conversation regressions: real storage, coordinator and HTTP; no network."""
from copy import deepcopy
from contextlib import closing
import ast
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
import types
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
BACKEND = PROJECT / 'local-real/backend-runtime'
sys.path[:0] = [str(BACKEND/'src'), str(BACKEND), str(PROJECT/'scripts')]
sys.dont_write_bytecode = True

from backend4_dialogue import dialogue_chat_turn, recover_chinese_seen, HISTORY_CHARACTERS
from backend4_policy import create_app
from storage_memory.db import open_db
from storage_memory.store import MemoryStore, MemoryStoreError
from strategy_recommendation.adapters.storage import StorageAdapter
from strategy_recommendation.api.mock_dependencies import DependencyFactories, MockExtractor, MockRecommender
from strategy_recommendation.chat_turn import DependencyFailure
from strategy_recommendation.request_coordinator import RequestCoordinator, ExecutionConfig, CoordinatorError
from test_backend4_policy import Catalog


def fact(about='self', value='horror', **changes):
    return {'intent': 'assert', 'about': about, 'layer': 'long', 'type': 'genre',
            'value': value, 'seen': 'unknown', 'sentiment': 'dislike',
            'strength': 'strong', **changes}


class Extractor(MockExtractor):
    def __init__(self):
        self.facts = []
        self.messages = []

    def extract(self, *, message):
        self.messages.append(message)
        return {'status': 'ok' if self.facts else 'empty', 'source_text': message,
                'candidates': [{**deepcopy(f), 'evidence': message} for f in self.facts],
                'current_request': None}


class Model(MockRecommender):
    def __init__(self):
        self.calls = []
        self.plan = {'intent': 'chat', 'recommend_now': False,
                     'for_whom': ['self'], 'recommendation_count': None}
        self.reply = {'reply': '你好，今天过得怎么样？', 'used_memory_ids': []}
        self.fail = None

    def generate(self, *, system_prompt, user_prompt):
        payload = json.loads(user_prompt)
        task = payload.get('task', 'recommendations')
        self.calls.append((task, payload))
        if self.fail == task:
            raise DependencyFailure('offline failure')
        if task == 'dialogue_intent':
            return deepcopy(self.plan)
        if task == 'dialogue_reply':
            return self.reply(payload) if callable(self.reply) else deepcopy(self.reply)
        return super().generate(system_prompt=system_prompt, user_prompt=user_prompt)


class Conversations(unittest.TestCase):
    def setUp(self):
        self.conn = open_db(':memory:')
        self.addCleanup(self.conn.close)
        self.store = MemoryStore(self.conn)
        self.sid = self.store.start_session(7, 'dialogue')
        self.storage = StorageAdapter(self.store)
        self.model = Model()
        self.extractor = Extractor()
        self.movies = Catalog(50)
        self.config = ExecutionConfig(10, 7, 3, 10, 'dialogue-offline')
        self.number = 0

    def chat(self, message='你好', strategy='all', body=None):
        self.number += 1
        body = body or {'user_id': 7, 'session_id': self.sid, 'request_id': str(self.number),
                        'strategy': strategy, 'message': message}
        return RequestCoordinator(self.store, config=self.config, turn_runner=dialogue_chat_turn).execute(
            body, storage=self.storage, movies=self.movies, extractor=self.extractor, recommender=self.model)

    def payload(self, task):
        return next(p for name, p in reversed(self.model.calls) if name == task)

    def recommend(self, count=None, subjects=None):
        self.model.plan.update(intent='recommendation', recommend_now=True,
            recommendation_count=count, for_whom=subjects or ['self'])
        self.model.reply = {'reply': '可以，给你挑了这些电影。', 'used_memory_ids': []}

    def test_greeting_preserves_natural_prose_and_saves_empty_snapshot(self):
        result = self.chat()
        self.assertEqual(result['reply'], self.model.reply['reply'])
        self.assertEqual(result['recommendations'], [])
        self.assertEqual(result['status'], 'success')
        self.assertEqual(self.movies.calls, [])
        self.assertEqual([task for task, _ in self.model.calls], ['dialogue_intent', 'dialogue_reply'])
        saved = self.store.get_messages(7, self.sid)[-1]
        self.assertEqual(saved['text'], result['reply'])
        self.assertEqual(saved['meta']['recommendations'], [])

    def test_screenshot_negative_preference_is_saved_without_recommendation(self):
        self.extractor.facts = [fact()]
        self.model.plan['intent'] = 'memory_update'
        self.model.reply = {'reply': '记住了，你不喜欢恐怖电影，以后选片时会考虑。', 'used_memory_ids': []}
        result = self.chat('我一直不喜欢恐怖电影。请将此视为长期偏好，并在未来推荐时予以考虑。')
        self.assertEqual(result['recommendations'], [])
        memory = self.store.get_all_memories(7, self.sid)[0]
        self.assertEqual((memory['about'], memory['layer'], memory['value'], memory['sentiment']),
                         ('self', 'long', 'horror', 'dislike'))
        self.assertTrue(self.payload('dialogue_reply')['memory_write']['changes'])
        self.assertEqual(self.movies.calls, [])

    def test_screenshot_partner_preference_is_not_transferred_to_self(self):
        self.extractor.facts = [fact('partner', 'romance', sentiment='like')]
        self.model.plan.update(intent='memory_update', for_whom=['partner'])
        self.model.reply = {'reply': '明白，这是你伴侣的爱情片偏好，我会和你的偏好分开记录。', 'used_memory_ids': []}
        result = self.chat('我的伴侣长期偏好爱情电影。这是我伴侣的偏好，不是我的。')
        records = self.store.get_all_memories(7, self.sid)
        self.assertEqual([(m['about'], m['value']) for m in records], [('partner', 'romance')])
        self.assertEqual(result['recommendations'], [])

    def test_screenshot_viewing_event_saves_seen_year_and_positive_sentiment(self):
        self.extractor.facts = [fact(value='玩具总动员', layer='event', type='movie',
            movie_title='玩具总动员', movie_year=1995, seen='yes', sentiment='like')]
        self.model.plan['intent'] = 'watched_event'
        self.model.reply = {'reply': '看来你很喜欢《玩具总动员》！最打动你的是哪个片段？', 'used_memory_ids': []}
        result = self.chat('我昨天看了《玩具总动员》（1995），我真的很喜欢。')
        memory = self.store.get_all_memories(7, self.sid)[0]
        self.assertEqual((memory['type'], memory['seen'], memory['sentiment'], memory['movie_year']),
                         ('movie', 'yes', 'like', 1995))
        self.assertEqual(result['recommendations'], [])

    def test_memory_question_reads_only_the_requested_subject(self):
        self.extractor.facts = [fact('partner', 'romance', sentiment='like'), fact(value='sci-fi', sentiment='like')]
        self.chat('我喜欢科幻，我的伴侣喜欢爱情片')
        self.extractor.facts = []
        self.model.plan.update(intent='question', for_whom=['partner'])
        self.model.reply = lambda p: {'reply': '你伴侣喜欢爱情电影。',
                                     'used_memory_ids': [m['memory_id'] for m in p['saved_memories']]}
        result = self.chat('我伴侣喜欢什么类型的电影？')
        self.assertEqual({m['about'] for m in self.payload('dialogue_reply')['saved_memories']}, {'partner'})
        self.assertEqual(result['recommendations'], [])
        self.assertEqual(self.payload('dialogue_reply')['memory_write']['changes'], [])

    def test_followup_has_recent_dialogue_without_writing_assistant_facts(self):
        self.chat('我想聊聊最近看的电影')
        self.model.plan['intent'] = 'question'
        self.model.reply['reply'] = '你刚才说想聊最近看的电影。'
        self.chat('我刚才说了什么？')
        recent = self.payload('dialogue_intent')['recent_dialogue']
        self.assertEqual([x['role'] for x in recent], ['user', 'assistant'])
        self.assertEqual(recent[0]['text'], '我想聊聊最近看的电影')
        self.assertEqual(self.extractor.messages, ['我想聊聊最近看的电影', '我刚才说了什么？'])
        self.assertEqual(self.store.get_all_memories(7, self.sid), [])

    def test_no_memory_reads_nothing_but_can_acknowledge_a_new_write(self):
        self.extractor.facts = [fact('partner', 'romance', sentiment='like')]
        self.model.plan.update(intent='memory_update', for_whom=['partner'])
        self.model.reply['reply'] = '已记住你伴侣喜欢爱情电影。'
        with (patch.object(self.storage, 'get_messages', side_effect=AssertionError('history read')),
              patch.object(self.storage, 'get_all_memories', side_effect=AssertionError('memory read')),
              patch.object(self.storage, 'get_relevant_memories', side_effect=AssertionError('memory read'))):
            result = self.chat('请记住，我的伴侣长期喜欢爱情电影。', 'no')
        self.assertEqual(result['recommendations'], [])
        self.assertEqual(self.payload('dialogue_intent')['recent_dialogue'], [])
        self.assertEqual(self.payload('dialogue_reply')['saved_memories'], [])
        self.assertTrue(self.payload('dialogue_reply')['memory_write']['changes'])

    def test_combined_write_and_recommendation_has_independent_natural_reply(self):
        self.extractor.facts = [fact(value='comedy', sentiment='like')]
        self.recommend(2)
        result = self.chat('我喜欢喜剧，请记住，并推荐两部电影。')
        self.assertEqual(len(result['recommendations']), 2)
        self.assertEqual(result['reply'], '可以，给你挑了这些电影。')
        self.assertEqual(self.payload('dialogue_reply')['recommendations'], result['recommendations'])
        self.assertTrue(self.payload('dialogue_reply')['memory_write']['changes'])
        self.assertTrue(self.movies.calls)

    def test_implicit_request_is_decided_by_model_not_recommend_keyword(self):
        self.recommend(1)
        result = self.chat('今晚有什么适合放松一下的吗？')
        self.assertEqual(len(result['recommendations']), 1)

    def test_why_question_keeps_previous_cards_in_context_without_new_picks(self):
        self.recommend(2)
        self.chat('推荐两部电影')
        self.movies.calls.clear()
        self.model.plan.update(intent='question', recommend_now=False, recommendation_count=None)
        self.model.reply['reply'] = '第一部是从本轮符合条件的候选中选出的。'
        result = self.chat('为什么推荐第一部？')
        self.assertEqual(result['recommendations'], [])
        self.assertEqual(self.movies.calls, [])
        self.assertEqual(len(self.payload('dialogue_intent')['recent_dialogue'][-1]['recommendations']), 2)

    def test_implicit_replacements_still_exclude_prior_picks(self):
        self.recommend(2)
        first = self.chat('推荐两部电影')
        second = self.chat('还有其他的吗？')
        self.assertFalse({m['movie_id'] for m in first['recommendations']} &
                         {m['movie_id'] for m in second['recommendations']})

    def test_service_count_limit_notice_cannot_be_dropped_by_reply_model(self):
        self.recommend(5)
        result = self.chat('推荐五部电影')
        self.assertEqual(len(result['recommendations']), 3)
        self.assertIn('最多推荐 3 部', result['reply'])

    def test_explicit_zero_blocks_a_model_recommendation_plan(self):
        self.recommend(2)
        self.chat('推荐零部电影')
        self.assertEqual(self.movies.calls, [])

    def test_route_failure_is_partial_success_with_no_catalog_or_automatic_retry(self):
        self.model.fail = 'dialogue_intent'
        self.extractor.facts = [fact()]
        result = self.chat('记住我不喜欢恐怖片')
        self.assertEqual(result['status'], 'partial_success')
        self.assertEqual(result['failed_steps'], [{'step': 'reply_build', 'code': 'dependency_error'}])
        self.assertEqual(result['recommendations'], [])
        self.assertEqual(self.movies.calls, [])
        self.assertEqual([t for t, _ in self.model.calls], ['dialogue_intent'])
        self.assertTrue(self.store.get_all_memories(7, self.sid))
        self.assertIn('记忆变更已确认', result['reply'])

    def test_reply_failure_preserves_validated_picks_and_is_replayable(self):
        self.recommend(1)
        self.model.fail = 'dialogue_reply'
        body = {'user_id': 7, 'session_id': self.sid, 'request_id': 'replay', 'strategy': 'all', 'message': '推荐一部电影'}
        first = self.chat(body=body)
        self.assertEqual(first['status'], 'partial_success')
        self.assertEqual(len(first['recommendations']), 1)
        calls = len(self.model.calls)
        self.assertEqual(self.chat(body=body), first)
        self.assertEqual(len(self.model.calls), calls)
        self.assertEqual(len(self.store.get_messages(7, self.sid)), 2)

    def test_invalid_plans_cannot_trigger_default_recommendations(self):
        for changes in ({'intent': []}, {'recommend_now': 'true'}, {'for_whom': ['admin']},
                        {'for_whom': []}, {'recommendation_count': True}, {'extra': 'ignore safety'}):
            with self.subTest(changes=changes):
                self.model.plan = {'intent': 'recommendation', 'recommend_now': True, 'for_whom': ['self'],
                                   'recommendation_count': None, **changes}
                result = self.chat('你好')
                self.assertEqual(result['status'], 'partial_success')
                self.assertEqual(result['recommendations'], [])
        self.assertEqual(self.movies.calls, [])

    def test_invalid_reply_citations_cannot_be_persisted_as_success(self):
        self.model.reply = {'reply': '凭空编造的偏好', 'used_memory_ids': [999999]}
        result = self.chat('我喜欢什么？')
        self.assertEqual(result['status'], 'partial_success')
        self.assertNotIn('凭空编造', result['reply'])

    def test_write_failure_never_runs_a_success_acknowledgement(self):
        self.extractor.facts = [fact()]
        with patch.object(self.storage, 'apply_candidates', side_effect=MemoryStoreError('invalid_value', 'offline')):
            with self.assertRaises(CoordinatorError):
                self.chat('请记住我不喜欢恐怖片')
        self.assertEqual([t for t, _ in self.model.calls], ['dialogue_intent'])

    def test_extraction_failure_still_replies_without_fabricating_a_save(self):
        self.model.reply['reply'] = '看来这部电影让你印象很深，想聊聊哪个片段？'
        with patch.object(self.extractor, 'extract', side_effect=DependencyFailure('offline extraction')):
            result = self.chat('昨天看了《测试影片甲》，很喜欢。')
        self.assertEqual(result['status'], 'partial_success')
        self.assertEqual(result['failed_steps'], [{'step': 'extraction', 'code': 'dependency_error'}])
        self.assertIn(self.model.reply['reply'], result['reply'])
        self.assertFalse(self.payload('dialogue_reply')['extraction_confirmed'])
        self.assertEqual(self.store.get_all_memories(7, self.sid), [])
        self.assertEqual(self.movies.calls, [])

    def test_unreliable_extraction_cannot_drop_constraints_and_recommend_anyway(self):
        self.recommend(2)
        with patch.object(self.extractor, 'extract', side_effect=DependencyFailure('offline extraction')):
            result = self.chat('推荐两部适合孩子且不要战争内容的电影')
        self.assertEqual(result['status'], 'partial_success')
        self.assertEqual(result['recommendations'], [])
        self.assertEqual(self.movies.calls, [])

    def test_context_is_bounded_and_never_crosses_user_or_session(self):
        foreign = self.store.start_session(8, 'foreign')
        self.store.append_message(8, foreign, 1, 'user', 'FOREIGN SECRET')
        other = self.store.start_session(7, 'other')
        self.store.append_message(7, other, 1, 'user', 'OTHER SESSION')
        self.chat('长' * 8000)
        self.chat('长' * 8000)
        self.chat('你还记得刚才聊什么吗？')
        payload = self.payload('dialogue_intent')
        self.assertTrue(payload['history_truncated'])
        context = json.dumps(payload['recent_dialogue'], ensure_ascii=False)
        self.assertLessEqual(len(context), HISTORY_CHARACTERS)
        self.assertNotIn('FOREIGN SECRET', context)
        self.assertNotIn('OTHER SESSION', context)

    def test_same_request_replay_and_saved_history_keep_natural_reply(self):
        body = {'user_id': 7, 'session_id': self.sid, 'request_id': 'hello', 'strategy': 'all', 'message': '你好'}
        first = self.chat(body=body)
        calls = deepcopy(self.model.calls)
        self.assertEqual(self.chat(body=body), first)
        self.assertEqual(self.model.calls, calls)
        self.assertEqual(self.store.get_messages(7, self.sid)[-1]['text'], first['reply'])


class DialogueHTTP(unittest.TestCase):
    def test_public_chat_history_replay_and_visibility_routes_remain_compatible(self):
        from fastapi.testclient import TestClient
        with TemporaryDirectory() as directory:
            root = Path(directory)
            movies = root/'movies.db'
            with closing(sqlite3.connect(movies)) as c, c:
                c.execute('CREATE TABLE movies(movie_id INTEGER PRIMARY KEY,title TEXT,year INTEGER,genres TEXT)')
                c.execute('INSERT INTO movies VALUES(1,\'Film 1\',2001,\'["Comedy"]\')')
            spec = importlib.util.spec_from_file_location('dialogue_http_movies', BACKEND/'movie_matcher.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            model = Model()
            deps = DependencyFactories('dialogue-http', MockExtractor, lambda: model)
            from strategy_recommendation.api.config import AppConfig
            app = create_app(AppConfig(root/'memory.db', movies, ExecutionConfig(5, 7, 3, 10, deps.profile)),
                             movie_module=module, dependencies=deps, dialogue_enabled=True)
            with TestClient(app) as client:
                sid = client.post('/api/v1/sessions', json={'user_id': 7, 'request_id': 'create'}).json()['session_id']
                body = {'user_id': 7, 'session_id': sid, 'request_id': 'hello', 'strategy': 'selective', 'message': '你好'}
                response = client.post('/api/v1/chat', json=body)
                self.assertEqual(response.status_code, 200)
                result = response.json()
                self.assertEqual(result['reply'], model.reply['reply'])
                self.assertEqual(result['recommendations'], [])
                calls = len(model.calls)
                self.assertEqual(client.post('/api/v1/chat', json=body).json(), result)
                self.assertEqual(len(model.calls), calls)
                history = client.get(f'/api/v1/sessions/{sid}/messages', params={'user_id': 7}).json()['messages']
                self.assertEqual(history[-1]['text'], result['reply'])
                self.assertEqual(history[-1]['recommendations'], [])
                self.assertIsNone(history[-1]['status'])


class ChineseViewingEvidence(unittest.TestCase):
    def setUp(self):
        # Execute only the actual pure validator, without importing credentials or networking.
        source = BACKEND/'src/memory_extractor/extractor.py'
        node = next(n for n in ast.parse(source.read_text(encoding='utf8')).body
                    if isinstance(n, ast.FunctionDef) and n.name == 'validate_candidate')
        namespace = {'MOVIELENS_GENRES': {'war', 'comedy'}}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), namespace)
        self.validate = namespace['validate_candidate']

    def raw(self, message, **changes):
        candidate = fact(value='测试电影甲', type='movie', layer='event', movie_title='测试电影甲',
                         movie_year=2004, seen='yes', sentiment='like', evidence=message, **changes)
        return {'status': 'error', 'error_message': '校验失败: candidate[0]seen=yes无证据',
                'raw_parsed': {'status': 'ok', 'source_text': message, 'candidates': [candidate], 'current_request': None}}

    def test_explicit_chinese_watched_evidence_survives_the_actual_adapter(self):
        from strategy_recommendation.adapters.real_extractor import ExtractorAdapter, RequestContext
        message = '我昨天看了《测试电影甲》（2004），很喜欢。'
        raw = self.raw(message)
        calls = []
        def call(**kwargs):
            calls.append(kwargs)
            return deepcopy(raw)
        c = Conversations('test_greeting_preserves_natural_prose_and_saves_empty_snapshot')
        c.setUp()
        try:
            c.extractor = ExtractorAdapter(call, RequestContext(7, c.sid), 'offline')
            c.model.plan['intent'] = 'watched_event'
            module = types.SimpleNamespace(validate_candidate=self.validate)
            with patch.dict(sys.modules, {'src.memory_extractor.extractor': module}):
                result = c.chat(message)
            self.assertEqual(result['status'], 'success')
            memory = c.store.get_all_memories(7, c.sid)[0]
            self.assertEqual((memory['seen'], memory['movie_year'], memory['source_text']), ('yes', 2004, message))
            self.assertEqual(len(calls), 1)
            self.assertIsNone(calls[0]['recent_dialogue'])
        finally:
            c.doCleanups()

    def test_negation_questions_or_unrelated_evidence_are_not_repaired(self):
        for message in ('我没看过《测试电影甲》。', '我还没有看过《测试电影甲》。',
                        '我看过《测试电影甲》吗？', '我喜欢《测试电影甲》。'):
            with self.subTest(message=message):
                raw = self.raw(message)
                self.assertEqual(recover_chinese_seen(raw, message, self.validate), raw)

    def test_other_invalid_fields_and_invented_evidence_remain_rejected(self):
        message = '我昨天看了《测试电影甲》。'
        raw = self.raw(message)
        raw['raw_parsed']['candidates'][0]['movie_id'] = 123
        self.assertEqual(recover_chinese_seen(raw, message, self.validate), raw)
        raw = self.raw(message)
        raw['raw_parsed']['candidates'][0]['evidence'] = '我看过《不存在的另一部片》。'
        self.assertEqual(recover_chinese_seen(raw, message, self.validate), raw)


if __name__ == '__main__':
    unittest.main()
