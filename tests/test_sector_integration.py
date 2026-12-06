import json
import unittest

from copy import deepcopy
from unittest.mock import patch

from app.agents.decision_agent import (
    make_decision,
    verify_interest_data,
)
from datetime import date
from app.agents.interest_agent import analyze_interest_with_status
from app.utils.interest_score import analyze_interest_score
from app.agents.sector_agent import (
    NO_DATA_NOTICE,
    ERROR_NOTICE,
    PARTIAL_NOTICE,
    analyze_sector_with_status,
)
from app.agents.supervisor_agent import supervisor_node
from app.graph.briefing_graph import briefing_graph
from app.utils.formatter import format_final_briefing


NEWS = [{"title": "삼성전자 시장 동향"}]

HOLD_RESPONSE = json.dumps(
    {
        "action": "HOLD",
        "reason": "검증된 시장 데이터 관찰",
        "ticker": "",
        "side": "",
        "evidence": [],
    },
    ensure_ascii=False,
)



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


def make_stock(
    ticker="005930",
    name="삼성전자",
    month=10.0,
    three_month=20.0,
    year=50.0,
    price=100000,
):
    return {
        "ticker": ticker,
        "name": name,
        "current_price": price,
        "month_return": month,
        "three_month_return": three_month,
        "year_return": year,
    }


def make_state(market_data):
    result = analyze_sector_with_status(market_data)
    interest = analyze_interest_with_status(
        make_interest_collection()["candidates"]
    )

    return {
        "news_data": deepcopy(NEWS),
        "market_data": market_data,
        "interest_candidates": interest["interest_data"]["candidates"],
        "interest_data": interest["interest_data"],
        "macro_analysis": "정상 Macro 분석",
        "sector_analysis": result["analysis"],
        "interest_analysis": interest["analysis"],
        "sector_data": result["sector_data"],
        "agent_attempts": {
            "macro": 1,
            "sector": 1,
            "interest": 1,
        },
        "agent_status": {
            "macro": "success",
            "sector": result["status"],
            "interest": "success",
        },
        "agent_errors": {
            "macro": "",
            "sector": result["error"],
            "interest": "",
        },
    }


def format_mocked_summary(
    macro_analysis,
    sector_analysis,
    interest_analysis,
    decision=None,
    research_result=None,
    trade_proposal=None,
):
    briefing = format_final_briefing(
        macro_analysis=macro_analysis,
        sector_analysis=sector_analysis,
        interest_analysis=interest_analysis,
        ai_summary="통합 테스트 종합 요약",
        decision=decision,
        research_result=research_result,
        trade_proposal=trade_proposal,
    )
    return {"final_summary": briefing, "summary_status": "success", "summary_error": "", "summary_error_status": None, "summary_elapsed_seconds": 0.0, "summary_model": "fixture"}


