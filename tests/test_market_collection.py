import json
import unittest
from copy import deepcopy
from datetime import date, timedelta
from unittest.mock import patch

import pandas as pd

from app.collectors import market_collector as c
from app.utils.market_collection import validate_market_collection
from app.agents import sector_agent as sector
from app.agents import decision_agent as decision
from app.graph import briefing_graph as graph
from app.services import briefing_service as service
from app.api import briefing as api
from test_news_collection import empty_news

DAY = date(2025, 6, 10)
WATCHLIST = {"005930": "삼성전자", "000660": "SK하이닉스", "035420": "NAVER"}


def row(ticker, requested=DAY, actual=DAY):
    return {"ticker": ticker, "name": WATCHLIST.get(ticker, ticker),
            "current_price": 100000, "month_return": 10.0, "three_month_return": 20.0,
            "year_return": 50.0, "as_of_date": requested.isoformat(),
            "price_date": actual.isoformat(), "return_base_dates": {
                key: (actual - timedelta(days=days)).isoformat()
                for key, days in (("month", 30), ("three_months", 90), ("year", 365))}}


def collect(responses, watchlist=None):
    with patch.object(c, "build_dynamic_watchlist", return_value=WATCHLIST if watchlist is None else watchlist), patch.object(c, "get_stock_summary", side_effect=responses) as fetch:
        result = c.collect_market_summaries(as_of_date=DAY)
        return result, fetch


def full():
    return collect([row(t) for t in WATCHLIST])[0]


def partial():
    return collect([row("005930"), RuntimeError("offline"), row("035420")])[0]


def analyze(result):
    return sector.analyze_sector_with_status(result["market_data"], collection=result["market_collection"])


