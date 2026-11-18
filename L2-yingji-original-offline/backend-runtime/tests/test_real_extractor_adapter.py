"""Offline injected extractor and real orchestration compatibility tests."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import FrozenInstanceError
from threading import Barrier
import json
import unittest

import test_chat_turn as turns
import test_request_coordinator as requests
from strategy_recommendation.adapters.real_extractor import (
    ExtractorAdapter, ExtractorContractError, RequestContext,
)
from strategy_recommendation.adapters.real_recommender import RecommenderAdapter
from strategy_recommendation.adapters.storage import StorageAdapter
from strategy_recommendation.api.mock_dependencies import MockExtractor
from strategy_recommendation.chat_turn import DependencyFailure, chat_turn
from strategy_recommendation.request_coordinator import RequestCoordinator, ExecutionConfig, CoordinatorError


def packet(message=" current "):
    return {"status": "ok", "source_text": message, "current_request": {},
            "candidates": [{"intent": "assert", "about": "self", "layer": "short",
                "type": "genre", "value": "comedy", "seen": "unknown",
                "sentiment": "want", "strength": "medium", "evidence": "current"}]}


class ExtractorAdapterTests(unittest.TestCase):
    def adapter(self, result):
        return ExtractorAdapter(lambda **kw: result, RequestContext(7, 3), "fake-extractor-v1")

    def test_ok_and_deep_isolation(self):
        data = packet()
        data["raw_parsed"] = deepcopy(data)
        original = deepcopy(data)
        output = self.adapter(data).extract(message=" current ")
        self.assertEqual(set(output), {"status", "source_text", "candidates", "current_request"})
        output["candidates"][0]["value"] = "changed"
        self.assertEqual(data, original)

    def test_empty_and_missing_or_null_current_request(self):
        for value in ("missing", None, {}):
            with self.subTest(value=value):
                data = packet()
                data.update(status="empty", candidates=[])
                if value == "missing": del data["current_request"]
                else: data["current_request"] = value
                self.assertEqual(self.adapter(data).extract(message=" current ")["current_request"], {})

    def test_error_is_failure_without_sensitive_error_text(self):
        data = packet()
        data.update(status="error", error_message="SECRET api-key")
        with self.assertRaises(DependencyFailure) as caught:
            self.adapter(data).extract(message=" current ")
        self.assertEqual(str(caught.exception), "extractor_dependency_failed")

    def test_invalid_packets_rejected(self):
        invalid = [None, [], {}, {**packet(), "source_text": "other"},
                   {**packet(), "status": "unknown"}, {**packet(), "candidates": None},
                   {**packet(), "current_request": []}, {**packet(), "status": "empty"}]
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(ExtractorContractError):
                self.adapter(data).extract(message=" current ")

    def test_invalid_candidates_not_dropped_or_repaired(self):
        for candidate in (None, [], "invalid", {**packet()["candidates"][0], "strength": None},
                          {**packet()["candidates"][0], "value": 1},
                          {**packet()["candidates"][0], "movie_year": True},
                          {**packet()["candidates"][0], "certainty": True},
                          {**packet()["candidates"][0], "type": "movie", "movie_title": "Film"}):
            with self.subTest(candidate=candidate), self.assertRaises(ExtractorContractError):
                self.adapter({**packet(), "candidates": [candidate]}).extract(message=" current ")
        data = packet()
        del data["candidates"][0]["strength"]
        with self.assertRaises(ExtractorContractError): self.adapter(data).extract(message=" current ")

    def test_numeric_certainty_preserved(self):
        data = packet()
        data["candidates"][0]["certainty"] = 0.8
        self.assertEqual(self.adapter(data).extract(message=" current "), data)

    def test_raw_discarded_invalid_candidate_rejected(self):
        data = {**packet(), "candidates": [], "raw_parsed": {"candidates": [None]}}
        with self.assertRaises(ExtractorContractError) as caught:
            self.adapter(data).extract(message=" current ")
        self.assertEqual(caught.exception.code, "discarded_invalid_candidate")

    def test_context_and_config_validation(self):
        for value in (True, 0, -1, "7"):
            with self.subTest(value=value), self.assertRaises(ExtractorContractError): RequestContext(value, 3)
        with self.assertRaises(FrozenInstanceError): RequestContext(7, 3).user_id = 8
        with self.assertRaises(ExtractorContractError): ExtractorAdapter(None, RequestContext(7, 3), "x")
        with self.assertRaises(ExtractorContractError): ExtractorAdapter(lambda: None, RequestContext(7, 3), "")

    def test_concurrent_request_contexts_and_no_history(self):
        barrier = Barrier(2)
        def call(**kw):
            barrier.wait(timeout=5)
            return kw
        # Return contract is deliberately bypassed here by capturing arguments
        # before generating a valid independent packet.
        def extract(**kw):
            args = call(**kw)
            observed.append(args)
            return packet(args["current_message"])
        observed = []
        adapters = [ExtractorAdapter(extract, RequestContext(i, i + 10), "fake") for i in (1, 2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda a: a.extract(message=" current "), adapters))
        self.assertEqual({(x["user_id"], x["session_id"]) for x in observed}, {(1, 11), (2, 12)})
        self.assertTrue(all(x["recent_dialogue"] is None for x in observed))

    def test_known_dependency_failure_sanitized_and_unknown_errors_propagate_once(self):
        for error in (DependencyFailure("SECRET"), TypeError("SECRET"), NotImplementedError("SECRET")):
            calls = []
            def invoke(**kw):
                calls.append(kw)
                raise error
            adapter = ExtractorAdapter(invoke, RequestContext(7, 3), "fake")
            with self.assertRaises(type(error)) as caught: adapter.extract(message=" current ")
            self.assertEqual(len(calls), 1)
            if isinstance(error, DependencyFailure): self.assertNotIn("SECRET", str(caught.exception))
            else: self.assertIs(caught.exception, error)

    def test_three_strategies_use_same_current_only_input_and_strip_raw(self):
        inputs = []
        for strategy, factory in (("no", lambda c: turns.FakeStore(c)),
                ("all", lambda c: turns.FakeAllStore(c, [])),
                ("selective", lambda c: turns.FakeSelectiveStore(c, []))):
            calls = []
            store = factory(calls)
            def extract(**kw):
                inputs.append(kw)
                data = packet(kw["current_message"])
                data["raw_parsed"] = {"secret": "evaluation only"}
                return data
            model = turns.FakeRecommender(calls)
            def llm(**kw):
                return {"success": True, "content": "{}", "parsed": model.parsed, "error": None}
            result = chat_turn(user_id=7, session_id=3, turn_id=1, message=" current ",
                strategy=strategy, storage=StorageAdapter(store), movies=turns.FakeMovieQuery(calls),
                extractor=ExtractorAdapter(extract, RequestContext(7, 3), "fake"),
                recommender=RecommenderAdapter(llm, "fake"))
            self.assertEqual(result["status"], "success")
            self.assertNotIn("raw_parsed", json.dumps(store.payload))
            self.assertNotIn("evaluation only", json.dumps(store.messages))
        self.assertEqual(inputs, [inputs[0]] * 3)
        self.assertEqual(inputs[0]["recent_dialogue"], None)

    def test_extraction_failure_retains_user_write_and_stops(self):
        calls = []
        store = turns.FakeStore(calls)
        result = chat_turn(user_id=7, session_id=3, turn_id=1, message=" current ", strategy="no",
            storage=StorageAdapter(store), movies=turns.FakeMovieQuery(calls),
            extractor=self.adapter({**packet(), "status": "error"}), recommender=turns.FakeRecommender(calls))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["write_status"]["user_message"], "confirmed")
        self.assertEqual(calls, ["save_user"])

    def test_completed_request_never_calls_models_twice(self):
        calls = []
        def extract(**kw):
            calls.append("model_extract")
            return packet(kw["current_message"])
        def llm(**kw):
            calls.append("model_generate")
            return {"success": True, "content": "{}", "error": None,
                "parsed": {"recommendations": [{"movie_id": 42, "reason": "demo", "used_memory_ids": []}]}}
        coordinator = RequestCoordinator(requests.FakeRequestStore(), config=ExecutionConfig(10, 1, 5, 10, "fake-v1"))
        deps = dict(storage=StorageAdapter(turns.FakeStore(calls)), movies=turns.FakeMovieQuery(calls),
            extractor=ExtractorAdapter(extract, RequestContext(7, 3), "fake"), recommender=RecommenderAdapter(llm, "fake"))
        request = dict(user_id=7, session_id=3, request_id="offline-1", strategy="no", message=" current ")
        first = coordinator.execute(request, **deps)
        before = calls[:]
        self.assertEqual(coordinator.execute(request, **deps), first)
        self.assertEqual(calls, before)

    def test_mock_remains_empty(self):
        self.assertEqual(MockExtractor().extract(message=" current "),
            {"status": "empty", "source_text": " current ", "candidates": [], "current_request": {}})

    def test_contract_error_is_safely_contained_by_coordinator(self):
        calls = []
        coordinator = RequestCoordinator(requests.FakeRequestStore(), config=ExecutionConfig(10, 1, 5, 10, "fake-v1"))
        with self.assertRaises(CoordinatorError) as caught:
            coordinator.execute(dict(user_id=7, session_id=3, request_id="bad-adapter", strategy="no", message=" current "),
                storage=StorageAdapter(turns.FakeStore(calls)), movies=turns.FakeMovieQuery(calls),
                extractor=self.adapter({"SECRET": "private"}), recommender=turns.FakeRecommender(calls))
        self.assertEqual(caught.exception.code, "chat_turn_error")
        self.assertNotIn("SECRET", str(caught.exception))
        self.assertEqual(calls, ["save_user"])
