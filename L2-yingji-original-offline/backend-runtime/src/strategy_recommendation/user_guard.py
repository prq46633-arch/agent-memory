"""Shared nonblocking user guard, for one process/worker only.

Coordinator acquires internally. Other write entry points may acquire this guard,
but must never wrap Coordinator.execute in the same non-reentrant user guard.
No retries, queue, stale takeover, lock expiry or cross-process guarantee.
"""
from threading import Lock, get_ident


class UserGuardError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


_REGISTRY_GUARD = Lock()
_USER_LOCKS = {}  # Stable identities, retained for the lifetime of the process.


class _UserLease:
    def __init__(self, lock):
        self._lock = lock
        self._owner = get_ident()
        self._closed = False

    def close(self):
        if get_ident() != self._owner:
            raise RuntimeError("user_guard_thread_mismatch")
        if not self._closed:
            self._lock.release()
            self._closed = True

    def __enter__(self):
        if self._closed:
            raise RuntimeError("user_guard_already_released")
        return self

    def __exit__(self, *args):
        self.close()


def acquire_user_guard(user_id: int) -> _UserLease:
    """Acquire immediately or raise user_busy; release on the same thread.

    The lease must cover synchronous execution AND completion/failure cleanup.
    Never release it while detached writers still run.
    """
    if type(user_id) is not int or user_id <= 0:
        raise UserGuardError("invalid_user_id")
    with _REGISTRY_GUARD:
        lock = _USER_LOCKS.setdefault(user_id, Lock())
    if not lock.acquire(blocking=False):
        raise UserGuardError("user_busy")
    return _UserLease(lock)
