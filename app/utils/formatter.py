import re


DISCLAIMER = (
    "본 브리핑은 투자 참고용 정보이며, "
    "최종 투자 판단은 사용자에게 있습니다."
)

EMPTY_STOCK_LINES = {
    "확인된 종목은 없습니다.",
    "확인된 종목이 없습니다.",
    "해당 종목 없음",
}

SECTOR_HEADINGS = (
    "강세 흐름",
    "긍정 관찰",
    "중립 흐름",
    "주의 관찰",
    "약세 흐름",
)

MACRO_FALLBACK_HEADER = "[Macro Agent 분석 실패]"

MACRO_NO_DATA_NOTICE = (
    "분석할 뉴스가 없어 Macro Agent 분석을 수행하지 못했습니다."
)

MACRO_FLOW_PATTERN = re.compile(
    r"^(?:[1-3]\ufe0f?\u20e3\s+)?시장 흐름:\s*(.+)$"
)

SECTOR_NO_DATA_NOTICE = (
    "[Sector Agent 데이터 부족] "
    "분석할 시장 데이터가 없습니다."
)

SECTOR_ERROR_NOTICE = (
    "[Sector Agent 분석 실패] "
    "유효한 시장 데이터를 분석하지 못했습니다."
)

SECTOR_PARTIAL_NOTICE = (
    "[Sector Agent 부분 분석] "
    "일부 종목 데이터의 검증에 실패했습니다."
)

SECTOR_STATUS_NOTICES = {
    SECTOR_NO_DATA_NOTICE,
    SECTOR_ERROR_NOTICE,
    SECTOR_PARTIAL_NOTICE,
}

SECTOR_PARTIAL_COUNT_PATTERN = re.compile(
    r"입력 [0-9]+개 / "
    r"분석 성공 [0-9]+개 / "
    r"검증 실패 [0-9]+개"
)

SECTOR_ERROR_COUNT_PATTERN = re.compile(
    r"입력 [0-9]+개 / "
    r"검증 실패 [0-9]+개"
)


def _clean_line(line: str) -> str:
    return line.strip()


def _is_empty_stock_line(line: str) -> bool:
    return line.removeprefix("- ").strip() in EMPTY_STOCK_LINES


def _extract_stock_name_from_line(line: str) -> str:
    line = line.removeprefix("- ").strip()

    if ":" in line:
        return line.split(":", 1)[0].strip()

    if "는 " in line:
        return line.split("는 ", 1)[0].strip()

    if "은 " in line:
        return line.split("은 ", 1)[0].strip()

    return line


def format_macro_compact(macro_analysis: str) -> str:
    analysis = macro_analysis.strip()

    if analysis.startswith(MACRO_FALLBACK_HEADER):
        return analysis.removeprefix(
            MACRO_FALLBACK_HEADER
        ).strip()

    if analysis == MACRO_NO_DATA_NOTICE:
        return analysis

    flows = []

    for raw in analysis.splitlines():
        line = _clean_line(raw)

        match = MACRO_FLOW_PATTERN.fullmatch(line)
        if not match:
            continue

        item = match.group(1).strip()

        if item and item not in flows:
            flows.append(item)

    if not flows:
        return "확인된 주요 시장 흐름이 없습니다."

    return "\n".join(
        f"{index}. {flow}"
        for index, flow in enumerate(flows[:3], 1)
    )


def _extract_sector_status(
    sector_analysis: str,
) -> tuple[str, str]:
    lines = [
        _clean_line(raw)
        for raw in sector_analysis.splitlines()
        if raw.strip()
    ]

    for index, line in enumerate(lines):
        if line in SECTOR_HEADINGS:
            break

        if line not in SECTOR_STATUS_NOTICES:
            continue

        notice = line
        count_line = ""

        if index + 1 < len(lines):
            candidate = lines[index + 1]

            if (
                notice == SECTOR_PARTIAL_NOTICE
                and SECTOR_PARTIAL_COUNT_PATTERN.fullmatch(
                    candidate
                )
            ):
                count_line = candidate

            elif (
                notice == SECTOR_ERROR_NOTICE
                and SECTOR_ERROR_COUNT_PATTERN.fullmatch(
                    candidate
                )
            ):
                count_line = candidate

        return notice, count_line

    return "", ""


