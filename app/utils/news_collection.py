import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import unquote_plus, urlsplit, urlunsplit


NEWS_SOURCES = ("연합뉴스 경제", "연합뉴스 산업", "연합뉴스 증권")
NEWS_LIMIT = 12
FEED_LIMIT = 10


def parse_timestamp(value):
    if not isinstance(value, str):
        raise ValueError("뉴스 시각 형식 오류")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("뉴스 시각의 시간대 누락")
    return parsed


def valid_text(value):
    return isinstance(value, str) and bool(value.strip()) and not any(ord(c) < 32 for c in value)


def news_identity(link):
    if not valid_text(link) or any(c.isspace() for c in link):
        raise ValueError("뉴스 링크 형식 오류")
    parts = urlsplit(link)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None or parts.password is not None:
        raise ValueError("뉴스 링크는 HTTP(S) 주소여야 합니다.")
    # Accessing port also rejects malformed port numbers.
    _ = parts.port
    query = "&".join(
        part for part in parts.query.split("&")
        if not unquote_plus(part.split("=", 1)[0]).lower().startswith("utm_")
        and unquote_plus(part.split("=", 1)[0]).lower() not in ("fbclid", "gclid")
    )
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path or "/", query, ""))


def validate_news_row(row, cutoff, expected_source=None):
    allowed_sources = NEWS_SOURCES if expected_source is None else (expected_source,)
    if not isinstance(row, dict) or not valid_text(row.get("source")) or row.get("source") not in allowed_sources:
        raise ValueError("뉴스 출처 형식 오류")
    if not valid_text(row.get("title")):
        raise ValueError("뉴스 제목 형식 오류")
    key = news_identity(row.get("link"))
    if parse_timestamp(row.get("published_at")) > cutoff:
        raise ValueError("수집 기준 시각 이후 뉴스")
    score = row.get("market_score")
    keywords = row.get("matched_keywords")
    if type(score) is not int or type(row.get("is_market_related")) is not bool or row["is_market_related"] != (score > 0):
        raise ValueError("뉴스 관련도 점수 형식 오류")
    if not isinstance(keywords, list) or not all(valid_text(k) for k in keywords) or len(set(keywords)) != len(keywords):
        raise ValueError("뉴스 키워드 형식 오류")
    return key


def feed_status(count, rejected, error):
    if rejected or error:
        return "partial" if count else "error"
    return "success"


def snapshot_digest(rows):
    payload = json.dumps(rows, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_news_metadata(rows, feeds, collected_at, duplicate_count):
    if not isinstance(rows, list) or not isinstance(feeds, dict) or set(feeds) != set(NEWS_SOURCES):
        raise ValueError("뉴스 수집 결과 형식 오류")
    cutoff = parse_timestamp(collected_at)
    if cutoff > datetime.now(timezone.utc):
        raise ValueError("미래 뉴스 수집 시각")
    keys = [validate_news_row(row, cutoff) for row in rows]
    if len(set(keys)) != len(keys):
        raise ValueError("선별 뉴스 중복")
    if any(a["market_score"] < b["market_score"] for a, b in zip(rows, rows[1:])):
        raise ValueError("뉴스 관련도 정렬 불일치")
    selected_by_source = Counter(row["source"] for row in rows)
    collected_count = rejected_count = successful = 0
    failures = []
    normalized_feeds = {}
    for source in NEWS_SOURCES:
        feed = feeds[source]
        if not isinstance(feed, dict):
            raise ValueError("RSS 수집 결과 형식 오류")
        count, rejected, error = feed.get("collected_count"), feed.get("rejected_count"), feed.get("error")
        if type(count) is not int or not 0 <= count <= FEED_LIMIT or type(rejected) is not int or rejected < 0:
            raise ValueError("RSS 수집 건수 오류")
        if not isinstance(error, str) or (error and not valid_text(error)):
            raise ValueError("RSS 오류 정보 형식 오류")
        if selected_by_source[source] > count:
            raise ValueError("RSS 수집 및 선별 건수 불일치")
        status = feed_status(count, rejected, error)
        if feed.get("status") != status:
            raise ValueError("RSS 수집 상태 불일치")
        normalized_feeds[source] = {"status": status, "collected_count": count, "rejected_count": rejected, "error": error}
        collected_count += count
        rejected_count += rejected
        if status == "success":
            successful += 1
        else:
            failures.append({"source": source, "status": status, "reason": error or "invalid_entries"})
    if type(duplicate_count) is not int or not 0 <= duplicate_count <= max(0, collected_count - 1):
        raise ValueError("뉴스 중복 건수 오류")
    unique_count = collected_count - duplicate_count
    if len(rows) != min(unique_count, NEWS_LIMIT):
        raise ValueError("뉴스 선별 건수 불일치")
    if rows:
        status = "partial" if failures else "success"
    else:
        status = "error" if failures else "no_data"
    error = "" if status == "success" else (
        "분석할 뉴스가 없습니다." if status == "no_data" else
        f"뉴스 수집 불완전: 정상 RSS {successful}/{len(NEWS_SOURCES)}개 / 제외 기사 {rejected_count}개 / 선별 {len(rows)}개"
    )
    return {
        "status": status, "error": error, "collected_at": collected_at,
        "requested_feed_count": len(NEWS_SOURCES), "successful_feed_count": successful,
        "failed_feed_count": len(failures), "collected_count": collected_count,
        "rejected_count": rejected_count, "duplicate_count": duplicate_count,
        "unique_count": unique_count, "selected_count": len(rows),
        "feed_results": normalized_feeds, "failures": failures,
        "snapshot_digest": snapshot_digest(rows),
    }


def validate_news_collection(rows, metadata):
    if not isinstance(metadata, dict):
        raise ValueError("뉴스 수집 메타데이터 누락")
    expected = build_news_metadata(rows, metadata.get("feed_results"), metadata.get("collected_at"), metadata.get("duplicate_count"))
    # JSON comparison also distinguishes boolean and integer values.
    if json.dumps(metadata, sort_keys=True, allow_nan=False) != json.dumps(expected, sort_keys=True, allow_nan=False):
        raise ValueError("뉴스 수집 메타데이터 불일치")
    return expected["status"]
