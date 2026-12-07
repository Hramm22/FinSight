from copy import deepcopy


GRAPH_METADATA_FIELDS = (
    "macro_news_collection",
    "interest_collection",
    "cross_collection",
    "sector_data",
    "interest_data",
    "interest_candidates",
    "agent_status",
    "agent_errors",
    "agent_attempts",
    "routing_log",
    "decision_source",
    "decision",
    "research_result",
    "trade_proposal",
    "summary_commentary",
    "summary_status",
    "summary_error",
    "summary_error_status",
    "summary_elapsed_seconds",
    "summary_model",
)
INPUT_METADATA_FIELDS = (
    "require_cross_collection",
    "market_collection",
    "news_collection",
)
BRIEFING_METADATA_FIELDS = INPUT_METADATA_FIELDS + GRAPH_METADATA_FIELDS
ANALYSIS_FIELDS = (
    "macro_analysis",
    "sector_analysis",
    "interest_analysis",
    "final_summary",
)


def select_briefing_metadata(result: dict) -> dict:
    return {
        key: deepcopy(result[key])
        for key in BRIEFING_METADATA_FIELDS
        if key in result
    }


def build_briefing_payload(briefing_data: dict, graph_result: dict) -> dict:
    payload = {
        "market_data": deepcopy(briefing_data["market_data"]),
        "news_data": deepcopy(briefing_data["news_data"]),
        **{key: graph_result.get(key, "") for key in ANALYSIS_FIELDS},
        **{
            key: deepcopy(briefing_data[key])
            for key in INPUT_METADATA_FIELDS
            if key in briefing_data
        },
        **{
            key: deepcopy(graph_result[key])
            for key in GRAPH_METADATA_FIELDS
            if key in graph_result
        },
    }
    return payload
