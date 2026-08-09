import asyncio
import json
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Response
from prometheus_fastapi_instrumentator import Instrumentator

from .cache import cache_get_raw, cache_set_raw, close_redis
from .config import settings
from .logging_config import get_logger, log_request, new_trace_id
from .query import cache_key, normalize_query, validate_dataset
from .search import (
    close_client,
    ensure_indices,
    get_index_stats,
    search_by_dataset,
)

logger = get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await ensure_indices()
    if settings.auto_reindex:
        stats = await get_index_stats()
        # Only the counts belonging to enabled datasets can trigger a rebuild;
        # a disabled dataset always reports 0 and must not cause a reindex loop.
        watched = []
        if "food" in settings.enabled_datasets:
            watched += [stats["restaurants_count"], stats["dishes_count"]]
        if "products" in settings.enabled_datasets:
            watched += [stats["products_count"], stats["brands_count"]]
        if any(count == 0 for count in watched):
            logger.info("auto_reindex_start", **stats)
            from .reindex import reindex

            await reindex(full=True)
            logger.info("auto_reindex_done", **await get_index_stats())
    yield
    await close_client()
    await close_redis()


app = FastAPI(title="Search Microservice", version="1.1.0", lifespan=lifespan)
Instrumentator().instrument(app).expose(app, endpoint="/metrics")


def _timing_headers(latency_ms: float, source: str) -> dict[str, str]:
    """Expose server-side latency and which layer answered, for the demo UI."""
    return {
        "X-Response-Time-Ms": f"{latency_ms:.2f}",
        "X-Cache": source,
        "Access-Control-Expose-Headers": "X-Response-Time-Ms, X-Cache",
    }


@app.get("/health/live")
async def health_live() -> dict:
    return {"status": "ok"}


@app.get("/health/ready")
async def health_ready() -> dict:
    from .cache import cache_ping
    from .search import opensearch_ping

    os_ok, redis_ok = await asyncio.gather(opensearch_ping(), cache_ping())
    return {"status": "ready" if os_ok and redis_ok else "not_ready", "opensearch": os_ok, "redis": redis_ok}


@app.get("/search")
async def search(
    q: str = Query(..., min_length=settings.query_min_length, max_length=settings.query_max_length),
    dataset: str = Query("products"),
    limit_rest: int = Query(settings.limit_restaurants, ge=1, le=20),
    limit_dish: int = Query(settings.limit_dishes, ge=1, le=20),
    limit_prod: int = Query(settings.limit_products, ge=1, le=20),
    limit_brand: int = Query(settings.limit_brands, ge=1, le=20),
):
    trace_id = new_trace_id()
    start = time.perf_counter()

    try:
        validate_dataset(dataset)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    normalized = normalize_query(q)
    if len(normalized) < settings.query_min_length or len(normalized) > settings.query_max_length:
        raise HTTPException(status_code=422, detail="Query must be between 2 and 100 characters")

    if dataset == "products":
        limits = (limit_prod, limit_brand)
        key = cache_key(dataset, normalized, limit_prod, limit_brand)
    else:
        limits = (limit_rest, limit_dish)
        key = cache_key(dataset, normalized, limit_rest, limit_dish)

    cached = await cache_get_raw(key)
    if cached is not None:
        raw, count, layer = cached
        latency = (time.perf_counter() - start) * 1000
        log_request(q, latency, True, count, trace_id)
        return Response(
            content=raw,
            media_type="application/json",
            headers=_timing_headers(latency, layer),
        )

    primary_results, secondary_results = await search_by_dataset(dataset, normalized, limits)

    if dataset == "products":
        payload = {
            "query": q,
            "products": primary_results,
            "brands": secondary_results,
        }
    else:
        payload = {
            "query": q,
            "restaurants": primary_results,
            "dishes": secondary_results,
        }
    payload_str = json.dumps(payload)
    await cache_set_raw(key, payload_str, len(primary_results) + len(secondary_results))

    latency = (time.perf_counter() - start) * 1000
    log_request(q, latency, False, len(primary_results) + len(secondary_results), trace_id)
    return Response(
        content=payload_str,
        media_type="application/json",
        headers=_timing_headers(latency, "miss"),
    )
