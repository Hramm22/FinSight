import json
import unittest
from datetime import date, timedelta
from unittest.mock import patch
from copy import deepcopy

from app.utils.ticker import valid_ticker
from app.utils import market_collection as mc
from app.collectors import market_interest_collector as collector
from app.collectors import market_collector as market
from app.agents import interest_agent as interest
from app.agents import sector_agent as sector
from app.agents import decision_agent as decision
from app.utils.interest_score import analyze_interest_score

TICKER = "0126Z0"


def rise_row(**changes):
    return {"itemname": "삼성에피스홀딩스", "itemcode": TICKER,
            "sosok": "0", "type": "ST", "tradeStopYn": "N",
            "tradableStatus": "tradable", "nowPrice": "375500",
            "prevChangeRate": "1.49", **changes}


def quote_row(**changes):
    return {"localTradedAt": date.today().isoformat(), "closePrice": "375,500",
            "compareToPreviousClosePrice": "5,500", "fluctuationsRatio": "1.49",
            "compareToPreviousPrice": {"code": "2", "name": "RISING"}, **changes}


def market_row(ticker=TICKER):
    today = date.today()
    return {"ticker": ticker, "name": "Fixture", "current_price": 375500,
            "month_return": 10.0, "three_month_return": 20.0, "year_return": 50.0,
            "as_of_date": today.isoformat(), "price_date": today.isoformat(),
            "return_base_dates": {key: (today - timedelta(days=days)).isoformat()
                                  for key, days in (("month", 30), ("three_months", 90), ("year", 365))}}


def interest_row(ticker=TICKER):
    return {"ticker": ticker, "name": "Fixture", "market": "KOSPI",
            "current_price": 375500, "price_date": date.today().isoformat(),
            "price_source": "npay_daily", "price_status": "success",
            "reference_price": 370000, "change_amount": 5500, "price_direction": "RISING",
            **analyze_interest_score(0, 1.49), "news_evidence": [], "reason": "상승률 상위"}


def state_fixture():
    rows = [market_row()]
    candidates = interest.build_interest_json([interest_row()])
    return {"market_data": rows, "sector_data": sector.build_sector_json(rows),
            "interest_data": candidates, "interest_candidates": candidates["candidates"],
            "agent_status": dict.fromkeys(("macro", "sector", "interest"), "success"),
            "agent_errors": dict.fromkeys(("macro", "sector", "interest"), "")}


class TickerCompatibilityTests(unittest.TestCase):
    def test_shared_validator(self):
        for validator in (collector.valid_ticker, interest.valid_ticker, sector.is_valid_ticker,
                          mc.valid_ticker, market.valid_ticker, decision.valid_ticker):
            self.assertIs(validator, valid_ticker)

    def test_valid_codes(self):
        for value in ("005930", "900300", "0126Z0", "0096B0", "0120G0"):
            with self.subTest(value=value):
                self.assertTrue(valid_ticker(value))

    def test_invalid_codes(self):
        for value in (None, 5930, True, [], "", "12345", "1234567", "0126z0", "0126I0",
                      "0126O0", "0126U0", "0126@0", "0126Z0 ", " 0126Z0", "0126Z0\n",
                      "０１２６Z０", "A126Z0", "ABCDEF", "0126ZZ", "0126/0"):
            with self.subTest(value=value):
                self.assertFalse(valid_ticker(value))

    @patch.object(collector.requests, "get")
    def test_rise_page_keeps_alphanumeric_and_numeric(self, get):
        get.return_value.json.return_value = [rise_row(), rise_row(itemcode="005930", itemname="삼성전자")]
        rows, count = collector.fetch_npay_rise_page("KOSPI", 2)
        self.assertEqual(count, 2)
        self.assertEqual([r["ticker"] for r in rows], [TICKER, "005930"])

    @patch.object(collector.requests, "get")
    def test_exclusions_remain(self, get):
        get.return_value.json.return_value = [rise_row(itemcode="00088K", itemname="한화3우B"),
            rise_row(itemcode="0096B0", itemname="삼성스팩12호"), rise_row(type="ETF"),
            rise_row(tradeStopYn="Y"), rise_row(tradableStatus="halt")]
        self.assertEqual(collector.fetch_npay_rise_page("KOSPI", 2), ([], 5))

    @patch.object(collector.requests, "get")
    def test_bad_row_still_fails(self, get):
        get.return_value.json.return_value = [rise_row(), rise_row(itemcode="0126@0")]
        with self.assertRaises(ValueError):
            collector.fetch_npay_rise_page("KOSPI", 2)

    @patch.object(collector.requests, "get")
    def test_observed_daily_quote(self, get):
        get.return_value.json.return_value = [quote_row()]
        quote = collector.get_daily_quote(TICKER, date.today())
        self.assertEqual((quote["current_price"], quote["reference_price"], quote["change_rate"]), (375500, 370000, 1.49))
        self.assertIn(TICKER, get.call_args.args[0])
        get.return_value.json.return_value = [quote_row(itemCode="005930")]
        with self.assertRaises(ValueError):
            collector.get_daily_quote(TICKER, date.today())

    def test_interest_and_duplicate_validation(self):
        row = interest_row()
        original = deepcopy(row)
        result = interest.analyze_interest_with_status([row])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["interest_data"]["candidates"], [row])
        self.assertEqual(row, original)
        self.assertEqual(interest.build_interest_json([row, row])["validation"]["rejected_count"], 2)
        self.assertEqual(interest.analyze_interest_with_status([{**row, "change_amount": 5501}])["status"], "error")

    def test_market_collection_and_sector(self):
        row = market_row()
        with patch.object(market, "build_dynamic_watchlist", return_value={TICKER: "Fixture"}), patch.object(market, "get_stock_summary", return_value=row) as fetch:
            result = market.collect_market_summaries()
        fetch.assert_called_once_with(ticker=TICKER, as_of_date=date.today())
        self.assertEqual(mc.validate_market_collection(result["market_data"], result["market_collection"]), "success")
        analyzed = sector.analyze_sector_with_status(result["market_data"], collection=result["market_collection"])
        self.assertEqual(analyzed["status"], "success")
        self.assertEqual(sector.build_sector_json([row, row])["validation"]["rejected_count"], 2)

    def test_decision_and_proposal_revalidation(self):
        state = state_fixture()
        context = decision.build_decision_context(state)
        self.assertTrue(context["interest_verified"])
        fact = decision._fact(context["verified_stocks"][0])
        for side in ("BUY", "SELL"):
            trade = {"action": "PROPOSE_TRADE", "reason": "fixture", "ticker": TICKER, "side": side, "evidence": [fact]}
            with patch.object(decision, "call_decision_llm", return_value=json.dumps(trade)) as llm:
                result = decision.make_decision(state)
            llm.assert_called_once()
            self.assertEqual(result["action"], "PROPOSE_TRADE")
            self.assertEqual(decision.revalidate_trade_proposal({**state, "decision": result})["action"], "PROPOSE_TRADE")
            for invalid in ("9999Z0", "0126z0", " 0126Z0", "0126@0"):
                self.assertEqual(decision.parse_decision(json.dumps({**trade, "ticker": invalid}), context)["action"], "NO_ACTION")
            self.assertEqual(decision.revalidate_trade_proposal({**state, "decision": {**trade, "evidence": ["fake"]}})["action"], "NO_ACTION")
        state["agent_status"]["interest"] = "partial"
        with patch.object(decision, "call_decision_llm") as llm:
            self.assertEqual(decision.make_decision(state)["action"], "NO_ACTION")
        llm.assert_not_called()


if __name__ == "__main__":
    unittest.main()
