from app.utils.ticker import valid_ticker

import json
import os
import re

from dotenv import load_dotenv
from google.genai import types

from app.agents.interest_agent import build_interest_json
from app.utils.market_collection import validate_market_collection
from app.utils.news_collection import validate_news_collection
from app.utils.cross_collection import cross_collection_required, validate_cross_collection
from app.utils.gemini_client import GeminiPolicy, generate_content
from app.utils.momentum import (
    RETURN_FIELDS,
    TREND_ORDER,
    analyze_momentum,
    is_valid_number,
)

load_dotenv()

DECISION_MODEL = os.getenv(
    "DECISION_GEMINI_MODEL",
    "gemini-3.1-flash-lite",
)

DECISION_POLICY = GeminiPolicy(
    timeout_ms=15000,
    total_budget_ms=20000,
    max_retries=1,
    retry_delay_seconds=1.0,
)

ACTIONS = {"HOLD", "RESEARCH", "PROPOSE_TRADE", "NO_ACTION"}
REQUIRED_AGENTS = ("macro", "sector", "interest")


def no_action(reason: str) -> dict:
    return {
        "action": "NO_ACTION",
        "reason": reason,
        "ticker": "",
        "side": "",
        "evidence": [],
    }


def _verified_stocks(state: dict) -> list[dict]:
    market = state.get("market_data")
    sector = state.get("sector_data")

    if not isinstance(market, list) or not isinstance(sector, dict):
        return []

    groups = sector.get("groups")
    if not isinstance(groups, dict) or set(groups) - set(TREND_ORDER):
        return []

    by_ticker = {}
    for stock in market:
        if not isinstance(stock, dict):
            return []

        ticker = stock.get("ticker")
        if not valid_ticker(ticker):
            return []
        if ticker in by_ticker:
            return []

        name = stock.get("name")
        if not isinstance(name, str) or not name.strip() or any(c in name for c in "\r\n"):
            return []

        # 기존 호출에서는 주가가 생략될 수 있지만, 제공된 주가는 검증합니다.
        if "current_price" in stock:
            price = stock["current_price"]
            if not is_valid_number(price) or price <= 0:
                return []

        try:
            momentum = analyze_momentum(stock)
        except (ValueError, TypeError, OverflowError):
            return []

        by_ticker[ticker] = (stock, momentum)

    verified = []
    seen = set()
    for trend in TREND_ORDER:
        entries = groups.get(trend, [])
        if not isinstance(entries, list):
            return []

        for item in entries:
            if not isinstance(item, dict):
                return []

            ticker = item.get("ticker")
            if not isinstance(ticker, str) or ticker not in by_ticker or ticker in seen:
                return []

            source, momentum = by_ticker[ticker]
            if trend != momentum["trend"]:
                return []

            if item.get("name") != source["name"].strip():
                return []

            if any(
                not is_valid_number(item.get(key))
                or item[key] != momentum[key]
                for key in RETURN_FIELDS
            ):
                return []

            if (
                not is_valid_number(item.get("momentum_score"))
                or item["momentum_score"] != momentum["momentum_score"]
            ):
                return []

            if "current_price" in source or "current_price" in item:
                price = item.get("current_price")
                if not is_valid_number(price) or price != source.get("current_price"):
                    return []

            seen.add(ticker)
            verified.append({
                "ticker": ticker,
                "name": source["name"].strip(),
                **momentum,
            })

    if set(by_ticker) != seen:
        return []

    # 신규 검증 메타데이터가 있으면 일치 여부를 확인합니다.
    if "distribution" in sector:
        distribution = sector["distribution"]
        if not isinstance(distribution, dict) or set(distribution) != set(TREND_ORDER):
            return []
        if any(type(distribution[t]) is not int or distribution[t] != len(groups.get(t, [])) for t in TREND_ORDER):
            return []

    if "validation" in sector:
        validation = sector["validation"]
        if not isinstance(validation, dict):
            return []
        expected = {"input_count": len(market), "valid_count": len(verified), "rejected_count": 0}
        if any(type(validation.get(k)) is not int or validation[k] != v for k, v in expected.items()):
            return []
        if validation.get("rejected") != []:
            return []
        if any("current_price" not in stock for stock, _ in by_ticker.values()):
            return []

    return verified


