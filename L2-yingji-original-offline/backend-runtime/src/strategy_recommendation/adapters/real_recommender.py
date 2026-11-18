"""Injected parsed-result boundary; no SDK loading, JSON repair or outer retries."""
from copy import deepcopy
from dataclasses import dataclass
import math
from typing import Callable

from ..chat_turn import DependencyFailure


class RecommenderContractError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class RecommenderAdapter:
    llm_call: Callable
    profile: str
    temperature: float = 0.0

    def __post_init__(self):
        if (not callable(self.llm_call) or not isinstance(self.profile, str)
                or not self.profile.strip() or type(self.temperature) not in (int, float)
                or not math.isfinite(self.temperature)):
            raise RecommenderContractError("invalid_recommender_config")

    def generate(self, *, system_prompt: str, user_prompt: str) -> dict:
        if any(not isinstance(p, str) or not p.strip() for p in (system_prompt, user_prompt)):
            raise RecommenderContractError("invalid_recommender_input")
        try:
            result = self.llm_call(prompt=user_prompt, system_prompt=system_prompt,
                                   temperature=self.temperature)
        except DependencyFailure:
            raise DependencyFailure("recommender_dependency_failed") from None
        if not isinstance(result, dict) or type(result.get("success")) is not bool:
            raise RecommenderContractError("invalid_llm_result")
        if result["success"] is False:
            raise DependencyFailure("recommender_dependency_failed")
        if (result.get("error") is not None or not isinstance(result.get("content"), str)
                or not result["content"].strip()):
            raise RecommenderContractError("invalid_llm_result")
        parsed = result.get("parsed")
        if not isinstance(parsed, dict) or not parsed:
            raise RecommenderContractError("invalid_parsed_result")
        # Recommendation schema/authorization is exclusively Validation's job.
        return deepcopy(parsed)
