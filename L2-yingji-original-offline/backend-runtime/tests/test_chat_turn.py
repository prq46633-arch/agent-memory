"""Three-strategy internal turn tests using recording Fakes, without database or LLM."""

from copy import deepcopy
import json
import unittest

from strategy_recommendation.adapters.storage import StorageAdapter
from strategy_recommendation.chat_turn import ChatTurnError, DependencyFailure, chat_turn
from strategy_recommendation.contracts import Strategy
from storage_memory.store import MemoryStoreError
from sqlite3 import IntegrityError, OperationalError, ProgrammingError
from unittest.mock import patch


class FakeStore:
    def __init__(self, calls):
        self.calls = calls
        self.user_duplicate = False
        self.assistant_duplicate = False
        self.write_result = {"duplicate": False, "changes": [{"op": "add", "memory_id": 7}]}
        self.payload = None
        self.messages = []

    def append_message(self, user_id, session_id, turn_id, role, text, meta=None):
        self.calls.append("save_" + role)
        self.messages.append((user_id, session_id, turn_id, role, text, meta))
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


class FakeAllStore(FakeStore):
    def __init__(self, calls, memories):
        super().__init__(calls)
        self.memories = memories

    def get_all_memories(self, user_id, session_id):
        self.calls.append("get_all")
        self.retrieval_args = (user_id, session_id)
        return self.memories

    def mark_used(self, user_id, memory_ids):
        self.calls.append("mark_used")
        self.usage_args = (user_id, memory_ids)
        return None


