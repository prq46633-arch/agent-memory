"""Lifecycle HTTP against isolated SQLite and the real shared user guard."""
import unittest
from threading import Thread
from unittest.mock import patch
from fastapi.testclient import TestClient
from storage_memory.store import MemoryStore
from strategy_recommendation.user_guard import acquire_user_guard
import test_http_chat_history as helpers


class SessionHTTPTests(unittest.TestCase):
    setUpClass = classmethod(helpers.HTTPChatHistoryTests.setUpClass.__func__)
    setUp = helpers.HTTPChatHistoryTests.setUp
    backend = helpers.HTTPChatHistoryTests.backend
    post = helpers.HTTPChatHistoryTests.post
    history = helpers.HTTPChatHistoryTests.history
    assert_error = helpers.HTTPChatHistoryTests.assert_error

    def create(self, owner=7, key="new-session"):
        return self.client.post("/api/v1/sessions", json={"user_id": owner, "request_id": key})

    def end(self, sid=None, owner=7):
        return self.client.post(f"/api/v1/sessions/{sid or self.sid}/end", json={"user_id": owner})

    def test_create_201_duplicate_200_persisted_not_cache(self):
        first = self.create()
        self.assertEqual(first.status_code, 201)
        self.assertEqual(set(first.json()), {"session_id", "user_id", "started_at", "last_active_at", "ended_at", "turn_count"})
        second = self.create()
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())
        self.assertEqual(self.backend(lambda r: len(r.store.list_sessions(7))), 2)

    def test_cross_user_request_id_independent(self):
        a, b = self.create(), self.create(owner=8)
        self.assertEqual((a.status_code, b.status_code), (201, 201))
        self.assertNotEqual(a.json()["session_id"], b.json()["session_id"])
        self.assertEqual(self.create(owner=8).status_code, 200)

    def test_strict_create_body(self):
        for body in ({}, [], {"user_id": True, "request_id": "a"}, {"user_id": "7", "request_id": "a"},
                     {"user_id": 7, "request_id": " "}, {"user_id": 7, "request_id": "x"*129},
                     {"user_id": 7, "request_id": "a", "extra": 1}):
            self.assertEqual(self.client.post("/api/v1/sessions", json=body).status_code, 400)
        self.assertEqual(self.backend(lambda r: len(r.store.list_sessions(7))), 1)

    def test_list_order_and_ownership(self):
        newer = self.create().json()
        self.create(owner=8)
        rows = self.client.get("/api/v1/sessions?user_id=7").json()["sessions"]
        self.assertEqual(rows, self.backend(lambda r: r.store.list_sessions(7)))
        self.assertEqual(rows[0]["session_id"], newer["session_id"])
        self.assertTrue(all(row["user_id"] == 7 for row in rows))

    def test_detail_cross_user_and_missing_same_404(self):
        for url in (f"/api/v1/sessions/{self.sid}?user_id=8", "/api/v1/sessions/99999?user_id=7"):
            self.assert_error(self.client.get(url), 404, "session_not_found")
        self.assertEqual(self.client.get(f"/api/v1/sessions/{self.sid}?user_id=7").status_code, 200)

    def test_end_repeat_and_history_preserved(self):
        self.assertEqual(self.post().status_code, 200)
        first = self.end()
        self.assertEqual(first.status_code, 200)
        self.assertEqual(set(first.json()), {"session_id", "changes"})
        self.assertEqual(self.end().json(), {"session_id": self.sid, "changes": []})
        self.assertEqual(len(self.history().json()["messages"]), 2)
        self.assertIsNotNone(self.client.get(f"/api/v1/sessions/{self.sid}?user_id=7").json()["ended_at"])

    def test_duplicate_create_returns_ended_original(self):
        sid = self.create().json()["session_id"]
        self.end(sid)
        repeated = self.create()
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()["session_id"], sid)
        self.assertIsNotNone(repeated.json()["ended_at"])

    def test_end_foreign_no_side_effects(self):
        self.assert_error(self.end(owner=8), 404, "session_not_found")
        self.assertIsNone(self.backend(lambda r: r.store.get_session(7, self.sid))["ended_at"])

    def test_query_validation(self):
        for url in ("/api/v1/sessions", "/api/v1/sessions?user_id=true", "/api/v1/sessions?user_id=7&extra=1",
                    "/api/v1/sessions?user_id=7&user_id=8", "/api/v1/sessions/0?user_id=7"):
            self.assertEqual(self.client.get(url).status_code, 400)
        self.assert_error(self.client.get("/api/v1/sessions?user_id=99999"), 404, "user_not_found")

    def test_strict_end_body(self):
        for body in ({}, {"user_id": False}, {"user_id": 7, "extra": 1}):
            self.assertEqual(self.client.post(f"/api/v1/sessions/{self.sid}/end", json=body).status_code, 400)

    def test_guard_busy_before_any_write_and_different_user_allowed(self):
        with acquire_user_guard(7):
            self.assert_error(self.create(), 409, "user_busy")
            self.assert_error(self.end(), 409, "user_busy")
            self.assert_error(self.post(), 409, "user_busy")
            self.assertEqual(self.create(owner=8).status_code, 201)
        self.assertEqual(self.create().status_code, 201)

    def test_chat_running_blocks_end_and_create_same_user(self):
        self.block_message = self.request["message"]
        responses = []
        thread = Thread(target=lambda: responses.append(self.post()))
        thread.start()
        try:
            self.assertTrue(self.entered.wait(5))
            self.assert_error(self.end(), 409, "user_busy")
            self.assert_error(self.create(), 409, "user_busy")
            self.assertEqual(self.create(owner=8).status_code, 201)
        finally:
            self.release.set()
            thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(responses[0].status_code, 200)
        self.assertEqual(self.end().status_code, 200)

    def test_concurrent_creation_busy_then_persisted_repeat(self):
        original = MemoryStore.start_session
        def blocked(store, owner, request_id=None):
            if request_id == "blocked":
                self.entered.set()
                if not self.release.wait(5):
                    raise RuntimeError("timeout")
            return original(store, owner, request_id)
        responses = []
        with patch.object(MemoryStore, "start_session", blocked):
            thread = Thread(target=lambda: responses.append(self.create(key="blocked")))
            thread.start()
            try:
                self.assertTrue(self.entered.wait(5))
                self.assert_error(self.create(key="blocked"), 409, "user_busy")
                self.assert_error(self.end(), 409, "user_busy")
            finally:
                self.release.set()
                thread.join(10)
        self.assertEqual(responses[0].status_code, 201)
        self.assertEqual(self.create(key="blocked").status_code, 200)

    def test_error_releases_guard_and_connection(self):
        with patch.object(MemoryStore, "end_session", side_effect=RuntimeError("SECRET internal path")):
            self.assert_error(self.end(), 500, "internal_error")
        self.assertEqual(self.runtime._active, 0)
        self.assertEqual(self.end().status_code, 200)
        self.assertEqual(self.create().status_code, 201)


if __name__ == "__main__":
    unittest.main()
