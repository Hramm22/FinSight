import logging
import re
from datetime import date
from concurrent.futures import ThreadPoolExecutor

import requests

from app.collectors.news_collector import get_all_news
from app.utils.interest_score import (
    analyze_interest_score,
    calculate_interest_score,
    validate_change_rate,
)
from app.utils.daily_quote import (
    DIRECTIONS, parse_signed_integer, parse_trade_date, validate_npay_quote,
)

logger = logging.getLogger(__name__)
NPAY_URL = "https://stock.naver.com/api/domestic/market/stock/default"
PAGE_SIZE = 20
QUOTE_MAX_WORKERS = 3
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json",
           "Referer": "https://stock.naver.com/market/stock/kr/stocklist/upper"}
MARKETS = {0: "KOSPI", 1: "KOSDAQ"}
STOCK_ALIASES = {
    "삼성전자": ["삼성전자", "삼전"],
    "SK하이닉스": ["SK하이닉스", "하이닉스"],
    "NAVER": ["NAVER", "네이버"],
    "카카오": ["카카오"],
    "현대차": ["현대차", "현대자동차"],
    "기아": ["기아자동차", "기아차", "기아"],
    "LG전자": ["LG전자"],
    "LG에너지솔루션": ["LG에너지솔루션", "LG엔솔"],
    "삼성SDI": ["삼성SDI"],
    "삼성바이오로직스": ["삼성바이오로직스", "삼바"],
    "셀트리온": ["셀트리온"],
    "두산에너빌리티": ["두산에너빌리티"],
    "한화에어로스페이스": ["한화에어로스페이스", "한화에어로"],
    "한국항공우주": ["한국항공우주", "KAI"],
    "HD현대중공업": ["HD현대중공업", "현대중공업"],
    "POSCO홀딩스": ["POSCO홀딩스", "포스코홀딩스"],
}
STOCK_TICKERS = {
    "삼성전자": "005930", "SK하이닉스": "000660", "NAVER": "035420",
    "카카오": "035720", "현대차": "005380", "기아": "000270",
    "LG전자": "066570", "LG에너지솔루션": "373220", "삼성SDI": "006400",
    "삼성바이오로직스": "207940", "셀트리온": "068270", "두산에너빌리티": "034020",
    "한화에어로스페이스": "012450", "한국항공우주": "047810",
    "HD현대중공업": "329180", "POSCO홀딩스": "005490",
}
EXCLUDE_KEYWORDS = (
    "ETF", "ETN", "KODEX", "TIGER", "ACE", "SOL", "RISE", "KIWOOM",
    "KBSTAR", "HANARO", "ARIRANG", "KOSEF", "TIMEFOLIO", "레버리지",
    "인버스", "스팩", "SPAC", "액티브",
)


def valid_ticker(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9]{6}", value) is not None


def clean_number(value: str) -> int:
    value = value.strip()
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", value):
        raise ValueError("잘못된 가격 형식")
    price = int(value.replace(",", ""))
    if price <= 0:
        raise ValueError("가격은 양수여야 합니다.")
    return price


def clean_percent(value: str) -> float:
    value = value.strip().replace("−", "-")
    if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?%?", value):
        raise ValueError("잘못된 등락률 형식")
    return validate_change_rate(float(value.rstrip("%")))


def is_common_stock(name: str) -> bool:
    upper = name.upper()
    return bool(name.strip()) and not (
        any(word in upper for word in EXCLUDE_KEYWORDS)
        or re.search(r"(?:[0-9]*우(?:B|C)?|우선주)$", upper)
    )


def fetch_npay_rise_page(market: str, page: int) -> tuple[list[dict], int]:
    if market not in MARKETS.values() or isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise ValueError("잘못된 시장 또는 페이지")
    response = requests.get(
        NPAY_URL, headers=HEADERS, timeout=10,
        params={"tradeType": "KRX", "marketType": market, "orderType": "up",
                "startIdx": (page - 1) * PAGE_SIZE, "pageSize": PAGE_SIZE},
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list) or len(payload) > PAGE_SIZE:
        raise ValueError("상승률 API 응답 형식 오류")
    result = []
    expected_market = "0" if market == "KOSPI" else "1"
    for row in payload:
        if not isinstance(row, dict) or row.get("sosok") != expected_market:
            raise ValueError("상승률 종목 시장 또는 행 형식 오류")
        name, ticker = row.get("itemname"), row.get("itemcode")
        if not isinstance(name, str) or not name.strip() or not isinstance(row.get("type"), str):
            raise ValueError("상승률 종목 식별 정보 누락")
        if row["type"] != "ST" or not is_common_stock(name):
            continue
        if not valid_ticker(ticker):
            raise ValueError("상승률 종목 티커 형식 오류")
        if row.get("tradeStopYn") not in ("Y", "N") or not isinstance(row.get("tradableStatus"), str):
            raise ValueError("거래 가능 상태 누락")
        if row["tradeStopYn"] == "Y" or row["tradableStatus"] != "tradable":
            continue
        price = clean_number(row.get("nowPrice", ""))
        rate = clean_percent(row.get("prevChangeRate", ""))
        if rate > 0:
            result.append({"ticker": ticker, "name": name, "market": market,
                           "current_price": price, "change_rate": rate,
                           "reason": "상승률 상위"})
    return result, len(payload)


