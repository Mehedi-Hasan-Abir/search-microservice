# Food Discovery — Search Microservice

FastAPI (public REST) + gRPC (internal admin) search microservice over OpenSearch
(`restaurants` + `dishes` indices), Redis cache (L1 in-process LRU + L2 Redis),
PostgreSQL as source of truth, Nginx reverse proxy with rate limiting.

Deployment target: Oracle Cloud Ampere A1 **2 OCPU / 12 GB** via Docker Compose.

> **Operational source of truth:** `AGENTS.md` overrides the SRS where they
> differ (hashed cache keys, resource limits, ES heap sizing, fuzziness
> semantics, benchmark discipline). Read it before changing anything.

## Architecture

```
Client ──► Nginx :80 ──► FastAPI :8000  ──► Redis (L2 cache)
                 │  (rate limit 100r/m)        │
                 │                              ▼
                 │                    OpenSearch (restaurants + dishes)
                 │                              ▲
                 └── /bench bypass ─────────────┘
   gRPC admin :50051 (Reindex / FlushCache / Health / Stats)
   PostgreSQL :5432 (source of truth, seeded from data/*.csv)
```

## Quickstart

```bash
cp .env.example .env          # adjust NGINX_PORT if 80/8080 are busy
docker compose up -d --build  # postgres -> db-seed (CSV->PG) -> api (auto-index) -> nginx
curl "http://localhost:NGINX_PORT/search?q=biryani"
```

First boot: OpenSearch pulls (~2 GB), the seed loads ~193 K rows
(10,068 restaurants, 183,026 dishes), the api bulk-indexes into OpenSearch.
Subsequent boots are fast (volumes persist).

### Benchmark (resource-capped, same limits as production)

```bash
docker compose -f docker-compose.yml -f docker-compose.bench.yml up -d
k6 run loadtest/scenario_b_sustained.js
```

## Data pipeline

- `data/restaurant.csv`, `data/dish.csv` — source datasets (`pk,id,name,cuisine,tag`).
  The `tag` column is a JSON blob: `english_tags`, `synonym_tags`,
  `typo_mistake_tags` (typos like `cofee` that make fuzzy search effective),
  Bangla/transliterated variants.
- `db/seed/load_seed.py` — one-shot loader: strips restaurant branch suffixes
  (`tehari ghar + (sector 11)` → `tehari ghar`), dedupes/lowercases tags,
  adds dish base names as tags (`mutton boti kebab - half` → + `mutton boti kebab`),
  filters junk cuisines (flower shops, `test*`), synthesizes the fields the
  CSVs lack (rating, price, popularity_score) deterministically per id, and
  assigns dishes to restaurants by stable hash.
- `db/init.sql` — schema; `es/*-index.json` — OpenSearch mappings/analyzers
  (synonym filter via `es/analysis/synonyms.txt`).

## API

| Endpoint | Notes |
|---|---|
| `GET /search?q=biryani&limit_rest=5&limit_dish=5` | Fuzzy multi-match over both indices; 2–100 chars; results `{restaurants:[], dishes:[]}`; 200 with empty arrays when no match |
| `GET /health/live`, `/health/ready` | Ready checks OpenSearch + Redis |
| `GET /metrics` | Prometheus (`prometheus-fastapi-instrumentator`) |
| gRPC `:50051` | `AdminService` in `api/proto/search.proto` |

## Caching

Key = `search:{sha256(normalized_query)}:{limit_rest}:{limit_dish}` (hashed —
never raw query text). L1 in-process LRU (256 entries) → L2 Redis (5-min TTL,
`allkeys-lru`, no persistence — Redis is disposable, Postgres is the truth).
Cache hit serves the pre-serialized JSON string without re-parsing.

## Operations

```bash
docker compose logs -f api            # structured JSON: trace_id, query, latency_ms, cache_hit, results_count
docker exec food-search-redis redis-cli FLUSHALL   # cold-start benchmark precondition
docker compose exec api python -c "import grpc, search_pb2, search_pb2_grpc; ..."  # gRPC admin from inside the container
```

## Project layout

```
api/          FastAPI app, gRPC server, Dockerfile, proto
db/           init.sql, seed loader
data/         restaurant.csv, dish.csv (mounted read-only)
es/           index mappings + synonyms.txt
nginx/        reverse proxy + rate limit + /bench bypass
loadtest/     k6 scenarios A–E (SRS 10.2)
tests/        pytest unit + Testcontainers integration (PG/Redis/OpenSearch)
.github/      CI/CD: lint → security → tests → multi-arch build → SSH deploy
docs/         runbook + benchmark report
```

See `docs/runbook.md` for Oracle Cloud deployment and the local benchmark
report (Appendix A).
