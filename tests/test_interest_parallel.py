import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from unittest.mock import patch

from app.collectors import market_interest_collector as c
from app.agents.interest_agent import analyze_interest_with_status


NEWS = [{"title": "삼성전자 SK하이닉스 NAVER 카카오 현대차 기아자동차 실적"}]
TICKERS = ["005930", "000660", "035420", "035720", "005380", "000270"]


def discovery():
    return {"stocks": [], "issues": [], "market_status": {"KOSPI": "success", "KOSDAQ": "success"}, "conflicting_tickers": []}


def quote(day, rate=10):
    return {"current_price": 110000, "change_rate": float(rate), "price_date": day.isoformat(),
            "price_source": "npay_daily", "price_status": "success",
            "reference_price": 100000, "change_amount": 10000, "price_direction": "RISING"}


class ParallelInterestTests(unittest.TestCase):
    def collect(self, fn, workers=3, news=None):
        with patch.object(c, "collect_rising_stocks", side_effect=discovery), patch.object(c, "get_daily_quote", side_effect=fn), patch.object(c, "QUOTE_MAX_WORKERS", workers):
            return c.collect_market_interest(NEWS if news is None else news)

    def test_concurrency_bounded_and_once_per_ticker(self):
        lock = threading.Lock()
        barrier = threading.Barrier(3, timeout=5)
        active = peak = 0
        calls = []

        def fetch(ticker, day):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
                calls.append(ticker)
                first_wave = len(calls) <= 3
            try:
                if first_wave:
                    barrier.wait()
                return quote(day)
            finally:
                with lock:
                    active -= 1

        result = self.collect(fetch)
        self.assertEqual(result["status"], "success")
        self.assertEqual(peak, 3)
        self.assertCountEqual(calls, TICKERS)
        self.assertEqual(len(result["candidates"]), 6)

    def test_parallel_matches_serial_output(self):
        def fetch(ticker, day):
            return quote(day)
        self.assertEqual(self.collect(fetch, 1), self.collect(fetch, 3))

    def test_failure_isolation_and_order(self):
        def fetch(ticker, day):
            if ticker in ("005930", "035420"):
                raise RuntimeError("offline")
            return quote(day)
        serial = self.collect(fetch, 1)
        parallel = self.collect(fetch, 3)
        self.assertEqual(serial, parallel)
        self.assertEqual(parallel["status"], "partial")
        self.assertEqual([issue.split()[0] for issue in parallel["issues"]], ["005930", "035420"])
        self.assertEqual(sum(row["change_rate"] is None for row in parallel["candidates"]), 2)

    def test_dates_and_agent_validation_preserved(self):
        def fetch(ticker, day):
            return quote(day - timedelta(days=1) if ticker == "005930" else day)
        result = self.collect(fetch)
        agent = analyze_interest_with_status(result["candidates"], result["status"], result["error"])
        self.assertEqual(agent["status"], "partial")
        self.assertEqual(agent["interest_data"]["validation"]["missing_price_count"], 1)
        self.assertEqual(agent["interest_data"]["validation"]["rejected_count"], 0)

    def test_empty_skips_executor(self):
        with patch.object(c, "ThreadPoolExecutor") as executor:
            result = self.collect(lambda *args: self.fail("unexpected quote"), news=[])
        executor.assert_not_called()
        self.assertEqual(result["status"], "no_data")

    def test_all_quote_failures_preserve_news_only(self):
        def fetch(*args):
            raise RuntimeError("offline")
        result = self.collect(fetch)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["issues"]), 6)
        self.assertTrue(all(row["score_basis"] == "news_only" for row in result["candidates"]))

    def test_concurrent_requests_isolated(self):
        def fetch(ticker, day):
            return quote(day)
        with patch.object(c, "collect_rising_stocks", side_effect=discovery), patch.object(c, "get_daily_quote", side_effect=fetch):
            with ThreadPoolExecutor(max_workers=2) as executor:
                first = executor.submit(c.collect_market_interest, [{"title": "삼성전자 실적"}])
                second = executor.submit(c.collect_market_interest, [{"title": "SK하이닉스 실적"}])
                self.assertEqual([row["ticker"] for row in first.result()["candidates"]], ["005930"])
                self.assertEqual([row["ticker"] for row in second.result()["candidates"]], ["000660"])


if __name__ == "__main__":
    unittest.main()
