"""Small contract checks only; no storage or recommendation implementation."""

import inspect
import unittest
from typing import get_type_hints

from strategy_recommendation.contracts import (
    CurrentRequest, Memory, MemoryRetrieval, RelevantMemory, Strategy,
)


class ContractTests(unittest.TestCase):
    def test_strategy_wire_values(self):
        self.assertEqual([s.value for s in Strategy], ["no", "all", "selective"])
        for value in ("no", "all", "selective"):
            self.assertEqual(Strategy(value), value)
        for value in ("none", "ALL", "", "chat"):
            with self.assertRaises(ValueError):
                Strategy(value)

    def test_memory_projection_preserves_ids_and_null(self):
        memory: Memory = {
            "memory_id": 12, "about": "self", "layer": "long",
            "type": "movie", "value": "arrival", "movie_title": "Arrival",
            "movie_id": None, "seen": "unknown", "sentiment": "like",
            "confidence": 0.75, "status": "active",
        }
        self.assertEqual(memory["memory_id"], 12)
        self.assertIsNone(memory["movie_id"])
        self.assertEqual(memory["movie_title"], "Arrival")
        hints = get_type_hints(Memory)
        self.assertIs(hints["memory_id"], int)
        self.assertEqual(hints["movie_id"], int | None)
        self.assertEqual(hints["movie_title"], str | None)
        self.assertIn("movie_id", Memory.__optional_keys__)
        self.assertIn("memory_id", Memory.__required_keys__)

    def test_selective_return_extension_is_opaque(self):
        hints = get_type_hints(RelevantMemory)
        self.assertIs(hints["score"], object)
        self.assertIs(hints["match_reason"], str)
        self.assertIn("memory_id", hints)

    def test_current_request_is_passed_without_conversion(self):
        payload = {
            "genres": ["comedy"], "styles": ["light"],
            "people": ["adam sandler"], "similar_to": ["inception"],
            "context": ["tonight"], "exclude_genres": ["horror"],
            "constraints": {"year_from": 1990, "year_to": 1999},
            "for_whom": ["self", "partner"],
        }
        request: CurrentRequest = payload
        self.assertIs(request, payload)
        self.assertEqual(request["constraints"], {"year_from": 1990, "year_to": 1999})

    def test_call_signatures_match_08(self):
        all_sig = inspect.signature(MemoryRetrieval.get_all_memories)
        relevant_sig = inspect.signature(MemoryRetrieval.get_relevant_memories)
        self.assertEqual(list(all_sig.parameters), ["self", "user_id", "session_id"])
        self.assertEqual(list(relevant_sig.parameters),
                         ["self", "user_id", "session_id", "current_request", "k"])
        self.assertEqual(relevant_sig.parameters["k"].default, 10)
        relevant_sig.bind(object(), 1, 3, {})
        relevant_sig.bind(object(), user_id=1, session_id=3, current_request={}, k=5)
        self.assertEqual(get_type_hints(MemoryRetrieval.get_all_memories)["return"], list[Memory])
        self.assertEqual(get_type_hints(MemoryRetrieval.get_relevant_memories)["return"], list[RelevantMemory])


if __name__ == "__main__":
    unittest.main()