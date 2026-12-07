from typing import Any
import logging

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from pydantic import BaseModel, ConfigDict, StrictStr

from app.db.database import SessionLocal
from app.db.models import Briefing
from app.db.briefing_metadata import decode_metadata, decode_record_list
from app.db.briefing_repository import persist_briefing

logger = logging.getLogger(__name__)
from app.graph.briefing_graph import briefing_graph
from app.services.briefing_service import create_briefing_data, analyze_briefing_data, build_email_body
from app.services.email_service import send_briefing_email, validate_recipient_email
from app.utils.briefing_payload import select_briefing_metadata
from app.utils.public_briefing import public_briefing


router = APIRouter(
    prefix="/briefings",
    tags=["Briefings"],
)


class BriefingRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipient_email: StrictStr | None = None


def parse_json_field(value: str | None) -> Any:
    """
    DB에 문자열 형태로 저장된 JSON 데이터를
    Python 객체로 변환합니다.
    """
    return decode_record_list(value)


def serialize_briefing(briefing: Briefing) -> dict:
    """
    DB Briefing 객체를 API 응답 형식으로 변환합니다.
    """
    return public_briefing({
        "id": briefing.id,
        "created_at": briefing.created_at,
        "market_data": parse_json_field(briefing.market_data),
        "news_data": parse_json_field(briefing.news_data),
        "macro_analysis": briefing.macro_analysis,
        "sector_analysis": briefing.sector_analysis,
        "interest_analysis": briefing.interest_analysis,
        "ai_summary": briefing.ai_summary,
        **decode_metadata(briefing.analysis_metadata),
    })


def generate_briefing_result() -> dict:
    """
    뉴스와 시장 데이터를 수집하고 LangGraph를 실행합니다.
    """
    return analyze_briefing_data(
        create_briefing_data(), invoke=briefing_graph.invoke,
    )


def save_briefing(result: dict) -> Briefing:
    """
    생성된 브리핑 결과를 DB에 저장합니다.
    """
    try:
        return persist_briefing(result, session_factory=SessionLocal)
    except (SQLAlchemyError, ValueError, TypeError) as exc:
        logger.exception("브리핑 저장 실패")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="브리핑 저장 중 오류가 발생했습니다.",
        ) from exc


@router.post(
    "/run",
    status_code=status.HTTP_201_CREATED,
    summary="새 브리핑 생성",
    description=(
        "뉴스와 시장 데이터를 수집하고 Multi-Agent 분석을 실행한 뒤 "
        "결과를 데이터베이스에 저장합니다."
    ),
)
def run_briefing(request: BriefingRunRequest | None = None):
    recipient = request.recipient_email if request is not None else None
    if recipient is not None:
        try:
            recipient = validate_recipient_email(recipient)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="수신 이메일 형식이 올바르지 않습니다.") from exc

    try:
        result = generate_briefing_result()
        saved_briefing = save_briefing(result)

        response = public_briefing({
            "message": "브리핑 생성 및 저장이 완료되었습니다.",
            "id": saved_briefing.id,
            "created_at": saved_briefing.created_at,
            "market_data": result["market_data"],
            "news_data": result["news_data"],
            "macro_analysis": result["macro_analysis"],
            "sector_analysis": result["sector_analysis"],
            "interest_analysis": result["interest_analysis"],
            "ai_summary": result["final_summary"],
            **select_briefing_metadata(result),
        })
        if recipient is not None:
            try:
                email_result = {**response, "final_summary": response["ai_summary"]}
                body = build_email_body(response, email_result, saved_briefing)
                send_briefing_email(
                    subject="FinSight Daily Briefing",
                    body=body,
                    recipient_email=recipient,
                )
                response["email_delivery"] = "submitted"
            except Exception as exc:
                logger.warning("이메일 발송 결과 미확인: briefing_id=%s type=%s", saved_briefing.id, type(exc).__name__)
                response["email_delivery"] = "unconfirmed"
        return response

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception("브리핑 생성 실패")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="브리핑 생성 중 오류가 발생했습니다.",
        ) from exc


@router.get(
    "",
    summary="브리핑 히스토리 조회",
    description="저장된 브리핑 목록을 최신순으로 조회합니다.",
)
def get_briefing_history(limit: int = 20):
    if limit < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="limit 값은 1 이상이어야 합니다.",
        )

    if limit > 100:
        limit = 100

    db = SessionLocal()

    try:
        briefings = (
            db.query(Briefing)
            .order_by(Briefing.id.desc())
            .limit(limit)
            .all()
        )

        return [
            {
                "id": briefing.id,
                "created_at": briefing.created_at,
            }
            for briefing in briefings
        ]

    except SQLAlchemyError as exc:
        logger.exception("브리핑 목록 조회 실패")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="브리핑 목록 조회 중 오류가 발생했습니다.",
        ) from exc

    finally:
        db.close()


@router.get(
    "/latest",
    summary="최신 브리핑 조회",
    description="가장 최근에 저장된 브리핑을 조회합니다.",
)
def get_latest_briefing():
    db = SessionLocal()

    try:
        briefing = (
            db.query(Briefing)
            .order_by(Briefing.id.desc())
            .first()
        )

        if not briefing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="저장된 브리핑이 없습니다.",
            )

        return serialize_briefing(briefing)

    except HTTPException:
        raise

    except (SQLAlchemyError, ValueError, TypeError) as exc:
        logger.exception("최신 브리핑 조회 실패")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="최신 브리핑 조회 중 오류가 발생했습니다.",
        ) from exc

    finally:
        db.close()


@router.get(
    "/{briefing_id}",
    summary="브리핑 상세 조회",
    description="브리핑 ID를 기준으로 저장된 상세 결과를 조회합니다.",
)
def get_briefing_by_id(briefing_id: int):
    db = SessionLocal()

    try:
        briefing = (
            db.query(Briefing)
            .filter(Briefing.id == briefing_id)
            .first()
        )

        if not briefing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="브리핑을 찾을 수 없습니다.",
            )

        return serialize_briefing(briefing)

    except HTTPException:
        raise

    except (SQLAlchemyError, ValueError, TypeError) as exc:
        logger.exception("브리핑 조회 실패")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="브리핑 조회 중 오류가 발생했습니다.",
        ) from exc

    finally:
        db.close()
