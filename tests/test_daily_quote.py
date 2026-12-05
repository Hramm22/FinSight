import unittest
from datetime import date, timedelta
from copy import deepcopy
from unittest.mock import patch

from app.collectors import market_interest_collector as c
from app.agents import interest_agent as a
from app.utils.daily_quote import validate_npay_quote
from app.utils.interest_score import analyze_interest_score


def row(price="50,800", amount="11,650", rate="29.76", code="1", direction="UPPER_LIMIT", day=None):
    return {"localTradedAt": (day or date.today()).isoformat(), "closePrice": price,
            "compareToPreviousClosePrice": amount, "fluctuationsRatio": rate,
            "compareToPreviousPrice": {"code": code, "name": direction}}


def candidate(ticker="011390"):
    return {"ticker": ticker, "name": "Fixture", "market": "KOSPI", "current_price": 50800,
            "price_date": date.today().isoformat(), "price_source": "npay_daily", "price_status": "success",
            "reference_price": 39150, "change_amount": 11650, "price_direction": "UPPER_LIMIT",
            **analyze_interest_score(0, 29.76), "news_evidence": [], "reason": "상승률 상위"}


class DailyQuoteTests(unittest.TestCase):
    @patch.object(c.requests, "get")
    def test_observed_quotes(self, get):
        for ticker, price, amount, rate, code, direction, reference in [
            ("011390", "50,800", "11,650", "29.76", "1", "UPPER_LIMIT", 39150),
            ("047310", "3,690", "850", "29.93", "1", "UPPER_LIMIT", 2840),
            ("049070", "18,790", "4,330", "29.94", "1", "UPPER_LIMIT", 14460),
            ("131760", "1,474", "340", "29.98", "1", "UPPER_LIMIT", 1134),
            ("005930", "190,900", "-10,100", "-5.02", "5", "FALLING", 201000),
            ("000660", "1,268,000", "-69,000", "-5.16", "5", "FALLING", 1337000),
        ]:
            with self.subTest(ticker=ticker):
                get.return_value.json.return_value = [row(price, amount, rate, code, direction)]
                quote = c.get_daily_quote(ticker, date.today())
                self.assertEqual(quote["reference_price"], reference)
                self.assertEqual(quote["change_rate"], float(rate))
                self.assertEqual(quote["price_source"], "npay_daily")

    @patch.object(c.requests, "get")
    def test_invalid_payload(self, get):
        for payload in ({}, [], [None], [row()] * 11):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                get.return_value.json.return_value = payload
                c.get_daily_quote("011390", date.today())

    @patch.object(c.requests, "get")
    def test_invalid_quote_fields(self, get):
        for field, value in [("closePrice", "0"), ("closePrice", "1,00"),
                             ("compareToPreviousClosePrice", "99,999"),
                             ("compareToPreviousClosePrice", None), ("fluctuationsRatio", "31.27"),
                             ("fluctuationsRatio", "NaN"), ("compareToPreviousPrice", {}),
                             ("compareToPreviousPrice", {"code": "1", "name": "FALLING"}),
                             ("itemCode", "000660"), ("localTradedAt", "bad")]:
            with self.subTest(field=field, value=value), self.assertRaises((ValueError, TypeError, AttributeError)):
                get.return_value.json.return_value = [{**row(), field: value}]
                c.get_daily_quote("011390", date.today())

    @patch.object(c.requests, "get")
    def test_duplicate_and_future_dates(self, get):
        for payload in ([row(), row()], [row(day=date.today()+timedelta(days=1))]):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                get.return_value.json.return_value = payload
                c.get_daily_quote("011390", date.today())

    @patch.object(c.requests, "get")
    def test_stale_date(self, get):
        get.return_value.json.return_value = [row(day=date.today()-timedelta(days=8))]
        with self.assertRaises(ValueError):
            c.get_daily_quote("011390", date.today())

    @patch.object(c.requests, "get")
    def test_no_eligible_date(self, get):
        get.return_value.json.return_value = [row()]
        with self.assertRaises(ValueError):
            c.get_daily_quote("011390", date.today()-timedelta(days=1))

    def test_zero_and_signed_direction(self):
        self.assertEqual(validate_npay_quote(100, 0, 100, 0, "STEADY")["change_amount"], 0)
        for args in [(100, 0, 100, 0, "RISING"), (100, -10, 90, 10, "RISING"),
                     (100, 10, 90, 10, "FALLING"), (True, 0, 1, 0, "STEADY")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                validate_npay_quote(*args)

    def test_rounding_and_no_artificial_cap(self):
        self.assertEqual(validate_npay_quote(50800, 29.76, 39150, 11650, "UPPER_LIMIT")["reference_price"], 39150)
        self.assertEqual(validate_npay_quote(140, 40, 100, 40, "RISING")["change_amount"], 40)
        with self.assertRaises(ValueError):
            validate_npay_quote(50800, 29.77, 39150, 11650, "UPPER_LIMIT")

    def test_agent_preserves_quote_evidence(self):
        original = candidate()
        copy = deepcopy(original)
        result = a.analyze_interest_with_status([original])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["interest_data"]["candidates"], [copy])
        self.assertEqual(original, copy)

    def test_agent_rejects_tampered_evidence(self):
        for key, value in [("reference_price", 38700), ("change_amount", 11651),
                           ("price_direction", "FALLING"), ("price_source", "pykrx_daily"),
                           ("reference_price", True)]:
            with self.subTest(key=key):
                result = a.analyze_interest_with_status([{**candidate(), key: value}])
                self.assertEqual(result["status"], "error")
        for key in ("reference_price", "change_amount", "price_direction"):
            bad = candidate(); del bad[key]
            self.assertEqual(a.analyze_interest_with_status([bad])["status"], "error")

    def test_decision_rechecks_quote_evidence(self):
        from app.agents.decision_agent import verify_interest_data
        data = a.build_interest_json([candidate()])
        state = {"interest_candidates": deepcopy(data["candidates"]),
                 "interest_data": deepcopy(data), "agent_errors": {"interest": ""}}
        self.assertTrue(verify_interest_data(state))
        state["interest_candidates"][0]["reference_price"] = 38700
        self.assertFalse(verify_interest_data(state))
        state["interest_candidates"] = deepcopy(data["candidates"])
        state["interest_data"]["top_candidates"][0]["change_amount"] = 11651
        self.assertFalse(verify_interest_data(state))

    def test_mixed_sources_rejected(self):
        legacy = candidate("005930")
        legacy["price_source"] = "pykrx_daily"
        for key in ("reference_price", "change_amount", "price_direction"):
            del legacy[key]
        self.assertEqual(a.analyze_interest_with_status([candidate(), legacy])["status"], "error")

    @patch.object(c, "collect_rising_stocks")
    @patch.object(c.requests, "get", side_effect=RuntimeError("offline"))
    def test_no_pykrx_fallback(self, get, rising):
        rising.return_value = {"stocks": [], "issues": [], "market_status": {"KOSPI": "success", "KOSDAQ": "success"}, "conflicting_tickers": []}
        result = c.collect_market_interest([{"title": "삼성전자 실적"}])
        self.assertEqual(result["status"], "partial")
        self.assertIsNone(result["candidates"][0]["change_rate"])
        self.assertIsNone(result["candidates"][0]["price_source"])
        self.assertEqual(result["candidates"][0]["interest_score"], 30)
        get.assert_called_once()

    @patch.object(c, "collect_rising_stocks")
    @patch.object(c.requests, "get")
    def test_collector_uses_daily_not_discovery_rate(self, get, rising):
        rising.return_value = {"stocks": [{"ticker": "011390", "name": "Fixture", "market": "KOSPI", "change_rate": 31.27}], "issues": [], "market_status": {"KOSPI": "success", "KOSDAQ": "success"}, "conflicting_tickers": []}
        get.return_value.json.return_value = [row()]
        result = c.collect_market_interest([])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["candidates"][0]["change_rate"], 29.76)
        self.assertEqual(result["candidates"][0]["interest_score"], 14.88)
        self.assertEqual(a.analyze_interest_with_status(result["candidates"])["status"], "success")


if __name__ == "__main__":
    unittest.main()
