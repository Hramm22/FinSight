from app.utils.momentum import is_valid_number


NEWS_WEIGHT = 30.0
CHANGE_RATE_WEIGHT = 0.5


def validate_news_count(news_count: int) -> int:
    if (
        isinstance(news_count, bool)
        or not isinstance(news_count, int)
        or news_count < 0
    ):
        raise ValueError(
            "뉴스 언급 횟수는 0 이상의 정수여야 합니다."
        )

    return news_count


def validate_change_rate(
    change_rate: float | None,
) -> float | None:
    if change_rate is None:
        return None

    if not is_valid_number(change_rate):
        raise ValueError(
            "등락률은 유한한 숫자여야 합니다."
        )

    if change_rate < -100:
        raise ValueError(
            "등락률은 -100% 미만일 수 없습니다."
        )

    return float(change_rate)


def calculate_interest_score(
    news_count: int,
    change_rate: float | None,
) -> float:
    validated_count = validate_news_count(
        news_count
    )

    validated_rate = validate_change_rate(
        change_rate
    )

    try:
        news_score = (
            validated_count * NEWS_WEIGHT
        )

        rate_score = (
            max(validated_rate, 0.0)
            * CHANGE_RATE_WEIGHT
            if validated_rate is not None
            else 0.0
        )

        score = news_score + rate_score

    except OverflowError as error:
        raise ValueError(
            "관심도 점수 계산 범위를 초과했습니다."
        ) from error

    if not is_valid_number(score):
        raise ValueError(
            "관심도 점수가 유효하지 않습니다."
        )

    return round(score, 2)


def analyze_interest_score(
    news_count: int,
    change_rate: float | None,
) -> dict:
    validated_count = validate_news_count(
        news_count
    )

    validated_rate = validate_change_rate(
        change_rate
    )

    score = calculate_interest_score(
        validated_count,
        validated_rate,
    )

    return {
        "news_count": validated_count,
        "change_rate": validated_rate,
        "interest_score": score,
        "score_basis": (
            "news_and_market"
            if validated_rate is not None
            else "news_only"
        ),
    }