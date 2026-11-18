"""Compare read boundaries; Fake selections do not implement relevance rules."""

from copy import deepcopy
import unittest

from strategy_recommendation.contracts import CurrentRequest, Memory, RelevantMemory, Strategy
from strategy_recommendation.strategies import (
    select_all_memories, select_no_memories, select_selective_memories,
)


def memory_fixture():
    """16 synthetic active records, including short memories in session 3."""
    records = []
    for index in range(16):
        is_movie = index >= 8
        records.append({
            "memory_id": index + 1, "user_id": 42, "movie_year": None,
            "created_at": "2026-10-16T08:00:00Z",
            "updated_at": "2026-10-16T08:00:00Z", "last_used_at": None,
            "about": "self",
            "layer": ("long", "short", "event")[index % 3],
            "type": "movie" if is_movie else "genre",
            "value": f"synthetic film {index}" if is_movie else "comedy",
            "movie_title": f"Synthetic Film {index}" if is_movie else None,
            "movie_id": 1000 + index if is_movie else None,
            "seen": ("yes", "no", "unknown")[index % 3] if is_movie else "unknown",
            "sentiment": "dislike" if index % 4 == 0 else "like",
            "confidence": 0.75,
            "status": "active",
            "session_id": 3,
            "source_text": f"fixture evidence {index}",
            "extension": {"tags": [f"tag-{index}"]},
        })
    return records


class ComparisonRetrieval:
    """Return supplied lists only: no database, ranking or candidate selection."""

    def __init__(self, all_result, relevant_result):
        self.all_result = all_result
        self.relevant_result = relevant_result
        self.all_calls = []
        self.relevant_calls = []
        self.seen_calls = []

    def get_all_memories(self, user_id: int, session_id: int) -> list[Memory]:
        self.all_calls.append((user_id, session_id))
        return self.all_result

    def get_relevant_memories(
        self, user_id: int, session_id: int, current_request: CurrentRequest,
        k: int = 10,
    ) -> list[RelevantMemory]:
        self.relevant_calls.append((user_id, session_id, current_request, k))
        return self.relevant_result

    def get_seen_movies(self, user_id: int):
        self.seen_calls.append(user_id)
        raise AssertionError("No strategy may query seen history in this comparison")


