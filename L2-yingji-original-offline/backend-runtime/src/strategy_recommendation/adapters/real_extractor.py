"""Injected synchronous extraction boundary; does not load a model or credentials.

Create one adapter per request. The caller must bind the same identity supplied to
chat_turn. Runtime factory integration and producer repair policy remain pending.
"""
from copy import deepcopy
from dataclasses import dataclass
import math
from typing import Callable

from storage_memory.models import (
    ABOUT_VALUES, LAYER_VALUES, TYPE_VALUES, SEEN_VALUES, SENTIMENT_VALUES,
    STRENGTH_VALUES,
)
from ..chat_turn import DependencyFailure


class ExtractorContractError(ValueError):
    """Internal contract failure; its fixed code contains no producer data."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class RequestContext:
    user_id: int
    session_id: int

    def __post_init__(self):
        if any(type(v) is not int or v <= 0 for v in (self.user_id, self.session_id)):
            raise ExtractorContractError("invalid_request_context")


def _candidate(candidate):
    if not isinstance(candidate, dict):
        raise ExtractorContractError("invalid_candidate")
    enums = {"intent": ("assert", "forget"), "about": ABOUT_VALUES,
             "layer": LAYER_VALUES, "type": TYPE_VALUES, "seen": SEEN_VALUES,
             "sentiment": SENTIMENT_VALUES, "strength": STRENGTH_VALUES}
    for key, choices in enums.items():
        if not isinstance(candidate.get(key), str) or candidate[key] not in choices:
            raise ExtractorContractError("invalid_candidate")
    for key in ("value", "evidence"):
        if not isinstance(candidate.get(key), str) or not candidate[key].strip():
            raise ExtractorContractError("invalid_candidate")
    allowed = set(enums) | {"value", "evidence", "movie_title", "movie_year", "certainty"}
    if set(candidate) - allowed:
        raise ExtractorContractError("unsupported_candidate_fields")
    if candidate.get("movie_title") is not None and not isinstance(candidate["movie_title"], str):
        raise ExtractorContractError("invalid_candidate")
    if candidate.get("movie_year") is not None and type(candidate["movie_year"]) is not int:
        raise ExtractorContractError("invalid_candidate")
    if "certainty" in candidate and (type(candidate["certainty"]) not in (int, float)
            or not math.isfinite(candidate["certainty"]) or not 0 <= candidate["certainty"] <= 1):
        raise ExtractorContractError("invalid_candidate")
    if candidate["type"] == "movie" and (candidate["layer"] != "event" or not candidate.get("movie_title")):
        raise ExtractorContractError("invalid_candidate")


@dataclass(frozen=True)
class ExtractorAdapter:
    extract_call: Callable
    context: RequestContext
    profile: str

    def __post_init__(self):
        if (not callable(self.extract_call) or type(self.context) is not RequestContext
                or not isinstance(self.profile, str) or not self.profile.strip()):
            raise ExtractorContractError("invalid_extractor_config")

    def extract(self, *, message: str) -> dict[str, object]:
        if not isinstance(message, str) or not message.strip():
            raise ExtractorContractError("invalid_extractor_input")
        try:
            result = self.extract_call(user_id=self.context.user_id,
                session_id=self.context.session_id, current_message=message,
                recent_dialogue=None)
        except DependencyFailure:
            raise DependencyFailure("extractor_dependency_failed") from None
        if not isinstance(result, dict):
            raise ExtractorContractError("invalid_extractor_result")
        status = result.get("status")
        if not isinstance(status, str) or status not in ("ok", "empty", "error"):
            raise ExtractorContractError("invalid_extractor_status")
        if result.get("source_text") != message:
            raise ExtractorContractError("source_text_mismatch")
        if status == "error":
            raise DependencyFailure("extractor_dependency_failed")
        candidates = result.get("candidates")
        if not isinstance(candidates, list) or (status == "empty" and candidates):
            raise ExtractorContractError("invalid_candidates")
        for candidate in candidates:
            _candidate(candidate)
        # Detect the audited producer's non-dict-dropping path without repairing
        # its raw values or keeping evaluation data on this request object.
        raw = result.get("raw_parsed")
        if isinstance(raw, dict) and isinstance(raw.get("candidates"), list):
            if any(not isinstance(c, dict) for c in raw["candidates"]):
                raise ExtractorContractError("discarded_invalid_candidate")
        request = result.get("current_request")
        if request is None:
            request = {}
        if not isinstance(request, dict):
            raise ExtractorContractError("invalid_current_request")
        # Explicit top-level projection: execution metadata/raw_parsed never enter storage.
        return deepcopy({"status": status, "source_text": message,
                         "candidates": candidates, "current_request": request})
