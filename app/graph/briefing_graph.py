from copy import deepcopy

from langgraph.graph import END, StateGraph
from app.utils.news_collection import validate_news_collection
from app.utils.cross_collection import cross_collection_required, validate_cross_collection

from app.agents.decision_agent import make_decision, revalidate_trade_proposal
from app.agents.interest_agent import ERROR_NOTICE, analyze_interest_with_status
from app.agents.macro_agent import analyze_macro_with_status
from app.agents.sector_agent import analyze_sector_with_status
from app.agents.summary_agent import create_final_summary_with_status
from app.agents.supervisor_agent import GraphState, supervisor_node
from app.collectors.market_interest_collector import collect_market_interest


class DecisionGraphState(GraphState, total=False):
    summary_commentary: str
    summary_status: str
    summary_error: str
    summary_error_status: int | None
    summary_elapsed_seconds: float
    summary_model: str
    require_cross_collection: bool
    interest_collection: dict | None
    cross_collection: dict
    prefetched_interest: dict | None
    market_collection: dict
    news_collection: dict
    macro_news_collection: dict | None
    sector_data: dict | None
    interest_data: dict | None
    decision: dict
    research_result: dict
    trade_proposal: dict


def route_from_supervisor(state):
    return state["next_agent"]


def macro_node(state):
    news = state.get("news_data", [])
    feedback = state.get("quality_feedback", {}).get("macro", "")
    checked = {}
    if "news_collection" not in state and "macro_news_collection" not in state:
        result = analyze_macro_with_status(news, feedback=feedback)
    else:
        metadata = state.get("news_collection")
        try:
            collection_status = validate_news_collection(news, metadata)
        except (ValueError, TypeError, KeyError, OverflowError):
            result = {"status": "error", "error": "뉴스 수집 정보 검증 실패", "analysis": "[Macro Agent 분석 실패] 뉴스 수집 정보를 검증할 수 없습니다."}
            checked = {"macro_news_collection": None}
        else:
            checked = {"macro_news_collection": deepcopy(metadata)}
            if collection_status in ("error", "no_data"):
                result = {"status": collection_status, "error": metadata["error"], "analysis": f"[Macro Agent 뉴스 수집 제한] {metadata['error']}"}
            else:
                result = analyze_macro_with_status(news, feedback=feedback)
                if collection_status == "partial":
                    result = {
                        **result,
                        "status": "partial" if result["status"] == "success" else result["status"],
                        "error": "; ".join(filter(None, (metadata["error"], result["error"]))),
                        "analysis": f"[Macro Agent 부분 분석] {metadata['error']}\n" + result["analysis"],
                    }
    statuses = dict(state.get("agent_status", {}))
    errors = dict(state.get("agent_errors", {}))
    statuses["macro"] = result["status"]
    errors["macro"] = result["error"]
    return {
        "macro_analysis": result["analysis"],
        "agent_status": statuses,
        "agent_errors": errors,
        **checked,
    }


def sector_node(state):
    if "market_collection" in state:
        result = analyze_sector_with_status(state.get("market_data", []), collection=state["market_collection"])
    else:
        result = analyze_sector_with_status(state.get("market_data", []))
    statuses = dict(state.get("agent_status", {}))
    errors = dict(state.get("agent_errors", {}))
    statuses["sector"] = result["status"]
    errors["sector"] = result["error"]
    return {
        "sector_analysis": result["analysis"],
        "sector_data": result["sector_data"],
        "agent_status": statuses,
        "agent_errors": errors,
    }


def interest_node(state):
    final_collection = None
    statuses = dict(state.get("agent_status", {}))
    errors = dict(state.get("agent_errors", {}))
    try:
        prefetched = state.get("prefetched_interest")
        attempt = state.get("agent_attempts", {}).get("interest", 1)
        if prefetched is not None and attempt <= 1:
            collection = prefetched
        else:
            collection = collect_market_interest(state.get("news_data", []))
        final_collection = deepcopy(collection)
        result = analyze_interest_with_status(
            collection["candidates"],
            collection_status=collection["status"],
            collection_error=collection["error"],
        )
        status = result["status"]
        analysis = result["analysis"]
        error = result["error"]
        data = result["interest_data"]
        if status not in ("success", "partial", "no_data", "error"):
            raise ValueError("유효하지 않은 Interest 상태")
        if not isinstance(analysis, str) or not analysis.strip():
            raise ValueError("Interest 분석 결과가 비어 있습니다.")
        if not isinstance(error, str):
            raise ValueError("Interest 오류 정보 형식이 잘못되었습니다.")
        candidates = []
        if status in ("success", "partial"):
            if not isinstance(data, dict) or not isinstance(data.get("candidates"), list) or not data["candidates"]:
                raise ValueError("검증된 관심 종목이 없습니다.")
            candidates = data["candidates"]
        elif status == "error":
            data = None
    except Exception as exc:
        final_collection = None
        status = "error"
        analysis = ERROR_NOTICE
        error = f"Interest 연동 실패: {type(exc).__name__}"
        data = None
        candidates = []
    statuses["interest"] = status
    errors["interest"] = error
    return {
        "prefetched_interest": None,
        **({"interest_collection": final_collection} if cross_collection_required(state) else {}),
        "interest_candidates": candidates,
        "interest_analysis": analysis,
        "interest_data": data,
        "agent_status": statuses,
        "agent_errors": errors,
    }


