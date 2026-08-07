import asyncio
import os

from opensearchpy import AsyncOpenSearch

from .config import settings

_client: AsyncOpenSearch | None = None

RESTAURANTS_INDEX = "restaurants"
DISHES_INDEX = "dishes"
PRODUCTS_INDEX = "products"
BRANDS_INDEX = "brands"

INDEX_CONFIGS = {
    RESTAURANTS_INDEX: os.path.join(os.path.dirname(__file__), "..", "..", "es", "restaurants-index.json"),
    DISHES_INDEX: os.path.join(os.path.dirname(__file__), "..", "..", "es", "dishes-index.json"),
    PRODUCTS_INDEX: os.path.join(os.path.dirname(__file__), "..", "..", "es", "products-index.json"),
    BRANDS_INDEX: os.path.join(os.path.dirname(__file__), "..", "..", "es", "brands-index.json"),
}

DATASET_INDICES = {
    "products": (PRODUCTS_INDEX, BRANDS_INDEX),
    "food": (RESTAURANTS_INDEX, DISHES_INDEX),
}


def enabled_indices() -> list[str]:
    """Indices belonging to datasets this deployment serves."""
    indices: list[str] = []
    for dataset in sorted(settings.enabled_datasets):
        indices.extend(DATASET_INDICES.get(dataset, ()))
    return indices


def get_client() -> AsyncOpenSearch:
    global _client
    if _client is None:
        _client = AsyncOpenSearch(settings.opensearch_url, timeout=30, max_retries=3)
    return _client


async def close_client() -> None:
    global _client
    if _client is not None:
        await _client.close()
        _client = None


def _fuzzy_query(index: str, fields_boosts: list[tuple[str, float]], query: str) -> dict:
    must: list[dict] = [
        {
            "multi_match": {
                "query": query,
                "fields": [f"{field}^{boost}" for field, boost in fields_boosts],
                "type": "best_fields",
                "operator": "or",
                "fuzziness": "AUTO",
                "prefix_length": 1,
                "max_expansions": 50,
            }
        }
    ]
    body: dict = {"query": {"bool": {"must": must, "filter": []}}}
    if index == RESTAURANTS_INDEX:
        body["query"]["bool"]["filter"].append({"term": {"is_active": True}})
    body["sort"] = [{"_score": "desc"}]
    return body


async def search_restaurants(query: str, size: int) -> list[dict]:
    client = get_client()
    body = _fuzzy_query(RESTAURANTS_INDEX, [("name", 3.0), ("cuisine_type", 2.0), ("tags", 1.0)], query)
    response = await client.search(index=RESTAURANTS_INDEX, body=body, size=size)
    return [{"score": hit["_score"], **hit["_source"]} for hit in response["hits"]["hits"]]


async def search_dishes(query: str, size: int) -> list[dict]:
    client = get_client()
    body = _fuzzy_query(DISHES_INDEX, [("name", 3.0), ("description", 1.0), ("tags", 1.0)], query)
    response = await client.search(index=DISHES_INDEX, body=body, size=size)
    return [{"score": hit["_score"], **hit["_source"]} for hit in response["hits"]["hits"]]


async def search_products(query: str, size: int) -> list[dict]:
    client = get_client()
    body = _fuzzy_query(
        PRODUCTS_INDEX,
        [("title", 3.0), ("brand", 2.0), ("description", 1.0), ("category_keywords", 1.0)],
        query,
    )
    response = await client.search(index=PRODUCTS_INDEX, body=body, size=size)
    return [{"score": hit["_score"], **hit["_source"]} for hit in response["hits"]["hits"]]


async def search_brands(query: str, size: int) -> list[dict]:
    client = get_client()
    body = _fuzzy_query(BRANDS_INDEX, [("brand", 3.0)], query)
    response = await client.search(index=BRANDS_INDEX, body=body, size=size)
    return [{"score": hit["_score"], **hit["_source"]} for hit in response["hits"]["hits"]]


async def search_by_dataset(dataset: str, query: str, limits: tuple[int, int]) -> tuple[list[dict], list[dict]]:
    if dataset == "products":
        return await asyncio.gather(
            search_products(query, limits[0]),
            search_brands(query, limits[1]),
        )
    return await asyncio.gather(
        search_restaurants(query, limits[0]),
        search_dishes(query, limits[1]),
    )


async def ensure_indices() -> None:
    import json

    client = get_client()
    for index in enabled_indices():
        if await client.indices.exists(index=index):
            continue
        config_path = INDEX_CONFIGS[index]
        if not os.path.exists(config_path):
            # Mapping file absent (a dataset whose source files are local-only).
            # Skip rather than crash startup.
            continue
        with open(config_path) as fh:
            config = json.load(fh)
        await client.indices.create(index=index, body=config)


async def _count_or_zero(client: AsyncOpenSearch, index: str) -> int:
    if index not in enabled_indices():
        return 0
    if not await client.indices.exists(index=index):
        return 0
    return int((await client.count(index=index))["count"])


async def get_index_stats() -> dict:
    client = get_client()
    return {
        "restaurants_count": await _count_or_zero(client, RESTAURANTS_INDEX),
        "dishes_count": await _count_or_zero(client, DISHES_INDEX),
        "products_count": await _count_or_zero(client, PRODUCTS_INDEX),
        "brands_count": await _count_or_zero(client, BRANDS_INDEX),
    }


async def opensearch_ping() -> bool:
    try:
        return bool(await get_client().ping())
    except Exception:
        return False
