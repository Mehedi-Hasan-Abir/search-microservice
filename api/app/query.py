import hashlib
import re

from .config import settings

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")

DATASETS = ("products", "food")


def normalize_query(raw: str) -> str:
    normalized = raw.lower().strip()
    normalized = _CONTROL_CHARS.sub("", normalized)
    return normalized


def validate_dataset(dataset: str) -> str:
    if dataset not in DATASETS:
        raise ValueError(f"dataset must be one of {DATASETS}")
    if dataset not in settings.enabled_datasets:
        raise ValueError(
            f"dataset '{dataset}' is not enabled on this deployment "
            f"(enabled: {sorted(settings.enabled_datasets)})"
        )
    return dataset


def cache_key(dataset: str, normalized_query: str, limit_a: int, limit_b: int) -> str:
    digest = hashlib.sha256(normalized_query.encode("utf-8")).hexdigest()
    return f"search:{dataset}:{digest}:{limit_a}:{limit_b}"
