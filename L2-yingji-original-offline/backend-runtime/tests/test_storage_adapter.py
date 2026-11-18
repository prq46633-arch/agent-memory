"""Storage adapter tests: no storage package import or SQLite connection."""

from copy import deepcopy
from types import MappingProxyType
import sqlite3
import unittest

from strategy_recommendation.adapters.storage import StorageAdapter
from strategy_recommendation.contracts import MemoryRetrieval
from strategy_recommendation.strategies import (
    select_no_memories, select_all_memories, select_selective_memories,
)


def records():
    base = {
        "user_id": 7, "about": "self", "layer": "long", "type": "genre",
        "value": "comedy", "movie_id": None, "movie_title": None,
        "movie_year": None, "seen": "unknown", "sentiment": "dislike",
        "confidence": 0.7, "status": "active", "source_text": None,
        "session_id": None, "created_at": "2026-10-16T08:00:00Z",
        "updated_at": "2026-10-16T08:00:00Z", "last_used_at": None,
        "extension": {"tags": ["保留"]},
    }
    return [dict(base, memory_id=9), dict(base, memory_id=2)]


class FakeStoreError(Exception):
    """Stand-in for member 1's exception; adapter must not depend on its class."""

    def __init__(self):
        self.code = "user_not_found"
        self.message = "missing user"
        super().__init__(self.message)


class SpyStore:
    def __init__(self):
        self.all_result = records()
        self.relevant_result = [dict(m, score=score, match_reason=reason)
                                for m, score, reason in zip(
                                    records(), [0.1, 0.9], ["first", "second"])]
        self.calls = []
        self.error = None
        self.write_result = {"duplicate": False, "changes": []}
        self.mark_result = None
        self.append_result = {"message": {}, "duplicate": False}
        self.messages_result = []
        self.session_result = 123
        self.end_result = []

    def get_all_memories(self, user_id, session_id):
        self.calls.append(("all", user_id, session_id))
        if self.error is not None:
            raise self.error
        return self.all_result

    def get_relevant_memories(self, user_id, session_id, current_request=None, *, k=None):
        self.calls.append(("selective", user_id, session_id, current_request, k))
        if self.error is not None:
            raise self.error
        return self.relevant_result

    def apply_candidates(self, user_id, session_id, turn_id, payload):
        self.calls.append(("apply", user_id, session_id, turn_id, payload))
        if self.error is not None:
            raise self.error
        return self.write_result
    def mark_used(self, user_id, memory_ids):
        self.calls.append(("mark_used", user_id, memory_ids))
        if self.error is not None:
            raise self.error
        return self.mark_result
    def append_message(self, user_id, session_id, turn_id, role, text, meta=None):
        self.calls.append(("append_message", user_id, session_id, turn_id, role, text, meta))
        if self.error is not None:
            raise self.error
        return self.append_result

    def get_messages(self, user_id, session_id, last_n=None):
        self.calls.append(("get_messages", user_id, session_id, last_n))
        if self.error is not None:
            raise self.error
        return self.messages_result
    def start_session(self, user_id):
        self.calls.append(("start_session", user_id))
        if self.error is not None:
            raise self.error
        return self.session_result

    def end_session(self, user_id, session_id):
        self.calls.append(("end_session", user_id, session_id))
        if self.error is not None:
            raise self.error
        return self.end_result
    def __getattr__(self, name):
        # Trap any unexpected store entry, including history, seen or profiles.
        self.calls.append(("forbidden", name))
        raise AssertionError(f"unexpected store access: {name}")


