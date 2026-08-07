"""One-shot CSV -> PostgreSQL seed loader for the food dataset.

Reads restaurant.csv / dish.csv from the data directory, cleans names and
tags, synthesizes the fields the source CSVs do not contain (rating,
is_active, price, popularity_score, dish->restaurant linkage) with stable
per-id deterministic values, and bulk-loads via COPY.

The food dataset is local-only. If the CSVs are absent this exits 0 without
loading anything, so a public checkout can still seed the products dataset.

Run: python load_seed.py  (env: DATABASE_URL, DATA_DIR)
"""

import asyncio
import csv
import hashlib
import json
import os
import sys

import asyncpg

JUNK_CUISINES = {"lily", "bouquet", "rose", "mixed flower", "chrysanthemum", "coconut", "fruits"}
TAG_SOURCES = ("english_tags", "synonym_tags", "typo_mistake_tags", "english_transliterated_bangla_tags")
MAX_TAGS = 20


def clean_restaurant_name(name: str) -> str:
    for sep in (" - ", " + ", "("):
        idx = name.find(sep)
        if idx != -1:
            name = name[:idx]
    return " ".join(name.split()).strip()


def dish_base_name(name: str) -> str:
    idx = name.find(" - ")
    return " ".join(name[:idx].split()).strip().lower() if idx != -1 else ""


def is_junk(cuisine: str) -> bool:
    c = cuisine.lower()
    return c in JUNK_CUISINES or "test" in c or "not in use" in c


def extract_tags(tag_json: str, extra: list[str] | None = None) -> list[str]:
    out: list[str] = []
    try:
        d = json.loads(tag_json)
    except (json.JSONDecodeError, TypeError):
        d = {}
    for key in TAG_SOURCES:
        for tag in d.get(key) or []:
            t = str(tag).strip().lower()
            if t and t not in out:
                out.append(t)
    for tag in extra or []:
        t = tag.strip().lower()
        if t and t not in out:
            out.append(t)
    return out[:MAX_TAGS]


def seeded_float(salt: str, lo: float, hi: float) -> float:
    h = int(hashlib.sha256(salt.encode("utf-8")).hexdigest(), 16)
    return lo + (h % 10000) / 10000.0 * (hi - lo)


def seeded_int(salt: str, lo: int, hi: int) -> int:
    h = int(hashlib.sha256(salt.encode("utf-8")).hexdigest(), 16)
    return lo + h % (hi - lo + 1)


def load_restaurants(path: str) -> list[tuple]:
    rows: list[tuple] = []
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if is_junk(row["cuisine"]):
                continue
            name = clean_restaurant_name(row["name"])
            if not name:
                continue
            rest_id = int(row["id"])
            tags = extract_tags(row["tag"])
            rating = round(seeded_float(f"rating:{rest_id}", 3.0, 5.0), 2)
            rows.append((rest_id, name, row["cuisine"].strip().lower(), tags, rating, True))
    return rows


def load_dishes(path: str, restaurant_ids: list[int], chunk: int = 25000):
    def gen():
        batch = []
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if is_junk(row["cuisine"]):
                    continue
                dish_id = int(row["id"])
                name = row["name"].strip()
                if not name:
                    continue
                base = dish_base_name(name)
                tags = extract_tags(row["tag"], [base] if base else None)
                popularity = round(seeded_float(f"popularity:{dish_id}", 0.0, 1.0), 4)
                price = seeded_int(f"price:{dish_id}", 60, 950)
                rest_id = restaurant_ids[dish_id % len(restaurant_ids)]
                batch.append((dish_id, rest_id, name, "", tags, price, popularity))
                if len(batch) >= chunk:
                    yield batch
                    batch = []
        if batch:
            yield batch

    return gen()


async def main() -> None:
    dsn = os.environ["DATABASE_URL"]
    data_dir = os.environ.get("DATA_DIR", ".")

    rest_path = os.path.join(data_dir, "restaurant.csv")
    dish_path = os.path.join(data_dir, "dish.csv")

    # The food dataset is local-only: its source CSVs are not in the repo.
    # Without them there is nothing to seed, which is a normal state for a
    # public checkout, not an error.
    if not (os.path.exists(rest_path) and os.path.exists(dish_path)):
        print(f"food dataset CSVs not found in {data_dir} - skipping food seed", flush=True)
        return

    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute("TRUNCATE restaurants, dishes RESTART IDENTITY CASCADE")

        restaurants = load_restaurants(rest_path)
        print(f"restaurants: {len(restaurants)}", flush=True)
        await conn.copy_records_to_table(
            "restaurants",
            records=restaurants,
            columns=["restaurant_id", "name", "cuisine_type", "tags", "rating", "is_active"],
        )

        rest_ids = await conn.fetchval("SELECT array_agg(restaurant_id ORDER BY restaurant_id) FROM restaurants")
        total = 0
        for batch in load_dishes(dish_path, list(rest_ids)):
            await conn.copy_records_to_table(
                "dishes",
                records=batch,
                columns=["dish_id", "restaurant_id", "name", "description", "tags", "price", "popularity_score"],
            )
            total += len(batch)
            print(f"dishes loaded: {total}", flush=True)
        print("seed complete", flush=True)
    finally:
        await conn.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"food seed failed: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