def verify_interest_data(state: dict) -> bool:
    candidates = state.get("interest_candidates")
    stored = state.get("interest_data")
    errors = state.get("agent_errors", {})

    if not isinstance(candidates, list) or not candidates:
        return False
    if not isinstance(stored, dict) or not isinstance(errors, dict):
        return False
    if errors.get("interest", "") != "":
        return False

    try:
        rebuilt = build_interest_json(candidates)
        validation = rebuilt["validation"]
        if (
            validation["valid_count"] != len(candidates)
            or validation["rejected_count"] != 0
            or validation["missing_price_count"] != 0
        ):
            return False

        def canonical(value):
            return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)

        return (
            canonical(stored) == canonical(rebuilt)
            and canonical(candidates) == canonical(rebuilt["candidates"])
        )
    except (ValueError, TypeError, OverflowError, KeyError):
        return False


def _agents_ready(state: dict) -> bool:
    if "news_collection" in state or "macro_news_collection" in state:
        try:
            metadata = state["news_collection"]
            if validate_news_collection(state.get("news_data"), metadata) != "success":
                return False
            if state.get("macro_news_collection") != metadata:
                return False
        except (ValueError, TypeError, OverflowError, KeyError):
            return False
    sector = state.get("sector_data")
    if "market_collection" in state or (isinstance(sector, dict) and "collection" in sector):
        try:
            metadata = state["market_collection"]
            if validate_market_collection(state.get("market_data"), metadata) != "success":
                return False
            if not isinstance(sector, dict) or sector.get("collection") != metadata:
                return False
        except (ValueError, TypeError, OverflowError, KeyError):
            return False
    statuses = state.get("agent_status")
    errors = state.get("agent_errors", {})
    return (
        isinstance(statuses, dict)
        and isinstance(errors, dict)
        and all(statuses.get(agent) == "success" for agent in REQUIRED_AGENTS)
        and all(errors.get(agent, "") == "" for agent in REQUIRED_AGENTS)
    )


def build_decision_context(state: dict) -> dict:
    interest_verified = verify_interest_data(state)
    market = state.get("market_data") or []
    candidates = (
        state["interest_data"]["top_candidates"]
        if interest_verified
        else []
    )

    stocks = []

    for item in market:
        if not isinstance(item, dict):
            continue

        ticker = str(item.get("ticker") or "").strip()

        if ticker:
            stocks.append({
                key: item.get(key)
                for key in (
                    "ticker",
                    "name",
                    "current_price",
                    "month_return",
                    "three_month_return",
                    "year_return",
                )
            })

    interests = []

    for item in candidates:
        if isinstance(item, dict):
            interests.append({
                key: item.get(key)
                for key in (
                    "ticker",
                    "name",
                    "news_count",
                    "change_rate",
                    "interest_score",
                    "score_basis",
                    "price_date",
                    "price_source",
                )
            })

    return {
        "agent_status": state.get("agent_status") or {},
        "macro_analysis": str(state.get("macro_analysis") or "")[:3000],
        "sector_analysis": str(state.get("sector_analysis") or "")[:3000],
        "interest_analysis": str(state.get("interest_analysis") or "")[:3000],
        "stocks": stocks[:30],
        "interests": interests[:30],
        "verified_stocks": _verified_stocks(state)[:30],
        "interest_verified": interest_verified,
    }


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("중복 JSON 키")
        result[key] = value
    return result


def _reject_json_constant(value):
    raise ValueError(f"허용되지 않는 JSON 숫자: {value}")


def _finite_json_float(value):
    number = float(value)
    if not is_valid_number(number):
        raise ValueError("유한하지 않은 JSON 숫자")
    return number


