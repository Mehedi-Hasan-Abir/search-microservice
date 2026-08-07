import os

from opensearchpy import AsyncOpenSearch

from .config import settings

_client: AsyncOpenSearch | None = None

RESTAURANTS_INDEX = "restaurants"
DISHES_INDEX = "dishes"

INDEX_CONFIGS = {
    RESTAURANTS_INDEX: os.path.join(os.path.dirname(__file__), "..", "..", "es", "restaurants-index.json"),
    DISHES_INDEX: os.path.join(os.path.dirname(__file__), "..", "..", "es", "dishes-index.json"),
}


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


async def ensure_indices() -> None:
    import json

    client = get_client()
    for index, config_path in INDEX_CONFIGS.items():
        if not await client.indices.exists(index=index):
            with open(config_path) as fh:
                config = json.load(fh)
            await client.indices.create(index=index, body=config)


async def get_index_stats() -> dict:
    client = get_client()
    rest_count = (await client.count(index=RESTAURANTS_INDEX))["count"]
    dish_count = (await client.count(index=DISHES_INDEX))["count"]
    return {"restaurants_count": rest_count, "dishes_count": dish_count}


async def opensearch_ping() -> bool:
    try:
        return bool(await get_client().ping())
    except Exception:
        return False