class StrategyComparisonTests(unittest.TestCase):
    def setUp(self):
        self.records = memory_fixture()
        # Fixed response order is a storage fixture, not module 4 logic.
        # Separate response dictionaries model storage-owned response buffers.
        indices = [14, 2, 9, 0, 12, 5, 8, 3, 11, 6]
        scores = [0.2, 0.9, 0.1, 0.8, 0.3, 0.7, 0.4, 0.6, 0.5, 0.0]
        self.selected = [deepcopy(self.records[i]) for i in indices]
        for index, memory in enumerate(self.selected):
            memory["score"] = scores[index]
            memory["match_reason"] = f"storage fixture choice {index}"
        self.storage = ComparisonRetrieval(self.records, self.selected)
        self.request = {
            "genres": ["comedy"], "exclude_genres": ["horror"],
            "constraints": {"year_from": 1990}, "for_whom": ["self"],
        }
        self.message = "A comedy from 1990 onward, no horror."

    def test_fixture_covers_required_memory_categories(self):
        self.assertEqual(len(self.records), 16)
        self.assertEqual({m["layer"] for m in self.records}, {"long", "short", "event"})
        self.assertEqual({m["sentiment"] for m in self.records}, {"like", "dislike"})
        self.assertEqual({m["seen"] for m in self.records if m["type"] == "movie"},
                         {"yes", "no", "unknown"})
        self.assertTrue(all(m["status"] == "active" for m in self.records))
        self.assertTrue(all("extension" in m for m in self.records))

    def test_no_returns_empty_without_storage_or_seen_access(self):
        result = select_no_memories(Strategy.NO, self.message, self.request)
        self.assertEqual(result, [])
        self.assertEqual(self.storage.all_calls, [])
        self.assertEqual(self.storage.relevant_calls, [])
        self.assertEqual(self.storage.seen_calls, [])

    def test_all_returns_16_records_in_order_with_extensions(self):
        before = deepcopy(self.records)
        result = select_all_memories(Strategy.ALL, 42, 3, self.storage)
        self.assertEqual(self.storage.all_calls, [(42, 3)])
        self.assertEqual(self.storage.relevant_calls, [])
        self.assertEqual(self.storage.seen_calls, [])
        self.assertIs(result, self.records)
        self.assertEqual(result, before)
        self.assertEqual([m["memory_id"] for m in result], list(range(1, 17)))
        for actual, original in zip(result, self.records):
            self.assertIs(actual, original)
            self.assertIs(actual["extension"], original["extension"])

    def test_selective_returns_fixed_10_without_reranking_or_other_queries(self):
        before = deepcopy(self.selected)
        result = select_selective_memories(Strategy.SELECTIVE, 42, 3,
                                          self.request, self.storage)
        self.assertEqual(len(self.storage.relevant_calls), 1)
        user, session, request, k = self.storage.relevant_calls[0]
        self.assertEqual((user, session, k), (42, 3, 10))
        self.assertIs(request, self.request)
        self.assertEqual(self.storage.all_calls, [])
        self.assertEqual(self.storage.seen_calls, [])
        self.assertIs(result, self.selected)
        self.assertEqual(len(result), 10)
        self.assertEqual(result, before)
        for actual, original in zip(result, self.selected):
            self.assertIs(actual, original)

    def test_selective_does_not_append_omitted_negative_or_short_memories(self):
        # A shorter preset response must remain shorter than k. IDs 2 and 13
        # demonstrate omitted short-term and negative records respectively.
        preset = self.selected[:4]
        storage = ComparisonRetrieval(self.records, preset)
        result = select_selective_memories("selective", 42, 3, self.request, storage)
        self.assertEqual(self.records[1]["layer"], "short")
        self.assertEqual(self.records[12]["sentiment"], "dislike")
        self.assertIs(result, preset)
        self.assertEqual([m["memory_id"] for m in result], [15, 3, 10, 1])
        self.assertEqual(len(result), 4)
        self.assertEqual(len(storage.relevant_calls), 1)
        self.assertEqual(storage.relevant_calls[0][3], 10)
        self.assertEqual(storage.all_calls, [])
        self.assertEqual(storage.seen_calls, [])

    def test_same_request_and_source_data_remain_unchanged_across_strategies(self):
        request_before = deepcopy(self.request)
        all_before = deepcopy(self.records)
        selected_before = deepcopy(self.selected)
        no_result = select_no_memories("no", self.message, self.request)
        # All's accepted signature has no current_request: the surrounding
        # comparison keeps the same request, without changing that API.
        all_result = select_all_memories("all", 42, 3, self.storage)
        selective_result = select_selective_memories("selective", 42, 3,
                                                    self.request, self.storage)
        self.assertEqual(self.request, request_before)
        self.assertEqual(self.records, all_before)
        self.assertEqual(self.selected, selected_before)
        self.assertEqual([len(no_result), len(all_result), len(selective_result)], [0, 16, 10])
        self.assertEqual(len(self.storage.all_calls), 1)
        self.assertEqual(len(self.storage.relevant_calls), 1)
        self.assertEqual(self.storage.seen_calls, [])

    def test_switching_strategies_does_not_contaminate_prior_results(self):
        all_result = select_all_memories("all", 42, 3, self.storage)
        all_before = deepcopy(all_result)
        selected_result = select_selective_memories("selective", 42, 3,
                                                   self.request, self.storage)
        selected_before = deepcopy(selected_result)
        no_result = select_no_memories("no", self.message, self.request)
        self.assertIsNot(all_result, selected_result)
        self.assertIsNot(no_result, all_result)
        self.assertIsNot(no_result, selected_result)
        self.assertEqual(all_result, all_before)
        self.assertEqual(selected_result, selected_before)
        self.assertEqual(no_result, [])
        self.assertEqual(self.storage.seen_calls, [])
        # No defensive-copy guarantee is claimed: All/Selective intentionally
        # preserve storage objects. Callers must not mutate returned records.


    def test_duplicate_records_are_preserved_by_all_and_selective(self):
        self.records.append(self.records[0])
        # Keep the preset within k while including the identical object twice.
        self.selected[-1] = self.selected[0]
        all_before = deepcopy(self.records)
        selected_before = deepcopy(self.selected)
        request_before = deepcopy(self.request)
        all_result = select_all_memories("all", 42, 3, self.storage)
        selected_result = select_selective_memories("selective", 42, 3,
                                                   self.request, self.storage)
        self.assertIs(all_result, self.records)
        self.assertEqual(len(all_result), 17)
        self.assertIs(all_result[0], all_result[-1])
        self.assertIs(selected_result, self.selected)
        self.assertEqual(len(selected_result), 10)
        self.assertIs(selected_result[0], selected_result[-1])
        self.assertEqual(all_result, all_before)
        self.assertEqual(selected_result, selected_before)
        self.assertEqual(self.request, request_before)
        self.assertEqual(self.storage.all_calls, [(42, 3)])
        self.assertEqual(len(self.storage.relevant_calls), 1)
        self.assertIs(self.storage.relevant_calls[0][2], self.request)
        self.assertEqual(self.storage.relevant_calls[0][3], 10)
        self.assertEqual(self.storage.seen_calls, [])

    def test_all_six_execution_orders_preserve_inputs_and_prior_results(self):
        from itertools import permutations

        request_before = deepcopy(self.request)
        all_before = deepcopy(self.records)
        selected_before = deepcopy(self.selected)
        original_records = list(self.records)
        original_selected = list(self.selected)
        scores_before = [m["score"] for m in self.selected]
        reasons_before = [m["match_reason"] for m in self.selected]
        orders = list(permutations(("no", "all", "selective")))
        self.assertEqual(len(orders), 6)
        for order in orders:
            with self.subTest(order=order):
                storage = ComparisonRetrieval(self.records, self.selected)
                results = {}
                for strategy in order:
                    calls_before = (len(storage.all_calls), len(storage.relevant_calls))
                    if strategy == "no":
                        results[strategy] = select_no_memories("no", self.message, self.request)
                        self.assertEqual(results[strategy], [])
                        expected_calls = calls_before
                    elif strategy == "all":
                        results[strategy] = select_all_memories("all", 42, 3, storage)
                        self.assertIs(results[strategy], self.records)
                        expected_calls = (calls_before[0] + 1, calls_before[1])
                    else:
                        results[strategy] = select_selective_memories(
                            "selective", 42, 3, self.request, storage)
                        self.assertIs(results[strategy], self.selected)
                        self.assertEqual(storage.relevant_calls[-1][:2], (42, 3))
                        self.assertIs(storage.relevant_calls[-1][2], self.request)
                        self.assertEqual(storage.relevant_calls[-1][3], 10)
                        expected_calls = (calls_before[0], calls_before[1] + 1)
                    self.assertEqual((len(storage.all_calls), len(storage.relevant_calls)),
                                     expected_calls)
                    self.assertEqual(storage.seen_calls, [])
                    # Verify after every call, including all earlier outputs.
                    self.assertEqual(self.request, request_before)
                    self.assertEqual(self.records, all_before)
                    self.assertEqual(self.selected, selected_before)
                    self.assertEqual([m["score"] for m in self.selected], scores_before)
                    self.assertEqual([m["match_reason"] for m in self.selected], reasons_before)
                    for result_strategy, result in results.items():
                        expected = {"no": [], "all": all_before,
                                    "selective": selected_before}[result_strategy]
                        self.assertEqual(result, expected)
                    for actual, original in zip(self.records, original_records):
                        self.assertIs(actual, original)
                    for actual, original in zip(self.selected, original_selected):
                        self.assertIs(actual, original)
                self.assertEqual(storage.all_calls, [(42, 3)])
                self.assertEqual(len(storage.relevant_calls), 1)
                self.assertEqual([len(results[s]) for s in ("no", "all", "selective")],
                                 [0, 16, 10])
                self.assertIsNot(results["no"], results["all"])
                self.assertIsNot(results["no"], results["selective"])
                self.assertIsNot(results["all"], results["selective"])

if __name__ == "__main__":
    unittest.main()