class FakeSelectiveStore(FakeAllStore):
    get_all_memories = FakeStore._forbidden

    def get_relevant_memories(self, user_id, session_id, current_request=None, k=None):
        self.calls.append("get_relevant")
        self.retrieval_args = (user_id, session_id, current_request, k)
        # This ordering and score are fixtures, never a retrieval algorithm.
        return self.memories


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
        self.assertEqual(self.store.messages[0], (7, 3, 1, "user", self.extractor.message, None))
        message = self.store.messages[1]
        self.assertEqual(message[:5], (7, 3, 1, "assistant", result["reply"]))
        self.assertEqual(message[5], {"snapshot_version": 1, "strategy": "no", "recommendations": [
            {"movie_id": 42, "title": "合成喜剧", "year": 2001, "genres": ["Comedy"],
             "reason": result["recommendations"][0]["reason"], "used_memory_ids": []}]})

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

    def test_invalid_strategies_rejected_before_writes(self):
        for strategy in ("SELECTIVE", "invalid", "NO", None, [], True):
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
                result = self.run_turn()
                self.assert_failure(result, "extraction", "invalid_extraction_status")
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
            result = self.run_turn()
            self.assert_failure(result, "extraction", "invalid_current_request")
            self.assertEqual(self.calls, ["save_user", "extract"])

    def test_invalid_recommendation_stops_without_assistant_save(self):
        for parsed in (None, "not parsed JSON", {}, {"recommendations": [{"movie_id": 999, "reason": "虚构", "used_memory_ids": []}]}):
            self.calls.clear()
            self.recommender.parsed = parsed
            result = self.run_turn()
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["recommendation_status"], "failed")
            self.assertEqual(result["failed_steps"][0]["step"], "recommendation_validate")
            self.assertEqual(self.calls, ["save_user", "extract", "apply", "search", "generate"])

    def test_no_memory_reference_rejected(self):
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [7]
        result = self.run_turn()
        self.assert_failure(result, "recommendation_validate", "no_memory_violation")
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

    def test_dependency_exception_returns_failure_once_without_retry(self):
        error = DependencyFailure("test dependency failure")
        def fail(*, system_prompt, user_prompt):
            self.calls.append("generate")
            raise error
        self.recommender.generate = fail
        result = self.run_turn()
        self.assert_failure(result, "recommendation_generate")
        self.assertEqual(self.calls.count("generate"), 1)
        self.assertNotIn("save_assistant", self.calls)

    def test_duplicate_assistant_is_not_reported_as_fresh_success(self):
        self.store.assistant_duplicate = True
        with self.assertRaises(ChatTurnError) as raised:
            self.run_turn()
        self.assertEqual(raised.exception.code, "duplicate_assistant_message")


    def test_assistant_save_failure_returns_partial_once_without_usage_feedback(self):
        error = OperationalError("assistant persistence failure")
        save_message = self.store.append_message
        attempts = []

        def append_message(user_id, session_id, turn_id, role, text, meta=None):
            attempts.append(role)
            if role == "assistant":
                self.calls.append("save_assistant")
                self.assertEqual(meta, {"snapshot_version": 1, "strategy": "no", "recommendations": [
                    {"movie_id": 42, "title": "合成喜剧", "year": 2001, "genres": ["Comedy"],
                     "reason": self.recommender.parsed["recommendations"][0]["reason"], "used_memory_ids": []}]})
                raise error
            return save_message(user_id, session_id, turn_id, role, text, meta)

        self.store.append_message = append_message
        result = self.run_turn()
        self.assert_failure(result, "assistant_message_save", status="partial_success")
        self.assertEqual(result["recommendation_status"], "generated")
        self.assertEqual(result["recommendations"], self.recommender.parsed["recommendations"])
        self.assertIn("合成喜剧", result["reply"])
        self.assertFalse(result["assistant_message_saved"])
        self.assertEqual(result["write_status"]["assistant_message"], "unknown")
        self.assertEqual(attempts, ["user", "assistant"])
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "search", "generate", "save_assistant"])
        self.assertEqual([message[3] for message in self.store.messages], ["user"])
        self.assertIs(self.store.payload, self.extractor.payload)
        # FakeStore.mark_used raises AssertionError on access; it is never caught.
        self.assertEqual(result["usage_feedback_status"], "skipped")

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

    def assert_failure(self, result, step, code="dependency_error", status="failed"):
        self.assertEqual(result["status"], status)
        self.assertEqual(result["failed_steps"], [{"step": step, "code": code}])
        self.assertEqual(result["assistant_message_saved"], step == "memory_usage")
        self.assertEqual(result["usage_feedback_status"], "unknown" if step == "memory_usage" else "skipped")
        self.assertEqual(result["write_status"]["memory_usage"], "unknown" if step == "memory_usage" else "not_attempted")
        self.assertNotIn("SECRET_API_KEY", json.dumps(result["failed_steps"]))

    def install_failure(self, target, name, label, error):
        def fail(*args, **kwargs):
            self.calls.append(label)
            raise error
        setattr(target, name, fail)

    def test_user_save_failure_marks_write_unknown_and_stops(self):
        self.install_failure(self.store, "append_message", "save_user", OperationalError("SECRET_API_KEY"))
        result = self.run_turn()
        self.assert_failure(result, "user_message_save")
        self.assertFalse(result["user_message_saved"])
        self.assertEqual(result["write_status"], {"user_message": "unknown", "candidates": "not_attempted", "assistant_message": "not_attempted", "memory_usage": "not_attempted"})
        self.assertIsNone(result["memory_write_result"])
        self.assertEqual(result["recommendation_status"], "not_started")
        self.assertEqual(self.calls, ["save_user"])

    def test_extractor_exception_preserves_user_confirmation(self):
        self.install_failure(self.extractor, "extract", "extract", DependencyFailure("SECRET_API_KEY"))
        result = self.run_turn()
        self.assert_failure(result, "extraction")
        self.assertTrue(result["user_message_saved"])
        self.assertEqual(result["write_status"]["user_message"], "confirmed")
        self.assertEqual(result["write_status"]["candidates"], "not_attempted")
        self.assertIsNone(result["reply"])
        self.assertEqual(self.calls, ["save_user", "extract"])

    def test_candidate_write_exception_is_unknown_not_empty_success(self):
        self.install_failure(self.store, "apply_candidates", "apply", MemoryStoreError("invalid_value", "SECRET_API_KEY"))
        result = self.run_turn()
        self.assert_failure(result, "apply_candidates", "invalid_value")
        self.assertTrue(result["user_message_saved"])
        self.assertIsNone(result["memory_write_result"])
        self.assertEqual(result["write_status"]["candidates"], "unknown")
        self.assertEqual(self.calls, ["save_user", "extract", "apply"])

    def test_movie_query_exception_preserves_confirmed_candidate_write(self):
        self.install_failure(self.movies, "search_movies", "search", DependencyFailure("SECRET_API_KEY"))
        result = self.run_turn()
        self.assert_failure(result, "movie_query")
        self.assertIs(result["memory_write_result"], self.store.write_result)
        self.assertEqual(result["write_status"]["candidates"], "confirmed")
        self.assertEqual(result["recommendation_status"], "not_started")
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "search"])

    def test_filter_error_is_distinct_from_empty_candidates(self):
        self.extractor.payload["current_request"]["exclude_genres"] = ["comedy|romance"]
        result = self.run_turn()
        self.assert_failure(result, "candidate_filter")
        self.assertIsNone(result["reply"])
        self.assertNotIn("generate", self.calls)
        self.assertNotIn("save_assistant", self.calls)

    def test_prompt_serialization_error_is_not_generation_success(self):
        self.extractor.payload["current_request"]["extension"] = {"opaque": object()}
        result = self.run_turn()
        self.assert_failure(result, "prompt_build")
        self.assertEqual(result["recommendation_status"], "failed")
        self.assertNotIn("generate", self.calls)
        self.assertNotIn("save_assistant", self.calls)

    def test_empty_candidates_assistant_failure_keeps_deterministic_reply(self):
        self.movies.candidates = []
        save = self.store.append_message
        def append(user_id, session_id, turn_id, role, text, meta=None):
            if role == "assistant":
                self.calls.append("save_assistant")
                raise OperationalError("SECRET_API_KEY")
            return save(user_id, session_id, turn_id, role, text, meta)
        self.store.append_message = append
        result = self.run_turn()
        self.assert_failure(result, "assistant_message_save", status="partial_success")
        self.assertEqual(result["recommendations"], [])
        self.assertIn("没有符合", result["reply"])
        self.assertEqual(result["recommendation_status"], "generated")
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "search", "save_assistant"])

    def test_failure_after_actual_message_write_does_not_claim_rollback(self):
        save = self.store.append_message
        def append(*args, **kwargs):
            save(*args, **kwargs)
            raise OperationalError("SECRET_API_KEY after commit")
        self.store.append_message = append
        result = self.run_turn()
        self.assert_failure(result, "user_message_save")
        self.assertEqual(len(self.store.messages), 1)
        self.assertFalse(result["user_message_saved"])
        self.assertEqual(result["write_status"]["user_message"], "unknown")
        self.assertEqual(self.calls, ["save_user"])

    def test_failure_after_candidate_write_does_not_claim_rollback(self):
        apply = self.store.apply_candidates
        def write(*args, **kwargs):
            apply(*args, **kwargs)
            raise OperationalError("SECRET_API_KEY after commit")
        self.store.apply_candidates = write
        result = self.run_turn()
        self.assert_failure(result, "apply_candidates")
        self.assertIs(self.store.payload, self.extractor.payload)
        self.assertEqual(result["write_status"]["candidates"], "unknown")
        self.assertIsNone(result["memory_write_result"])
        self.assertEqual(self.calls.count("apply"), 1)

    def test_control_and_assertion_errors_are_not_swallowed(self):
        for error in (KeyboardInterrupt(), SystemExit(2), AssertionError("forbidden history")):
            with self.subTest(error=type(error).__name__):
                self.calls.clear()
                self.install_failure(self.extractor, "extract", "extract", error)
                with self.assertRaises(type(error)):
                    self.run_turn()
                self.assertEqual(self.calls, ["save_user", "extract"])

    def test_unknown_provider_code_cannot_leak_into_failed_steps(self):
        self.install_failure(self.store, "apply_candidates", "apply", MemoryStoreError("SECRET_API_KEY", "private prompt"))
        result = self.run_turn()
        self.assert_failure(result, "apply_candidates")
        self.assertNotIn("private prompt", json.dumps(result))

    def test_memory_selection_programming_error_propagates_and_stops_query(self):
        error = ValueError("internal selection bug")
        with patch("strategy_recommendation.chat_turn.select_no_memories", side_effect=error):
            with self.assertRaises(ValueError) as raised:
                self.run_turn()
        self.assertIs(raised.exception, error)
        self.assertIs(self.store.payload, self.extractor.payload)
        self.assertNotIn("search", self.calls)

    def test_malformed_storage_ack_is_unknown_not_confirmed(self):
        for response in (None, {}, {"duplicate": False}, {"duplicate": "false", "message": {}}):
            with self.subTest(response=response):
                self.calls.clear()
                self.store.append_message = lambda *args, **kwargs: response
                result = self.run_turn()
                self.assert_failure(result, "user_message_save", "invalid_storage_result")
                self.assertEqual(result["write_status"]["user_message"], "unknown")
                self.assertFalse(result["user_message_saved"])
                self.assertEqual(self.calls, [])

    def test_success_confirms_all_writes(self):
        result = self.run_turn()
        self.assertEqual(result["write_status"], {"user_message": "confirmed", "candidates": "confirmed", "assistant_message": "confirmed", "memory_usage": "not_attempted"})
        self.assertEqual(result["failed_steps"], [])

    def test_internal_message_ack_type_error_propagates(self):
        error = TypeError("internal acknowledgement bug")
        with patch("strategy_recommendation.chat_turn._message_ack", side_effect=error):
            with self.assertRaises(TypeError) as raised:
                self.run_turn()
        self.assertIs(raised.exception, error)
        self.assertEqual(self.calls, ["save_user"])

    def test_selection_not_implemented_propagates(self):
        error = NotImplementedError("selection implementation missing")
        with patch("strategy_recommendation.chat_turn.select_no_memories", side_effect=error):
            with self.assertRaises(NotImplementedError) as raised:
                self.run_turn()
        self.assertIs(raised.exception, error)
        self.assertEqual(self.calls, ["save_user", "extract", "apply"])

    def test_extractor_not_implemented_propagates(self):
        error = NotImplementedError("extractor implementation missing")
        self.install_failure(self.extractor, "extract", "extract", error)
        with self.assertRaises(NotImplementedError) as raised:
            self.run_turn()
        self.assertIs(raised.exception, error)
        self.assertEqual(self.calls, ["save_user", "extract"])

    def test_unclassified_errors_propagate_at_external_calls(self):
        for target_name, method, label, prefix in (
            ("store", "append_message", "save_user", []),
            ("store", "apply_candidates", "apply", ["save_user", "extract"]),
            ("extractor", "extract", "extract", ["save_user"]),
            ("movies", "search_movies", "search", ["save_user", "extract", "apply"]),
            ("recommender", "generate", "generate", ["save_user", "extract", "apply", "search"]),
        ):
            for error_type in (RuntimeError, TypeError, ValueError, NotImplementedError,
                               RecursionError, AssertionError, KeyError, AttributeError):
                with self.subTest(target=target_name, error=error_type.__name__):
                    self.setUp()
                    error = error_type("unclassified failure")
                    self.install_failure(getattr(self, target_name), method, label, error)
                    with self.assertRaises(error_type) as raised:
                        self.run_turn()
                    self.assertIs(raised.exception, error)
                    self.assertEqual(self.calls, prefix + [label])

    def test_sqlite_programming_error_propagates_but_constraint_failure_is_safe(self):
        error = ProgrammingError("connection used incorrectly")
        self.install_failure(self.store, "append_message", "save_user", error)
        with self.assertRaises(ProgrammingError) as raised:
            self.run_turn()
        self.assertIs(raised.exception, error)
        self.assertEqual(self.calls, ["save_user"])
        self.setUp()
        self.install_failure(self.store, "append_message", "save_user", IntegrityError("SECRET_API_KEY"))
        result = self.run_turn()
        self.assert_failure(result, "user_message_save")
        self.assertEqual(result["write_status"]["user_message"], "unknown")
        self.assertEqual(self.calls, ["save_user"])

    def test_public_validation_boundaries_do_not_catch_unrelated_programming_errors(self):
        for function in ("filter_movie_candidates", "build_recommendation_prompt", "validate_recommendations"):
            for error_type in (NotImplementedError, RecursionError, AssertionError, KeyError):
                with self.subTest(function=function, error=error_type.__name__):
                    self.setUp()
                    error = error_type("implementation bug")
                    with patch("strategy_recommendation.chat_turn." + function, side_effect=error):
                        with self.assertRaises(error_type) as raised:
                            self.run_turn()
                    self.assertIs(raised.exception, error)
                    self.assertNotIn("save_assistant", self.calls)

    def test_reply_formatting_type_error_propagates(self):
        class BrokenTitle(str):
            def __format__(self, spec):
                raise TypeError("reply formatting bug")
        self.movies.candidates[0]["title"] = BrokenTitle("synthetic title")
        with self.assertRaisesRegex(TypeError, "reply formatting bug"):
            self.run_turn()
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "search", "generate"])

    def use_all_store(self, ids=(9,)):
        records = [{
            "memory_id": mid, "user_id": 7, "about": "self",
            "layer": ("long", "short", "event")[index % 3], "type": "genre",
            "value": "comedy", "movie_title": None, "movie_id": None,
            "movie_year": None, "seen": ("yes", "no", "unknown")[index % 3],
            "sentiment": "like" if index % 2 else "dislike", "confidence": 0.8,
            "status": "active", "source_text": "PRIVATE_SOURCE_SENTINEL",
            "session_id": 3, "created_at": "2026-10-22T08:00:00Z",
            "updated_at": "2026-10-22T08:00:00Z", "last_used_at": None,
            "extension": {"private": "PRIVATE_EXTENSION_SENTINEL"},
        } for index, mid in enumerate(ids)]
        self.store = FakeAllStore(self.calls, records)
        self.storage = StorageAdapter(self.store)
        return records

    def test_all_success_reads_once_after_apply_and_passes_memory_to_prompt(self):
        self.use_all_store()
        result = self.run_turn(strategy=Strategy.ALL)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["strategy"], "all")
        self.assertEqual(self.store.retrieval_args, (7, 3))
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "get_all", "search", "generate", "save_assistant"])
        data = json.loads(self.recommender.user_prompt)
        self.assertEqual(data["strategy"], "all")
        self.assertEqual(data["current_request"], self.extractor.payload["current_request"])
        self.assertEqual(data["memories"][0]["memory_id"], 9)
        self.assertEqual(data["memories"][0]["value"], "comedy")
        self.assertNotIn("PRIVATE_SOURCE_SENTINEL", self.recommender.user_prompt)
        self.assertEqual(self.store.messages[-1][5], {"snapshot_version": 1, "strategy": "all", "recommendations": [
            {"movie_id": 42, "title": "合成喜剧", "year": 2001, "genres": ["Comedy"],
             "reason": result["recommendations"][0]["reason"], "used_memory_ids": []}]})
        self.assertEqual(result["usage_feedback_status"], "skipped")

    def test_all_allows_selected_reference_and_passes_same_original_list_to_both_functions(self):
        from strategy_recommendation.prompt import build_recommendation_prompt
        from strategy_recommendation.validation import validate_recommendations
        records = self.use_all_store()
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        with patch("strategy_recommendation.chat_turn.build_recommendation_prompt", wraps=build_recommendation_prompt) as build:
            with patch("strategy_recommendation.chat_turn.validate_recommendations", wraps=validate_recommendations) as validate:
                result = self.run_turn(strategy="all")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["recommendations"][0]["used_memory_ids"], [9])
        self.assertIs(build.call_args.args[3], records)
        self.assertIs(validate.call_args.kwargs["memories"], records)
        self.assertEqual(result["usage_feedback_status"], "confirmed")
        self.assertEqual(self.store.usage_args, (7, [9]))

    def test_all_rejects_unselected_reference_even_if_in_write_result(self):
        self.use_all_store()
        # apply_candidates reports memory 7; only retrieval's memory 9 was sent.
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [7]
        result = self.run_turn(strategy="all")
        self.assert_failure(result, "recommendation_validate", "memory_not_provided")
        self.assertEqual(result["recommendation_status"], "failed")
        self.assertNotIn("save_assistant", self.calls)

    def test_all_empty_memories_can_recommend_without_references(self):
        self.use_all_store(ids=())
        result = self.run_turn(strategy="all")
        self.assertEqual(result["status"], "success")
        self.assertEqual(json.loads(self.recommender.user_prompt)["memories"], [])
        self.assertEqual(result["recommendations"][0]["used_memory_ids"], [])
        self.assertEqual(self.calls.count("get_all"), 1)

    def test_all_preserves_more_than_ten_memories_duplicates_order_and_original_objects(self):
        records = self.use_all_store(ids=tuple(range(16, 0, -1)))
        records.append(records[0])
        before = deepcopy(records)
        self.run_turn(strategy="all")
        projected = json.loads(self.recommender.user_prompt)["memories"]
        self.assertEqual(len(projected), 17)
        self.assertEqual([m["memory_id"] for m in projected], [m["memory_id"] for m in records])
        for record, output in zip(records, projected):
            for field in ("layer", "sentiment", "seen"):
                self.assertEqual(output[field], record[field])
            self.assertNotIn("extension", output)
        self.assertEqual(records, before)
        self.assertIs(self.store.memories, records)
        self.assertIs(records[0], records[-1])

    def test_all_retrieval_known_failure_preserves_write_states_without_retry(self):
        for error, code in ((MemoryStoreError("session_not_found", "SECRET_API_KEY"), "session_not_found"),
                            (OperationalError("SECRET_API_KEY"), "dependency_error")):
            with self.subTest(error=type(error).__name__):
                self.setUp()
                self.use_all_store()
                self.install_failure(self.store, "get_all_memories", "get_all", error)
                result = self.run_turn(strategy="all")
                self.assert_failure(result, "memory_selection", code)
                self.assertEqual(result["strategy"], "all")
                self.assertEqual(result["recommendation_status"], "not_started")
                self.assertTrue(result["user_message_saved"])
                self.assertEqual(result["write_status"], {"user_message": "confirmed", "candidates": "confirmed", "assistant_message": "not_attempted", "memory_usage": "not_attempted"})
                self.assertIs(result["memory_write_result"], self.store.write_result)
                self.assertEqual(self.calls, ["save_user", "extract", "apply", "get_all"])

    def test_all_assistant_save_failure_keeps_validated_recommendation(self):
        self.use_all_store()
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        save = self.store.append_message
        def append(user_id, session_id, turn_id, role, text, meta=None):
            if role == "assistant":
                self.calls.append("save_assistant")
                raise OperationalError("SECRET_API_KEY")
            return save(user_id, session_id, turn_id, role, text, meta)
        self.store.append_message = append
        result = self.run_turn(strategy="all")
        self.assert_failure(result, "assistant_message_save", status="partial_success")
        self.assertEqual(result["recommendation_status"], "generated")
        self.assertEqual(result["recommendations"][0]["used_memory_ids"], [9])
        self.assertIn("合成喜剧", result["reply"])
        self.assertEqual(result["write_status"], {"user_message": "confirmed", "candidates": "confirmed", "assistant_message": "unknown", "memory_usage": "not_attempted"})
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "get_all", "search", "generate", "save_assistant"])

    def test_all_retrieval_programming_errors_propagate(self):
        for error_type in (TypeError, RuntimeError, NotImplementedError, RecursionError, ProgrammingError, AssertionError):
            with self.subTest(error=error_type.__name__):
                self.setUp()
                self.use_all_store()
                error = error_type("internal retrieval error")
                self.install_failure(self.store, "get_all_memories", "get_all", error)
                with self.assertRaises(error_type) as raised:
                    self.run_turn(strategy="all")
                self.assertIs(raised.exception, error)
                self.assertEqual(self.calls, ["save_user", "extract", "apply", "get_all"])

    def test_switching_all_then_no_does_not_reuse_previous_memory_context(self):
        self.use_all_store()
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        first = self.run_turn(strategy="all")
        self.assertEqual(first["status"], "success")
        self.assertEqual(first["usage_feedback_status"], "confirmed")
        self.assertEqual(self.store.usage_args, (7, [9]))
        self.calls.clear()
        self.store.get_all_memories = self.store._forbidden
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = []
        result = self.run_turn(strategy="no", turn_id=2)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["strategy"], "no")
        self.assertEqual(json.loads(self.recommender.user_prompt)["memories"], [])
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "search", "generate", "save_assistant"])

    def test_user_ownership_rejection_stops_no_and_all_before_extraction(self):
        for strategy in ("no", "all"):
            with self.subTest(strategy=strategy):
                self.setUp()
                attempts = []
                def reject(user_id, session_id, turn_id, role, text, meta=None):
                    attempts.append((user_id, session_id, turn_id, role))
                    self.calls.append("save_user")
                    raise MemoryStoreError("session_not_found", "private ownership detail")
                self.store.append_message = reject
                result = self.run_turn(strategy=strategy, user_id=8)
                self.assert_failure(result, "user_message_save", "session_not_found")
                self.assertEqual(attempts, [(8, 3, 1, "user")])
                self.assertEqual(self.calls, ["save_user"])
                self.assertEqual(result["write_status"], {"user_message": "unknown", "candidates": "not_attempted", "assistant_message": "not_attempted", "memory_usage": "not_attempted"})
                self.assertEqual(result["recommendation_status"], "not_started")
                self.assertIsNone(result["memory_write_result"])
                self.assertNotIn("private ownership detail", json.dumps(result))

    def test_all_usage_none_return_confirms_feedback_with_actual_user_id(self):
        records = self.use_all_store()
        records[0]["user_id"] = 8
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        result = self.run_turn(strategy="all", user_id=8)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["usage_feedback_status"], "confirmed")
        self.assertEqual(self.store.usage_args, (8, [9]))
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "get_all", "search", "generate", "save_assistant", "mark_used"])
        self.assertEqual(self.store.messages[-1][0], 8)
        self.assertTrue(result["assistant_message_saved"])
        self.assertEqual(result["recommendation_status"], "saved")
        self.assertEqual(result["write_status"], {"user_message": "confirmed", "candidates": "confirmed", "assistant_message": "confirmed", "memory_usage": "confirmed"})
        self.assertEqual(result["failed_steps"], [])

    def test_all_usage_deduplicates_validated_ids_in_first_reference_order(self):
        records = self.use_all_store(ids=(7, 9, 11, 15))
        before = deepcopy(records)
        self.extractor.payload["current_request"] = {}
        self.recommender.parsed = {"recommendations": [
            {"movie_id": 42, "reason": "本轮依据一", "used_memory_ids": [11, 7]},
            {"movie_id": 43, "reason": "本轮依据二", "used_memory_ids": [7, 9, 11]},
        ]}
        parsed_before = deepcopy(self.recommender.parsed)
        result = self.run_turn(strategy="all")
        self.assertEqual(result["usage_feedback_status"], "confirmed")
        self.assertEqual(self.store.usage_args, (7, [11, 7, 9]))
        self.assertNotIn(15, self.store.usage_args[1])
        self.assertEqual(self.calls.count("mark_used"), 1)
        self.assertEqual(records, before)
        self.assertEqual(self.recommender.parsed, parsed_before)

    def test_usage_follows_real_assistant_acknowledgement(self):
        from strategy_recommendation.chat_turn import _message_ack
        self.use_all_store()
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        acknowledged = []
        def ack(value):
            valid = _message_ack(value)
            if self.calls[-1] == "save_assistant":
                self.assertTrue(valid)
                self.assertIs(value["duplicate"], False)
                acknowledged.append(True)
            return valid
        mark = self.store.mark_used
        def usage(user_id, ids):
            self.assertEqual(acknowledged, [True])
            return mark(user_id, ids)
        self.store.mark_used = usage
        with patch("strategy_recommendation.chat_turn._message_ack", side_effect=ack):
            result = self.run_turn(strategy="all")
        self.assertEqual(result["usage_feedback_status"], "confirmed")
        self.assertEqual(self.calls[-2:], ["save_assistant", "mark_used"])

    def test_usage_consumes_validator_output_not_mutated_raw_llm_object(self):
        from strategy_recommendation.validation import validate_recommendations
        self.use_all_store()
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        def validate(*args, **kwargs):
            output = validate_recommendations(*args, **kwargs)
            # Simulate the independent raw object changing after validation.
            self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [999]
            return output
        with patch("strategy_recommendation.chat_turn.validate_recommendations", side_effect=validate):
            result = self.run_turn(strategy="all")
        self.assertEqual(result["usage_feedback_status"], "confirmed")
        self.assertEqual(result["recommendations"][0]["used_memory_ids"], [9])
        self.assertEqual(self.store.usage_args, (7, [9]))

    def test_all_usage_skip_conditions_remain_skipped(self):
        for scenario in ("no_selection", "no_references", "empty_recommendations", "empty_candidates", "invalid_reference", "assistant_unknown", "query_failure"):
            with self.subTest(scenario=scenario):
                self.setUp()
                self.use_all_store(ids=() if scenario == "no_selection" else (9,))
                if scenario == "empty_recommendations":
                    self.recommender.parsed = {"recommendations": []}
                elif scenario == "empty_candidates":
                    self.movies.candidates = []
                elif scenario == "invalid_reference":
                    self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [999]
                elif scenario == "assistant_unknown":
                    self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
                    save = self.store.append_message
                    def append(user_id, session_id, turn_id, role, text, meta=None):
                        if role == "assistant":
                            self.calls.append("save_assistant")
                            return {"duplicate": False}  # No reliable message ack.
                        return save(user_id, session_id, turn_id, role, text, meta)
                    self.store.append_message = append
                elif scenario == "query_failure":
                    self.install_failure(self.movies, "search_movies", "search", DependencyFailure("unavailable"))
                result = self.run_turn(strategy="all")
                self.assertEqual(result["usage_feedback_status"], "skipped")
                self.assertEqual(result["write_status"]["memory_usage"], "not_attempted")
                self.assertNotIn("mark_used", self.calls)
                if scenario == "assistant_unknown":
                    self.assertEqual(result["status"], "partial_success")
                    self.assertEqual(result["write_status"]["assistant_message"], "unknown")

    def assert_feedback_unknown(self, result, code="dependency_error"):
        self.assert_failure(result, "memory_usage", code, status="partial_success")
        self.assertEqual(result["recommendation_status"], "saved")
        self.assertTrue(result["user_message_saved"])
        self.assertTrue(result["assistant_message_saved"])
        self.assertEqual(result["write_status"], {"user_message": "confirmed", "candidates": "confirmed", "assistant_message": "confirmed", "memory_usage": "unknown"})
        self.assertEqual(result["recommendations"], self.recommender.parsed["recommendations"])
        self.assertEqual(result["reply"], self.store.messages[-1][4])
        self.assertIs(result["memory_write_result"], self.store.write_result)
        self.assertEqual(self.calls.count("mark_used"), 1)
        self.assertEqual(self.calls[-2:], ["save_assistant", "mark_used"])

    def test_feedback_known_errors_return_partial_without_retry(self):
        for error, code in ((MemoryStoreError("memory_not_found", "SECRET_API_KEY"), "memory_not_found"),
                            (OperationalError("SECRET_API_KEY"), "dependency_error"),
                            (IntegrityError("SECRET_API_KEY"), "dependency_error")):
            with self.subTest(error=type(error).__name__):
                self.setUp()
                self.use_all_store()
                self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
                self.install_failure(self.store, "mark_used", "mark_used", error)
                result = self.run_turn(strategy="all")
                self.assert_feedback_unknown(result, code)

    def test_non_none_feedback_result_is_not_reported_as_confirmed(self):
        class NoTruthiness:
            def __bool__(self):
                raise AssertionError("Return value must not be truth-tested")
        for value in (False, True, {}, 0, [], "SECRET_API_KEY", NoTruthiness()):
            with self.subTest(value_type=type(value).__name__):
                self.setUp()
                self.use_all_store()
                self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
                def mark(user_id, ids):
                    self.calls.append("mark_used")
                    return value
                self.store.mark_used = mark
                result = self.run_turn(strategy="all")
                self.assert_feedback_unknown(result, "invalid_usage_feedback_result")

    def test_all_then_no_then_all_does_not_reuse_previous_feedback_ids(self):
        self.use_all_store(ids=(9, 11))
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        first = self.run_turn(strategy="all")
        self.assertEqual(first["usage_feedback_status"], "confirmed")
        self.assertEqual(self.store.usage_args, (7, [9]))
        self.calls.clear()
        mark = self.store.mark_used
        self.store.mark_used = self.store._forbidden
        self.store.get_all_memories = self.store._forbidden
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = []
        second = self.run_turn(strategy="no", turn_id=2)
        self.assertEqual(second["usage_feedback_status"], "skipped")
        self.assertEqual(second["write_status"]["memory_usage"], "not_attempted")
        self.assertEqual(json.loads(self.recommender.user_prompt)["memories"], [])
        self.assertNotIn("mark_used", self.calls)
        self.store.mark_used = mark
        self.store.get_all_memories = lambda user_id, session_id: self.store.memories
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [11]
        third = self.run_turn(strategy="all", turn_id=3)
        self.assertEqual(third["usage_feedback_status"], "confirmed")
        self.assertEqual(third["write_status"]["memory_usage"], "confirmed")
        self.assertEqual(self.store.usage_args, (7, [11]))

    def test_feedback_programming_and_control_errors_still_propagate(self):
        for error in (TypeError("bug"), ValueError("bug"), RuntimeError("bug"),
                      NotImplementedError("bug"), RecursionError("bug"), ProgrammingError("bug"),
                      AssertionError("bug"), KeyboardInterrupt(), SystemExit(2)):
            with self.subTest(error=type(error).__name__):
                self.setUp()
                self.use_all_store()
                self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
                self.install_failure(self.store, "mark_used", "mark_used", error)
                with self.assertRaises(type(error)) as raised:
                    self.run_turn(strategy="all")
                self.assertIs(raised.exception, error)
                self.assertEqual(self.calls.count("mark_used"), 1)
                self.assertEqual(self.calls[-2:], ["save_assistant", "mark_used"])

    def test_feedback_exception_after_write_is_unknown_not_rolled_back(self):
        self.use_all_store()
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        mark = self.store.mark_used
        def write_then_fail(user_id, ids):
            mark(user_id, ids)
            raise OperationalError("SECRET_API_KEY after write")
        self.store.mark_used = write_then_fail
        result = self.run_turn(strategy="all")
        self.assert_feedback_unknown(result)
        self.assertEqual(self.store.usage_args, (7, [9]))

    def test_feedback_unknown_external_code_is_not_leaked(self):
        self.use_all_store()
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        self.install_failure(self.store, "mark_used", "mark_used",
                             MemoryStoreError("SECRET_API_KEY", "PRIVATE_PROMPT_SENTINEL"))
        result = self.run_turn(strategy="all")
        self.assert_feedback_unknown(result)
        self.assertNotIn("SECRET_API_KEY", json.dumps(result))
        self.assertNotIn("PRIVATE_PROMPT_SENTINEL", json.dumps(result))

    def test_failed_feedback_then_no_then_all_uses_fresh_states(self):
        self.use_all_store(ids=(9, 11))
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        mark = self.store.mark_used
        self.install_failure(self.store, "mark_used", "mark_used", OperationalError("unavailable"))
        first = self.run_turn(strategy="all")
        self.assert_feedback_unknown(first)
        self.calls.clear()
        self.store.mark_used = self.store._forbidden
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = []
        second = self.run_turn(strategy="no", turn_id=2)
        self.assertEqual(second["status"], "success")
        self.assertEqual(second["usage_feedback_status"], "skipped")
        self.assertEqual(second["write_status"]["memory_usage"], "not_attempted")
        self.assertNotIn("mark_used", self.calls)
        self.assertEqual(second["failed_steps"], [])
        self.store.mark_used = mark
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [11]
        third = self.run_turn(strategy="all", turn_id=3)
        self.assertEqual(third["status"], "success")
        self.assertEqual(third["usage_feedback_status"], "confirmed")
        self.assertEqual(third["write_status"]["memory_usage"], "confirmed")
        self.assertEqual(third["failed_steps"], [])
        self.assertEqual(self.store.usage_args, (7, [11]))
        # Returning a later success must not rewrite the earlier failure result.
        self.assertEqual(first["status"], "partial_success")
        self.assertEqual(first["write_status"]["memory_usage"], "unknown")

    def use_selective_store(self, ids=(9, 11)):
        records = self.use_all_store(ids=ids)
        for index, record in enumerate(records):
            record["score"] = 0.1 if index % 2 == 0 else 0.9
            record["match_reason"] = "预设相关结果 " + str(record["memory_id"])
        self.store = FakeSelectiveStore(self.calls, records)
        self.storage = StorageAdapter(self.store)
        return records

    def test_selective_default_k_parameters_order_and_same_selected_list(self):
        from strategy_recommendation.prompt import build_recommendation_prompt
        from strategy_recommendation.validation import validate_recommendations
        records = self.use_selective_store()
        before = deepcopy((records, self.extractor.payload))
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [11]
        with patch("strategy_recommendation.chat_turn.build_recommendation_prompt", wraps=build_recommendation_prompt) as build:
            with patch("strategy_recommendation.chat_turn.validate_recommendations", wraps=validate_recommendations) as validate:
                result = self.run_turn(strategy=Strategy.SELECTIVE)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["strategy"], "selective")
        self.assertEqual(self.store.retrieval_args, (7, 3, self.extractor.payload["current_request"], 10))
        self.assertIs(build.call_args.args[3], records)
        self.assertIs(validate.call_args.kwargs["memories"], records)
        data = json.loads(self.recommender.user_prompt)
        self.assertEqual([m["memory_id"] for m in data["memories"]], [9, 11])
        self.assertEqual([m["score"] for m in data["memories"]], [0.1, 0.9])
        self.assertEqual([m["match_reason"] for m in data["memories"]], [m["match_reason"] for m in records])
        self.assertEqual(data["current_request"], self.extractor.payload["current_request"])
        self.assertEqual((records, self.extractor.payload), before)
        self.assertEqual(self.store.usage_args, (7, [11]))
        self.assertEqual(result["usage_feedback_status"], "confirmed")
        self.assertEqual(self.store.messages[-1][5]["strategy"], "selective")
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "get_relevant", "search", "generate", "save_assistant", "mark_used"])

    def test_selective_custom_k_preserves_all_supplied_records_and_duplicates(self):
        records = self.use_selective_store(ids=tuple(range(16, 0, -1)))
        records.append(records[0])
        self.run_turn(strategy="selective", k=20)
        self.assertEqual(self.store.retrieval_args[-1], 20)
        selected = json.loads(self.recommender.user_prompt)["memories"]
        self.assertEqual(len(selected), 17)
        self.assertEqual([m["memory_id"] for m in selected], [m["memory_id"] for m in records])
        self.assertEqual([m["sentiment"] for m in selected], [m["sentiment"] for m in records])
        self.assertIs(records[0], records[-1])
        self.assertNotIn("mark_used", self.calls)

    def test_invalid_k_rejected_before_any_dependency_call(self):
        for strategy in ("no", "all", "selective"):
            for value in (0, -1, True, False, None, "10", 1.5, [], {}):
                with self.subTest(strategy=strategy, k=value):
                    with self.assertRaises(ChatTurnError) as raised:
                        self.run_turn(strategy=strategy, k=value)
                    self.assertEqual(raised.exception.code, "invalid_k")
                    self.assertEqual(self.calls, [])

    def test_selective_k_has_no_extra_upper_bound_and_accepts_one(self):
        for k in (1, 1000):
            self.setUp()
            self.use_selective_store(ids=(9,))
            self.assertEqual(self.run_turn(strategy="selective", k=k)["status"], "success")
            self.assertEqual(self.store.retrieval_args[-1], k)

    def test_selective_oversized_result_raises_strategy_contract_error(self):
        records = self.use_selective_store(ids=(9, 11))
        with self.assertRaisesRegex(ValueError, "contract violation: returned 2 memories for k=1"):
            self.run_turn(strategy="selective", k=1)
        self.assertEqual(len(records), 2)
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "get_relevant"])

    def test_selective_rejects_reference_outside_actual_selection(self):
        self.use_selective_store(ids=(9,))
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [7]
        result = self.run_turn(strategy="selective")
        self.assert_failure(result, "recommendation_validate", "memory_not_provided")
        self.assertEqual(result["recommendation_status"], "failed")
        self.assertEqual(self.calls, ["save_user", "extract", "apply", "get_relevant", "search", "generate"])

    def test_selective_skips_usage_when_empty_or_without_references(self):
        for case in ("empty_memories", "no_references", "empty_candidates", "empty_recommendations"):
            with self.subTest(case=case):
                self.setUp()
                self.use_selective_store(ids=() if case == "empty_memories" else (9,))
                if case == "empty_candidates": self.movies.candidates = []
                if case == "empty_recommendations": self.recommender.parsed = {"recommendations": []}
                result = self.run_turn(strategy="selective")
                self.assertEqual(result["status"], "success")
                self.assertEqual(result["usage_feedback_status"], "skipped")
                self.assertEqual(result["write_status"]["memory_usage"], "not_attempted")
                self.assertNotIn("mark_used", self.calls)

    def test_selective_actual_usage_is_deduplicated_and_user_specific(self):
        records = self.use_selective_store(ids=(9, 11, 15))
        for record in records: record["user_id"] = 8
        self.extractor.payload["current_request"] = {}
        self.recommender.parsed = {"recommendations": [
            {"movie_id": 42, "reason": "依据一", "used_memory_ids": [11, 9]},
            {"movie_id": 43, "reason": "依据二", "used_memory_ids": [9]},
        ]}
        result = self.run_turn(strategy="selective", user_id=8)
        self.assertEqual(self.store.usage_args, (8, [11, 9]))
        self.assertEqual(self.store.retrieval_args[:2], (8, 3))
        self.assertEqual(result["usage_feedback_status"], "confirmed")
        self.assertEqual(result["write_status"]["memory_usage"], "confirmed")
        self.assertEqual(self.calls[-2:], ["save_assistant", "mark_used"])

    def test_selective_feedback_failure_and_invalid_return_preserve_saved_reply(self):
        for case in ("business", "sqlite", "invalid_return"):
            with self.subTest(case=case):
                self.setUp()
                self.use_selective_store(ids=(9,))
                self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
                if case == "invalid_return":
                    def mark(user_id, ids):
                        self.calls.append("mark_used")
                        return False
                    self.store.mark_used = mark
                    code = "invalid_usage_feedback_result"
                else:
                    error = MemoryStoreError("memory_not_found", "SECRET_API_KEY") if case == "business" else OperationalError("SECRET_API_KEY")
                    self.install_failure(self.store, "mark_used", "mark_used", error)
                    code = "memory_not_found" if case == "business" else "dependency_error"
                result = self.run_turn(strategy="selective")
                self.assert_feedback_unknown(result, code)
                self.assertEqual(result["strategy"], "selective")

    def test_selective_retrieval_known_failures_preserve_confirmed_writes(self):
        for error, code in ((MemoryStoreError("session_not_found", "SECRET_API_KEY"), "session_not_found"),
                            (OperationalError("SECRET_API_KEY"), "dependency_error")):
            with self.subTest(error=type(error).__name__):
                self.setUp()
                self.use_selective_store()
                self.install_failure(self.store, "get_relevant_memories", "get_relevant", error)
                result = self.run_turn(strategy="selective")
                self.assert_failure(result, "memory_selection", code)
                self.assertEqual(result["recommendation_status"], "not_started")
                self.assertEqual(result["write_status"], {"user_message": "confirmed", "candidates": "confirmed", "assistant_message": "not_attempted", "memory_usage": "not_attempted"})
                self.assertIs(result["memory_write_result"], self.store.write_result)
                self.assertEqual(self.calls, ["save_user", "extract", "apply", "get_relevant"])

    def test_selective_assistant_save_failure_skips_usage(self):
        self.use_selective_store(ids=(9,))
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        save = self.store.append_message
        def append(user_id, session_id, turn_id, role, text, meta=None):
            if role == "assistant":
                self.calls.append("save_assistant")
                raise OperationalError("SECRET_API_KEY")
            return save(user_id, session_id, turn_id, role, text, meta)
        self.store.append_message = append
        result = self.run_turn(strategy="selective")
        self.assert_failure(result, "assistant_message_save", status="partial_success")
        self.assertEqual(result["recommendation_status"], "generated")
        self.assertEqual(result["recommendations"][0]["used_memory_ids"], [9])
        self.assertEqual(result["write_status"]["assistant_message"], "unknown")
        self.assertEqual(self.calls.count("save_assistant"), 1)
        self.assertNotIn("mark_used", self.calls)

    def test_selective_four_switch_directions_have_fresh_selection_and_feedback(self):
        for previous, following in (("no", "selective"), ("all", "selective"), ("selective", "no"), ("selective", "all")):
            with self.subTest(previous=previous, following=following):
                self.setUp()
                all_records = self.use_all_store(ids=(9, 11))
                selected_records = [dict(all_records[1], score=0.2, match_reason="预设选择")]
                def relevant(user_id, session_id, current_request=None, k=None):
                    self.calls.append("get_relevant")
                    return selected_records
                self.store.get_relevant_memories = relevant
                for turn, strategy in enumerate((previous, following), 1):
                    self.calls.clear()
                    refs = [] if strategy == "no" else [9 if strategy == "all" else 11]
                    self.recommender.parsed["recommendations"][0]["used_memory_ids"] = refs
                    result = self.run_turn(strategy=strategy, turn_id=turn)
                    self.assertEqual(result["status"], "success")
                    self.assertEqual(result["strategy"], strategy)
                    data = json.loads(self.recommender.user_prompt)
                    expected_ids = [] if strategy == "no" else ([9, 11] if strategy == "all" else [11])
                    self.assertEqual([m["memory_id"] for m in data["memories"]], expected_ids)
                    self.assertEqual(result["recommendations"][0]["used_memory_ids"], refs)
                    if strategy == "no":
                        self.assertNotIn("get_all", self.calls)
                        self.assertNotIn("get_relevant", self.calls)
                        self.assertNotIn("mark_used", self.calls)
                        self.assertEqual(result["usage_feedback_status"], "skipped")
                        self.assertEqual(result["write_status"]["memory_usage"], "not_attempted")
                    else:
                        self.assertEqual(self.calls.count("get_all"), int(strategy == "all"))
                        self.assertEqual(self.calls.count("get_relevant"), int(strategy == "selective"))
                        self.assertEqual(self.store.usage_args, (7, refs))
                        self.assertEqual(result["usage_feedback_status"], "confirmed")
                        self.assertEqual(self.calls.count("mark_used"), 1)

    def test_selective_programming_errors_do_not_become_dependency_failures(self):
        for method, label in (("get_relevant_memories", "get_relevant"), ("mark_used", "mark_used")):
            for error_type in (TypeError, NotImplementedError, RecursionError, ProgrammingError, AssertionError):
                with self.subTest(method=method, error=error_type.__name__):
                    self.setUp()
                    self.use_selective_store(ids=(9,))
                    self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
                    error = error_type("implementation bug")
                    self.install_failure(self.store, method, label, error)
                    with self.assertRaises(error_type) as raised:
                        self.run_turn(strategy="selective")
                    self.assertIs(raised.exception, error)
                    self.assertEqual(self.calls.count(label), 1)



