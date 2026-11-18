"""Offline coordinator contract and deterministic concurrency tests."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from threading import Event, Thread
import unittest

from storage_memory.store import MemoryStoreError
from strategy_recommendation.http_dto import HTTPDTOError, project_chat_response
from strategy_recommendation.request_coordinator import (
    CoordinatorError, ExecutionConfig, RequestCoordinator, fingerprint_chat_request,
)


def result_for(args):
    return {"user_id": args["user_id"], "session_id": args["session_id"], "turn_id": args["turn_id"],
            "strategy": args["strategy"], "status": "success", "reply": "推荐回复", "recommendations": [],
            "recommendation_cards": [], "recommendation_status": "saved", "usage_feedback_status": "skipped",
            "write_status": {"user_message": "confirmed", "candidates": "confirmed", "assistant_message": "confirmed", "memory_usage": "not_attempted"},
            "failed_steps": []}


class FakeRequestStore:
    def __init__(self):
        self.calls = []
        self.registration = {"turn_id": 11, "attempt": 3, "status": "new", "response": None}
        self.fail_result = {"status": "failed", "retryable": False}
        self.complete_result = {"duplicate": False}
        self.begin_error = self.complete_error = self.fail_error = None
        self.fingerprints = {}

    def begin_turn(self, user_id, session_id, request_id, fingerprint):
        self.calls.append(("begin", user_id, session_id, request_id, fingerprint))
        if self.begin_error: raise self.begin_error
        key = (user_id, request_id)
        signature = (session_id, fingerprint)
        if key in self.fingerprints and self.fingerprints[key] != signature:
            raise MemoryStoreError("request_conflict", "SECRET payload")
        self.fingerprints[key] = signature
        return deepcopy(self.registration)

    def complete_turn(self, user_id, session_id, request_id, attempt, response):
        self.calls.append(("complete", user_id, session_id, request_id, attempt, deepcopy(response)))
        if self.complete_error: raise self.complete_error
        if self.complete_result is not None:
            self.registration.update(status="completed", response=deepcopy(response))
        return deepcopy(self.complete_result)

    def fail_turn(self, user_id, session_id, request_id, attempt, error_code, retryable=True):
        self.calls.append(("fail", user_id, session_id, request_id, attempt, error_code, retryable))
        if self.fail_error: raise self.fail_error
        return deepcopy(self.fail_result)


class RequestCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.request = {"user_id": 7, "session_id": 3, "request_id": "r1", "strategy": "no", "message": " 当前消息 "}
        self.config = ExecutionConfig(candidate_limit=12, candidate_seed=31, max_recommendations=4,
                                      k=8, dependency_profile="offline-fixture-v1")
        self.store = FakeRequestStore()
        self.executions = []
        self.error = None
        self.result = None
        def runner(**args):
            self.executions.append(args)
            if self.error: raise self.error
            return deepcopy(self.result) if self.result is not None else result_for(args)
        self.runner = runner
        self.coordinator = RequestCoordinator(self.store, config=self.config, turn_runner=runner)
        self.dependencies = dict(storage=object(), movies=object(), extractor=object(), recommender=object())

    def run_request(self, request=None, coordinator=None):
        return (coordinator or self.coordinator).execute(self.request if request is None else request, **self.dependencies)

    def assert_code(self, code, operation):
        with self.assertRaises(CoordinatorError) as caught: operation()
        self.assertEqual(caught.exception.code, code)
        self.assertNotIn("SECRET", str(caught.exception))
        self.assertNotIn("message", caught.exception.context)
        self.assertNotIn("SECRET", json.dumps(caught.exception.context))

    def test_new_passes_allocated_turn_and_exact_configuration_and_completes_once(self):
        response = self.run_request()
        self.assertEqual(response["status"], "success")
        self.assertEqual(len(self.executions), 1)
        args = self.executions[0]
        for key in ("user_id", "session_id", "message", "strategy"):
            self.assertEqual(args[key], self.request[key])
        self.assertEqual(args["turn_id"], 11)
        for key in ("candidate_limit", "candidate_seed", "max_recommendations", "k"):
            self.assertEqual(args[key], getattr(self.config, key))
        self.assertEqual([c[0] for c in self.store.calls], ["begin", "complete"])
        self.assertEqual(self.store.calls[-1][1:5], (7, 3, "r1", 3))
        self.assertEqual(self.store.calls[-1][-1], response)

    def test_completed_returns_saved_response_without_new_execution_or_writes(self):
        first = self.run_request()
        self.executions.clear(); self.store.calls.clear()
        second = self.run_request()
        self.assertEqual(second, first)
        self.assertEqual(self.executions, [])
        self.assertEqual([c[0] for c in self.store.calls], ["begin"])
        second["write_status"]["candidates"] = "unknown"
        self.assertEqual(self.store.registration["response"], first)

    def test_completed_invalid_object_or_wrong_identity_is_rejected(self):
        for response in (None, [], {"SECRET": "x"}):
            self.store.registration.update(status="completed", response=response)
            self.assert_code("invalid_stored_response", self.run_request)
        self.assertEqual(self.executions, [])

    def test_same_request_different_payload_is_conflict(self):
        self.run_request()
        for changes in ({"message": "other"}, {"strategy": "all"}, {"session_id": 4}):
            self.assert_code("request_conflict", lambda: self.run_request(dict(self.request, **changes)))
        self.assertEqual(len(self.executions), 1)

    def test_retry_never_executes_and_uses_new_attempt_for_nonretryable_cleanup(self):
        self.store.registration.update(status="retry", attempt=4)
        self.assert_code("retry_disabled", self.run_request)
        self.assertEqual(self.executions, [])
        self.assertEqual(self.store.calls[-1], ("fail", 7, 3, "r1", 4, "retry_disabled", False))

    def test_retry_cleanup_needs_recovery_or_unknown(self):
        self.store.registration.update(status="retry")
        self.store.fail_result = {"status": "needs_recovery", "retryable": False}
        self.assert_code("request_needs_recovery", self.run_request)
        self.store.fail_error = RuntimeError("SECRET")
        self.assert_code("registration_unknown", self.run_request)
        self.assertEqual(self.executions, [])

    def test_invalid_registration_tokens_do_not_execute(self):
        for field in ("turn_id", "attempt"):
            for value in (True, 0, -1, "1"):
                self.store.registration = {"status": "new", "turn_id": 11, "attempt": 3, "response": None, field: value}
                self.assert_code("registration_unknown", self.run_request)
        self.assertEqual(self.executions, [])

    def test_begin_error_whitelist_and_unknown_text_sanitization(self):
        for code in ("request_in_progress", "request_needs_recovery", "request_failed", "request_conflict",
                     "session_not_found", "session_ended", "stale_attempt"):
            self.store.begin_error = MemoryStoreError(code, "SECRET")
            self.assert_code(code, self.run_request)
        self.store.begin_error = MemoryStoreError("SECRET", "SECRET")
        self.assert_code("registration_unknown", self.run_request)
        self.assertEqual(self.executions, [])

    def test_assistant_saved_partial_is_completed_without_rewriting_unknown_feedback(self):
        self.result = result_for(dict(self.request, turn_id=11))
        self.result.update(strategy="all", status="partial_success", usage_feedback_status="unknown",
                           failed_steps=[{"step": "memory_usage", "code": "dependency_error"}])
        self.result["write_status"]["memory_usage"] = "unknown"
        response = self.run_request(dict(self.request, strategy="all"))
        self.assertEqual(response["status"], "partial_success")
        self.assertEqual(response["usage_feedback_status"], "unknown")
        self.assertEqual(self.store.calls[-1][0], "complete")

    def test_assistant_unknown_is_not_completed_and_cleanup_may_require_recovery(self):
        self.result = result_for(dict(self.request, turn_id=11))
        self.result.update(status="partial_success", recommendation_status="generated",
                           failed_steps=[{"step": "assistant_message_save", "code": "dependency_error"}])
        self.result["write_status"]["assistant_message"] = "unknown"
        self.store.fail_result = {"status": "needs_recovery", "retryable": False}
        self.assert_code("request_needs_recovery", self.run_request)
        self.assertEqual([c[0] for c in self.store.calls], ["begin", "fail"])
        self.assertIs(self.store.calls[-1][-1], False)

    def test_not_attempted_assistant_is_failed_without_claiming_saved_response(self):
        self.result = result_for(dict(self.request, turn_id=11))
        self.result.update(status="failed", reply=None, recommendation_status="not_started",
                           failed_steps=[{"step": "extraction", "code": "dependency_error"}])
        self.result["write_status"].update(candidates="not_attempted", assistant_message="not_attempted")
        self.assert_code("chat_turn_failed", self.run_request)
        self.assertEqual(self.store.calls[-1][0], "fail")

    def test_runner_exception_cleans_up_once_and_does_not_leak(self):
        self.error = RuntimeError("SECRET request")
        self.assert_code("chat_turn_error", self.run_request)
        self.assertEqual([c[0] for c in self.store.calls], ["begin", "fail"])
        self.assertEqual(len(self.executions), 1)
        self.error = None
        self.assertEqual(self.run_request()["status"], "success")  # Lock released after unwind.

    def test_fail_exception_or_malformed_ack_is_unknown(self):
        self.error = RuntimeError("SECRET")
        self.store.fail_error = MemoryStoreError("stale_attempt", "SECRET")
        self.assert_code("registration_unknown", self.run_request)
        self.store.fail_error = None
        self.store.fail_result = {"status": "failed_retryable", "retryable": True}
        self.assert_code("registration_unknown", self.run_request)

    def test_complete_exception_never_fails_or_reexecutes_business(self):
        for error, code in ((RuntimeError("SECRET"), "registration_unknown"),
                            (MemoryStoreError("stale_attempt", "SECRET"), "stale_attempt"),
                            (MemoryStoreError("response_too_large", "SECRET"), "response_too_large")):
            self.store.calls.clear(); self.store.complete_error = error
            self.assert_code(code, self.run_request)
            self.assertEqual([c[0] for c in self.store.calls], ["begin", "complete"])
        self.assertEqual(len(self.executions), 3)

    def test_complete_unknown_ack_never_triggers_fail(self):
        self.store.complete_result = None
        self.assert_code("registration_unknown", self.run_request)
        self.assertEqual([c[0] for c in self.store.calls], ["begin", "complete"])

    def test_lost_complete_ack_can_later_recover_completed_response_without_reexecution(self):
        complete = self.store.complete_turn
        def committed_then_error(*args):
            complete(*args)
            raise RuntimeError("SECRET lost ack")
        self.store.complete_turn = committed_then_error
        self.assert_code("registration_unknown", self.run_request)
        response = self.run_request()
        self.assertEqual(response["status"], "success")
        self.assertEqual(len(self.executions), 1)
        self.assertNotIn("fail", [c[0] for c in self.store.calls])

    def test_invalid_request_is_rejected_before_registration(self):
        with self.assertRaises(HTTPDTOError): self.run_request(dict(self.request, turn_id=99))
        self.assertEqual(self.store.calls, [])

    def test_fingerprint_is_canonical_sha256_and_request_id_independent(self):
        fp = fingerprint_chat_request(self.request, self.config)
        data = {"fingerprint_version": 1, **{k: self.request[k] for k in ("user_id", "session_id", "strategy", "message")}, "execution": self.config.values()}
        expected = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()
        self.assertEqual(fp, expected)
        self.assertEqual(len(fp), 64)
        self.assertEqual(fp, fingerprint_chat_request(dict(reversed(list(self.request.items()))), self.config))
        self.assertEqual(fp, fingerprint_chat_request(dict(self.request, request_id="other"), self.config))
        for changes in ({"message": self.request["message"].strip()}, {"strategy": "all"}):
            self.assertNotEqual(fp, fingerprint_chat_request(dict(self.request, **changes), self.config))
        for changes in ({"candidate_limit": 13}, {"candidate_seed": None}, {"max_recommendations": 3}, {"k": 9}, {"dependency_profile": "fixture-v2"}):
            self.assertNotEqual(fp, fingerprint_chat_request(self.request, replace(self.config, **changes)))

    def test_execution_configuration_requires_explicit_valid_values(self):
        for changes in ({"candidate_limit": True}, {"candidate_seed": True}, {"k": 0}, {"max_recommendations": -1}, {"dependency_profile": " "}):
            with self.assertRaises(CoordinatorError): replace(self.config, **changes)
        with self.assertRaises(CoordinatorError): RequestCoordinator(self.store, config=None)

    def test_same_user_different_session_is_busy_across_coordinator_instances(self):
        entered, release = Event(), Event()
        outcomes = []
        def blocked(**args):
            entered.set()
            if not release.wait(5): raise RuntimeError("test timeout")
            return result_for(args)
        coordinator = RequestCoordinator(self.store, config=self.config, turn_runner=blocked)
        def run():
            try: outcomes.append(self.run_request(coordinator=coordinator))
            except Exception as error: outcomes.append(error)
        worker = Thread(target=run)
        worker.start()
        try:
            self.assertTrue(entered.wait(5))
            peer_store = FakeRequestStore()
            peer = RequestCoordinator(peer_store, config=self.config, turn_runner=self.runner)
            self.assert_code("user_busy", lambda: self.run_request(dict(self.request, session_id=4), peer))
            self.assertEqual(peer_store.calls, [])
        finally:
            release.set(); worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(outcomes[0]["status"], "success")

    def test_different_users_can_execute_while_first_user_is_blocked(self):
        entered, release = Event(), Event()
        errors = []
        def blocked(**args):
            entered.set()
            if not release.wait(5): raise RuntimeError("test timeout")
            return result_for(args)
        coordinator = RequestCoordinator(self.store, config=self.config, turn_runner=blocked)
        def run():
            try: self.run_request(coordinator=coordinator)
            except Exception as error: errors.append(error)
        worker = Thread(target=run); worker.start()
        try:
            self.assertTrue(entered.wait(5))
            peer = RequestCoordinator(FakeRequestStore(), config=self.config, turn_runner=self.runner)
            self.assertEqual(self.run_request(dict(self.request, user_id=8), peer)["status"], "success")
        finally:
            release.set(); worker.join(5)
        self.assertFalse(worker.is_alive()); self.assertEqual(errors, [])

    def test_lock_remains_held_until_completion_registration_finishes(self):
        entered, release = Event(), Event()
        errors = []
        original = self.store.complete_turn
        def blocked(*args):
            entered.set()
            if not release.wait(5): raise RuntimeError("test timeout")
            return original(*args)
        self.store.complete_turn = blocked
        def run():
            try: self.run_request()
            except Exception as error: errors.append(error)
        worker = Thread(target=run); worker.start()
        try:
            self.assertTrue(entered.wait(5))
            self.assert_code("user_busy", self.run_request)
            self.assertEqual(len(self.executions), 1)
        finally:
            release.set(); worker.join(5)
        self.assertFalse(worker.is_alive()); self.assertEqual(errors, [])

    def test_lock_remains_held_during_failure_cleanup(self):
        entered, release = Event(), Event()
        outcomes = []
        self.error = RuntimeError("SECRET")
        original = self.store.fail_turn
        def blocked(*args, **kwargs):
            entered.set()
            if not release.wait(5): raise RuntimeError("test timeout")
            return original(*args, **kwargs)
        self.store.fail_turn = blocked
        def run():
            try: self.run_request()
            except CoordinatorError as error: outcomes.append(error.code)
        worker = Thread(target=run); worker.start()
        try:
            self.assertTrue(entered.wait(5))
            self.assert_code("user_busy", self.run_request)
            self.assertEqual(len(self.executions), 1)
        finally:
            release.set(); worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(outcomes, ["chat_turn_error"])

    def test_wrong_result_or_completed_identity_is_rejected(self):
        self.result = result_for(dict(self.request, turn_id=99))
        self.assert_code("invalid_chat_result", self.run_request)
        self.assertEqual(self.store.calls[-1][0], "fail")
        wrong = project_chat_response("r1", self.result)
        self.store.registration.update(status="completed", response=wrong)
        self.assert_code("invalid_stored_response", self.run_request)

    def test_default_real_chat_turn_executes_once_with_offline_dependencies(self):
        from test_chat_turn import FakeStore, FakeMovieQuery, FakeExtractor, FakeRecommender
        from strategy_recommendation.adapters.storage import StorageAdapter
        calls = []
        coordinator = RequestCoordinator(self.store, config=self.config)
        response = coordinator.execute(self.request, storage=StorageAdapter(FakeStore(calls)),
                     movies=FakeMovieQuery(calls), extractor=FakeExtractor(calls), recommender=FakeRecommender(calls))
        self.assertEqual(response["status"], "success")
        self.assertEqual(response["turn_id"], 11)
        self.assertEqual(calls, ["save_user", "extract", "apply", "search", "generate", "save_assistant"])


if __name__ == "__main__":
    unittest.main()
