
from langgraph.graph import END, StateGraph

from app.agents.decision_agent import make_decision
from app.agents.interest_agent import analyze_market_interest
from app.agents.macro_agent import analyze_macro_with_status
from app.agents.sector_agent import analyze_sector_with_status
from app.agents.summary_agent import create_final_summary
from app.agents.supervisor_agent import GraphState, supervisor_node
from app.collectors.market_interest_collector import (
    get_market_interest_candidates,
)


class DecisionGraphState(GraphState, total=False):
    sector_data: dict | None
    decision: dict
    research_result: dict
    trade_proposal: dict


def route_from_supervisor(state):
    return state["next_agent"]


def macro_node(state):
    result = analyze_macro_with_status(
        state.get("news_data", []),
        feedback=state.get(
            "quality_feedback", {}
        ).get("macro", ""),
    )

    statuses = dict(state.get("agent_status", {}))
    errors = dict(state.get("agent_errors", {}))

    statuses["macro"] = result["status"]
    errors["macro"] = result["error"]

    return {
        "macro_analysis": result["analysis"],
        "agent_status": statuses,
        "agent_errors": errors,
    }


def sector_node(state):
    result = analyze_sector_with_status(
        state.get("market_data", [])
    )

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
    candidates = get_market_interest_candidates(
        state.get("news_data", [])
    )

    analysis = analyze_market_interest(candidates)

    statuses = dict(state.get("agent_status", {}))

    statuses["interest"] = (
        "success"
        if isinstance(analysis, str) and analysis.strip()
        else "error"
    )

    errors = dict(state.get("agent_errors", {}))

    errors["interest"] = (
        ""
        if statuses["interest"] == "success"
        else "분석 결과가 비어 있습니다."
    )

    return {
        "interest_candidates": candidates,
        "interest_analysis": analysis,
        "agent_status": statuses,
        "agent_errors": errors,
    }


def decision_node(state):
    return {
        "decision": make_decision(state)
    }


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
            "news_count": len(
                state.get("news_data") or []
            ),
            "market_count": len(
                state.get("market_data") or []
            ),
            "interest_count": len(
                state.get("interest_candidates") or []
            ),
        }
    }


def proposal_node(state):
    decision = state["decision"]
    ticker = decision["ticker"]

    matches = [
        item
        for item in state.get("market_data", [])
        if isinstance(item, dict)
        and str(item.get("ticker")) == ticker
    ]

    if len(matches) != 1:
        return {
            "trade_proposal": {
                "status": "rejected",
                "reason": "종목 데이터 검증 실패",
            }
        }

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
    return {
        "final_summary": create_final_summary(
            state.get("macro_analysis", ""),
            state.get("sector_analysis", ""),
            state.get("interest_analysis", ""),
            decision=state.get("decision"),
            research_result=state.get("research_result"),
            trade_proposal=state.get("trade_proposal"),
        )
    }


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
    "supervisor",
    route_from_supervisor,
    {
        "macro": "macro",
        "sector": "sector",
        "interest": "interest",
        "summary": "decision",
    },
)

graph.add_edge("macro", "supervisor")
graph.add_edge("sector", "supervisor")
graph.add_edge("interest", "supervisor")

graph.add_conditional_edges(
    "decision",
    route_from_decision,
    {
        "research": "research",
        "proposal": "proposal",
        "summary": "summary",
    },
)

graph.add_edge("research", "summary")
graph.add_edge("proposal", "summary")

graph.add_edge("summary", END)

briefing_graph = graph.compile()
