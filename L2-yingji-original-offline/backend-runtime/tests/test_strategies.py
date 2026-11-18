"""Memory selection tests; no database, adapter or extraction mocks."""

from collections.abc import Mapping
from copy import deepcopy
import inspect
import unittest

from strategy_recommendation.contracts import CurrentRequest, Memory, RelevantMemory, Strategy
from strategy_recommendation.strategies import select_all_memories, select_no_memories, select_selective_memories


class UnreadableRequest(Mapping):
    """Fail if selection tries to inspect or iterate the supplied request."""

    def __getitem__(self, key):
        raise AssertionError("current_request must not be read")

    def __iter__(self):
        raise AssertionError("current_request must not be iterated")

    def __len__(self):
        raise AssertionError("current_request must not be inspected")


class NoMemoryTests(unittest.TestCase):
    def test_returns_empty_memory_collection(self):
        for strategy in ("no", Strategy.NO):
            self.assertEqual(select_no_memories(strategy, "Comedy tonight", {}), [])

    def test_has_no_storage_retrieval_entrypoint(self):
        self.assertEqual(list(inspect.signature(select_no_memories).parameters),
                         ["strategy", "message", "current_request"])
        for method in ("get_all_memories", "get_relevant_memories"):
            with self.subTest(method=method), self.assertRaises(TypeError):
                select_no_memories("no", "Comedy", {}, **{method: lambda: self.fail(method)})

    def test_has_no_seen_or_history_entrypoint(self):
        for name in ("get_seen_movies", "recent_history", "memories", "storage"):
            with self.subTest(name=name), self.assertRaises(TypeError):
                select_no_memories("no", "Comedy", {}, **{name: object()})

    def test_current_request_is_not_modified(self):
        request = {"genres": ["comedy"], "constraints": {"year_from": 1990},
                   "for_whom": ["self"]}
        before = deepcopy(request)
        select_no_memories("no", "Comedy from the 1990s", request)
        self.assertEqual(request, before)

    def test_current_request_is_not_read_or_used_to_emit_memory_ids(self):
        self.assertEqual(select_no_memories("no", "Comedy", UnreadableRequest()), [])
        # An opaque, potentially contaminated input is neither trusted nor
        # echoed. This does not establish that upstream extraction is isolated.
        contaminated = {"memory_id": 999, "seen": "yes", "genres": ["horror"]}
        result = select_no_memories("no", "Comedy", contaminated)
        self.assertEqual(result, [])
        self.assertEqual([m["memory_id"] for m in result], [])

    def test_other_or_invalid_strategies_are_rejected(self):
        for strategy in ("all", "selective", Strategy.ALL, Strategy.SELECTIVE,
                         "NO", "none", "", None, 0):
            with self.subTest(strategy=strategy), self.assertRaises(ValueError):
                select_no_memories(strategy, "Comedy", UnreadableRequest())

    def test_each_call_returns_a_fresh_empty_list(self):
        first = select_no_memories("no", "Comedy", {})
        first.append(all_memory_fixture()[0])
        self.assertEqual(select_no_memories("no", "Comedy", {}), [])



class FakeMemoryRetrieval:
    """Only a supplied result, call log and optional exception; no database."""

    def __init__(self, memories: list[Memory], error: Exception | None = None):
        self.memories = memories
        self.error = error
        self.calls = []

    def get_all_memories(self, user_id: int, session_id: int) -> list[Memory]:
        self.calls.append(("all", user_id, session_id))
        if self.error is not None:
            raise self.error
        return self.memories

    def get_relevant_memories(
        self, user_id: int, session_id: int,
        current_request: CurrentRequest, k: int = 10,
    ) -> list[RelevantMemory]:
        self.calls.append(("selective", user_id, session_id))
        raise AssertionError("All must not call Selective retrieval")

    def get_seen_movies(self, user_id: int):
        self.calls.append(("seen", user_id))
        raise AssertionError("All must not query seen history")


def all_memory_fixture():
    base = {
        "about": "self", "type": "movie", "value": "example",
        "user_id": 42, "movie_year": None, "source_text": None, "session_id": 3,
        "created_at": "2026-10-16T08:00:00Z",
        "updated_at": "2026-10-16T08:00:00Z", "last_used_at": None,
        "movie_title": "Example", "movie_id": None,
        "seen": "unknown", "sentiment": "like", "confidence": 0.75,
        "status": "active",
    }
    return [
        dict(base, memory_id=9, layer="long", sentiment="dislike"),
        dict(base, memory_id=2, layer="short", session_id=3),
        dict(base, memory_id=7, layer="event", seen="yes", movie_id=123),
        # Duplicate IDs and extension fields deliberately detect deduplication
        # and reconstruction. The selector must pass through member 1's data.
        dict(base, memory_id=9, layer="long", source_text="original",
             created_at="2026-10-09T08:00:00Z", extension={"tags": ["keep"]}),
    ]