class YearPushdownTests(unittest.TestCase):
    setUp = ChatTurnTests.setUp
    run_turn = ChatTurnTests.run_turn

    def test_bounds_and_absent_or_null_values_are_forwarded(self):
        for bounds, expected in [({}, (None, None)), ({"year_from": None, "year_to": None}, (None, None)),
                                 ({"year_from": 2000}, (2000, None)),
                                 ({"year_to": 2010}, (None, 2010)),
                                 ({"year_from": 2000, "year_to": 2010}, (2000, 2010))]:
            with self.subTest(bounds=bounds):
                self.setUp()
                self.extractor.payload["current_request"]["constraints"] = bounds
                before = deepcopy(self.extractor.payload)
                self.assertEqual(self.run_turn()["status"], "success")
                self.assertEqual(self.movies.query, (None, None, *expected, 10, None))
                self.assertEqual(self.extractor.payload, before)

    def test_invalid_years_stop_after_extraction_for_all_strategies(self):
        invalid = [{field: value} for field in ("year_from", "year_to")
                   for value in (True, False, "2000", 2000.0)]
        invalid.append({"year_from": 2010, "year_to": 2000})
        for strategy in ("no", "all", "selective"):
            for bounds in invalid:
                with self.subTest(strategy=strategy, bounds=bounds):
                    self.setUp()
                    self.extractor.payload["current_request"]["constraints"] = bounds
                    before = deepcopy(self.extractor.payload)
                    r = self.run_turn(strategy=strategy)
                    self.assertEqual(r["status"], "failed")
                    self.assertEqual(r["failed_steps"], [{"step": "extraction", "code": "invalid_year_constraints"}])
                    self.assertEqual(r["write_status"], {"user_message": "confirmed", "candidates": "not_attempted",
                                                       "assistant_message": "not_attempted", "memory_usage": "not_attempted"})
                    self.assertTrue(r["user_message_saved"])
                    self.assertFalse(r["assistant_message_saved"])
                    self.assertEqual(r["recommendation_status"], "not_started")
                    self.assertEqual(r["usage_feedback_status"], "skipped")
                    self.assertIsNone(r["memory_write_result"])
                    self.assertEqual(self.calls, ["save_user", "extract"])
                    self.assertEqual(len(self.store.messages), 1)
                    self.assertEqual(self.extractor.payload, before)

    def test_invalid_constraints_object_stops_before_candidate_write(self):
        for value in (None, [], "invalid"):
            with self.subTest(value=value):
                self.setUp()
                self.extractor.payload["current_request"]["constraints"] = value
                r = self.run_turn()
                self.assertEqual(r["failed_steps"], [{"step": "extraction", "code": "invalid_current_request"}])
                self.assertEqual(self.calls, ["save_user", "extract"])

    def test_year_pushdown_recovers_candidates_before_real_limit(self):
        source = [dict(self.movies.candidates[0], movie_id=1, year=1980),
                  dict(self.movies.candidates[0], movie_id=2, year=None),
                  dict(self.movies.candidates[0], movie_id=42, year=2000),
                  dict(self.movies.candidates[0], movie_id=44, year=2010),
                  dict(self.movies.candidates[0], movie_id=45, year=2020)]
        request = {"genres": ["comedy"], "exclude_genres": ["horror"],
                   "constraints": {"year_from": 2000, "year_to": 2010}}
        from strategy_recommendation.filtering import filter_movie_candidates
        self.assertEqual(filter_movie_candidates(source[:2], request), [])
        class LimitedQuery(FakeMovieQuery):
            def search_movies(inner, genres=None, exclude_genres=None, year_from=None,
                              year_to=None, limit=10, seed=None):
                import random
                inner.calls.append("search")
                inner.query = (genres, exclude_genres, year_from, year_to, limit, seed)
                result = [m for m in source if (year_from is None or (m["year"] is not None and m["year"] >= year_from))
                          and (year_to is None or (m["year"] is not None and m["year"] <= year_to))]
                if seed is not None:
                    random.Random(seed).shuffle(result)
                return result[:limit]
        self.movies = LimitedQuery(self.calls)
        self.extractor.payload["current_request"] = request
        before = deepcopy(source), deepcopy(request)
        r = self.run_turn(candidate_limit=2)
        self.assertEqual(r["status"], "success")
        data = json.loads(self.recommender.user_prompt)
        self.assertEqual([m["movie_id"] for m in data["candidates"]], [42, 44])
        self.assertEqual(self.movies.query, (None, None, 2000, 2010, 2, None))
        # Both inclusive endpoints survive; unknown year is excluded before limit.
        self.assertEqual((source, request), before)
        self.run_turn(candidate_limit=2, candidate_seed=31)
        first = json.loads(self.recommender.user_prompt)["candidates"]
        self.run_turn(candidate_limit=2, candidate_seed=31)
        self.assertEqual(json.loads(self.recommender.user_prompt)["candidates"], first)

    def test_three_strategies_use_identical_year_query_without_soft_pushdown(self):
        for strategy in ("no", "all", "selective"):
            with self.subTest(strategy=strategy):
                self.setUp()
                if strategy != "no":
                    cls = FakeAllStore if strategy == "all" else FakeSelectiveStore
                    self.store = cls(self.calls, [])
                    self.storage = StorageAdapter(self.store)
                self.extractor.payload["current_request"]["constraints"] = {"year_from": 2001, "year_to": 2002}
                self.assertEqual(self.run_turn(strategy=strategy)["status"], "success")
                self.assertEqual(self.movies.query, (None, None, 2001, 2002, 10, None))

    def test_final_filter_still_rejects_provider_year_violations(self):
        self.extractor.payload["current_request"]["constraints"] = {"year_from": 2020}
        self.movies.candidates.append(dict(self.movies.candidates[0], movie_id=44, year=None))
        r = self.run_turn()
        self.assertEqual(r["status"], "success")
        self.assertEqual(r["recommendations"], [])
        self.assertNotIn("generate", self.calls)




