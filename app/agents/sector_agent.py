import logging
import re
from collections import Counter
from copy import deepcopy

from app.utils.market_collection import validate_market_collection

from app.utils.momentum import (
    TREND_ORDER,
    analyze_momentum,
    calculate_momentum_score,
    classify_stock_trend,
    is_valid_number,
)


logger = logging.getLogger(__name__)

TICKER_PATTERN = re.compile(r"[0-9]{6}")
_NO_COLLECTION = object()

TITLE_MAP = {
    "강세": "강세 흐름",
    "긍정 관찰": "긍정 관찰",
    "중립": "중립 흐름",
    "주의 관찰": "주의 관찰",
    "약세": "약세 흐름",
}

NO_DATA_NOTICE = (
    "[Sector Agent 데이터 부족] "
    "분석할 시장 데이터가 없습니다."
)

ERROR_NOTICE = (
    "[Sector Agent 분석 실패] "
    "유효한 시장 데이터를 분석하지 못했습니다."
)

PARTIAL_NOTICE = (
    "[Sector Agent 부분 분석] "
    "일부 종목 데이터의 검증에 실패했습니다."
)


def is_valid_ticker(value) -> bool:
    return (
        isinstance(value, str)
        and TICKER_PATTERN.fullmatch(value) is not None
    )


def validate_stock(stock: dict) -> dict:
    if not isinstance(stock, dict):
        raise ValueError(
            "종목 데이터는 dict 형식이어야 합니다."
        )

    ticker = stock.get("ticker")
    name = stock.get("name")
    current_price = stock.get("current_price")

    if not is_valid_ticker(ticker):
        raise ValueError(
            "티커는 6자리 숫자 문자열이어야 합니다."
        )

    if (
        not isinstance(name, str)
        or not name.strip()
        or any(char in name for char in "\r\n")
    ):
        raise ValueError(
            "유효한 종목명이 필요합니다."
        )

    if (
        not is_valid_number(current_price)
        or current_price <= 0
    ):
        raise ValueError(
            "현재 주가는 0보다 큰 유한 숫자여야 합니다."
        )

    momentum = analyze_momentum(stock)

    return {
        "ticker": ticker,
        "name": name.strip(),
        "current_price": current_price,
        **momentum,
    }


def get_duplicate_tickers(
    market_data: list[dict],
) -> set[str]:
    counts = Counter(
        stock["ticker"]
        for stock in market_data
        if isinstance(stock, dict)
        and is_valid_ticker(stock.get("ticker"))
    )

    return {
        ticker
        for ticker, count in counts.items()
        if count > 1
    }


def build_sector_json(
    market_data: list[dict],
) -> dict:
    if not isinstance(market_data, list):
        raise TypeError(
            "시장 데이터는 list 형식이어야 합니다."
        )

    grouped = {
        trend: []
        for trend in TREND_ORDER
    }

    rejected = []
    duplicate_tickers = get_duplicate_tickers(
        market_data
    )

    for index, stock in enumerate(market_data):
        ticker = (
            stock.get("ticker")
            if isinstance(stock, dict)
            else None
        )

        safe_ticker = (
            ticker
            if is_valid_ticker(ticker)
            else ""
        )

        try:
            if safe_ticker in duplicate_tickers:
                raise ValueError(
                    "중복 티커 데이터입니다."
                )

            validated = validate_stock(stock)

            trend = validated.pop("trend")

            grouped[trend].append(validated)

        except (ValueError, TypeError) as error:
            rejected.append({
                "index": index,
                "ticker": safe_ticker,
                "reason": str(error),
            })

    distribution = {
        trend: len(grouped[trend])
        for trend in TREND_ORDER
    }

    valid_count = sum(distribution.values())

    return {
        "groups": grouped,
        "distribution": distribution,
        "validation": {
            "input_count": len(market_data),
            "valid_count": valid_count,
            "rejected_count": len(rejected),
            "rejected": rejected,
        },
    }