def collect_rising_stocks(limit: int = 30, max_pages: int = 5) -> dict:
    for value in (limit, max_pages):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError("limit과 max_pages는 양의 정수여야 합니다.")
    by_ticker = {}
    conflicting = set()
    issues = []
    market_status = {}
    for code, market in MARKETS.items():
        seen = set()
        market_status[market] = "success"
        for page in range(1, max_pages + 1):
            try:
                rows, raw_count = fetch_npay_rise_page(market, page)
                new_count = 0
                for row in rows:
                    ticker = row["ticker"]
                    if ticker in seen:
                        continue
                    seen.add(ticker)
                    new_count += 1
                    if ticker in conflicting:
                        continue
                    if ticker in by_ticker and by_ticker[ticker]["market"] != market:
                        issues.append(f"시장 중복 티커: {ticker}")
                        conflicting.add(ticker)
                        del by_ticker[ticker]
                        market_status[market] = "partial"
                        continue
                    by_ticker[ticker] = row
                if raw_count < PAGE_SIZE or len(seen) >= limit:
                    break
                if rows and new_count == 0:
                    raise ValueError("반복된 상승률 페이지")
            except Exception as error:
                market_status[market] = "partial" if seen else "error"
                issues.append(f"{market} page {page}: {type(error).__name__}: {error}")
                break
        else:
            market_status[market] = "partial"
            issues.append(f"{market}: 최대 페이지 도달, 후보 범위 제한")
    rows = sorted(by_ticker.values(), key=lambda row: (-row["change_rate"], row["ticker"]))
    return {"stocks": rows[:limit], "market_status": market_status, "issues": issues, "conflicting_tickers": sorted(conflicting)}


def get_top_by_rising_rate(limit: int = 30, max_pages: int = 5) -> list[dict]:
    return collect_rising_stocks(limit, max_pages)["stocks"]


def prepare_news(news_data: list[dict]) -> tuple[list[str], int]:
    if not isinstance(news_data, list):
        raise TypeError("뉴스 데이터는 list여야 합니다.")
    titles = {}
    rejected = 0
    for row in news_data:
        title = row.get("title") if isinstance(row, dict) else None
        if not isinstance(title, str) or not title.strip():
            rejected += 1
            continue
        title = " ".join(title.split())
        titles.setdefault(title.casefold(), title)
    return list(titles.values()), rejected


def matches_alias(title: str, alias: str) -> bool:
    if not alias:
        return False
    if alias == "기아":
        if not re.search(r"자동차|주가|주식|실적|판매|전기차|완성차|EV[0-9]", title, re.I):
            return False
    pattern = re.escape(alias)
    if alias.isascii():
        pattern = r"(?<![A-Za-z0-9])" + pattern + r"(?![A-Za-z0-9])"
    if alias == "카카오":
        pattern += r"(?!뱅크|페이|게임즈|모빌리티|엔터|헬스케어|VX)"
    return re.search(pattern, title, re.I) is not None


def count_news_mentions(news_data: list[dict], stock_aliases: dict[str, list[str]]) -> dict:
    titles, _ = prepare_news(news_data)
    return {name: sum(any(matches_alias(title, alias) for alias in aliases) for title in titles)
            for name, aliases in stock_aliases.items()}


def get_daily_quote(ticker: str, as_of_date: date) -> dict:
    if not valid_ticker(ticker):
        raise ValueError("잘못된 티커")
    if type(as_of_date) is not date or as_of_date > date.today():
        raise ValueError("잘못된 조회 기준일")
    response = requests.get(
        f"https://m.stock.naver.com/api/stock/{ticker}/price",
        headers=HEADERS, timeout=10, params={"pageSize": 10, "page": 1},
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list) or not payload or len(payload) > 10:
        raise ValueError("일별 시세 응답 형식 오류")
    rows = {}
    for row in payload:
        if not isinstance(row, dict):
            raise ValueError("일별 시세 행 형식 오류")
        if "itemCode" in row and row["itemCode"] != ticker:
            raise ValueError("일별 시세 종목 불일치")
        day = parse_trade_date(row.get("localTradedAt"))
        if day > date.today() or day in rows:
            raise ValueError("미래 또는 중복 거래일")
        rows[day] = row
    # Historical as-of queries may legitimately return newer rows; never use them.
    eligible = [day for day in rows if day <= as_of_date]
    if not eligible:
        raise ValueError("기준일 이전 시세 없음")
    day = max(eligible)
    if (as_of_date - day).days > 7:
        raise ValueError("최근 7일 이내 거래일 데이터 없음")
    row = rows[day]
    if not isinstance(row.get("closePrice"), str) or not isinstance(row.get("fluctuationsRatio"), str):
        raise ValueError("종가 또는 등락률 형식 오류")
    price = clean_number(row["closePrice"])
    amount = parse_signed_integer(row.get("compareToPreviousClosePrice"))
    rate = clean_percent(row.get("fluctuationsRatio", ""))
    direction = row.get("compareToPreviousPrice")
    if (not isinstance(direction, dict) or not isinstance(direction.get("code"), str)
            or DIRECTIONS.get(direction["code"]) != direction.get("name")
            or direction.get("name") is None):
        raise ValueError("등락 방향 정보 오류")
    evidence = validate_npay_quote(price, rate, price - amount, amount, direction["name"])
    return {"current_price": price, "change_rate": rate, "price_date": day.isoformat(),
            "price_source": "npay_daily", "price_status": "success", **evidence}