class ChatTurnSnapshotTests(unittest.TestCase):
    setUp = ChatTurnTests.setUp
    run_turn = ChatTurnTests.run_turn
    use_all_store = ChatTurnTests.use_all_store

    def test_three_strategies_save_ordered_v1_cards_without_changing_internal_results(self):
        from strategy_recommendation.snapshots import parse_assistant_snapshot
        for strategy in ("no", "all", "selective"):
            with self.subTest(strategy=strategy):
                self.setUp()
                if strategy != "no":
                    self.store = (FakeAllStore if strategy == "all" else FakeSelectiveStore)(self.calls, [])
                    self.storage = StorageAdapter(self.store)
                self.extractor.payload["current_request"] = {}
                self.movies.candidates[0].update(year=None, genres=[])
                self.recommender.parsed["recommendations"] = [
                    {"movie_id": 43, "reason": "选择乙", "used_memory_ids": []},
                    {"movie_id": 42, "reason": "选择甲", "used_memory_ids": []}]
                r = self.run_turn(strategy=strategy)
                self.assertEqual(r["status"], "success")
                meta = self.store.messages[-1][5]
                self.assertEqual(set(meta), {"snapshot_version", "strategy", "recommendations"})
                self.assertEqual(meta["snapshot_version"], 1)
                self.assertEqual(meta["strategy"], strategy)
                self.assertEqual(parse_assistant_snapshot(meta)["snapshot_status"], "complete")
                self.assertEqual(r["recommendation_cards"], meta["recommendations"])
                for card in r["recommendation_cards"]:
                    self.assertEqual(set(card), {"movie_id", "title", "year", "genres", "reason", "used_memory_ids"})
                self.assertEqual([c["movie_id"] for c in meta["recommendations"]], [43, 42])
                self.assertEqual(meta["recommendations"][1], {"movie_id": 42, "title": "合成喜剧", "year": None,
                                 "genres": [], "reason": "选择甲", "used_memory_ids": []})
                self.assertEqual(r["recommendations"], self.recommender.parsed["recommendations"])
                for rec in r["recommendations"]:
                    self.assertEqual(set(rec), {"movie_id", "reason", "used_memory_ids"})

    def test_empty_candidate_and_empty_generated_results_have_complete_snapshots(self):
        from strategy_recommendation.snapshots import parse_assistant_snapshot
        for empty_candidates in (True, False):
            self.setUp()
            if empty_candidates: self.movies.candidates = []
            else: self.recommender.parsed = {"recommendations": []}
            result = self.run_turn()
            self.assertEqual(result["status"], "success")
            self.assertEqual(result["recommendation_cards"], [])
            self.assertEqual(parse_assistant_snapshot(self.store.messages[-1][5]),
                             {"strategy": "no", "snapshot_status": "complete", "recommendations": []})

    def test_dedicated_projection_and_snapshot_errors_preserve_writes_and_stop(self):
        from strategy_recommendation.dto import DTOConsistencyError
        from strategy_recommendation.snapshots import SnapshotConsistencyError
        for function, error, step, code in (
            ("project_recommendation_cards", DTOConsistencyError("SECRET"), "recommendation_project", "invalid_recommendation_cards"),
            ("build_assistant_snapshot", SnapshotConsistencyError("SECRET"), "snapshot_build", "invalid_snapshot")):
            with self.subTest(step=step):
                self.setUp(); self.use_all_store()
                with patch("strategy_recommendation.chat_turn." + function, side_effect=error):
                    r = self.run_turn(strategy="all")
                self.assertEqual((r["status"], r["recommendation_status"]), ("failed", "failed"))
                self.assertEqual(r["failed_steps"], [{"step": step, "code": code}])
                self.assertEqual(r["write_status"], {"user_message": "confirmed", "candidates": "confirmed",
                                                       "assistant_message": "not_attempted", "memory_usage": "not_attempted"})
                self.assertEqual(r["usage_feedback_status"], "skipped")
                self.assertEqual(r["recommendations"], [])
                self.assertEqual(r["recommendation_cards"], [])
                self.assertIsNone(r["reply"])
                self.assertTrue(r["user_message_saved"])
                self.assertFalse(r["assistant_message_saved"])
                self.assertEqual(self.calls.count("generate"), 1)
                self.assertNotIn("save_assistant", self.calls)
                self.assertNotIn("mark_used", self.calls)

    def test_projection_and_snapshot_programming_errors_propagate(self):
        for function in ("project_recommendation_cards", "build_assistant_snapshot"):
            for error in (TypeError("bug"), NotImplementedError("bug")):
                with self.subTest(function=function, error=type(error)):
                    self.setUp()
                    with patch("strategy_recommendation.chat_turn." + function, side_effect=error):
                        with self.assertRaises(type(error)) as raised: self.run_turn()
                    self.assertIs(raised.exception, error)
                    self.assertNotIn("save_assistant", self.calls)

    def test_duplicate_first_meta_is_never_confirmed_as_new_snapshot(self):
        for old in ({"strategy": "all", "recommendations": []},
                    {"snapshot_version": 1, "strategy": "all", "recommendations": []}):
            with self.subTest(old=old):
                self.setUp(); self.use_all_store()
                self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
                append = self.store.append_message
                attempted = []
                def save(user_id, session_id, turn_id, role, text, meta=None):
                    if role == "assistant":
                        self.calls.append("save_assistant")
                        attempted.append(deepcopy(meta))
                        return {"duplicate": True, "message": {"text": text, "meta": deepcopy(old)}}
                    return append(user_id, session_id, turn_id, role, text, meta)
                self.store.append_message = save
                with self.assertRaises(ChatTurnError) as raised: self.run_turn(strategy="all")
                self.assertEqual(raised.exception.code, "duplicate_assistant_message")
                self.assertNotEqual(attempted[0], old)
                self.assertEqual(self.calls.count("save_assistant"), 1)
                self.assertNotIn("mark_used", self.calls)



    def test_returned_cards_are_independent_of_candidates_recommendations_and_saved_meta(self):
        self.use_all_store()
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
        result = self.run_turn(strategy="all")
        before = deepcopy((self.movies.candidates, result["recommendations"], self.store.messages[-1][5]))
        result["recommendation_cards"][0]["genres"].append("changed")
        result["recommendation_cards"][0]["used_memory_ids"].append(999)
        self.assertEqual((self.movies.candidates, result["recommendations"], self.store.messages[-1][5]), before)
        self.assertIsNot(result["recommendation_cards"][0]["genres"], self.movies.candidates[0]["genres"])

    def test_validation_failure_returns_no_cards(self):
        self.recommender.parsed["recommendations"][0]["movie_id"] = 999
        result = self.run_turn()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["recommendation_status"], "failed")
        self.assertEqual(result["recommendation_cards"], [])
        self.assertNotIn("save_assistant", self.calls)

    def test_partial_results_keep_cards_without_claiming_persistence_or_feedback(self):
        for failure in ("assistant", "feedback"):
            with self.subTest(failure=failure):
                self.setUp(); self.use_all_store()
                self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [9]
                if failure == "assistant":
                    append = self.store.append_message
                    def save(user_id, session_id, turn_id, role, text, meta=None):
                        if role == "assistant":
                            self.calls.append("save_assistant")
                            raise OperationalError("controlled")
                        return append(user_id, session_id, turn_id, role, text, meta)
                    self.store.append_message = save
                else:
                    def mark(user_id, memory_ids):
                        self.calls.append("mark_used")
                        raise OperationalError("controlled")
                    self.store.mark_used = mark
                result = self.run_turn(strategy="all")
                self.assertEqual(result["status"], "partial_success")
                self.assertEqual(result["recommendation_cards"], [{"movie_id": 42, "title": "合成喜剧",
                    "year": 2001, "genres": ["Comedy"], "reason": self.recommender.parsed["recommendations"][0]["reason"],
                    "used_memory_ids": [9]}])
                self.assertEqual(result["recommendation_status"], "generated" if failure == "assistant" else "saved")
                self.assertEqual(result["write_status"]["assistant_message"], "unknown" if failure == "assistant" else "confirmed")
                self.assertEqual(result["write_status"]["memory_usage"], "not_attempted" if failure == "assistant" else "unknown")
                self.assertEqual(result["usage_feedback_status"], "skipped" if failure == "assistant" else "unknown")
                self.assertEqual(self.calls.count("save_assistant"), 1)
                self.assertEqual(self.calls.count("mark_used"), 0 if failure == "assistant" else 1)


if __name__ == "__main__":
    unittest.main()
