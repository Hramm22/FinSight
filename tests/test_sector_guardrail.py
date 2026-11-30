
import json
import unittest

from copy import deepcopy
from unittest.mock import patch

from app.agents.sector_agent import (
    NO_DATA_NOTICE,
    ERROR_NOTICE,
    PARTIAL_NOTICE,
    analyze_sector,
    analyze_sector_with_status,
)


def make_stock(
    ticker="005930",
    name="삼성전자",
    month=10.0,
    three_month=20.0,
    year=50.0,
    price=100000,
):
    return {
        "ticker": ticker,
        "name": name,
        "current_price": price,
        "month_return": month,
        "three_month_return": three_month,
        "year_return": year,
    }


class SectorGuardrailTests(unittest.TestCase):

    def assert_validation(
        self,
        result,
        status,
        input_count,
        valid_count,
        rejected_count,
    ):
        self.assertEqual(result["status"], status)

        data = result["sector_data"]
        self.assertIsInstance(data, dict)

        validation = data["validation"]

        self.assertEqual(
            validation["input_count"],
            input_count,
        )

        self.assertEqual(
            validation["valid_count"],
            valid_count,
        )

        self.assertEqual(
            validation["rejected_count"],
            rejected_count,
        )

        self.assertEqual(
            valid_count + rejected_count,
            input_count,
        )

        self.assertEqual(
            len(validation["rejected"]),
            rejected_count,
        )

        self.assertEqual(
            sum(data["distribution"].values()),
            valid_count,
        )

        for trend, entries in data["groups"].items():
            self.assertEqual(
                data["distribution"][trend],
                len(entries),
            )

        if status == "success":
            self.assertEqual(result["error"], "")
        else:
            self.assertTrue(result["error"])

        json.dumps(
            data,
            ensure_ascii=False,
            allow_nan=False,
        )

    def assert_rejected(self, stock):
        result = analyze_sector_with_status([stock])

        self.assert_validation(
            result,
            status="error",
            input_count=1,
            valid_count=0,
            rejected_count=1,
        )

        self.assertIn(
            ERROR_NOTICE,
            result["analysis"],
        )

        self.assertIn(
            "검증 실패 1개",
            result["analysis"],
        )

        self.assertTrue(
            result["sector_data"]["validation"]
            ["rejected"][0]["reason"]
        )

    def test_normal_market_data(self):
        market_data = [
            make_stock(
                month=20,
                three_month=40,
                year=80,
            ),
            make_stock(
                ticker="035420",
                name="NAVER",
                month=-20,
                three_month=-30,
                year=-40,
            ),
        ]

        result = analyze_sector_with_status(market_data)

        self.assert_validation(
            result,
            status="success",
            input_count=2,
            valid_count=2,
            rejected_count=0,
        )

        groups = result["sector_data"]["groups"]

        self.assertEqual(
            groups["강세"][0]["ticker"],
            "005930",
        )

        self.assertEqual(
            groups["강세"][0]["momentum_score"],
            38.0,
        )

        self.assertEqual(
            groups["약세"][0]["ticker"],
            "035420",
        )

        self.assertEqual(
            groups["약세"][0]["momentum_score"],
            -27.0,
        )

    def test_short_term_risk_priority(self):
        result = analyze_sector_with_status([
            make_stock(
                month=-20,
                three_month=-15,
                year=300,
            )
        ])

        self.assert_validation(
            result,
            status="success",
            input_count=1,
            valid_count=1,
            rejected_count=0,
        )

        groups = result["sector_data"]["groups"]

        self.assertEqual(
            groups["주의 관찰"][0]["momentum_score"],
            45.5,
        )

        self.assertEqual(groups["강세"], [])
        self.assertEqual(groups["긍정 관찰"], [])

    def test_empty_market_data(self):
        result = analyze_sector_with_status([])

        self.assert_validation(
            result,
            status="no_data",
            input_count=0,
            valid_count=0,
            rejected_count=0,
        )

        self.assertEqual(
            result["analysis"],
            NO_DATA_NOTICE,
        )

    def test_invalid_top_level_input(self):
        result = analyze_sector_with_status(None)

        self.assertEqual(result["status"], "error")
        self.assertIsNone(result["sector_data"])
        self.assertTrue(result["error"])

        self.assertEqual(
            result["analysis"],
            ERROR_NOTICE,
        )

    def test_missing_return_field(self):
        stock = make_stock()
        del stock["year_return"]

        self.assert_rejected(stock)

    def test_none_return(self):
        self.assert_rejected(
            make_stock(month=None)
        )

    def test_string_return(self):
        self.assert_rejected(
            make_stock(month="10.0")
        )

    def test_nan_return(self):
        self.assert_rejected(
            make_stock(month=float("nan"))
        )

    def test_infinite_return(self):
        self.assert_rejected(
            make_stock(month=float("inf"))
        )

    def test_boolean_return(self):
        self.assert_rejected(
            make_stock(month=True)
        )

    def test_invalid_ticker(self):
        self.assert_rejected(
            make_stock(ticker="INVALID")
        )

    def test_invalid_name(self):
        self.assert_rejected(
            make_stock(name=" ")
        )

    def test_invalid_price(self):
        self.assert_rejected(
            make_stock(price=-100)
        )

    def test_duplicate_tickers_rejected(self):
        result = analyze_sector_with_status([
            make_stock(),
            make_stock(),
        ])

        self.assert_validation(
            result,
            status="error",
            input_count=2,
            valid_count=0,
            rejected_count=2,
        )

        rejected = (
            result["sector_data"]["validation"]["rejected"]
        )

        for item in rejected:
            self.assertEqual(item["ticker"], "005930")
            self.assertIn("중복", item["reason"])

    def test_duplicate_isolation(self):
        result = analyze_sector_with_status([
            make_stock(),
            make_stock(),
            make_stock(
                ticker="035420",
                name="NAVER",
            ),
        ])

        self.assert_validation(
            result,
            status="partial",
            input_count=3,
            valid_count=1,
            rejected_count=2,
        )

        self.assertIn(
            PARTIAL_NOTICE,
            result["analysis"],
        )

        self.assertIn(
            "NAVER",
            result["analysis"],
        )

        self.assertNotIn(
            "삼성전자",
            result["analysis"],
        )

    def test_partial_invalid_market_data(self):
        result = analyze_sector_with_status([
            make_stock(),
            make_stock(
                ticker="035420",
                name="NAVER",
                month=None,
            ),
        ])

        self.assert_validation(
            result,
            status="partial",
            input_count=2,
            valid_count=1,
            rejected_count=1,
        )

        self.assertIn(
            PARTIAL_NOTICE,
            result["analysis"],
        )

        self.assertIn(
            "입력 2개 / 분석 성공 1개 / 검증 실패 1개",
            result["analysis"],
        )

        self.assertIn(
            "삼성전자",
            result["analysis"],
        )

        self.assertNotIn(
            "NAVER",
            result["analysis"],
        )

    def test_json_and_distribution_consistency(self):
        market_data = [
            make_stock(),
            make_stock(
                ticker="035420",
                name="NAVER",
                month=-30,
                three_month=-30,
                year=-30,
            ),
            make_stock(
                ticker="000660",
                name="SK하이닉스",
                price=0,
            ),
        ]

        original = deepcopy(market_data)

        result = analyze_sector_with_status(market_data)

        self.assert_validation(
            result,
            status="partial",
            input_count=3,
            valid_count=2,
            rejected_count=1,
        )

        data = result["sector_data"]

        encoded = json.dumps(
            data,
            ensure_ascii=False,
            allow_nan=False,
        )

        decoded = json.loads(encoded)

        self.assertEqual(decoded, data)

        self.assertEqual(
            data["distribution"],
            {
                "강세": 0,
                "긍정 관찰": 1,
                "중립": 0,
                "주의 관찰": 0,
                "약세": 1,
            },
        )

        self.assertEqual(market_data, original)

    def test_no_network_dependency(self):
        with patch(
            "socket.socket.connect",
            side_effect=AssertionError(
                "Sector Agent must not access network"
            ),
        ) as mocked_connect:
            result = analyze_sector_with_status([
                make_stock()
            ])

        self.assertEqual(result["status"], "success")

        mocked_connect.assert_not_called()

    def test_legacy_interface_compatibility(self):
        market_data = [make_stock()]

        analysis = analyze_sector(market_data)
        result = analyze_sector_with_status(market_data)

        self.assertIsInstance(analysis, str)

        self.assertEqual(
            analysis,
            result["analysis"],
        )


if __name__ == "__main__":
    unittest.main()
