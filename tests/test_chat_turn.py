"""No Memory internal turn tests using recording Fakes, without database or LLM."""

from copy import deepcopy
import json
import unittest

from strategy_recommendation.adapters.storage import StorageAdapter
from strategy_recommendation.chat_turn import ChatTurnError, chat_turn
from strategy_recommendation.contracts import Strategy
from strategy_recommendation.validation import RecommendationValidationError


class FakeStore:
    def __init__(self, calls):
        self.calls = calls
        self.user_duplicate = False
        self.assistant_duplicate = False
        self.write_result = {"duplicate": False, "changes": [{"op": "add", "memory_id": 7}]}
        self.payload = None
        self.messages = []

    def append_message(self, session_id, turn_id, role, text, meta=None):
        self.calls.append("save_" + role)
        self.messages.append((session_id, turn_id, role, text, meta))
        return {"duplicate": self.user_duplicate if role == "user" else self.assistant_duplicate,
                "message": {"text": text, "meta": meta}}

    def apply_candidates(self, user_id, session_id, turn_id, payload):
        self.calls.append("apply")
        self.apply_args = (user_id, session_id, turn_id)
        self.payload = payload
        return self.write_result

    def _forbidden(self, *args, **kwargs):
        raise AssertionError("No Memory accessed history or usage feedback")

    get_messages = get_all_memories = get_relevant_memories = _forbidden
    get_seen_movies = mark_used = _forbidden

    @property
    def user_profiles(self):
        return self._forbidden()


class FakeMovieQuery:
    def __init__(self, calls):
        self.calls = calls
        self.candidates = [
            {"movie_id": 42, "title": "合成喜剧", "year": 2001, "genres": ["Comedy"]},
            {"movie_id": 43, "title": "合成恐怖", "year": 2002, "genres": ["Horror"]},
        ]

    def search_movies(self, genres=None, exclude_genres=None, year_from=None,
                      year_to=None, limit=10, seed=None):
        self.calls.append("search")
        self.query = (genres, exclude_genres, year_from, year_to, limit, seed)
        return self.candidates

    def match_movie(self, name, year_hint=None):
        raise AssertionError("Unexpected movie matching")

    def get_movie(self, movie_id):
        raise AssertionError("Unexpected movie detail query")

    def get_movies_by_ids(self, ids):
        raise AssertionError("Unexpected batch query")


class FakeExtractor:
    def __init__(self, calls):
        self.calls = calls
        self.payload = {
            "status": "ok", "source_text": "今晚想看喜剧，不看恐怖片",
            "candidates": [{"intent": "assert", "about": "self", "layer": "short",
                "type": "genre", "value": "comedy", "seen": "unknown",
                "sentiment": "want", "strength": "medium", "evidence": "想看喜剧"}],
            "current_request": {"genres": ["comedy"], "exclude_genres": ["horror"]},
            "request_source": "current_message", "extension": {"tags": ["保留"]},
        }

    def extract(self, *, message):
        self.calls.append("extract")
        self.message = message
        return self.payload


class FakeRecommender:
    def __init__(self, calls):
        self.calls = calls
        self.parsed = {"recommendations": [
            {"movie_id": 42, "reason": "喜剧类型符合本轮需求。", "used_memory_ids": []}]}

    def generate(self, *, system_prompt, user_prompt):
        self.calls.append("generate")
        self.system_prompt = system_prompt
        self.user_prompt = user_prompt
        return self.parsed


class ChatTurnTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.store = FakeStore(self.calls)
        self.storage = StorageAdapter(self.store)
        self.movies = FakeMovieQuery(self.calls)
        self.extractor = FakeExtractor(self.calls)
        self.recommender = FakeRecommender(self.calls)

    def run_turn(self, **overrides):
        args = dict(user_id=7, session_id=3, turn_id=1,
                    message="今晚想看喜剧，不看恐怖片", strategy="no", storage=self.storage,
                    movies=self.movies, extractor=self.extractor, recommender=self.recommender)
        args.update(overrides)
        return chat_turn(**args)

    def test_normal_no_turn_result_and_reply(self):
        result = self.run_turn(strategy=Strategy.NO)
        self.assertEqual(result["status"], "success")
        self.assertEqual((result["user_id"], result["session_id"], result["turn_id"]), (7, 3, 1))
        self.assertEqual(result["recommendations"], self.recommender.parsed["recommendations"])
        self.assertEqual(result["recommendations"][0]["movie_id"], 42)
        self.assertIn("合成喜剧", result["reply"])
        self.assertIn("喜剧类型符合本轮需求。", result["reply"])
        self.assertEqual(result["recommendation_status"], "saved")
        self.assertTrue(result["user_message_saved"] and result["assistant_message_saved"])
        self.assertEqual(result["usage_feedback_status"], "skipped")
        self.assertEqual(result["failed_steps"], [])
        self.assertIs(result["memory_write_result"], self.store.write_result)

    def test_dependency_order_and_no_history_reads(self):
        self.run_turn()
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "search", "generate", "save_assistant"])

    def test_extractor_and_recommender_receive_only_explicit_inputs(self):
        self.run_turn()
        # Keyword-only Fake signatures reject storage/history/session arguments.
        self.assertEqual(self.extractor.message, "今晚想看喜剧，不看恐怖片")
        self.assertIsInstance(self.recommender.system_prompt, str)
        data = json.loads(self.recommender.user_prompt)
        self.assertEqual(data["memories"], [])
        self.assertEqual(data["strategy"], "no")
        self.assertNotIn("history", data)
        self.assertNotIn("changes", data)
        self.assertEqual([m["movie_id"] for m in data["candidates"]], [42])

    def test_complete_original_payload_and_correct_write_parameters(self):
        self.run_turn()
        self.assertIs(self.store.payload, self.extractor.payload)
        self.assertEqual(self.store.apply_args, (7, 3, 1))
        self.assertEqual(self.store.payload["extension"], {"tags": ["保留"]})
        self.assertEqual(self.store.payload["request_source"], "current_message")

    def test_assistant_message_meta_and_parameters(self):
        result = self.run_turn()
        self.assertEqual(self.store.messages[0], (3, 1, "user", self.extractor.message, None))
        message = self.store.messages[1]
        self.assertEqual(message[:4], (3, 1, "assistant", result["reply"]))
        self.assertEqual(message[4], {"strategy": "no", "recommendations": result["recommendations"]})

    def test_empty_candidates_skip_generator_and_save_clear_reply(self):
        self.movies.candidates = []
        result = self.run_turn()
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["recommendations"], [])
        self.assertIn("没有符合", result["reply"])
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "search", "save_assistant"])

    def test_filtering_to_empty_also_skips_generator(self):
        self.extractor.payload["current_request"]["constraints"] = {"year_from": 2020}
        self.assertEqual(self.run_turn()["recommendations"], [])
        self.assertNotIn("generate", self.calls)

    def test_query_limit_seed_and_recommendation_limit_forwarded(self):
        self.run_turn(candidate_limit=20, candidate_seed=-2, max_recommendations=2)
        self.assertEqual(self.movies.query, (None, None, None, None, 20, -2))
        self.assertEqual(json.loads(self.recommender.user_prompt)["max_recommendations"], 2)

    def test_invalid_positive_integer_parameters_have_no_side_effects(self):
        for name in ("user_id", "session_id", "turn_id", "candidate_limit", "max_recommendations"):
            for value in (True, False, 0, -1, 1.0, "1", None):
                with self.subTest(name=name, value=value):
                    with self.assertRaises(ChatTurnError):
                        self.run_turn(**{name: value})
                    self.assertEqual(self.calls, [])

    def test_invalid_message_and_seed_have_no_side_effects(self):
        for message in (None, True, 1, "", " \n\t"):
            with self.assertRaises(ChatTurnError):
                self.run_turn(message=message)
        for seed in (True, False, "1", 1.0):
            with self.assertRaises(ChatTurnError):
                self.run_turn(candidate_seed=seed)
        self.assertEqual(self.calls, [])

    def test_all_selective_and_invalid_strategies_rejected_before_writes(self):
        for strategy in ("all", Strategy.ALL, "selective", Strategy.SELECTIVE, "NO", None, [], True):
            with self.subTest(strategy=strategy):
                with self.assertRaises(ChatTurnError) as raised:
                    self.run_turn(strategy=strategy)
                self.assertEqual(raised.exception.code, "unsupported_strategy")
                self.assertEqual(self.calls, [])

    def test_duplicate_user_message_stops_before_extraction(self):
        self.store.user_duplicate = True
        with self.assertRaises(ChatTurnError) as raised:
            self.run_turn()
        self.assertEqual(raised.exception.code, "duplicate_user_message")
        self.assertEqual(self.calls, ["save_user"])

    def test_duplicate_candidate_write_stops_before_query(self):
        self.store.write_result["duplicate"] = True
        with self.assertRaises(ChatTurnError) as raised:
            self.run_turn()
        self.assertEqual(raised.exception.code, "duplicate_candidate_write")
        self.assertEqual(self.calls, ["save_user", "extract", "apply"])

    def test_invalid_extraction_status_stops_without_empty_request_fallback(self):
        for payload in (None, [], {}, {"status": "error", "current_request": None}, {"status": "unknown"}):
            with self.subTest(payload=payload):
                self.calls.clear()
                self.extractor.payload = payload
                with self.assertRaises(ChatTurnError) as raised:
                    self.run_turn()
                self.assertEqual(raised.exception.code, "invalid_extraction_status")
                self.assertEqual(self.calls, ["save_user", "extract"])

    def test_ok_empty_missing_or_null_request_normalize_without_payload_changes(self):
        for status in ("ok", "empty"):
            for missing in (True, False):
                self.extractor.payload = {"status": status, "source_text": "原文", "candidates": []}
                if not missing:
                    self.extractor.payload["current_request"] = None
                before = deepcopy(self.extractor.payload)
                self.run_turn()
                self.assertEqual(json.loads(self.recommender.user_prompt)["current_request"], {})
                self.assertEqual(self.extractor.payload, before)
                self.assertIs(self.store.payload, self.extractor.payload)

    def test_invalid_current_request_is_rejected_without_write(self):
        for request in ([], "text", True, 1):
            self.calls.clear()
            self.extractor.payload["current_request"] = request
            with self.assertRaises(ChatTurnError) as raised:
                self.run_turn()
            self.assertEqual(raised.exception.code, "invalid_current_request")
            self.assertEqual(self.calls, ["save_user", "extract"])

    def test_invalid_recommendation_stops_without_assistant_save(self):
        for parsed in (None, "not parsed JSON", {}, {"recommendations": [{"movie_id": 999, "reason": "虚构", "used_memory_ids": []}]}):
            self.calls.clear()
            self.recommender.parsed = parsed
            with self.assertRaises(RecommendationValidationError):
                self.run_turn()
            self.assertEqual(self.calls, ["save_user", "extract", "apply", "search", "generate"])

    def test_no_memory_reference_rejected(self):
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [7]
        with self.assertRaises(RecommendationValidationError) as raised:
            self.run_turn()
        self.assertEqual(raised.exception.code, "no_memory_violation")
        self.assertNotIn("save_assistant", self.calls)

    def test_inputs_not_modified(self):
        before = deepcopy((self.extractor.payload, self.movies.candidates, self.recommender.parsed))
        self.run_turn()
        self.assertEqual((self.extractor.payload, self.movies.candidates, self.recommender.parsed), before)

    def test_valid_empty_generation_has_distinct_reply(self):
        self.recommender.parsed = {"recommendations": []}
        result = self.run_turn()
        self.assertIn("generate", self.calls)
        self.assertEqual(result["recommendations"], [])
        self.assertIn("未生成", result["reply"])

    def test_dependency_exception_propagates_once_without_retry(self):
        error = RuntimeError("test dependency failure")
        def fail(*, system_prompt, user_prompt):
            self.calls.append("generate")
            raise error
        self.recommender.generate = fail
        with self.assertRaises(RuntimeError) as raised:
            self.run_turn()
        self.assertIs(raised.exception, error)
        self.assertEqual(self.calls.count("generate"), 1)
        self.assertNotIn("save_assistant", self.calls)

    def test_duplicate_assistant_is_not_reported_as_fresh_success(self):
        self.store.assistant_duplicate = True
        with self.assertRaises(ChatTurnError) as raised:
            self.run_turn()
        self.assertEqual(raised.exception.code, "duplicate_assistant_message")


    def test_assistant_save_failure_propagates_once_without_usage_feedback(self):
        error = RuntimeError("assistant persistence failure")
        save_message = self.store.append_message
        attempts = []

        def append_message(session_id, turn_id, role, text, meta=None):
            attempts.append(role)
            if role == "assistant":
                self.calls.append("save_assistant")
                self.assertEqual(meta["recommendations"], self.recommender.parsed["recommendations"])
                raise error
            return save_message(session_id, turn_id, role, text, meta)

        self.store.append_message = append_message
        with self.assertRaises(RuntimeError) as raised:
            self.run_turn()
        self.assertIs(raised.exception, error)
        self.assertEqual(attempts, ["user", "assistant"])
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "search", "generate", "save_assistant"])
        self.assertEqual([message[2] for message in self.store.messages], ["user"])
        self.assertIs(self.store.payload, self.extractor.payload)
        # FakeStore.mark_used raises AssertionError on any access, so propagation
        # of this exact error also verifies that usage feedback was not called.

    def test_storage_history_snapshot_is_not_recommendation_context(self):
        sentinel = "HISTORY_SENTINEL_DO_NOT_LEAK"
        self.store.write_result["changes"] = [{
            "memory_id": 7, "op": "reinforce",
            "before": {"value": sentinel, "confidence": 0.5},
            "after": {"value": sentinel, "confidence": 0.7},
        }]
        before = deepcopy(self.store.write_result)
        result = self.run_turn()
        self.assertNotIn(sentinel, self.recommender.system_prompt)
        self.assertNotIn(sentinel, self.recommender.user_prompt)
        data = json.loads(self.recommender.user_prompt)
        self.assertEqual(data["memories"], [])
        self.assertNotIn("memory_write_result", data)
        self.assertNotIn("changes", data)
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "search", "generate", "save_assistant"])
        # The Fake's exact keyword-only generate signature accepts only the two
        # prompt strings; forbidden store reads raise AssertionError immediately.
        self.assertIs(result["memory_write_result"], self.store.write_result)
        self.assertEqual(result["memory_write_result"], before)
        self.assertEqual(result["memory_write_result"]["changes"][0]["before"]["value"], sentinel)

if __name__ == "__main__":
    unittest.main()
