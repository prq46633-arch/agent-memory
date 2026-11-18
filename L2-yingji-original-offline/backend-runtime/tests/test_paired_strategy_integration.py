"""Paired single-turn experiments: real independent SQLite, offline dependencies."""

from contextlib import ExitStack, contextmanager
from copy import deepcopy
from pathlib import Path
import json
import random
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from storage_memory.config import MemoryConfig
from storage_memory.db import open_db
from storage_memory.store import MemoryStore
from strategy_recommendation.adapters.storage import StorageAdapter
from strategy_recommendation.chat_turn import chat_turn


MESSAGE = "Tonight I want a light comedy"
NOW = "2026-10-16T08:01:00Z"
PAYLOAD = {
    "status": "ok", "source_text": MESSAGE,
    "candidates": [{"intent": "assert", "about": "self", "layer": "short",
                    "type": "style", "value": "light", "seen": "unknown",
                    "sentiment": "want", "strength": "medium", "evidence": "light"}],
    "current_request": {"genres": ["comedy"], "constraints": {"year_from": 2000}},
    "request_source": "fixed_current_message",
}
MOVIES = [{"movie_id": 42, "title": "Synthetic comedy", "year": 2001, "genres": ["Comedy"]}]


def logical_state(conn):
    """All tables, including processed turns and sqlite_sequence; no file hashes."""
    schema = tuple(tuple(r) for r in conn.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"))
    tables = {}
    for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        quoted = '"' + name.replace('"', '""') + '"'
        tables[name] = tuple(sorted((tuple(r) for r in conn.execute("SELECT * FROM " + quoted)), key=repr))
    return {"version": conn.execute("PRAGMA user_version").fetchone()[0],
            "schema": schema, "tables": tables}


class RecordingStore(MemoryStore):
    """Record calls while delegating every operation to the real store."""
    def __init__(self, conn):
        super().__init__(conn, config=MemoryConfig(), clock=lambda: NOW)
        self.calls = []
        self.selected = []

    def get_all_memories(self, user_id, session_id):
        self.calls.append(("all", user_id, session_id))
        self.selected = super().get_all_memories(user_id, session_id)
        return self.selected

    def get_relevant_memories(self, user_id, session_id, current_request=None, k=None):
        self.calls.append(("selective", user_id, session_id, deepcopy(current_request), k))
        self.selected = super().get_relevant_memories(user_id, session_id, current_request, k)
        return self.selected

    def mark_used(self, user_id, memory_ids):
        self.calls.append(("usage", user_id, list(memory_ids)))
        return super().mark_used(user_id, memory_ids)

    def get_messages(self, *args, **kwargs):
        raise AssertionError("chat_turn must not read historical messages")

    def get_seen_movies(self, *args, **kwargs):
        raise AssertionError("chat_turn must not read watched history")


class FixedExtractor:
    def __init__(self):
        self.messages = []
        self.outputs = []

    def extract(self, *, message):
        self.messages.append(message)
        result = deepcopy(PAYLOAD)
        self.outputs.append(result)
        return result


class FixedMovies:
    def __init__(self):
        self.calls = []
        self.outputs = []

    def search_movies(self, genres=None, exclude_genres=None, year_from=None,
                      year_to=None, limit=10, seed=None):
        self.calls.append((genres, exclude_genres, year_from, year_to, limit, seed))
        result = deepcopy(MOVIES)
        self.outputs.append(result)
        return result


class FixedRecommender:
    def __init__(self, memory_ids):
        self.memory_ids = memory_ids
        self.prompts = []

    def generate(self, *, system_prompt, user_prompt):
        self.prompts.append((system_prompt, user_prompt))
        return {"recommendations": [{"movie_id": 42, "reason": "Fits the current request.",
                                     "used_memory_ids": list(self.memory_ids)}]}


class PairedStrategyIntegrationTests(unittest.TestCase):
    @contextmanager
    def fixture(self):
        with ExitStack() as stack:
            root = Path(stack.enter_context(TemporaryDirectory(prefix="paired_strategy_")))
            self.last_root = root
            self.last_connections = []

            def connection(path):
                conn = open_db(str(path))
                self.last_connections.append(conn)
                stack.callback(conn.close)
                return conn

            base = connection(root / "base.db")
            initial = MemoryStore(base, config=MemoryConfig(), clock=lambda: "2026-10-16T08:00:00Z")
            sid = initial.start_session(7)
            history = deepcopy(PAYLOAD)
            history["source_text"] = "I like comedy"
            history["candidates"][0].update(layer="long", type="genre", value="comedy", sentiment="like")
            initial.append_message(7, sid, 1, "user", history["source_text"])
            result = initial.apply_candidates(7, sid, 1, history)
            mid = result["changes"][0]["memory_id"]
            self.assertFalse(base.in_transaction)
            baseline = logical_state(base)
            copies = {}
            for strategy in ("no", "all", "selective"):
                path = root / (strategy + ".db")
                target = sqlite3.connect(path)
                try:
                    base.backup(target)
                finally:
                    target.close()
                conn = connection(path)
                store = RecordingStore(conn)
                copies[strategy] = (conn, store)
                self.assertEqual(logical_state(conn), baseline)
                self.assertFalse(conn.in_transaction)
            self.assertIsNot(copies["all"][1].cfg.initial_confidence,
                             copies["selective"][1].cfg.initial_confidence)
            yield base, baseline, copies, sid, mid

    def assert_resources_closed(self):
        self.assertFalse(self.last_root.exists())
        for conn in self.last_connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")

    def run_pair(self, order):
        state_before = random.getstate()
        inputs_before = deepcopy(PAYLOAD), deepcopy(MOVIES)
        finals = {}
        with self.fixture() as (base, baseline, copies, sid, mid):
            expected = {name: baseline for name in copies}
            returned_payloads, returned_movies = [], []
            for strategy in order:
                conn, store = copies[strategy]
                extractor, movies = FixedExtractor(), FixedMovies()
                used_id = mid + 1 if strategy == "selective" else mid
                recommender = FixedRecommender([] if strategy == "no" else [used_id])
                result = chat_turn(user_id=7, session_id=sid, turn_id=2, message=MESSAGE,
                                   strategy=strategy, storage=StorageAdapter(store), movies=movies,
                                   extractor=extractor, recommender=recommender,
                                   candidate_limit=10, candidate_seed=31, max_recommendations=5, k=1)
                self.assertEqual(result["status"], "success")
                self.assertEqual(extractor.messages, [MESSAGE])
                self.assertEqual(extractor.outputs, [PAYLOAD])
                self.assertEqual(movies.calls, [(None, None, 2000, None, 10, 31)])
                self.assertEqual(movies.outputs, [MOVIES])
                self.assertEqual(json.loads(recommender.prompts[0][1])["candidates"], MOVIES)
                returned_payloads.append(extractor.outputs[0])
                returned_movies.append(movies.outputs[0])
                self.assertTrue(result["user_message_saved"] and result["assistant_message_saved"])
                self.assertEqual(conn.execute("SELECT count(*) FROM messages WHERE turn_id=2").fetchone()[0], 2)
                self.assertEqual(conn.execute("SELECT count(*) FROM processed_turns").fetchone()[0], 2)
                added = [c["memory_id"] for c in result["memory_write_result"]["changes"] if c["op"] == "add"]
                self.assertEqual(added, [mid + 1])
                self.assertEqual(conn.execute("SELECT value FROM memories WHERE memory_id=?", (added[0],)).fetchone()[0], "light")
                used_at = conn.execute("SELECT last_used_at FROM memories WHERE memory_id=?", (used_id,)).fetchone()[0]
                if strategy == "no":
                    self.assertEqual(store.calls, [])
                    self.assertIsNone(used_at)
                    self.assertEqual(result["usage_feedback_status"], "skipped")
                    self.assertEqual(result["write_status"]["memory_usage"], "not_attempted")
                else:
                    retrieval = ("all", 7, sid) if strategy == "all" else ("selective", 7, sid, PAYLOAD["current_request"], 1)
                    self.assertEqual(store.calls, [retrieval, ("usage", 7, [used_id])])
                    if strategy == "selective":
                        self.assertEqual([m["memory_id"] for m in store.selected], [used_id])
                        self.assertLessEqual(len(store.selected), 1)
                        self.assertIsNone(conn.execute("SELECT last_used_at FROM memories WHERE memory_id=?", (mid,)).fetchone()[0])
                    self.assertEqual(used_at, NOW)
                    self.assertEqual(result["usage_feedback_status"], "confirmed")
                    self.assertEqual(result["write_status"]["memory_usage"], "confirmed")
                expected[strategy] = logical_state(conn)
                finals[strategy] = (deepcopy(result), expected[strategy])
                self.assertEqual(logical_state(base), baseline)
                for name, (other, _) in copies.items():
                    self.assertEqual(logical_state(other), expected[name])
            for i in range(3):
                for j in range(i):
                    self.assertIsNot(returned_payloads[i]["candidates"], returned_payloads[j]["candidates"])
                    self.assertIsNot(returned_movies[i][0]["genres"], returned_movies[j][0]["genres"])
        self.assert_resources_closed()
        self.assertEqual((PAYLOAD, MOVIES), inputs_before)
        self.assertEqual(random.getstate(), state_before)
        return finals

    def test_initial_copies_have_identical_all_tables_version_and_sequences(self):
        with self.fixture() as (_, baseline, copies, _, _):
            self.assertIn("sqlite_sequence", baseline["tables"])
            self.assertIn("processed_turns", baseline["tables"])
            self.assertIn("messages", baseline["tables"])
            self.assertIn("memory_log", baseline["tables"])
            for conn, _ in copies.values():
                self.assertEqual(logical_state(conn), baseline)
        self.assert_resources_closed()

    def test_no_real_candidate_writes_without_reads_or_usage(self):
        self.run_pair(("no", "all", "selective"))

    def test_reverse_order_real_retrieval_and_usage(self):
        self.run_pair(("selective", "all", "no"))

    def test_each_strategy_final_state_is_independent_of_execution_order(self):
        self.assertEqual(self.run_pair(("no", "all", "selective")),
                         self.run_pair(("selective", "all", "no")))

    def test_unexpected_generation_exception_closes_connections_and_cleans_directory(self):
        class BrokenRecommender:
            def generate(self, *, system_prompt, user_prompt):
                raise NotImplementedError("controlled test failure")
        with self.assertRaisesRegex(NotImplementedError, "controlled test failure"):
            with self.fixture() as (base, baseline, copies, sid, _):
                conn, store = copies["no"]
                try:
                    chat_turn(user_id=7, session_id=sid, turn_id=2, message=MESSAGE,
                              strategy="no", storage=StorageAdapter(store), movies=FixedMovies(),
                              extractor=FixedExtractor(), recommender=BrokenRecommender())
                finally:
                    self.assertFalse(conn.in_transaction)
                    self.assertEqual(conn.execute("SELECT count(*) FROM processed_turns").fetchone()[0], 2)
                    self.assertEqual(logical_state(base), baseline)
                    self.assertEqual(logical_state(copies["all"][0]), baseline)
                    self.assertEqual(logical_state(copies["selective"][0]), baseline)
        self.assert_resources_closed()


if __name__ == "__main__":
    unittest.main()
