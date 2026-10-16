"""Read-only adapter tests: no storage package import or SQLite connection."""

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


if __name__ == "__main__":
    unittest.main()