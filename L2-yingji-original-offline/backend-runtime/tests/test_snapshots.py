"""Offline snapshot and history DTO checks; no real dependencies."""
from copy import deepcopy
from datetime import datetime
import json
import unittest
from unittest.mock import patch

from strategy_recommendation.contracts import Strategy
from strategy_recommendation.snapshots import (
    SnapshotConsistencyError, build_assistant_snapshot, parse_assistant_snapshot, project_history_message,
)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.cards = [{"movie_id": 2, "title": "电影二", "year": 2000, "genres": ["Drama"],
                       "reason": "符合需求", "used_memory_ids": [7]},
                      {"movie_id": 1, "title": "电影一", "year": None, "genres": [],
                       "reason": "另一选择", "used_memory_ids": []}]
        self.meta = build_assistant_snapshot("all", self.cards)
        self.message = {"message_id": 1, "session_id": 3, "turn_id": 2, "role": "assistant",
                        "text": "保存的回复", "created_at": "2026-10-22T08:00:00Z", "meta": self.meta}

    def test_v1_round_trip_and_order(self):
        result = parse_assistant_snapshot(self.meta)
        self.assertEqual(result, {"strategy": "all", "snapshot_status": "complete", "recommendations": self.cards})
        self.assertEqual(self.meta["snapshot_version"], 1)

    def test_all_strategies_and_enum(self):
        for strategy in ("no", "all", "selective", Strategy.NO):
            cards = deepcopy(self.cards)
            if strategy == "no":
                for c in cards: c["used_memory_ids"] = []
            with self.subTest(strategy=strategy):
                self.assertEqual(parse_assistant_snapshot(build_assistant_snapshot(strategy, cards))["snapshot_status"], "complete")

    def test_empty_recommendations_are_complete(self):
        self.assertEqual(parse_assistant_snapshot(build_assistant_snapshot("no", []))["recommendations"], [])

    def test_unknown_year_and_empty_genres_preserved(self):
        card = parse_assistant_snapshot(self.meta)["recommendations"][1]
        self.assertIsNone(card["year"])
        self.assertEqual(card["genres"], [])

    def test_invalid_strategy(self):
        for value in (None, True, "ALL", "other", []):
            with self.subTest(value=value), self.assertRaises(SnapshotConsistencyError):
                build_assistant_snapshot(value, [])

    def test_no_cannot_have_memory_references(self):
        with self.assertRaises(SnapshotConsistencyError): build_assistant_snapshot("no", self.cards)
        self.assertEqual(parse_assistant_snapshot(dict(self.meta, strategy="no"))["snapshot_status"], "invalid")

    def test_missing_card_fields_rejected(self):
        for key in self.cards[0]:
            card = deepcopy(self.cards[0]); del card[key]
            with self.subTest(key=key), self.assertRaises(SnapshotConsistencyError):
                build_assistant_snapshot("all", [card])

    def test_extra_card_or_meta_fields_rejected(self):
        with self.assertRaises(SnapshotConsistencyError):
            build_assistant_snapshot("all", [dict(self.cards[0], secret="omit")])
        self.assertEqual(parse_assistant_snapshot(dict(self.meta, usage_feedback_status="confirmed"))["snapshot_status"], "invalid")

    def test_invalid_card_types(self):
        for fields in ({"movie_id": True}, {"year": True}, {"genres": "Drama"}, {"title": None},
                       {"reason": " "}, {"used_memory_ids": [True]}, {"used_memory_ids": [7, 7]}):
            with self.subTest(fields=fields), self.assertRaises(SnapshotConsistencyError):
                build_assistant_snapshot("all", [dict(self.cards[0], **fields)])

    def test_duplicate_movie_rejected(self):
        with self.assertRaises(SnapshotConsistencyError): build_assistant_snapshot("all", [self.cards[0]] * 2)

    def test_invalid_version_values(self):
        for version in (True, None, 0, -1, 1.0, "1"):
            with self.subTest(version=version):
                self.assertEqual(parse_assistant_snapshot(dict(self.meta, snapshot_version=version))["snapshot_status"], "invalid")

    def test_unknown_positive_version_is_unsupported(self):
        result = parse_assistant_snapshot(dict(self.meta, snapshot_version=2))
        self.assertEqual(result["snapshot_status"], "unsupported")
        self.assertIsNone(result["recommendations"])

    def test_legacy_recommendations_do_not_fabricate_movie_fields(self):
        rec = {k: self.cards[0][k] for k in ("movie_id", "reason", "used_memory_ids")}
        result = parse_assistant_snapshot({"strategy": "all", "recommendations": [rec]})
        self.assertEqual(result["snapshot_status"], "legacy")
        self.assertEqual(result["recommendations"], [rec])
        self.assertNotIn("title", result["recommendations"][0])
        self.assertNotIn("year", result["recommendations"][0])
        self.assertNotIn("genres", result["recommendations"][0])

    def test_legacy_full_cards_and_empty_list_still_marked_legacy(self):
        for cards in (self.cards, []):
            self.assertEqual(parse_assistant_snapshot({"strategy": "all", "recommendations": cards})["snapshot_status"], "legacy")

    def test_invalid_legacy_is_not_empty_success(self):
        for value in (None, "bad", [{}], [{"movie_id": 1, "reason": "x", "used_memory_ids": "bad"}]):
            result = parse_assistant_snapshot({"strategy": "all", "recommendations": value})
            self.assertEqual(result["snapshot_status"], "invalid")
            self.assertIsNone(result["recommendations"])

    def test_missing_meta(self):
        self.assertEqual(parse_assistant_snapshot(None), {"strategy": None, "snapshot_status": "missing", "recommendations": None})

    def test_unknown_or_invalid_format(self):
        for value, status in (({}, "unsupported"), ({"other": 1}, "unsupported"), ([], "invalid"), ("{}", "invalid")):
            with self.subTest(value=value):
                result = parse_assistant_snapshot(value)
                self.assertEqual(result["snapshot_status"], status)
                self.assertIsNone(result["recommendations"])

    def test_v1_missing_top_level_fields(self):
        for key in ("strategy", "recommendations"):
            value = deepcopy(self.meta); del value[key]
            self.assertEqual(parse_assistant_snapshot(value)["snapshot_status"], "invalid")

    def test_assistant_history_preserves_message_fields(self):
        result = project_history_message(self.message)
        for key in ("message_id", "session_id", "turn_id", "role", "text", "created_at"):
            self.assertEqual(result[key], self.message[key])
        self.assertEqual(result["snapshot_status"], "complete")
        self.assertNotIn("meta", result)
        self.assertNotIn("status", result)

    def test_user_history_ignores_meta(self):
        result = project_history_message(dict(self.message, role="user"))
        self.assertIsNone(result["strategy"])
        self.assertIsNone(result["recommendations"])
        self.assertEqual(result["snapshot_status"], "missing")

    def test_legacy_history_downgrades(self):
        result = project_history_message(dict(self.message, meta={"strategy": "all", "recommendations": []}))
        self.assertEqual(result["snapshot_status"], "legacy")

    def test_created_at_preserved_as_exact_utc_string(self):
        self.assertEqual(project_history_message(self.message)["created_at"], "2026-10-22T08:00:00Z")
        for stamp in (None, datetime(2026, 10, 22), "2026-02-30T08:00:00Z", "2026-10-22T08:00:00+00:00", "2026-1-2T08:00:00Z"):
            with self.subTest(stamp=stamp), self.assertRaises(SnapshotConsistencyError):
                project_history_message(dict(self.message, created_at=stamp))

    def test_invalid_message_core_fields(self):
        for fields in ({"message_id": True}, {"session_id": 0}, {"turn_id": -1}, {"role": "system"}, {"text": None}):
            with self.subTest(fields=fields), self.assertRaises(SnapshotConsistencyError):
                project_history_message(dict(self.message, **fields))
        with self.assertRaises(SnapshotConsistencyError): project_history_message({})

    def test_inputs_and_nested_lists_are_independent(self):
        before = deepcopy((self.cards, self.meta, self.message))
        built = build_assistant_snapshot("all", self.cards)
        decoded = parse_assistant_snapshot(self.meta)
        history = project_history_message(self.message)
        for result in (built, decoded, history):
            result["recommendations"][0]["genres"].append("changed")
            result["recommendations"][0]["used_memory_ids"].append(999)
        self.assertEqual((self.cards, self.meta, self.message), before)
        legacy = {"strategy": "all", "recommendations": [{"movie_id": 1, "reason": "x", "used_memory_ids": [7]}]}
        parse_assistant_snapshot(legacy)["recommendations"][0]["used_memory_ids"].append(9)
        self.assertEqual(legacy["recommendations"][0]["used_memory_ids"], [7])

    def test_json_serialization_and_no_execution_receipts(self):
        for result in (self.meta, parse_assistant_snapshot(self.meta), project_history_message(self.message)):
            self.assertEqual(json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False)), result)
            for key in ("status", "write_status", "usage_feedback_status", "memory_write_result", "reply"):
                self.assertNotIn(key, result)

    def test_no_database_network_or_llm_calls(self):
        with patch("sqlite3.connect", side_effect=AssertionError("database")), \
             patch("socket.socket", side_effect=AssertionError("network")), \
             patch("strategy_recommendation.chat_turn.chat_turn", side_effect=AssertionError("model orchestration")):
            self.assertEqual(project_history_message(self.message)["snapshot_status"], "complete")
            self.assertEqual(parse_assistant_snapshot(build_assistant_snapshot("all", self.cards))["snapshot_status"], "complete")


if __name__ == "__main__":
    unittest.main()
