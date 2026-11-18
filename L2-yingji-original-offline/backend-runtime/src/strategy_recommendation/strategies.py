"""Minimal memory selection; retrieval remains owned by member 1."""

from collections.abc import Mapping

from .contracts import CurrentRequest, Memory, MemoryRetrieval, RelevantMemory, Strategy


def select_no_memories(
    strategy: Strategy | str,
    message: str,
    current_request: CurrentRequest,
) -> list[Memory]:
    """Return no historical memories, accepting only the exact no strategy.

    message and current_request are caller-supplied current-turn inputs.
    Neither is read, inferred, rewritten or enriched here. The caller and
    member 3 must ensure extraction did not introduce historical preferences;
    this function cannot verify provenance or guarantee end-to-end isolation.
    No storage, seen-movie or chat-history access is accepted or performed.
    """
    if not isinstance(strategy, (str, Strategy)) or strategy != Strategy.NO:
        raise ValueError("select_no_memories accepts only strategy='no'")
    return []

def select_all_memories(
    strategy: Strategy | str,
    user_id: int,
    session_id: int,
    storage: MemoryRetrieval,
) -> list[Memory]:
    """Return member 1's complete valid-memory list unchanged.

    Member 1 owns validity and session scope. No filtering, sorting, copying,
    deduplication or truncation is performed. Storage exceptions propagate.
    Future recommendation generation must explicitly handle All Memory
    context limits and must never silently truncate this list.
    """
    if not isinstance(strategy, (str, Strategy)) or strategy != Strategy.ALL:
        raise ValueError("select_all_memories accepts only strategy='all'")
    return storage.get_all_memories(user_id, session_id)

def select_selective_memories(
    strategy: Strategy | str,
    user_id: int,
    session_id: int,
    current_request: CurrentRequest,
    storage: MemoryRetrieval,
    k: int = 10,
) -> list[RelevantMemory]:
    """Pass through member 1's selection, enforcing its strict total k limit.

    No scoring, sorting, filtering or augmentation is performed. The same
    request and returned objects are retained; storage exceptions propagate.
    Only Mapping requests are supported by the current contract. Null or
    missing requests are not normalized; their semantics remain pending.
    """
    if not isinstance(strategy, (str, Strategy)) or strategy != Strategy.SELECTIVE:
        raise ValueError("select_selective_memories accepts only strategy='selective'")
    if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
        raise ValueError("k must be a positive integer (not bool)")
    if not isinstance(current_request, Mapping):
        raise TypeError("current_request must be a Mapping")
    memories = storage.get_relevant_memories(user_id, session_id, current_request, k=k)
    if len(memories) > k:
        raise ValueError(
            f"get_relevant_memories contract violation: returned {len(memories)} memories for k={k}"
        )
    return memories
