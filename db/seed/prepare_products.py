"""Streaming sampler + normalizer for the UCSD Amazon 2018 metadata.

Reads meta_Electronics.json.gz + meta_Home_and_Kitchen.json.gz (Python-dict
literal format, one record per line), streams them (never loads all into
RAM), filters to records with a usable title, reservoir-samples to exactly
1M products (deterministic seed), normalizes fields, and writes
data/products.jsonl.

Run: python db/seed/prepare_products.py  (from repo root)
"""

import ast
import gzip
import json
import os
import random
import re
import sys

TARGET = 1_000_000
DESC_MAX = 500
RNG_SEED = 20260807

PRICE_RE = re.compile(r"\d+(?:\.\d+)?")

SOURCE_FILES = [
    "meta_Electronics.json.gz",
    "meta_Home_and_Kitchen.json.gz",
    "meta_Sports_and_Outdoors.json.gz",
]


def clean_price(price) -> float | None:
    if price is None:
        return None
    if isinstance(price, (int, float)):
        return float(price)
    if isinstance(price, list) and price:
        return clean_price(price[0])
    if isinstance(price, dict):
        for key in ("price", "amount", "value"):
            if key in price:
                return clean_price(price[key])
    if isinstance(price, str):
        match = PRICE_RE.search(price)
        return float(match.group()) if match else None
    return None


def clean_description(desc) -> str:
    if not desc:
        return ""
    if isinstance(desc, (list, tuple)):
        desc = " ".join(str(x) for x in desc)
    return " ".join(str(desc).split())


def extract_categories(rec) -> tuple[list[str], list[str]]:
    paths: list[str] = []
    keywords: list[str] = []
    for path in rec.get("categories") or []:
        if not isinstance(path, (list, tuple)):
            continue
        segments = [str(x).strip() for x in path if str(x).strip()]
        if segments:
            paths.append(" > ".join(segments))
        for seg in segments:
            if seg not in keywords:
                keywords.append(seg)
    return paths, keywords


def normalize(rec: dict, title: str) -> dict | None:
    asin = str(rec.get("asin") or "").strip()
    if not asin:
        return None
    brand = str(rec.get("brand") or "").strip()
    price = clean_price(rec.get("price"))
    description = clean_description(rec.get("description"))
    category_paths, category_keywords = extract_categories(rec)

    sales_rank = rec.get("salesRank")
    min_rank = None
    if isinstance(sales_rank, dict):
        vals = [v for v in sales_rank.values() if isinstance(v, (int, float)) and v > 0]
        if vals:
            min_rank = min(vals)
    popularity = round(1.0 / (1.0 + min_rank), 10) if min_rank is not None else 0.0

    return {
        "asin": asin,
        "title": title,
        "description": description,
        "description_indexed": description[:DESC_MAX],
        "brand": brand,
        "price": price,
        "categories": category_paths,
        "category_keywords": category_keywords,
        "popularity_score": popularity,
        "image_url": str(rec.get("imUrl") or ""),
    }


def main() -> None:
    rng = random.Random(RNG_SEED)  # nosec B311 - reservoir sampling, not crypto
    reservoir: list[tuple[int, dict]] = []
    seen: set[str] = set()
    n = 0
    data_dir = os.path.join(os.path.dirname(__file__), "..", "..", "data")

    for fname in SOURCE_FILES:
        path = os.path.join(data_dir, fname)
        if not os.path.exists(path):
            print(f"missing {path}", file=sys.stderr)
            sys.exit(1)
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = ast.literal_eval(line)
                except (ValueError, SyntaxError, MemoryError):
                    continue
                if not isinstance(rec, dict):
                    continue
                title = str(rec.get("title") or "").strip()
                if not title:
                    continue
                asin = str(rec.get("asin") or "").strip()
                if not asin or asin in seen:
                    continue
                seen.add(asin)
                norm = normalize(rec, title)
                if norm is None:
                    continue
                n += 1
                if len(reservoir) < TARGET:
                    reservoir.append((n, norm))
                else:
                    j = rng.randint(0, n)
                    if j < TARGET:
                        reservoir[j] = (n, norm)
        print(f"{fname}: {n} unique valid records so far", flush=True)

    reservoir.sort(key=lambda x: x[0])
    out_path = os.path.join(data_dir, "products.jsonl")
    with open(out_path, "w", encoding="utf-8") as out:
        for _, norm in reservoir:
            out.write(json.dumps(norm, ensure_ascii=False) + "\n")

    brands = {}
    for _, norm in reservoir:
        b = norm["brand"].lower()
        if b:
            brands[b] = brands.get(b, 0) + 1

    brand_path = os.path.join(data_dir, "brands.jsonl")
    with open(brand_path, "w", encoding="utf-8") as out:
        for name, count in sorted(brands.items(), key=lambda x: -x[1]):
            out.write(json.dumps({"brand": name, "product_count": count}, ensure_ascii=False) + "\n")

    print(f"wrote {len(reservoir)} products -> {out_path}", flush=True)
    print(f"wrote {len(brands)} unique brands -> {brand_path}", flush=True)


if __name__ == "__main__":
    main()
