# Search Microservice

FastAPI (public REST) + gRPC (internal admin) search microservice over OpenSearch
(`products` + `brands` indices), Redis cache (L1 in-process LRU + L2 Redis),
PostgreSQL as source of truth, Nginx reverse proxy with rate limiting.

Primary dataset: **1,000,000 Amazon products / 28,965 brands** (UCSD Amazon 2018
metadata, reservoir-sampled), with a 29,811-query high-cardinality typo corpus
for load testing.

Deployment target: Oracle Cloud Ampere A1 **2 OCPU / 12 GB** via Docker Compose.

> **Operational source of truth:** `AGENTS.md` overrides the original spec
> where they differ (hashed cache keys, resource limits, ES heap sizing,
> fuzziness semantics, benchmark discipline). Read it before changing anything.

## Architecture

```
Client ──► Nginx :80 ──► FastAPI :8000  ──► Redis (L2 cache)
                 │  (rate limit 100r/m)        │
                 │                              ▼
                 │                    OpenSearch (products + brands)
                 │                              ▲
                 └── /bench bypass ─────────────┘
   gRPC admin :50051 (Reindex / FlushCache / Health / Stats)
   PostgreSQL :5432 (source of truth, seeded from data/*.jsonl)
```

## Quickstart

```bash
cp .env.example .env          # adjust NGINX_PORT if 80/8080 are busy
docker compose up -d --build  # postgres -> db-seed (JSONL -> PG) -> api (auto-index) -> nginx
curl "http://localhost:NGINX_PORT/search?q=laptop"
```

First boot: OpenSearch pulls (~2 GB), `db-seed` loads the products JSONL
(1,000,000 products, 28,965 brands) into Postgres, then the api bulk-indexes
both indices into OpenSearch (~2 min for the 1M products). Subsequent boots
are fast (volumes persist).

### Benchmark (resource-capped, same limits as production)

```bash
docker compose -f docker-compose.yml -f docker-compose.bench.yml up -d
k6 run loadtest/scenario_b_sustained.js
```

## Data pipeline

1. **Sources** — UCSD Amazon 2018 metadata (`meta_Electronics.json.gz`,
   `meta_Home_and_Kitchen.json.gz`, `meta_Sports_and_Outdoors.json.gz`, ~522 MB
   compressed, multi-GB uncompressed). Each line is a **Python-dict literal,
   not JSON** (single-quoted keys) — parsed with `ast.literal_eval`. Fields:
   `asin`, `title`, `description`, `brand`, `price`, `categories`,
   `salesRank`, `imUrl`. Records with no usable `title` are dropped.
2. **`db/seed/prepare_products.py`** — streaming sampler/normalizer:
   reservoir-samples exactly **1,000,000 ASIN-deduped products** (deterministic
   seed `20260807`) across all three categories, cleans price/description,
   extracts category keywords, and writes `data/products.jsonl` +
   `data/brands.jsonl` (28,965 brands with product counts). ~1.46M raw unique
   valid records → sampled to 1M.
3. **`db/seed/build_fuzzy_corpus.py`** — generates the **29,811-query
   high-cardinality typo corpus** `loadtest/corpus/highcard_fuzzy.json`: takes
   the top-10K meaningful title words (stop-words removed) and mints 3 realistic
   deterministic typo variants each (adjacent-key substitution, missing
   character, double-letter collapse, transposition), sized ~40% in the
   `fuzziness: AUTO` 1-edit zone (3–5 chars) / ~60% 2-edit zone (6+).
4. **`db/seed/load_products.py`** — streaming `COPY` loader into Postgres
   (`products` + `brands` tables) → api bulk-indexes the `products` +
   `brands` indices. Products index store: ~538 MB.

`db-seed` (one-shot compose service) runs the loaders with `data/` mounted
read-only. `db/init.sql` holds the schema; `es/*-index.json` the OpenSearch
mappings/analyzers (synonym filter via `es/analysis/synonyms.txt`).

## API

| Endpoint | Notes |
|---|---|
| `GET /search?q=laptop&limit_prod=5&limit_brand=5` | Fuzzy multi-match; returns `{products:[], brands:[]}`; 2–100 chars; 200 with empty arrays when no match |
| `GET /health/live`, `/health/ready` | Ready checks OpenSearch + Redis |
| `GET /metrics` | Prometheus (`prometheus-fastapi-instrumentator`) |
| gRPC `:50051` | `AdminService` in `api/proto/search.proto` |

## Caching

Key = `search:{dataset}:{sha256(normalized_query)}:{limits}` (hashed — never
raw query text, namespaced per dataset). L1 in-process LRU (256 entries) → L2
Redis (5-min TTL, `allkeys-lru`, no persistence — Redis is disposable,
Postgres is the truth). Cache hit serves the pre-serialized JSON string
without re-parsing.

## Operations

```bash
docker compose logs -f api            # structured JSON: trace_id, query, latency_ms, cache_hit, results_count
docker exec food-search-redis redis-cli FLUSHALL   # cold-start benchmark precondition
docker compose exec api python -c "import grpc, search_pb2, search_pb2_grpc; ..."  # gRPC admin from inside the container
```

## Project layout

```
api/          FastAPI app, gRPC server, Dockerfile, proto
db/           init.sql, seed loaders, product sampler, corpus builder
data/         products.jsonl, brands.jsonl (mounted read-only)
es/           index mappings + synonyms.txt
nginx/        reverse proxy + rate limit + /bench bypass
loadtest/     k6 scenarios A–H (baseline + high-cardinality F/G/H)
tests/        pytest unit + Testcontainers integration (PG/Redis/OpenSearch)
.github/      CI/CD: lint → security → tests → multi-arch build → SSH deploy
docs/         runbook + benchmark report
```

See `docs/runbook.md` for Oracle Cloud deployment and the local benchmark
report (Appendix A).
