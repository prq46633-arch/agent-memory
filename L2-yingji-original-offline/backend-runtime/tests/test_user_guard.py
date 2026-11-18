"""The public user guard and Coordinator share exactly one process registry."""
from threading import Barrier, Event, Lock, Thread
import unittest

from strategy_recommendation.user_guard import acquire_user_guard, UserGuardError
from strategy_recommendation.request_coordinator import CoordinatorError, ExecutionConfig, RequestCoordinator
from test_request_coordinator import FakeRequestStore, result_for


class UserGuardTests(unittest.TestCase):
    def test_invalid_ids_are_rejected(self):
        for value in (True, False, 0, -1, "7", None):
            with self.subTest(value=value), self.assertRaises(UserGuardError) as caught:
                acquire_user_guard(value)
            self.assertEqual(caught.exception.code, "invalid_user_id")

    def test_non_reentrant_same_user_and_independent_users(self):
        with acquire_user_guard(17001):
            with self.assertRaises(UserGuardError) as caught:
                acquire_user_guard(17001)
            self.assertEqual(caught.exception.code, "user_busy")
            with acquire_user_guard(17002):
                pass
        with acquire_user_guard(17001):
            pass

    def test_exception_and_control_exception_release(self):
        for error in (RuntimeError("failure"), AssertionError("bug"), KeyboardInterrupt(), SystemExit()):
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(type(error)):
                    with acquire_user_guard(17003):
                        raise error
                with acquire_user_guard(17003):
                    pass

    def test_close_is_idempotent_but_closed_lease_is_not_reusable(self):
        lease = acquire_user_guard(17004)
        lease.close()
        lease.close()
        with self.assertRaises(RuntimeError):
            lease.__enter__()
        with acquire_user_guard(17004):
            pass

    def test_other_thread_cannot_release_owners_lease(self):
        lease = acquire_user_guard(17005)
        errors = []
        def release():
            try:
                lease.close()
            except RuntimeError as error:
                errors.append(str(error))
        thread = Thread(target=release)
        thread.start(); thread.join(5)
        try:
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, ["user_guard_thread_mismatch"])
            with self.assertRaises(UserGuardError):
                acquire_user_guard(17005)
        finally:
            lease.close()

    def test_registry_race_has_only_one_winner_until_release(self):
        barrier, release, attempted = Barrier(9), Event(), Event()
        results, guard = [], Lock()
        def worker():
            barrier.wait(timeout=5)
            lease = None
            try:
                lease = acquire_user_guard(17006)
                outcome = "acquired"
            except UserGuardError as error:
                outcome = error.code
            with guard:
                results.append(outcome)
                if len(results) == 8:
                    attempted.set()
            if lease is not None:
                try:
                    release.wait(5)
                finally:
                    lease.close()
        threads = [Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        try:
            barrier.wait(timeout=5)
            self.assertTrue(attempted.wait(5))
            self.assertEqual(results.count("acquired"), 1)
            self.assertEqual(results.count("user_busy"), 7)
            with acquire_user_guard(17007):
                pass
        finally:
            release.set()
            for thread in threads:
                thread.join(5)
        self.assertTrue(all(not thread.is_alive() for thread in threads))

    def test_external_write_guard_blocks_coordinator_before_registration(self):
        store = FakeRequestStore()
        coordinator = RequestCoordinator(store, config=ExecutionConfig(10, 31, 5, 10, "fixture"),
                                         turn_runner=lambda **args: result_for(args))
        request = dict(user_id=17008, session_id=1, request_id="r", strategy="no", message="hello")
        deps = dict(storage=object(), movies=object(), extractor=object(), recommender=object())
        with acquire_user_guard(17008):
            with self.assertRaises(CoordinatorError) as caught:
                coordinator.execute(request, **deps)
            self.assertEqual(caught.exception.code, "user_busy")
            self.assertEqual(store.calls, [])
        self.assertEqual(coordinator.execute(request, **deps)["status"], "success")

    def test_coordinator_holds_shared_guard_through_completion(self):
        entered, release = Event(), Event()
        store = FakeRequestStore()
        complete = store.complete_turn
        def blocked(*args):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test timeout")
            return complete(*args)
        store.complete_turn = blocked
        coordinator = RequestCoordinator(store, config=ExecutionConfig(10, 31, 5, 10, "fixture"),
                                         turn_runner=lambda **args: result_for(args))
        errors = []
        def run():
            try:
                coordinator.execute(dict(user_id=17009, session_id=1, request_id="r", strategy="no", message="hello"),
                    storage=object(), movies=object(), extractor=object(), recommender=object())
            except Exception as error:
                errors.append(error)
        thread = Thread(target=run); thread.start()
        try:
            self.assertTrue(entered.wait(5))
            with self.assertRaises(UserGuardError):
                acquire_user_guard(17009)
            with acquire_user_guard(17010):
                pass
        finally:
            release.set(); thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        with acquire_user_guard(17009):
            pass
