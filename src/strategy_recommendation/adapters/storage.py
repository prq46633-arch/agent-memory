"""Read-only parameter adapter; the caller owns the injected store lifecycle."""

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