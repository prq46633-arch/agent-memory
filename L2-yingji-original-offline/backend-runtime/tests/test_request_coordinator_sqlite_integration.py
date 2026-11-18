"""RequestCoordinator with the delivered MemoryStore and isolated real SQLite.

Only extraction, movie search and generation are offline recording substitutes.
Fault injection preserves real writes to test uncertain registration boundaries.
"""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from storage_memory.db import open_db
from storage_memory.store import MemoryStore, MemoryStoreError
from strategy_recommendation.adapters.storage import StorageAdapter
from strategy_recommendation.chat_turn import chat_turn
from strategy_recommendation.request_coordinator import (
    CoordinatorError, ExecutionConfig, RequestCoordinator, fingerprint_chat_request,
)
from test_chat_turn import FakeExtractor, FakeMovieQuery, FakeRecommender


NOW = "2026-10-23T08:00:00Z"


class RecordingStore(MemoryStore):
    """Records entry points, delegates all persistence and rules to MemoryStore."""
    def __init__(self, conn):
        super().__init__(conn, clock=lambda: NOW)
        self.calls = []

    def begin_turn(self, *args, **kwargs):
        result = super().begin_turn(*args, **kwargs)
        self.calls.append(("begin", deepcopy(result)))
        return result

    def complete_turn(self, *args, **kwargs):
        result = super().complete_turn(*args, **kwargs)
        self.calls.append(("complete", deepcopy(result)))
        return result

    def fail_turn(self, *args, **kwargs):
        result = super().fail_turn(*args, **kwargs)
        self.calls.append(("fail", deepcopy(result)))
        return result

    def get_all_memories(self, *args, **kwargs):
        self.calls.append(("get_all", None))
        return super().get_all_memories(*args, **kwargs)

    def get_relevant_memories(self, *args, **kwargs):
        self.calls.append(("get_relevant", None))
        return super().get_relevant_memories(*args, **kwargs)

    def mark_used(self, *args, **kwargs):
        self.calls.append(("mark_used", deepcopy(args)))
        return super().mark_used(*args, **kwargs)


class RequestCoordinatorSQLiteTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="request_coordinator_sqlite_")
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "requests.db"
        self.conn = open_db(str(self.path))
        self.addCleanup(self.conn.close)
        self.store = RecordingStore(self.conn)
        self.sid = self.store.start_session(7)
        self.config = ExecutionConfig(10, 31, 5, 10, "offline-chat-fixtures-v1")
        self.request = dict(user_id=7, session_id=self.sid, request_id="r1",
                            strategy="no", message="今晚想看喜剧，不看恐怖片")
        self.calls = []
        self.extractor = FakeExtractor(self.calls)
        self.movies = FakeMovieQuery(self.calls)
        self.recommender = FakeRecommender(self.calls)

    def execute(self, request=None, store=None, runner=chat_turn):
        store = self.store if store is None else store
        return RequestCoordinator(store, config=self.config, turn_runner=runner).execute(
            self.request if request is None else request,
            storage=StorageAdapter(store), movies=self.movies,
            extractor=self.extractor, recommender=self.recommender)

    def assert_control(self, code, operation):
        with self.assertRaises(CoordinatorError) as caught:
            operation()
        self.assertEqual(caught.exception.code, code)
        self.assertNotIn("SECRET", str(caught.exception))
        self.assertNotIn("message", caught.exception.context)
        self.assertNotIn("SECRET", json.dumps(caught.exception.context))

    def row(self):
        return dict(self.conn.execute("SELECT * FROM turn_requests WHERE user_id=7 AND request_id='r1'").fetchone())

    def logical_state(self):
        tables = [r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {table: sorted((tuple(row) for row in self.conn.execute(
            'SELECT * FROM "' + table.replace('"', '""') + '"')), key=repr) for table in tables}

    def seed_history(self):
        self.store.apply_candidates(7, self.sid, 1, deepcopy(self.extractor.payload))
        return self.store.get_all_memories(7, self.sid)[0]["memory_id"]

    def test_new_real_chat_persists_messages_candidate_and_complete_response(self):
        response = self.execute()
        self.assertEqual(self.store.calls[0][0], "begin")
        self.assertEqual(self.store.calls[0][1],
                         dict(status="new", turn_id=1, attempt=1, response=None))
        self.assertEqual(response["status"], "success")
        self.assertEqual(response["turn_id"], 1)
        self.assertEqual(response["write_status"], dict(user_message="confirmed",
            candidates="confirmed", assistant_message="confirmed", memory_usage="not_attempted"))
        messages = self.store.get_messages(7, self.sid)
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
        self.assertTrue(all(m["turn_id"] == 1 for m in messages))
        self.assertEqual(messages[1]["meta"]["snapshot_version"], 1)
        self.assertEqual(messages[1]["meta"]["recommendations"], response["recommendations"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT turn_id FROM processed_turns").fetchone()[0], 1)
        self.assertEqual(self.row()["status"], "completed")
        self.assertEqual(json.loads(self.row()["response"]), response)
        self.assertEqual(self.calls, ["extract", "search", "generate"])
        self.assertNotIn("mark_used", [c[0] for c in self.store.calls])

    def test_completed_returns_original_response_without_business_calls_or_writes(self):
        first = self.execute()
        before = self.logical_state()
        self.calls.clear()
        self.store.calls.clear()
        second = self.execute()
        self.assertEqual(second, first)
        self.assertEqual(self.calls, [])
        self.assertEqual([c[0] for c in self.store.calls], ["begin"])
        self.assertEqual(self.logical_state(), before)

    def test_same_id_different_payload_conflicts_without_business_calls(self):
        self.execute()
        before = self.logical_state()
        self.calls.clear()
        self.assert_control("request_conflict", lambda: self.execute(
            dict(self.request, message="SECRET different message")))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.logical_state(), before)

    def test_completed_response_survives_close_and_reopen(self):
        first = self.execute()
        self.conn.close()
        self.conn = open_db(str(self.path))
        self.addCleanup(self.conn.close)
        self.store = RecordingStore(self.conn)
        self.calls.clear()
        self.assertEqual(self.execute(), first)
        self.assertEqual(self.calls, [])
        self.assertEqual([c[0] for c in self.store.calls], ["begin"])

    def test_all_feedback_failure_is_persisted_partial_success(self):
        mid = self.seed_history()
        self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [mid]
        with patch.object(self.store, "mark_used", side_effect=MemoryStoreError("memory_not_found", "SECRET")) as usage:
            response = self.execute(dict(self.request, strategy="all"))
        usage.assert_called_once_with(7, [mid])
        self.assertEqual(response["status"], "partial_success")
        self.assertEqual(response["recommendation_status"], "saved")
        self.assertEqual(response["write_status"]["assistant_message"], "confirmed")
        self.assertEqual(response["write_status"]["memory_usage"], "unknown")
        self.assertEqual(response["usage_feedback_status"], "unknown")
        self.assertTrue(response["reply"])
        self.assertTrue(response["recommendations"])
        self.assertEqual(json.loads(self.row()["response"]), response)
        self.calls.clear()
        self.assertEqual(self.execute(dict(self.request, strategy="all")), response)
        self.assertEqual(self.calls, [])

    def test_committed_assistant_lost_ack_becomes_needs_recovery_and_never_reruns(self):
        append = self.store.append_message
        def lost_ack(*args, **kwargs):
            result = append(*args, **kwargs)
            if args[3] == "assistant":
                raise sqlite3.OperationalError("SECRET lost assistant acknowledgment")
            return result
        with patch.object(self.store, "append_message", side_effect=lost_ack):
            self.assert_control("request_needs_recovery", self.execute)
        self.assertEqual(self.row()["status"], "needs_recovery")
        self.assertIsNone(self.row()["response"])
        self.assertEqual(len(self.store.get_messages(7, self.sid)), 2)
        before = self.logical_state()
        self.calls.clear()
        self.assert_control("request_needs_recovery", self.execute)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.logical_state(), before)
        self.assertNotIn("complete", [c[0] for c in self.store.calls])

    def test_retry_is_rejected_and_new_attempt_finalized_without_execution(self):
        fp = fingerprint_chat_request(self.request, self.config)
        begin = self.store.begin_turn(7, self.sid, "r1", fp)
        self.store.fail_turn(7, self.sid, "r1", begin["attempt"], "test_failure", retryable=True)
        self.assert_control("retry_disabled", self.execute)
        row = self.row()
        self.assertEqual((row["attempt"], row["turn_id"], row["status"], row["error_code"]),
                         (2, begin["turn_id"], "failed", "retry_disabled"))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.store.get_messages(7, self.sid), [])
        self.assertEqual(self.store.calls[-1], ("fail", dict(status="failed", retryable=False)))

    def test_stale_attempt_at_completion_is_safe_and_does_not_fail_overwrite(self):
        complete = self.store.complete_turn
        def stale(user_id, session_id, request_id, attempt, response):
            return complete(user_id, session_id, request_id, attempt + 1, response)
        with patch.object(self.store, "complete_turn", side_effect=stale):
            self.assert_control("stale_attempt", self.execute)
        self.assertEqual(self.row()["status"], "in_progress")
        self.assertIsNone(self.row()["response"])
        self.assertNotIn("fail", [c[0] for c in self.store.calls])
        self.calls.clear()
        self.assert_control("request_in_progress", self.execute)
        self.assertEqual(self.calls, [])

    def test_complete_committed_but_ack_unknown_is_recovered_without_rerunning(self):
        complete = self.store.complete_turn
        def lost_ack(*args):
            complete(*args)
            raise sqlite3.OperationalError("SECRET lost completion acknowledgment")
        with patch.object(self.store, "complete_turn", side_effect=lost_ack):
            self.assert_control("registration_unknown", self.execute)
        self.assertEqual(self.row()["status"], "completed")
        saved = json.loads(self.row()["response"])
        self.assertNotIn("fail", [c[0] for c in self.store.calls])
        self.calls.clear()
        self.assertEqual(self.execute(), saved)
        self.assertEqual(self.calls, [])

    def test_session_ownership_rejects_before_execution_without_side_effects(self):
        self.store.start_session(8)
        before = self.logical_state()
        self.assert_control("session_not_found", lambda: self.execute(dict(self.request, user_id=8)))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.logical_state(), before)

    def test_ended_session_rejects_new_but_keeps_completed_response(self):
        response = self.execute()
        self.store.end_session(7, self.sid)
        self.calls.clear()
        self.assertEqual(self.execute(), response)
        self.assert_control("session_ended", lambda: self.execute(dict(self.request, request_id="r2")))
        self.assertEqual(self.calls, [])

    def test_three_strategies_keep_real_retrieval_and_feedback_behavior(self):
        mid = self.seed_history()
        for strategy in ("no", "all", "selective"):
            with self.subTest(strategy=strategy):
                self.calls.clear()
                self.store.calls.clear()
                self.recommender.parsed["recommendations"][0]["used_memory_ids"] = [] if strategy == "no" else [mid]
                response = self.execute(dict(self.request, strategy=strategy, request_id=strategy))
                self.assertEqual(response["status"], "success")
                names = [c[0] for c in self.store.calls]
                self.assertEqual("get_all" in names, strategy == "all")
                self.assertEqual("get_relevant" in names, strategy == "selective")
                self.assertEqual("mark_used" in names, strategy != "no")
                self.assertEqual(response["usage_feedback_status"], "skipped" if strategy == "no" else "confirmed")
                self.assertEqual(names[-1], "complete")
                self.assertEqual(self.calls, ["extract", "search", "generate"])

    def test_same_user_different_sessions_busy_until_real_completion_finishes(self):
        sid2 = self.store.start_session(7)
        entered, release = Event(), Event()
        outcomes = []
        def worker():
            conn = open_db(str(self.path))
            try:
                store = RecordingStore(conn)
                complete = store.complete_turn
                def blocked(*args):
                    entered.set()
                    if not release.wait(10):
                        raise RuntimeError("test synchronization timeout")
                    return complete(*args)
                store.complete_turn = blocked
                outcomes.append(self.execute(store=store))
            except BaseException as error:
                outcomes.append(error)
            finally:
                conn.close()
        thread = Thread(target=worker)
        thread.start()
        try:
            self.assertTrue(entered.wait(10))
            self.assert_control("user_busy", lambda: self.execute(
                dict(self.request, session_id=sid2, request_id="r2")))
            self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM turn_requests").fetchone()[0], 1)
            self.assertEqual(self.row()["status"], "in_progress")
        finally:
            release.set()
            thread.join(15)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(outcomes), 1)
        self.assertIsInstance(outcomes[0], dict, repr(outcomes))
        self.assertEqual(outcomes[0]["status"], "success")
        self.assertEqual(self.row()["status"], "completed")

    def test_different_users_can_enter_real_execution_concurrently(self):
        sid8 = self.store.start_session(8)
        entered, release = Event(), Event()
        outcomes = []
        def blocked(**args):
            entered.set()
            if not release.wait(10):
                raise RuntimeError("test synchronization timeout")
            return chat_turn(**args)
        def worker():
            conn = open_db(str(self.path))
            try:
                outcomes.append(self.execute(store=RecordingStore(conn), runner=blocked))
            except BaseException as error:
                outcomes.append(error)
            finally:
                conn.close()
        thread = Thread(target=worker)
        thread.start()
        try:
            self.assertTrue(entered.wait(10))
            response = self.execute(dict(self.request, user_id=8, session_id=sid8, request_id="user8"))
            self.assertEqual(response["status"], "success")
            self.assertTrue(thread.is_alive())
            self.assertEqual(self.row()["status"], "in_progress")
        finally:
            release.set()
            thread.join(15)
        self.assertFalse(thread.is_alive())
        self.assertIsInstance(outcomes[0], dict, repr(outcomes))
        self.assertEqual(outcomes[0]["status"], "success")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM turn_requests WHERE status='completed'").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
