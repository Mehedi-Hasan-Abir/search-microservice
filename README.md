# Search Microservice

A fuzzy search API over **1,000,000 real Amazon products**, built to run on a
free-tier cloud VM (2 CPU, 12 GB RAM). It answers a typical query in **3 ms**,
and in **13 ms** when the query has never been seen before.

The interesting part isn't the search itself — it's keeping it fast inside a
small resource budget, and enforcing that budget while benchmarking instead of
assuming it.

```
GET /search?q=lapotp        ← note the typo
{
  "products": [ { "title": "HP 15.6\" Laptop ...", "brand": "HP", "score": 18.7 }, ... ],
  "brands":   [ { "brand": "Laptop Bags Direct", "product_count": 41 }, ... ]
}
```

## Measured results

Every number below was produced with the container CPU and RAM limits already
applied, so they reflect the target VM rather than the 8-core desktop that ran
them. All runs had 0% HTTP errors.

| What was tested | Load | Throughput | P95 latency |
|---|---|---|---|
| Repeat queries (cache warm) | 200 users | 180 req/s | **3.2 ms** |
| Unseen typo queries, paced | 200 users | 179 req/s | **13 ms** |
| Unseen typo queries, unthrottled | 300 users | 594 req/s | 1.2 s |
| Absolute ceiling | 1000 users | 1046 req/s | 1.2 s |

The target was P95 under 100 ms at roughly 200 req/s. It passes with about 30x
margin warm, and 7x margin on queries that miss every cache layer.

Full tables, method, and the two bugs the load tests exposed are in
[docs/BENCHMARKS.md](docs/BENCHMARKS.md).

## How it works

```
                    ┌──────────────────────────────┐
  client ──► nginx ─┤ rate limit 100/min per IP    │
              :80   └──────────────┬───────────────┘
                                   ▼
                            FastAPI  :8000 ──────► gRPC :50051 (admin)
                                   │
                    ┌──────────────┼──────────────┐
                    ▼              ▼              ▼
              L1 LRU cache    Redis (L2)     OpenSearch
              (in-process)    5 min TTL      products + brands
                                                  ▲
                                            PostgreSQL
                                        (source of truth)
```

A request walks this path:

1. **Nginx** applies the per-IP rate limit, then forwards to FastAPI.
2. **Normalize** the query (lowercase, trim, strip control characters) and hash
   it into a cache key.
3. **L1 cache** — a 256-entry in-process LRU. A hit returns the stored JSON
   string as-is, with no re-serialization.
4. **L2 cache** — Redis, 5-minute TTL. Redis stores nothing durably; Postgres is
   the source of truth, so losing Redis costs speed and nothing else.
5. **OpenSearch** — on a miss, one fuzzy `multi_match` per index, both fired
   concurrently. Field boosts favour titles over descriptions.
6. Store the result in both cache layers and return it.

Postgres is never in the read path. It holds the canonical rows; OpenSearch is a
derived view, rebuilt by the admin `Reindex` call.

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) covers index design, why the cache
key is hashed, and how fuzzy matching actually behaves.

## Run it

```bash
git clone <repo-url> && cd search-microservice
cp .env.example .env
docker compose up -d --build
curl "http://localhost:8080/search?q=lapotp"
```

The repo ships **no product data** — the source dumps are multi-gigabyte. On a
fresh clone the stack starts healthy with empty indices and returns empty result
arrays. To search real data, build the dataset first:

```bash
python db/seed/prepare_products.py     # sample 1M products from the UCSD dump
python db/seed/build_fuzzy_corpus.py   # generate the 29,811-query typo corpus
docker compose up -d --build           # seeds Postgres, then indexes
```

[docs/DATA.md](docs/DATA.md) has the download links and what each step does.

## Where to look

| If you want to see... | Read |
|---|---|
| Why the design is shaped this way | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Performance numbers and method | [docs/BENCHMARKS.md](docs/BENCHMARKS.md) |
| Spec bugs caught before coding | [docs/DECISIONS.md](docs/DECISIONS.md) |
| How the 1M rows were produced | [docs/DATA.md](docs/DATA.md) |
| Deploying and operating it | [docs/runbook.md](docs/runbook.md) |

Code worth skimming: [api/app/search.py](api/app/search.py) (query building),
[api/app/cache.py](api/app/cache.py) (two-tier cache),
[api/app/main.py](api/app/main.py) (endpoints and startup),
[loadtest/](loadtest/) (k6 scenarios A–H).

## API

| Endpoint | Purpose |
|---|---|
| `GET /search?q=…&limit_prod=5&limit_brand=5` | Fuzzy search. Queries are 2–100 chars. No match returns 200 with empty arrays, not 404. |
| `GET /health/live` | Process is up. |
| `GET /health/ready` | OpenSearch and Redis are both reachable. |
| `GET /metrics` | Prometheus format. |
| gRPC `:50051` | Admin: `Reindex`, `FlushCache`, `GetIndexStats`, `Health`. Internal network only — see [api/proto/search.proto](api/proto/search.proto). |

## Stack

Python 3.11 · FastAPI · gRPC · OpenSearch 2.14 · Redis 7.2 · PostgreSQL 16 ·
Nginx 1.27 · Docker Compose · k6 · pytest + Testcontainers · GitHub Actions

## Project layout

```
api/        FastAPI app, gRPC admin server, Dockerfile, .proto
db/         schema, seed loaders, dataset sampler, typo-corpus builder
es/         OpenSearch index mappings, analyzers, synonyms
nginx/      reverse proxy, rate limit, /bench bypass
loadtest/   k6 scenarios A–H
tests/      pytest unit + Testcontainers integration
docs/       architecture, benchmarks, decisions, data, runbook
```

## Project status

This is a portfolio project, not a deployed service. The stack, benchmarks, and
CI pipeline are real and reproducible locally. **The Oracle Cloud deployment has
not been run** — [docs/runbook.md](docs/runbook.md) is written and reviewed but
untested against a live VM, and says so where it matters.

A second dataset (restaurants and dishes) exists in the schema and code paths.
Its source data is personal and stays local, so it ships disabled via
`DATASETS=products`. That is why [db/init.sql](db/init.sql) and the tests
reference `restaurants` and `dishes`.
