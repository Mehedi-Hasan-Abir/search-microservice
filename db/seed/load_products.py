"""One-shot products JSONL -> PostgreSQL seed loader (Amazon UCSD 2018 metadata).

Reads products.jsonl / brands.jsonl produced by prepare_products.py from the
data directory, and bulk-loads via COPY. Products and brands load in the same
transaction batch pattern as the food seed for consistency.

Run: python load_products.py  (env: DATABASE_URL, DATA_DIR)
"""

import asyncio
import json
import os
import sys

import asyncpg


def load_products(path: str, chunk: int = 50000):
    def gen():
        batch = []
        with open(path, newline="", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                batch.append(
                    (
                        row["asin"],
                        row["title"],
                        row.get("description", ""),
                        row.get("description_indexed", ""),
                        row.get("brand", ""),
                        row.get("price"),
                        row.get("categories", []),
                        row.get("category_keywords", []),
                        row.get("popularity_score", 0.0),
                        row.get("image_url", ""),
                    )
                )
                if len(batch) >= chunk:
                    yield batch
                    batch = []
        if batch:
            yield batch

    return gen()


def load_brands(path: str, chunk: int = 50000):
    def gen():
        batch = []
        with open(path, newline="", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                batch.append((row["brand"], row["product_count"]))
                if len(batch) >= chunk:
                    yield batch
                    batch = []
        if batch:
            yield batch

    return gen()


async def main() -> None:
    dsn = os.environ["DATABASE_URL"]
    data_dir = os.environ.get("DATA_DIR", ".")
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute("TRUNCATE products, brands RESTART IDENTITY CASCADE")

        prod_path = os.path.join(data_dir, "products.jsonl")
        brand_path = os.path.join(data_dir, "brands.jsonl")

        total = 0
        for batch in load_products(prod_path):
            await conn.copy_records_to_table(
                "products",
                records=batch,
                columns=[
                    "asin",
                    "title",
                    "description",
                    "description_indexed",
                    "brand",
                    "price",
                    "categories",
                    "category_keywords",
                    "popularity_score",
                    "image_url",
                ],
            )
            total += len(batch)
            print(f"products loaded: {total}", flush=True)

        btotal = 0
        for batch in load_brands(brand_path):
            await conn.copy_records_to_table(
                "brands",
                records=batch,
                columns=["brand", "product_count"],
            )
            btotal += len(batch)
            print(f"brands loaded: {btotal}", flush=True)

        print("products seed complete", flush=True)
    finally:
        await conn.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception:
        sys.exit(1)
