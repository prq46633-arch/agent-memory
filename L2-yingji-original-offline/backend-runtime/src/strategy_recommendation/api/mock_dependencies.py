"""Explicit offline demonstration dependencies, not model implementations."""
from dataclasses import dataclass
import json
from typing import Callable

from ..chat_turn import DependencyFailure, MemoryExtractor, RecommendationGenerator

MOCK_DEPENDENCY_PROFILE = "mock-empty-extractor-v1+candidate-order-recommender-v1"


class MockExtractor:
    def extract(self, *, message: str) -> dict[str, object]:
        if not isinstance(message, str) or not message.strip():
            raise DependencyFailure("mock_invalid_message")
        return {"status": "empty", "source_text": message,
                "candidates": [], "current_request": {}}


class MockRecommender:
    def generate(self, *, system_prompt: str, user_prompt: str) -> object:
        # Consume only the current explicit prompt. No global/history/store access.
        if not isinstance(system_prompt, str) or not isinstance(user_prompt, str):
            raise DependencyFailure("mock_invalid_prompt")
        try:
            payload = json.loads(user_prompt)
        except json.JSONDecodeError:
            raise DependencyFailure("mock_invalid_prompt") from None
        if (not isinstance(payload, dict) or not isinstance(payload.get("candidates"), list)
                or type(payload.get("max_recommendations")) is not int
                or payload["max_recommendations"] <= 0):
            raise DependencyFailure("mock_invalid_prompt")
        selected = payload["candidates"][:payload["max_recommendations"]]
        if any(not isinstance(movie, dict) or type(movie.get("movie_id")) is not int
               or movie["movie_id"] <= 0 for movie in selected):
            raise DependencyFailure("mock_invalid_prompt")
        return {"recommendations": [
            {"movie_id": movie["movie_id"],
             "reason": "演示推荐：按本轮候选顺序选择，不代表真实模型判断。",
             "used_memory_ids": []} for movie in selected]}


@dataclass(frozen=True)
class DependencyFactories:
    profile: str
    extractor: Callable[[], MemoryExtractor]
    recommender: Callable[[], RecommendationGenerator]
    mode: str = "mock"

    def __post_init__(self):
        if (not isinstance(self.profile, str) or not self.profile.strip()
                or not callable(self.extractor) or not callable(self.recommender)
                or self.mode != "mock"):
            raise ValueError("invalid_dependency_factories")


MOCK_DEPENDENCIES = DependencyFactories(MOCK_DEPENDENCY_PROFILE, MockExtractor, MockRecommender)
