import json
import os
from typing import TypedDict

from dotenv import load_dotenv
from google.genai import types

from app.utils.gemini_client import GeminiPolicy, generate_content
from app.utils.news_collection import validate_news_collection

load_dotenv()

AGENTS = ("macro", "sector", "interest")
MAX_ATTEMPTS = 2
AGENT_MAX_ATTEMPTS = {
    "macro": MAX_ATTEMPTS,
    "sector": 1,
    "interest": MAX_ATTEMPTS,
}
SUPERVISOR_MODEL = os.getenv(
    "FINSIGHT_SUPERVISOR_MODEL", "gemini-3.1-flash-lite"
)
SUPERVISOR_POLICY = GeminiPolicy(
    timeout_ms=10000,
    total_budget_ms=15000,
    max_retries=1,
    retry_delay_seconds=1.0,
)


class GraphState(TypedDict, total=False):
    news_data: list
    market_data: list
    interest_candidates: list
    macro_analysis: str
    sector_analysis: str
    interest_analysis: str
    final_summary: str
    next_agent: str
    supervisor_reason: str
    decision_source: str
    agent_attempts: dict[str, int]
    routing_log: list[dict]
    quality_feedback: dict[str, str]
    agent_status: dict[str, str]
    agent_errors: dict[str, str]
    supervisor_llm_disabled: bool


def macro_retry_allowed(state: GraphState) -> bool:
    if state.get("agent_status", {}).get("macro") in ("partial", "no_data"):
        return False
    if ("news_collection" in state or "macro_news_collection" in state
            or state.get("require_cross_collection") is True):
        try:
            metadata = state["news_collection"]
            return (
                validate_news_collection(state.get("news_data"), metadata) == "success"
                and state.get("macro_news_collection") == metadata
            )
        except (ValueError, TypeError, KeyError, OverflowError):
            return False
    return True


def get_available_agents(state: GraphState) -> list[str]:
    attempts = state.get("agent_attempts", {})
    statuses = state.get("agent_status", {})
    available = []
    for agent in AGENTS:
        count = attempts.get(agent, 0)
        if count >= AGENT_MAX_ATTEMPTS[agent]:
            continue
        if count > 0:
            if agent == "interest" and statuses.get(agent) == "no_data":
                continue
            if agent == "macro" and not macro_retry_allowed(state):
                continue
        available.append(agent)
    return available


def get_pending_agents(state: GraphState) -> list[str]:
    attempts = state.get("agent_attempts", {})
    return [agent for agent in AGENTS if attempts.get(agent, 0) == 0]


def get_quality_issues(state: GraphState) -> dict[str, str]:
    attempts = state.get("agent_attempts", {})
    statuses = state.get("agent_status", {})
    errors = state.get("agent_errors", {})
    issues = {}

    for agent in AGENTS:
        if attempts.get(agent, 0) == 0:
            continue

        status = statuses.get(agent)
        analysis = state.get(f"{agent}_analysis", "")
        error = errors.get(agent, "")
        if status in ("fallback", "error", "partial", "no_data"):
            detail = error or "원인을 확인할 수 없습니다."
            issues[agent] = f"Agent 실행 상태: {status}. 원인: {detail}"
        elif status != "success":
            issues[agent] = (
                f"{agent.capitalize()} Agent 실행 상태가 유효하지 않습니다: {status}"
            )
        elif not isinstance(error, str) or error != "":
            issues[agent] = "성공 상태와 오류 정보가 일치하지 않습니다."
        elif not isinstance(analysis, str) or not analysis.strip():
            issues[agent] = "분석 결과가 비어 있습니다."

    return issues


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Supervisor 응답에 중복 JSON 키가 있습니다.")
        result[key] = value
    return result


def _reject_json_constant(value):
    raise ValueError("Supervisor 응답에 비표준 JSON 숫자가 있습니다.")


def call_supervisor_llm(context: dict) -> dict:
    prompt = (
        "당신은 FinSight 금융 분석 Supervisor입니다.\n"
        "분석 상태를 검토하고 다음 Agent를 결정하세요.\n"
        "allowed_decisions에 포함된 값만 선택할 수 있습니다.\n"
        "pending_agents가 남아 있다면 반드시 그중 하나를 선택하세요.\n"
        "pending_agents가 없다면 기존 분석의 품질을 평가하세요.\n"
        "근거가 부족하거나 모순이 있으면 재분석 가능한 Agent를 선택하세요.\n"
        "Sector Agent는 결정론적 분석 모듈이며 최대 1회만 실행합니다.\n"
        "이미 실행된 Sector Agent의 재분석을 요청하지 마세요.\n"
        "Interest Agent는 최대 2회 실행하며 no_data 상태는 재실행하지 마세요.\n"
        "partial, no_data, error 상태를 정상 분석으로 해석하지 마세요.\n"
        "재분석할 수 없는 문제가 있다면 해당 상태를 그대로 인정하세요.\n"
        "뉴스 수집 제한은 같은 뉴스로 Macro를 다시 실행해도 복구되지 않습니다.\n"
        "정상 분석의 단순 반복이나 표현 수정만을 위한 재분석은 요청하지 마세요.\n"
        "추가 분석이 불필요하거나 불가능하면 next_agent를 summary로 지정하세요.\n"
        "재분석 요청 시 reason에 부족한 근거를 구체적으로 작성하세요.\n"
        "시장 데이터가 없으면 숫자를 만들어 내지 마세요.\n"
        "매수나 매도를 실행하지 마세요.\n"
        'JSON 형식: {"next_agent": "macro", "reason": "선택 근거"}\n'
        f"상태:\n{json.dumps(context, ensure_ascii=False, default=str)}"
    )
    response = generate_content(
        agent_name="Supervisor",
        model=SUPERVISOR_MODEL,
        prompt=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json", temperature=0,
        ),
        policy=SUPERVISOR_POLICY,
    )
    candidates = getattr(response, "candidates", None)
    if not candidates or len(candidates) != 1:
        raise ValueError("Supervisor 응답 후보가 유효하지 않습니다.")
    finish = getattr(candidates[0], "finish_reason", None)
    if getattr(finish, "name", finish) != "STOP":
        raise ValueError("Supervisor 응답이 정상 종료되지 않았습니다.")
    text = getattr(response, "text", None)
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Supervisor 응답이 비어 있습니다.")
    decision = json.loads(text.strip(), object_pairs_hook=_unique_json_object,
                          parse_constant=_reject_json_constant)
    if not isinstance(decision, dict):
        raise ValueError("Supervisor 응답이 JSON 객체가 아닙니다.")
    return decision


