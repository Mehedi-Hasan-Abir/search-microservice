# AGENTS.md — Search Microservice

> Read this file first, every session. It is the operational source of truth. `docs/runbook.md` carries deployment and benchmark details — read it for background, but where it conflicts with this file, **this file wins**. If you find a new conflict not listed below, stop and flag it rather than silently picking a side.

## Project in one paragraph

FastAPI (public REST) + gRPC (internal admin) microservice over OpenSearch
(`products` + `brands` indices), Redis cache, PostgreSQL as source of truth,
Nginx reverse proxy. Deployment target: Oracle Cloud Ampere A1, **2 OCPU / 12GB RAM**, Docker Compose. Not Kubernetes. Not 4 OCPU/24GB — that tier was cut by Oracle in June 2026.

## Corrected facts

1. **Cache key = hash of the normalized query + dataset namespace, not raw text.**
   `search:{dataset}:{sha256(normalized_query)}:{limit_a}:{limit_b}`
   Never use raw normalized query text as the key — it collides for queries beyond 50 chars against the 100-char max. The `dataset` prefix keeps the two datasets from sharing cache entries.

2. **Resource limits — hard ceiling, 2 OCPU / 12GB target:**

   | Service | RAM limit | CPU limit |
   |---|---|---|
   | elasticsearch | 3.5g | 1.0 |
   | postgres | 1g | 0.25 |
   | redis | 512m | 0.25 |
   | api (fastapi + grpc) | 1g | 0.5 |
   | nginx | 128m | 0.25 |

   CPU limits sum to 2.25 against 2 OCPU available — this is intentional documented oversubscription, not a mistake. Don't "fix" it by raising limits further; containers will throttle each other under simultaneous full load, which is expected.

3. **Elasticsearch heap ≤ 50% of its container memory limit.** With a 3.5g container: `OPENSEARCH_JAVA_OPTS=-Xms1792m -Xmx1792m`, not 3g. This is Elastic's own guidance — Lucene needs OS page cache headroom, not just JVM heap.

4. **`fuzziness: AUTO` real behavior** (OpenSearch default `AUTO:3,6`): 0 edits for 1–2 char terms, 1 edit for 3–5 chars, 2 edits for 6+ chars. The 2-char minimum query therefore gets zero fuzzy tolerance — that's correct behavior, not something to work around.

5. **Local benchmarking must use the same resource limits as row 2**, regardless of host hardware. A dev laptop is not 2 OCPU/12GB — apply the same `deploy.resources.limits` locally (or `docker-compose.bench.yml` overlay), or benchmark numbers don't transfer to the real deployment.

6. **No true zero-downtime deploy** exists with a single FastAPI container behind a static Nginx upstream. `docker-compose pull && up -d` causes a brief connection gap during container recreation. Don't claim or test for zero-downtime unless a second replica + Nginx round-robin is actually added.

7. **Port 22 (SSH) stays open** on the Oracle Cloud security list, in addition to public port 80 — required for the CI/CD deploy step to reach the VM at all.

8. **Redis runs with no persistence.** Don't enable AOF or RDB durability. Postgres is the source of truth; Redis is a disposable cache; losing it on restart is fine and expected.

9. **Monitoring stack (Prometheus/Grafana/exporters) has no resource budget yet.** Before adding it, size it against remaining RAM headroom (~4.9GB minus whatever's already running) and add a row to table 2 above.

## Datasets

One API, two datasets selected via `?dataset=`, both backed by Postgres and
OpenSearch:

- `dataset=products` (the primary demo dataset): **1,000,000 products /
  28,965 brands**, sampled from UCSD Amazon 2018 metadata
  (`data/meta_*.json.gz` → `db/seed/prepare_products.py` →
  `data/products.jsonl` + `data/brands.jsonl`). Mappings in
  `es/products-index.json` + `es/brands-index.json`.
- A second, **local-only** dataset is also supported via `dataset=` (its
  source data and ES mappings are gitignored and stay local) — never commit
  `data/*.csv`, or the gitignored ES mapping files under `es/` that correspond
  to it. See `.gitignore`.

## Build & run

```
docker compose up -d --build                                          # full stack
docker compose -f docker-compose.yml -f docker-compose.bench.yml up -d # local benchmark (resource-capped, see fact #5)
pytest                                                                  # unit + integration (Testcontainers for PG/Redis/ES)
k6 run loadtest/<scenario>.js                                          # load test scenarios, see docs/runbook.md
```

## Conventions

- Python 3.11+, FastAPI (async/await throughout — no blocking calls in request handlers), grpcio for the admin service
- Lint/format/type-check: `ruff`, `black`, `mypy` — must pass before any commit is considered done
- Structured JSON logs via `structlog`; fields: `timestamp`, `level`, `service`, `trace_id`, `query`, `latency_ms`, `cache_hit`, `results_count`
- Secrets via `.env` only, never committed; production path is Vault/OCI Secrets, not implemented in demo scope

## Don't

- Don't restate the "Corrected facts" differently in code comments, READMEs, or other docs. If it needs explaining, link back to this file — don't re-describe it.
- Don't add new infrastructure components without adding a corresponding row to the resource-limit table in fact #2, and checking it fits.
- Don't invent a gRPC `.proto` contract inline in Python code — define it as an actual `.proto` file.
