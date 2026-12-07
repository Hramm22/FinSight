import logging
from sqlalchemy import inspect
from app.db.database import Base, engine
from app.db.models import Briefing

logger = logging.getLogger(__name__)
SCHEMA_VERSION = 1


def initialize_database(bind=engine) -> None:
    if bind.dialect.name != "sqlite":
        raise ValueError("SQLite 데이터베이스만 지원합니다.")
    with bind.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            version = connection.exec_driver_sql("PRAGMA user_version").scalar_one()
            if version not in (0, SCHEMA_VERSION):
                raise RuntimeError("지원하지 않는 DB 스키마 버전")
            if not inspect(connection).has_table("briefings"):
                if version != 0:
                    raise RuntimeError("브리핑 테이블이 누락되었습니다.")
                Base.metadata.create_all(bind=connection)
            columns = {column["name"]: column for column in inspect(connection).get_columns("briefings")}
            required = set(Briefing.__table__.columns.keys()) - {"analysis_metadata"}
            if not required.issubset(columns):
                raise RuntimeError("기존 브리핑 스키마가 올바르지 않습니다.")
            if "analysis_metadata" not in columns:
                if version != 0:
                    raise RuntimeError("메타데이터 컬럼이 누락되었습니다.")
                connection.exec_driver_sql("ALTER TABLE briefings ADD COLUMN analysis_metadata TEXT")
            else:
                column = columns["analysis_metadata"]
                if str(column["type"]).upper() != "TEXT" or not column["nullable"]:
                    raise RuntimeError("메타데이터 컬럼 형식 오류")
            if version == 0:
                connection.exec_driver_sql("PRAGMA user_version = 1")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    logger.info("DB schema version %s ready", SCHEMA_VERSION)