class StorageAdapterTests(unittest.TestCase):
    def setUp(self):
        self.store = SpyStore()
        self.adapter = StorageAdapter(self.store)
        self.request = {"genres": ["comedy"], "constraints": {"year_from": 1990}}

    def test_injection_does_not_access_store(self):
        self.assertEqual(self.store.calls, [])

    def test_all_calls_correct_method_and_parameters_once(self):
        self.adapter.get_all_memories(7, 3)
        self.assertEqual(self.store.calls, [("all", 7, 3)])

    def test_all_preserves_order_objects_extensions_and_none(self):
        before = deepcopy(self.store.all_result)
        result = self.adapter.get_all_memories(7, 3)
        self.assertIs(result, self.store.all_result)
        self.assertEqual([m["memory_id"] for m in result], [9, 2])
        self.assertEqual(result, before)
        for actual, original in zip(result, self.store.all_result):
            self.assertIs(actual, original)
            self.assertEqual(actual["user_id"], 7)
            for key in ("movie_id", "movie_title", "movie_year", "source_text", "session_id", "last_used_at"):
                self.assertIsNone(actual[key])
            self.assertIs(actual["extension"], original["extension"])

    def test_selective_parameters_and_default_k_explicitly_forwarded(self):
        self.adapter.get_relevant_memories(7, 3, self.request)
        self.assertEqual(self.store.calls, [("selective", 7, 3, self.request, 10)])
        self.assertIs(type(self.store.calls[0][3]), dict)
        self.assertIsNot(self.store.calls[0][3], self.request)

    def test_mapping_converted_to_plain_dict_and_custom_k_forwarded(self):
        request = MappingProxyType(self.request)
        self.adapter.get_relevant_memories(7, 3, request, k=5)
        sent = self.store.calls[0][3]
        self.assertIs(type(sent), dict)
        self.assertEqual(sent, self.request)
        self.assertEqual(self.store.calls[0][4], 5)

    def test_none_is_converted_to_empty_dict(self):
        self.adapter.get_relevant_memories(7, 3, None)
        self.assertEqual(self.store.calls, [("selective", 7, 3, {}, 10)])
        self.assertIs(type(self.store.calls[0][3]), dict)

    def test_nonmapping_request_rejected_without_store_access(self):
        for request in ([], "comedy", 0, False):
            with self.subTest(request=request), self.assertRaises(TypeError):
                self.adapter.get_relevant_memories(7, 3, request)
        self.assertEqual(self.store.calls, [])

    def test_request_not_modified(self):
        before = deepcopy(self.request)
        self.adapter.get_relevant_memories(7, 3, MappingProxyType(self.request))
        self.assertEqual(self.request, before)
        self.assertEqual(self.store.calls[0][3], before)

    def test_selective_preserves_scores_reasons_order_and_all_fields(self):
        before = deepcopy(self.store.relevant_result)
        result = self.adapter.get_relevant_memories(7, 3, {})
        self.assertIs(result, self.store.relevant_result)
        self.assertEqual(result, before)
        self.assertEqual([m["score"] for m in result], [0.1, 0.9])
        self.assertEqual([m["match_reason"] for m in result], ["first", "second"])
        for actual, original in zip(result, self.store.relevant_result):
            self.assertIs(actual, original)
            self.assertIs(actual["extension"], original["extension"])

    def test_provider_and_database_errors_propagate_by_identity(self):
        for error in (FakeStoreError(), sqlite3.OperationalError("unavailable")):
            for method in ("all", "selective"):
                with self.subTest(error=type(error).__name__, method=method):
                    self.store.error = error
                    with self.assertRaises(type(error)) as raised:
                        if method == "all":
                            self.adapter.get_all_memories(7, 3)
                        else:
                            self.adapter.get_relevant_memories(7, 3, {})
                    self.assertIs(raised.exception, error)

    def test_no_memory_does_not_read_any_store_entry(self):
        before = deepcopy(self.request)
        self.assertEqual(select_no_memories("no", "Comedy", self.request), [])
        self.assertEqual(self.store.calls, [])
        self.assertEqual(self.request, before)

    def test_existing_all_and_selective_strategies_use_adapter(self):
        retrieval: MemoryRetrieval = self.adapter
        all_result = select_all_memories("all", 7, 3, retrieval)
        selective_result = select_selective_memories("selective", 7, 3,
                                                    MappingProxyType(self.request), retrieval, k=5)
        self.assertIs(all_result, self.store.all_result)
        self.assertIs(selective_result, self.store.relevant_result)
        self.assertEqual(self.store.calls, [("all", 7, 3),
                                           ("selective", 7, 3, self.request, 5)])


    def test_apply_forwards_complete_payload_unchanged_by_identity(self):
        payload = {
            "status": "ok", "source_text": "I like comedy",
            "candidates": [{"intent": "assert", "about": "self", "layer": "long",
                            "type": "genre", "value": "comedy", "seen": "unknown",
                            "sentiment": "like", "strength": "medium",
                            "evidence": "I like comedy", "extension": {"tags": ["keep"]}}],
            "current_request": {"genres": ["comedy"], "constraints": {"year_from": None}},
            "request_source": {"kind": "current_message", "extra": ["保留"]},
        }
        before = deepcopy(payload)
        self.adapter.apply_candidates(7, 3, 11, payload)
        self.assertEqual(len(self.store.calls), 1)
        call = self.store.calls[0]
        self.assertEqual(call[:4], ("apply", 7, 3, 11))
        self.assertIs(call[4], payload)
        self.assertEqual(payload, before)
        for key in ("candidates", "current_request", "request_source"):
            self.assertIs(call[4][key], payload[key])
        self.assertIs(call[4]["candidates"][0], payload["candidates"][0])
        self.assertEqual(call[4], before)

    def test_apply_transparently_forwards_all_extraction_statuses(self):
        for status in ("ok", "empty", "error"):
            with self.subTest(status=status):
                payload = {"status": status, "source_text": "same original message",
                           "candidates": [], "current_request": None,
                           "request_source": "fixture"}
                if status == "error":
                    payload["error_message"] = "extraction failed"
                before = deepcopy(payload)
                result = self.adapter.apply_candidates(7, 3, 1, payload)
                self.assertIs(result, self.store.write_result)
                self.assertIs(self.store.calls[-1][4], payload)
                self.assertEqual(payload, before)
        self.assertEqual(len(self.store.calls), 3)
        self.assertTrue(all(call[0] == "apply" for call in self.store.calls))

    def test_apply_returns_original_duplicate_changes_and_extensions(self):
        for duplicate in (False, True):
            with self.subTest(duplicate=duplicate):
                self.store.write_result = {
                    "duplicate": duplicate,
                    "changes": [{"memory_id": 9, "op": "add", "reason": "fixture",
                                 "before": None, "after": {"value": "comedy"}}],
                    "extension": {"provider": "unchanged"},
                }
                before = deepcopy(self.store.write_result)
                result = self.adapter.apply_candidates(7, 3, 1, {
                    "status": "ok", "source_text": "comedy", "candidates": []})
                self.assertIs(result, self.store.write_result)
                self.assertIs(result["changes"], self.store.write_result["changes"])
                self.assertEqual(result, before)

    def test_apply_does_not_normalize_missing_or_null_current_request(self):
        for include_request in (False, True):
            with self.subTest(include_request=include_request):
                payload = {"status": "empty", "source_text": "hello", "candidates": []}
                if include_request:
                    payload["current_request"] = None
                before = deepcopy(payload)
                self.adapter.apply_candidates(7, 3, 1, payload)
                self.assertEqual(payload, before)
                self.assertEqual("current_request" in self.store.calls[-1][4], include_request)

    def test_apply_propagates_provider_and_sqlite_errors_unchanged(self):
        for error in (FakeStoreError(), sqlite3.OperationalError("write unavailable")):
            with self.subTest(error=type(error).__name__):
                self.store.error = error
                payload = {"status": "ok", "source_text": "comedy", "candidates": []}
                before = deepcopy(payload)
                with self.assertRaises(type(error)) as raised:
                    self.adapter.apply_candidates(7, 3, 1, payload)
                self.assertIs(raised.exception, error)
                self.assertEqual(payload, before)
                self.assertIs(self.store.calls[-1][4], payload)

    def test_apply_leaves_business_validation_and_turn_rules_to_provider(self):
        # Intentionally invalid candidate/turn: the Fake records forwarding,
        # not acceptance by real member 1. The adapter must not duplicate rules.
        payload = {"status": "ok", "source_text": "raw text",
                   "candidates": [{"strength": "not-a-valid-strength", "movie_id": -1}]}
        before = deepcopy(payload)
        self.adapter.apply_candidates(7, 3, 0, payload)
        self.assertEqual(self.store.calls, [("apply", 7, 3, 0, payload)])
        self.assertEqual(payload, before)

    def test_mark_used_forwards_user_and_same_id_list(self):
        ids = [9, 2, 9]
        before = list(ids)
        self.assertIsNone(self.adapter.mark_used(7, ids))
        self.assertEqual(self.store.calls, [("mark_used", 7, [9, 2, 9])])
        self.assertIs(self.store.calls[0][2], ids)
        self.assertEqual(ids, before)

    def test_mark_used_empty_list_is_forwarded_without_retrieval(self):
        ids = []
        self.assertIsNone(self.adapter.mark_used(7, ids))
        self.assertEqual(self.store.calls, [("mark_used", 7, [])])
        self.assertIs(self.store.calls[0][2], ids)
        self.assertEqual(ids, [])

    def test_mark_used_does_not_validate_filter_sort_or_deduplicate_ids(self):
        # Invalid/non-owned IDs are member 1's responsibility. This Fake only
        # verifies forwarding; it does not claim real storage accepts them.
        ids = [9, -1, 0, 2, 9, 999999]
        before = list(ids)
        self.adapter.mark_used(7, ids)
        self.assertEqual(ids, before)
        self.assertIs(self.store.calls[0][2], ids)
        self.assertEqual(self.store.calls, [("mark_used", 7, before)])

    def test_mark_used_forwards_only_explicit_ids_not_retrieved_ids(self):
        self.adapter.get_all_memories(7, 3)
        ids = [2]
        self.adapter.mark_used(7, ids)
        self.assertEqual(self.store.calls, [("all", 7, 3), ("mark_used", 7, [2])])
        self.assertIs(self.store.calls[-1][2], ids)
        self.assertEqual(ids, [2])

    def test_mark_used_returns_provider_result_without_processing(self):
        # An out-of-contract sentinel distinguishes direct return from an
        # implicit None. Real member 1 normally returns None.
        sentinel = object()
        self.store.mark_result = sentinel
        self.assertIs(self.adapter.mark_used(7, [2]), sentinel)
        self.assertEqual(self.store.calls, [("mark_used", 7, [2])])

    def test_mark_used_propagates_provider_and_sqlite_exceptions(self):
        for error in (FakeStoreError(), sqlite3.OperationalError("feedback failed")):
            with self.subTest(error=type(error).__name__):
                self.store.calls.clear()
                self.store.error = error
                ids = [9, 2, 9]
                before = list(ids)
                with self.assertRaises(type(error)) as raised:
                    self.adapter.mark_used(7, ids)
                self.assertIs(raised.exception, error)
                self.assertEqual(ids, before)
                self.assertIs(self.store.calls[0][2], ids)
                self.assertEqual(self.store.calls, [("mark_used", 7, before)])
    def test_append_message_forwards_all_parameters_and_meta_identity(self):
        for meta in (None, {"strategy": "selective", "extra": {"items": ["保留"]}}):
            with self.subTest(meta=meta):
                before = deepcopy(meta)
                self.adapter.append_message(7, 3, 11, "assistant", "原始回复", meta)
                call = self.store.calls[-1]
                self.assertEqual(call, ("append_message", 7, 3, 11, "assistant", "原始回复", meta))
                self.assertIs(call[-1], meta)
                self.assertEqual(meta, before)
        self.assertEqual(len(self.store.calls), 2)

    def test_append_returns_original_message_duplicate_and_extensions(self):
        for duplicate in (False, True):
            with self.subTest(duplicate=duplicate):
                self.store.append_result = {"message": {"message_id": 9, "text": "same",
                                                       "meta": {"tags": ["keep"]}},
                                            "duplicate": duplicate, "extension": "keep"}
                before = deepcopy(self.store.append_result)
                result = self.adapter.append_message(7, 3, 1, "user", "same")
                self.assertIs(result, self.store.append_result)
                self.assertIs(result["message"], self.store.append_result["message"])
                self.assertEqual(result, before)

    def test_append_repeated_calls_are_both_forwarded(self):
        self.adapter.append_message(7, 3, 1, "user", "same")
        self.store.append_result = {"message": {"text": "same"}, "duplicate": True}
        result = self.adapter.append_message(7, 3, 1, "user", "same")
        self.assertTrue(result["duplicate"])
        self.assertEqual(self.store.calls, [("append_message", 7, 3, 1, "user", "same", None)] * 2)

    def test_append_conflict_and_other_errors_propagate_unchanged(self):
        conflict = FakeStoreError()
        conflict.code = "turn_conflict"
        for error in (conflict, sqlite3.OperationalError("unavailable")):
            with self.subTest(error=type(error).__name__):
                self.store.error = error
                meta = {"items": [1]}
                before = deepcopy(meta)
                with self.assertRaises(type(error)) as raised:
                    self.adapter.append_message(7, 3, 1, "user", "different", meta)
                self.assertIs(raised.exception, error)
                self.assertIs(self.store.calls[-1][-1], meta)
                self.assertEqual(meta, before)

    def test_get_messages_default_last_n_is_none(self):
        self.assertIs(self.adapter.get_messages(7, 3), self.store.messages_result)
        self.assertEqual(self.store.calls, [("get_messages", 7, 3, None)])

    def test_get_messages_explicit_last_n_is_forwarded_without_validation(self):
        for last_n in (1, 2, 0):
            # Fake only records forwarding; real member 1 rejects invalid 0.
            with self.subTest(last_n=last_n):
                self.adapter.get_messages(7, 3, last_n=last_n)
                self.assertEqual(self.store.calls[-1], ("get_messages", 7, 3, last_n))

    def test_get_messages_does_not_reorder_rewrite_or_slice_results(self):
        self.store.messages_result = [
            {"turn_id": 3, "role": "assistant", "text": "third", "meta": {"x": [1]}},
            {"turn_id": 1, "role": "user", "text": "first", "meta": None},
            {"turn_id": 2, "role": "user", "text": "second", "extension": "keep"},
        ]
        before = deepcopy(self.store.messages_result)
        result = self.adapter.get_messages(7, 3, last_n=1)
        self.assertIs(result, self.store.messages_result)
        self.assertEqual(result, before)
        self.assertEqual(len(result), 3)
        for actual, original in zip(result, self.store.messages_result):
            self.assertIs(actual, original)
        self.assertEqual(self.store.calls, [("get_messages", 7, 3, 1)])

    def test_get_messages_store_errors_propagate_unchanged(self):
        for error in (FakeStoreError(), sqlite3.OperationalError("unavailable")):
            with self.subTest(error=type(error).__name__):
                self.store.error = error
                with self.assertRaises(type(error)) as raised:
                    self.adapter.get_messages(7, 3, last_n=2)
                self.assertIs(raised.exception, error)
                self.assertEqual(self.store.calls[-1], ("get_messages", 7, 3, 2))
    def test_start_session_forwards_user_id_once(self):
        self.adapter.start_session(7)
        self.assertEqual(self.store.calls, [("start_session", 7)])

    def test_start_session_returns_provider_session_id(self):
        self.store.session_result = 987654321
        self.assertEqual(self.adapter.start_session(42), 987654321)

    def test_start_session_propagates_provider_and_sqlite_errors(self):
        for error in (FakeStoreError(), sqlite3.OperationalError("start failed")):
            with self.subTest(error=type(error).__name__):
                self.store.error = error
                with self.assertRaises(type(error)) as raised:
                    self.adapter.start_session(7)
                self.assertIs(raised.exception, error)

    def test_end_session_forwards_id_and_returns_original_changes(self):
        self.store.end_result = [{"memory_id": 9, "op": "expire", "before": {"status": "active"},
                                  "after": {"status": "expired"}, "extension": {"tags": ["keep"]}}]
        before = deepcopy(self.store.end_result)
        result = self.adapter.end_session(7, 3)
        self.assertIs(result, self.store.end_result)
        self.assertIs(result[0], self.store.end_result[0])
        self.assertEqual(result, before)
        self.assertEqual(self.store.calls, [("end_session", 7, 3)])

    def test_end_session_repeated_calls_are_not_deduplicated_by_adapter(self):
        self.store.end_result = [{"memory_id": 9, "op": "expire"}]
        first = self.adapter.end_session(7, 3)
        self.store.end_result = []
        second = self.adapter.end_session(7, 3)
        self.assertEqual(first, [{"memory_id": 9, "op": "expire"}])
        self.assertIs(second, self.store.end_result)
        self.assertEqual(second, [])
        self.assertEqual(self.store.calls, [("end_session", 7, 3), ("end_session", 7, 3)])

    def test_end_session_propagates_provider_and_sqlite_errors(self):
        missing = FakeStoreError()
        missing.code = "session_not_found"
        for error in (missing, sqlite3.OperationalError("end failed")):
            with self.subTest(error=type(error).__name__):
                self.store.error = error
                with self.assertRaises(type(error)) as raised:
                    self.adapter.end_session(7, 999)
                self.assertIs(raised.exception, error)

    def test_start_session_does_not_end_or_query_other_sessions(self):
        first = self.adapter.start_session(7)
        self.store.session_result = 124
        second = self.adapter.start_session(7)
        self.assertEqual((first, second), (123, 124))
        self.assertEqual(self.store.calls, [("start_session", 7), ("start_session", 7)])
    def test_message_and_end_forward_distinct_explicit_user_ids(self):
        for user_id in (7, 8):
            with self.subTest(user_id=user_id):
                result = self.adapter.append_message(user_id, 3, 1, "user", "same")
                self.assertIs(result, self.store.append_result)
                self.assertEqual(self.store.calls[-1], ("append_message", user_id, 3, 1, "user", "same", None))
                result = self.adapter.end_session(user_id, 3)
                self.assertIs(result, self.store.end_result)
                self.assertEqual(self.store.calls[-1], ("end_session", user_id, 3))

if __name__ == "__main__":
    unittest.main()