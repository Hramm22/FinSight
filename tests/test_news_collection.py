import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from app.collectors import news_collector as c
from app.utils.news_collection import NEWS_SOURCES, build_news_metadata, validate_news_collection
from app.agents import decision_agent as d
from app.graph import briefing_graph as g
from app.services import briefing_service as service
from app.api import briefing as api

DAY = "2025-06-10T10:00:00+09:00"
MACRO = {"status": "success", "error": "", "analysis": "Macro analysis"}


def entry(index=0, **changes):
    return {"title": f"증시 반도체 뉴스 {index}", "link": f"https://example.com/article/{index}",
            "published_parsed": (2025, 6, 10, 0, 0, 0, 1, 161, 0), **changes}


def feed(entries=(), **changes):
    return {"entries": list(entries), "version": "rss20", "bozo": False, **changes}


def news_fixture(partial=False, empty=False, all_failed=False):
    rows = [] if empty or all_failed else [c.build_news_item(NEWS_SOURCES[0], "증시 반도체 뉴스", "https://example.com/article/1", DAY)]
    feeds = {source: {"status": "success", "collected_count": 0, "rejected_count": 0, "error": ""} for source in NEWS_SOURCES}
    if rows:
        feeds[NEWS_SOURCES[0]]["collected_count"] = 1
    if partial or all_failed:
        for source in NEWS_SOURCES if all_failed else NEWS_SOURCES[1:2]:
            feeds[source].update(status="error", error="Timeout")
    metadata = build_news_metadata(rows, feeds, datetime.now(timezone.utc).isoformat(), 0)
    return {"news_data": rows, "news_collection": metadata}


def empty_news():
    return news_fixture(empty=True)


def collect(feeds):
    with patch.object(c.requests, "get") as get, patch.object(c.feedparser, "parse", side_effect=feeds) as parse:
        get.return_value.content = b"rss fixture"
        result = c.collect_news()
    return result, get, parse


def ready(state):
    return {**state, "agent_status": dict.fromkeys(("macro", "sector", "interest"), "success"),
            "agent_errors": dict.fromkeys(("macro", "sector", "interest"), "")}


