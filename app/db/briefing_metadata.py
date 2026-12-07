import json
from app.utils.briefing_payload import select_briefing_metadata

METADATA_VERSION = 1


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON 중복 키")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("비유한 JSON 숫자")


def load_strict_json(value):
    result = json.loads(value, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    json.dumps(result, allow_nan=False)
    return result


def encode_metadata(result: dict) -> str:
    return json.dumps({"version": METADATA_VERSION, "data": select_briefing_metadata(result)},
                      ensure_ascii=False, allow_nan=False)


def decode_metadata(value: str | None) -> dict:
    if value is None:
        return {}
    envelope = load_strict_json(value)
    if not isinstance(envelope, dict) or set(envelope) != {"version", "data"}:
        raise ValueError("메타데이터 저장 형식 오류")
    if type(envelope["version"]) is not int or envelope["version"] != METADATA_VERSION:
        raise ValueError("지원하지 않는 메타데이터 버전")
    if not isinstance(envelope["data"], dict):
        raise ValueError("메타데이터 본문 형식 오류")
    return select_briefing_metadata(envelope["data"])


def validate_record_list(value):
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError("브리핑 데이터는 객체 목록이어야 합니다.")
    return value


def encode_record_list(value):
    return json.dumps(validate_record_list(value), ensure_ascii=False, allow_nan=False)


def decode_record_list(value):
    return validate_record_list(load_strict_json(value))
