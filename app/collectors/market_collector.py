from datetime import date, datetime, timedelta

from pykrx import stock

from app.utils.market_collection import (
    collection_error, collection_status, valid_name, valid_ticker,
    validate_market_collection, validate_market_row,
)

from app.utils.momentum import (
    is_valid_number,
    validate_return,
)


BASE_WATCHLIST = {
    "005930": "삼성전자",
    "000660": "SK하이닉스",
    "035420": "NAVER",
    "005380": "현대차",
    "035720": "카카오",
}

STOCK_NAME_TO_TICKER = {
    "삼성전자": "005930", "SK하이닉스": "000660", "NAVER": "035420",
    "네이버": "035420", "현대차": "005380", "현대자동차": "005380",
    "기아": "000270", "카카오": "035720", "카카오페이": "377300",
    "삼성물산": "028260", "삼성전기": "009150", "LG전자": "066570",
    "LG유플러스": "032640", "LGU+": "032640", "LG에너지솔루션": "373220",
    "삼성SDI": "006400", "삼성바이오로직스": "207940", "셀트리온": "068270",
    "두산에너빌리티": "034020", "한화에어로스페이스": "012450",
    "한화에어로": "012450", "한국항공우주": "047810",
    "HD현대중공업": "329180", "현대중공업": "329180",
    "POSCO홀딩스": "005490", "포스코홀딩스": "005490",
    "포스코": "005490", "대우건설": "047040", "HMM": "011200",
}


def parse_as_of_date(
    as_of_date: str | date | None,
) -> date:
    if as_of_date is None:
        return date.today()

    if isinstance(as_of_date, datetime):
        raise TypeError(
            "as_of_date에는 날짜만 입력하세요. 예: '2025-06-10'"
        )

    if isinstance(as_of_date, date):
        parsed = as_of_date

    elif isinstance(as_of_date, str):
        try:
            parsed = date.fromisoformat(as_of_date)

        except ValueError as error:
            raise ValueError(
                "as_of_date 형식은 YYYY-MM-DD여야 합니다."
            ) from error

    else:
        raise TypeError(
            "as_of_date는 YYYY-MM-DD 문자열 또는 date 객체여야 합니다."
        )

    if parsed > date.today():
        raise ValueError(
            "미래 날짜는 분석 기준일로 사용할 수 없습니다."
        )

    return parsed


def extract_tickers_from_news(
    news_data: list[dict],
) -> dict[str, str]:
    extracted = {}

    for news in news_data:
        title = news.get("title", "")

        for stock_name, ticker in STOCK_NAME_TO_TICKER.items():
            if stock_name in title:
                extracted[ticker] = (
                    stock.get_market_ticker_name(ticker)
                    or stock_name
                )

    return extracted


def build_dynamic_watchlist(
    news_data: list[dict] | None = None,
    extra_tickers: dict[str, str] | None = None,
    max_count: int = 10,
) -> dict[str, str]:
    if max_count < 1:
        raise ValueError(
            "max_count는 1 이상이어야 합니다."
        )

    watchlist = BASE_WATCHLIST.copy()

    if news_data:
        watchlist.update(
            extract_tickers_from_news(news_data)
        )

    if extra_tickers:
        watchlist.update(extra_tickers)

    return dict(
        list(watchlist.items())[:max_count]
    )


def _get_close_on_or_before(
    frame,
    cutoff: date,
) -> tuple[date, float]:
    eligible = frame.loc[
        frame.index.date <= cutoff
    ]

    if eligible.empty:
        raise ValueError(
            f"{cutoff} 이전 거래 데이터가 없습니다."
        )

    row_date = eligible.index[-1].date()
    raw_close = eligible["종가"].iloc[-1]

    if hasattr(raw_close, "item"):
        raw_close = raw_close.item()

    if (
        not is_valid_number(raw_close)
        or raw_close <= 0
    ):
        raise ValueError(
            f"{row_date} 종가가 올바르지 않습니다: "
            f"{raw_close!r}"
        )

    return row_date, float(raw_close)


