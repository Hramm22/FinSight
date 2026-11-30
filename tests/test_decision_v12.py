import json
import unittest
from unittest.mock import patch
from datetime import date
from app.agents.interest_agent import analyze_interest_with_status
from app.utils.interest_score import analyze_interest_score

from app.agents.decision_agent import (
    _fact,
    build_decision_context,
    make_decision,
    parse_decision,
    verify_interest_data,
)


def state():
    market = [
        {
            "ticker": "005930",
            "name": "삼성전자",
            "month_return": -15.41,
            "three_month_return": -29.73,
            "year_return": 90.51,
        },
        {
            "ticker": "035420",
            "name": "NAVER",
            "month_return": -12.63,
            "three_month_return": -31.61,
            "year_return": -42.55,
        },
    ]

    groups = {
        trend: []
        for trend in ("강세", "긍정 관찰", "중립", "주의 관찰", "약세")
    }

    for stock, trend in zip(market, ("주의 관찰", "약세")):
        score = round(
            stock["month_return"] * 0.5
            + stock["three_month_return"] * 0.3
            + stock["year_return"] * 0.2,
            2,
        )

        groups[trend].append({
            **stock,
            "momentum_score": score,
        })

    return {
        "market_data": market,
        "sector_data": {"groups": groups},
        "agent_status": {
            "macro": "success",
            "sector": "success",
            "interest": "success",
        },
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



def verified_interest_state():
    test_state = state()

    collection = make_interest_collection()

    interest = analyze_interest_with_status(
        collection["candidates"],
        collection_status=collection["status"],
        collection_error=collection["error"],
    )

    if interest["status"] != "success":
        raise AssertionError(
            "Interest fixture must be valid"
        )

    test_state["interest_data"] = interest["interest_data"]

    test_state["interest_candidates"] = (
        interest["interest_data"]["candidates"]
    )

    test_state["interest_analysis"] = interest["analysis"]

    test_state["agent_errors"] = {
        "macro": "",
        "sector": "",
        "interest": "",
    }

    return test_state


class DecisionV12Tests(unittest.TestCase):

    def test_verified_classification(self):
        stocks = build_decision_context(state())["verified_stocks"]

        self.assertEqual(
            [stock["trend"] for stock in stocks],
            ["주의 관찰", "약세"],
        )

    @patch("app.agents.decision_agent.call_decision_llm")
    def test_hold_replaces_unverified_reason(self, mocked):
        mocked.return_value = json.dumps({
            "action": "HOLD",
            "reason": "경기 침체로 모두 주의 관찰",
            "evidence": [],
        }, ensure_ascii=False)

        result = make_decision(state())

        self.assertEqual(result["action"], "HOLD")
        self.assertIn("NAVER(035420): 약세", result["reason"])
        self.assertNotIn("경기 침체", result["reason"])

    @patch("app.agents.decision_agent.call_decision_llm")
    def test_invalid_sector_data_blocks_llm(self, mocked):
        test_state = state()

        test_state["sector_data"]["groups"]["약세"][0][
            "momentum_score"
        ] = 999

        result = make_decision(test_state)

        self.assertEqual(result["action"], "NO_ACTION")
        mocked.assert_not_called()

    @patch("app.agents.decision_agent.call_decision_llm")
    def test_missing_sector_data_allows_safe_hold(self, mocked):
        mocked.return_value = json.dumps({
            "action": "HOLD",
            "reason": "확인되지 않은 시장 전망을 근거로 관망합니다.",
            "ticker": "",
            "side": "",
            "evidence": [],
        }, ensure_ascii=False)

        test_state = state()
        test_state.pop("sector_data", None)

        result = make_decision(test_state)

        mocked.assert_called_once()
        self.assertEqual(result["action"], "HOLD")
        self.assertEqual(result["ticker"], "")
        self.assertEqual(result["side"], "")
        self.assertEqual(result["evidence"], [])
        self.assertNotIn(
            "확인되지 않은 시장 전망",
            result["reason"],
        )

    @patch("app.agents.decision_agent.call_decision_llm")
    def test_unverified_trade_evidence_rejected(self, mocked):
        mocked.return_value = json.dumps({
            "action": "PROPOSE_TRADE",
            "reason": "좋은 전망",
            "ticker": "005930",
            "side": "BUY",
            "evidence": ["상승 예상"],
        }, ensure_ascii=False)

        test_state = verified_interest_state()
        self.assertTrue(verify_interest_data(test_state))

        result = make_decision(test_state)
        mocked.assert_called_once()

        self.assertEqual(result["action"], "NO_ACTION")

    @patch("app.agents.decision_agent.call_decision_llm")
    def test_verified_trade_still_only_proposal(self, mocked):
        test_state = verified_interest_state()
        self.assertTrue(verify_interest_data(test_state))
        context = build_decision_context(test_state)

        stock = next(
            stock
            for stock in context["verified_stocks"]
            if stock["ticker"] == "005930"
        )

        fact = _fact(stock)

        mocked.return_value = json.dumps({
            "action": "PROPOSE_TRADE",
            "reason": "전망",
            "ticker": "005930",
            "side": "BUY",
            "evidence": [fact],
        }, ensure_ascii=False)

        result = make_decision(test_state)

        mocked.assert_called_once()
        self.assertEqual(result["action"], "PROPOSE_TRADE")
        self.assertEqual(result["ticker"], "005930")
        self.assertEqual(result["side"], "BUY")
        self.assertNotIn("전망", result["reason"])
        self.assertEqual(result["evidence"], [fact])

    @patch("app.agents.decision_agent.call_decision_llm")
    def test_research_does_not_claim_external_search(self, mocked):
        mocked.return_value = json.dumps({
            "action": "RESEARCH",
            "reason": "외부 조사 완료",
            "evidence": None,
        }, ensure_ascii=False)

        result = make_decision(state())

        self.assertEqual(result["action"], "RESEARCH")
        self.assertNotIn("외부 조사 완료", result["reason"])

    def test_legacy_parse_hold(self):
        result = parse_decision(
            '{"action":"HOLD","reason":"관찰"}',
            {"stocks": []},
        )

        self.assertEqual(result["action"], "HOLD")


if __name__ == "__main__":
    unittest.main()