"""Pure HTTP boundary DTO checks, without an HTTP framework or services."""
from copy import deepcopy
import json
import unittest
from strategy_recommendation.http_dto import (
    HTTPDTOError, MESSAGE_MAX_LENGTH, REQUEST_ID_MAX_LENGTH,
    project_chat_response, validate_chat_request,
)


class HTTPDTOTests(unittest.TestCase):
    def setUp(self):
        self.request = {"user_id": 7, "session_id": 3, "request_id": "req-1", "strategy": "all", "message": " 推荐电影 "}
        self.cards = [{"movie_id": 2, "title": "乙", "year": None, "genres": [], "reason": "合适", "used_memory_ids": [8, 3]},
                      {"movie_id": 1, "title": "甲", "year": 2000, "genres": ["Drama"], "reason": "另选", "used_memory_ids": [3, 9]}]
        self.result = {"user_id": 7, "session_id": 3, "turn_id": 1, "strategy": "all", "status": "success",
                       "reply": "保存的回复", "recommendation_cards": self.cards, "recommendations": object(),
                       "recommendation_status": "saved", "usage_feedback_status": "confirmed",
                       "write_status": {"user_message": "confirmed", "candidates": "confirmed", "assistant_message": "confirmed", "memory_usage": "confirmed"},
                       "failed_steps": [], "memory_write_result": {"SECRET": object()}}

    def test_valid_request_exact_fields_and_unmodified_message(self):
        result = validate_chat_request(self.request)
        self.assertEqual(result, self.request)
        self.assertIsNot(result, self.request)
        self.assertEqual(result["message"], " 推荐电影 ")
        result["message"] = "changed"
        self.assertEqual(self.request["message"], " 推荐电影 ")

    def test_all_strategies(self):
        for value in ("no", "all", "selective"):
            self.assertEqual(validate_chat_request(dict(self.request, strategy=value))["strategy"], value)

    def test_missing_fields(self):
        for key in self.request:
            payload = dict(self.request); del payload[key]
            with self.subTest(key=key), self.assertRaises(HTTPDTOError) as raised: validate_chat_request(payload)
            self.assertEqual(raised.exception.code, "missing_request_fields")

    def test_unknown_fields_and_execution_settings_rejected(self):
        for key in ("turn_id", "k", "candidate_seed", "max_recommendations", "unknown"):
            with self.subTest(key=key), self.assertRaises(HTTPDTOError): validate_chat_request(dict(self.request, **{key: 1}))

    def test_invalid_top_level(self):
        for payload in (None, [], "{}", True):
            with self.subTest(payload=payload), self.assertRaises(HTTPDTOError): validate_chat_request(payload)

    def test_ids_reject_bool_and_nonpositive_or_wrong_type(self):
        for key in ("user_id", "session_id"):
            for value in (True, False, 0, -1, "7", 7.0, None):
                with self.subTest(key=key, value=value), self.assertRaises(HTTPDTOError): validate_chat_request(dict(self.request, **{key: value}))

    def test_invalid_strategy(self):
        for value in (None, True, [], "ALL", "invalid"):
            with self.subTest(value=value), self.assertRaises(HTTPDTOError): validate_chat_request(dict(self.request, strategy=value))

    def test_text_limits_and_empty_values(self):
        for key, limit in (("message", MESSAGE_MAX_LENGTH), ("request_id", REQUEST_ID_MAX_LENGTH)):
            self.assertEqual(validate_chat_request(dict(self.request, **{key: "字" * limit}))[key], "字" * limit)
            for value in ("", "   ", None, 1, [], "x" * (limit + 1)):
                with self.subTest(key=key, value_type=type(value)), self.assertRaises(HTTPDTOError): validate_chat_request(dict(self.request, **{key: value}))
        self.assertEqual(validate_chat_request(dict(self.request, request_id=" r "))["request_id"], " r ")

    def test_success_cards_and_ordered_union(self):
        response = project_chat_response("req-1", self.result)
        self.assertEqual(response["recommendations"], self.cards)
        self.assertEqual(response["used_memory_ids"], [8, 3, 9])
        self.assertEqual(response["status"], "success")
        self.assertIsNone(response["recommendations"][0]["year"])
        self.assertEqual(response["recommendations"][0]["genres"], [])

    def test_assistant_save_partial_preserves_unknown(self):
        self.result.update(status="partial_success", recommendation_status="generated", usage_feedback_status="skipped",
                           failed_steps=[{"step": "assistant_message_save", "code": "dependency_error"}])
        self.result["write_status"].update(assistant_message="unknown", memory_usage="not_attempted")
        response = project_chat_response("r", self.result)
        self.assertEqual(response["recommendations"], self.cards)
        self.assertEqual(response["write_status"]["assistant_message"], "unknown")
        self.assertEqual(response["recommendation_status"], "generated")

    def test_feedback_partial_preserves_unknown(self):
        self.result.update(status="partial_success", usage_feedback_status="unknown", failed_steps=[{"step": "memory_usage", "code": "invalid_usage_feedback_result"}])
        self.result["write_status"]["memory_usage"] = "unknown"
        response = project_chat_response("r", self.result)
        self.assertEqual(response["usage_feedback_status"], "unknown")
        self.assertEqual(response["recommendation_status"], "saved")
        self.assertEqual(response["recommendations"], self.cards)

    def test_failed_empty_result(self):
        self.result.update(status="failed", reply=None, recommendation_cards=[], recommendation_status="not_started", usage_feedback_status="skipped",
                           failed_steps=[{"step": "extraction", "code": "invalid_extraction_status"}])
        self.result["write_status"].update(candidates="not_attempted", assistant_message="not_attempted", memory_usage="not_attempted")
        response = project_chat_response("r", self.result)
        self.assertEqual(response["recommendations"], [])
        self.assertEqual(response["used_memory_ids"], [])
        self.assertIsNone(response["reply"])

    def test_empty_success_no_strategy(self):
        self.result.update(strategy="no", recommendation_cards=[], usage_feedback_status="skipped")
        self.result["write_status"]["memory_usage"] = "not_attempted"
        self.assertEqual(project_chat_response("r", self.result)["used_memory_ids"], [])

    def test_only_white_list_fields_no_internal_or_extra_failed_step_data(self):
        self.result.update(status="partial_success", usage_feedback_status="unknown", failed_steps=[{"step": "memory_usage", "code": "dependency_error", "raw": "SECRET"}], private="SECRET")
        self.result["write_status"]["memory_usage"] = "unknown"
        response = project_chat_response("r", self.result)
        self.assertEqual(set(response), {"request_id", "session_id", "turn_id", "strategy", "status", "reply", "recommendations", "used_memory_ids", "recommendation_status", "usage_feedback_status", "write_status", "failed_steps"})
        self.assertEqual(response["failed_steps"], [{"step": "memory_usage", "code": "dependency_error"}])
        self.assertNotIn("SECRET", json.dumps(response))

    def test_unknown_failed_step_or_code_is_rejected_without_leaking(self):
        for failure in ({"step": "SECRET", "code": "dependency_error"}, {"step": "memory_usage", "code": "SECRET"}, {"step": [], "code": "dependency_error"}):
            with self.subTest(failure=failure), self.assertRaises(HTTPDTOError) as raised:
                project_chat_response("r", dict(self.result, failed_steps=[failure]))
            self.assertNotIn("SECRET", str(raised.exception))

    def test_invalid_state_enums(self):
        for key in ("status", "recommendation_status", "usage_feedback_status"):
            for value in ("SECRET", True, []):
                with self.subTest(key=key, value=value), self.assertRaises(HTTPDTOError): project_chat_response("r", dict(self.result, **{key: value}))
        for writes in ({}, dict(self.result["write_status"], unexpected="SECRET"), dict(self.result["write_status"], candidates="bad")):
            with self.assertRaises(HTTPDTOError): project_chat_response("r", dict(self.result, write_status=writes))

    def test_inconsistent_state_rejected(self):
        for change in ({"recommendation_status": "generated"}, {"usage_feedback_status": "unknown"}, {"status": "failed"}):
            with self.subTest(change=change), self.assertRaises(HTTPDTOError): project_chat_response("r", dict(self.result, **change))

    def test_invalid_cards_not_repaired_from_raw_recommendations(self):
        for fields in ({"movie_id": True}, {"year": "2000"}, {"genres": None}, {"reason": ""}, {"used_memory_ids": [True]}, {"secret": "x"}):
            with self.subTest(fields=fields), self.assertRaises(HTTPDTOError): project_chat_response("r", dict(self.result, recommendation_cards=[dict(self.cards[0], **fields)]))
        with self.assertRaises(HTTPDTOError): project_chat_response("r", dict(self.result, recommendation_cards=[{}]))
        with self.assertRaises(HTTPDTOError): project_chat_response("r", dict(self.result, recommendation_cards=None))

    def test_input_output_deep_isolation_and_json(self):
        cards_before = deepcopy(self.cards)
        response = project_chat_response("r", self.result)
        self.assertEqual(json.loads(json.dumps(response, ensure_ascii=False, allow_nan=False)), response)
        response["recommendations"][0]["genres"].append("changed")
        response["recommendations"][0]["used_memory_ids"].append(999)
        response["write_status"]["memory_usage"] = "unknown"
        self.assertEqual(self.cards, cards_before)
        self.assertEqual(self.result["write_status"]["memory_usage"], "confirmed")

    def test_response_ids_reply_and_request_id_validation(self):
        for fields in ({"turn_id": True}, {"session_id": 0}, {"reply": {}}, {"failed_steps": None}):
            with self.subTest(fields=fields), self.assertRaises(HTTPDTOError): project_chat_response("r", dict(self.result, **fields))
        with self.assertRaises(HTTPDTOError): project_chat_response("", self.result)
        with self.assertRaises(HTTPDTOError): project_chat_response("r", {})




