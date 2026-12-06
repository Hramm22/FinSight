import unittest
from unittest.mock import patch
from datetime import date
from app.agents.interest_agent import analyze_interest_with_status
from app.utils.interest_score import analyze_interest_score
from app.agents.decision_agent import verify_interest_data

from app.agents.macro_agent import (
    FALLBACK_NOTICE,
    NO_DATA_NOTICE,
    analyze_macro,
    analyze_macro_with_status,
)
from app.agents.sector_agent import (
    NO_DATA_NOTICE as SECTOR_NO_DATA_NOTICE,
)
from app.agents.supervisor_agent import supervisor_node
from app.graph.briefing_graph import briefing_graph
from app.utils.formatter import (
    format_macro_compact,
    format_final_briefing,
)


NEWS = [{"title": "코스피 증시 급락"}]

VALID = {
    "market_flows": [
        {
            "flow": "증시 관련 이슈",
            "evidence_news": ["코스피 증시 급락"],
        }
    ]
}



def make_interest_collection():
    price_date = date.today().isoformat()

    candidate = {
        "ticker": "005930",
        "name": "\uc0bc\uc131\uc804\uc790",
        "market": "KOSPI",
        "current_price": 100000,
        "price_date": price_date,
        "price_source": "pykrx_daily",
        "price_status": "success",
        **analyze_interest_score(0, 10.0),
        "news_evidence": [],
        "reason": "\uc0c1\uc2b9\ub960 \uc0c1\uc704",
    }

    return {
        "candidates": [candidate],
        "status": "success",
        "error": "",
        "issues": [],
        "market_status": {
            "KOSPI": "success",
            "KOSDAQ": "success",
        },
        "as_of_date": price_date,
        "price_date": price_date,
    }


