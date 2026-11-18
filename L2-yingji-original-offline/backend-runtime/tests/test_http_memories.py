"""Memory panel HTTP with real SQLite, ownership and shared-guard concurrency."""
from copy import deepcopy
import sqlite3
from threading import Thread, get_ident
import unittest
from unittest.mock import patch

from storage_memory.store import MemoryStore
from strategy_recommendation.api import runtime as runtime_module
from strategy_recommendation.user_guard import acquire_user_guard
import test_http_chat_history as helpers


class MemoryHTTPTests(unittest.TestCase):
    setUpClass = classmethod(helpers.HTTPChatHistoryTests.setUpClass.__func__)
    backend = helpers.HTTPChatHistoryTests.backend
    post = helpers.HTTPChatHistoryTests.post
    history = helpers.HTTPChatHistoryTests.history
    assert_error = helpers.HTTPChatHistoryTests.assert_error
    state = helpers.HTTPChatHistoryTests.state

    def setUp(self):
        helpers.HTTPChatHistoryTests.setUp(self)
        self.mid = self.seed(7, self.sid, "comedy")
        self.other_sid = self.backend(lambda r: r.store.start_session(8, "user-eight"))
        self.other_mid = self.seed(8, self.other_sid, "drama")

    def seed(self, owner, sid, value, turn=40, layer="long", about="self"):
        def prepare(r):
            result = r.store.apply_candidates(owner, sid, turn, {
                "status": "ok", "source_text": "喜欢" + value,
                "candidates": [{"intent": "assert", "about": about, "layer": layer,
                    "type": "genre", "value": value, "seen": "unknown", "sentiment": "like",
                    "strength": "medium", "evidence": "喜欢" + value}]})
            self.assertFalse(result["duplicate"])
            return next(m["memory_id"] for m in r.store.list_memories(owner) if m["value"] == value)
        return self.backend(prepare)

    def listing(self, owner=7, **params):
        return self.client.get(f"/api/v1/users/{owner}/memories", params=params)

    def edit(self, mid=None, owner=7, fields=None, **extra):
        return self.client.patch(f"/api/v1/memories/{self.mid if mid is None else mid}",
            json={"user_id": owner, "fields": {"sentiment": "dislike"} if fields is None else fields, **extra})

    def delete(self, mid=None, owner=7, **params):
        return self.client.delete(f"/api/v1/memories/{self.mid if mid is None else mid}",
                                  params={"user_id": owner, **params})

    def test_list_public_fields_and_read_only_full_state(self):
        before = self.state()
        result = self.listing()
        self.assertEqual(result.status_code, 200)
        rows = result.json()["memories"]
        self.assertEqual(rows, self.backend(lambda r: r.store.list_memories(7)))
        self.assertEqual([m["memory_id"] for m in rows], [self.mid])
        self.assertEqual(set(rows[0]), {"memory_id", "user_id", "about", "layer", "type", "value",
            "movie_id", "movie_title", "movie_year", "seen", "sentiment", "confidence", "status",
            "source_text", "session_id", "created_at", "updated_at", "last_used_at"})
        self.assertEqual(before, self.state())

    def test_filters_order_and_empty_list(self):
        mid2 = self.seed(7, self.sid, "action", 41, "short", "partner")
        self.edit(mid2, fields={"confidence": 0.9})
        for params in ({}, {"status": "all"}, {"layer": "short"}, {"about": "partner"},
                       {"status": "active", "layer": "long", "about": "self"}):
            self.assertEqual(self.listing(**params).json()["memories"],
                             self.backend(lambda r: r.store.list_memories(7, **params)))
        self.assertEqual(self.listing().json()["memories"][0]["memory_id"], mid2)
        self.assertEqual(self.listing(about="child").json(), {"memories": []})

    def test_invalid_filters_and_ids(self):
        for owner in (0, -1, "true", "7.0"):
            self.assertEqual(self.listing(owner).status_code, 400)
        for params in ({"status": "bad"}, {"layer": "bad"}, {"about": "bad"}, {"unknown": "x"}):
            self.assertEqual(self.listing(**params).status_code, 400)
        self.assertEqual(self.client.get("/api/v1/users/7/memories?status=all&status=active").status_code, 400)
        self.assert_error(self.listing(9999), 404, "user_not_found")
        self.assertEqual(self.edit(mid="true").status_code, 400)
        self.assertEqual(self.delete(mid=0).status_code, 400)

    def test_edit_four_fields_real_log(self):
        fields = {"sentiment": "dislike", "seen": "yes", "layer": "short", "confidence": 0.9}
        result = self.edit(fields=fields, reason="用户纠正")
        self.assertEqual(result.status_code, 200, result.text)
        body = result.json()
        self.assertEqual(set(body), {"memory", "change"})
        for key, value in fields.items():
            self.assertEqual(body["memory"][key], value)
            self.assertEqual(body["change"]["after"][key], value)
        self.assertEqual(body["change"]["reason"], "用户纠正")
        self.assertEqual(body["change"]["op"], "update")

    def test_same_edit_no_new_log(self):
        self.edit()
        before = self.state()
        self.assertIsNone(self.edit().json()["change"])
        self.assertEqual(before, self.state())

    def test_unknown_fields_rejected_no_writes(self):
        before = self.state()
        for field in ("status", "value", "type", "about", "movie_id", "user_id"):
            self.assert_error(self.edit(fields={field: "bad"}), 400, "invalid_field")
        self.assertEqual(before, self.state())

    def test_invalid_field_types_no_writes(self):
        before = self.state()
        for fields in ({}, [], {"confidence": True}, {"confidence": "0.5"}, {"confidence": -0.1},
                       {"confidence": 1.1}, {"sentiment": []}, {"sentiment": False},
                       {"seen": 1}, {"layer": None}):
            self.assert_error(self.edit(fields=fields), 400, "invalid_value")
        self.assertEqual(before, self.state())

    def test_invalid_json_structure_owner_reason_and_unknown_top_level(self):
        for payload in ([], {}, {"user_id": True, "fields": {"seen": "yes"}},
                        {"user_id": "7", "fields": {"seen": "yes"}},
                        {"user_id": 7, "fields": {"seen": "yes"}, "reason": []},
                        {"user_id": 7, "fields": {"seen": "yes"}, "extra": 1}):
            self.assertEqual(self.client.patch(f"/api/v1/memories/{self.mid}", json=payload).status_code, 400)

    def test_cross_user_and_missing_same_not_found_no_side_effect(self):
        before = self.state()
        for mid, owner in ((self.mid, 8), (self.other_mid, 7), (999999, 7)):
            self.assert_error(self.edit(mid=mid, owner=owner), 404, "memory_not_found")
            self.assert_error(self.delete(mid=mid, owner=owner), 404, "memory_not_found")
        self.assertEqual(before, self.state())

    def test_nonactive_edit_refused(self):
        for status in ("deleted", "expired"):
            mid = self.mid if status == "deleted" else self.seed(7, self.sid, "horror", 42, "short")
            if status == "deleted":
                self.delete(mid)
            else:
                self.backend(lambda r: r.store.end_session(7, self.sid))
            self.assert_error(self.edit(mid), 409, "not_active")

    def test_soft_delete_repeat_preserves_record_history_messages(self):
        self.assertEqual(self.post().status_code, 200)
        messages = self.history().json()
        result = self.delete(reason="manual-delete")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["memory"]["status"], "deleted")
        self.assertEqual(result.json()["change"]["op"], "delete")
        self.assertEqual(result.json()["change"]["reason"], "manual-delete")
        before = self.state()
        self.assertIsNone(self.delete().json()["change"])
        self.assertEqual(self.state(), before)
        self.assertEqual(self.listing().json(), {"memories": []})
        self.assertEqual(self.listing(status="deleted").json()["memories"][0]["memory_id"], self.mid)
        self.assertEqual(self.history().json(), messages)
        self.assertGreater(len(self.backend(lambda r: r.store.get_memory_history(7, self.mid))), 1)

    def test_delete_query_strict(self):
        for query in ("", "user_id=true", "user_id=7&extra=1", "user_id=7&user_id=8"):
            self.assertEqual(self.client.delete(f"/api/v1/memories/{self.mid}?{query}").status_code, 400)
        # Identity is taken from query only; a body cannot supply the owner.
        self.assertEqual(self.client.request("DELETE", f"/api/v1/memories/{self.mid}",
                                            json={"user_id": 7}).status_code, 400)

    def test_guard_busy_different_user_can_edit_and_delete(self):
        with acquire_user_guard(7):
            self.assert_error(self.edit(), 409, "user_busy")
            self.assert_error(self.delete(), 409, "user_busy")
            self.assertEqual(self.edit(self.other_mid, owner=8).status_code, 200)
            self.assertEqual(self.delete(self.other_mid, owner=8).status_code, 200)
        self.assertEqual(self.edit().status_code, 200)

    def test_chat_in_progress_blocks_edit_delete_same_user(self):
        self.block_message = self.request["message"]
        responses = []
        worker = Thread(target=lambda: responses.append(self.post()))
        worker.start()
        try:
            self.assertTrue(self.entered.wait(5))
            self.assert_error(self.edit(), 409, "user_busy")
            self.assert_error(self.delete(), 409, "user_busy")
            self.assertEqual(self.edit(self.other_mid, owner=8).status_code, 200)
            self.assertEqual(self.delete(self.other_mid, owner=8).status_code, 200)
        finally:
            self.release.set()
            worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(responses[0].status_code, 200)
        self.assertEqual(self.edit().status_code, 200)

    def test_sqlite_error_closes_connection_same_thread_releases_guard_no_retry(self):
        real_connect = runtime_module.connect
        connections = []
        class Tracked:
            def __init__(self, conn):
                self.conn, self.owner, self.closed = conn, get_ident(), False
            def __getattr__(self, name):
                return getattr(self.conn, name)
            def close(self):
                self.close_thread = get_ident()
                self.conn.close()
                self.closed = True
        def connect(*args):
            proxy = Tracked(real_connect(*args)); connections.append(proxy); return proxy
        for method, action in (("edit_memory", self.edit), ("delete_memory", self.delete)):
            with patch.object(runtime_module, "connect", side_effect=connect):
                with patch.object(MemoryStore, method, side_effect=sqlite3.OperationalError("SECRET db path")) as call:
                    self.assert_error(action(), 500, "internal_error")
                    self.assertEqual(call.call_count, 1)
            self.assertTrue(connections[-1].closed)
            self.assertEqual(connections[-1].owner, connections[-1].close_thread)
        self.assertEqual(self.edit().status_code, 200)
        self.assertEqual(self.delete().status_code, 200)

    def test_public_projection_excludes_unknown_extensions(self):
        original = self.backend(lambda r: r.store.list_memories(7))[0]
        record = deepcopy(original)
        record["internal_secret"] = "SECRET"
        with patch.object(MemoryStore, "list_memories", return_value=[record]):
            self.assertEqual(self.listing().json(), {"memories": [original]})
        record_result = {"memory": record, "change": None, "raw_sql": "SECRET"}
        with patch.object(MemoryStore, "edit_memory", return_value=record_result):
            self.assertEqual(self.edit().json(), {"memory": original, "change": None})

    def test_nonfinite_confidence_rejected_before_write(self):
        before = self.state()
        for token in ("NaN", "Infinity", "-Infinity"):
            response = self.client.patch(f"/api/v1/memories/{self.mid}",
                content='{"user_id":7,"fields":{"confidence":' + token + '}}',
                headers={"Content-Type": "application/json"})
            self.assert_error(response, 400, "invalid_value")
        self.assertEqual(before, self.state())

    def test_memory_edit_holds_guard_against_chat_and_delete(self):
        original = MemoryStore.edit_memory
        def blocked(store, *args, **kwargs):
            self.entered.set()
            if not self.release.wait(5):
                raise RuntimeError("controlled timeout")
            return original(store, *args, **kwargs)
        results = []
        with patch.object(MemoryStore, "edit_memory", blocked):
            worker = Thread(target=lambda: results.append(self.edit()))
            worker.start()
            try:
                self.assertTrue(self.entered.wait(5))
                self.assert_error(self.post(), 409, "user_busy")
                self.assert_error(self.delete(), 409, "user_busy")
            finally:
                self.release.set()
                worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results[0].status_code, 200)
        self.assertEqual(self.post().status_code, 200)

    def test_default_reasons_and_confidence_boundaries(self):
        for value in (0, 1, 0.5):
            body = self.edit(fields={"confidence": value}).json()
            self.assertEqual(body["memory"]["confidence"], value)
            self.assertEqual(body["change"]["reason"], "用户手动修改")
        self.assertEqual(self.delete().json()["change"]["reason"], "用户手动删除")


if __name__ == "__main__":
    unittest.main()
