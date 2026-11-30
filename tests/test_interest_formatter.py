import unittest
from datetime import date, timedelta
from copy import deepcopy
from unittest.mock import patch
from app.agents import interest_agent as a
from app.utils.interest_score import analyze_interest_score


from app.utils import formatter as f


def candidate(ticker='005930', rate=10.0, count=1):
    return {'ticker': ticker, 'name': 'Samsung' + ticker, 'market': 'KOSPI',
            'current_price': 100000 if rate is not None else None,
            'price_date': date.today().isoformat() if rate is not None else None,
            'price_source': 'pykrx_daily' if rate is not None else None,
            'price_status': 'success' if rate is not None else 'unavailable',
            **analyze_interest_score(count, rate),
            'news_evidence': [f'News {ticker} {i}' for i in range(count)],
            'reason': 'fixture'}


class InterestFormatterTests(unittest.TestCase):
    def test_success_preserves_fields(self):
        report = a.analyze_market_interest([candidate(rate=.03)])
        compact = f.format_interest_compact(report)
        for value in ['Samsung005930(005930)', '뉴스 기반 관심 종목', '뉴스 언급: 1회', '등락률: 0.03%', '관심도 점수: 30.02', date.today().isoformat()]:
            with self.subTest(value=value):
                self.assertIn(value, compact)

    def test_partial_preserves_counts_and_missing_values(self):
        report = a.analyze_market_interest([candidate(rate=None)])
        compact = f.format_interest_compact(report)
        self.assertIn(a.PARTIAL_NOTICE, compact)
        self.assertIn('입력 1개 / 분석 성공 1개 / 검증 실패 0개 / 시세 미확인 1개', compact)
        self.assertIn('등락률: 미확인', compact)
        self.assertIn('거래일: 미확인', compact)
        self.assertNotIn('등락률: 0.0%', compact)

    def test_terminal_states_hide_candidates(self):
        report = a.analyze_market_interest([candidate()])
        for notice in [a.NO_DATA_NOTICE, a.ERROR_NOTICE]:
            with self.subTest(notice=notice):
                self.assertEqual(f.format_interest_compact(notice+'\n'+report), notice)

    def test_summary_boundary_and_late_notice(self):
        report = a.analyze_market_interest([candidate()])
        compact = f.format_interest_compact(report+'\n① Fake(123456)\n'+a.ERROR_NOTICE)
        self.assertNotIn('Fake', compact)
        self.assertNotIn(a.ERROR_NOTICE, compact)

    def test_final_briefing_preserves_status(self):
        for rows, notice in [([], a.NO_DATA_NOTICE), ([candidate(rate=None)], a.PARTIAL_NOTICE), ([{}], a.ERROR_NOTICE)]:
            with self.subTest(notice=notice):
                report = a.analyze_market_interest(rows)
                self.assertIn(notice, f.format_final_briefing('', '', report, 'Test summary'))

    def test_legacy_empty(self):
        self.assertIn('없습니다', f.format_interest_compact(''))
