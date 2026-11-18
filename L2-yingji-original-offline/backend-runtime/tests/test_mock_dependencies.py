"""Mock output is deterministic, isolated, explicitly demonstrative and validated."""
from copy import deepcopy
import json
import unittest

from strategy_recommendation.api.mock_dependencies import MockExtractor, MockRecommender
from strategy_recommendation.chat_turn import DependencyFailure
from strategy_recommendation.prompt import build_recommendation_prompt
from strategy_recommendation.validation import validate_recommendations


class MockDependencyTests(unittest.TestCase):
    def setUp(self):
        self.movies = [{"movie_id": 2, "title": "电影二", "year": None, "genres": []},
                       {"movie_id": 1, "title": "电影一", "year": 1995, "genres": ["Comedy"]}]

    def test_extractor_empty_payload_preserves_current_message_and_is_independent(self):
        extractor = MockExtractor()
        message = " 当前消息 "
        first = extractor.extract(message=message)
        self.assertEqual(first, {"status": "empty", "source_text": message,
                                 "candidates": [], "current_request": {}})
        first["candidates"].append({"unexpected": True})
        first["current_request"]["history"] = "never shared"
        self.assertEqual(extractor.extract(message=message)["candidates"], [])
        self.assertEqual(extractor.extract(message=message)["current_request"], {})

    def test_extract_signature_cannot_accept_history_or_storage(self):
        for key in ("history", "storage", "session_id"):
            with self.subTest(key=key), self.assertRaises(TypeError):
                MockExtractor().extract(message="hello", **{key: object()})

    def test_recommender_uses_actual_candidate_order_and_validation_all_strategies(self):
        before = deepcopy(self.movies)
        for strategy in ("no", "all", "selective"):
            prompt = build_recommendation_prompt(strategy, "hello", {}, [], self.movies)
            result = MockRecommender().generate(**prompt)
            validated = validate_recommendations(result, strategy=strategy, candidates=self.movies, memories=[])
            self.assertEqual([r["movie_id"] for r in validated], [2, 1])
            self.assertTrue(all("演示" in r["reason"] and r["used_memory_ids"] == [] for r in validated))
            self.assertEqual(result, MockRecommender().generate(**prompt))
        self.assertEqual(self.movies, before)

    def test_recommender_respects_max_and_empty_candidates(self):
        prompt = build_recommendation_prompt("no", "hello", {}, [], self.movies, max_recommendations=1)
        self.assertEqual(len(MockRecommender().generate(**prompt)["recommendations"]), 1)
        prompt = build_recommendation_prompt("no", "hello", {}, [], [])
        self.assertEqual(MockRecommender().generate(**prompt), {"recommendations": []})

    def test_invalid_prompt_and_ids_use_safe_failure(self):
        for value in ("SECRET not json", "[]", json.dumps({"candidates": [], "max_recommendations": True}),
                      json.dumps({"candidates": [{"movie_id": True}], "max_recommendations": 1})):
            with self.subTest(value=value), self.assertRaises(DependencyFailure) as caught:
                MockRecommender().generate(system_prompt="system", user_prompt=value)
            self.assertNotIn("SECRET", str(caught.exception))

    def test_recommender_result_lists_are_independent(self):
        prompt = build_recommendation_prompt("no", "hello", {}, [], self.movies)
        first = MockRecommender().generate(**prompt)
        first["recommendations"][0]["used_memory_ids"].append(99)
        self.assertEqual(MockRecommender().generate(**prompt)["recommendations"][0]["used_memory_ids"], [])
