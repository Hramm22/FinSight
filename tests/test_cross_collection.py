import json
import unittest
from copy import deepcopy
from datetime import date, timedelta
from unittest.mock import patch

from app.agents import decision_agent as d
from app.graph import briefing_graph as g
from app.utils.cross_collection import validate_cross_collection
from app.collectors import market_collector as c
from app.services import briefing_service as service
from app.api import briefing as api
from app.utils.interest_score import analyze_interest_score
from test_market_collection import row, WATCHLIST
from test_news_collection import news_fixture, MACRO


def interest(day=None):
    day = day or date.today()
    quote = {"ticker": "005930", "name": "삼성전자", "market": "KOSPI",
             "current_price": 110000, "price_date": day.isoformat(), "price_source": "npay_daily",
             "price_status": "success", "reference_price": 100000, "change_amount": 10000,
             "price_direction": "RISING", **analyze_interest_score(0, 10.0),
             "news_evidence": [], "reason": "상승률 상위"}
    return {"candidates": [quote], "status": "success", "error": "", "issues": [],
            "market_status": {"KOSPI": "success", "KOSDAQ": "success"},
            "as_of_date": date.today().isoformat(), "price_date": day.isoformat()}


def ready():
    today = date.today()
    with patch.object(c, "build_dynamic_watchlist", return_value=WATCHLIST), patch.object(c, "get_stock_summary", side_effect=[row(t, requested=today, actual=today) for t in WATCHLIST]):
        market = c.collect_market_summaries(as_of_date=today)
    state = {**news_fixture(), **market, "require_cross_collection": True, "prefetched_interest": interest()}
    with patch.object(g, "analyze_macro_with_status", return_value=MACRO):
        state.update(g.macro_node(state))
    state.update(g.sector_node(state))
    state.update(g.interest_node(state))
    return state


class CrossCollectionTests(unittest.TestCase):
    def assert_blocked(self, state):
        self.assertEqual(validate_cross_collection(state)["status"], "error")
        with patch.object(d, "call_decision_llm") as llm:
            self.assertEqual(d.make_decision(state)["action"], "NO_ACTION")
            self.assertEqual(d.revalidate_trade_proposal(state)["action"], "NO_ACTION")
        llm.assert_not_called()

    def test_success(self):
        state = ready()
        original = deepcopy(state)
        self.assertEqual(validate_cross_collection(state)["status"], "success")
        with patch.object(d, "call_decision_llm", return_value=json.dumps({"action": "HOLD", "reason": "fixture", "ticker": "", "side": "", "evidence": []})) as llm:
            result = g.decision_node(state)
        llm.assert_called_once()
        self.assertEqual(result["cross_collection"]["status"], "success")
        self.assertEqual(state, original)
        json.dumps(result, allow_nan=False)

    def test_date_mismatch_after_retry(self):
        state = ready()
        state["agent_attempts"] = {"interest": 2}
        with patch.object(g, "collect_market_interest", return_value=interest(date.today()-timedelta(days=1))) as collect:
            state.update(g.interest_node(state))
        collect.assert_called_once()
        self.assertEqual(state["agent_status"]["interest"], "success")
        self.assertIn("Market·Interest 거래일 불일치", validate_cross_collection(state)["issues"])
        self.assert_blocked(state)

    def test_retry_failure_clears_collection(self):
        state = ready()
        with patch.object(g, "collect_market_interest", side_effect=RuntimeError("offline")):
            state.update(g.interest_node(state))
        self.assertIsNone(state["interest_collection"])
        self.assertIsNone(state["interest_data"])
        self.assert_blocked(state)

    def test_missing_metadata(self):
        state = ready()
        for key in ("news_collection", "macro_news_collection", "market_collection", "sector_data", "interest_collection", "interest_data", "interest_candidates"):
            with self.subTest(key=key):
                altered = deepcopy(state)
                del altered[key]
                self.assert_blocked(altered)

    def test_interest_metadata_tampering(self):
        state = ready()
        for key, value in (("status", "partial"), ("error", "offline"), ("issues", ["offline"]), ("market_status", {"KOSPI": "success"}), ("price_date", "2025-01-01")):
            with self.subTest(key=key):
                altered = deepcopy(state)
                altered["interest_collection"][key] = value
                self.assert_blocked(altered)

    def test_raw_candidate_tampering(self):
        state = ready()
        state["interest_collection"]["candidates"][0]["change_amount"] = 1
        self.assert_blocked(state)

    def test_invalid_marker(self):
        state = ready()
        state["require_cross_collection"] = False
        self.assert_blocked(state)

    def test_cached_success_not_trusted(self):
        state = ready()
        state["cross_collection"] = {"status": "success"}
        state["interest_collection"]["status"] = "partial"
        self.assert_blocked(state)

    def test_summary_warning(self):
        state = ready()
        del state["interest_collection"]
        with patch.object(g, "create_final_summary_with_status", return_value={"final_summary": "fixture", "summary_status": "success", "summary_error": "", "summary_error_status": None, "summary_elapsed_seconds": 0.0, "summary_model": "fixture"}):
            result = g.summary_node(state)
        self.assertIn("[통합 수집 제한]", result["final_summary"])
        self.assertEqual(result["cross_collection"]["status"], "error")

    def test_partial_news_even_with_success_agents(self):
        state = ready()
        state.update(news_fixture(partial=True))
        state["macro_news_collection"] = deepcopy(state["news_collection"])
        self.assert_blocked(state)

    def test_service_api_propagate_strict_mode(self):
        state = ready()
        market = {key: state[key] for key in ("market_data", "market_collection")}
        news = {key: state[key] for key in ("news_data", "news_collection")}
        with patch.object(service, "collect_news", return_value=news), patch.object(service, "collect_market_interest", return_value=interest()), patch.object(service, "collect_market_summaries", return_value=market):
            initial = service.create_briefing_data()
        self.assertIs(initial["require_cross_collection"], True)
        checked = validate_cross_collection(state)
        with patch.object(api, "create_briefing_data", return_value=initial), patch.object(api.briefing_graph, "invoke", return_value={"cross_collection": checked, "interest_collection": state["interest_collection"]}) as invoke:
            result = api.generate_briefing_result()
        invoke.assert_called_once_with(initial)
        self.assertEqual(result["cross_collection"], checked)
        self.assertEqual(result["interest_collection"], state["interest_collection"])

    def test_proposal_rechecks_after_decision(self):
        state = ready()
        state["decision"] = {"action": "PROPOSE_TRADE", "ticker": "005930", "side": "BUY", "reason": "fixture", "evidence": []}
        state["interest_collection"]["price_date"] = "2025-01-01"
        self.assertEqual(g.proposal_node(state)["trade_proposal"]["status"], "rejected")


if __name__ == "__main__":
    unittest.main()
