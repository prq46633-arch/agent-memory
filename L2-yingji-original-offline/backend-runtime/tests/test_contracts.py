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
            "memory_id": 12, "user_id": 7, "movie_year": None, "about": "self", "layer": "long",
            "type": "movie", "value": "arrival", "movie_title": "Arrival",
            "movie_id": None, "seen": "unknown", "sentiment": "like",
            "confidence": 0.75, "status": "active",
            "source_text": "I like Arrival", "session_id": 3,
            "created_at": "2026-10-09T08:00:00Z",
            "updated_at": "2026-10-09T08:30:00Z",
            "last_used_at": "2026-10-09T09:00:00Z",
        }
        self.assertEqual(memory["memory_id"], 12)
        self.assertIsNone(memory["movie_id"])
        self.assertEqual(memory["movie_title"], "Arrival")
        hints = get_type_hints(Memory)
        self.assertIs(hints["memory_id"], int)
        self.assertEqual(hints["movie_id"], int | None)
        self.assertEqual(hints["movie_title"], str | None)
        self.assertIn("movie_id", Memory.__required_keys__)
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
        for method in (MemoryRetrieval.get_all_memories, MemoryRetrieval.get_relevant_memories):
            self.assertIs(get_type_hints(method)["user_id"], int)
            self.assertIs(get_type_hints(method)["session_id"], int)
        relevant_sig.bind(object(), 1, 3, {})
        relevant_sig.bind(object(), user_id=1, session_id=3, current_request={}, k=5)
        self.assertEqual(get_type_hints(MemoryRetrieval.get_all_memories)["return"], list[Memory])
        self.assertEqual(get_type_hints(MemoryRetrieval.get_relevant_memories)["return"], list[RelevantMemory])


    def test_team_confirmed_memory_fields_are_required_with_exact_types(self):
        expected = {"source_text": str | None, "session_id": int | None, "created_at": str,
                    "updated_at": str, "last_used_at": str | None, "user_id": int, "movie_year": int | None}
        hints = get_type_hints(Memory)
        for field, field_type in expected.items():
            with self.subTest(field=field):
                self.assertEqual(hints[field], field_type)
                self.assertIn(field, Memory.__required_keys__)
        original_fields = {"memory_id", "about", "layer", "type", "value",
                           "movie_title", "movie_id", "seen", "sentiment",
                           "confidence", "status"}
        self.assertTrue(original_fields.issubset(hints))

    def test_relevant_memory_inherits_every_memory_field_unchanged(self):
        memory_hints = get_type_hints(Memory)
        relevant_hints = get_type_hints(RelevantMemory)
        for field, field_type in memory_hints.items():
            with self.subTest(field=field):
                self.assertEqual(relevant_hints[field], field_type)
        self.assertTrue(Memory.__required_keys__.issubset(RelevantMemory.__required_keys__))
        self.assertIn("movie_id", RelevantMemory.__required_keys__)

    def test_complete_nonmovie_memory_represents_nullable_storage_values(self):
        memory: Memory = {
            "memory_id": 1, "user_id": 7, "about": "self", "layer": "long",
            "type": "genre", "value": "comedy", "movie_id": None,
            "movie_title": None, "movie_year": None, "seen": "unknown",
            "sentiment": "like", "confidence": 0.6, "status": "active",
            "source_text": None, "session_id": None,
            "created_at": "2026-10-16T08:00:00Z",
            "updated_at": "2026-10-16T08:00:00Z", "last_used_at": None,
        }
        self.assertEqual(set(memory), set(get_type_hints(Memory)))
        self.assertEqual(set(memory), Memory.__required_keys__)
        self.assertEqual(Memory.__optional_keys__, frozenset())
        for key in ("movie_id", "movie_title", "movie_year", "source_text",
                    "session_id", "last_used_at"):
            self.assertIsNone(memory[key])
        relevant: RelevantMemory = dict(memory, score=0.5, match_reason="fixture")
        for key in memory:
            self.assertEqual(relevant[key], memory[key])
        self.assertEqual(relevant["score"], 0.5)
        self.assertEqual(relevant["match_reason"], "fixture")

if __name__ == "__main__":
    unittest.main()