class UpgradeTests(unittest.TestCase):
    def test_macro_compatibility(self):
        with patch(
            "app.agents.macro_agent.call_macro_gemini",
            return_value=VALID,
        ):
            analysis = analyze_macro(NEWS)
            result = analyze_macro_with_status(NEWS)

        self.assertIsInstance(analysis, str)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["error"], "")
        self.assertEqual(analysis, result["analysis"])
        self.assertIn("증시 관련 이슈", analysis)
        self.assertIn("코스피 증시 급락", analysis)
        self.assertNotIn(FALLBACK_NOTICE, analysis)

    def test_macro_fallback_status(self):
        with patch(
            "app.agents.macro_agent.call_macro_gemini",
            side_effect=RuntimeError("503"),
        ):
            result = analyze_macro_with_status(NEWS)

        self.assertEqual(result["status"], "fallback")
        self.assertIn("503", result["error"])
        self.assertIn(FALLBACK_NOTICE, result["analysis"])
        self.assertIn("코스피 증시 급락", result["analysis"])
        self.assertNotIn("시장 흐름:", result["analysis"])

    def test_macro_fallback_preserved_by_formatter(self):
        with patch(
            "app.agents.macro_agent.call_macro_gemini",
            side_effect=RuntimeError("503"),
        ):
            result = analyze_macro_with_status(NEWS)

        compact = format_macro_compact(result["analysis"])

        self.assertIn(FALLBACK_NOTICE, compact)
        self.assertIn("코스피 증시 급락", compact)
        self.assertNotIn("[Macro Agent 분석 실패]", compact)

    def test_macro_no_data_preserved_by_formatter(self):
        with patch(
            "app.agents.macro_agent.call_macro_gemini"
        ) as mocked_call:
            result = analyze_macro_with_status([])

        mocked_call.assert_not_called()

        self.assertEqual(result["status"], "no_data")
        self.assertEqual(
            format_macro_compact(result["analysis"]),
            NO_DATA_NOTICE,
        )

    def test_macro_fallback_preserved_in_final_briefing(self):
        with patch(
            "app.agents.macro_agent.call_macro_gemini",
            side_effect=RuntimeError("503"),
        ):
            result = analyze_macro_with_status(NEWS)

        briefing = format_final_briefing(
            macro_analysis=result["analysis"],
            sector_analysis="",
            interest_analysis="",
            ai_summary="종합 요약 테스트",
        )

        self.assertIn(FALLBACK_NOTICE, briefing)
        self.assertIn("코스피 증시 급락", briefing)
        self.assertNotIn("[Macro Agent 분석 실패]", briefing)

    def test_supervisor_forces_retry(self):
        state = {
            "agent_attempts": {
                "macro": 1,
                "sector": 1,
                "interest": 1,
            },
            "agent_status": {
                "macro": "fallback",
                "sector": "success",
                "interest": "success",
            },
            "agent_errors": {
                "macro": "503",
            },
            "macro_analysis": "대체 분석",
            "sector_analysis": "정상",
            "interest_analysis": "정상",
        }

        result = supervisor_node(state)

        self.assertEqual(result["next_agent"], "macro")
        self.assertEqual(result["agent_attempts"]["macro"], 2)
        self.assertIn("macro", result["quality_feedback"])

    def test_full_graph_fallback_then_success(self):
        calls = []

        def fake_macro(news, feedback=""):
            calls.append(feedback)

            if len(calls) == 1:
                return {
                    "analysis": "대체 분석",
                    "status": "fallback",
                    "error": "503",
                }

            return {
                "analysis": "정상 분석",
                "status": "success",
                "error": "",
            }

        def choose(context):
            return {
                "next_agent": (
                    context["pending_agents"][0]
                    if context["pending_agents"]
                    else "summary"
                ),
                "reason": "테스트",
            }

        with patch(
            "app.graph.briefing_graph.analyze_macro_with_status",
            side_effect=fake_macro,
        ), patch(
            "app.graph.briefing_graph.collect_market_interest",
            return_value=make_interest_collection(),
        ), patch(
            "app.graph.briefing_graph.create_final_summary_with_status",
            return_value={"final_summary": "완료", "summary_status": "success", "summary_error": "", "summary_error_status": None, "summary_elapsed_seconds": 0.0, "summary_model": "fixture"},
        ), patch(
            "app.agents.supervisor_agent.call_supervisor_llm",
            side_effect=choose,
        ), patch(
            "app.agents.decision_agent.call_decision_llm",
            side_effect=AssertionError(
                "데이터 부족 상태에서는 Decision LLM을 호출하면 안 됩니다."
            ),
        ) as mocked_decision:
            state = briefing_graph.invoke(
                {
                    "news_data": NEWS,
                    "market_data": [],
                },
                config={"recursion_limit": 20},
            )

        self.assertEqual(state["final_summary"], "완료")
        self.assertEqual(state["agent_status"]["macro"], "success")
        self.assertEqual(state["agent_status"]["interest"], "success")
        self.assertTrue(verify_interest_data(state))
        self.assertEqual(state["agent_attempts"]["macro"], 2)
        self.assertEqual(len(calls), 2)
        self.assertIn("503", calls[1])

        self.assertEqual(
            state["agent_status"]["sector"],
            "no_data",
        )

        self.assertEqual(
            state["agent_attempts"]["sector"],
            1,
        )

        self.assertEqual(
            state["sector_analysis"],
            SECTOR_NO_DATA_NOTICE,
        )

        self.assertEqual(
            state["sector_data"]["validation"]["input_count"],
            0,
        )

        self.assertEqual(
            state["sector_data"]["validation"]["valid_count"],
            0,
        )

        self.assertEqual(
            state["sector_data"]["validation"]["rejected_count"],
            0,
        )

        self.assertTrue(
            state["agent_errors"]["sector"]
        )

        self.assertIn(
            "sector",
            state["quality_feedback"],
        )

        self.assertEqual(
            state["decision"]["action"],
            "NO_ACTION",
        )

        self.assertIsNone(
            state.get("trade_proposal")
        )

        mocked_decision.assert_not_called()

        sector_routes = [
            entry
            for entry in state["routing_log"]
            if entry["agent"] == "sector"
        ]

        self.assertEqual(
            len(sector_routes),
            1,
        )

    def test_no_infinite_retry(self):
        state = {
            "agent_attempts": {
                "macro": 2,
                "sector": 1,
                "interest": 2,
            },
            "agent_status": {
                "macro": "fallback",
                "sector": "success",
                "interest": "success",
            },
            "agent_errors": {
                "macro": "503",
            },
        }

        with patch(
            "app.agents.supervisor_agent.call_supervisor_llm"
        ) as mocked_supervisor:
            result = supervisor_node(state)

        self.assertEqual(result["next_agent"], "summary")
        self.assertEqual(result["agent_attempts"]["macro"], 2)
        self.assertEqual(result["agent_attempts"]["sector"], 1)
        self.assertEqual(result["agent_attempts"]["interest"], 2)

        mocked_supervisor.assert_not_called()


if __name__ == "__main__":
    unittest.main()
