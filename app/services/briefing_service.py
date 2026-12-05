import json
import logging

from app.collectors.market_collector import get_watchlist_summaries
from app.collectors.market_interest_collector import collect_market_interest
from app.collectors.news_collector import get_all_news
from app.db.database import Base, SessionLocal, engine
from app.db.models import Briefing
from app.graph.briefing_graph import briefing_graph
from app.services.email_service import send_briefing_email


logger = logging.getLogger(__name__)

Base.metadata.create_all(bind=engine)


def build_extra_tickers_from_interest_candidates(
    candidates: list[dict],
    limit: int = 5,
) -> dict[str, str]:
    extra_tickers = {}

    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        ticker = candidate.get("ticker")
        name = candidate.get("name")

        if not isinstance(ticker, str) or not isinstance(name, str):
            continue

        extra_tickers[ticker] = name

        if len(extra_tickers) >= limit:
            break

    return extra_tickers


def create_briefing_data() -> dict:
    news_data = get_all_news()

    try:
        interest_collection = collect_market_interest(news_data=news_data)
        if not isinstance(interest_collection, dict):
            raise ValueError("Interest 수집 결과 형식 오류")
        if not isinstance(interest_collection.get("candidates"), list):
            raise ValueError("Interest 후보 목록 형식 오류")
        if interest_collection.get("status") not in ("success", "partial", "no_data", "error"):
            raise ValueError("Interest 수집 상태 오류")
        if not isinstance(interest_collection.get("error"), str):
            raise ValueError("Interest 수집 오류 정보 형식 오류")
    except Exception as exc:
        logger.exception("초기 Interest 수집 실패")
        interest_collection = {
            "candidates": [],
            "status": "error",
            "error": f"초기 Interest 수집 실패: {type(exc).__name__}",
        }

    interest_candidates = (
        interest_collection["candidates"]
        if interest_collection["status"] in ("success", "partial")
        else []
    )

    extra_tickers = build_extra_tickers_from_interest_candidates(
        interest_candidates,
        limit=5,
    )

    market_data = get_watchlist_summaries(
        news_data=news_data,
        extra_tickers=extra_tickers,
        max_count=15,
    )

    return {
        "market_data": market_data,
        "news_data": news_data,
        "prefetched_interest": interest_collection,
    }


def save_briefing(
    briefing_data: dict,
    graph_result: dict,
) -> Briefing:
    db = SessionLocal()

    briefing = Briefing(
        market_data=json.dumps(
            briefing_data["market_data"],
            ensure_ascii=False,
        ),
        news_data=json.dumps(
            briefing_data["news_data"],
            ensure_ascii=False,
        ),
        macro_analysis=graph_result["macro_analysis"],
        sector_analysis=graph_result["sector_analysis"],
        interest_analysis=graph_result["interest_analysis"],
        ai_summary=graph_result["final_summary"],
    )

    db.add(briefing)
    db.commit()
    db.refresh(briefing)
    db.close()

    return briefing


def format_market_data(market_data: list[dict]) -> str:
    output = []

    for stock in market_data:
        output.append(
            f"- {stock['name']}({stock['ticker']}): "
            f"현재가 {stock['current_price']:,}원 / "
            f"1개월 {stock['month_return']}% / "
            f"3개월 {stock['three_month_return']}% / "
            f"1년 {stock['year_return']}%"
        )

    return "\n".join(output)


def format_news_data(news_data: list[dict]) -> str:
    output = []

    for news in news_data:
        output.append(
            f"- [{news['source']}] {news['title']}\n"
            f"  {news['link']}"
        )

    return "\n".join(output)


def format_briefing_data(briefing_data: dict) -> str:
    output = []

    output.append("=" * 60)
    output.append("FinSight 브리핑 데이터")
    output.append("=" * 60)

    output.append("\n[시장 데이터]")
    output.append(format_market_data(briefing_data["market_data"]))

    output.append("\n[뉴스 데이터]")
    output.append(format_news_data(briefing_data["news_data"]))

    return "\n".join(output)


def build_email_body(
    briefing_data: dict,
    graph_result: dict,
    saved_briefing: Briefing,
) -> str:
    return f"""
[FinSight Daily Briefing]

브리핑 ID: {saved_briefing.id}

==============================
AI 시장 브리핑
==============================

{graph_result["final_summary"]}

==============================
Macro Agent 분석
==============================

{graph_result["macro_analysis"]}

==============================
Sector Agent 분석
==============================

{graph_result["sector_analysis"]}

==============================
Interest Agent 분석
==============================

{graph_result["interest_analysis"]}

==============================
시장 데이터
==============================

{format_market_data(briefing_data["market_data"])}

==============================
주요 뉴스
==============================

{format_news_data(briefing_data["news_data"])}
""".strip()


if __name__ == "__main__":
    briefing_data = create_briefing_data()

    print(format_briefing_data(briefing_data))

    print("\n" + "=" * 60)
    print("LangGraph 실행")
    print("=" * 60)

    result = briefing_graph.invoke(
        {
            "news_data": briefing_data["news_data"],
            "market_data": briefing_data["market_data"],
            "prefetched_interest": briefing_data["prefetched_interest"],
        }
    )

    print("\n" + "=" * 60)
    print("Macro Agent 결과")
    print("=" * 60)
    print(result["macro_analysis"])

    print("\n" + "=" * 60)
    print("Sector Agent 결과")
    print("=" * 60)
    print(result["sector_analysis"])

    print("\n" + "=" * 60)
    print("Interest Agent 결과")
    print("=" * 60)
    print(result["interest_analysis"])

    saved_briefing = save_briefing(
        briefing_data,
        result,
    )

    email_body = build_email_body(
        briefing_data,
        result,
        saved_briefing,
    )

    send_briefing_email(
        subject="FinSight Daily Briefing",
        body=email_body,
    )

    print("\n" + "=" * 60)
    print("AI 시장 브리핑")
    print("=" * 60)
    print(result["final_summary"])

    print("\n" + "=" * 60)
    print("DB 저장 완료")
    print("=" * 60)
    print(f"저장된 브리핑 ID: {saved_briefing.id}")

    print("\n" + "=" * 60)
    print("이메일 발송 완료")
    print("=" * 60)