def format_sector_compact(sector_analysis: str) -> str:
    notice, count_line = _extract_sector_status(
        sector_analysis
    )

    status_lines = [
        line
        for line in (notice, count_line)
        if line
    ]

    if notice in (
        SECTOR_NO_DATA_NOTICE,
        SECTOR_ERROR_NOTICE,
    ):
        return "\n".join(status_lines)

    sections = {
        heading: []
        for heading in SECTOR_HEADINGS
    }

    current = None

    for raw in sector_analysis.splitlines():
        line = _clean_line(raw)

        if line in sections:
            current = line
            continue

        if line in (
            "종합",
            "Sector Agent 코멘트",
        ):
            current = None
            continue

        if not line:
            continue

        if current is not None and line.startswith("- "):
            if _is_empty_stock_line(line):
                continue

            entry = line[2:].strip()

            if entry and entry not in sections[current]:
                sections[current].append(entry)

    active = [
        (heading, items)
        for heading, items in sections.items()
        if items
    ]

    if not active:
        if status_lines:
            return "\n".join(status_lines)

        return "분석 가능한 종목이 없습니다."

    output = status_lines.copy()

    if output:
        output.append("")

    for heading, items in active:
        output.append(f"■ {heading} ({len(items)}개)")
        output.extend(f"  • {item}" for item in items)
        output.append("")

    return "\n".join(output).strip()


INTEREST_NO_DATA_NOTICE = (
    "[Interest Agent 데이터 부족] 확인된 관심 후보 종목은 없습니다."
)
INTEREST_PARTIAL_NOTICE = (
    "[Interest Agent 부분 분석] 일부 관심 종목 데이터가 불완전합니다."
)
INTEREST_ERROR_NOTICE = (
    "[Interest Agent 분석 실패] 유효한 관심 종목 데이터를 분석하지 못했습니다."
)
INTEREST_STATUS_NOTICES = {
    INTEREST_NO_DATA_NOTICE,
    INTEREST_PARTIAL_NOTICE,
    INTEREST_ERROR_NOTICE,
}
INTEREST_PARTIAL_COUNT_PATTERN = re.compile(
    r"입력 [0-9]+개 / 분석 성공 [0-9]+개 / "
    r"검증 실패 [0-9]+개 / 시세 미확인 [0-9]+개"
)
INTEREST_RANK_PATTERN = re.compile(r"^([①②③④⑤])\s+(.+)$")


def _extract_interest_status(lines: list[str]) -> tuple[str, str]:
    for index, line in enumerate(lines):
        if INTEREST_RANK_PATTERN.fullmatch(line) or line == "종합":
            break

        if line not in INTEREST_STATUS_NOTICES:
            continue

        count_line = ""
        if line == INTEREST_PARTIAL_NOTICE and index + 1 < len(lines):
            candidate = lines[index + 1]
            if INTEREST_PARTIAL_COUNT_PATTERN.fullmatch(candidate):
                count_line = candidate

        return line, count_line

    return "", ""