def get_stock_summary(
    ticker: str,
    as_of_date: str | date | None = None,
) -> dict:
    requested_date = parse_as_of_date(as_of_date)

    start_date = (
        requested_date - timedelta(days=380)
    )

    frame = stock.get_market_ohlcv_by_date(
        start_date.strftime("%Y%m%d"),
        requested_date.strftime("%Y%m%d"),
        ticker,
    )

    if frame.empty:
        raise ValueError(
            f"{ticker}: 기준일 이전 주가 데이터를 찾지 못했습니다."
        )

    frame = frame.sort_index()
    eligible = frame.loc[frame.index.date <= requested_date]
    if eligible.index.normalize().has_duplicates:
        raise ValueError(f"{ticker}: 중복 거래일 데이터")

    actual_date, current_price = (
        _get_close_on_or_before(
            frame,
            requested_date,
        )
    )

    def calculate_return(
        days: int,
        field_name: str,
    ) -> tuple[float, str]:
        target_date = (
            actual_date - timedelta(days=days)
        )

        historical_date, historical_price = (
            _get_close_on_or_before(
                frame,
                target_date,
            )
        )

        percent = (
            current_price / historical_price - 1
        ) * 100

        validated_percent = validate_return(
            percent,
            field_name,
        )

        return (
            round(validated_percent, 2),
            historical_date.isoformat(),
        )

    month_return, month_base_date = calculate_return(
        30,
        "month_return",
    )

    three_month_return, three_month_base_date = (
        calculate_return(
            90,
            "three_month_return",
        )
    )

    year_return, year_base_date = calculate_return(
        365,
        "year_return",
    )

    integer_price = int(current_price)

    if integer_price <= 0:
        raise ValueError(
            f"{ticker}: 정수 변환 후 현재 주가가 올바르지 않습니다."
        )

    return {
        "ticker": ticker,
        "name": (
            stock.get_market_ticker_name(ticker)
            or ticker
        ),
        "current_price": integer_price,
        "month_return": month_return,
        "three_month_return": three_month_return,
        "year_return": year_return,
        "as_of_date": requested_date.isoformat(),
        "price_date": actual_date.isoformat(),
        "return_base_dates": {
            "month": month_base_date,
            "three_months": three_month_base_date,
            "year": year_base_date,
        },
    }


def _collect_raw_summaries(watchlist, requested_date):
    summaries = []
    failures = []
    for ticker, name in watchlist.items():
        try:
            summary = get_stock_summary(ticker=ticker, as_of_date=requested_date)
            summaries.append((ticker, summary))
        except Exception as error:
            failures.append({"ticker": ticker, "name": name,
                             "code": "collection_error", "reason": type(error).__name__})
            print(f"[WARNING] {name}({ticker}) 시장 데이터 조회 실패: {error}")
    return summaries, failures


def collect_market_summaries(
    news_data: list[dict] | None = None,
    extra_tickers: dict[str, str] | None = None,
    max_count: int = 10,
    as_of_date: str | date | None = None,
) -> dict:
    requested_date = parse_as_of_date(as_of_date)
    watchlist = build_dynamic_watchlist(news_data=news_data, extra_tickers=extra_tickers, max_count=max_count)
    if not isinstance(watchlist, dict) or any(not valid_ticker(t) or not valid_name(n) for t, n in watchlist.items()):
        raise ValueError("시장 조회 대상 형식 오류")
    raw, failures = _collect_raw_summaries(watchlist, requested_date)
    valid = []
    for ticker, row in raw:
        try:
            actual_date = validate_market_row(row, ticker, requested_date)
            valid.append((ticker, row, actual_date))
        except (ValueError, TypeError, OverflowError) as error:
            failures.append({"ticker": ticker, "name": watchlist[ticker],
                             "code": "invalid_summary", "reason": str(error) or type(error).__name__})
    reference_date = max((day for _, _, day in valid), default=None)
    summaries = []
    for ticker, row, day in valid:
        if day == reference_date:
            summaries.append(row)
        else:
            failures.append({"ticker": ticker, "name": watchlist[ticker], "code": "date_mismatch",
                             "reason": f"거래일 불일치: {day.isoformat()} (수집 기준 {reference_date.isoformat()})"})
    order = {ticker: index for index, ticker in enumerate(watchlist)}
    failures.sort(key=lambda failure: order[failure["ticker"]])
    status = collection_status(len(watchlist), len(summaries))
    metadata = {
        "status": status,
        "error": collection_error(status, len(watchlist), len(summaries)),
        "as_of_date": requested_date.isoformat(),
        "price_date": reference_date.isoformat() if reference_date is not None else None,
        "requested_tickers": list(watchlist),
        "requested_count": len(watchlist),
        "success_count": len(summaries),
        "failed_count": len(failures),
        "failures": failures,
    }
    validate_market_collection(summaries, metadata)
    print(f"[Market Collector] 기준일: {requested_date.isoformat()} / 상태: {status} / 성공: {len(summaries)}개 / 실패: {len(failures)}개")
    return {"market_data": summaries, "market_collection": metadata}


def get_watchlist_summaries(
    news_data: list[dict] | None = None,
    extra_tickers: dict[str, str] | None = None,
    max_count: int = 10,
    as_of_date: str | date | None = None,
) -> list[dict]:
    requested_date = parse_as_of_date(as_of_date)
    watchlist = build_dynamic_watchlist(news_data=news_data, extra_tickers=extra_tickers, max_count=max_count)
    raw, failures = _collect_raw_summaries(watchlist, requested_date)
    summaries = [row for _, row in raw]
    if not summaries:
        raise RuntimeError("시장 데이터 수집에 실패했습니다. "
                           f"조회 대상: {len(watchlist)}개, "
                           f"실패 종목: {', '.join(item['ticker'] for item in failures)}")
    print(f"[Market Collector] 기준일: {requested_date.isoformat()} / 성공: {len(summaries)}개 / 실패: {len(failures)}개")
    return summaries