class SectorIntegrationTests(unittest.TestCase):

    def assert_decision_blocked(self, state):
        self.assertTrue(verify_interest_data(state))
        original = deepcopy(state)

        with patch(
            "app.agents.decision_agent.call_decision_llm",
            side_effect=AssertionError(
                "Invalid state must not call Decision LLM"
            ),
        ) as mocked_decision:
            result = make_decision(state)

        self.assertEqual(
            result["action"],
            "NO_ACTION",
        )

        self.assertTrue(result["reason"])

        mocked_decision.assert_not_called()

        self.assertEqual(state, original)

    def run_graph(self, market_data):
        original = deepcopy(market_data)

        with patch(
            "app.graph.briefing_graph.analyze_macro_with_status",
            return_value={
                "analysis": "시장 흐름: 증시 관련 이슈",
                "status": "success",
                "error": "",
            },
        ), patch(
            "app.graph.briefing_graph.collect_market_interest",
            return_value=make_interest_collection(),
        ), patch(
            "app.agents.supervisor_agent.call_supervisor_llm",
            return_value={
                "next_agent": "summary",
                "reason": "분석 결과 검토 완료",
            },
        ), patch(
            "app.agents.decision_agent.call_decision_llm",
            return_value=HOLD_RESPONSE,
        ) as mocked_decision, patch(
            "app.graph.briefing_graph.create_final_summary_with_status",
            side_effect=format_mocked_summary,
        ):
            result = briefing_graph.invoke(
                {
                    "news_data": deepcopy(NEWS),
                    "market_data": market_data,
                },
                config={"recursion_limit": 20},
            )

        self.assertEqual(market_data, original)

        self.assertEqual(result["agent_status"]["interest"], "success")
        self.assertTrue(verify_interest_data(result))

        self.assertEqual(
            result["agent_attempts"]["sector"],
            1,
        )

        sector_routes = [
            entry
            for entry in result["routing_log"]
            if entry["agent"] == "sector"
        ]

        self.assertEqual(len(sector_routes), 1)

        self.assertTrue(result["final_summary"])

        self.assertIsNone(
            result.get("trade_proposal")
        )

        return result, mocked_decision.call_count

    def test_valid_sector_allows_decision(self):
        state = make_state([make_stock()])
        self.assertTrue(verify_interest_data(state))

        with patch(
            "app.agents.decision_agent.call_decision_llm",
            return_value=HOLD_RESPONSE,
        ) as mocked_decision:
            result = make_decision(state)

        self.assertEqual(
            result["action"],
            "HOLD",
        )

        mocked_decision.assert_called_once()

    def test_partial_sector_blocks_decision(self):
        state = make_state([
            make_stock(),
            make_stock(
                ticker="035420",
                name="NAVER",
                month=None,
            ),
        ])

        self.assertEqual(
            state["agent_status"]["sector"],
            "partial",
        )

        self.assert_decision_blocked(state)

    def test_no_data_blocks_decision(self):
        state = make_state([])

        self.assertEqual(
            state["agent_status"]["sector"],
            "no_data",
        )

        self.assert_decision_blocked(state)

    def test_sector_error_blocks_decision(self):
        state = make_state([
            make_stock(price=0)
        ])

        self.assertEqual(
            state["agent_status"]["sector"],
            "error",
        )

        self.assert_decision_blocked(state)

    def test_tampered_momentum_score_blocked(self):
        state = make_state([make_stock()])

        state["sector_data"]["groups"][
            "긍정 관찰"
        ][0]["momentum_score"] = 999.0

        self.assert_decision_blocked(state)

    def test_tampered_return_blocked(self):
        state = make_state([make_stock()])

        state["sector_data"]["groups"][
            "긍정 관찰"
        ][0]["month_return"] = 99.0

        self.assert_decision_blocked(state)

    def test_tampered_validation_blocked(self):
        state = make_state([make_stock()])

        state["sector_data"]["validation"][
            "valid_count"
        ] = 999

        self.assert_decision_blocked(state)

    def test_supervisor_blocks_sector_retry(self):
        state = make_state([make_stock()])

        with patch(
            "app.agents.supervisor_agent.call_supervisor_llm",
            return_value={
                "next_agent": "sector",
                "reason": "잘못된 Sector 재실행 요청",
            },
        ):
            result = supervisor_node(state)

        self.assertEqual(
            result["next_agent"],
            "summary",
        )

        self.assertEqual(
            result["agent_attempts"]["sector"],
            1,
        )

        self.assertEqual(
            result["decision_source"],
            "fallback",
        )

    def test_macro_retry_with_partial_sector(self):
        state = make_state([
            make_stock(),
            make_stock(
                ticker="035420",
                name="NAVER",
                month=None,
            ),
        ])

        state["agent_status"]["macro"] = "fallback"
        state["agent_errors"]["macro"] = "503"

        with patch(
            "app.agents.supervisor_agent.call_supervisor_llm"
        ) as mocked_supervisor:
            result = supervisor_node(state)

        self.assertEqual(
            result["next_agent"],
            "macro",
        )

        self.assertEqual(
            result["agent_attempts"]["macro"],
            2,
        )

        self.assertEqual(
            result["agent_attempts"]["sector"],
            1,
        )

        self.assertIn(
            "503",
            result["quality_feedback"]["macro"],
        )

        self.assertIn(
            "sector",
            result["quality_feedback"],
        )

        mocked_supervisor.assert_not_called()

    def test_full_graph_success(self):
        result, decision_calls = self.run_graph([
            make_stock()
        ])

        self.assertEqual(
            result["agent_status"]["sector"],
            "success",
        )

        self.assertEqual(
            result["decision"]["action"],
            "HOLD",
        )

        self.assertEqual(decision_calls, 1)

        self.assertIn(
            "삼성전자(005930)",
            result["final_summary"],
        )

        self.assertIn(
            "모멘텀 점수 21.0",
            result["final_summary"],
        )

        self.assertIn(
            "관망 (HOLD)",
            result["final_summary"],
        )

    def test_full_graph_partial(self):
        result, decision_calls = self.run_graph([
            make_stock(),
            make_stock(
                ticker="035420",
                name="NAVER",
                month=None,
            ),
        ])

        self.assertEqual(
            result["agent_status"]["sector"],
            "partial",
        )

        self.assertEqual(
            result["decision"]["action"],
            "NO_ACTION",
        )

        self.assertEqual(decision_calls, 0)

        briefing = result["final_summary"]

        self.assertIn(PARTIAL_NOTICE, briefing)
        self.assertIn("검증 실패 1개", briefing)
        self.assertIn("삼성전자(005930)", briefing)
        self.assertNotIn("NAVER", briefing)
        self.assertIn("조치 없음 (NO_ACTION)", briefing)

    def test_full_graph_unavailable_data(self):
        cases = [
            ([], "no_data", NO_DATA_NOTICE),
            (
                [make_stock(price=0)],
                "error",
                ERROR_NOTICE,
            ),
        ]

        for market_data, status, notice in cases:
            with self.subTest(status=status):
                result, decision_calls = (
                    self.run_graph(market_data)
                )

                self.assertEqual(
                    result["agent_status"]["sector"],
                    status,
                )

                self.assertEqual(
                    result["decision"]["action"],
                    "NO_ACTION",
                )

                self.assertEqual(decision_calls, 0)

                briefing = result["final_summary"]

                self.assertIn(notice, briefing)
                self.assertNotIn("Traceback", briefing)
                self.assertIn(
                    "조치 없음 (NO_ACTION)",
                    briefing,
                )


if __name__ == "__main__":
    unittest.main()
