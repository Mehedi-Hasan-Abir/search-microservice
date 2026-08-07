import hashlib
import re

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def normalize_query(raw: str) -> str:
    normalized = raw.lower().strip()
    normalized = _CONTROL_CHARS.sub("", normalized)
    return normalized


def cache_key(normalized_query: str, limit_rest: int, limit_dish: int) -> str:
    digest = hashlib.sha256(normalized_query.encode("utf-8")).hexdigest()
    return f"search:{digest}:{limit_rest}:{limit_dish}"