class NewsCollectionTests(unittest.TestCase):
    def test_success_timeout_and_counts(self):
        result, get, parse = collect([feed([entry(i)]) for i in range(3)])
        meta = result["news_collection"]
        self.assertEqual(meta["status"], "success")
        self.assertEqual((meta["requested_feed_count"], meta["successful_feed_count"], meta["selected_count"]), (3, 3, 3))
        self.assertEqual(get.call_count, 3)
        self.assertTrue(all(call.kwargs["timeout"] == c.RSS_TIMEOUT for call in get.call_args_list))
        self.assertTrue(all(call.args == (b"rss fixture",) for call in parse.call_args_list))
        self.assertEqual(get.return_value.raise_for_status.call_count, 3)
        self.assertEqual(validate_news_collection(result["news_data"], meta), "success")
        json.dumps(result, allow_nan=False)

    def test_partial_http_failure_preserves_news(self):
        response = Mock(content=b"rss fixture")
        with patch.object(c.requests, "get", side_effect=[response, c.requests.Timeout("offline"), response]), patch.object(c.feedparser, "parse", side_effect=[feed([entry(1)]), feed([entry(2)])]):
            result = c.collect_news()
        meta = result["news_collection"]
        self.assertEqual(meta["status"], "partial")
        self.assertEqual(meta["failed_feed_count"], 1)
        self.assertEqual(meta["failures"], [{"source": NEWS_SOURCES[1], "status": "error", "reason": "Timeout"}])
        self.assertEqual(len(result["news_data"]), 2)

    def test_all_feed_failures(self):
        with patch.object(c.requests, "get", side_effect=c.requests.ConnectionError("offline")), patch.object(c.feedparser, "parse") as parse:
            result = c.collect_news()
        parse.assert_not_called()
        self.assertEqual(result["news_collection"]["status"], "error")
        self.assertEqual(result["news_collection"]["failed_feed_count"], 3)
        self.assertEqual(result["news_data"], [])

    def test_healthy_empty_feeds(self):
        result, _, _ = collect([feed(), feed(), feed()])
        self.assertEqual(result["news_collection"]["status"], "no_data")
        self.assertEqual(result["news_collection"]["successful_feed_count"], 3)

    def test_invalid_entries_isolated(self):
        future = datetime.now(timezone.utc) + timedelta(days=1)
        bad = [None, entry(1, title=" "), entry(2, link="javascript:alert(1)"), entry(3, link="https://user:password@example.com/a"),
               entry(4, published_parsed=None), entry(5, published_parsed=(2025, 99, 1, 0, 0, 0)),
               entry(6, published_parsed=future.timetuple()), entry(7, published_parsed=(2025, 6, 10, 0, 0))]
        result, _, _ = collect([feed(bad + [entry(9)]), feed(), feed()])
        meta = result["news_collection"]
        self.assertEqual(meta["rejected_count"], len(bad))
        self.assertEqual(meta["status"], "partial")
        self.assertEqual(len(result["news_data"]), 1)

    def test_all_invalid_is_error(self):
        result, _, _ = collect([feed([entry(title="")]), feed(), feed()])
        self.assertEqual(result["news_collection"]["status"], "error")
        self.assertEqual(result["news_collection"]["rejected_count"], 1)

    def test_parser_warning_and_non_rss_response(self):
        result, _, _ = collect([feed([entry(1)], bozo=True), feed(version=""), feed([entry(2)])])
        meta = result["news_collection"]
        self.assertEqual(meta["status"], "partial")
        self.assertEqual(meta["feed_results"][NEWS_SOURCES[0]]["status"], "partial")
        self.assertEqual(meta["feed_results"][NEWS_SOURCES[1]]["status"], "error")
        self.assertEqual(len(result["news_data"]), 2)

    def test_http_status_checked_before_parse(self):
        bad = Mock()
        bad.raise_for_status.side_effect = c.requests.HTTPError("503")
        good = Mock(content=b"rss fixture")
        with patch.object(c.requests, "get", side_effect=[bad, good, good]), patch.object(c.feedparser, "parse", side_effect=[feed([entry(1)]), feed([entry(2)])]) as parse:
            result = c.collect_news()
        self.assertEqual(parse.call_count, 2)
        self.assertEqual(result["news_collection"]["status"], "partial")

    def test_normalized_link_dedup_preserves_meaningful_query(self):
        links = ["https://example.com/a?id=1&utm_source=rss#fragment", "https://EXAMPLE.com/a?id=1", "https://example.com/a?id=2"]
        result, _, _ = collect([feed([entry(i, link=link)]) for i, link in enumerate(links)])
        meta = result["news_collection"]
        self.assertEqual((meta["collected_count"], meta["duplicate_count"], meta["unique_count"], meta["selected_count"]), (3, 1, 2, 2))
        self.assertEqual([r["link"] for r in result["news_data"]], [links[0], links[2]])

    def test_selection_limit_and_priority(self):
        groups = [feed([entry(i, title="증시 금리" if i % 2 else "일반 뉴스") for i in range(start, start+15)]) for start in (0, 20, 40)]
        result, _, _ = collect(groups)
        rows = result["news_data"]
        self.assertEqual(result["news_collection"]["collected_count"], 30)
        self.assertEqual(len(rows), 12)
        self.assertTrue(all(row["market_score"] == 10 for row in rows))

    def test_metadata_tampering(self):
        result = news_fixture()
        for key, value in [("selected_count", 2), ("successful_feed_count", True), ("status", "partial"), ("snapshot_digest", "wrong"), ("failures", [{}]), ("collected_at", "2099-01-01T00:00:00+00:00")]:
            metadata = deepcopy(result["news_collection"])
            metadata[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_news_collection(result["news_data"], metadata)

    def test_news_mutation_detected(self):
        result = news_fixture()
        for key, value in [("title", "changed"), ("link", "https://example.com/changed"), ("market_score", 999), ("published_at", "2099-01-01T00:00:00+09:00")]:
            rows = deepcopy(result["news_data"])
            rows[0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_news_collection(rows, result["news_collection"])

    def test_macro_success_preserves_copy(self):
        initial = news_fixture()
        original = deepcopy(initial)
        with patch.object(g, "analyze_macro_with_status", return_value=MACRO) as macro:
            result = g.macro_node(initial)
        macro.assert_called_once_with(initial["news_data"], feedback="")
        self.assertEqual(result["agent_status"]["macro"], "success")
        self.assertEqual(result["macro_news_collection"], initial["news_collection"])
        self.assertIsNot(result["macro_news_collection"], initial["news_collection"])
        self.assertEqual(initial, original)

    def test_macro_partial_and_existing_failure(self):
        for macro_status in ("success", "fallback", "error"):
            initial = news_fixture(partial=True)
            with patch.object(g, "analyze_macro_with_status", return_value={**MACRO, "status": macro_status}) as macro:
                result = g.macro_node(initial)
            macro.assert_called_once()
            self.assertEqual(result["agent_status"]["macro"], "partial" if macro_status == "success" else macro_status)
            self.assertIn("뉴스 수집 불완전", result["macro_analysis"])
            self.assertTrue(result["agent_errors"]["macro"])

    def test_macro_empty_error_and_invalid_skip_llm(self):
        invalid = news_fixture()
        invalid["news_collection"]["selected_count"] = 99
        for initial, status in ((empty_news(), "no_data"), (news_fixture(all_failed=True), "error"), (invalid, "error")):
            with self.subTest(status=status), patch.object(g, "analyze_macro_with_status") as macro:
                result = g.macro_node(initial)
                self.assertEqual(result["agent_status"]["macro"], status)
                macro.assert_not_called()

    def test_decision_independent_guard(self):
        initial = news_fixture(partial=True)
        state = ready({**initial, "macro_news_collection": deepcopy(initial["news_collection"])})
        with patch.object(d, "call_decision_llm") as llm:
            self.assertEqual(d.make_decision(state)["action"], "NO_ACTION")
            self.assertEqual(d.revalidate_trade_proposal(state)["action"], "NO_ACTION")
        llm.assert_not_called()

    def test_decision_success_and_missing_metadata(self):
        initial = news_fixture()
        state = ready({**initial, "macro_news_collection": deepcopy(initial["news_collection"])})
        self.assertTrue(d._agents_ready(state))
        for key in ("news_collection", "macro_news_collection"):
            broken = deepcopy(state)
            del broken[key]
            self.assertFalse(d._agents_ready(broken))
        broken = deepcopy(state)
        broken["news_data"][0]["title"] = "changed"
        self.assertFalse(d._agents_ready(broken))

    def test_api_forwards_and_returns_news_collection(self):
        initial = {**news_fixture(), "market_data": [], "prefetched_interest": None}
        with patch.object(api, "create_briefing_data", return_value=initial), patch.object(api.briefing_graph, "invoke", return_value={"final_summary": "done"}) as invoke:
            result = api.generate_briefing_result()
        invoke.assert_called_once_with(initial)
        self.assertEqual(result["news_collection"], initial["news_collection"])

    def test_service_rejects_corrupt_news_before_other_collectors(self):
        initial = news_fixture()
        initial["news_collection"]["selected_count"] = 99
        with patch.object(service, "collect_news", return_value=initial), patch.object(service, "collect_market_interest") as interest, patch.object(service, "collect_market_summaries") as market:
            with self.assertRaises(ValueError):
                service.create_briefing_data()
        interest.assert_not_called()
        market.assert_not_called()

    def test_summary_preserves_collection_warning(self):
        with patch.object(g, "create_final_summary_with_status", return_value={"final_summary": "summary", "summary_status": "success", "summary_error": "", "summary_error_status": None, "summary_elapsed_seconds": 0.0, "summary_model": "fixture"}):
            result = g.summary_node(news_fixture(partial=True))
            self.assertIn("뉴스 수집 제한", result["final_summary"])
            self.assertTrue(result["final_summary"].endswith("summary"))
            self.assertEqual(g.summary_node(news_fixture())["final_summary"], "summary")

    def test_legacy_wrappers_and_historical_save(self):
        initial = news_fixture()
        with patch.object(c, "collect_news", return_value=initial):
            self.assertEqual(c.get_all_news(), initial["news_data"])
        with patch.object(c.requests, "get") as get, patch.object(c.feedparser, "parse", return_value=feed([entry(1)])):
            get.return_value.content = b"rss fixture"
            self.assertEqual(c.get_news_from_feed("custom", "https://example.com/rss")[0]["source"], "custom")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "news.json"
            self.assertEqual(c.save_historical_news(initial["news_data"], path)["added"], 1)
            self.assertEqual(c.save_historical_news(initial["news_data"], path)["added"], 0)
            self.assertEqual(c.load_historical_news("2025-06-10", path), initial["news_data"])
            self.assertEqual(c.load_historical_news("2025-06-09", path), [])


if __name__ == "__main__":
    unittest.main()
