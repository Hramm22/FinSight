import json
from datetime import date

from app.agents.interest_agent import build_interest_json
from app.utils.market_collection import parse_iso_date, validate_market_collection
from app.utils.news_collection import validate_news_collection


def cross_collection_required(state):
    return (
        "require_cross_collection" in state
        or "interest_collection" in state
        or "cross_collection" in state
        or ("market_collection" in state and "news_collection" in state)
    )


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def validate_cross_collection(state):
    issues = []
    market_date = interest_date = None
    if state.get("require_cross_collection", True) is not True:
        issues.append("통합 수집 검증 설정 오류")
    try:
        news = state["news_collection"]
        if validate_news_collection(state["news_data"], news) != "success":
            issues.append("뉴스 수집 불완전")
        if canonical(state["macro_news_collection"]) != canonical(news):
            issues.append("Macro 뉴스 수집 기록 불일치")
    except (ValueError, TypeError, KeyError, OverflowError):
        issues.append("뉴스 수집 기록 검증 실패")
    try:
        market = state["market_collection"]
        if validate_market_collection(state["market_data"], market) != "success":
            issues.append("시장 수집 불완전")
        market_date = market["price_date"]
        if canonical(state["sector_data"]["collection"]) != canonical(market):
            issues.append("Sector 시장 수집 기록 불일치")
        if market_date is None or not 0 <= (date.today() - parse_iso_date(market_date)).days <= 7:
            issues.append("시장 거래일 유효기간 오류")
    except (ValueError, TypeError, KeyError, OverflowError):
        issues.append("시장 수집 기록 검증 실패")
    try:
        interest = state["interest_collection"]
        if (interest["status"] != "success" or interest["error"] != ""
                or interest["issues"] != []
                or interest["market_status"] != {"KOSPI": "success", "KOSDAQ": "success"}):
            issues.append("관심 종목 수집 불완전")
        interest_date = interest["price_date"]
        as_of = parse_iso_date(interest["as_of_date"])
        if as_of > date.today() or not 0 <= (as_of - parse_iso_date(interest_date)).days <= 7:
            issues.append("관심 종목 거래일 유효기간 오류")
        rebuilt = build_interest_json(interest["candidates"])
        validation = rebuilt["validation"]
        if (not rebuilt["candidates"] or validation["rejected_count"] != 0
                or validation["missing_price_count"] != 0
                or rebuilt["price_date"] != interest_date
                or any(row["price_source"] != "npay_daily" for row in rebuilt["candidates"])
                or canonical(rebuilt) != canonical(state["interest_data"])
                or canonical(rebuilt["candidates"]) != canonical(state["interest_candidates"])):
            issues.append("관심 종목 최종 수집 기록 불일치")
    except (ValueError, TypeError, KeyError, OverflowError):
        issues.append("관심 종목 수집 기록 검증 실패")
    if not market_date or not interest_date or market_date != interest_date:
        issues.append("Market·Interest 거래일 불일치")
    statuses = state.get("agent_status")
    errors = state.get("agent_errors")
    if (not isinstance(statuses, dict) or not isinstance(errors, dict)
            or any(statuses.get(key) != "success" or errors.get(key) != "" for key in ("macro", "sector", "interest"))):
        issues.append("필수 Agent 상태 검증 실패")
    return {"status": "error" if issues else "success", "market_price_date": market_date,
            "interest_price_date": interest_date, "issues": issues}
