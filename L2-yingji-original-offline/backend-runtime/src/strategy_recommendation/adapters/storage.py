"""Storage parameter adapter; the caller owns the injected store lifecycle."""

from collections.abc import Mapping
from typing import Any, Protocol, cast

from ..contracts import CurrentRequest, Memory, RelevantMemory


class ReadableMemoryStore(Protocol):
    """Structural dependency only; importing member 1 is not required."""

    def get_all_memories(self, user_id: int, session_id: int) -> list[dict[str, Any]]:
        ...

    def get_relevant_memories(
        self, user_id: int, session_id: int,
        current_request: dict[str, Any] | None = None,
        k: int | None = None,
    ) -> list[dict[str, Any]]:
        ...


class CandidateMemoryStore(Protocol):
    """Additional injected capability required only for candidate writes."""

    def apply_candidates(
        self, user_id: int, session_id: int, turn_id: int, payload: dict[str, Any],
    ) -> dict[str, Any]:
        ...

class UsageMemoryStore(Protocol):
    """Injected usage-feedback capability, independent of retrieval."""

    def mark_used(self, user_id: int, memory_ids: list[int]) -> None:
        ...

class MessageMemoryStore(Protocol):
    """Message persistence capability supplied by the injected store."""

    def append_message(
        self, user_id: int, session_id: int, turn_id: int, role: str, text: str,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ...

    def get_messages(
        self, user_id: int, session_id: int, last_n: int | None = None,
    ) -> list[dict[str, Any]]:
        ...

class SessionMemoryStore(Protocol):
    """Session capability; lifecycle rules remain owned by member 1."""

    def start_session(self, user_id: int) -> int:
        ...

    def end_session(self, user_id: int, session_id: int) -> list[dict[str, Any]]:
        ...

class StorageAdapter:
    """Wrap an already-created compatible store, without opening connections.

    No global store, retrieval algorithm or exception translation is provided.
    Results are returned by identity; casts describe the provider's contract,
    not runtime validation. Callers must not mutate storage-owned records.
    """

    def __init__(self, store: ReadableMemoryStore):
        self._store = store

    def get_all_memories(self, user_id: int, session_id: int) -> list[Memory]:
        return cast(list[Memory], self._store.get_all_memories(user_id, session_id))

    def get_relevant_memories(
        self, user_id: int, session_id: int,
        current_request: CurrentRequest | None, k: int = 10,
    ) -> list[RelevantMemory]:
        """Adapt Mapping/None only, forwarding k explicitly without reranking.

        The future orchestrator must check extraction status before passing
        None: an extraction error must not become a normal empty request.
        dict() is a shallow parameter conversion, not a new extraction schema;
        the injected read-only provider must not mutate nested request values.
        """
        if current_request is None:
            request = {}
        elif isinstance(current_request, Mapping):
            request = dict(current_request)
        else:
            raise TypeError("current_request must be a Mapping or None")
        return cast(list[RelevantMemory], self._store.get_relevant_memories(
            user_id, session_id, request, k=k,
        ))

    def apply_candidates(
        self, user_id: int, session_id: int, turn_id: int, payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Forward the complete extraction payload and provider result unchanged.

        Using this method requires a store with CandidateMemoryStore capability.
        All statuses, including empty/error, are passed through. Extraction retry
        policy and when to record a turn belong to the future orchestrator.
        This adapter performs no candidate validation, turn allocation, duplicate
        detection or transaction management. It does not mutate payload; the
        injected provider is responsible for its own input-handling contract.
        """
        return cast(CandidateMemoryStore, self._store).apply_candidates(
            user_id, session_id, turn_id, payload,
        )

    def mark_used(self, user_id: int, memory_ids: list[int]) -> None:
        """Forward only caller-supplied IDs and return the provider result.

        Future result validation and orchestration choose actually used IDs.
        This method neither retrieves memories nor changes, deduplicates,
        sorts or validates IDs. Ownership checks and updates belong to member 1;
        exceptions propagate unchanged. No database lifecycle is managed here.
        """
        return cast(UsageMemoryStore, self._store).mark_used(user_id, memory_ids)

    def append_message(
        self, user_id: int, session_id: int, turn_id: int, role: str, text: str,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Forward message data; member 1 owns duplicate/conflict semantics.

        Ownership checking and writes share member 1's transaction; no separate
        session precheck is performed here. No turn allocation, meta rewriting
        or save scheduling is performed.
        Message-key deduplication does not provide HTTP /chat request_id
        idempotency; that remains the future orchestrator's responsibility.
        """
        return cast(MessageMemoryStore, self._store).append_message(
            user_id, session_id, turn_id, role, text, meta=meta,
        )

    def get_messages(
        self, user_id: int, session_id: int, last_n: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return provider messages unchanged; last_n counts turns, not messages.

        The provider owns ordering, window selection and session ownership
        checks. Calling this method is not permitted in No Memory recommendation.
        """
        return cast(MessageMemoryStore, self._store).get_messages(
            user_id, session_id, last_n=last_n,
        )

    def start_session(self, user_id: int) -> int:
        """Return the provider's session ID; do not orchestrate other sessions.

        Member 1 may settle its own timed-out sessions internally. Explicit
        end-old/start-new ordering belongs to future application orchestration.
        """
        return cast(SessionMemoryStore, self._store).start_session(user_id)

    def end_session(self, user_id: int, session_id: int) -> list[dict[str, Any]]:
        """Return the provider's changes unchanged, including [] on repetition.

        Member 1 owns expiration, decay, forgetting and missing-session errors.
        This adapter performs no extra lookup, update or duplicate detection.
        """
        return cast(SessionMemoryStore, self._store).end_session(user_id, session_id)
