"""Parsed recommendation validation tests; no model, database or query calls."""

from copy import deepcopy
import json
import unittest

from strategy_recommendation.contracts import Strategy
from strategy_recommendation.prompt import build_recommendation_prompt
from strategy_recommendation.validation import (
    RecommendationValidationError, validate_recommendations,
)


def memory(mid=7):
    return {"memory_id": mid, "user_id": 1, "about": "self", "layer": "long",
            "type": "genre", "value": "comedy", "movie_id": None,
            "movie_title": None, "movie_year": None, "seen": "unknown",
            "sentiment": "like", "confidence": 0.6, "status": "active",
            "source_text": None, "session_id": None,
            "created_at": "2026-10-16T08:00:00Z", "updated_at": "2026-10-16T08:00:00Z",
            "last_used_at": None}


def recommendation(movie_id=1, used=None, reason="符合本轮喜剧需求"):
    return {"movie_id": movie_id, "reason": reason,
            "used_memory_ids": [] if used is None else used}


class RecommendationValidationTests(unittest.TestCase):
    def setUp(self):
        self.candidates = [{"movie_id": i, "title": f"Synthetic {i}", "year": None,
                            "genres": ["comedy"]} for i in range(1, 7)]
        self.memories = [memory()]

    def validate(self, parsed, *, strategy="all", **kwargs):
        return validate_recommendations(parsed, strategy=strategy,
            candidates=kwargs.pop("candidates", self.candidates),
            memories=kwargs.pop("memories", self.memories), **kwargs)

    def assert_invalid(self, code, parsed, **kwargs):
        with self.assertRaises(RecommendationValidationError) as raised:
            self.validate(parsed, **kwargs)
        self.assertEqual(raised.exception.code, code)
        self.assertIsInstance(raised.exception, ValueError)
        return raised.exception

    def test_valid_no(self):
        parsed = {"recommendations": [recommendation()]}
        self.assertEqual(self.validate(parsed, strategy=Strategy.NO, memories=[]), parsed["recommendations"])

    def test_valid_all_and_selective_allow_provided_or_empty_references(self):
        for strategy in ("all", Strategy.ALL, "selective", Strategy.SELECTIVE):
            with self.subTest(strategy=strategy):
                memories = [dict(memory(), score=0.3, match_reason="fixture")] if strategy == "selective" else self.memories
                parsed = {"recommendations": [recommendation(1, [7]), recommendation(2)]}
                self.assertEqual(self.validate(parsed, strategy=strategy, memories=memories), parsed["recommendations"])

    def test_empty_recommendations_and_empty_candidate_pool(self):
        self.assertEqual(self.validate({"recommendations": []}, candidates=[]), [])

    def test_top_level_must_be_dictionary(self):
        for value in (None, [], "private raw output", 1, True):
            with self.subTest(value=value):
                self.assert_invalid("invalid_recommendations", value)

    def test_recommendations_key_is_required(self):
        self.assert_invalid("invalid_recommendations", {})

    def test_recommendations_must_be_list(self):
        for value in (None, {}, "text", (), 1):
            with self.subTest(value=value):
                self.assert_invalid("invalid_recommendations", {"recommendations": value})

    def test_recommendation_item_must_be_dictionary(self):
        for item in (None, [], "text", 1):
            with self.subTest(item=item):
                self.assert_invalid("invalid_recommendations", {"recommendations": [item]})

    def test_movie_and_reason_fields_are_required(self):
        for field, code in (("movie_id", "invalid_movie_id"), ("reason", "invalid_reason")):
            item = recommendation(); del item[field]
            self.assert_invalid(code, {"recommendations": [item]})

    def test_movie_id_requires_positive_nonbool_integer(self):
        for value in (True, False, 0, -1, "1", 1.0, None, [], {}):
            with self.subTest(value=value):
                self.assert_invalid("invalid_movie_id", {"recommendations": [recommendation(value)]})

    def test_movie_not_in_candidates_is_rejected(self):
        self.assert_invalid("movie_not_in_candidates", {"recommendations": [recommendation(999)]})

    def test_reason_must_be_nonblank_string_without_repair(self):
        for reason in (None, 1, [], {}, "", " \t\n"):
            with self.subTest(reason=reason):
                self.assert_invalid("invalid_reason", {"recommendations": [recommendation(reason=reason)]})
        item = recommendation(reason="  保留原文  ")
        self.assertEqual(self.validate({"recommendations": [item]})[0]["reason"], item["reason"])

    def test_used_memory_ids_field_is_required(self):
        item = recommendation(); del item["used_memory_ids"]
        self.assert_invalid("invalid_used_memory_ids", {"recommendations": [item]})

    def test_used_memory_ids_must_be_list(self):
        for value in (None, "7", 7, (7,), {7}):
            item = recommendation(); item["used_memory_ids"] = value
            self.assert_invalid("invalid_used_memory_ids", {"recommendations": [item]})

    def test_used_memory_id_requires_positive_nonbool_integer(self):
        for value in (True, False, 0, -1, "7", 7.0, None, [], {}):
            with self.subTest(value=value):
                self.assert_invalid("invalid_used_memory_ids", {"recommendations": [recommendation(1, [value])]})

    def test_unprovided_memory_is_rejected(self):
        self.assert_invalid("memory_not_provided", {"recommendations": [recommendation(1, [999])]})

    def test_no_memory_references_rejected_without_removal(self):
        parsed = {"recommendations": [recommendation(1, [7])]}
        before = deepcopy(parsed)
        self.assert_invalid("no_memory_violation", parsed, strategy="no", memories=[])
        self.assertEqual(parsed, before)

    def test_no_memory_rejects_nonempty_authorized_memories(self):
        self.assert_invalid("no_memory_violation", {"recommendations": []}, strategy="no")

    def test_duplicate_movies_rejected(self):
        self.assert_invalid("duplicate_movie", {"recommendations": [recommendation(), recommendation()]})

    def test_duplicate_memory_ids_rejected_per_recommendation(self):
        self.assert_invalid("duplicate_memory_id", {"recommendations": [recommendation(1, [7, 7])]})
        parsed = {"recommendations": [recommendation(1, [7]), recommendation(2, [7])]}
        self.assertEqual(len(self.validate(parsed)), 2)

    def test_count_limit_is_not_silently_truncated(self):
        parsed = {"recommendations": [recommendation(i) for i in range(1, 7)]}
        self.assert_invalid("too_many_recommendations", parsed)
        self.assertEqual(len(self.validate(parsed, max_recommendations=6)), 6)

    def test_invalid_max_recommendations(self):
        for limit in (0, -1, True, False, 1.0, "5", None):
            with self.subTest(limit=limit):
                self.assert_invalid("invalid_max_recommendations", {"recommendations": []}, max_recommendations=limit)

    def test_invalid_strategy(self):
        for strategy in ("ALL", "unknown", "", True, None, []):
            with self.subTest(strategy=strategy):
                self.assert_invalid("invalid_strategy", {"recommendations": []}, strategy=strategy)

    def test_input_objects_unchanged_on_success_and_error(self):
        for bad in (False, True):
            parsed = {"recommendations": [recommendation(1, [7]), recommendation(999 if bad else 2)]}
            before = deepcopy((parsed, self.candidates, self.memories))
            if bad:
                self.assert_invalid("movie_not_in_candidates", parsed)
            else:
                result = self.validate(parsed)
                result[0]["used_memory_ids"].append(999)
                result[0]["reason"] = "changed result"
            self.assertEqual((parsed, self.candidates, self.memories), before)

    def test_original_recommendation_and_reference_order_preserved(self):
        parsed = {"recommendations": [recommendation(3, [8, 7]), recommendation(1)]}
        result = self.validate(parsed, memories=[memory(7), memory(8)])
        self.assertEqual(result, parsed["recommendations"])
        self.assertEqual([r["movie_id"] for r in result], [3, 1])
        self.assertEqual(result[0]["used_memory_ids"], [8, 7])

    def test_one_invalid_item_rejects_whole_result_without_privacy_leak(self):
        private = "PRIVATE USER HISTORY MARKER"
        parsed = {"recommendations": [recommendation(1), recommendation(999, reason=private)]}
        before = deepcopy(parsed)
        error = self.assert_invalid("movie_not_in_candidates", parsed)
        self.assertNotIn(private, str(error))
        self.assertNotIn(repr(parsed), str(error))
        self.assertEqual(parsed, before)

    def test_invalid_candidate_authorization_ids_fail_closed(self):
        for candidate in ({"movie_id": True}, {"movie_id": "1"}, {"movie_id": 0}, {}, None):
            with self.subTest(candidate=candidate):
                self.assert_invalid("invalid_candidates", {"recommendations": []}, candidates=[candidate])
        self.assert_invalid("invalid_candidates", {"recommendations": []}, candidates=None)

    def test_invalid_memory_authorization_ids_fail_closed(self):
        for item in ({"memory_id": True}, {"memory_id": 0}, {"memory_id": "7"}, {}, None):
            with self.subTest(item=item):
                self.assert_invalid("invalid_memories", {"recommendations": []}, memories=[item])
        self.assert_invalid("invalid_memories", {"recommendations": []}, memories=None)

    def test_prompt_field_names_match_validator_output(self):
        prompt = build_recommendation_prompt("all", "喜剧", {}, self.memories, self.candidates)
        for field in ("recommendations", "movie_id", "reason", "used_memory_ids"):
            self.assertIn('"'+field+'"', prompt["system_prompt"])
        data = json.loads(prompt["user_prompt"])
        parsed = {"recommendations": [recommendation(1, [7])]}
        self.assertEqual(validate_recommendations(parsed, strategy=data["strategy"],
            candidates=data["candidates"], memories=data["memories"]), parsed["recommendations"])


if __name__ == "__main__":
    unittest.main()