"""Offline profile and HTTP lifetime hardening; no actual network disconnect test."""
from concurrent.futures import Future, TimeoutError as FutureTimeout
from dataclasses import asdict, replace
from threading import Barrier, Event, Thread
import sqlite3
import unittest
from unittest.mock import patch

import test_request_dependency_binding as binding
from strategy_recommendation.api import dependency_binding as dependencies
from strategy_recommendation.api.dependency_binding import (
    DependencyConfigurationError, ModelSettings, RealDependencyConfig, LoadedCall,
    RealDependencyFactories, recommendation_prompt_digest,
)
from strategy_recommendation.request_coordinator import ExecutionConfig, fingerprint_chat_request
from strategy_recommendation.user_guard import acquire_user_guard


class DependencyHardeningTests(unittest.TestCase):
    setUpClass = classmethod(binding.RequestDependencyBindingTests.setUpClass.__func__)
    setUp = binding.RequestDependencyBindingTests.setUp
    post = binding.RequestDependencyBindingTests.post
    row = binding.RequestDependencyBindingTests.row

    def test_every_declared_version_change_affects_profile_and_request_fingerprint(self):
        original_profile = self.real_config.profile
        original_fp = fingerprint_chat_request(self.request, self.config.execution)
        for operation in ("extractor", "recommender"):
            for field in ("model", "source_revision", "prompt_revision", "output_protocol_version", "call_policy_version"):
                with self.subTest(operation=operation, field=field):
                    settings = replace(getattr(self.real_config, operation), **{field: "different-v2"})
                    config = replace(self.real_config, **{operation: settings})
                    self.assertNotEqual(config.profile, original_profile)
                    execution = replace(self.config.execution, dependency_profile=config.profile)
                    self.assertNotEqual(fingerprint_chat_request(self.request, execution), original_fp)
        config = replace(self.real_config, recommender=replace(self.real_config.recommender, temperature=0.5))
        self.assertNotEqual(config.profile, original_profile)
        self.assertNotEqual(fingerprint_chat_request(self.request,
            replace(self.config.execution, dependency_profile=config.profile)), original_fp)
        self.assertEqual(self.real_config.profile, original_profile)

    def test_actual_prompt_change_invalidates_old_declaration_and_changes_profile(self):
        builder = dependencies.recommendation_prompt.build_recommendation_prompt
        def changed(*args, **kwargs):
            value = builder(*args, **kwargs)
            return {**value, "system_prompt": value["system_prompt"] + " offline changed rule"}
        old_profile = self.real_config.profile
        old_fp = fingerprint_chat_request(self.request, self.config.execution)
        with patch.object(dependencies.recommendation_prompt, "build_recommendation_prompt", side_effect=changed):
            changed_digest = recommendation_prompt_digest()
            self.assertNotEqual(changed_digest, self.real_config.recommendation_prompt_sha256)
            with self.assertRaises(DependencyConfigurationError): _ = self.real_config.profile
            revised = replace(self.real_config, recommendation_prompt_sha256=changed_digest)
            self.assertNotEqual(revised.profile, old_profile)
            self.assertNotEqual(fingerprint_chat_request(self.request,
                replace(self.config.execution, dependency_profile=revised.profile)), old_fp)
        self.assertEqual(self.real_config.profile, old_profile)

    def test_required_version_and_prompt_fields_reject_missing_invalid_or_mismatched_values(self):
        data = asdict(self.real_config.extractor)
        for field in ("output_protocol_version", "call_policy_version"):
            missing = {key: value for key, value in data.items() if key != field}
            with self.subTest(field=field), self.assertRaises(TypeError): ModelSettings(**missing)
            for value in (None, True, 1, "", "   ", "x" * 129):
                with self.subTest(field=field, value=value), self.assertRaises(DependencyConfigurationError):
                    ModelSettings(**{**data, field: value})
        with self.assertRaises(TypeError): RealDependencyConfig(binding.settings(), binding.settings())
        for digest in (None, True, "", "not-a-hash", "0" * 64):
            with self.subTest(digest=digest), self.assertRaises(DependencyConfigurationError):
                replace(self.real_config, recommendation_prompt_sha256=digest)
        self.assertNotIn("fake-offline-model", self.real_config.profile)

    def test_loader_protocol_and_call_policy_mismatch_rejected(self):
        for field in ("output_protocol_version", "call_policy_version"):
            self.loaded_settings = replace(binding.settings(), **{field: "wrong-v2"})
            response = self.post(request_id="mismatch-" + field)
            self.assertEqual(response.json()["code"], "chat_turn_error")
        self.assertFalse(any(name == "extract" for name, _ in self.records))

    def test_two_http_requests_overlap_and_keep_exact_identity_message_pairs(self):
        other_sid = self.runtime.run_sync(lambda r: r.store.start_session(8, "parallel-user"))
        original = self.dependencies.load_extractor
        barrier = Barrier(2)
        def loader(settings):
            loaded = original(settings)
            def call(**kwargs):
                barrier.wait(timeout=8)
                return loaded.call(**kwargs)
            return LoadedCall(settings, call)
        self.runtime.dependencies = RealDependencyFactories(self.real_config, loader, self.dependencies.load_recommender)
        requests = [dict(self.request, message="first request"),
                    dict(self.request, user_id=8, session_id=other_sid, request_id="parallel-8", message="second request")]
        results, errors = [], []
        def execute(request):
            try: results.append(self.client.post("/api/v1/chat", json=request))
            except BaseException as error: errors.append(error)
        threads = [Thread(target=execute, args=(request,)) for request in requests]
        for thread in threads: thread.start()
        for thread in threads: thread.join(12)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        self.assertEqual([r.status_code for r in results], [200, 200])
        observed = [kw for name, kw in self.records if name == "extract"]
        self.assertEqual({(kw["user_id"], kw["session_id"], kw["current_message"]) for kw in observed},
            {(r["user_id"], r["session_id"], r["message"]) for r in requests})
        self.assertEqual(len(observed), 2)
        self.assertTrue(all(kw["recent_dialogue"] is None for kw in observed))

    def test_successful_memory_edit_delete_preserve_guard_ownership_and_zero_loads(self):
        def seed(resources):
            resources.store.apply_candidates(7, self.sid, 40, {
                "status": "ok", "source_text": "offline preference", "candidates": [
                    {"intent": "assert", "about": "self", "layer": "long", "type": "genre",
                     "value": "comedy", "seen": "unknown", "sentiment": "like",
                     "strength": "medium", "evidence": "offline preference"}]})
            return resources.store.list_memories(7)[0]["memory_id"]
        mid = self.runtime.run_sync(seed)
        self.runtime.run_sync(lambda r: r.store.start_session(8, "foreign-owner"))
        self.extract_init_error = self.recommend_init_error = RuntimeError("forbidden loader")
        path = f"/api/v1/memories/{mid}"
        edit = lambda owner=7: self.client.patch(path, json={"user_id": owner, "fields": {"sentiment": "dislike"}, "reason": "offline edit"})
        delete = lambda owner=7: self.client.delete(path, params={"user_id": owner, "reason": "offline deletion"})
        self.assertEqual(edit(8).status_code, 404)
        self.assertEqual(delete(8).status_code, 404)
        with acquire_user_guard(7):
            self.assertEqual(edit().json()["code"], "user_busy")
            self.assertEqual(delete().json()["code"], "user_busy")
        edited = edit()
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(edited.json()["memory"]["sentiment"], "dislike")
        self.assertEqual(edited.json()["memory"]["status"], "active")
        deleted = delete()
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(deleted.json()["memory"]["status"], "deleted")
        all_rows = self.runtime.run_sync(lambda r: r.store.list_memories(7, status="all"))
        self.assertEqual([(m["memory_id"], m["status"]) for m in all_rows], [(mid, "deleted")])
        self.assertEqual(self.client.get("/api/v1/users/7/memories").json(), {"memories": []})
        self.assertEqual(self.records, [])

    def _check_loading_failure_cleanup(self, phase):
        from strategy_recommendation.api import runtime as runtime_module
        setattr(self, phase + "_init_error", TypeError("controlled private failure"))
        connections = []
        connect = runtime_module.connect
        def record(*args):
            conn = connect(*args)
            connections.append(conn)
            return conn
        with patch.object(runtime_module, "connect", side_effect=record):
            result = self.post()
        self.assertEqual((result.status_code, result.json()["code"]), (500, "chat_turn_error"))
        self.assertEqual(self.row()["status"], "failed")
        self.assertEqual(self.row()["error_code"], "chat_turn_error")
        self.assertEqual(len(connections), 1)
        with self.assertRaises(sqlite3.ProgrammingError): connections[0].execute("SELECT 1")
        self.assertEqual(self.runtime.run_sync(lambda r: [m["role"] for m in r.store.get_messages(7, self.sid)]), ["user"])
        # A new guarded write proves the failed request released the user guard.
        created = self.client.post("/api/v1/sessions", json={"user_id": 7, "request_id": "after-failure"})
        self.assertEqual(created.status_code, 201, created.text)
        before = self.records[:]
        self.assertEqual(self.post().json()["code"], "request_failed")
        self.assertEqual(self.records, before)

    def test_extractor_loading_failure_releases_guard_connection_and_finishes_request(self):
        self._check_loading_failure_cleanup("extract")

    def test_recommender_loading_failure_releases_guard_connection_and_finishes_request(self):
        self._check_loading_failure_cleanup("recommend")

    def _check_wait_timeout(self, fail_after_release):
        # TestClient cannot model a TCP disconnect. The caller times out waiting
        # for a Future while the real sync HTTP route continues on another thread.
        entered, release = Event(), Event()
        future = Future()
        original = self.dependencies.load_extractor
        def loader(settings):
            loaded = original(settings)
            def call(**kwargs):
                entered.set()
                if not release.wait(8): raise RuntimeError("test synchronization timeout")
                if fail_after_release: raise TypeError("controlled execution failure")
                return loaded.call(**kwargs)
            return LoadedCall(settings, call)
        self.runtime.dependencies = RealDependencyFactories(self.real_config, loader, self.dependencies.load_recommender)
        def execute():
            try: future.set_result(self.post())
            except BaseException as error: future.set_exception(error)
        thread = Thread(target=execute)
        thread.start()
        try:
            self.assertTrue(entered.wait(5))
            with self.assertRaises(FutureTimeout): future.result(timeout=0.05)
            self.assertTrue(thread.is_alive())
            self.assertEqual(self.row()["status"], "in_progress")
            self.assertEqual(self.post().json()["code"], "user_busy")
            end = self.client.post(f"/api/v1/sessions/{self.sid}/end", json={"user_id": 7})
            self.assertEqual(end.json()["code"], "user_busy")
            ids = self.runtime.run_sync(lambda r: [row[0] for row in r.store.conn.execute("SELECT request_id FROM turn_requests")])
            self.assertEqual(ids, [self.request["request_id"]])
            self.assertEqual(sum(n == "load_extract" for n, _ in self.records), 1)
        finally:
            release.set()
            thread.join(12)
        self.assertFalse(thread.is_alive())
        result = future.result(timeout=1)
        expected = "failed" if fail_after_release else "completed"
        self.assertEqual(self.row()["status"], expected)
        self.assertEqual(result.status_code, 500 if fail_after_release else 200)
        before = self.records[:]
        again = self.post()
        self.assertEqual(again.status_code, 409 if fail_after_release else 200)
        self.assertEqual(self.records, before)
        self.assertEqual(sum(n == "load_extract" for n, _ in self.records), 1)
        # No request was silently renumbered and the lock is available again.
        self.assertEqual(self.client.post("/api/v1/sessions", json={"user_id": 7, "request_id": "after-wait"}).status_code, 201)

    def test_caller_wait_timeout_does_not_cancel_or_duplicate_successful_sync_execution(self):
        self._check_wait_timeout(False)

    def test_caller_wait_timeout_does_not_duplicate_failed_sync_execution(self):
        self._check_wait_timeout(True)