class AllMemoryTests(unittest.TestCase):
    def setUp(self):
        self.memories = all_memory_fixture()
        self.storage = FakeMemoryRetrieval(self.memories)

    def test_calls_all_with_correct_parameters(self):
        select_all_memories("all", 42, 3, self.storage)
        self.assertEqual(self.storage.calls, [("all", 42, 3)])

    def test_returns_all_in_original_order_without_deduplication(self):
        result = select_all_memories("all", 42, 3, self.storage)
        self.assertIs(result, self.memories)
        self.assertEqual([m["memory_id"] for m in result], [9, 2, 7, 9])

    def test_keeps_negative_short_event_and_seen_memories(self):
        result = select_all_memories("all", 42, 3, self.storage)
        self.assertEqual(result[0]["sentiment"], "dislike")
        self.assertEqual(result[1]["layer"], "short")
        self.assertEqual(result[2]["layer"], "event")
        self.assertEqual(result[2]["seen"], "yes")

    def test_preserves_extension_fields(self):
        result = select_all_memories("all", 42, 3, self.storage)
        self.assertEqual(result[3]["source_text"], "original")
        self.assertEqual(result[3]["created_at"], "2026-10-09T08:00:00Z")
        self.assertEqual(result[3]["extension"], {"tags": ["keep"]})
        self.assertIs(result[3]["extension"], self.memories[3]["extension"])

    def test_never_calls_selective_or_seen_retrieval(self):
        select_all_memories(Strategy.ALL, 42, 3, self.storage)
        self.assertEqual(self.storage.calls, [("all", 42, 3)])

    def test_empty_result_is_returned_unchanged(self):
        empty = []
        storage = FakeMemoryRetrieval(empty)
        self.assertIs(select_all_memories("all", 42, 3, storage), empty)

    def test_storage_exception_is_propagated(self):
        error = RuntimeError("storage unavailable")
        storage = FakeMemoryRetrieval([], error)
        with self.assertRaises(RuntimeError) as raised:
            select_all_memories("all", 42, 3, storage)
        self.assertIs(raised.exception, error)
        self.assertEqual(storage.calls, [("all", 42, 3)])

    def test_invalid_or_other_strategies_rejected_before_storage_access(self):
        for strategy in ("no", "selective", Strategy.NO, Strategy.SELECTIVE,
                         "ALL", "none", "", None, 0):
            with self.subTest(strategy=strategy), self.assertRaises(ValueError):
                select_all_memories(strategy, 42, 3, self.storage)
        self.assertEqual(self.storage.calls, [])

    def test_original_objects_are_not_modified_or_reconstructed(self):
        before = deepcopy(self.memories)
        originals = list(self.memories)
        result = select_all_memories("all", 42, 3, self.storage)
        self.assertEqual(self.memories, before)
        for actual, original in zip(result, originals):
            self.assertIs(actual, original)


class FakeSelectiveRetrieval:
    """Minimal retrieval result and call recorder, with forbidden-call traps."""

    def __init__(self, memories, error=None):
        self.memories = memories
        self.error = error
        self.calls = []

    def get_relevant_memories(
        self, user_id: int, session_id: int,
        current_request: CurrentRequest, *, k: int = 10,
    ) -> list[RelevantMemory]:
        # Keyword-only k verifies that the selector sends k=k.
        self.calls.append((user_id, session_id, current_request, k))
        if self.error is not None:
            raise self.error
        return self.memories

    def get_all_memories(self, user_id: int, session_id: int) -> list[Memory]:
        raise AssertionError("Selective must not call All retrieval")

    def get_seen_movies(self, user_id: int):
        raise AssertionError("Selective must not query seen history")


