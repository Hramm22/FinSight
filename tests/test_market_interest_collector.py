import unittest
from datetime import date, timedelta
from unittest.mock import Mock, patch

from app.collectors import market_interest_collector as c


def discovery(stocks=None, issues=None):
    return {'stocks': stocks or [], 'issues': issues or [], 'market_status': {'KOSPI': 'success', 'KOSDAQ': 'success'}, 'conflicting_tickers': []}


def quote(rate=10, day=None):
    return {'current_price': 100000, 'change_rate': rate, 'price_date': (day or date.today()).isoformat(), 'price_source': 'pykrx_daily', 'price_status': 'success'}


class MarketInterestCollectorTests(unittest.TestCase):
    def test_price_parser(self):
        self.assertEqual(c.clean_number('100,000'), 100000)
        for value in ['', '-100', 'abc100', '0', '1,00']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                c.clean_number(value)

    def test_rate_parser(self):
        for value, expected in [('0.00%', 0), ('+0.03%', .03), ('−12.3%', -12.3)]:
            with self.subTest(value=value):
                self.assertEqual(c.clean_percent(value), expected)
        for value in ['', 'NaN', 'inf', 'abc', '-101%']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                c.clean_percent(value)

    def test_excluded_instruments(self):
        for name in ['KODEX 200', '삼성전자우', '테스트스팩', 'TIGER ETF']:
            with self.subTest(name=name):
                self.assertFalse(c.is_common_stock(name))
        self.assertTrue(c.is_common_stock('삼성전자'))

    def test_news_deduplication_and_invalid_rows(self):
        titles, rejected = c.prepare_news([{'title': 'NAVER  news'}, {'title': 'naver news'}, {}, None])
        self.assertEqual(titles, ['NAVER news'])
        self.assertEqual(rejected, 2)

    def test_alias_count_and_boundaries(self):
        news = [{'title': '삼성전자 삼전 실적'}, {'title': 'NAVER 주가'}, {'title': 'XNAVERX'}, {'title': '카카오뱅크 실적'}]
        counts = c.count_news_mentions(news, {'삼성전자': ['삼전', '삼성전자'], 'NAVER': ['NAVER'], '카카오': ['카카오']})
        self.assertEqual(counts, {'삼성전자': 1, 'NAVER': 1, '카카오': 0})

    @patch.object(c.requests, 'get')
    def test_json_parser(self, get):
        response = get.return_value
        response.json.return_value = [self.api_row()]
        rows, count = c.fetch_npay_rise_page('KOSPI', 2)
        self.assertEqual(count, 1)
        self.assertEqual(rows[0]['ticker'], '005930')
        self.assertEqual(rows[0]['change_rate'], .03)
        response.raise_for_status.assert_called_once()
        self.assertEqual(get.call_args.kwargs['params'], {
            'tradeType': 'KRX', 'marketType': 'KOSPI', 'orderType': 'up',
            'startIdx': 20, 'pageSize': 20,
        })

    @staticmethod
    def api_row(**changes):
        return {'itemname': '삼성전자', 'itemcode': '005930', 'sosok': '0',
                'type': 'ST', 'tradeStopYn': 'N', 'tradableStatus': 'tradable',
                'nowPrice': '100000', 'prevChangeRate': '0.03', **changes}

    @patch.object(c.requests, 'get')
    def test_invalid_api_payload(self, get):
        for payload in ({'error': 'offline'}, [None], [self.api_row(sosok='1')],
                        [self.api_row(itemcode='bad')], [self.api_row(nowPrice='0')],
                        [self.api_row(prevChangeRate='NaN')]):
            with self.subTest(payload=payload):
                get.return_value.json.return_value = payload
                with self.assertRaises(ValueError):
                    c.fetch_npay_rise_page('KOSPI', 1)

    @patch.object(c.requests, 'get')
    def test_api_excluded_rows(self, get):
        get.return_value.json.return_value = [self.api_row(type='ETF'),
            self.api_row(tradeStopYn='Y'), self.api_row(tradableStatus='halt'),
            self.api_row(prevChangeRate='0'), self.api_row(itemname='삼성전자우')]
        self.assertEqual(c.fetch_npay_rise_page('KOSPI', 1), ([], 5))

    @patch.object(c, 'fetch_npay_rise_page')
    def test_global_ranking(self, parse):
        parse.side_effect = [([{'ticker': '005930', 'market': 'KOSPI', 'change_rate': 1}], 1),
                             ([{'ticker': '123456', 'market': 'KOSDAQ', 'change_rate': 9}], 1)]
        result = c.collect_rising_stocks(limit=1)
        self.assertEqual(result['stocks'][0]['ticker'], '123456')
        self.assertEqual(parse.call_count, 2)
        self.assertEqual(parse.call_args_list[0].args, ('KOSPI', 1))
        self.assertEqual(parse.call_args_list[1].args, ('KOSDAQ', 1))

    @patch.object(c, 'fetch_npay_rise_page')
    def test_market_failure_preserved(self, parse):
        parse.side_effect = [RuntimeError('offline'), ([], 0)]
        result = c.collect_rising_stocks(limit=1)
        self.assertEqual(result['market_status']['KOSPI'], 'error')
        self.assertTrue(result['issues'])

    @patch.object(c, 'fetch_npay_rise_page')
    def test_filtered_full_page_continues(self, parse):
        parse.side_effect = [([], 20), ([{'ticker': '005930', 'market': 'KOSPI', 'change_rate': 1}], 1), ([], 0)]
        result = c.collect_rising_stocks(limit=1)
        self.assertEqual(parse.call_count, 3)
        self.assertEqual(result['stocks'][0]['ticker'], '005930')

    @patch.object(c.requests, 'get')
    def test_daily_quote_uses_latest_allowed_date(self, fetch):
        day = date.today() - timedelta(days=1)
        def row(day, price, amount, rate):
            return {'localTradedAt': day.isoformat(), 'closePrice': str(price),
                    'compareToPreviousClosePrice': str(amount), 'fluctuationsRatio': str(rate),
                    'compareToPreviousPrice': {'code': '2', 'name': 'RISING'}}
        fetch.return_value.json.return_value = [
            row(day + timedelta(days=1), 120000, 10000, 9.09),
            row(day - timedelta(days=1), 100000, 1000, 1.01),
            row(day, 110000, 10000, 10),
        ]
        self.assertEqual(c.get_daily_quote('005930', day), {
            'current_price': 110000, 'change_rate': 10.0,
            'price_date': day.isoformat(), 'price_source': 'npay_daily',
            'price_status': 'success', 'reference_price': 100000,
            'change_amount': 10000, 'price_direction': 'RISING',
        })
        fetch.return_value.raise_for_status.assert_called_once()
        self.assertEqual(fetch.call_args.kwargs['timeout'], 10)

    @patch.object(c, 'collect_rising_stocks', return_value=discovery())
    @patch.object(c, 'get_daily_quote', side_effect=RuntimeError('offline'))
    def test_missing_quote_not_zero(self, fetch, rising):
        result = c.collect_market_interest([{'title': '삼성전자 실적'}])
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(len(result['candidates']), 1)
        row = result['candidates'][0]
        self.assertIsNone(row['change_rate'])
        self.assertIsNone(row['current_price'])
        self.assertEqual(row['interest_score'], 30)
        self.assertEqual(row['score_basis'], 'news_only')

    @patch.object(c, 'collect_rising_stocks', return_value=discovery())
    @patch.object(c, 'get_daily_quote')
    def test_empty_collection(self, fetch, rising):
        result = c.collect_market_interest([])
        self.assertEqual(result['status'], 'no_data')
        fetch.assert_not_called()

    @patch.object(c, 'collect_rising_stocks', return_value=discovery())
    @patch.object(c, 'get_daily_quote')
    def test_inconsistent_trading_dates(self, fetch, rising):
        fetch.side_effect = [quote(), quote(day=date.today()-timedelta(days=1))]
        result = c.collect_market_interest([{'title': '삼성전자 실적'}, {'title': 'SK하이닉스 실적'}])
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(sum(row['change_rate'] is None for row in result['candidates']), 1)