def parse_decision(raw: str, context: dict) -> dict:
    try:
        cleaned = re.sub(
            r"^```(?:json)?\s*|\s*```$",
            "",
            raw.strip(),
            flags=re.I,
        )

        data = json.loads(cleaned, object_pairs_hook=_unique_json_object,
                          parse_constant=_reject_json_constant, parse_float=_finite_json_float)

    except (ValueError, TypeError, AttributeError, RecursionError):
        return no_action("LLM 응답이 유효한 JSON이 아닙니다.")

    if (not isinstance(data, dict) or not isinstance(data.get("action"), str)
            or data["action"] not in ACTIONS):
        return no_action("허용되지 않은 행동입니다.")

    action = data["action"]
    reason = data.get("reason")

    if not isinstance(reason, str) or not reason.strip():
        return no_action("판단 근거가 없습니다.")

    ticker = data.get("ticker", "")
    side = data.get("side", "")
    if not isinstance(ticker, str) or not isinstance(side, str):
        return no_action("종목 또는 거래 방향 형식이 잘못되었습니다.")
    side = side.upper().strip()
    evidence = data.get("evidence")

    if action != "PROPOSE_TRADE" and evidence is None:
        evidence = []

    if not isinstance(evidence, list) or any(
        not isinstance(x, str) for x in evidence
    ):
        return no_action("근거 목록 형식이 잘못되었습니다.")

    if action == "PROPOSE_TRADE":
        allowed = {x["ticker"] for x in context["stocks"] if valid_ticker(x.get("ticker"))}

        if (
            not valid_ticker(ticker)
            or ticker not in allowed
            or side not in {"BUY", "SELL"}
            or len(evidence) != 1
        ):
            return no_action(
                "주문 제안의 종목, 방향 또는 근거가 유효하지 않습니다."
            )

    else:
        ticker, side = "", ""

    return {
        "action": action,
        "reason": reason.strip()[:1000],
        "ticker": ticker,
        "side": side,
        "evidence": evidence[:5],
    }


def _fact(stock: dict) -> str:
    return (
        f"{stock['name']}({stock['ticker']}): {stock['trend']}, "
        f"1개월 {stock['month_return']}%, "
        f"3개월 {stock['three_month_return']}%, "
        f"1년 {stock['year_return']}%, "
        f"모멘텀 점수 {stock['momentum_score']}"
    )


def validate_decision(decision: dict, context: dict) -> dict:
    if decision["action"] == "NO_ACTION":
        return no_action("추가 조치를 선택하지 않았습니다.")

    stocks = context.get("verified_stocks") or []

    if not stocks:
        return no_action(
            "시장 수익률과 Sector 분류를 교차 검증할 수 없습니다."
        )

    facts = [_fact(stock) for stock in stocks]

    if decision["action"] == "PROPOSE_TRADE":
        matched = next(
            (
                stock for stock in stocks
                if stock["ticker"] == decision["ticker"]
            ),
            None,
        )

        if matched is None:
            return no_action(
                "거래 제안 종목의 분석 데이터가 검증되지 않았습니다."
            )

        canonical = _fact(matched)

        if not decision["evidence"] or any(
            item != canonical for item in decision["evidence"]
        ):
            return no_action(
                "거래 제안 근거가 검증된 종목 데이터와 일치하지 않습니다."
            )

        return {
            **decision,
            "reason": f"검증된 데이터 기반 제안: {canonical}",
            "evidence": [canonical],
        }

    if decision["action"] == "RESEARCH":
        return {
            **decision,
            "reason": (
                "기존 수집 데이터의 추가 확인이 필요합니다. "
                + "; ".join(facts[:5])
            ),
            "evidence": [],
        }

    return {
        **decision,
        "reason": (
            "검증된 시장 데이터 기준 관찰 유지: "
            + "; ".join(facts[:5])
        ),
        "evidence": [],
    }