class SelectiveMemoryTests(unittest.TestCase):
    def setUp(self):
        self.memories = all_memory_fixture()
        for index, memory in enumerate(self.memories):
            # Deliberately unsorted scores and duplicate IDs detect reranking
            # or deduplication. The selector trusts member 1's returned order.
            memory["score"] = [0.2, 0.9, 0.1, 0.7][index]
            memory["match_reason"] = f"selected-{index}"
        self.storage = FakeSelectiveRetrieval(self.memories)
        self.request = {"genres": ["comedy"], "constraints": {"year_from": 1990}}

    def test_default_k_and_correct_call_parameters(self):
        select_selective_memories("selective", 42, 3, self.request, self.storage)
        self.assertEqual(len(self.storage.calls), 1)
        user, session, request, k = self.storage.calls[0]
        self.assertEqual((user, session, k), (42, 3, 10))
        self.assertIs(request, self.request)

    def test_custom_k_and_enum_strategy(self):
        result = select_selective_memories(Strategy.SELECTIVE, 42, 3,
                                          self.request, self.storage, k=4)
        self.assertIs(result, self.memories)
        self.assertEqual(self.storage.calls[0][3], 4)

    def test_invalid_k_is_rejected_before_storage_access(self):
        for k in (0, -1, True, False, 1.0, "10", None, [], {}):
            with self.subTest(k=k), self.assertRaises(ValueError):
                select_selective_memories("selective", 42, 3,
                                          self.request, self.storage, k=k)
        self.assertEqual(self.storage.calls, [])

    def test_order_objects_and_extension_fields_are_preserved(self):
        before = deepcopy(self.memories)
        originals = list(self.memories)
        result = select_selective_memories("selective", 42, 3,
                                          self.request, self.storage)
        self.assertIs(result, self.memories)
        self.assertEqual([m["memory_id"] for m in result], [9, 2, 7, 9])
        self.assertEqual(result, before)
        for actual, original in zip(result, originals):
            self.assertIs(actual, original)
        self.assertEqual(result[3]["extension"], {"tags": ["keep"]})
        self.assertIs(result[3]["extension"], originals[3]["extension"])

    def test_score_and_match_reason_are_preserved(self):
        result = select_selective_memories("selective", 42, 3,
                                          self.request, self.storage)
        self.assertEqual([m["score"] for m in result], [0.2, 0.9, 0.1, 0.7])
        self.assertEqual([m["match_reason"] for m in result],
                         ["selected-0", "selected-1", "selected-2", "selected-3"])

    def test_no_all_or_seen_queries(self):
        select_selective_memories("selective", 42, 3, self.request, self.storage)
        self.assertEqual(len(self.storage.calls), 1)
        # The other two Fake methods raise if called.

    def test_empty_mapping_and_empty_result(self):
        empty = []
        request = {}
        storage = FakeSelectiveRetrieval(empty)
        self.assertIs(select_selective_memories("selective", 42, 3, request, storage), empty)
        self.assertIs(storage.calls[0][2], request)

    def test_over_limit_raises_without_truncating_or_mutating(self):
        before = deepcopy(self.memories)
        with self.assertRaisesRegex(ValueError, "contract violation.*4.*k=3"):
            select_selective_memories("selective", 42, 3,
                                      self.request, self.storage, k=3)
        self.assertEqual(self.memories, before)
        self.assertEqual(len(self.memories), 4)

    def test_storage_exception_propagates_unchanged(self):
        error = RuntimeError("retrieval failed")
        storage = FakeSelectiveRetrieval([], error)
        with self.assertRaises(RuntimeError) as raised:
            select_selective_memories("selective", 42, 3, self.request, storage)
        self.assertIs(raised.exception, error)

    def test_other_or_invalid_strategies_are_rejected_before_retrieval(self):
        for strategy in ("no", "all", Strategy.NO, Strategy.ALL,
                         "SELECTIVE", "none", "", None, 0):
            with self.subTest(strategy=strategy), self.assertRaises(ValueError):
                select_selective_memories(strategy, 42, 3, self.request, self.storage)
        self.assertEqual(self.storage.calls, [])

    def test_current_request_is_not_modified(self):
        before = deepcopy(self.request)
        select_selective_memories("selective", 42, 3, self.request, self.storage)
        self.assertEqual(self.request, before)
        self.assertIs(self.storage.calls[0][2], self.request)

    def test_mapping_is_passed_without_inspection(self):
        request = UnreadableRequest()
        select_selective_memories("selective", 42, 3, request, self.storage)
        self.assertIs(self.storage.calls[0][2], request)

    def test_out_of_contract_request_types_are_not_normalized(self):
        for request in (None, [], "comedy"):
            with self.subTest(request=request), self.assertRaises(TypeError):
                select_selective_memories("selective", 42, 3, request, self.storage)
        self.assertEqual(self.storage.calls, [])

if __name__ == "__main__":
    unittest.main()