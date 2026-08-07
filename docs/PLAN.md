# Plan & Execution — 1M-Product Pivot

This document records *why* the project changed direction and *what was
executed*, so the reasoning survives in the repo. Benchmark **results** live in
[BENCHMARKS.md](BENCHMARKS.md) — this doc points there rather than duplicating
numbers.

## Original plan

Scale the search microservice from a small demo dataset to a realistic
**1,000,000-product e-commerce index** to prove the architecture holds at
production-ish cardinality, including genuine high-cardinality fuzzy search.

## Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Source data | UCSD Amazon 2018 metadata (Electronics + Home & Kitchen + Sports & Outdoors) | Public, real-world, multi-category; first two categories alone didn't reach 1M valid records, so a third was added |
| Sampling | Reservoir sample to exactly 1M ASIN-deduped products, deterministic seed | Reproducible; ~1.46M raw valid records → 1M |
| API shape | `?dataset=` param, backward compatible; products returns `{products, brands}` | One API serves both datasets without breaking existing clients |
| Load-test scope | Core A–F + G (sustained high-card) + H (mixed warm/novel) | Coverage from warm baseline to pure cache-miss fuzzy storm |
| Deployment | Local pipeline + benchmarks here; Oracle deploy deferred to the user | CI/CD path unchanged |

## Execution log (what was actually done)

1. **Downloads verified** — all three `meta_*.json.gz` byte counts match the
   server; file format confirmed as Python-dict literals (single-quoted keys),
   not JSON → parsed with `ast.literal_eval`.
2. **Pipeline written & run**
   - `db/seed/prepare_products.py` — streaming sampler/normalizer, ASIN dedup,
     deterministic seed. Output: `data/products.jsonl` (1M) + `data/brands.jsonl`
     (28,965). Re-run after a dedup fix → exactly 1M unique products.
   - `db/seed/load_products.py` — streaming `COPY` loader for Postgres.
   - `db/seed/build_fuzzy_corpus.py` — 29,811 unique typo queries from sampled
     titles (adjacent-key / missing-char / double-letter / transposition),
     measured at ~47% in the 3–5 char (AUTO 1-edit) zone, ~52% 6+ (AUTO
     2-edit), 1.6% under 3 chars (no fuzzy tolerance).
3. **Schema / mappings / API**
   - `db/init.sql`: added `products` + `brands` tables.
   - `es/products-index.json`, `es/brands-index.json`: fuzzy multi-match
     mappings (title boost 3, brand 2, description 1, category_keywords 1).
   - `api/app/{search,main,query,config,reindex,grpc_server}.py`: dataset param,
     products/brands search + stats, namespaced cache keys
     `search:{dataset}:{sha}:{limit_a}:{limit_b}`, streaming reindex for all
     four indices.
   - gRPC: `.proto` + regenerated stubs expose `products_count`/`brands_count`.
4. **Memory management** — Docker VM capped to 10 GB / 6 CPU; freed ~2 GB
   temp + killed background overlay apps. The Python venv was moved out of the
   temp directory (don't recreate tooling under the temp dir).
5. **Seed + reindex** — DB volumes recreated so `init.sql` runs fresh;
   `db-seed` loaded 1M products + 28,965 brands (exit 0). Api auto-reindexed
   into OpenSearch in ~110 s; counts verified via `_count` and gRPC
   `GetIndexStats`.
6. **Benchmarks A–H** — all run under the resource-capped compose profile,
   0% HTTP errors. Full tables in [BENCHMARKS.md](BENCHMARKS.md).

## Defects found & fixed during load testing

1. **`cache_get_raw` KeyError (69.5% failure rate in Scenario F).** The Redis
   cache reader counted results via a hard-coded field name, but product
   payloads use different keys — every product cache hit raised `KeyError`.
   Fixed to count any list-valued fields. (Root cause: cache-count logic was
   written before the second dataset existed.)
2. **Redis pool exhaustion (`Too many connections`).** `max_connections=50`
   was too small for 300 concurrent VUs doing ~0%-cache-hit GETs. Raised to
   1000. Same root cause class — sizing assumed cache-warm traffic.

Both were caught because Scenario F (30K unique queries, ~0% cache hit) is the
first scenario that actually exercises the cache-miss path at scale.

## Key results (see [BENCHMARKS.md](BENCHMARKS.md) for the tables)

- Cache-warm: **P95 3.2 ms at ~180 QPS** — sub-100 ms SLA passes with huge margin.
- High-cardinality sustained: **P95 13 ms at 179 QPS** even on cache miss.
- High-cardinality storm (0% cache hit): P95 1.2 s at 594 QPS — this is the
  first scenario where OpenSearch does real fuzzy work.
- Stress ceiling: ~1046 QPS, api 0.5-CPU bound (ES/Redis/PG idle).
- Products index: 538 MB store, inside the 3.5 GB ES container with 1.75 GB heap.

## Remaining / not done

- Oracle Cloud deploy not yet executed (deferred to the user by choice).
- Monitoring stack still unbudgeted — reasoning in [DECISIONS.md](DECISIONS.md).
