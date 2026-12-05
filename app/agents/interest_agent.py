import logging
import re
from collections import Counter
from datetime import date

from app.utils.interest_score import analyze_interest_score, validate_change_rate
from app.utils.momentum import is_valid_number
from app.utils.daily_quote import PRICE_SOURCES, QUOTE_FIELDS, validate_npay_quote

logger = logging.getLogger(__name__)
NO_DATA_NOTICE = "[Interest Agent 데이터 부족] 확인된 관심 후보 종목은 없습니다."
PARTIAL_NOTICE = "[Interest Agent 부분 분석] 일부 관심 종목 데이터가 불완전합니다."
ERROR_NOTICE = "[Interest Agent 분석 실패] 유효한 관심 종목 데이터를 분석하지 못했습니다."
STATUSES = {"success", "partial", "no_data", "error"}


def valid_ticker(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9]{6}", value) is not None


def normalize_rate(rate: float | None) -> float | None:
    rate = validate_change_rate(rate)
    return None if rate is None else round(rate, 2)


def normalize_score(score: float) -> float:
    if not is_valid_number(score) or score < 0:
        raise ValueError("유효하지 않은 관심도 점수")
    return round(float(score), 2)


def validate_candidate(candidate: dict) -> dict:
    if not isinstance(candidate, dict):
        raise TypeError("후보는 dict여야 합니다.")
    ticker, name = candidate.get("ticker"), candidate.get("name")
    if not valid_ticker(ticker):
        raise ValueError("유효하지 않은 티커")
    if not isinstance(name, str) or not name.strip() or any(c in name for c in "\r\n"):
        raise ValueError("유효하지 않은 종목명")
    if candidate.get("market") not in ("KOSPI", "KOSDAQ"):
        raise ValueError("유효하지 않은 시장")
    if "change_rate" not in candidate or "news_count" not in candidate:
        raise ValueError("필수 계산 필드 누락")
    calculated = analyze_interest_score(candidate["news_count"], candidate["change_rate"])
    score = candidate.get("interest_score")
    if not is_valid_number(score) or score != calculated["interest_score"]:
        raise ValueError("관심도 점수 불일치")
    if candidate.get("score_basis") != calculated["score_basis"]:
        raise ValueError("점수 계산 근거 불일치")
    evidence = candidate.get("news_evidence")
    if not isinstance(evidence, list) or any(not isinstance(t, str) or not t.strip() or "\n" in t or "\r" in t for t in evidence):
        raise ValueError("뉴스 근거 형식 오류")
    normalized = [" ".join(t.split()).casefold() for t in evidence]
    if len(set(normalized)) != len(evidence) or len(evidence) != calculated["news_count"]:
        raise ValueError("뉴스 근거 중복 또는 개수 불일치")
    rate = calculated["change_rate"]
    price, price_date, source = (candidate.get(k) for k in ("current_price", "price_date", "price_source"))
    quote_evidence = {}
    if rate is None:
        if any(key in candidate for key in QUOTE_FIELDS):
            raise ValueError("미확인 시세에 계산 근거가 존재합니다.")
        if any(value is not None for value in (price, price_date, source)) or candidate.get("price_status") != "unavailable":
            raise ValueError("미확인 시세 상태 불일치")
    else:
        if not is_valid_number(price) or price <= 0 or int(price) != price:
            raise ValueError("유효하지 않은 주가")
        if source not in PRICE_SOURCES or candidate.get("price_status") != "success":
            raise ValueError("시세 출처 또는 상태 불일치")
        if source == "npay_daily":
            quote_evidence = validate_npay_quote(
                int(price), rate, candidate.get("reference_price"),
                candidate.get("change_amount"), candidate.get("price_direction"),
            )
        elif any(key in candidate for key in QUOTE_FIELDS):
            raise ValueError("기존 시세 출처에 신규 계산 근거가 존재합니다.")
        if not isinstance(price_date, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", price_date):
            raise ValueError("거래일 형식 오류")
        age = (date.today() - date.fromisoformat(price_date)).days
        if not 0 <= age <= 7:
            raise ValueError("미래 또는 오래된 거래일")
    if not calculated["news_count"] and (rate is None or rate <= 0):
        raise ValueError("관심 종목 선정 근거 없음")
    return {"ticker": ticker, "name": name.strip(), "market": candidate["market"],
            "current_price": None if price is None else int(price), "price_date": price_date,
            "price_source": source, "price_status": candidate["price_status"],
            **calculated, **quote_evidence, "news_evidence": list(evidence),
            "reason": "뉴스 언급 기반" if evidence else "상승률 상위"}


def get_interest_type(candidate: dict) -> str:
    return "뉴스 기반 관심 종목" if candidate["news_count"] > 0 else "단순 급등 종목"


def format_stock_name(candidate: dict) -> str:
    return f"{candidate['name']}({candidate['ticker']})"


def build_interest_json(candidates: list[dict]) -> dict:
    if not isinstance(candidates, list):
        raise TypeError("후보 데이터는 list여야 합니다.")
    counts = Counter(row["ticker"] for row in candidates if isinstance(row, dict) and valid_ticker(row.get("ticker")))
    valid, rejected = [], []
    for index, row in enumerate(candidates):
        ticker = row.get("ticker") if isinstance(row, dict) else None
        try:
            if valid_ticker(ticker) and counts[ticker] > 1:
                raise ValueError("중복 티커")
            valid.append(validate_candidate(row))
        except (ValueError, TypeError, OverflowError) as error:
            rejected.append({"index": index, "ticker": ticker if valid_ticker(ticker) else "", "reason": str(error)})
    dates = {row["price_date"] for row in valid if row["price_date"] is not None}
    sources = {row["price_source"] for row in valid if row["price_source"] is not None}
    if len(sources) > 1:
        raise ValueError("후보 간 시세 출처 불일치")
    if len(dates) > 1:
        raise ValueError("후보 간 거래일 불일치")
    valid.sort(key=lambda row: (-row["interest_score"], row["ticker"]))
    top = valid[:5]
    news, rising = count_candidate_types(top)
    return {"candidates": valid, "top_candidates": top,
            "distribution": {"news": news, "rising": rising},
            "price_date": next(iter(dates), None),
            "validation": {"input_count": len(candidates), "valid_count": len(valid),
                           "rejected_count": len(rejected), "rejected": rejected,
                           "missing_price_count": sum(row["change_rate"] is None for row in valid)}}


def get_top_interest_candidates(candidates: list[dict], limit: int = 5) -> list[dict]:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit은 양의 정수여야 합니다.")
    return build_interest_json(candidates)["candidates"][:limit]


def count_candidate_types(candidates: list[dict]) -> tuple[int, int]:
    news = sum(row["news_count"] > 0 for row in candidates)
    return news, len(candidates) - news


def format_rank_number(index: int) -> str:
    numbers = ["①", "②", "③", "④", "⑤"]
    return numbers[index - 1] if 1 <= index <= 5 else f"{index}번"


def format_top_candidate(index: int, candidate: dict) -> str:
    rate = normalize_rate(candidate["change_rate"])
    rate_text = "미확인 (뉴스만 반영)" if rate is None else f"{rate}%"
    return "\n".join([
        f"{format_rank_number(index)} {format_stock_name(candidate)}",
        f"구분: {get_interest_type(candidate)}", "선정 근거:",
        f"- 뉴스 언급: {candidate['news_count']}회",
        f"- 등락률: {rate_text}",
        f"- 관심도 점수: {normalize_score(candidate['interest_score'])}",
        f"- 거래일: {candidate['price_date'] or '미확인'}",
    ])


def build_top5_section(top_candidates: list[dict]) -> str:
    return "\n\n".join(["오늘의 관심 종목 TOP5"] + [format_top_candidate(i, row) for i, row in enumerate(top_candidates, 1)])


def format_interest_report(data: dict, status: str) -> str:
    if status == "no_data":
        return NO_DATA_NOTICE
    if status == "error":
        return ERROR_NOTICE
    v = data["validation"]
    parts = ["[Interest Agent 관심 종목 분석]"]
    if status == "partial":
        parts.extend([PARTIAL_NOTICE, f"입력 {v['input_count']}개 / 분석 성공 {v['valid_count']}개 / 검증 실패 {v['rejected_count']}개 / 시세 미확인 {v['missing_price_count']}개"])
    parts.append(build_top5_section(data["top_candidates"]))
    counts = data["distribution"]
    parts.append("종합\n" + f"오늘 관심 후보는 뉴스 기반 관심 종목 {counts['news']}개, 단순 급등 종목 {counts['rising']}개입니다.\n" + "관심도 점수는 뉴스 언급과 확인된 양수 등락률을 반영한 참고 지표이며 투자 추천이 아닙니다.")
    return "\n\n".join(parts)


def analyze_interest_with_status(candidates: list[dict], collection_status: str = "success", collection_error: str = "") -> dict:
    try:
        if collection_status not in STATUSES or not isinstance(collection_error, str):
            raise ValueError("수집 상태 형식 오류")
        data = build_interest_json(candidates)
        v = data["validation"]
        if collection_status == "error" or (collection_status == "no_data" and v["input_count"]):
            status = "error"
        elif not v["valid_count"]:
            status = "error" if v["input_count"] or collection_status == "partial" or collection_error else "no_data"
        elif v["rejected_count"] or v["missing_price_count"] or collection_status == "partial" or collection_error:
            status = "partial"
        else:
            status = "success"
        error = "" if status in ("success", "no_data") else (collection_error or "관심 종목 수집 또는 검증 불완전")
        if error:
            logger.warning("Interest validation: %s", error)
        return {"analysis": format_interest_report(data, status), "interest_data": data, "status": status, "error": error}
    except Exception as error:
        logger.exception("Interest Agent 분석 실패")
        return {"analysis": ERROR_NOTICE, "interest_data": None, "status": "error", "error": str(error)}


def analyze_market_interest(candidates: list[dict]) -> str:
    return analyze_interest_with_status(candidates)["analysis"]


if __name__ == "__main__":
    from app.collectors.market_interest_collector import collect_market_interest

    collection = collect_market_interest()
    result = analyze_interest_with_status(collection["candidates"], collection["status"], collection["error"])
    print(result["analysis"])
