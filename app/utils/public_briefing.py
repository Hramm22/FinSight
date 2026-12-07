from copy import deepcopy


PUBLIC_ERROR = "세부 오류는 서버 로그를 확인해 주세요."
SAFE_ROUTE_REASONS = {
    "완료", "필수 Agent 순차 실행",
    "재실행 가능한 Agent 없음 (실행 한도 또는 재시도 제외 상태)",
}


def public_briefing(payload: dict) -> dict:
    result = deepcopy(payload)
    raw_messages = set()

    def mask(value):
        if isinstance(value, str) and value:
            raw_messages.add(value)
            return PUBLIC_ERROR
        if value is None or value == "":
            return value
        return PUBLIC_ERROR

    def sanitize(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "agent_errors" and isinstance(value, dict):
                    node[key] = {agent: mask(error) for agent, error in value.items()}
                elif key == "error":
                    node[key] = mask(value)
                elif key == "issues" and isinstance(value, list):
                    node[key] = [mask(issue) for issue in value]
                elif key == "failures" and isinstance(value, list):
                    for failure in value:
                        if isinstance(failure, dict) and "reason" in failure:
                            failure["reason"] = mask(failure["reason"])
                    sanitize(value)
                else:
                    sanitize(value)
        elif isinstance(node, list):
            for item in node:
                sanitize(item)

    # Do not rewrite market data, news or trade evidence; only diagnostic metadata.
    for key in ("agent_errors", "news_collection", "macro_news_collection",
                "market_collection", "interest_collection", "sector_data",
                "interest_data"):
        if key in result:
            wrapper = {key: result[key]}
            sanitize(wrapper)
            result[key] = wrapper[key]
    for entry in result.get("routing_log") or []:
        if isinstance(entry, dict) and "reason" in entry:
            reason = entry["reason"]
            if not isinstance(reason, str) or reason not in SAFE_ROUTE_REASONS:
                entry["reason"] = "Agent 실행 경로 기록"
    # Analysis formatters may embed a collector's diagnostic string verbatim.
    for key in ("macro_analysis", "sector_analysis", "interest_analysis",
                "ai_summary", "summary_commentary"):
        value = result.get(key)
        if isinstance(value, str):
            for message in sorted(raw_messages, key=lambda item: (-len(item), item)):
                if message:
                    value = value.replace(message, PUBLIC_ERROR)
            result[key] = value
    return result
