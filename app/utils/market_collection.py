import re
from datetime import date, timedelta

from app.utils.momentum import is_valid_number, validate_return

MAX_PRICE_AGE_DAYS = 7
RETURN_PERIODS = {"month": (30, "month_return"), "three_months": (90, "three_month_return"), "year": (365, "year_return")}
FAILURE_CODES = {"collection_error", "invalid_summary", "date_mismatch"}


def valid_ticker(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9]{6}", value) is not None


def valid_name(value):
    return isinstance(value, str) and bool(value.strip()) and not any(c in value for c in "\r\n")


def parse_iso_date(value):
    if not isinstance(value, str):
        raise ValueError("날짜 문자열이 필요합니다.")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("날짜 형식은 YYYY-MM-DD여야 합니다.")
    return parsed


def validate_market_row(row, ticker, requested_date):
    if not isinstance(row, dict) or not valid_ticker(ticker) or row.get("ticker") != ticker:
        raise ValueError("종목 식별 정보 불일치")
    if not valid_name(row.get("name")):
        raise ValueError("유효하지 않은 종목명")
    price = row.get("current_price")
    if not is_valid_number(price) or price <= 0:
        raise ValueError("유효하지 않은 현재가")
    if parse_iso_date(row.get("as_of_date")) != requested_date:
        raise ValueError("분석 기준일 불일치")
    actual_date = parse_iso_date(row.get("price_date"))
    if not 0 <= (requested_date - actual_date).days <= MAX_PRICE_AGE_DAYS:
        raise ValueError("미래 또는 오래된 거래일")
    bases = row.get("return_base_dates")
    if not isinstance(bases, dict) or set(bases) != set(RETURN_PERIODS):
        raise ValueError("기간 수익률 기준일 누락")
    for key, (days, field) in RETURN_PERIODS.items():
        validate_return(row.get(field), field)
        if parse_iso_date(bases[key]) > actual_date - timedelta(days=days):
            raise ValueError("기간 수익률 기준일 불일치")
    return actual_date


def collection_status(requested_count, success_count):
    if requested_count == 0:
        return "no_data"
    if success_count == 0:
        return "error"
    return "success" if success_count == requested_count else "partial"


def collection_error(status, requested_count, success_count):
    if status == "success":
        return ""
    if status == "no_data":
        return "시장 데이터 조회 대상이 없습니다."
    return f"시장 데이터 수집 불완전: 요청 {requested_count}개 / 성공 {success_count}개 / 실패 {requested_count - success_count}개"


def validate_market_collection(rows, metadata):
    if not isinstance(rows, list) or not isinstance(metadata, dict):
        raise ValueError("시장 수집 결과 형식 오류")
    requested = metadata.get("requested_tickers")
    failures = metadata.get("failures")
    if not isinstance(requested, list) or not all(valid_ticker(t) for t in requested) or len(set(requested)) != len(requested):
        raise ValueError("조회 대상 종목 형식 오류")
    if not isinstance(failures, list):
        raise ValueError("실패 목록 형식 오류")
    requested_date = parse_iso_date(metadata.get("as_of_date"))
    if requested_date > date.today():
        raise ValueError("미래 분석 기준일")
    success_tickers = []
    dates = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("시장 종목 형식 오류")
        ticker = row.get("ticker")
        dates.add(validate_market_row(row, ticker, requested_date))
        success_tickers.append(ticker)
    failed_tickers = []
    for failure in failures:
        if not isinstance(failure, dict) or not valid_ticker(failure.get("ticker")) or not valid_name(failure.get("name")):
            raise ValueError("실패 종목 식별 정보 오류")
        if failure.get("code") not in FAILURE_CODES or not valid_name(failure.get("reason")):
            raise ValueError("실패 원인 형식 오류")
        failed_tickers.append(failure["ticker"])
    combined = success_tickers + failed_tickers
    if len(set(combined)) != len(combined) or set(combined) != set(requested):
        raise ValueError("조회 대상과 성공·실패 종목 불일치")
    if success_tickers != [t for t in requested if t in set(success_tickers)] or failed_tickers != [t for t in requested if t in set(failed_tickers)]:
        raise ValueError("시장 수집 순서 불일치")
    if len(dates) > 1:
        raise ValueError("시장 거래일 불일치")
    price_date = next(iter(dates)).isoformat() if dates else None
    if metadata.get("price_date") != price_date:
        raise ValueError("수집 결과 거래일 불일치")
    counts = {"requested_count": len(requested), "success_count": len(rows), "failed_count": len(failures)}
    if any(type(metadata.get(k)) is not int or metadata[k] != v for k, v in counts.items()):
        raise ValueError("시장 수집 건수 불일치")
    status = collection_status(len(requested), len(rows))
    if metadata.get("status") != status or metadata.get("error") != collection_error(status, len(requested), len(rows)):
        raise ValueError("시장 수집 상태 불일치")
    return status
