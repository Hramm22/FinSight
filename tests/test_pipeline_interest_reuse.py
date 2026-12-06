import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from app.agents import decision_agent as d, supervisor_agent as s
from app.api import briefing as api
from app.graph import briefing_graph as g
from app.services import briefing_service as service
from test_interest_integration import candidate, collection
from datetime import date
from app.utils.market_collection import collection_error
from test_news_collection import empty_news, news_fixture


def empty_market():
    return {"market_data": [], "market_collection": {
        "status": "no_data", "error": collection_error("no_data", 0, 0),
        "as_of_date": date.today().isoformat(), "price_date": None,
        "requested_tickers": [], "requested_count": 0, "success_count": 0,
        "failed_count": 0, "failures": [],
    }}


class PipelineInterestReuseTests(unittest.TestCase):
    def test_service_preserves_collection_and_uses_candidates(self):
        news_result = news_fixture()
        news = news_result["news_data"]
        initial = collection([candidate()], "partial", "offline")
        original = deepcopy(initial)
        with patch.object(service, "collect_news", return_value=news_result), patch.object(
            service, "collect_market_interest", return_value=initial
        ) as collect, patch.object(service, "collect_market_summaries", return_value=empty_market()) as market:
            result = service.create_briefing_data()
        collect.assert_called_once_with(news_data=news)
        self.assertEqual(result["prefetched_interest"], original)
        self.assertEqual(initial, original)
        self.assertEqual(market.call_args.kwargs["extra_tickers"], {"005930": "Samsung005930"})

    def test_service_exception_preserved_for_graph_retry(self):
        with patch.object(service, "collect_news", return_value=empty_news()), patch.object(
            service, "collect_market_interest", side_effect=RuntimeError("offline")
        ), patch.object(service, "collect_market_summaries", return_value=empty_market()) as market:
            result = service.create_briefing_data()
        self.assertEqual(result["prefetched_interest"]["status"], "error")
        self.assertEqual(result["prefetched_interest"]["candidates"], [])
        self.assertEqual(market.call_args.kwargs["extra_tickers"], {})

    def test_api_forwards_prefetched_collection(self):
        initial = {"news_data": [], "market_data": [], "prefetched_interest": collection([candidate()])}
        with patch.object(api, "create_briefing_data", return_value=initial), patch.object(
            api.briefing_graph, "invoke", return_value={"final_summary": "done"}
        ) as invoke:
            result = api.generate_briefing_result()
        invoke.assert_called_once_with(initial)
        self.assertEqual(result["final_summary"], "done")

    def run_graph(self, initial, responses=(), review=None):
        state = {"news_data": [], "market_data": [{"ticker": "005930", "name": "Samsung",
                 "current_price": 100000, "month_return": 10.0, "three_month_return": 20.0, "year_return": 50.0}],
                 "prefetched_interest": initial}
        original = deepcopy(state)
        with patch.object(g, "collect_market_interest", side_effect=responses) as collect, patch.object(
            g, "analyze_macro_with_status", return_value={"analysis": "Macro", "status": "success", "error": ""}
        ), patch.object(s, "call_supervisor_llm", side_effect=review or [{"next_agent": "summary", "reason": "done"}]), patch.object(
            d, "call_decision_llm", return_value=json.dumps({"action": "HOLD", "reason": "fixture", "ticker": "", "side": "", "evidence": []})
        ) as decision, patch.object(g, "create_final_summary_with_status", return_value={"final_summary": "done", "summary_status": "success", "summary_error": "", "summary_error_status": None, "summary_elapsed_seconds": 0.0, "summary_model": "fixture"}):
            result = g.briefing_graph.invoke(state, config={"recursion_limit": 20})
        self.assertEqual(state, original)
        self.assertIsNone(result["prefetched_interest"])
        json.dumps(result, allow_nan=False)
        return result, collect.call_count, decision.call_count

    def test_success_reused_without_graph_collection(self):
        result, calls, llm = self.run_graph(collection([candidate()]))
        self.assertEqual(calls, 0)
        self.assertEqual(llm, 1)
        self.assertTrue(d.verify_interest_data(result))
        self.assertEqual(result["agent_attempts"]["interest"], 1)

    def test_partial_retries_fresh(self):
        result, calls, llm = self.run_graph(collection([candidate(rate=None)], "partial", "offline"), [collection([candidate()])])
        self.assertEqual(calls, 1)
        self.assertEqual(llm, 1)
        self.assertEqual(result["agent_attempts"]["interest"], 2)
        self.assertTrue(d.verify_interest_data(result))

    def test_error_retries_fresh(self):
        result, calls, llm = self.run_graph(collection([], "error", "offline"), [collection([candidate()])])
        self.assertEqual(calls, 1)
        self.assertEqual(llm, 1)
        self.assertTrue(d.verify_interest_data(result))

    def test_failed_retry_clears_stale_candidates(self):
        result, calls, llm = self.run_graph(collection([candidate(rate=None)], "partial", "offline"), [RuntimeError("offline")])
        self.assertEqual(calls, 1)
        self.assertEqual(llm, 0)
        self.assertEqual(result["decision"]["action"], "NO_ACTION")
        self.assertEqual(result["interest_candidates"], [])
        self.assertIsNone(result["interest_data"])
        self.assertIsNone(result.get("trade_proposal"))

    def test_no_data_is_not_retried(self):
        result, calls, llm = self.run_graph(collection([], "no_data"))
        self.assertEqual(calls, 0)
        self.assertEqual(llm, 0)
        self.assertEqual(result["agent_status"]["interest"], "no_data")
        self.assertEqual(result["decision"]["action"], "NO_ACTION")

    def test_semantic_retry_collects_fresh(self):
        result, calls, llm = self.run_graph(collection([candidate()]), [collection([candidate("000660")])],
            review=[{"next_agent": "interest", "reason": "review"}, {"next_agent": "summary", "reason": "done"}])
        self.assertEqual(calls, 1)
        self.assertEqual(result["interest_candidates"][0]["ticker"], "000660")
        self.assertEqual(result["agent_attempts"]["interest"], 2)

    def test_standalone_graph_still_collects(self):
        result, calls, llm = self.run_graph(None, [collection([candidate()])])
        self.assertEqual(calls, 1)
        self.assertEqual(llm, 1)
        self.assertTrue(d.verify_interest_data(result))

    def test_separate_runs_do_not_share_prefetch(self):
        first, calls1, _ = self.run_graph(collection([candidate()]))
        second, calls2, _ = self.run_graph(collection([candidate("000660")]))
        self.assertEqual((calls1, calls2), (0, 0))
        self.assertEqual(first["interest_candidates"][0]["ticker"], "005930")
        self.assertEqual(second["interest_candidates"][0]["ticker"], "000660")


if __name__ == "__main__":
    unittest.main()