class MarketCollectionTests(unittest.TestCase):
    def test_success_and_request_order(self):
        result, fetch = collect([row(t) for t in WATCHLIST])
        self.assertEqual([x["ticker"] for x in result["market_data"]], list(WATCHLIST))
        self.assertEqual(result["market_collection"]["status"], "success")
        self.assertEqual(result["market_collection"]["requested_count"], 3)
        self.assertEqual(fetch.call_count, 3)
        self.assertTrue(all(call.kwargs["as_of_date"] == DAY for call in fetch.call_args_list))
        self.assertEqual(validate_market_collection(result["market_data"], result["market_collection"]), "success")
        json.dumps(result, allow_nan=False)

    def test_partial_preserves_failure(self):
        result = partial()
        meta = result["market_collection"]
        self.assertEqual((meta["status"], meta["success_count"], meta["failed_count"]), ("partial", 2, 1))
        self.assertEqual(meta["failures"], [{"ticker": "000660", "name": "SK하이닉스", "code": "collection_error", "reason": "RuntimeError"}])
        self.assertEqual([x["ticker"] for x in result["market_data"]], ["005930", "035420"])

    def test_all_failed_preserved(self):
        result, _ = collect([RuntimeError("offline")] * 3)
        self.assertEqual(result["market_data"], [])
        self.assertEqual(result["market_collection"]["status"], "error")
        self.assertEqual(result["market_collection"]["failed_count"], 3)
        self.assertIsNone(result["market_collection"]["price_date"])
        self.assertEqual(analyze(result)["status"], "error")

    def test_no_watchlist(self):
        result, fetch = collect([], {})
        fetch.assert_not_called()
        self.assertEqual(result["market_collection"]["status"], "no_data")
        self.assertEqual(analyze(result)["status"], "no_data")

    def test_older_trading_date_excluded(self):
        result, _ = collect([row("005930", actual=DAY-timedelta(days=1)), row("000660"), row("035420")])
        self.assertEqual(result["market_collection"]["price_date"], DAY.isoformat())
        self.assertEqual(result["market_collection"]["failures"][0]["code"], "date_mismatch")
        self.assertEqual([x["ticker"] for x in result["market_data"]], ["000660", "035420"])

    def test_stale_future_and_invalid_anchor(self):
        invalid = [row("005930", actual=DAY-timedelta(days=8)), row("005930", actual=DAY+timedelta(days=1)), row("005930")]
        invalid[-1]["return_base_dates"]["month"] = DAY.isoformat()
        for item in invalid:
            with self.subTest(item=item):
                result, _ = collect([item, row("000660"), row("035420")])
                self.assertEqual(result["market_collection"]["failures"][0]["code"], "invalid_summary")

    def test_bad_row_ticker_price_or_return(self):
        for field, value in [("ticker", "000660"), ("current_price", 0), ("month_return", float("nan")), ("as_of_date", "2025-06-09")]:
            with self.subTest(field=field):
                bad = row("005930")
                bad[field] = value
                result, _ = collect([bad, row("000660"), row("035420")])
                self.assertEqual(result["market_collection"]["failed_count"], 1)
                self.assertEqual(result["market_collection"]["failures"][0]["code"], "invalid_summary")

    def test_duplicate_trading_date(self):
        frame = pd.DataFrame({"종가": [100, 110]}, index=pd.to_datetime([DAY.isoformat(), DAY.isoformat()]))
        with patch.object(c.stock, "get_market_ohlcv_by_date", return_value=frame):
            with self.assertRaises(ValueError):
                c.get_stock_summary("005930", DAY)

    def test_metadata_tampering(self):
        result = partial()
        for field, value in [("status", "success"), ("success_count", 3), ("failed_count", True), ("requested_tickers", ["005930", "035420"]), ("failures", []), ("price_date", "2025-06-09"), ("error", "")]:
            with self.subTest(field=field):
                meta = deepcopy(result["market_collection"])
                meta[field] = value
                with self.assertRaises(ValueError):
                    validate_market_collection(result["market_data"], meta)

    def test_metadata_rejects_missing_or_duplicate_rows(self):
        result = full()
        rows = result["market_data"]
        for altered in (rows[:-1], [rows[0], rows[0], rows[2]], list(reversed(rows))):
            with self.assertRaises(ValueError):
                validate_market_collection(altered, result["market_collection"])

    def test_sector_partial_is_visible_and_input_unchanged(self):
        result = partial()
        original = deepcopy(result)
        analyzed = analyze(result)
        self.assertEqual(analyzed["status"], "partial")
        self.assertIn("000660", analyzed["analysis"])
        self.assertIn("요청 3개", analyzed["analysis"])
        self.assertEqual(analyzed["sector_data"]["validation"]["valid_count"], 2)
        self.assertEqual(analyzed["sector_data"]["collection"], result["market_collection"])
        self.assertEqual(original, result)
        self.assertIsNot(analyzed["sector_data"]["collection"], result["market_collection"])

    def test_sector_success_and_legacy(self):
        result = full()
        self.assertEqual(analyze(result)["status"], "success")
        self.assertEqual(sector.analyze_sector_with_status(result["market_data"])["status"], "success")

    def test_sector_rejects_invalid_metadata(self):
        result = full()
        result["market_collection"]["requested_count"] = 99
        self.assertEqual(analyze(result)["status"], "error")
        self.assertEqual(sector.analyze_sector_with_status(result["market_data"], collection=None)["status"], "error")

    def test_graph_sector_node_propagates_partial(self):
        result = partial()
        result["agent_status"] = {"macro": "success"}
        result["agent_errors"] = {"macro": ""}
        output = graph.sector_node(result)
        self.assertEqual(output["agent_status"], {"macro": "success", "sector": "partial"})
        self.assertTrue(output["agent_errors"]["sector"])
        self.assertEqual(output["sector_data"]["collection"], result["market_collection"])

    def test_decision_blocks_partial_even_if_agent_status_claims_success(self):
        state = partial()
        state["sector_data"] = analyze(state)["sector_data"]
        state["agent_status"] = dict.fromkeys(("macro", "sector", "interest"), "success")
        state["agent_errors"] = dict.fromkeys(("macro", "sector", "interest"), "")
        with patch.object(decision, "call_decision_llm") as llm:
            self.assertEqual(decision.make_decision(state)["action"], "NO_ACTION")
            self.assertEqual(decision.revalidate_trade_proposal(state)["action"], "NO_ACTION")
        llm.assert_not_called()

    def test_decision_rejects_metadata_loss_or_tampering(self):
        state = full()
        state["sector_data"] = analyze(state)["sector_data"]
        state["agent_status"] = dict.fromkeys(("macro", "sector", "interest"), "success")
        state["agent_errors"] = dict.fromkeys(("macro", "sector", "interest"), "")
        self.assertTrue(decision._agents_ready(state))
        for mode in ("missing", "modified", "sector_missing"):
            altered = deepcopy(state)
            if mode == "missing":
                del altered["market_collection"]
            elif mode == "modified":
                altered["market_collection"]["requested_count"] = 99
            else:
                del altered["sector_data"]["collection"]
            with self.subTest(mode=mode), patch.object(decision, "call_decision_llm") as llm:
                self.assertEqual(decision.make_decision(altered)["action"], "NO_ACTION")
                llm.assert_not_called()

    def test_service_passes_structured_result(self):
        market = partial()
        initial = {"status": "no_data", "candidates": [], "error": ""}
        with patch.object(service, "collect_news", return_value=empty_news()), patch.object(service, "collect_market_interest", return_value=initial), patch.object(service, "collect_market_summaries", return_value=market) as fetch:
            result = service.create_briefing_data()
        fetch.assert_called_once_with(news_data=[], extra_tickers={}, max_count=15)
        self.assertEqual(result["market_collection"], market["market_collection"])
        self.assertEqual(result["market_data"], market["market_data"])
        self.assertEqual(result["prefetched_interest"], initial)

    def test_api_forwards_and_returns_collection(self):
        initial = {**partial(), "news_data": [], "prefetched_interest": None}
        with patch.object(api, "create_briefing_data", return_value=initial), patch.object(api.briefing_graph, "invoke", return_value={"final_summary": "done"}) as invoke:
            result = api.generate_briefing_result()
        invoke.assert_called_once_with(initial)
        self.assertEqual(result["market_collection"], initial["market_collection"])
        self.assertEqual(result["final_summary"], "done")

    def test_legacy_list_and_all_failed_contract(self):
        with patch.object(c, "build_dynamic_watchlist", return_value=WATCHLIST), patch.object(c, "get_stock_summary", side_effect=[row("005930"), RuntimeError("offline"), row("035420")]):
            self.assertEqual(len(c.get_watchlist_summaries(as_of_date=DAY)), 2)
        with patch.object(c, "build_dynamic_watchlist", return_value=WATCHLIST), patch.object(c, "get_stock_summary", side_effect=RuntimeError("offline")):
            with self.assertRaises(RuntimeError):
                c.get_watchlist_summaries(as_of_date=DAY)


if __name__ == "__main__":
    unittest.main()
