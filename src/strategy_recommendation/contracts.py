"""Module 4 read contracts: 07 v0.3 and 08 with team-confirmed field updates.

These types describe a projection, not the complete storage schema.
TypedDict provides static descriptions, not runtime payload validation.
"""

from enum import Enum
from typing import Literal, Mapping, NotRequired, Protocol, TypedDict


class Strategy(str, Enum):
    NO = "no"
    ALL = "all"
    SELECTIVE = "selective"


class Memory(TypedDict):
    """08 section 2 read projection; extra storage fields are preserved upstream.

    movie_id is an integer or null (08 sections 1 and 5). Its presence in
    every Memory is pending confirmation: the section 2 example omits it.
    No default ID, title normalization or schema completion is performed.
    """

    memory_id: int
    about: Literal["self", "partner", "child", "friend", "family", "other"]
    layer: Literal["short", "long", "event"]
    type: Literal["genre", "style", "actor", "director", "movie", "context", "constraint", "trait"]
    value: str
    movie_title: str | None
    movie_id: NotRequired[int | None]
    seen: Literal["yes", "no", "unknown"]
    sentiment: Literal["like", "dislike", "want", "neutral"]
    confidence: float
    status: Literal["active", "expired", "forgotten", "deleted"]
    source_text: str
    session_id: int
    created_at: str
    updated_at: str
    last_used_at: str


class RelevantMemory(Memory):
    """08 section 5 adds these fields to Memory.

    score's concrete numeric type/range is not specified: object deliberately
    leaves it opaque until member 1 confirms. Module 4 must not rerank it.
    """

    score: object
    match_reason: str


# Transparent 07 section 6 payload, not a second extraction schema.
# Future chat_turn must inspect extract_memories status before normalization:
# only a normal status permits None/null current_request to become {}.
# Extraction error must never be treated as an empty request. Which statuses
# count as normal must follow member 3's confirmed extraction contract.
# No Memory recommendation must not read historical messages or persistent
# memory, or receive prior-session information, including via indirect inputs.
# This boundary accepts a Mapping (including {}); no normalization is done here.
CurrentRequest = Mapping[str, object]


class MemoryRetrieval(Protocol):
    """Member 1 implements both read-only calls (08 section 5).

    User-not-found exceptions have no finalized type here.
    Member 1 owns relevance, priority and the strict total k limit, including
    short-term and negative memories. This contract implements no retrieval.
    """

    def get_all_memories(self, user_id: int, session_id: int) -> list[Memory]:
        ...

    def get_relevant_memories(
        self,
        user_id: int,
        session_id: int,
        current_request: CurrentRequest,
        k: int = 10,
    ) -> list[RelevantMemory]:
        ...