def collect_market_interest(news_data: list[dict] | None = None) -> dict:
    issues = []
    try:
        if news_data is None:
            news_data = get_all_news()
        titles, rejected = prepare_news(news_data)
        if rejected:
            issues.append(f"비정상 뉴스 {rejected}건 제외")
    except Exception as error:
        titles = []
        issues.append(f"뉴스 수집/검증 실패: {type(error).__name__}: {error}")
    discovery = collect_rising_stocks()
    issues.extend(discovery["issues"])
    identities = {}
    for row in discovery["stocks"]:
        ticker = row["ticker"]
        identities[ticker] = {"ticker": ticker, "name": row["name"], "market": row["market"], "discovered": True,
                              "aliases": [row["name"]]}
    for name, aliases in STOCK_ALIASES.items():
        ticker = STOCK_TICKERS.get(name)
        if not valid_ticker(ticker) or ticker in discovery["conflicting_tickers"]:
            continue
        if ticker in identities:
            identities[ticker]["aliases"] = list(dict.fromkeys(identities[ticker]["aliases"] + aliases))
            continue
        if any(matches_alias(title, alias) for title in titles for alias in aliases):
            identities[ticker] = {"ticker": ticker, "name": name, "market": "KOSPI", "discovered": False, "aliases": aliases}
    as_of_date = date.today()
    pending = []
    if identities:
        with ThreadPoolExecutor(max_workers=QUOTE_MAX_WORKERS) as executor:
            futures = {
                ticker: executor.submit(get_daily_quote, ticker, as_of_date)
                for ticker in identities
            }
            for ticker, identity in identities.items():
                evidence = [title for title in titles if any(matches_alias(title, alias) for alias in identity["aliases"])]
                try:
                    quote = futures[ticker].result()
                except Exception as error:
                    issues.append(f"{ticker} 시세 조회 실패: {type(error).__name__}: {error}")
                    quote = {"current_price": None, "change_rate": None, "price_date": None,
                             "price_source": None, "price_status": "unavailable"}
                pending.append((identity, evidence, quote))
    dates = [quote["price_date"] for _, _, quote in pending if quote["price_date"] is not None]
    reference_date = max(dates, default=None)
    candidates = []
    for identity, evidence, quote in pending:
        ticker = identity["ticker"]
        if quote["price_date"] is not None and quote["price_date"] != reference_date:
            issues.append(f"{ticker} 거래일 불일치: {quote['price_date']}")
            quote = {"current_price": None, "change_rate": None, "price_date": None,
                     "price_source": None, "price_status": "unavailable"}
        rate = quote["change_rate"]
        if not evidence and (rate is None or rate <= 0):
            continue
        score = analyze_interest_score(len(evidence), rate)
        candidates.append({"ticker": ticker, "name": identity["name"], "market": identity["market"],
                           **quote, **score, "news_evidence": evidence,
                           "reason": "뉴스 언급 기반" if evidence else "상승률 상위"})
    candidates.sort(key=lambda row: (-row["interest_score"], row["ticker"]))
    status = ("partial" if issues else "success") if candidates else ("error" if issues else "no_data")
    for issue in issues:
        logger.warning("Interest collector: %s", issue)
    return {"candidates": candidates, "status": status, "error": "; ".join(issues),
            "issues": issues, "market_status": discovery["market_status"],
            "as_of_date": as_of_date.isoformat(), "price_date": reference_date}


def get_market_interest_candidates(news_data: list[dict] | None = None) -> list[dict]:
    return collect_market_interest(news_data)["candidates"]


def format_market_interest_candidates(candidates: list[dict], limit: int = 15) -> str:
    output = []
    for row in candidates[:limit]:
        price = f"{row['current_price']:,}원" if row["current_price"] is not None else "미확인"
        rate = f"{row['change_rate']:.2f}%" if row["change_rate"] is not None else "미확인"
        output.append(f"- {row['name']}({row['ticker']}): {row['market']} / 현재가 {price} / "
                      f"등락률 {rate} / 거래일 {row['price_date'] or '미확인'} / "
                      f"뉴스 언급 {row['news_count']}회 / 관심도 점수 {row['interest_score']} / {row['reason']}")
    return "\n".join(output)


if __name__ == "__main__":
    result = collect_market_interest()
    print(f"수집 상태: {result['status']} / 거래일: {result['price_date']}")
    print(f"시장별 상태: {result['market_status']}")
    print(format_market_interest_candidates(result["candidates"]))