def call_decision_llm(context: dict) -> str:
    prompt = (
        "당신은 FinSight Decision Agent입니다. 입력 자료에 없는 사실을 만들지 마세요. "
        "투자 확신이 부족하면 HOLD 또는 NO_ACTION을 선택하세요. "
        "RESEARCH는 기존 자료 재검토를 의미합니다. "
        "PROPOSE_TRADE는 주문 실행이 아닌 승인 전 제안입니다. "
        "반드시 JSON 객체만 반환하세요. 키: action, reason, ticker, side, evidence. "
        "action은 HOLD, RESEARCH, PROPOSE_TRADE, NO_ACTION 중 하나. "
        "반환 JSON 예시: {\"action\":\"HOLD\",\"reason\":\"관찰 필요\",\"ticker\":\"\",\"side\":\"\",\"evidence\":[]}. "
        "evidence는 반드시 문자열 배열입니다. HOLD, RESEARCH, NO_ACTION에서는 빈 배열 []을 사용하세요. "
        "PROPOSE_TRADE라면 verified_stocks의 해당 종목을 선택하고 evidence에 해당 종목의 "
        "'종목명(티커): 분류, 1개월 X%, 3개월 Y%, 1년 Z%, 모멘텀 점수 S' 형식의 사실 문장을 정확히 한 개 넣으세요. "
        "interest_verified가 false이면 거래를 제안하지 마세요. "
        "관심도 점수는 투자 추천이나 수익 예측이 아닙니다. "
        "주문 수량, 금액, 체결을 생성하지 마세요.\n"
        + json.dumps(context, ensure_ascii=False, default=str)
    )

    response = generate_content(
        agent_name="Decision",
        model=DECISION_MODEL,
        prompt=prompt,
        config=types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
        ),
        policy=DECISION_POLICY,
    )

    candidates = getattr(response, "candidates", None)
    if not candidates or len(candidates) != 1:
        raise ValueError("Decision 응답 후보가 유효하지 않습니다.")
    finish = getattr(candidates[0], "finish_reason", None)
    if getattr(finish, "name", finish) != "STOP":
        raise ValueError("Decision 응답이 정상 종료되지 않았습니다.")
    text = getattr(response, "text", None)
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Decision 응답이 비어 있습니다.")
    return text.strip()


def make_decision(state: dict) -> dict:
    try:
        if not isinstance(state, dict):
            return no_action("상태 데이터 형식 오류")
        if cross_collection_required(state):
            check = validate_cross_collection(state)
            if check["status"] != "success":
                return no_action("; ".join(check["issues"]))
        if not _agents_ready(state):
            return no_action("필수 Agent 상태 또는 오류 정보가 정상적이지 않습니다.")
        if not isinstance(state.get("market_data", []), list):
            return no_action("시장 데이터 형식이 올바르지 않습니다.")

        context = build_decision_context(state)
        if "interest_data" in state and not context["interest_verified"]:
            return no_action("Interest 후보와 구조화 데이터를 교차 검증할 수 없습니다.")
        if "sector_data" in state and not context["verified_stocks"]:
            return no_action("시장 수익률과 Sector 분류를 교차 검증할 수 없습니다.")

        decision = parse_decision(call_decision_llm(context), context)
        if decision["action"] == "NO_ACTION":
            return no_action("추가 조치를 선택하지 않았거나 판단 응답이 유효하지 않습니다.")
        if decision["action"] == "PROPOSE_TRADE" and not context["interest_verified"]:
            return no_action("검증된 Interest 데이터가 없어 거래를 제안할 수 없습니다.")
        if not context["verified_stocks"]:
            if decision["action"] in {"HOLD", "RESEARCH"}:
                return {
                    **decision,
                    "reason": "검증된 Sector 데이터가 없어 판단 근거를 확인할 수 없습니다. 관찰 또는 추가 확인이 필요합니다.",
                    "evidence": [],
                }
            return no_action("Sector 검증 데이터가 없어 거래를 제안할 수 없습니다.")
        return validate_decision(decision, context)
    except Exception as exc:
        return no_action(f"Decision Agent 호출 실패: {type(exc).__name__}")


def revalidate_trade_proposal(state: dict) -> dict:
    try:
        if not isinstance(state, dict):
            return no_action("상태 데이터 형식 오류")
        if cross_collection_required(state):
            check = validate_cross_collection(state)
            if check["status"] != "success":
                return no_action("; ".join(check["issues"]))
        if not _agents_ready(state):
            return no_action("필수 Agent 상태 검증 실패")
        if not isinstance(state.get("market_data"), list):
            return no_action("시장 데이터 형식 검증 실패")
        decision = state.get("decision")
        if not isinstance(decision, dict) or decision.get("action") != "PROPOSE_TRADE":
            return no_action("거래 제안 행동 검증 실패")
        if decision.get("side") not in ("BUY", "SELL"):
            return no_action("거래 방향 검증 실패")
        context = build_decision_context(state)
        if not context["interest_verified"] or not context["verified_stocks"]:
            return no_action("구조화 데이터 재검증 실패")
        checked = parse_decision(json.dumps(decision, ensure_ascii=False, allow_nan=False), context)
        return validate_decision(checked, context)
    except Exception as exc:
        return no_action(f"거래 제안 재검증 실패: {type(exc).__name__}")
