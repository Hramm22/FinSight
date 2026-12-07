from app.db.database import SessionLocal
from app.db.models import Briefing
from app.db.briefing_metadata import encode_metadata, encode_record_list


def persist_briefing(result: dict, *, session_factory=None) -> Briefing:
    if session_factory is None:
        session_factory = SessionLocal
    with session_factory() as db:
        try:
            briefing = Briefing(
                market_data=encode_record_list(result["market_data"]),
                news_data=encode_record_list(result["news_data"]),
                macro_analysis=result["macro_analysis"],
                sector_analysis=result["sector_analysis"],
                interest_analysis=result["interest_analysis"],
                ai_summary=result["final_summary"],
                analysis_metadata=encode_metadata(result),
            )
            db.add(briefing)
            db.flush()
            db.refresh(briefing)
            db.expunge(briefing)
            db.commit()
            return briefing
        except Exception:
            db.rollback()
            raise