def choose_next_agent(
    state: GraphState,
    available: list[str],
    pending: list[str],
    issues: dict[str, str],
) -> tuple[str, str, str]:
    eligible = get_available_agents(state)
    available = [agent for agent in available if agent in eligible]
    pending = [agent for agent in pending if agent in available]

    if pending:
        fallback = pending[0]
    elif issues:
        fallback = next(
            (agent for agent in AGENTS if agent in issues and agent in available),
            "summary",
        )
    else:
        fallback = "summary"

    allowed = pending if pending else available + ["summary"]
    news_data = state.get("news_data")
    market_data = state.get("market_data")
    context = {
        "news_count": len(news_data) if isinstance(news_data, list) else 0,
        "market_count": len(market_data) if isinstance(market_data, list) else 0,
        "analyses": {
            agent: str(state.get(f"{agent}_analysis", ""))[:2000]
            for agent in AGENTS
        },
        "agent_attempts": state.get("agent_attempts", {}),
        "agent_max_attempts": AGENT_MAX_ATTEMPTS.copy(),
        "agent_status": state.get("agent_status", {}),
        "available_agents": available,
        "pending_agents": pending,
        "quality_issues": issues,
        "allowed_decisions": allowed,
    }
    try:
        decision = call_supervisor_llm(context)
        selected = decision.get("next_agent")
        reason = decision.get("reason", "")
        if not isinstance(selected, str) or selected not in allowed:
            raise ValueError(f"허용되지 않은 Agent 선택: {selected}")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Supervisor 선택 이유가 비어 있습니다.")
        return selected, reason.strip()[:500], "llm"
    except Exception as error:
        print(f"[WARNING] Supervisor 판단 실패: {error}")
        return fallback, f"Fallback 실행: {type(error).__name__}", "fallback"


def supervisor_node(state: GraphState) -> dict:
    available = get_available_agents(state)
    pending = get_pending_agents(state)
    issues = get_quality_issues(state)
    retryable_issues = {
        agent: message for agent, message in issues.items() if agent in available
    }

    if not available:
        selected = "summary"
        reason = "재실행 가능한 Agent 없음 (실행 한도 또는 재시도 제외 상태)"
        source = "system"
    elif pending:
        selected = pending[0]
        reason = "필수 Agent 순차 실행"
        source = "system"
    elif retryable_issues:
        selected = next(agent for agent in AGENTS if agent in retryable_issues)
        reason = f"실패/누락 결과 재분석: {retryable_issues[selected]}"
        source = "system"
    elif ("news_collection" in state or "macro_news_collection" in state
          or state.get("require_cross_collection") is True) and not macro_retry_allowed(state):
        selected = "summary"
        reason = "현재 뉴스 수집 제한은 재분석으로 복구할 수 없어 품질 평가 생략"
        source = "system"
    elif state.get("supervisor_llm_disabled", False):
        selected = "summary"
        reason = "이번 실행의 Supervisor LLM 장애로 품질 평가 생략"
        source = "fallback"
    else:
        selected, reason, source = choose_next_agent(state, available, pending, issues)

    attempts = dict(state.get("agent_attempts", {}))
    if selected in AGENTS:
        attempts[selected] = attempts.get(selected, 0) + 1
    log = list(state.get("routing_log", []))
    log.append({
        "agent": selected,
        "reason": reason,
        "source": source,
        "attempt": attempts.get(selected, 0),
    })
    feedback = dict(issues)
    if selected in AGENTS and selected not in feedback and attempts[selected] > 1:
        feedback[selected] = reason
    return {
        "next_agent": selected,
        "supervisor_reason": reason,
        "decision_source": source,
        "agent_attempts": attempts,
        "routing_log": log,
        "quality_feedback": feedback,
        "supervisor_llm_disabled": (
            state.get("supervisor_llm_disabled", False) or source == "fallback"
        ),
    }