def decision_node(state):
    checked = {"cross_collection": validate_cross_collection(state)} if cross_collection_required(state) else {}
    return {"decision": make_decision(state), **checked}


def route_from_decision(state):
    action = state["decision"]["action"]
    if action == "RESEARCH":
        return "research"
    if action == "PROPOSE_TRADE":
        return "proposal"
    return "summary"


def research_node(state):
    return {
        "research_result": {
            "status": "reviewed",
            "note": (
                "기존 수집 데이터의 존재 여부만 "
                "재확인했습니다. "
                "신규 외부 조사는 수행하지 않았습니다."
            ),
            "news_count": len(state.get("news_data") or []),
            "market_count": len(state.get("market_data") or []),
            "interest_count": len(state.get("interest_candidates") or []),
        }
    }


def proposal_node(state):
    decision = revalidate_trade_proposal(state)
    if decision["action"] != "PROPOSE_TRADE":
        return {"trade_proposal": {"status": "rejected", "reason": decision["reason"]}}
    ticker = decision["ticker"]
    return {
        "trade_proposal": {
            "status": "awaiting_approval",
            "ticker": ticker,
            "side": decision["side"],
            "reason": decision["reason"],
            "evidence": decision["evidence"],
            "quantity": None,
            "executed": False,
            "note": (
                "제안 기록만 생성했습니다. "
                "승인·주문 실행 기능은 연결되지 않았습니다."
            ),
        }
    }


def summary_node(state):
    result = create_final_summary_with_status(
        state.get("macro_analysis", ""),
        state.get("sector_analysis", ""),
        state.get("interest_analysis", ""),
        decision=state.get("decision"),
        research_result=state.get("research_result"),
        trade_proposal=state.get("trade_proposal"),
    )
    summary = result["final_summary"]
    if "news_collection" in state or "macro_news_collection" in state:
        try:
            metadata = state["news_collection"]
            status = validate_news_collection(state.get("news_data"), metadata)
            warning = metadata["error"] if status != "success" else ""
        except (ValueError, TypeError, KeyError, OverflowError):
            warning = "뉴스 수집 정보 검증 실패"
        if warning:
            summary = f"[뉴스 수집 제한] {warning}\n\n" + summary
    if cross_collection_required(state):
        check = validate_cross_collection(state)
        if check["status"] != "success":
            summary = "[통합 수집 제한] " + "; ".join(check["issues"]) + "\n\n" + summary
        return {**result, "final_summary": summary, "cross_collection": check}
    return {**result, "final_summary": summary}


graph = StateGraph(DecisionGraphState)
graph.add_node("supervisor", supervisor_node)
graph.add_node("macro", macro_node)
graph.add_node("sector", sector_node)
graph.add_node("interest", interest_node)
graph.add_node("decision", decision_node)
graph.add_node("research", research_node)
graph.add_node("proposal", proposal_node)
graph.add_node("summary", summary_node)
graph.set_entry_point("supervisor")
graph.add_conditional_edges(
    "supervisor", route_from_supervisor,
    {"macro": "macro", "sector": "sector", "interest": "interest", "summary": "decision"},
)
graph.add_edge("macro", "supervisor")
graph.add_edge("sector", "supervisor")
graph.add_edge("interest", "supervisor")
graph.add_conditional_edges(
    "decision", route_from_decision,
    {"research": "research", "proposal": "proposal", "summary": "summary"},
)
graph.add_edge("research", "summary")
graph.add_edge("proposal", "summary")
graph.add_edge("summary", END)
briefing_graph = graph.compile()