def format_interest_compact(interest_analysis: str) -> str:
    lines = [
        _clean_line(raw)
        for raw in interest_analysis.splitlines()
        if raw.strip()
    ]
    notice, count_line = _extract_interest_status(lines)
    status_lines = [line for line in (notice, count_line) if line]

    if notice in (INTEREST_NO_DATA_NOTICE, INTEREST_ERROR_NOTICE):
        return "\n".join(status_lines)

    candidates = []
    current = None

    for line in lines:
        if line == "종합":
            break

        match = INTEREST_RANK_PATTERN.fullmatch(line)

        if match:
            if current is not None:
                candidates.append(current)

            current = {
                "rank": match.group(1),
                "name": match.group(2),
                "type": "",
                "details": [],
            }
            continue

        if current is None:
            continue

        if line.startswith("구분:"):
            current["type"] = line.split(":", 1)[1].strip()

        elif line.startswith((
            "- 뉴스 언급:",
            "- 등락률:",
            "- 관심도 점수:",
            "- 거래일:",
        )):
            detail = line[2:].strip()
            if detail not in current["details"]:
                current["details"].append(detail)

    if current is not None:
        candidates.append(current)

    if not candidates:
        return "\n".join(status_lines) if status_lines else (
            "오늘 확인된 관심 후보 종목이 없습니다."
        )

    output = status_lines.copy()
    if output:
        output.append("")

    for item in candidates[:5]:
        output.append(f"{item['rank']} {item['name']}")

        if item["type"]:
            output.append(f"   {item['type']}")

        if item["details"]:
            output.append("   " + " | ".join(item["details"]))

        output.append("")

    return "\n".join(output).strip()


def format_decision_section(
    decision: dict | None,
    research_result: dict | None = None,
    trade_proposal: dict | None = None,
) -> str:
    if not isinstance(decision, dict):
        return "AI 판단 결과를 확인할 수 없습니다."

    action = decision.get("action", "NO_ACTION")

    reason = str(
        decision.get("reason")
        or "판단 근거가 제공되지 않았습니다."
    ).strip()

    labels = {
        "HOLD": "관망 (HOLD)",
        "RESEARCH": "추가 확인 필요 (RESEARCH)",
        "PROPOSE_TRADE": "모의거래 제안 (PROPOSE_TRADE)",
        "NO_ACTION": "조치 없음 (NO_ACTION)",
    }

    if action not in labels:
        return "AI 판단 상태를 확인할 수 없습니다."

    lines = [
        labels[action],
        f"근거: {reason}",
    ]

    if action == "RESEARCH":
        lines.append("추가 외부 조사는 아직 수행되지 않았습니다.")

        if (
            isinstance(research_result, dict)
            and research_result.get("status") == "reviewed"
        ):
            lines.append("기존 수집 데이터의 개수만 재확인했습니다.")

    elif action == "PROPOSE_TRADE":
        proposal = (
            trade_proposal
            if isinstance(trade_proposal, dict)
            else {}
        )

        if proposal.get("status") == "awaiting_approval":
            ticker = str(
                proposal.get("ticker") or "미확인"
            )

            side = {
                "BUY": "매수",
                "SELL": "매도",
            }.get(proposal.get("side"), "미확인")

            lines.append(f"대상: {ticker} / 방향: {side}")
            lines.append(
                "승인 대기 중인 제안입니다. 주문은 실행되지 않았습니다."
            )

        else:
            lines.append(
                "거래 제안은 검증을 통과하지 못했거나 생성되지 않았습니다."
            )

    return "\n".join(lines)


def format_final_briefing(
    macro_analysis: str,
    sector_analysis: str,
    interest_analysis: str,
    ai_summary: str,
    decision: dict | None = None,
    research_result: dict | None = None,
    trade_proposal: dict | None = None,
) -> str:
    macro = format_macro_compact(macro_analysis)
    sector = format_sector_compact(sector_analysis)
    interest = format_interest_compact(interest_analysis)

    summary = (
        ai_summary.strip()
        or "종합 요약을 생성하지 못했습니다."
    )

    decision_section = format_decision_section(
        decision,
        research_result,
        trade_proposal,
    )

    decision_block = (
        f"\n05  AI 판단\n{decision_section}\n"
        if decision is not None
        else ""
    )

    return f"""FinSight | AI 시장 브리핑
{'=' * 44}

01  오늘의 핵심 시장 흐름
{macro}

02  주요 종목 모멘텀
{sector}

03  관심 종목 TOP5
{interest}

04  AI 종합 요약
{summary}
{decision_block}
{'-' * 44}
※ {DISCLAIMER}"""
