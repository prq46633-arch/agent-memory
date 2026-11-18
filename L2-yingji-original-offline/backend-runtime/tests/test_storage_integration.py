"""Real SQLite integration of the working-tree storage module and module 4.

Every test owns a temporary database file and closes connections before cleanup.
No FakeStore, movie matcher, LLM or project database is used.
"""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import get_args, get_type_hints
import unittest

from storage_memory.config import MemoryConfig
from storage_memory.db import open_db
from storage_memory.store import MemoryStore, MemoryStoreError
from strategy_recommendation.adapters.storage import StorageAdapter
from strategy_recommendation.contracts import Memory


def candidate(value="comedy", **fields):
    result = {
        "intent": "assert", "about": "self", "layer": "long", "type": "genre",
        "value": value, "seen": "unknown", "sentiment": "like",
        "strength": "medium", "evidence": f"I like {value}",
    }
    result.update(fields)
    return result


class StorageIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="module4_storage_integration_")
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "memory.db"
        self.conn = open_db(str(self.db_path))
        # Cleanups are LIFO, so close precedes directory removal even on failure.
        self.addCleanup(self.conn.close)
        self.now = "2026-10-16T08:00:00Z"
        # A smaller provider default proves the adapter explicitly forwards k.
        self.store = MemoryStore(self.conn, config=MemoryConfig(default_k=1),
                                 clock=lambda: self.now)
        self.adapter = StorageAdapter(self.store)
        self.user_id = 7
        self.session_id = self.store.start_session(self.user_id)

    def write(self, turn_id, candidates, *, user_id=None, session_id=None):
        user = self.user_id if user_id is None else user_id
        session = self.session_id if session_id is None else session_id
        payload = {
            "status": "ok", "source_text": f"user {user} turn {turn_id}: preferences",
            "candidates": candidates, "current_request": {"genres": ["comedy"]},
            "request_source": "current_message",
        }
        before = deepcopy(payload)
        result = self.adapter.apply_candidates(user, session, turn_id, payload)
        self.assertEqual(payload, before)
        return result

    def assert_memory_contract(self, record):
        hints = get_type_hints(Memory)
        self.assertTrue(Memory.__required_keys__.issubset(record))
        for key in ("memory_id", "user_id"):
            self.assertIs(type(record[key]), int)
        for key in ("movie_id", "movie_year", "session_id"):
            self.assertTrue(record[key] is None or type(record[key]) is int, key)
        for key in ("movie_title", "source_text", "last_used_at"):
            self.assertTrue(record[key] is None or isinstance(record[key], str), key)
        for key in ("value", "created_at", "updated_at"):
            self.assertIsInstance(record[key], str)
        for key in ("about", "layer", "type", "seen", "sentiment", "status"):
            self.assertIn(record[key], get_args(hints[key]))
        self.assertIsInstance(record["confidence"], (float, int))

    def test_real_file_initialization_and_session_creation(self):
        self.assertTrue(self.db_path.is_file())
        self.assertNotEqual(str(self.db_path), ":memory:")
        row = self.conn.execute("SELECT * FROM sessions WHERE session_id=?",
                                (self.session_id,)).fetchone()
        self.assertEqual(row["user_id"], self.user_id)
        self.assertIsNone(row["ended_at"])
        self.assertEqual(self.conn.execute("SELECT user_id FROM users").fetchone()[0], 7)

    def test_apply_persists_changes_visible_from_another_connection(self):
        result = self.write(1, [candidate()])
        self.assertFalse(result["duplicate"])
        self.assertEqual([change["op"] for change in result["changes"]], ["add"])
        mid = result["changes"][0]["memory_id"]
        other = open_db(str(self.db_path))
        try:
            row = other.execute("SELECT * FROM memories WHERE memory_id=?", (mid,)).fetchone()
            self.assertEqual((row["user_id"], row["value"], row["session_id"]),
                             (7, "comedy", self.session_id))
            self.assertEqual(other.execute("SELECT count(*) FROM memory_log").fetchone()[0], 1)
        finally:
            other.close()

    def test_same_turn_and_source_retry_does_not_repeat_write_or_reinforce(self):
        first = self.write(1, [candidate()])
        before = [dict(row) for row in self.conn.execute("SELECT * FROM memories")]
        again = self.write(1, [candidate()])
        self.assertTrue(again["duplicate"])
        self.assertEqual(again["changes"], first["changes"])
        self.assertEqual([dict(row) for row in self.conn.execute("SELECT * FROM memories")], before)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM memory_log").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM processed_turns").fetchone()[0], 1)

    def test_mixed_candidates_keep_valid_records_and_reject_invalid(self):
        result = self.write(1, [candidate("comedy"), candidate(value=123), candidate("drama")])
        self.assertEqual([c["op"] for c in result["changes"]], ["add", "rejected", "add"])
        self.assertEqual(result["changes"][1]["candidate_index"], 1)
        self.assertIsNone(result["changes"][1]["memory_id"])
        self.assertTrue(result["changes"][1]["reason"])
        self.assertEqual({row[0] for row in self.conn.execute("SELECT value FROM memories")},
                         {"comedy", "drama"})

    def test_all_returns_complete_persisted_contract_and_null_fields(self):
        self.write(1, [candidate(), candidate("drama", layer="short"),
                       candidate("dune", type="movie", layer="event", movie_title="Dune")])
        result = self.adapter.get_all_memories(7, self.session_id)
        direct = self.store.get_all_memories(7, self.session_id)
        self.assertEqual(result, direct)
        self.assertEqual(len(result), 3)
        for record in result:
            self.assert_memory_contract(record)
            persisted = self.conn.execute("SELECT * FROM memories WHERE memory_id=?",
                                          (record["memory_id"],)).fetchone()
            self.assertEqual(record, dict(persisted))
            self.assertNotIn("score", record)
            self.assertNotIn("match_reason", record)
            self.assertIn("movie_year", record)
            self.assertIsNone(record["movie_id"])
            self.assertIsNone(record["last_used_at"])
        nonmovie = next(m for m in result if m["type"] == "genre")
        self.assertIsNone(nonmovie["movie_title"])
        self.assertIsNone(nonmovie["movie_year"])

    def test_selective_uses_real_request_explicit_k_and_provider_order(self):
        self.write(1, [candidate(g) for g in ("comedy", "drama", "horror", "war")])
        request = {"genres": ["comedy"], "for_whom": ["self"]}
        before = deepcopy(request)
        default_result = self.adapter.get_relevant_memories(7, self.session_id, request)
        self.assertEqual(len(default_result), 4)  # Adapter k=10 overrides provider default=1.
        result = self.adapter.get_relevant_memories(7, self.session_id, request, k=2)
        self.assertEqual(len(result), 2)
        self.assertEqual(result, self.store.get_relevant_memories(7, self.session_id, request, k=2))
        self.assertEqual(request, before)
        for record in result:
            self.assert_memory_contract(record)
            self.assertIsInstance(record["score"], (float, int))
            self.assertIsInstance(record["match_reason"], str)
            self.assertTrue(record["match_reason"])

    def test_mark_used_updates_only_selected_real_memory(self):
        self.write(1, [candidate("comedy"), candidate("drama")])
        memories = self.adapter.get_all_memories(7, self.session_id)
        selected, untouched = memories[0]["memory_id"], memories[1]["memory_id"]
        self.assertTrue(all(m["last_used_at"] is None for m in memories))
        self.now = "2026-10-16T08:05:00Z"
        self.assertIsNone(self.adapter.mark_used(7, [selected]))
        after = {m["memory_id"]: m for m in self.adapter.get_all_memories(7, self.session_id)}
        self.assertEqual(after[selected]["last_used_at"], self.now)
        self.assertIsNone(after[untouched]["last_used_at"])
        for original in memories:
            other_fields = dict(after[original["memory_id"]])
            other_fields["last_used_at"] = original["last_used_at"]
            self.assertEqual(other_fields, original)

    def test_mark_used_missing_and_foreign_ids_fail_without_partial_updates(self):
        own = self.write(1, [candidate()])["changes"][0]["memory_id"]
        other_session = self.store.start_session(8)
        foreign = self.write(1, [candidate("drama")], user_id=8,
                             session_id=other_session)["changes"][0]["memory_id"]
        for invalid_id in (999999, foreign):
            with self.subTest(memory_id=invalid_id):
                with self.assertRaises(MemoryStoreError) as raised:
                    self.adapter.mark_used(7, [own, invalid_id])
                self.assertEqual(raised.exception.code, "memory_not_found")
                self.assertTrue(raised.exception.message)
                self.assertTrue(all(row[0] is None for row in
                                    self.conn.execute("SELECT last_used_at FROM memories")))

    def test_users_cannot_read_each_others_sessions_or_memories(self):
        self.write(1, [candidate("comedy")])
        other_session = self.store.start_session(8)
        self.write(1, [candidate("horror")], user_id=8, session_id=other_session)
        for user, session, expected in ((7, self.session_id, "comedy"), (8, other_session, "horror")):
            self.assertEqual({m["value"] for m in self.adapter.get_all_memories(user, session)}, {expected})
            self.assertEqual({m["user_id"] for m in self.adapter.get_relevant_memories(user, session, {})}, {user})
        for user, foreign_session in ((7, other_session), (8, self.session_id)):
            for method in ("all", "selective"):
                with self.subTest(user=user, method=method), self.assertRaises(MemoryStoreError) as raised:
                    if method == "all":
                        self.adapter.get_all_memories(user, foreign_session)
                    else:
                        self.adapter.get_relevant_memories(user, foreign_session, {})
                self.assertEqual(raised.exception.code, "session_not_found")

    def test_end_session_expires_short_and_retains_long_memory(self):
        self.write(1, [candidate("comedy", layer="short"), candidate("drama", layer="long")])
        self.now = "2026-10-16T08:10:00Z"
        changes = self.store.end_session(self.user_id, self.session_id)
        self.assertIn("expire", [c["op"] for c in changes])
        rows = {row["layer"]: dict(row) for row in self.conn.execute("SELECT * FROM memories")}
        self.assertEqual(rows["short"]["status"], "expired")
        self.assertEqual(rows["long"]["status"], "active")
        # Just-mentioned long memory need not decay; do not invent another rule.
        result = self.adapter.get_all_memories(7, self.session_id)
        self.assertEqual([m["memory_id"] for m in result], [rows["long"]["memory_id"]])
        self.assertTrue(self.conn.execute("SELECT ended_at FROM sessions WHERE session_id=?",
                                         (self.session_id,)).fetchone()[0])


    def test_messages_write_and_read_user_assistant_with_nested_meta(self):
        meta = {"strategy": "selective", "recommendations": [{"movie_id": 42}],
                "extension": {"tags": ["保留"]}}
        before = deepcopy(meta)
        user = self.adapter.append_message(self.user_id, self.session_id, 1, "user", "电影需求")
        assistant = self.adapter.append_message(self.user_id, self.session_id, 1, "assistant", "电影回复", meta)
        self.assertFalse(user["duplicate"])
        self.assertFalse(assistant["duplicate"])
        self.assertEqual(meta, before)
        result = self.adapter.get_messages(7, self.session_id)
        self.assertEqual(result, [user["message"], assistant["message"]])
        self.assertEqual([(m["role"], m["text"]) for m in result],
                         [("user", "电影需求"), ("assistant", "电影回复")])
        self.assertIsNone(result[0]["meta"])
        self.assertEqual(result[1]["meta"], meta)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM messages").fetchone()[0], 2)

    def test_message_duplicate_retains_first_meta(self):
        first = self.adapter.append_message(self.user_id, self.session_id, 1, "assistant", "same",
                                            {"strategy": "all", "nested": [1]})
        new_meta = {"strategy": "no", "nested": [2]}
        before = deepcopy(new_meta)
        again = self.adapter.append_message(self.user_id, self.session_id, 1, "assistant", "same", new_meta)
        self.assertTrue(again["duplicate"])
        self.assertEqual(again["message"], first["message"])
        self.assertEqual(again["message"]["meta"]["strategy"], "all")
        self.assertEqual(new_meta, before)
        self.assertEqual(self.adapter.get_messages(7, self.session_id), [first["message"]])

    def test_message_same_key_different_text_raises_turn_conflict(self):
        first = self.adapter.append_message(self.user_id, self.session_id, 1, "user", "original")
        with self.assertRaises(MemoryStoreError) as raised:
            self.adapter.append_message(self.user_id, self.session_id, 1, "user", "different")
        self.assertEqual(raised.exception.code, "turn_conflict")
        self.assertEqual(self.adapter.get_messages(7, self.session_id), [first["message"]])

    def test_message_last_n_counts_rounds_and_provider_orders_roles(self):
        for turn in (3, 1, 2):
            # Insertion order deliberately differs from the provider's order.
            self.adapter.append_message(self.user_id, self.session_id, turn, "assistant", f"answer {turn}")
            self.adapter.append_message(self.user_id, self.session_id, turn, "user", f"question {turn}")
        full = self.adapter.get_messages(7, self.session_id)
        self.assertEqual([(m["turn_id"], m["role"]) for m in full],
                         [(1, "user"), (1, "assistant"), (2, "user"),
                          (2, "assistant"), (3, "user"), (3, "assistant")])
        last_two = self.adapter.get_messages(7, self.session_id, last_n=2)
        self.assertEqual(last_two, full[2:])
        self.assertEqual(len(last_two), 4)
        self.assertEqual(self.adapter.get_messages(7, self.session_id, last_n=1), full[-2:])

    def test_messages_foreign_session_read_is_rejected(self):
        other_session = self.store.start_session(8)
        self.adapter.append_message(8, other_session, 1, "user", "private user 8")
        with self.assertRaises(MemoryStoreError) as raised:
            self.adapter.get_messages(7, other_session)
        self.assertEqual(raised.exception.code, "session_not_found")
        self.assertEqual(self.adapter.get_messages(7, self.session_id), [])
        self.assertEqual([m["text"] for m in self.adapter.get_messages(8, other_session)],
                         ["private user 8"])

    def test_adapter_start_creates_recognized_session_and_keeps_fresh_old_session(self):
        sid = self.adapter.start_session(7)
        self.assertIs(type(sid), int)
        self.assertNotEqual(sid, self.session_id)
        self.assertEqual(self.store.get_all_memories(7, sid), [])
        rows = {r["session_id"]: dict(r) for r in self.conn.execute("SELECT * FROM sessions")}
        self.assertEqual(rows[sid]["user_id"], 7)
        self.assertIsNone(rows[sid]["ended_at"])
        self.assertIsNone(rows[self.session_id]["ended_at"])

    def test_adapter_end_expires_short_and_preserves_just_mentioned_long(self):
        sid = self.adapter.start_session(7)
        self.write(1, [candidate("comedy", layer="short"), candidate("drama")], session_id=sid)
        self.now = "2026-10-16T08:10:00Z"
        changes = self.adapter.end_session(7, sid)
        self.assertIsInstance(changes, list)
        self.assertEqual([c["op"] for c in changes], ["expire"])
        rows = {r["layer"]: dict(r) for r in self.conn.execute("SELECT * FROM memories")}
        self.assertEqual(rows["short"]["status"], "expired")
        self.assertEqual(rows["long"]["status"], "active")
        self.assertEqual(self.adapter.get_all_memories(7, sid), [rows["long"]])

    def test_adapter_repeated_end_does_not_reprocess_or_touch_other_session(self):
        target = self.adapter.start_session(7)
        other = self.adapter.start_session(7)
        self.write(1, [candidate("comedy", layer="short")], session_id=target)
        self.write(1, [candidate("horror", layer="short")], session_id=other)
        other_before = self.adapter.get_all_memories(7, other)
        first = self.adapter.end_session(7, target)
        self.assertEqual([c["op"] for c in first], ["expire"])
        snapshot = [dict(r) for r in self.conn.execute("SELECT * FROM memories ORDER BY memory_id")]
        logs = self.conn.execute("SELECT count(*) FROM memory_log").fetchone()[0]
        self.assertEqual(self.adapter.end_session(7, target), [])
        self.assertEqual([dict(r) for r in self.conn.execute("SELECT * FROM memories ORDER BY memory_id")], snapshot)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM memory_log").fetchone()[0], logs)
        self.assertEqual(self.adapter.get_all_memories(7, other), other_before)
        self.assertIsNone(self.conn.execute("SELECT ended_at FROM sessions WHERE session_id=?", (other,)).fetchone()[0])

    def test_adapter_closed_session_rejects_writes_and_missing_end_reports_error(self):
        sid = self.adapter.start_session(7)
        self.adapter.end_session(7, sid)
        for operation in ("candidates", "message"):
            with self.subTest(operation=operation), self.assertRaises(MemoryStoreError) as raised:
                if operation == "candidates":
                    self.write(1, [candidate()], session_id=sid)
                else:
                    self.adapter.append_message(7, sid, 1, "user", "closed")
            self.assertEqual(raised.exception.code, "session_ended")
        with self.assertRaises(MemoryStoreError) as raised:
            self.adapter.end_session(7, 999999)
        self.assertEqual(raised.exception.code, "session_not_found")

    def test_adapter_session_end_does_not_affect_another_user(self):
        a = self.adapter.start_session(7)
        b = self.adapter.start_session(8)
        self.write(1, [candidate("comedy", layer="short")], session_id=a)
        self.write(1, [candidate("horror", layer="short"), candidate("drama")],
                   user_id=8, session_id=b)
        before = self.adapter.get_all_memories(8, b)
        self.adapter.end_session(7, a)
        self.assertEqual(self.adapter.get_all_memories(8, b), before)
        self.assertIsNone(self.conn.execute("SELECT ended_at FROM sessions WHERE session_id=?", (b,)).fetchone()[0])
        self.assertEqual(len(self.adapter.end_session(8, b)), 1)
        self.assertEqual([m["layer"] for m in self.adapter.get_all_memories(8, b)], ["long"])

    def test_adapter_start_leaves_provider_timeout_settlement_to_store(self):
        self.write(1, [candidate("comedy", layer="short")])
        b = self.adapter.start_session(8)
        self.now = "2026-10-16T08:31:00Z"
        new_session = self.adapter.start_session(7)
        self.assertNotEqual(new_session, self.session_id)
        old = self.conn.execute("SELECT ended_at,last_active_at FROM sessions WHERE session_id=?",
                                (self.session_id,)).fetchone()
        self.assertEqual(old["ended_at"], old["last_active_at"])
        self.assertEqual(self.adapter.get_all_memories(7, new_session), [])
        self.assertIsNone(self.conn.execute("SELECT ended_at FROM sessions WHERE session_id=?", (b,)).fetchone()[0])

    def test_adapter_foreign_message_write_rejected_without_side_effects(self):
        sid = self.adapter.start_session(8)
        first = self.adapter.append_message(8, sid, 1, "user", "private original")
        for ended in (False, True):
            if ended:
                self.adapter.end_session(8, sid)
            before = list(self.conn.iterdump())
            for turn, text in ((1, "private original"), (2, "intrusion")):
                with self.subTest(ended=ended, turn=turn):
                    with self.assertRaises(MemoryStoreError) as raised:
                        self.adapter.append_message(7, sid, turn, "user", text)
                    self.assertEqual(raised.exception.code, "session_not_found")
                    self.assertEqual(list(self.conn.iterdump()), before)
        self.assertEqual(self.adapter.get_messages(8, sid), [first["message"]])

    def test_adapter_foreign_end_rejected_without_state_memory_or_log_changes(self):
        sid = self.adapter.start_session(8)
        self.write(1, [candidate("comedy", layer="short"), candidate("drama")],
                   user_id=8, session_id=sid)
        for ended in (False, True):
            if ended:
                changes = self.adapter.end_session(8, sid)
                self.assertEqual([change["op"] for change in changes], ["expire"])
            before = list(self.conn.iterdump())
            with self.subTest(ended=ended):
                with self.assertRaises(MemoryStoreError) as raised:
                    self.adapter.end_session(7, sid)
                self.assertEqual(raised.exception.code, "session_not_found")
                self.assertEqual(list(self.conn.iterdump()), before)
        self.assertEqual(self.adapter.end_session(8, sid), [])

    def test_chat_turn_foreign_session_stops_at_real_transactional_ownership_check(self):
        from strategy_recommendation.chat_turn import chat_turn
        class ForbiddenDependencies:
            def __getattr__(self, name):
                raise AssertionError("unexpected dependency call: " + name)
        dependency = ForbiddenDependencies()
        sid = self.adapter.start_session(8)
        for strategy in ("no", "all"):
            before = list(self.conn.iterdump())
            result = chat_turn(user_id=7, session_id=sid, turn_id=1, message="current request",
                               strategy=strategy, storage=self.adapter, movies=dependency,
                               extractor=dependency, recommender=dependency)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["failed_steps"], [{"step": "user_message_save", "code": "session_not_found"}])
            self.assertEqual(result["recommendation_status"], "not_started")
            self.assertFalse(result["user_message_saved"])
            self.assertFalse(result["assistant_message_saved"])
            self.assertEqual(result["write_status"], {"user_message": "unknown", "candidates": "not_attempted", "assistant_message": "not_attempted", "memory_usage": "not_attempted"})
            self.assertEqual(list(self.conn.iterdump()), before)

if __name__ == "__main__":
    unittest.main()