"""Rule-gap regressions through the actual coordinator and SQLite store."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_backend4_policy as baseline
from test_backend4_policy import Catalog, MockExtractor, ExecutionConfig
from backend4_constraints import rewatch_allowed, RecommendationConstraints
from backend4_viewing import initialize_viewing, change, import_memories, recommendation_state


class RewatchIntentTests(unittest.TestCase):
    def test_affirmative_and_negative_chinese_and_english(self):
        cases = {
            '不要重看，推荐新电影': False, '别给我重温旧片': False,
            '不想再次观看这些片子': False, '推荐电影，无需重看': False,
            '重看就算了，给我新的': False, "I don't want to rewatch": False,
            'Do not watch Film 1 again': False, 'Avoid rewatching movies': False,
            'No rewatch please': False, '推荐一部新片': False,
            '我想重看一部电影': True, '推荐一部适合重温的电影': True,
            'I want to watch Film 1 again': True, 'Let me rewatch a movie': True,
            '不要恐怖片，但我想重温喜剧': True,
            '想重看，但不要重看了': False,
            '推荐《重温》，不要重复推荐': False,
            '如果重看电影有什么讲究': False, '我以前想重看，现在推荐新片': False,
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                self.assertEqual(rewatch_allowed(message), expected)


class ConstraintTurns(unittest.TestCase):
    def setUp(self):
        baseline.TurnTests.setUp(self)
        self.config = ExecutionConfig(30, 7, 3, 10, 'constraints-offline')

    request = baseline.TurnTests.request
    execute = baseline.TurnTests.execute
    chat = baseline.TurnTests.chat
    ids = baseline.TurnTests.ids

    def seed(self, kind='genre', value='horror', about='self', confidence=1,
             sentiment='dislike', seen='unknown', mid=None, layer='long', sid=None, status='active'):
        cursor = self.conn.execute('''INSERT INTO memories
            (user_id,about,layer,type,value,movie_id,movie_title,seen,sentiment,confidence,session_id,status)
            VALUES (7,?,?,?,?,?,?,?,?,?,?,?)''',
            (about, layer, kind, value, mid, value if kind == 'movie' else None,
             seen, sentiment, confidence, sid or self.sid, status))
        self.conn.commit()
        return cursor.lastrowid

    def request_fields(self, **fields):
        class Extractor(MockExtractor):
            def extract(instance, **kwargs):
                result = super().extract(**kwargs)
                result['current_request'] = deepcopy(fields)
                return result
        self.extractor = Extractor()

    def facts(self):
        initialize_viewing(self.conn)
        self.movies.get_movie = lambda mid: next((m for m in self.movies.movies if m['movie_id'] == mid), None)
        return SimpleNamespace(store=self.store, movies=self.movies)

    def action(self, resources, action, mid=1, **fields):
        row = self.conn.execute('SELECT version FROM app_film_state WHERE user_id=7 AND movie_id=?', (mid,)).fetchone()
        self.next_id += 1
        return change(resources, 7, {'request_id': 'view-'+str(self.next_id), 'movie_id': mid,
                                    'version': row[0] if row else 0, 'action': action, **fields})

    def test_negated_rewatch_keeps_session_and_both_seen_sources_excluded(self):
        self.movies = Catalog(3)
        first = self.chat('推荐一部电影')
        resources = self.facts()
        remaining = list({1, 2, 3} - self.ids(first))
        self.action(resources, 'watched', remaining[0])
        self.seed('movie', 'Film '+str(remaining[1]), mid=remaining[1], seen='yes', sentiment='like', layer='event')
        result = self.chat('不要重看，推荐一部新电影')
        self.assertFalse(result['recommendations'])

    def test_named_rewatch_opens_only_the_named_film(self):
        self.movies = Catalog(3)
        resources = self.facts()
        for mid in (1, 2, 3):
            self.action(resources, 'watched', mid)
        result = self.chat('我想重看《Film 1》，推荐一部')
        self.assertEqual(self.ids(result), {1})
        self.assertEqual({m['movie_id'] for m in self.model.prompts[-1]['candidates']}, {1})

    def test_generic_rewatch_does_not_remove_dislikes_or_explicit_rejections(self):
        self.movies = Catalog(4)
        resources = self.facts()
        self.action(resources, 'rate', 2, sentiment='dislike')
        self.chat('排除电影 ID 1，推荐一部电影')
        result = self.chat('我想重看三部电影')
        self.assertFalse(self.ids(result) & {1, 2})

    def test_unknown_named_rewatch_clarifies_instead_of_unlocking_all_seen_films(self):
        resources = self.facts()
        self.action(resources, 'watched')
        result = self.chat('我想重看《Unknown film》，推荐一部电影')
        self.assertFalse(result['recommendations'])
        self.assertIn('要重看的片名未能唯一匹配', result['reply'])
        self.assertFalse(self.model.prompts)

    def test_hard_dislike_filters_candidates_and_refills_for_all_and_selective(self):
        self.config = ExecutionConfig(5, 7, 3, 10, 'constraints-refill')
        self.seed()
        self.movies = Catalog(100)
        for strategy in ('all', 'selective'):
            result = self.chat('推荐三部电影', strategy)
            self.assertEqual(len(result['recommendations']), 3)
            self.assertTrue(all(c['genres'] == ['Comedy'] for c in result['recommendations']))
            self.assertTrue(all('Horror' not in c['genres'] for c in self.model.prompts[-1]['candidates']))
        self.assertGreaterEqual(len(self.movies.calls), 4)

    def test_selective_hard_constraints_survive_omission_from_top_k(self):
        disliked = self.seed(confidence=.6)
        self.seed(value='comedy',sentiment='like')
        self.request_fields(genres=['Comedy'])
        for n in range(12):
            self.seed('trait', 'trait-'+str(n), sentiment='like')
        self.config = ExecutionConfig(5, 7, 3, 1, 'constraints-top-k')
        result = self.chat('推荐三部电影', 'selective')
        self.assertTrue(result['recommendations'])
        self.assertNotIn(disliked, [m['memory_id'] for m in self.model.prompts[-1]['memories']])
        self.assertTrue(all(c['genres'] == ['Comedy'] for c in result['recommendations']))

    def test_current_genre_requirement_overrides_history_and_is_explained(self):
        disliked = self.seed()
        self.request_fields(genres=['Horror'])
        self.model.override = lambda p: {'recommendations': [{
            'movie_id': next(c['movie_id'] for c in p['candidates'] if 'Horror' in c['genres']),
            'reason': 'Current request', 'used_memory_ids': [disliked]}]}
        result = self.chat('今天想看恐怖片，推荐一部')
        self.assertEqual(result['recommendations'][0]['genres'], ['Horror'])
        self.assertIn('本轮明确要求优先', result['recommendations'][0]['reason'])
        self.assertEqual(self.model.prompts[-1]['recommendation_policy']['constraints']['overridden_memory_ids'], [disliked])
        self.assertEqual(self.conn.execute('SELECT sentiment FROM memories WHERE memory_id=?', (disliked,)).fetchone()[0], 'dislike')

    def test_current_explicit_exclusion_still_wins_over_positive_genre(self):
        self.seed()
        self.request_fields(genres=['Horror'], exclude_genres=['Horror'])
        result = self.chat('不要恐怖片，推荐一部电影')
        self.assertEqual(result['recommendations'][0]['genres'], ['Comedy'])

    def test_override_trace_survives_extractor_updating_original_preference(self):
        disliked = self.seed()
        class Extractor(MockExtractor):
            def extract(instance, **kwargs):
                return {'status': 'ok', 'source_text': kwargs['message'], 'current_request': {'genres': ['Horror']},
                    'candidates': [{'intent': 'assert', 'about': 'self', 'layer': 'long', 'type': 'genre',
                        'value': 'horror', 'seen': 'unknown', 'sentiment': 'like', 'strength': 'strong', 'evidence': kwargs['message']}]}
        self.extractor = Extractor()
        self.model.override = lambda p: {'recommendations': [{'movie_id': 2, 'reason': 'Current request', 'used_memory_ids': []}]}
        result = self.chat('我现在喜欢恐怖片，推荐一部恐怖电影')
        self.assertEqual(self.ids(result), {2})
        self.assertIn(disliked, self.model.prompts[-1]['recommendation_policy']['constraints']['overridden_memory_ids'])
        self.assertIn('本轮明确要求优先', result['recommendations'][0]['reason'])

    def test_named_request_overrides_personal_movie_dislike_with_explanation(self):
        resources = self.facts()
        self.action(resources, 'rate', 2, sentiment='dislike')
        self.model.override = lambda p: {'recommendations': [{'movie_id': 2, 'reason': 'Current request', 'used_memory_ids': []}]}
        result = self.chat('今天想看《Film 2》，推荐一部电影')
        self.assertEqual(self.ids(result), {2})
        self.assertIn('本轮明确要求优先', result['recommendations'][0]['reason'])

    def test_model_cannot_return_a_filtered_film_or_cite_conflicting_weak_dislike(self):
        disliked = self.seed()
        self.model.override = lambda p: {'recommendations': [{'movie_id': 2, 'reason': 'Wrong', 'used_memory_ids': [disliked]}]}
        result = self.chat('推荐一部电影')
        self.assertFalse(result['recommendations'])
        self.assertIn('未采用', result['reply'])
        # Weak preference stays soft, but cannot be cited as positive support
        # for a movie of exactly the disliked genre.
        self.conn.execute('UPDATE memories SET confidence=.4 WHERE memory_id=?', (disliked,)); self.conn.commit()
        result = self.chat('推荐一部电影')
        self.assertIn(2, {c['movie_id'] for c in self.model.prompts[-1]['candidates']})
        self.assertFalse(result['recommendations'])

    def test_weak_preference_without_conflicting_citation_is_not_hard_banned(self):
        self.seed(confidence=.4)
        self.model.override = lambda p: {'recommendations': [{'movie_id': 2, 'reason': 'Catalog selection', 'used_memory_ids': []}]}
        self.assertEqual(self.ids(self.chat('推荐一部电影')), {2})

    def test_subject_and_account_boundaries_apply_before_constraints(self):
        self.seed(about='partner')
        resources = self.facts()
        for mid in range(1, 31):
            self.action(resources, 'watched', mid)
        result = self.chat('为我的伴侣推荐一部电影')
        self.assertTrue(result['recommendations'])  # Self viewing is not partner history.
        self.assertEqual(result['recommendations'][0]['genres'], ['Comedy'])
        sid = self.store.start_session(8, 'create-8')
        self.assertTrue(self.chat('推荐一部电影', user_id=8, session_id=sid)['recommendations'])

    def test_seen_event_memory_excludes_without_import_and_deleted_facts_do_not(self):
        self.seed('movie', 'Film 1', mid=1, seen='yes', sentiment='neutral', layer='event')
        self.seed('movie', 'Film 2', mid=2, seen='yes', sentiment='neutral', layer='event', status='deleted')
        self.chat('推荐一部电影', 'selective')
        candidates = {c['movie_id'] for c in self.model.prompts[-1]['candidates']}
        self.assertNotIn(1, candidates)
        self.assertIn(2, candidates)
        self.assertFalse(self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='app_film_state'").fetchone())

    def test_partner_seen_event_applies_only_to_partner_or_joint_requests(self):
        self.seed('movie', 'Film 1', mid=1, seen='yes', sentiment='neutral', about='partner', layer='event')
        self.chat('推荐一部电影')
        self.assertIn(1, {c['movie_id'] for c in self.model.prompts[-1]['candidates']})
        self.chat('为我和伴侣推荐一部电影')
        self.assertNotIn(1, {c['movie_id'] for c in self.model.prompts[-1]['candidates']})

    def test_other_session_short_memory_is_not_a_constraint(self):
        other = self.store.start_session(7, 'other')
        self.seed(layer='short', sid=other)
        self.chat('推荐一部电影')
        self.assertIn(2, {c['movie_id'] for c in self.model.prompts[-1]['candidates']})

    def test_unresolved_title_excludes_only_when_uniquely_resolved(self):
        self.seed('movie', 'Film 1', seen='yes', sentiment='neutral', layer='event')
        self.seed('movie', 'Unknown film', seen='yes', sentiment='neutral', layer='event')
        self.chat('推荐一部电影')
        self.assertNotIn(1, {c['movie_id'] for c in self.model.prompts[-1]['candidates']})
        self.assertIn(2, {c['movie_id'] for c in self.model.prompts[-1]['candidates']})

    def test_import_void_and_undo_do_not_resurrect_source_seen_memory(self):
        self.seed('movie', 'Film 1', mid=1, seen='yes', sentiment='neutral', layer='event')
        resources = self.facts()
        self.assertEqual(import_memories(resources, 7)['imported'], 1)
        event = self.conn.execute('SELECT event_id FROM app_viewings WHERE movie_id=1').fetchone()[0]
        removed = self.action(resources, 'void', event_id=event)
        self.chat('推荐一部电影')
        self.assertIn(1, {c['movie_id'] for c in self.model.prompts[-1]['candidates']})
        self.action(resources, 'undo', target_request_id=removed['request_id'])
        self.chat('推荐一部电影')
        self.assertNotIn(1, {c['movie_id'] for c in self.model.prompts[-1]['candidates']})

    def test_correction_of_imported_memory_seen_no_is_used_without_rewriting_event(self):
        memory = self.seed('movie', 'Film 1', mid=1, seen='yes', sentiment='neutral', layer='event')
        resources = self.facts(); import_memories(resources, 7)
        self.conn.execute("UPDATE memories SET seen='no' WHERE memory_id=?", (memory,)); self.conn.commit()
        self.chat('推荐一部电影')
        self.assertIn(1, {c['movie_id'] for c in self.model.prompts[-1]['candidates']})
        self.assertEqual(self.conn.execute('SELECT count(*) FROM app_viewings WHERE voided_at IS NULL').fetchone()[0], 1)

    def test_manual_viewing_void_overrides_older_memory_but_new_fact_can_exclude_again(self):
        memory = self.seed('movie', 'Film 1', mid=1, seen='yes', sentiment='neutral', layer='event')
        resources = self.facts()
        viewed = self.action(resources, 'watched')
        self.action(resources, 'void', event_id=viewed['item']['viewings'][0]['event_id'])
        self.assertNotIn(1, RecommendationConstraints.for_turn(self.policy(), self.movies).movie_ids)
        self.conn.execute("UPDATE memories SET updated_at='2999-01-01T00:00:00Z' WHERE memory_id=?", (memory,)); self.conn.commit()
        self.assertIn(1, RecommendationConstraints.for_turn(self.policy(), self.movies).movie_ids)

    def test_new_seen_assertion_after_voiding_import_is_not_suppressed_forever(self):
        memory = self.seed('movie', 'Film 1', mid=1, seen='yes', sentiment='neutral', layer='event')
        resources = self.facts(); import_memories(resources, 7)
        event = self.conn.execute('SELECT event_id FROM app_viewings WHERE movie_id=1').fetchone()[0]
        self.action(resources, 'void', event_id=event)
        self.conn.execute("UPDATE memories SET updated_at='2999-01-01T00:00:00Z' WHERE memory_id=?", (memory,)); self.conn.commit()
        self.assertIn(1, RecommendationConstraints.for_turn(self.policy(), self.movies).movie_ids)

    def test_no_memory_can_use_only_the_current_negative_assertion(self):
        class Extractor(MockExtractor):
            def extract(instance, **kwargs):
                return {'status': 'ok', 'source_text': kwargs['message'], 'current_request': {}, 'candidates': [
                    {'intent': 'assert', 'about': 'self', 'layer': 'short', 'type': 'genre', 'value': 'horror',
                     'seen': 'unknown', 'sentiment': 'dislike', 'strength': 'strong', 'evidence': kwargs['message']}]}
        self.extractor = Extractor()
        self.chat('不要恐怖片，推荐一部电影', 'no')
        self.assertTrue(all('Horror' not in c['genres'] for c in self.model.prompts[-1]['candidates']))

    def policy(self, strategy='all'):
        return SimpleNamespace(options={'strategy': strategy, 'storage': self.storage, 'user_id': 7, 'session_id': self.sid},
            subjects=('self',), request={}, current_preferences=[], message='推荐电影', allow_rewatch=False)

    def test_no_memory_never_reads_history_even_with_negative_and_seen_facts(self):
        self.seed()
        self.seed('movie', 'Film 1', mid=1, seen='yes', sentiment='neutral', layer='event')
        with patch('backend4_constraints.scoped_store', side_effect=AssertionError('Historical memories read')), \
             patch('backend4_viewing.recommendation_state', side_effect=AssertionError('Viewing read')), \
             patch.object(self.storage, 'get_messages', side_effect=AssertionError('History read')):
            self.chat('不要重看，推荐一部电影', 'no')
        candidates = {c['movie_id'] for c in self.model.prompts[-1]['candidates']}
        self.assertTrue({1, 2} <= candidates)


if __name__ == '__main__':
    unittest.main()
