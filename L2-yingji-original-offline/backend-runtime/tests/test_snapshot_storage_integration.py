"""Real SQLite snapshot round trips; all databases live in temporary directories.

Manual round trips use fixed validator authorization. Additional tests exercise
real chat_turn with offline movie/extraction/generation dependencies.
"""

from contextlib import ExitStack
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from storage_memory.db import open_db
from storage_memory.store import MemoryStore
from strategy_recommendation.dto import collect_used_memory_ids, project_recommendation_cards
from strategy_recommendation.snapshots import (
    build_assistant_snapshot, parse_assistant_snapshot, project_history_message,
)
from strategy_recommendation.validation import validate_recommendations


class SnapshotStorageIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="snapshot_storage_")
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "snapshots.db"
        self.conn = open_db(str(self.path))
        self.addCleanup(self.conn.close)
        self.store = MemoryStore(self.conn)
        self.user_id = 7
        self.sid = self.store.start_session(self.user_id)
        self.movies = [
            {"movie_id": 42, "title": "电影甲", "year": None, "genres": []},
            {"movie_id": 84, "title": "电影乙", "year": 2001, "genres": ["Drama"]},
        ]
        self.recommendations = validate_recommendations(
            {"recommendations": [
                {"movie_id": 84, "reason": "符合当前需求", "used_memory_ids": [7, 9]},
                {"movie_id": 42, "reason": "另一个选择", "used_memory_ids": [7]},
            ]}, strategy="selective", candidates=self.movies,
            memories=[{"memory_id": 7}, {"memory_id": 9}])
        self.cards = project_recommendation_cards(self.recommendations, self.movies)
        self.meta = build_assistant_snapshot("selective", self.cards)
        self.reply = "1. 电影乙：符合当前需求。\n2. 电影甲：另一个选择。"

    def save_pair(self, meta, turn_id=1, text=None):
        self.store.append_message(self.user_id, self.sid, turn_id, "user", "推荐电影")
        return self.store.append_message(self.user_id, self.sid, turn_id, "assistant",
                                         self.reply if text is None else text, meta=meta)

    def read_history(self):
        return [project_history_message(m) for m in self.store.get_messages(self.user_id, self.sid)]

    def assert_real_message(self, message):
        for field in ("message_id", "session_id", "turn_id"):
            self.assertIs(type(message[field]), int)
            self.assertGreater(message[field], 0)
        self.assertEqual(message["session_id"], self.sid)
        stamp = message["created_at"]
        self.assertIsInstance(stamp, str)
        self.assertEqual(datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").strftime("%Y-%m-%dT%H:%M:%SZ"), stamp)
        self.assertEqual(json.loads(json.dumps(message, ensure_ascii=False)), message)

    def test_complete_snapshot_round_trip_with_real_default_clock(self):
        before = deepcopy((self.cards, self.meta))
        saved = self.save_pair(self.meta)
        self.assertFalse(saved["duplicate"])
        messages = self.store.get_messages(self.user_id, self.sid)
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
        self.assertIsNone(messages[0]["meta"])
        self.assertEqual(messages[1]["meta"], self.meta)
        self.assertIsInstance(messages[1]["meta"], dict)
        parsed = parse_assistant_snapshot(messages[1]["meta"])
        history = self.read_history()
        assistant = history[1]
        self.assertEqual(assistant["text"], self.reply)
        self.assertEqual(assistant["strategy"], "selective")
        self.assertEqual(assistant["snapshot_status"], "complete")
        self.assertEqual(assistant["recommendations"], self.cards)
        self.assertEqual(parsed["recommendations"], self.cards)
        self.assertEqual([c["movie_id"] for c in assistant["recommendations"]], [84, 42])
        refs = [{k: c[k] for k in ("movie_id", "reason", "used_memory_ids")} for c in assistant["recommendations"]]
        self.assertEqual(collect_used_memory_ids(refs), collect_used_memory_ids(self.recommendations))
        self.assertEqual(collect_used_memory_ids(refs), [7, 9])
        self.assertIsNone(assistant["recommendations"][1]["year"])
        self.assertEqual(assistant["recommendations"][1]["genres"], [])
        self.assertEqual(assistant["message_id"], saved["message"]["message_id"])
        self.assertEqual(assistant["turn_id"], 1)
        for message in history:
            self.assert_real_message(message)
        self.assertEqual(history[0]["snapshot_status"], "missing")
        self.assertIsNone(history[0]["strategy"])
        self.assertEqual((self.cards, self.meta), before)

    def test_close_and_reopen_recovers_identical_history_without_cached_objects(self):
        self.save_pair(self.meta)
        expected = deepcopy(self.read_history())
        self.assertFalse(self.conn.in_transaction)
        old = self.conn
        old.close()
        with self.assertRaises(sqlite3.ProgrammingError): old.execute("SELECT 1")
        self.conn = open_db(str(self.path))
        self.addCleanup(self.conn.close)
        self.store = MemoryStore(self.conn)
        # Corrupt only local source objects: persisted content must be independent.
        self.meta["recommendations"].clear()
        self.cards.clear()
        self.assertEqual(self.read_history(), expected)
        self.assertIsNot(self.conn, old)

    def test_empty_snapshot_is_complete_not_missing(self):
        self.save_pair(build_assistant_snapshot("no", []))
        result = self.read_history()[1]
        self.assertEqual(result["snapshot_status"], "complete")
        self.assertEqual(result["recommendations"], [])
        self.assertEqual(result["strategy"], "no")

    def test_legacy_meta_preserves_only_existing_information(self):
        legacy = {"strategy": "selective", "recommendations": [
            {"movie_id": 42, "reason": "旧推荐理由", "used_memory_ids": [7]}]}
        self.save_pair(legacy)
        result = self.read_history()[1]
        self.assertEqual(result["snapshot_status"], "legacy")
        self.assertEqual(result["recommendations"], legacy["recommendations"])
        self.assertEqual(set(result["recommendations"][0]), {"movie_id", "reason", "used_memory_ids"})

    def test_missing_and_semantically_invalid_meta_remain_distinct(self):
        self.save_pair(None, turn_id=1)
        invalid = {"snapshot_version": 1, "strategy": "selective", "recommendations": "not a list"}
        self.save_pair(invalid, turn_id=2)
        assistants = [m for m in self.read_history() if m["role"] == "assistant"]
        self.assertEqual([m["snapshot_status"] for m in assistants], ["missing", "invalid"])
        self.assertTrue(all(m["recommendations"] is None for m in assistants))

    def test_duplicate_message_retains_first_snapshot_not_http_idempotency(self):
        original = self.save_pair(self.meta)
        alternate = build_assistant_snapshot("no", [])
        repeated = self.store.append_message(self.user_id, self.sid, 1, "assistant", self.reply, meta=alternate)
        self.assertTrue(repeated["duplicate"])
        self.assertEqual(repeated["message"], original["message"])
        self.assertEqual(repeated["message"]["meta"], self.meta)
        self.assertEqual(self.read_history()[1]["recommendations"], self.cards)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM messages").fetchone()[0], 2)

    def test_ended_session_history_still_restores_saved_snapshot(self):
        self.save_pair(self.meta)
        expected = self.read_history()
        self.store.end_session(self.user_id, self.sid)
        self.assertEqual(self.read_history(), expected)
        self.assertEqual(self.read_history()[1]["snapshot_status"], "complete")

    def test_round_trip_needs_no_network_movie_search_or_orchestrator(self):
        with patch("socket.socket", side_effect=AssertionError("network access")), \
             patch("movie_matcher.search_movies", side_effect=AssertionError("movie search")), \
             patch("strategy_recommendation.chat_turn.chat_turn", side_effect=AssertionError("LLM orchestration")):
            self.save_pair(self.meta)
            self.assertEqual(self.read_history()[1]["recommendations"], self.cards)

    def test_real_chat_turn_v1_snapshot_survives_reopen_without_services(self):
        from strategy_recommendation.adapters.storage import StorageAdapter
        from strategy_recommendation.chat_turn import chat_turn
        class Extractor:
            calls = 0
            def extract(inner, *, message):
                inner.calls += 1
                return {"status": "empty", "source_text": message, "candidates": [], "current_request": {}}
        class Movies:
            calls = 0
            def search_movies(inner, genres=None, exclude_genres=None, year_from=None, year_to=None, limit=10, seed=None):
                inner.calls += 1
                return deepcopy(self.movies)
        class Generator:
            calls = 0
            def generate(inner, *, system_prompt, user_prompt):
                inner.calls += 1
                return {"recommendations": [dict(r, used_memory_ids=[]) for r in self.recommendations]}
        ex, movies, generator = Extractor(), Movies(), Generator()
        result = chat_turn(user_id=self.user_id, session_id=self.sid, turn_id=1, message="推荐电影",
                           strategy="no", storage=StorageAdapter(self.store), movies=movies,
                           extractor=ex, recommender=generator)
        self.assertEqual(result["status"], "success")
        expected = project_recommendation_cards(result["recommendations"], self.movies)
        self.assertEqual(result["recommendation_cards"], expected)
        for rec in result["recommendations"]:
            self.assertEqual(set(rec), {"movie_id", "reason", "used_memory_ids"})
        saved = self.store.get_messages(self.user_id, self.sid)[1]
        self.assertEqual(saved["meta"], build_assistant_snapshot("no", expected))
        old = self.conn; old.close()
        with self.assertRaises(sqlite3.ProgrammingError): old.execute("SELECT 1")
        self.conn = open_db(str(self.path)); self.addCleanup(self.conn.close)
        self.store = MemoryStore(self.conn)
        with patch.object(ex, "extract", side_effect=AssertionError("extract again")), \
             patch.object(movies, "search_movies", side_effect=AssertionError("search again")), \
             patch.object(generator, "generate", side_effect=AssertionError("generate again")):
            restored = self.read_history()[1]
        self.assertEqual(restored["snapshot_status"], "complete")
        self.assertEqual(restored["strategy"], result["strategy"])
        self.assertEqual(restored["text"], result["reply"])
        self.assertEqual(restored["recommendations"], expected)
        self.assertEqual(restored["recommendations"], result["recommendation_cards"])
        self.assertEqual([c["movie_id"] for c in restored["recommendations"]], [84, 42])
        self.assertEqual((ex.calls, movies.calls, generator.calls), (1, 1, 1))
        self.assertNotIn("usage_feedback_status", saved["meta"])
        self.assertNotIn("write_status", saved["meta"])

    def test_controlled_exception_closes_connection_and_cleans_temp_directory(self):
        root, conn = None, None
        with self.assertRaisesRegex(RuntimeError, "controlled cleanup"):
            with ExitStack() as stack:
                root = Path(stack.enter_context(TemporaryDirectory(prefix="snapshot_cleanup_")))
                conn = open_db(str(root / "temporary.db"))
                stack.callback(conn.close)
                store = MemoryStore(conn)
                sid = store.start_session(7)
                store.append_message(7, sid, 1, "assistant", self.reply, meta=self.meta)
                self.assertEqual(project_history_message(store.get_messages(7, sid)[0])["snapshot_status"], "complete")
                raise RuntimeError("controlled cleanup")
        self.assertFalse(root.exists())
        with self.assertRaises(sqlite3.ProgrammingError): conn.execute("SELECT 1")


if __name__ == "__main__":
    unittest.main()
