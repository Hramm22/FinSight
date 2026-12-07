import json
import unittest
from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import briefing as api
from app.utils.briefing_payload import build_briefing_payload, select_briefing_metadata


def fixture():
    inputs = {
        "market_data": [{"ticker": "005930"}],
        "news_data": [{"title": "fixture"}],
        "require_cross_collection": True,
        "market_collection": {"status": "success"},
        "news_collection": {"status": "success"},
        "prefetched_interest": {"status": "partial"},
    }
    result = {
        "macro_analysis": "Macro",
        "sector_analysis": "Sector",
        "interest_analysis": "Interest",
        "final_summary": "전체 브리핑",
        "macro_news_collection": {"status": "success"},
        "interest_collection": {"status": "success"},
        "cross_collection": {"status": "success", "issues": []},
        "sector_data": {"groups": {"중립": []}},
        "interest_data": {"top_candidates": [{"ticker": "005930"}]},
        "interest_candidates": [{"ticker": "005930"}],
        "agent_status": {"macro": "success", "sector": "success", "interest": "success"},
        "agent_errors": {"macro": "", "sector": "", "interest": ""},
        "agent_attempts": {"macro": 1, "sector": 1, "interest": 2},
        "routing_log": [{"agent": "summary", "source": "llm", "reason": "완료", "attempt": 0}],
        "decision_source": "llm",
        "supervisor_llm_disabled": False,
        "decision": {"action": "PROPOSE_TRADE", "ticker": "005930", "side": "BUY"},
        "trade_proposal": {"status": "awaiting_approval", "quantity": None, "executed": False},
        "summary_commentary": "실제 요약",
        "summary_status": "success",
        "summary_error": "",
        "summary_error_status": None,
        "summary_elapsed_seconds": 1.25,
        "summary_model": "fixture",
        "next_agent": "summary",
        "quality_feedback": {"macro": "internal"},
        "prefetched_interest": None,
        "unexpected_field": "internal only",
    }
    return inputs, result


class BriefingPayloadTests(unittest.TestCase):
    def test_structured_fields_preserved(self):
        inputs, result = fixture()
        payload = build_briefing_payload(inputs, result)
        expected = (
            "macro_news_collection", "interest_collection", "cross_collection",
            "sector_data", "interest_data", "interest_candidates", "agent_status",
            "agent_errors", "agent_attempts", "routing_log", "decision_source",
            "decision", "trade_proposal", "summary_commentary",
            "summary_status", "summary_error", "summary_error_status",
            "summary_elapsed_seconds", "summary_model",
        )
        for key in expected:
            with self.subTest(key=key):
                self.assertEqual(payload[key], result[key])
        for key in ("market_data", "news_data", "market_collection", "news_collection", "require_cross_collection"):
            self.assertEqual(payload[key], inputs[key])
        json.dumps(payload, ensure_ascii=False, allow_nan=False)

    def test_no_transient_or_unknown_fields(self):
        inputs, result = fixture()
        payload = build_briefing_payload(inputs, result)
        for key in ("prefetched_interest", "next_agent", "quality_feedback", "unexpected_field", "supervisor_llm_disabled"):
            self.assertNotIn(key, payload)
        self.assertNotIn("research_result", payload)
        self.assertNotIn("supervisor_llm_disabled", select_briefing_metadata(result))
        result["supervisor_llm_disabled"] = True
        self.assertNotIn("supervisor_llm_disabled", build_briefing_payload(inputs, result))
        self.assertNotIn("supervisor_llm_disabled", select_briefing_metadata(result))

    def test_final_interest_collection_not_prefetch(self):
        inputs, result = fixture()
        result["interest_collection"] = None
        payload = build_briefing_payload(inputs, result)
        self.assertIsNone(payload["interest_collection"])
        self.assertEqual(inputs["prefetched_interest"]["status"], "partial")

    def test_input_immutable_and_nested_result_isolated(self):
        inputs, result = fixture()
        original = deepcopy((inputs, result))
        payload = build_briefing_payload(inputs, result)
        payload["market_data"][0]["ticker"] = "changed"
        payload["sector_data"]["groups"]["중립"].append("changed")
        metadata = select_briefing_metadata(payload)
        metadata["agent_status"]["macro"] = "changed"
        self.assertEqual((inputs, result), original)
        self.assertEqual(payload["agent_status"]["macro"], "success")

    def test_legacy_missing_metadata_not_invented(self):
        payload = build_briefing_payload({"market_data": [], "news_data": []}, {"final_summary": "done"})
        self.assertEqual(payload, {"market_data": [], "news_data": [], "macro_analysis": "",
                                   "sector_analysis": "", "interest_analysis": "", "final_summary": "done"})
        self.assertEqual(select_briefing_metadata(payload), {})

    def test_explicit_fallback_null_and_research_preserved(self):
        inputs, result = fixture()
        result.update(summary_status="fallback", summary_error="GeminiBudgetExceeded",
                      summary_error_status=None, summary_commentary="대체 안내", decision={"action": "RESEARCH"},
                      research_result={"status": "reviewed"}, trade_proposal=None,
                      agent_status={"macro": "partial"})
        payload = build_briefing_payload(inputs, result)
        self.assertEqual(payload["summary_status"], "fallback")
        self.assertEqual(payload["summary_error"], "GeminiBudgetExceeded")
        self.assertIsNone(payload["summary_error_status"])
        self.assertEqual(payload["summary_commentary"], "대체 안내")
        self.assertEqual(payload["research_result"], {"status": "reviewed"})
        self.assertIsNone(payload["trade_proposal"])
        self.assertEqual(payload["agent_status"], {"macro": "partial"})

    def test_generate_invokes_graph_once_and_forwards_input(self):
        inputs, result = fixture()
        with patch.object(api, "create_briefing_data", return_value=inputs) as collect, patch.object(
            api.briefing_graph, "invoke", return_value=result
        ) as invoke:
            payload = api.generate_briefing_result()
        collect.assert_called_once_with()
        invoke.assert_called_once_with(inputs)
        self.assertEqual(payload, build_briefing_payload(inputs, result))

    def test_post_http_contract_and_legacy_summary_alias(self):
        inputs, result = fixture()
        payload = build_briefing_payload(inputs, result)
        app = FastAPI()
        app.include_router(api.router, prefix="/api")
        saved = SimpleNamespace(id=6, created_at=datetime(2026, 12, 6, 23, 46, 3))
        with patch.object(api, "generate_briefing_result", return_value={**payload, "supervisor_llm_disabled": True}) as generate, patch.object(
            api, "save_briefing", return_value=saved
        ) as save, TestClient(app) as client:
            response = client.post("/api/briefings/run")
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["id"], 6)
        self.assertEqual(body["ai_summary"], "전체 브리핑")
        self.assertEqual(body["summary_commentary"], "실제 요약")
        for key, value in select_briefing_metadata(payload).items():
            self.assertEqual(body[key], value)
        self.assertNotIn("prefetched_interest", body)
        self.assertNotIn("supervisor_llm_disabled", body)
        self.assertFalse(body["trade_proposal"]["executed"])
        generate.assert_called_once_with()
        save.assert_called_once_with({**payload, "supervisor_llm_disabled": True})


if __name__ == "__main__":
    unittest.main()