def format_sector_report(
    sector_data: dict,
) -> str:
    groups = sector_data["groups"]
    distribution = sector_data["distribution"]
    validation = sector_data["validation"]

    input_count = validation["input_count"]
    valid_count = validation["valid_count"]
    rejected_count = validation["rejected_count"]

    if input_count == 0:
        return NO_DATA_NOTICE

    if valid_count == 0:
        return (
            f"{ERROR_NOTICE}\n"
            f"입력 {input_count}개 / "
            f"검증 실패 {rejected_count}개"
        )

    lines = [
        "[Sector Agent 시장 데이터 분석]",
        "",
    ]

    if rejected_count:
        lines.extend([
            PARTIAL_NOTICE,
            f"입력 {input_count}개 / "
            f"분석 성공 {valid_count}개 / "
            f"검증 실패 {rejected_count}개",
            "",
        ])

    for trend in TREND_ORDER:
        lines.append(TITLE_MAP[trend])

        stocks = groups[trend]

        if not stocks:
            lines.append(
                "- 확인된 종목은 없습니다."
            )
        else:
            for stock in stocks:
                lines.append(
                    f"- {stock['name']}({stock['ticker']}): "
                    f"모멘텀 점수 {stock['momentum_score']}, "
                    f"1개월 {stock['month_return']}%, "
                    f"3개월 {stock['three_month_return']}%, "
                    f"1년 {stock['year_return']}%"
                )

        lines.append("")

    lines.append("종합")

    lines.append(
        f"시장 데이터에서는 강세 {distribution['강세']}개, "
        f"긍정 관찰 {distribution['긍정 관찰']}개, "
        f"중립 {distribution['중립']}개, "
        f"주의 관찰 {distribution['주의 관찰']}개, "
        f"약세 {distribution['약세']}개 종목이 확인되었습니다."
    )

    return "\n".join(lines).strip()


def analyze_sector_with_status(
    market_data: list[dict],
    *,
    collection=_NO_COLLECTION,
) -> dict:
    try:
        if collection is not _NO_COLLECTION:
            collection_state = validate_market_collection(market_data, collection)
        else:
            collection_state = None
        sector_data = build_sector_json(
            market_data
        )

        analysis = format_sector_report(
            sector_data
        )

        validation = sector_data["validation"]

        input_count = validation["input_count"]
        valid_count = validation["valid_count"]
        rejected_count = validation["rejected_count"]

        if input_count == 0:
            status = "no_data"
            error = "분석할 시장 데이터가 없습니다."

        elif valid_count == 0:
            status = "error"
            error = (
                f"입력 종목 {input_count}개가 "
                "모두 데이터 검증에 실패했습니다."
            )

        elif rejected_count > 0:
            status = "partial"
            error = (
                f"종목 {rejected_count}개가 "
                "데이터 검증에 실패했습니다."
            )

        else:
            status = "success"
            error = ""

        if collection_state is not None:
            sector_data["collection"] = deepcopy(collection)
            if collection_state != "success":
                if collection_state == "error" or status == "error":
                    status = "error"
                elif collection_state == "no_data":
                    status = "no_data"
                else:
                    status = "partial"
                collection_notice = collection["error"]
                error = collection_notice + (f" / {error}" if error else "")
                failed = ", ".join(item["ticker"] for item in collection["failures"])
                analysis = f"[Sector Agent 수집 상태: {status}] {collection_notice}"
                if failed:
                    analysis += f"\n수집·검증 실패 종목: {failed}"
                if valid_count:
                    analysis += "\n" + format_sector_report(sector_data)
                elif status == "error":
                    analysis += "\n" + ERROR_NOTICE
                else:
                    analysis += "\n" + NO_DATA_NOTICE
        if rejected_count:
            logger.warning(
                "Sector validation: input=%d valid=%d rejected=%d",
                input_count,
                valid_count,
                rejected_count,
            )

        return {
            "analysis": analysis,
            "sector_data": sector_data,
            "status": status,
            "error": error,
        }

    except Exception as error:
        logger.exception(
            "Sector Agent 분석 실패"
        )

        return {
            "analysis": ERROR_NOTICE,
            "sector_data": None,
            "status": "error",
            "error": (
                f"{type(error).__name__}: {error}"
            ),
        }


def analyze_sector(
    market_data: list[dict],
) -> str:
    return analyze_sector_with_status(
        market_data
    )["analysis"]


if __name__ == "__main__":
    from app.collectors.market_collector import (
        get_watchlist_summaries,
    )

    market_data = get_watchlist_summaries()

    result = analyze_sector_with_status(
        market_data
    )

    print("=" * 60)
    print("Sector Agent 결과")
    print("=" * 60)

    print(f"Status: {result['status']}")
    print(f"Error: {result['error'] or 'None'}")
    print()
    print(result["analysis"])
