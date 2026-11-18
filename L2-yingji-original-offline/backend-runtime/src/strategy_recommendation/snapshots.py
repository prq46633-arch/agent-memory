"""Versioned content snapshots, not request recovery or usage-write receipts."""

from datetime import datetime
from typing import Literal, TypedDict

from .contracts import Strategy
from .dto import DTOConsistencyError, RecommendationCard, collect_used_memory_ids, project_recommendation_cards
from .validation import ValidatedRecommendation

SnapshotStatus = Literal["complete", "legacy", "missing", "unsupported", "invalid"]


class AssistantSnapshot(TypedDict):
    snapshot_version: int
    strategy: str
    recommendations: list[RecommendationCard]


class ParsedSnapshot(TypedDict):
    strategy: str | None
    snapshot_status: SnapshotStatus
    recommendations: list[RecommendationCard | ValidatedRecommendation] | None


class HistoryMessage(ParsedSnapshot):
    message_id: int
    session_id: int
    turn_id: int
    role: str
    text: str
    created_at: str


class SnapshotConsistencyError(ValueError):
    """Fixed safe codes; malformed contents are never included in errors."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _strategy(value: object) -> str:
    if not isinstance(value, (str, Strategy)) or value not in ("no", "all", "selective"):
        raise SnapshotConsistencyError("invalid_strategy")
    return Strategy(value).value


def _cards(value: object) -> list[RecommendationCard]:
    if not isinstance(value, list):
        raise SnapshotConsistencyError("invalid_cards")
    recs, movies = [], []
    fields = {"movie_id", "title", "year", "genres", "reason", "used_memory_ids"}
    for card in value:
        if not isinstance(card, dict) or set(card) != fields:
            raise SnapshotConsistencyError("invalid_card")
        recs.append({k: card[k] for k in ("movie_id", "reason", "used_memory_ids")})
        movies.append({k: card[k] for k in ("movie_id", "title", "year", "genres")})
    try:
        return project_recommendation_cards(recs, movies)
    except DTOConsistencyError:
        raise SnapshotConsistencyError("invalid_cards") from None


def _check_no(strategy, recommendations):
    if strategy == "no" and any(r["used_memory_ids"] for r in recommendations):
        raise SnapshotConsistencyError("no_memory_violation")


def build_assistant_snapshot(
    strategy: Strategy | str, recommendation_cards: list[RecommendationCard],
) -> AssistantSnapshot:
    """Copy six-field cards; omit reply, IDs of messages and final execution state."""
    selected = _strategy(strategy)
    cards = _cards(recommendation_cards)
    _check_no(selected, cards)
    return {"snapshot_version": 1, "strategy": selected, "recommendations": cards}


def parse_assistant_snapshot(meta: object) -> ParsedSnapshot:
    """Decoded Message.meta only (not JSON text). Unknown/invalid returns null,
    not an invented empty recommendation list. Legacy never claims completeness.
    Exact keys are required for v1 and legacy; unsupported versions are not read.
    """
    def unavailable(status):
        return {"strategy": None, "snapshot_status": status, "recommendations": None}
    if meta is None:
        return unavailable("missing")
    if not isinstance(meta, dict):
        return unavailable("invalid")
    if "snapshot_version" in meta:
        version = meta["snapshot_version"]
        if type(version) is not int or version <= 0:
            return unavailable("invalid")
        if version != 1:
            return unavailable("unsupported")
        if set(meta) != {"snapshot_version", "strategy", "recommendations"}:
            return unavailable("invalid")
        try:
            snapshot = build_assistant_snapshot(meta["strategy"], meta["recommendations"])
        except SnapshotConsistencyError:
            return unavailable("invalid")
        return {"strategy": snapshot["strategy"], "snapshot_status": "complete",
                "recommendations": snapshot["recommendations"]}
    if not {"strategy", "recommendations"}.issubset(meta):
        return unavailable("unsupported")
    if set(meta) != {"strategy", "recommendations"}:
        return unavailable("invalid")
    try:
        selected = _strategy(meta["strategy"])
        items = meta["recommendations"]
        if not isinstance(items, list):
            raise SnapshotConsistencyError("invalid_legacy")
        recs, recovered = [], []
        for item in items:
            if not isinstance(item, dict):
                raise SnapshotConsistencyError("invalid_legacy")
            if set(item) == {"movie_id", "reason", "used_memory_ids"}:
                copy = {"movie_id": item["movie_id"], "reason": item["reason"],
                        "used_memory_ids": list(item["used_memory_ids"]) if isinstance(item["used_memory_ids"], list) else item["used_memory_ids"]}
                recovered.append(copy)
            else:
                recovered.append(_cards([item])[0])
            recs.append({k: item[k] for k in ("movie_id", "reason", "used_memory_ids")})
        collect_used_memory_ids(recs)  # Public DTO structural checks, no authorization claim.
        _check_no(selected, recs)
    except (SnapshotConsistencyError, DTOConsistencyError):
        return unavailable("invalid")
    return {"strategy": selected, "snapshot_status": "legacy", "recommendations": recovered}


def project_history_message(message: dict[str, object]) -> HistoryMessage:
    """Project get_messages dictionaries. Require stored UTC seconds timestamp;
    preserve it verbatim. Null/datetime/offset timestamps are rejected, not guessed.
    Unknown Message extension keys are omitted; malformed core fields raise.
    User meta is ignored: missing describes no assistant snapshot, not failure.
    """
    if not isinstance(message, dict) or not all(k in message for k in
            ("message_id", "session_id", "turn_id", "role", "text", "created_at", "meta")):
        raise SnapshotConsistencyError("invalid_message")
    for key in ("message_id", "session_id", "turn_id"):
        if type(message[key]) is not int or message[key] <= 0:
            raise SnapshotConsistencyError("invalid_message_id")
    if message["role"] not in ("user", "assistant") or not isinstance(message["text"], str):
        raise SnapshotConsistencyError("invalid_message")
    stamp = message["created_at"]
    if not isinstance(stamp, str):
        raise SnapshotConsistencyError("invalid_created_at")
    try:
        parsed = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise SnapshotConsistencyError("invalid_created_at") from None
    if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") != stamp:
        raise SnapshotConsistencyError("invalid_created_at")
    snapshot = parse_assistant_snapshot(message["meta"] if message["role"] == "assistant" else None)
    return {**{k: message[k] for k in ("message_id", "session_id", "turn_id", "role", "text", "created_at")}, **snapshot}
