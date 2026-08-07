# Deployment Runbook — Oracle Cloud Always Free (2 OCPU / 12 GB)

Demo-scope runbook for the Search Microservice. Read `AGENTS.md` first — the
resource table and corrected facts there override this document where they
differ.

---

## 1. Provision the VM

1. Oracle Cloud Console → Compute → Instances → Create instance.
   - Shape: **Ampere A1, 2 OCPU / 12 GB RAM** (Always Free).
   - Region with capacity; if "Out of Capacity", retry later or fall back to
     an AMD shape (1 OCPU / 1 GB is too small for this stack — the fallback
     path is documented in SRS §16).
   - Image: Ubuntu 22.04 LTS. Boot volume: 200 GB.
2. Security list must expose **port 80** (public HTTP) **and port 22** (SSH —
   required for the CI/CD deploy step; see AGENTS.md fact #7). No other ports
   public: Redis/OpenSearch/Postgres/gRPC stay on the internal Docker network.
3. Reserve a public IP; note the host.

## 2. Bootstrap the VM

```bash
ssh ubuntu@<VM_IP>
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git
sudo usermod -aG docker ubuntu   # re-login after
```

## 3. First deploy (manual, or via CI/CD)

```bash
ssh ubuntu@<VM_IP>
git clone <repo-url> /opt/food-search && cd /opt/food-search
cp .env.example .env
# edit .env: NGINX_PORT=80 (default), secrets in POSTGRES_PASSWORD
# data/*.csv must be present (rsync from dev box if not committed):
rsync -avz ./data/ ubuntu@<VM_IP>:/opt/food-search/data/
docker compose up -d --build
```

First boot sequence (check with `docker compose ps` / `docker compose logs -f`):

1. `postgres` — runs `db/init.sql` on fresh volume, then healthy.
2. `db-seed` — one-shot; loads CSVs into Postgres, exits 0.
3. `api` — waits for seed, ensures indices, bulk-indexes if empty
   (~2–5 min for 193 K docs), then serves.
4. `nginx` — waits for api health, publishes port 80.

Smoke test:

```bash
curl "http://<VM_IP>/search?q=biryani"
curl "http://<VM_IP>/health/ready"
```

## 4. CI/CD

`.github/workflows/ci.yml`: lint (ruff/black/mypy) → security (bandit,
pip-audit) → unit + Testcontainers integration → multi-arch (amd64/arm64)
build → push ghcr.io → SSH deploy (`docker compose pull && up -d`).

GitHub repo secrets required:

| Secret | Value |
|---|---|
| `ORACLE_VM_HOST` | VM public IP |
| `ORACLE_VM_USER` | `ubuntu` |
| `ORACLE_VM_SSH_KEY` | deploy key (private) |

**Deploys are not zero-downtime** (single api replica, static Nginx upstream):
expect a brief connection gap during container recreation. This is documented
in AGENTS.md fact #6 — don't claim or test for zero-downtime.

## 5. Operations

```bash
docker compose ps                      # health
docker compose logs -f api nginx       # structured JSON logs
docker compose exec api sh -c 'python - <<EOF
import grpc, search_pb2, search_pb2_grpc
s = search_pb2_grpc.AdminServiceStub(grpc.insecure_channel("localhost:50051"))
print(s.GetIndexStats(search_pb2.GetIndexStatsRequest()))
print(s.Reindex(search_pb2.ReindexRequest(full=True)))   # manual re-index
print(s.FlushCache(search_pb2.FlushCacheRequest()))
EOF'
```

- **Re-index on data change:** gRPC `Reindex` (FR-08). Source data changes go
  into Postgres first (source of truth), then re-index — search results are a
  derived view.
- **Cache:** 5-min TTL self-heals; `FlushCache` for manual invalidation.
  Redis has no persistence (AGENTS.md fact #8) — losing it is fine.
- **Backups:** Postgres volume on boot disk; ES index is rebuildable from
  `db-seed` + `Reindex`; weekly Oracle console snapshot of the boot volume.
- **Monitoring:** Prometheus/Grafana stack is **not budgeted yet** (AGENTS.md
  fact #9). Before adding it, size it against the ~4.9 GB headroom and add a
  row to the resource table.

## 6. Load testing

```bash
# on a dev machine, NOT the VM (SRS 11.4 procedure)
docker compose -f docker-compose.yml -f docker-compose.bench.yml up -d
k6 run loadtest/scenario_a_baseline.js
k6 run loadtest/scenario_b_sustained.js      # ~200 QPS, p95 < 100ms
k6 run loadtest/scenario_c_stress.js         # ceiling, not an SLA
k6 run loadtest/scenario_d_cold_start.js     # redis-cli FLUSHALL first
k6 run loadtest/scenario_e_fuzzy_storm.js

# E-commerce dataset (dataset=products; K6_DATASET=products targets the
# 1M-product index from any of the above; F/G/H are products-only):
k6 run loadtest/scenario_f_highcard_fuzzy.js   # 30K unique typos, ~0% cache hit
k6 run loadtest/scenario_g_highcard_sustained.js # 200 QPS paced on the 30K corpus
k6 run loadtest/scenario_h_mixed.js            # 80% warm + 20% high-cardinality
```

Local runs MUST use the same resource limits as production (the base compose
file already carries them — see AGENTS.md fact #5). Benchmark traffic goes
through the `/bench` Nginx path (bypasses the 100 req/min public limit).

---

# Appendix A — Benchmark Report (local, resource-capped 2 OCPU / 12 GB profile)

> Re-run and verified in full on the working machine, 2026-08-07. The previous
> numbers in this appendix came from an unverified laptop run and were
> discarded. This report replaces them. Raw artifacts (k6 JSON export, raw
> metrics stream, per-container stats CSV, console logs) are under
> `loadtest/out/<scenario>.*` and were generated on this machine.

## A.0 Environment (verified during this run)

| Attribute | Value |
|---|---|
| Host | AMD Ryzen 7 5700X, 8C/16T, 32 GB — Windows + Docker Desktop 29.6.1 |
| Docker VM | 10 GB RAM / 6 CPU allocated to the Linux VM (`C:\Users\MHA_SHS\.wslconfig`) |
| Stack | OpenSearch 2.14.0, Redis 7.2.4-alpine, PG 16.3-alpine, Nginx 1.27-alpine, k6 v2.1.0 |
| Datasets | **Food:** 10,068 restaurants / 183,026 dishes. **E-commerce:** 1,000,000 products / 28,965 brands (UCSD Amazon meta, sampled). All verified via `_count` |
| Resource caps | `deploy.resources.limits` applied and **verified** via `docker inspect` (api 0.5 CPU/1 GB, ES 1.0/3.5 GB, PG 0.25/1 GB, Redis 0.25/512 MB, nginx 0.25/128 MB) |

## A.1 Results (all runs: 0% HTTP errors, nginx log showed 0 × 4xx/5xx)

| Scenario | VUs | Throughput | P50 | P90 | P95 | P99 | Max | Notes |
|---|---|---|---|---|---|---|---|---|
| A — Baseline | 50 | 43.5 QPS | 1.70 ms | 2.20 ms | 2.49 ms | 3.18 ms | 53.8 ms | warm cache |
| B — Sustained | 200 | 179.5 QPS | 1.57 ms | 2.50 ms | **2.90 ms** | 8.55 ms | 70.5 ms | **P95 < 100 ms ✓** |
| C — Stress ceiling | 1000 | 900 QPS | 997 ms | 1.40 s | 1.60 s | 2.00 s | 3.59 s | api CPU-saturated; ceiling, not SLA |
| D — Cold start | 500 | 1031 QPS | 401 ms | 698 ms | 797 ms | 995 ms | 1.60 s | Redis flushed + api restarted (L1 cleared) |
| E — Fuzzy storm | 300 | 942 QPS | 205 ms | 402 ms | 500 ms | 699 ms | 10.2 s | cache-warm; single 10.2 s outlier, P99 699 ms |

### Cache / engine telemetry (cumulative across all 5 scenarios)

- **ES fuzzy searches: 157 total** across ~590 K requests — the L1 in-process
  LRU (256 entries) absorbs the 20-query corpus, so Redis and ES are barely
  touched. Redis INFO stats: 6 hits / 157 misses cumulative.
- The previous appendix's claim of Redis "~99.9% hit rate (84,982 hits /
  69 misses)" was **not reproduced**. On this machine Redis is essentially
  idle because the L1 LRU absorbs repeated queries before the Redis hop. The
  two setups behave differently; the numbers here are what this machine
  actually produced.

## A.2 Findings & tuning

1. **The api container's 0.5 CPU cap is the binding constraint.** Observed
   `docker stats`: in B the api averaged ~10% CPU (max 26.8%); in the
   high-concurrency scenarios C/D/E the api sat at ~45–46% avg / ~52% max
   while ES (~1–3% avg), Redis (~0.3%), and PG (~0.2%) stayed idle. Nginx
   peaked ~27% in C/D/E (its 0.25 cap).
2. **Workers: 1 × uvicorn** (`UVICORN_WORKERS=1`) — unchanged from prior
   tuning; not re-verified for 2 workers in this run.
3. **Serving cached responses as raw pre-serialized JSON strings + the L1
   LRU** are the two per-request CPU cuts that make the sub-3 ms P95 possible
   on cache-warm traffic.
4. **Scenario B paces ~1 req/s per VU** to mean "~180–200 QPS" (SRS §10.2).
   Unpaced it queues at the api ceiling — C shows the same queueing effect:
   900 QPS is achievable with 0 errors but P95 degrades to ~1.6 s.
5. **Fuzzy cost to ES remains effectively nil at this corpus size** — even a
   genuine cold start (Redis FLUSHALL + api restart, as done for D) only sends
   the first few requests per distinct query to ES; Redis repopulates within
   seconds. Scenario E (typo queries) at 300 VU hit ~942 QPS cache-warm. To
   truly measure ES fuzzy CPU you must expand the query corpus beyond 20
   distinct terms.

## A.3 Stable configuration

| Parameter | Value |
|---|---|
| Max sustainable QPS (cache-warm, p95 < 100 ms) | ~200 QPS target: pass (P95 2.9 ms at ~180 QPS) |
| api CPU ceiling capacity | ~900 QPS max sustained (queuing beyond; P95 ~1.6 s) |
| FastAPI workers | 1 (`UVICORN_WORKERS=1`) |
| ES heap | 1792m (≤ 50% of 3.5g limit) |
| Redis maxmemory | 400mb, `allkeys-lru`, no persistence |
| Public rate limit | 100 r/min per IP (burst 20) |
| Cache | L1 LRU 256 + L2 Redis TTL 300 s, hashed keys |

## A.4 Bottleneck analysis

| Bottleneck | Observed at | Root cause | Mitigation |
|---|---|---|---|
| api CPU | ~900 QPS (C/D/E) | 0.5 CPU cgroup cap | raw-string cache + L1; workers=1; pace tests to intended QPS |
| ES / Redis idle | all scenarios | L1 LRU absorbs 20-query corpus | expand query corpus to measure real fuzzy/ES cost |
| Nginx | ~27% peak in C/D/E | 0.25 CPU cap, 32 keepalive upstreams | acceptable; increase cap only if public traffic grows |

## A.5 Remaining risk

- **~900 QPS stress ceiling** (0 errors, degraded latency) is below the
  1,000 QPS aspiration; on the ARM VM expect the same or lower. Aggressive
  caching is the main lever and already absorbs the realistic corpus.
- **No data yet on true ES fuzzy cost** — corpus is too small to stress ES.
  A larger query corpus (or high-cardinality queries) is required before
  production sizing claims.
- **Docker Desktop VM caps host resources** (16 GB VM on a 32 GB host); the
  Oracle VM has the full 12 GB as one machine, so real-world ES heap headroom
  may differ slightly.
- Monitoring stack still unbudgeted (AGENTS.md fact #9) — `docker stats`
  was used as the substitute evidence in this run.

## A.6 E-commerce benchmark (1,000,000 products / 28,965 brands)

Re-run of scenarios A–H against the `dataset=products` index, same
resource-capped profile. The UCSD Amazon metadata (Electronics, Home & Kitchen,
Sports & Outdoors) was normalized and reservoir-sampled to exactly 1,000,000
products; the high-cardinality corpus is 29,811 unique typo-mangled queries
generated from product titles. Products index store size: 538 MB.

### Results (all runs: 0% HTTP errors)

| Scenario | VUs | Throughput | P50 | P90 | P95 | P99 | Max | Notes |
|---|---|---|---|---|---|---|---|---|
| A — Baseline | 50 | 43.5 QPS | 1.90 ms | 2.47 ms | 2.69 ms | 3.32 ms | 54.3 ms | warm cache |
| B — Sustained | 200 | 179.5 QPS | 1.75 ms | 2.69 ms | **3.17 ms** | 4.96 ms | 67.4 ms | **P95 < 100 ms ✓** |
| C — Stress ceiling | 1000 | 1046 QPS | 894 ms | 1.09 s | 1.19 s | 1.40 s | 1.70 s | api CPU-saturated; ceiling, not SLA |
| D — Cold start | 500 | 1045 QPS | 402 ms | 517 ms | 604 ms | 815 ms | 1.40 s | Redis flushed + api restarted (L1 cleared) |
| E — Fuzzy storm | 300 | 982 QPS | 290 ms | 398 ms | 495 ms | 604 ms | 1.00 s | cache-warm product typos |
| F — High-card fuzzy | 300 | 594 QPS | 399 ms | 779 ms | **1.20 s** | 1.69 s | 2.10 s | 30K unique typos, ~0% cache hit — first real ES fuzzy cost |
| G — High-card sustained | 200 | 179 QPS | 2.61 ms | 9.63 ms | **13.1 ms** | 70.5 ms | 377 ms | **P95 < 100 ms ✓ even on cache-miss after corpus repeats** |
| H — Mixed (80/20) | 300 | 716 QPS | 341 ms | 602 ms | 794 ms | 1.10 s | 2.10 s | realistic warm+novel mix |

### Findings (products dataset)

1. **Cache-hit latency is dataset-independent**: A/B P95s (2.7 ms / 3.2 ms) are
   statistically identical to the food run — serving pre-serialized cached JSON
   costs the same regardless of whether the result is a restaurant or a product.
2. **The 1M-doc index is cheap on cache miss** once the L1 absorbs repeats:
   scenario G (200 VU × 1/s over the 30K corpus) held **P95 13 ms at 179 QPS**
   — the 100 ms SLA survives even when Redis/ES must answer.
3. **ES fuzzy cost only shows under sustained novelty.** Scenario F (300 VU
   unpaced over 30K unique queries, ~0% cache hit) is the first scenario in
   either dataset to make ES work: P95 1.2 s at 594 QPS. The 20-term food
   corpus (A.1) never touched ES because the L1 LRU absorbed everything.
4. **The api 0.5-CPU cap is still the ceiling** (C: 1046 QPS, api CPU-bound;
   ES/Redis/PG idle throughout) — identical to the food findings in A.2.
5. **Two defects found and fixed during scenario F:**
   - `cache.py` `cache_get_raw` hard-coded `parsed["restaurants"]`; product
     cache entries (which use `products`/`brands`) raised `KeyError` on every
     Redis hit → 69.5% failure rate. Fixed to count any list-valued fields.
   - Redis async pool `max_connections=50` was too small for 300 concurrent VUs
     doing ~0%-cache-hit GETs (`Too many connections`) → raised to 1000.
   Both fixed on the api image; F re-ran to 0% errors (figures above).
6. **Products index is 538 MB store (513 MB primary)**, comfortably inside the
   3.5 GB ES container with 1.75 GB heap — matches the A.0 sizing assumption.

### E-commerce stable configuration

| Parameter | Value |
|---|---|
| Max sustainable QPS (warm, p95 < 100 ms) | ~200 QPS target: pass (P95 3.2 ms at ~180 QPS) |
| High-cardinality SLA | P95 13 ms @ 179 QPS; P95 1.2 s @ 594 QPS novel-query storm |
| api CPU ceiling capacity | ~1046 QPS max sustained (queuing beyond; P95 ~1.2 s) |
| Index store size | 538 MB (1M products) |
| Redis pool | `max_connections=1000` (raised from 50 for concurrent cache-miss GETs) |
| Public rate limit | 100 r/min per IP (burst 20) — unchanged |
