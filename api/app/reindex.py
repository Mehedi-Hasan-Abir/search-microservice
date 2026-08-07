import asyncpg

from .config import settings
from .search import DISHES_INDEX, RESTAURANTS_INDEX, get_client


async def _pg_conn():
    conn = await asyncpg.connect(settings.database_url.replace("+asyncpg", ""))
    return conn


async def _bulk_chunked(client, actions: list[dict], chunk_size: int = 10000) -> None:
    for i in range(0, len(actions), chunk_size):
        await client.bulk(body=actions[i : i + chunk_size])


async def reindex(full: bool = True) -> tuple[int, int]:
    client = get_client()
    conn = await _pg_conn()
    try:
        if full:
            for index in (RESTAURANTS_INDEX, DISHES_INDEX):
                await client.indices.delete(index=index, ignore=[404])
        from .search import ensure_indices

        await ensure_indices()

        rest_rows = await conn.fetch(
            "SELECT restaurant_id, name, cuisine_type, tags, rating, is_active FROM restaurants WHERE is_active = TRUE"
        )
        rest_actions: list[dict] = []
        for row in rest_rows:
            rest_actions.append({"index": {"_index": RESTAURANTS_INDEX, "_id": row["restaurant_id"]}})
            rest_actions.append(
                {
                    "restaurant_id": str(row["restaurant_id"]),
                    "name": row["name"],
                    "cuisine_type": row["cuisine_type"],
                    "tags": row["tags"],
                    "rating": float(row["rating"]),
                    "is_active": bool(row["is_active"]),
                }
            )
        if rest_actions:
            await _bulk_chunked(client, rest_actions)

        dish_rows = await conn.fetch(
            "SELECT dish_id, restaurant_id, name, description, tags, price, popularity_score FROM dishes"
        )
        dish_actions: list[dict] = []
        for row in dish_rows:
            dish_actions.append({"index": {"_index": DISHES_INDEX, "_id": row["dish_id"]}})
            dish_actions.append(
                {
                    "dish_id": str(row["dish_id"]),
                    "restaurant_id": str(row["restaurant_id"]),
                    "name": row["name"],
                    "description": row["description"],
                    "tags": row["tags"],
                    "price": float(row["price"]),
                    "popularity_score": float(row["popularity_score"]),
                }
            )
        if dish_actions:
            await _bulk_chunked(client, dish_actions)

        await client.indices.refresh(index="restaurants,dishes")
        return len(rest_rows), len(dish_rows)
    finally:
        await conn.close()
