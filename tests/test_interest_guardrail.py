import unittest
from datetime import date, timedelta
from copy import deepcopy
from unittest.mock import patch
from app.agents import interest_agent as a
from app.utils.interest_score import analyze_interest_score


def candidate(ticker='005930', rate=10.0, count=1):
    return {'ticker': ticker, 'name': 'Samsung' + ticker, 'market': 'KOSPI',
            'current_price': 100000 if rate is not None else None,
            'price_date': date.today().isoformat() if rate is not None else None,
            'price_source': 'pykrx_daily' if rate is not None else None,
            'price_status': 'success' if rate is not None else 'unavailable',
            **analyze_interest_score(count, rate),
            'news_evidence': [f'News {ticker} {i}' for i in range(count)],
            'reason': 'fixture'}


class InterestGuardrailTests(unittest.TestCase):
    def test_success_and_legacy(self):
        result = a.analyze_interest_with_status([candidate()])
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['error'], '')
        self.assertEqual(result['analysis'], a.analyze_market_interest([candidate()]))

    def test_empty(self):
        result = a.analyze_interest_with_status([])
        self.assertEqual(result['status'], 'no_data')
        self.assertEqual(result['analysis'], a.NO_DATA_NOTICE)

    def test_missing_quote(self):
        result = a.analyze_interest_with_status([candidate(rate=None)])
        self.assertEqual(result['status'], 'partial')
        self.assertIsNone(result['interest_data']['candidates'][0]['change_rate'])
        self.assertIn('미확인', result['analysis'])
        self.assertNotIn('등락률: 0.0%', result['analysis'])

    def test_zero_and_small_rate(self):
        for rate in [0, .03]:
            with self.subTest(rate=rate):
                result = a.analyze_interest_with_status([candidate(rate=rate)])
                self.assertEqual(result['status'], 'success')
                self.assertIn(f'등락률: {float(rate)}%', result['analysis'])

    def test_invalid_candidate_fields(self):
        for field, value in [('interest_score', 999), ('change_rate', float('inf')), ('ticker', '123'), ('current_price', -1), ('news_evidence', []), ('score_basis', 'news_only'), ('market', 'INVALID'), ('price_date', '2000-01-01')]:
            with self.subTest(field=field):
                row = candidate()
                row[field] = value
                result = a.analyze_interest_with_status([row])
                self.assertEqual(result['status'], 'error')
                self.assertEqual(result['interest_data']['validation']['rejected_count'], 1)

    def test_duplicate_tickers_isolated(self):
        result = a.analyze_interest_with_status([candidate(), candidate(), candidate('000660')])
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['interest_data']['validation']['rejected_count'], 2)
        self.assertEqual([r['ticker'] for r in result['interest_data']['candidates']], ['000660'])

    def test_ranking_and_limit(self):
        rows = [candidate(f'{i:06d}', count=i) for i in range(1, 8)]
        data = a.build_interest_json(rows)
        self.assertEqual(len(data['candidates']), 7)
        self.assertEqual([r['news_count'] for r in data['top_candidates']], [7, 6, 5, 4, 3])

    def test_tie_break(self):
        data = a.build_interest_json([candidate('005930'), candidate('000660')])
        self.assertEqual([r['ticker'] for r in data['candidates']], ['000660', '005930'])

    def test_collection_status_propagated(self):
        for status in ['partial', 'error']:
            with self.subTest(status=status):
                result = a.analyze_interest_with_status([candidate()], status, 'offline')
                self.assertEqual(result['status'], status)
                self.assertEqual(result['error'], 'offline')

    def test_inconsistent_dates(self):
        row = candidate('000660')
        row['price_date'] = (date.today()-timedelta(days=1)).isoformat()
        result = a.analyze_interest_with_status([candidate(), row])
        self.assertEqual(result['status'], 'error')
        self.assertIsNone(result['interest_data'])

    def test_input_unchanged_and_json_safe(self):
        import json
        rows = [candidate()]
        original = deepcopy(rows)
        with patch('requests.post') as post:
            result = a.analyze_interest_with_status(rows)
        post.assert_not_called()
        self.assertEqual(rows, original)
        json.dumps(result, allow_nan=False)
