"""Feedback contract, rollback, attribution and actual ranking regressions."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import json
import sqlite3
import sys
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_five_part_optimization as optimization
from backend4_feedback import adjustment, model
from backend4_ranking import rank_candidates


class FeedbackHTTP(unittest.TestCase):
    setUp = optimization.OptimizationHTTP.setUp
    chat = optimization.OptimizationHTTP.chat
    rows = optimization.OptimizationHTTP.rows

    def read(self, subjects='self', uid=7, sid=None):
        return self.client.get(f'/api/v1/users/{uid}/recommendation-feedback', params={
            'session_id': sid or self.sid, 'subjects': subjects})

    def vote(self, card, action='accepted', version=0, subjects=None, rid=None, **extra):
        body = dict(request_id=rid or uuid.uuid4().hex, session_id=self.sid,
            turn_id=card.get('turn_id', 1), movie_id=card['movie_id'], action=action,
            version=version, subjects=subjects or ['self'])
        body.update(extra)
        return self.client.post('/api/v1/users/7/recommendation-feedback', json=body), body

    def test_ack_replay_modification_clear_and_no_fact_or_model_writes(self):
        original = self.chat()
        card = original['recommendations'][0]
        before = self.rows(); calls = len(self.model.prompts)
        first, body = self.vote(card, rid='accept')
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()['model']['count'], 1)
        self.assertEqual(first.json()['model']['genre_weights'], {})
        same, _ = self.vote(card, version=1)
        self.assertEqual(same.json()['version'], 1)
        second, _ = self.vote(card, action='not_interested', version=1)
        self.assertEqual(second.json()['version'], 2)
        self.assertEqual(second.json()['model']['rejected_ids'], [card['movie_id']])
        cleared, _ = self.vote(card, action='clear', version=2)
        self.assertEqual(cleared.json()['model']['count'], 0)
        replay = self.client.post('/api/v1/users/7/recommendation-feedback', json=body)
        self.assertEqual(replay.json(), first.json())  # Original receipt, not fresh state.
        self.assertEqual(self.read().json()['items'][0]['value'], 'none')
        self.assertEqual(self.rows(), before)
        self.assertEqual(len(self.model.prompts), calls)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM app_feedback_events').fetchone()[0], 3)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM app_viewings').fetchone()[0], 0)

    def test_stale_versions_and_same_request_different_body_cannot_overwrite(self):
        card = self.chat()['recommendations'][0]
        first, body = self.vote(card, rid='stable')
        self.assertEqual(first.status_code, 200)
        changed = self.client.post('/api/v1/users/7/recommendation-feedback', json={**body, 'action': 'clear'})
        self.assertEqual(changed.json()['code'], 'feedback_request_conflict')
        stale, _ = self.vote(card, action='not_interested')
        self.assertEqual(stale.json()['code'], 'feedback_version_conflict')
        self.assertEqual(self.read().json()['items'][0]['value'], 'accepted')

    def test_only_completed_matching_exposures_and_owned_sessions_are_accepted(self):
        card = self.chat()['recommendations'][0]
        for extra in ({'movie_id': 9999}, {'turn_id': 999}, {'session_id': 999}):
            response, _ = self.vote(card, **extra)
            self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(self.read(uid=8).status_code, 404)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE turn_requests SET status='failed'")
        self.assertEqual(self.vote(card)[0].status_code, 404)
        self.assertEqual(self.read().json()['items'], [])

    def test_new_context_cannot_be_reassigned_and_joint_does_not_pollute_self(self):
        result = self.chat('给我和伴侣推荐三部电影')
        rows = self.read().json()['items']
        self.assertTrue(rows)
        self.assertEqual(rows[0]['subjects'], ['self', 'partner'])
        card = result['recommendations'][0]
        wrong, _ = self.vote(card)
        self.assertEqual(wrong.json()['code'], 'feedback_scope_conflict')
        good, _ = self.vote(card, subjects=['self', 'partner'])
        self.assertEqual(good.status_code, 200, good.text)
        with closing(sqlite3.connect(self.db)) as conn:
            conn.row_factory = sqlite3.Row
            self.assertEqual(model(conn, 7, ['self'])['count'], 0)
            self.assertEqual(model(conn, 7, ['self', 'partner'])['count'], 1)

    def test_learning_needs_three_distinct_films_and_undo_recomputes_weights(self):
        self.extractor.request = {'genres': ['Comedy']}
        result = self.chat('只要喜剧电影，推荐三部')
        cards = [c for c in result['recommendations'] if c['genres'] == ['Comedy']]
        self.assertGreaterEqual(len(cards), 3)
        for index, card in enumerate(cards[:3]):
            response, _ = self.vote(card)
            self.assertEqual(response.status_code, 200, response.text)
            learned = response.json()['model']
            if index < 2:
                self.assertEqual(learned['genre_weights'], {})
        self.assertGreater(learned['genre_weights']['comedy'], 0)
        self.assertLess(learned['genre_weights']['comedy'], .6)
        cleared, _ = self.vote(cards[0], action='clear', version=1)
        self.assertEqual(cleared.json()['model']['genre_weights'], {})

    def test_rejection_affects_next_session_but_no_memory_never_reads_feedback(self):
        card = self.chat()['recommendations'][0]
        self.assertEqual(self.vote(card, 'not_interested')[0].status_code, 200)
        self.sid = self.client.post('/api/v1/sessions', json={'user_id': 7, 'request_id': 'new'}).json()['session_id']
        next_turn = self.chat('推荐十部电影')
        self.assertNotIn(card['movie_id'], [c['movie_id'] for c in next_turn['recommendations']])
        self.assertNotIn(card['movie_id'], [c['movie_id'] for c in self.model.prompts[-1]['candidates']])
        with patch('backend4_policy.feedback_model', side_effect=AssertionError('No Memory read feedback')):
            self.chat('推荐三部电影', strategy='no')
        self.assertEqual(self.model.prompts[-1]['recommendation_policy']['feedback'], {})

    def test_accepted_recall_still_obeys_hard_year_and_genre_filters(self):
        card = self.chat()['recommendations'][0]
        self.assertEqual(self.vote(card)[0].status_code, 200)
        self.sid = self.client.post('/api/v1/sessions', json={'user_id': 7, 'request_id': 'new'}).json()['session_id']
        other = 'Horror' if 'Comedy' in card['genres'] else 'Comedy'
        self.extractor.request = {'genres': [other], 'constraints': {'year_from': 2010}}
        result = self.chat('只要' + ('恐怖' if other == 'Horror' else '喜剧') + '电影，推荐三部')
        for movie in result['recommendations']:
            self.assertIn(other, movie['genres']); self.assertGreaterEqual(movie['year'], 2010)
            self.assertNotEqual(movie['movie_id'], card['movie_id'])

    def test_legacy_cards_require_explicit_scope_and_read_is_side_effect_free(self):
        card = self.chat()['recommendations'][0]
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('DELETE FROM app_recommendation_contexts')
        before = self.rows()
        row = self.read('partner').json()['items'][0]
        self.assertTrue(row['legacy']); self.assertEqual(row['subjects'], ['partner'])
        self.assertEqual(self.rows(), before)
        response, body = self.vote(card, subjects=['partner'])
        self.assertEqual(response.status_code, 200)
        del body['subjects']
        self.assertEqual(self.client.post('/api/v1/users/7/recommendation-feedback', json=body).status_code, 400)

    def test_failed_receipt_persistence_rolls_back_vote_and_event(self):
        card = self.chat()['recommendations'][0]
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("CREATE TRIGGER deny_feedback BEFORE INSERT ON app_feedback_operations BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.vote(card)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM app_feedback_events').fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM app_recommendation_feedback').fetchone()[0], 0)


class RankingTests(unittest.TestCase):
    def test_learned_weights_change_real_order_and_clear_restores_baseline(self):
        films = [dict(movie_id=1, genres=['Horror']), dict(movie_id=2, genres=['Comedy'])]
        policy = SimpleNamespace(request={}, selected_memories=[], target=1, feedback={})
        self.assertEqual(rank_candidates(deepcopy(films), policy, None, 2)[0]['movie_id'], 1)
        policy.feedback = dict(count=3, genre_weights={'comedy': .25}, accepted_ids=[])
        self.assertEqual(rank_candidates(deepcopy(films), policy, None, 2)[0]['movie_id'], 2)
        policy.feedback = dict(count=1, genre_weights={}, accepted_ids=[2])
        self.assertEqual(rank_candidates(deepcopy(films), policy, None, 2)[0]['movie_id'], 2)
        policy.feedback = dict(count=0, genre_weights={}, accepted_ids=[])
        self.assertEqual(rank_candidates(deepcopy(films), policy, None, 2)[0]['movie_id'], 1)


if __name__ == '__main__':
    unittest.main()
