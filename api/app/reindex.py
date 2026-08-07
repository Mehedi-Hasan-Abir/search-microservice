import asyncpg

from .config import settings
from .search import (
    BRANDS_INDEX,
    DISHES_INDEX,
    PRODUCTS_INDEX,
    RESTAURANTS_INDEX,
    enabled_indices,
    get_client,
)


async def _pg_conn():
    conn = await asyncpg.connect(settings.database_url.replace("+asyncpg", ""))
    return conn


async def _bulk_chunked(client, actions: list[dict], chunk_size: int = 10000) -> None:
    for i in range(0, len(actions), chunk_size):
        await client.bulk(body=actions[i : i + chunk_size])


async def _stream_products(client, conn) -> int:
    total = 0
    batch: list[dict] = []
    async with conn.transaction():
        async for row in conn.cursor(
            "SELECT product_id, asin, title, description_indexed, brand, price, categories, popularity_score "
            "FROM products"
        ):
            batch.append({"index": {"_index": PRODUCTS_INDEX, "_id": row["product_id"]}})
            batch.append(
                {
                    "product_id": str(row["product_id"]),
                    "asin": row["asin"],
                    "title": row["title"],
                    "description": row["description_indexed"],
                    "brand": row["brand"],
                    "categories": row["categories"],
                    "price": float(row["price"]) if row["price"] is not None else None,
                    "popularity_score": float(row["popularity_score"]),
                }
            )
            if len(batch) >= 10000:
                await client.bulk(body=batch)
                total += len(batch) // 2
                batch = []
    if batch:
        await client.bulk(body=batch)
        total += len(batch) // 2
    return total


async def _stream_brands(client, conn) -> int:
    total = 0
    batch: list[dict] = []
    async with conn.transaction():
        async for row in conn.cursor("SELECT brand_id, brand, product_count FROM brands"):
            batch.append({"index": {"_index": BRANDS_INDEX, "_id": row["brand_id"]}})
            batch.append(
                {
                    "brand_id": str(row["brand_id"]),
                    "brand": row["brand"],
                    "product_count": int(row["product_count"]),
                }
            )
            if len(batch) >= 10000:
                await client.bulk(body=batch)
                total += len(batch) // 2
                batch = []
    if batch:
        await client.bulk(body=batch)
        total += len(batch) // 2
    return total


async def reindex(full: bool = True) -> dict[str, int]:
    """Rebuild the indices for every enabled dataset.

    Returns per-index document counts. Datasets that are not enabled are
    skipped entirely and report 0.
    """
    client = get_client()
    conn = await _pg_conn()
    food_on = "food" in settings.enabled_datasets
    products_on = "products" in settings.enabled_datasets
    counts = {"restaurants": 0, "dishes": 0, "products": 0, "brands": 0}
    try:
        if full:
            for index in enabled_indices():
                await client.indices.delete(index=index, ignore=[404])
        from .search import ensure_indices

        await ensure_indices()

        if food_on:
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

            counts["restaurants"] = len(rest_rows)
            counts["dishes"] = len(dish_rows)

        if products_on:
            counts["products"] = await _stream_products(client, conn)
            counts["brands"] = await _stream_brands(client, conn)

        indices = enabled_indices()
        if indices:
            await client.indices.refresh(index=",".join(indices))
        return counts
    finally:
        await conn.close()