class RealChatTurnResponseCompatibilityTests(unittest.TestCase):
    def test_existing_chat_turn_paths_project_actual_returned_results(self):
        import io
        from unittest.mock import patch
        import test_chat_turn as cases
        real = cases.chat_turn
        observed = set()
        rejected_duplicates = set()
        count = 0
        def checked(**kwargs):
            nonlocal count
            try:
                result = real(**kwargs)
            except cases.ChatTurnError as error:
                if error.code.startswith("duplicate_"):
                    rejected_duplicates.add(error.code)
                raise
            response = project_chat_response("compatibility-audit", result)
            self.assertEqual(response["status"], result["status"])
            self.assertEqual(response["recommendation_status"], result["recommendation_status"])
            self.assertEqual(response["usage_feedback_status"], result["usage_feedback_status"])
            self.assertEqual(response["write_status"], result["write_status"])
            self.assertEqual(response["failed_steps"], result["failed_steps"])
            self.assertEqual(response["recommendations"], result["recommendation_cards"])
            observed.update(f["step"] for f in result["failed_steps"])
            observed.add(result["status"])
            count += 1
            return result
        # Execute original scenarios, including their failure injection and
        # programming-error assertions. Never manufacture result dictionaries.
        with patch.object(cases, "chat_turn", side_effect=checked):
            outcome = unittest.TextTestRunner(stream=io.StringIO()).run(
                unittest.defaultTestLoader.loadTestsFromModule(cases))
        self.assertTrue(outcome.wasSuccessful(), "Existing chat_turn scenarios failed response compatibility checks")
        self.assertGreater(count, 0)
        self.assertTrue({"success", "partial_success", "failed", "user_message_save", "extraction",
                         "apply_candidates", "memory_selection", "movie_query", "candidate_filter",
                         "prompt_build", "recommendation_generate", "recommendation_validate",
                         "recommendation_project", "snapshot_build", "assistant_message_save",
                         "memory_usage"}.issubset(observed))
        self.assertEqual(rejected_duplicates, {"duplicate_user_message", "duplicate_candidate_write", "duplicate_assistant_message"})

    def test_actual_malformed_candidate_ack_and_assistant_conflict_are_supported(self):
        from unittest.mock import patch
        import test_chat_turn as cases
        from storage_memory.store import MemoryStoreError
        for stage in ("candidate_ack", "assistant_conflict"):
            with self.subTest(stage=stage):
                fixture = cases.ChatTurnTests()
                fixture.setUp()
                if stage == "candidate_ack":
                    fixture.store.write_result = {"duplicate": False, "changes": "invalid"}
                    result = fixture.run_turn()
                    self.assertEqual(result["failed_steps"], [{"step": "apply_candidates", "code": "invalid_storage_result"}])
                    self.assertEqual(result["write_status"]["candidates"], "unknown")
                else:
                    append = fixture.store.append_message
                    def save(user_id, session_id, turn_id, role, text, meta=None):
                        if role == "assistant":
                            raise MemoryStoreError("turn_conflict", "PRIVATE")
                        return append(user_id, session_id, turn_id, role, text, meta)
                    with patch.object(fixture.store, "append_message", side_effect=save):
                        result = fixture.run_turn()
                    self.assertEqual(result["status"], "partial_success")
                    self.assertEqual(result["failed_steps"], [{"step": "assistant_message_save", "code": "turn_conflict"}])
                    self.assertEqual(result["write_status"]["assistant_message"], "unknown")
                projected = project_chat_response("compatibility-audit", result)
                self.assertEqual(projected["failed_steps"], result["failed_steps"])
                self.assertNotIn("PRIVATE", json.dumps(projected))

    def test_all_published_storage_and_validation_codes_pass_real_flow_sanitization(self):
        from unittest.mock import patch
        import importlib
        import test_chat_turn as cases
        flow = importlib.import_module("strategy_recommendation.chat_turn")
        from storage_memory.store import MemoryStoreError
        from strategy_recommendation.validation import RecommendationValidationError
        for code in flow._STORAGE_CODES:
            with self.subTest(storage_code=code):
                fixture = cases.ChatTurnTests(); fixture.setUp()
                with patch.object(fixture.store, "append_message", side_effect=MemoryStoreError(code, "PRIVATE")):
                    result = fixture.run_turn()
                self.assertEqual(project_chat_response("audit", result)["failed_steps"], [{"step": "user_message_save", "code": code}])
        for code in flow._VALIDATION_CODES:
            with self.subTest(validation_code=code):
                fixture = cases.ChatTurnTests(); fixture.setUp()
                with patch.object(flow, "validate_recommendations", side_effect=RecommendationValidationError(code, "PRIVATE")):
                    result = fixture.run_turn()
                self.assertEqual(project_chat_response("audit", result)["failed_steps"], [{"step": "recommendation_validate", "code": code}])


if __name__ == "__main__":
    unittest.main()
