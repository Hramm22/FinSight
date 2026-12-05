import re
from datetime import date
from decimal import Decimal

from app.utils.interest_score import validate_change_rate

PRICE_SOURCES = ("pykrx_daily", "npay_daily")
DIRECTIONS = {
    "1": "UPPER_LIMIT", "2": "RISING", "3": "STEADY",
    "4": "LOWER_LIMIT", "5": "FALLING",
}
QUOTE_FIELDS = ("reference_price", "change_amount", "price_direction")


def parse_signed_integer(value: str) -> int:
    if not isinstance(value, str):
        raise ValueError("가격 또는 변동액은 문자열이어야 합니다.")
    value = value.strip().replace("−", "-")
    if not re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", value):
        raise ValueError("가격 또는 변동액 형식 오류")
    return int(value.replace(",", ""))


def parse_trade_date(value: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("거래일 형식 오류")
    return date.fromisoformat(value)


def validate_npay_quote(price: int, rate: float, reference: int,
                        amount: int, direction: str) -> dict:
    if any(type(value) is not int for value in (price, reference, amount)):
        raise ValueError("가격 및 변동액은 정수여야 합니다.")
    if price <= 0 or reference <= 0 or price - reference != amount:
        raise ValueError("종가, 기준값 또는 변동액 불일치")
    rate = validate_change_rate(rate)
    if rate is None:
        raise ValueError("등락률 누락")
    if not isinstance(direction, str):
        raise ValueError("등락 방향 형식 오류")
    allowed = (("UPPER_LIMIT", "RISING") if amount > 0 else
               ("LOWER_LIMIT", "FALLING") if amount < 0 else ("STEADY",))
    if direction not in allowed:
        raise ValueError("변동액과 등락 방향 불일치")
    supplied = Decimal(str(rate))
    # Multiplication avoids rounding the computed ratio before comparison.
    if abs(supplied * reference - Decimal(amount) * 100) > Decimal("0.005") * reference:
        raise ValueError("제공 등락률과 계산 등락률 불일치")
    if (amount > 0 and rate < 0) or (amount < 0 and rate > 0) or (amount == 0 and rate != 0):
        raise ValueError("등락률 부호 불일치")
    return {"reference_price": reference, "change_amount": amount,
            "price_direction": direction}
