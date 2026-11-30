
import unittest

from app.utils.momentum import (
    analyze_momentum,
    calculate_momentum_score,
    classify_stock_trend,
    validate_returns,
)


def make_stock(
    month=10.0,
    three_month=20.0,
    year=50.0,
):
    return {
        "month_return": month,
        "three_month_return": three_month,
        "year_return": year,
    }


class MomentumTests(unittest.TestCase):

    def test_positive_momentum_score(self):
        stock = make_stock(10, 20, 50)

        self.assertEqual(
            calculate_momentum_score(stock),
            21.0,
        )

    def test_negative_momentum_score(self):
        stock = make_stock(-10, -20, -30)

        self.assertEqual(
            calculate_momentum_score(stock),
            -17.0,
        )

    def test_zero_momentum_score(self):
        stock = make_stock(0, 0, 0)

        self.assertEqual(
            calculate_momentum_score(stock),
            0.0,
        )

    def test_strong_trend(self):
        stock = make_stock(40, 40, 40)

        self.assertEqual(
            classify_stock_trend(stock),
            "강세",
        )

    def test_positive_trend(self):
        stock = make_stock(10, 20, 50)

        self.assertEqual(
            classify_stock_trend(stock),
            "긍정 관찰",
        )

    def test_neutral_trend(self):
        stock = make_stock(5, 5, 5)

        self.assertEqual(
            classify_stock_trend(stock),
            "중립",
        )

    def test_caution_trend(self):
        stock = make_stock(-15, 0, 0)

        self.assertEqual(
            classify_stock_trend(stock),
            "주의 관찰",
        )

    def test_weak_trend(self):
        stock = make_stock(-30, -30, -30)

        self.assertEqual(
            classify_stock_trend(stock),
            "약세",
        )

    def test_strong_threshold(self):
        stock = make_stock(30, 30, 30)

        self.assertEqual(
            calculate_momentum_score(stock),
            30.0,
        )

        self.assertEqual(
            classify_stock_trend(stock),
            "강세",
        )

    def test_positive_threshold(self):
        stock = make_stock(10, 10, 10)

        self.assertEqual(
            calculate_momentum_score(stock),
            10.0,
        )

        self.assertEqual(
            classify_stock_trend(stock),
            "긍정 관찰",
        )

    def test_weak_threshold(self):
        stock = make_stock(-20, -20, -20)

        self.assertEqual(
            calculate_momentum_score(stock),
            -20.0,
        )

        self.assertEqual(
            classify_stock_trend(stock),
            "약세",
        )

    def test_caution_threshold(self):
        stock = make_stock(-10, 0, 0)

        self.assertEqual(
            classify_stock_trend(stock),
            "주의 관찰",
        )

    def test_monthly_risk_overrides_strong_score(self):
        stock = make_stock(-20, -15, 300)

        self.assertEqual(
            calculate_momentum_score(stock),
            45.5,
        )

        self.assertEqual(
            classify_stock_trend(stock),
            "주의 관찰",
        )

    def test_three_month_risk_overrides_positive_score(self):
        stock = make_stock(20, -10, 100)

        self.assertEqual(
            calculate_momentum_score(stock),
            27.0,
        )

        self.assertEqual(
            classify_stock_trend(stock),
            "주의 관찰",
        )

    def test_weak_trend_overrides_caution(self):
        stock = make_stock(-30, -30, -30)

        self.assertEqual(
            classify_stock_trend(stock),
            "약세",
        )

    def test_none_return_rejected(self):
        with self.assertRaises(ValueError):
            analyze_momentum(
                make_stock(month=None)
            )

    def test_string_return_rejected(self):
        with self.assertRaises(ValueError):
            analyze_momentum(
                make_stock(month="10.0")
            )

    def test_true_return_rejected(self):
        with self.assertRaises(ValueError):
            analyze_momentum(
                make_stock(month=True)
            )

    def test_false_return_rejected(self):
        with self.assertRaises(ValueError):
            analyze_momentum(
                make_stock(month=False)
            )

    def test_nan_return_rejected(self):
        with self.assertRaises(ValueError):
            analyze_momentum(
                make_stock(month=float("nan"))
            )

    def test_positive_infinity_rejected(self):
        with self.assertRaises(ValueError):
            analyze_momentum(
                make_stock(month=float("inf"))
            )

    def test_negative_infinity_rejected(self):
        with self.assertRaises(ValueError):
            analyze_momentum(
                make_stock(month=float("-inf"))
            )

    def test_return_below_negative_100_rejected(self):
        with self.assertRaises(ValueError):
            analyze_momentum(
                make_stock(month=-100.01)
            )

    def test_missing_required_field(self):
        stock = make_stock()

        del stock["year_return"]

        with self.assertRaises(ValueError):
            validate_returns(stock)

    def test_invalid_input_type(self):
        with self.assertRaises(TypeError):
            validate_returns(None)

    def test_analysis_consistency(self):
        stock = make_stock(10, 20, 50)

        result = analyze_momentum(stock)

        self.assertEqual(
            result,
            {
                "month_return": 10.0,
                "three_month_return": 20.0,
                "year_return": 50.0,
                "momentum_score": 21.0,
                "trend": "긍정 관찰",
            },
        )

        self.assertEqual(
            result["momentum_score"],
            calculate_momentum_score(stock),
        )

        self.assertEqual(
            result["trend"],
            classify_stock_trend(stock),
        )


if __name__ == "__main__":
    unittest.main()
