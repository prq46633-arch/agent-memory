"""Current-turn language, mixed-history isolation, durable fallback and replay."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend4_language import response_language, reply_matches_language
import test_dialogue as fixtures


class LanguagePolicy(unittest.TestCase):
    def test_current_input_and_explicit_choice(self):
        cases = [
            ('can you recommend a film', 'en'), ('请推荐一部电影', 'zh'),
            ('Can you recommend something like 《流浪地球》?', 'en'),
            ('我喜欢 Interstellar，请推荐类似电影', 'zh'), ('《流浪地球》', 'zh'),
            ('请用英文回答，推荐一部科幻片', 'en'),
            ('Please answer in Chinese and recommend a film.', 'zh'),
            ('请不要用英文回答，推荐一部电影', 'zh'),
            ("Please don't reply in Chinese. Recommend a film.", 'en'),
            ('Explain the phrase "请用中文回答" in English.', 'en'),
            ("I don't like horror and don't want a repeat.", 'en'),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(response_language(text), expected)

    def test_original_titles_and_current_quotes_are_allowed_without_masking_prose(self):
        self.assertTrue(reply_matches_language('Try 《流浪地球》 for its science-fiction setting.', 'en', titles=['流浪地球']))
        self.assertFalse(reply_matches_language('当然可以！Try 《流浪地球》.', 'en', titles=['流浪地球']))
        self.assertTrue(reply_matches_language('这里可以看看 Interstellar。', 'zh', titles=['Interstellar']))
        self.assertFalse(reply_matches_language('Here are the picks.', 'zh'))
        self.assertTrue(reply_matches_language('The phrase "你好" is a greeting.', 'en', message='Explain "你好".'))
        self.assertFalse(reply_matches_language('"当然可以，我来推荐电影。"', 'en', message='Recommend a film.'))


class ConversationLanguage(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.Conversations('test_greeting_preserves_natural_prose_and_saves_empty_snapshot')
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def test_english_turn_after_chinese_history_has_authoritative_locale(self):
        h = self.case
        original = h.chat('你好')['reply']
        h.recommend(1)
        h.model.reply = {'reply': 'Here is a film that fits your preferences.', 'used_memory_ids': []}
        result = h.chat('can you recommend a film')
        self.assertEqual(result['status'], 'success')
        payload = h.payload('dialogue_reply')
        self.assertEqual(payload['response_language'], 'en')
        self.assertTrue(any(m['text'] == original for m in payload['recent_dialogue']))
        self.assertIn('Here is a film', result['reply'])

    def test_wrong_language_is_not_saved_and_retry_replays_without_more_calls(self):
        h = self.case
        h.chat('你好')
        h.recommend(1)
        h.model.reply = {'reply': '当然可以！根据你喜欢喜剧的口味，推荐如下。', 'used_memory_ids': []}
        body = {'user_id': 7, 'session_id': h.sid, 'request_id': 'english-after-chinese',
                'strategy': 'all', 'message': 'can you recommend a film'}
        first = h.chat(body=body)
        self.assertEqual(first['status'], 'partial_success')
        self.assertEqual(len(first['recommendations']), 1)
        self.assertNotIn('当然可以', first['reply'])
        self.assertTrue(reply_matches_language(first['reply'], 'en'))
        calls = deepcopy(h.model.calls)
        self.assertEqual(h.chat(body=body), first)
        self.assertEqual(h.model.calls, calls)
        self.assertEqual(h.store.get_messages(7, h.sid)[-1]['text'], first['reply'])
        self.assertEqual(sum(t == 'dialogue_reply' for t, _ in calls), 2)

    def test_switching_back_to_chinese_ignores_english_history(self):
        h = self.case
        h.model.reply = {'reply': 'Hello! What would you like to watch?', 'used_memory_ids': []}
        h.chat('Hello')
        h.model.reply = {'reply': '你好，我们可以聊聊你想看的电影。', 'used_memory_ids': []}
        result = h.chat('你好，想聊聊电影')
        self.assertEqual(result['status'], 'success')
        self.assertEqual(h.payload('dialogue_reply')['response_language'], 'zh')
        self.assertEqual(result['reply'], h.model.reply['reply'])

    def test_explicit_language_also_controls_verified_card_reasons(self):
        h = self.case
        for film in h.movies.movies:
            film['genres'] = ['Sci-Fi']
        h.recommend(1)
        h.model.reply = {'reply': 'Here is your verified recommendation.', 'used_memory_ids': []}
        result = h.chat('请用英文回答，推荐一部科幻电影')
        self.assertEqual(h.payload('dialogue_reply')['response_language'], 'en')
        self.assertEqual(result['status'], 'success')
        self.assertEqual(len(result['recommendations']), 1)
        for movie in result['recommendations']:
            self.assertTrue(reply_matches_language(movie['reason'], 'en', titles=[movie['title']]))


if __name__ == '__main__':
    unittest.main()
