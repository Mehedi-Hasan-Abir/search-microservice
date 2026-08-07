# The dataset

The repo ships no product data. The source dumps are multi-gigabyte, and the
generated files are ~1 GB, so both are gitignored. This page explains how to
rebuild them and what the pipeline does.

Everything is deterministic — same inputs and seed produce byte-identical
output, so the benchmark numbers stay comparable across rebuilds.

## Source

[UCSD Amazon Product Data (2018)](https://cseweb.ucsd.edu/~jmcauley/datasets/amazon_v2/),
metadata only. Three categories:

| File | Compressed |
|---|---|
| `meta_Electronics.json.gz` | ~180 MB |
| `meta_Home_and_Kitchen.json.gz` | ~190 MB |
| `meta_Sports_and_Outdoors.json.gz` | ~150 MB |

Put them in `data/`. Two categories weren't enough to reach a million usable
records, which is why there are three.

### One catch worth knowing

The files look like JSON Lines. They are not. Each line is a **Python dict
literal** with single-quoted keys:

```python
{'asin': 'B00004Y2UT', 'title': 'Mr. Coffee 4-Cup ...', 'brand': 'Mr. Coffee'}
```

`json.loads` fails on every line. The parser uses `ast.literal_eval` instead.
This costs real time on a multi-GB file and is the single most likely thing to
trip up anyone reprocessing this dataset.

## Pipeline

```
meta_*.json.gz  ──►  prepare_products.py  ──►  products.jsonl   (1,000,000)
   ~520 MB gz                                  brands.jsonl     (28,965)
                                                     │
                                                     ├──►  load_products.py  ──►  PostgreSQL
                                                     │                                │
                                                     │                            reindex
                                                     │                                ▼
                                                     │                           OpenSearch
                                                     │
                                                     └──►  build_fuzzy_corpus.py  ──►  29,811 typo queries
```

### 1. Sample and normalize

```bash
python db/seed/prepare_products.py
```

[prepare_products.py](../db/seed/prepare_products.py) streams all three archives
without ever holding them in memory, and:

- drops records with no usable title
- deduplicates on ASIN
- **reservoir-samples to exactly 1,000,000 products** with seed `20260807`
- parses prices out of inconsistent strings (`"$12.99"`, `"12.99 - 24.99"`)
- truncates descriptions to 500 characters for the indexed copy, keeping the
  original intact
- extracts category keywords from the category tree
- writes `data/products.jsonl` and `data/brands.jsonl` (28,965 brands with
  product counts)

About 1.46M raw unique valid records go in; exactly 1M come out.

Reservoir sampling is used because the input is streamed and its total length
isn't known in advance. It gives a uniform random sample in a single pass with
fixed memory — you can't shuffle a file you can't fit in RAM.

### 2. Build the typo corpus

```bash
python db/seed/build_fuzzy_corpus.py
```

[build_fuzzy_corpus.py](../db/seed/build_fuzzy_corpus.py) produces
`loadtest/corpus/highcard_fuzzy.json`: **29,811 unique misspelled queries** for
benchmark scenarios F, G, and H.

It takes the 10,000 most frequent meaningful words from product titles
(stop-words removed) and generates three deterministic variants of each,
imitating how people actually mistype:

| Typo | Example |
|---|---|
| Adjacent-key substitution | `laptop` → `laotop` |
| Dropped character | `wireless` → `wireles` |
| Collapsed double letter | `bluetooth` → `bluetoth` |
| Transposition | `keyboard` → `keybaord` |

Measured length distribution:

| Length | Share | Fuzzy tolerance |
|---|---|---|
| < 3 chars | 1.6% | none |
| 3–5 chars | 46.6% | 1 edit |
| 6+ chars | 51.8% | 2 edits |

The split matters: `fuzziness: AUTO` allows more edits on longer terms, so a
corpus skewed short would make search look artificially cheap. Roughly half the
corpus exercises the expensive 2-edit path.

The corpus is committed (~290 KB) so benchmarks are reproducible without
rebuilding the dataset.

### 3. Load and index

```bash
docker compose up -d --build
```

The one-shot `db-seed` service runs
[load_products.py](../db/seed/load_products.py), which streams the JSONL into
Postgres via `COPY` — far faster than row-by-row inserts at this size. The API
then bulk-indexes into OpenSearch in 10,000-document batches, taking about two
minutes for a million products.

Resulting index: **538 MB** of store (513 MB primary), inside a 3.5 GB
OpenSearch container.

Data volumes persist, so this only happens on first boot.

## Schema

[db/init.sql](../db/init.sql) holds it. The products side:

```sql
products (
  product_id, asin UNIQUE, title,
  description,            -- original, kept whole
  description_indexed,    -- cleaned + truncated, this is what gets indexed
  brand, price, categories[], category_keywords[],
  popularity_score, image_url
)

brands (brand_id, brand UNIQUE, product_count)
```

Two description columns because the indexed copy is truncated for index size
while the original is preserved. Indexing decisions shouldn't destroy source
data.

`popularity_score` is derived from the source `salesRank`, normalized to 0–1.

## The other dataset

The schema also defines `restaurants` and `dishes`. This project began as
food-delivery search, and that dataset is personal — its source CSVs and
OpenSearch mappings stay local and are gitignored.

The code paths are still present and tested. `DATASETS=products` is the default,
so a public checkout ignores them entirely; `DATASETS=products,food` enables
both when the local files are present. See
[ARCHITECTURE.md](ARCHITECTURE.md#multiple-datasets).

## Rebuilding from scratch

```bash
# 1. download the three meta_*.json.gz into data/
python db/seed/prepare_products.py       # ~15-25 min, streams ~4 GB
python db/seed/build_fuzzy_corpus.py     # ~1 min

# 2. wipe volumes so init.sql re-runs, then start
docker compose down -v
docker compose up -d --build             # seed + index, ~5 min

# 3. verify
curl "http://localhost:8080/search?q=lapotp"
```

Sampling and typo generation are both seeded, so a rebuild reproduces the same
million products and the same 29,811 queries.
