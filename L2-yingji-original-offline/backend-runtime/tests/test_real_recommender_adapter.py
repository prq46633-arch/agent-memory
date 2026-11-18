"""Offline LLM wrapper boundary: no provider import, parsing or retries."""
from copy import deepcopy
import unittest

from strategy_recommendation.adapters.real_recommender import RecommenderAdapter, RecommenderContractError
from strategy_recommendation.chat_turn import DependencyFailure


def wrapper(parsed=None):
    return {"success": True, "content": "model output", "error": None,
            "parsed": {"recommendations": []} if parsed is None else parsed}


class RecommenderAdapterTests(unittest.TestCase):
    def run_result(self, value):
        return RecommenderAdapter(lambda **kw: value, "fake-model-v1").generate(system_prompt="system", user_prompt="user")

    def test_exact_prompt_mapping_profile_and_single_call(self):
        calls = []
        def llm(**kw):
            calls.append(kw)
            return wrapper()
        adapter = RecommenderAdapter(llm, "fake-model-temperature-v1", 0.25)
        self.assertEqual(adapter.generate(system_prompt=" system ", user_prompt=" user "), {"recommendations": []})
        self.assertEqual(calls, [{"prompt": " user ", "system_prompt": " system ", "temperature": 0.25}])
        self.assertEqual(adapter.profile, "fake-model-temperature-v1")

    def test_parsed_only_unchanged_and_isolated(self):
        parsed = {"recommendations": [{"movie_id": 42, "reason": " Unicode 理由 ", "used_memory_ids": [8, 3]}]}
        data = wrapper(parsed)
        original = deepcopy(data)
        output = self.run_result(data)
        self.assertEqual(output, parsed)
        output["recommendations"][0]["used_memory_ids"].append(9)
        self.assertEqual(data, original)
        self.assertNotIn("content", output)

    def test_failed_wrapper_is_safe_dependency_failure(self):
        for data in ({"success": False, "error": "SECRET key", "parsed": {}},):
            with self.assertRaises(DependencyFailure) as caught: self.run_result(data)
            self.assertEqual(str(caught.exception), "recommender_dependency_failed")

    def test_invalid_wrappers_and_parsed_types_rejected(self):
        for data in (None, [], {}, {"success": 1}, {**wrapper(), "error": "SECRET"},
                     {**wrapper(), "content": None}, {**wrapper(), "content": ""}):
            with self.subTest(data=data), self.assertRaises(RecommenderContractError): self.run_result(data)
        for parsed in (None, {}, [], "{}", 1, True):
            with self.subTest(parsed=parsed), self.assertRaises(RecommenderContractError):
                self.run_result({**wrapper(), "parsed": parsed})

    def test_recommendation_schema_is_left_to_validation(self):
        # This is parsed JSON, but not a valid recommendation. Adapter must not repair it.
        parsed = {"unexpected": [1]}
        self.assertEqual(self.run_result(wrapper(parsed)), parsed)

    def test_known_failure_sanitized_unknown_errors_not_swallowed_and_no_retry(self):
        for error in (DependencyFailure("SECRET"), TypeError("SECRET"), NotImplementedError("SECRET")):
            calls = []
            def llm(**kw):
                calls.append(kw)
                raise error
            with self.assertRaises(type(error)) as caught:
                RecommenderAdapter(llm, "fake").generate(system_prompt="s", user_prompt="u")
            self.assertEqual(len(calls), 1)
            if isinstance(error, DependencyFailure): self.assertNotIn("SECRET", str(caught.exception))
            else: self.assertIs(caught.exception, error)

    def test_invalid_config_and_no_eager_call(self):
        calls = []
        RecommenderAdapter(lambda **kw: calls.append(kw), "fake")
        self.assertEqual(calls, [])
        for temperature in (True, float("nan"), float("inf"), "0"):
            with self.subTest(temperature=temperature), self.assertRaises(RecommenderContractError):
                RecommenderAdapter(lambda: None, "fake", temperature)
        with self.assertRaises(RecommenderContractError): RecommenderAdapter(None, "fake")
        with self.assertRaises(RecommenderContractError): RecommenderAdapter(lambda: None, "")
