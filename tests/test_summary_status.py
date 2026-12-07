import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from app.agents import summary_agent as s
from app.graph import briefing_graph as g
from app.utils.gemini_client import GeminiBudgetExceeded


class FakeAPIError(Exception):
    code = 504


def valid_response(text="정상 요약"):
    return SimpleNamespace(
        text=text,
        candidates=[SimpleNamespace(finish_reason="STOP")],
    )


class SummaryStatusTests(unittest.TestCase):
    def test_success_metadata_and_formatter_arguments(self):
        decision = {"action": "HOLD"}
        with patch.object(s, "create_ai_commentary", return_value="정상 요약") as ai, patch.object(
            s, "format_final_briefing", return_value="브리핑"
        ) as formatter, patch.object(s.time, "perf_counter", side_effect=[10.0, 11.25]):
            result = s.create_final_summary_with_status("M", "S", "I", decision=decision)
        self.assertEqual(result, {
            "final_summary": "브리핑", "summary_commentary": "정상 요약",
            "summary_status": "success", "summary_error": "",
            "summary_error_status": None, "summary_elapsed_seconds": 1.25,
            "summary_model": s.GEMINI_MODEL,
        })
        ai.assert_called_once_with("M", "S", "I")
        formatter.assert_called_once_with(
            macro_analysis="M", sector_analysis="S", interest_analysis="I",
            ai_summary="정상 요약", decision=decision, research_result=None, trade_proposal=None,
        )
        json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_http_failure_records_safe_metadata(self):
        error = FakeAPIError("private transport detail")
        with patch.object(s, "create_ai_commentary", side_effect=error) as ai, patch.object(
            s, "format_final_briefing", return_value="브리핑"
        ) as formatter:
            result = s.create_final_summary_with_status("M", "S", "I")
        self.assertEqual(result["summary_status"], "fallback")
        self.assertEqual(result["summary_error"], "FakeAPIError")
        self.assertEqual(result["summary_error_status"], 504)
        self.assertEqual(result["summary_commentary"], s.FALLBACK_SUMMARY)
        self.assertNotIn("private transport detail", json.dumps(result))
        self.assertEqual(formatter.call_args.kwargs["ai_summary"], s.FALLBACK_SUMMARY)
        ai.assert_called_once()

    def test_budget_failure_records_fallback(self):
        with patch.object(s, "generate_content", side_effect=GeminiBudgetExceeded("budget")) as call:
            result = s.create_final_summary_with_status("M", "S", "I")
        self.assertEqual(result["summary_status"], "fallback")
        self.assertEqual(result["summary_error"], "GeminiBudgetExceeded")
        self.assertIsNone(result["summary_error_status"])
        self.assertIn(s.FALLBACK_SUMMARY, result["final_summary"])
        call.assert_called_once()

    def test_timeout_without_status(self):
        with patch.object(s, "create_ai_commentary", side_effect=TimeoutError):
            result = s.create_final_summary_with_status("M", "S", "I")
        self.assertEqual(result["summary_status"], "fallback")
        self.assertEqual(result["summary_error"], "TimeoutError")
        self.assertIsNone(result["summary_error_status"])

    def test_formatter_failure_not_mislabeled_as_summary_fallback(self):
        for fail in (False, True):
            with self.subTest(fail=fail), patch.object(
                s, "create_ai_commentary", return_value="정상 요약",
                side_effect=RuntimeError("AI error") if fail else None,
            ), patch.object(s, "format_final_briefing", side_effect=ValueError("formatter error")):
                with self.assertRaisesRegex(ValueError, "formatter error"):
                    s.create_final_summary_with_status("M", "S", "I")

    def test_empty_formatter_result_rejected(self):
        with patch.object(s, "create_ai_commentary", return_value="정상 요약"), patch.object(
            s, "format_final_briefing", return_value="  "
        ):
            with self.assertRaises(ValueError):
                s.create_final_summary_with_status("M", "S", "I")

    def test_legacy_wrapper_returns_plain_string_and_calls_once(self):
        with patch.object(s, "generate_content", return_value=valid_response()) as call:
            result = s.create_final_summary("M", "S", "I")
        self.assertIs(type(result), str)
        self.assertIn("정상 요약", result)
        call.assert_called_once()

    def test_multiple_candidates_rejected(self):
        response = valid_response()
        response.candidates *= 2
        with patch.object(s, "generate_content", return_value=response):
            result = s.create_final_summary_with_status("M", "S", "I")
        self.assertEqual(result["summary_status"], "fallback")
        self.assertEqual(result["summary_error"], "RuntimeError")

    def test_nonstring_text_rejected(self):
        with patch.object(s, "generate_content", return_value=valid_response(123)):
            result = s.create_final_summary_with_status("M", "S", "I")
        self.assertEqual(result["summary_status"], "fallback")
        self.assertIn(s.FALLBACK_SUMMARY, result["final_summary"])

    def test_graph_success_metadata_and_input_unchanged(self):
        state = {"macro_analysis": "M", "sector_analysis": "S", "interest_analysis": "I",
                 "agent_status": {"macro": "success"}, "decision": {"action": "HOLD"}}
        original = deepcopy(state)
        with patch.object(s, "generate_content", return_value=valid_response()) as call:
            result = g.summary_node(state)
        self.assertEqual(result["summary_status"], "success")
        self.assertEqual(result["summary_error"], "")
        self.assertIn("정상 요약", result["final_summary"])
        self.assertEqual(result["summary_commentary"], "정상 요약")
        self.assertEqual(state, original)
        call.assert_called_once()
        json.dumps(result, allow_nan=False)

    def test_graph_fallback_preserves_collection_warnings(self):
        state = {"require_cross_collection": True, "news_collection": {},
                 "macro_analysis": "M", "sector_analysis": "S", "interest_analysis": "I"}
        original = deepcopy(state)
        with patch.object(s, "create_ai_commentary", side_effect=FakeAPIError("offline")):
            result = g.summary_node(state)
        self.assertEqual(result["summary_status"], "fallback")
        self.assertEqual(result["summary_error_status"], 504)
        self.assertIn("[뉴스 수집 제한]", result["final_summary"])
        self.assertIn("[통합 수집 제한]", result["final_summary"])
        self.assertIn(s.FALLBACK_SUMMARY, result["final_summary"])
        self.assertEqual(result["cross_collection"]["status"], "error")
        self.assertEqual(state, original)

    def test_summary_success_does_not_override_collection_failure(self):
        with patch.object(s, "generate_content", return_value=valid_response()):
            result = g.summary_node({"require_cross_collection": True})
        self.assertEqual(result["summary_status"], "success")
        self.assertEqual(result["cross_collection"]["status"], "error")
        self.assertIn("[통합 수집 제한]", result["final_summary"])

    def test_graph_state_declares_summary_fields(self):
        fields = g.DecisionGraphState.__annotations__
        for key in ("summary_commentary", "summary_status", "summary_error", "summary_error_status",
                    "summary_elapsed_seconds", "summary_model"):
            self.assertIn(key, fields)

    def test_sequential_calls_do_not_share_failure_status(self):
        with patch.object(s, "generate_content", side_effect=[FakeAPIError("offline"), valid_response()]):
            first = s.create_final_summary_with_status("M", "S", "I")
            second = s.create_final_summary_with_status("M", "S", "I")
        self.assertEqual(first["summary_status"], "fallback")
        self.assertEqual(second["summary_status"], "success")
        self.assertEqual(second["summary_error"], "")
        self.assertIsNone(second["summary_error_status"])


if __name__ == "__main__":
    unittest.main()
