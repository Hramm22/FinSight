
import unittest

from datetime import date, datetime, timedelta
from unittest.mock import patch

import numpy as np
import pandas as pd

from app.collectors import market_collector as collector


AS_OF_DATE = date(2025, 6, 10)


def make_price_frame():
    return pd.DataFrame(
        {
            "종가": [
                50000,
                80000,
                100000,
                120000,
                999999,
            ],
        },
        index=pd.to_datetime([
            "2024-06-10",
            "2025-03-12",
            "2025-05-09",
            "2025-06-10",
            "2025-06-11",
        ]),
    )


def make_close_frame(value):
    return pd.DataFrame(
        {"종가": [value]},
        index=pd.to_datetime(["2025-06-10"]),
    )


class MarketCollectorTests(unittest.TestCase):

    def get_mocked_summary(self, frame=None):
        if frame is None:
            frame = make_price_frame()

        with patch.object(
            collector.stock,
            "get_market_ohlcv_by_date",
            return_value=frame,
        ), patch.object(
            collector.stock,
            "get_market_ticker_name",
            return_value="삼성전자",
        ):
            return collector.get_stock_summary(
                ticker="005930",
                as_of_date=AS_OF_DATE,
            )

    def test_valid_close(self):
        result_date, close = (
            collector._get_close_on_or_before(
                make_close_frame(100000),
                AS_OF_DATE,
            )
        )

        self.assertEqual(result_date, AS_OF_DATE)
        self.assertEqual(close, 100000.0)

    def test_close_on_previous_trading_day(self):
        result_date, close = (
            collector._get_close_on_or_before(
                make_price_frame(),
                date(2025, 5, 11),
            )
        )

        self.assertEqual(
            result_date,
            date(2025, 5, 9),
        )

        self.assertEqual(close, 100000.0)

    def test_missing_historical_close(self):
        with self.assertRaises(ValueError):
            collector._get_close_on_or_before(
                make_price_frame(),
                date(2020, 1, 1),
            )

    def test_invalid_close_values(self):
        values = [
            None,
            "100000",
            True,
            False,
            0,
            -100,
            float("nan"),
            float("inf"),
            float("-inf"),
        ]

        for value in values:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    collector._get_close_on_or_before(
                        make_close_frame(value),
                        AS_OF_DATE,
                    )

    def test_numpy_close_accepted(self):
        result_date, close = (
            collector._get_close_on_or_before(
                make_close_frame(
                    np.int64(100000)
                ),
                AS_OF_DATE,
            )
        )

        self.assertEqual(result_date, AS_OF_DATE)
        self.assertEqual(close, 100000.0)

    def test_default_as_of_date(self):
        self.assertEqual(
            collector.parse_as_of_date(None),
            date.today(),
        )

    def test_date_object_accepted(self):
        self.assertEqual(
            collector.parse_as_of_date(AS_OF_DATE),
            AS_OF_DATE,
        )

    def test_date_string_accepted(self):
        self.assertEqual(
            collector.parse_as_of_date("2025-06-10"),
            AS_OF_DATE,
        )

    def test_invalid_date_string(self):
        with self.assertRaises(ValueError):
            collector.parse_as_of_date("invalid-date")

    def test_future_date_rejected(self):
        future_date = date.today() + timedelta(days=1)

        with self.assertRaises(ValueError):
            collector.parse_as_of_date(future_date)

    def test_invalid_date_types(self):
        for value in [
            20250610,
            True,
            datetime(2025, 6, 10),
        ]:
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    collector.parse_as_of_date(value)

    def test_return_calculations(self):
        result = self.get_mocked_summary()

        self.assertEqual(
            result["month_return"],
            20.0,
        )

        self.assertEqual(
            result["three_month_return"],
            50.0,
        )

        self.assertEqual(
            result["year_return"],
            140.0,
        )

    def test_return_base_dates(self):
        result = self.get_mocked_summary()

        self.assertEqual(
            result["return_base_dates"],
            {
                "month": "2025-05-09",
                "three_months": "2025-03-12",
                "year": "2024-06-10",
            },
        )

        self.assertEqual(
            result["as_of_date"],
            "2025-06-10",
        )

        self.assertEqual(
            result["price_date"],
            "2025-06-10",
        )

    def test_future_price_not_used(self):
        result = self.get_mocked_summary()

        self.assertEqual(
            result["current_price"],
            120000,
        )

        self.assertEqual(
            result["price_date"],
            "2025-06-10",
        )

    def test_insufficient_history_rejected(self):
        frame = make_price_frame().iloc[3:4]

        with self.assertRaises(ValueError):
            self.get_mocked_summary(frame)

    def test_non_finite_return_rejected(self):
        frame = make_price_frame()

        frame["종가"] = frame["종가"].astype(float)

        frame.loc[
            pd.Timestamp("2024-06-10"),
            "종가",
        ] = 1e-308

        frame.loc[
            pd.Timestamp("2025-06-10"),
            "종가",
        ] = 1e308

        with self.assertRaises(ValueError):
            self.get_mocked_summary(frame)

    def test_partial_collection_failure(self):
        watchlist = {
            "005930": "삼성전자",
            "035420": "NAVER",
        }

        valid_summary = {
            "ticker": "005930",
            "name": "삼성전자",
        }

        with patch.object(
            collector,
            "build_dynamic_watchlist",
            return_value=watchlist,
        ), patch.object(
            collector,
            "get_stock_summary",
            side_effect=[
                valid_summary,
                RuntimeError("Collection failed"),
            ],
        ) as mocked_summary:
            result = collector.get_watchlist_summaries(
                as_of_date=AS_OF_DATE,
            )

        self.assertEqual(result, [valid_summary])
        self.assertEqual(mocked_summary.call_count, 2)

    def test_all_collection_failures(self):
        watchlist = {
            "005930": "삼성전자",
            "035420": "NAVER",
        }

        with patch.object(
            collector,
            "build_dynamic_watchlist",
            return_value=watchlist,
        ), patch.object(
            collector,
            "get_stock_summary",
            side_effect=RuntimeError(
                "Collection failed"
            ),
        ) as mocked_summary:
            with self.assertRaises(RuntimeError):
                collector.get_watchlist_summaries(
                    as_of_date=AS_OF_DATE,
                )

        self.assertEqual(mocked_summary.call_count, 2)

    def test_as_of_date_propagation(self):
        with patch.object(
            collector,
            "build_dynamic_watchlist",
            return_value={
                "005930": "삼성전자",
            },
        ), patch.object(
            collector,
            "get_stock_summary",
            return_value={
                "ticker": "005930",
            },
        ) as mocked_summary:
            collector.get_watchlist_summaries(
                as_of_date="2025-06-10",
            )

        mocked_summary.assert_called_once_with(
            ticker="005930",
            as_of_date=AS_OF_DATE,
        )

    def test_watchlist_limit_and_order(self):
        result = collector.build_dynamic_watchlist(
            max_count=2,
        )

        expected = dict(
            list(
                collector.BASE_WATCHLIST.items()
            )[:2]
        )

        self.assertEqual(result, expected)
        self.assertEqual(len(result), 2)

    def test_invalid_watchlist_limit(self):
        for value in [0, -1]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    collector.build_dynamic_watchlist(
                        max_count=value,
                    )


if __name__ == "__main__":
    unittest.main()
