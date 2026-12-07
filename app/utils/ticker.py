import re

TICKER_PATTERN = re.compile(r"[0-9]{4}[0-9A-HJ-NP-TV-Z][0-9]")


def valid_ticker(value) -> bool:
    return isinstance(value, str) and TICKER_PATTERN.fullmatch(value) is not None
