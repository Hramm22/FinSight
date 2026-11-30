
import math
from typing import Any


RETURN_FIELDS = (
    "month_return",
    "three_month_return",
    "year_return",
)

MOMENTUM_WEIGHTS = (0.5, 0.3, 0.2)

TREND_ORDER = (
    "강세",
    "긍정 관찰",
    "중립",
    "주의 관찰",
    "약세",
)

STRONG_THRESHOLD = 30.0
POSITIVE_THRESHOLD = 10.0
WEAK_THRESHOLD = -20.0
CAUTION_RETURN_THRESHOLD = -10.0
MIN_RETURN = -100.0


def is_valid_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False

    if not isinstance(value, (int, float)):
        return False

    try:
        return math.isfinite(value)

    except (TypeError, ValueError, OverflowError):
        return False


def validate_return(
    value: Any,
    field_name: str,
) -> float:
    if not is_valid_number(value):
        raise ValueError(
            f"{field_name}: 유효한 숫자가 아닙니다."
        )

    if value < MIN_RETURN:
        raise ValueError(
            f"{field_name}: 수익률은 "
            f"{MIN_RETURN}% 미만일 수 없습니다."
        )

    return float(value)


def validate_returns(
    stock: dict,
) -> tuple[float, float, float]:
    if not isinstance(stock, dict):
        raise TypeError(
            "종목 데이터는 dict 형식이어야 합니다."
        )

    values = []

    for field in RETURN_FIELDS:
        if field not in stock:
            raise ValueError(
                f"필수 수익률 필드 누락: {field}"
            )

        values.append(
            validate_return(
                stock[field],
                field,
            )
        )

    return values[0], values[1], values[2]


def _calculate_score(
    returns: tuple[float, float, float],
) -> float:
    score = sum(
        value * weight
        for value, weight in zip(
            returns,
            MOMENTUM_WEIGHTS,
        )
    )

    if not is_valid_number(score):
        raise ValueError(
            "모멘텀 점수가 유효하지 않습니다."
        )

    return round(score, 2)


def _classify_trend(
    score: float,
    month_return: float,
    three_month_return: float,
) -> str:
    if score <= WEAK_THRESHOLD:
        return "약세"

    if (
        month_return <= CAUTION_RETURN_THRESHOLD
        or three_month_return <= CAUTION_RETURN_THRESHOLD
    ):
        return "주의 관찰"

    if (
        score >= STRONG_THRESHOLD
        and month_return >= 0
    ):
        return "강세"

    if score >= POSITIVE_THRESHOLD:
        return "긍정 관찰"

    return "중립"


def calculate_momentum_score(
    stock: dict,
) -> float:
    returns = validate_returns(stock)

    return _calculate_score(returns)


def classify_stock_trend(
    stock: dict,
) -> str:
    returns = validate_returns(stock)
    score = _calculate_score(returns)

    return _classify_trend(
        score=score,
        month_return=returns[0],
        three_month_return=returns[1],
    )


def analyze_momentum(
    stock: dict,
) -> dict:
    returns = validate_returns(stock)

    month_return = returns[0]
    three_month_return = returns[1]
    year_return = returns[2]

    score = _calculate_score(returns)

    trend = _classify_trend(
        score=score,
        month_return=month_return,
        three_month_return=three_month_return,
    )

    return {
        "month_return": month_return,
        "three_month_return": three_month_return,
        "year_return": year_return,
        "momentum_score": score,
        "trend": trend,
    }
