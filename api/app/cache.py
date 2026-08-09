import json
import time
from collections import OrderedDict

import redis.asyncio as aioredis

from .config import settings

_pool: aioredis.Redis | None = None

# L1 in-process LRU: absorbs repeated queries before the Redis hop.
L1_MAX = 256
_l1: OrderedDict[str, tuple[float, str, int]] = OrderedDict()


def _l1_get(key: str) -> tuple[str, int] | None:
    hit = _l1.get(key)
    if hit is None:
        return None
    expires, value, count = hit
    if expires < time.monotonic():
        _l1.pop(key, None)
        return None
    _l1.move_to_end(key)
    return value, count


def _l1_set(key: str, value: str, count: int, ttl: int) -> None:
    _l1[key] = (time.monotonic() + ttl, value, count)
    _l1.move_to_end(key)
    while len(_l1) > L1_MAX:
        _l1.popitem(last=False)


async def get_redis() -> aioredis.Redis:
    global _pool
    if _pool is None:
        _pool = aioredis.from_url(
            settings.redis_url,
            decode_responses=True,
            max_connections=1000,
        )
    return _pool


async def close_redis() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def cache_get_raw(key: str) -> tuple[str, int, str] | None:
    """Return (raw json, result count, layer) where layer is l1, l2, or None."""
    cached = _l1_get(key)
    if cached is not None:
        return cached[0], cached[1], "l1"
    redis = await get_redis()
    raw = await redis.get(key)
    if raw is None:
        return None
    parsed = json.loads(raw)
    return raw, sum(len(v) for k, v in parsed.items() if isinstance(v, list)), "l2"


async def cache_set_raw(key: str, value: str, count: int, ttl: int | None = None) -> None:
    ttl = ttl or settings.cache_ttl_seconds
    _l1_set(key, value, count, ttl)
    redis = await get_redis()
    await redis.set(key, value, ex=ttl)


async def cache_flush() -> int:
    redis = await get_redis()
    keys = await redis.keys("search:*")
    if not keys:
        return 0
    return await redis.delete(*keys)


async def cache_ping() -> bool:
    redis = await get_redis()
    try:
        return bool(await redis.ping())
    except Exception:
        return False
