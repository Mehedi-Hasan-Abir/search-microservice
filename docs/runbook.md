# Deployment Runbook — Oracle Cloud Always Free (2 OCPU / 12 GB)

Demo-scope runbook for the Search Microservice. Read `AGENTS.md` first — the
resource table and corrected facts there override this document where they
differ.

---

## 1. Provision the VM

1. Oracle Cloud Console → Compute → Instances → Create instance.
   - Shape: **Ampere A1, 2 OCPU / 12 GB RAM** (Always Free).
   - Region with capacity; if "Out of Capacity", retry later or fall back to
     an AMD shape (1 OCPU / 1 GB is too small for this stack).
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
git clone <repo-url> /opt/search-microservice && cd /opt/search-microservice
cp .env.example .env
# edit .env: NGINX_PORT=80 (default), secrets in POSTGRES_PASSWORD
# data/*.jsonl must be present (rsync from dev box if not committed):
rsync -avz ./data/ ubuntu@<VM_IP>:/opt/search-microservice/data/
docker compose up -d --build
```

First boot sequence (check with `docker compose ps` / `docker compose logs -f`):

1. `postgres` — runs `db/init.sql` on fresh volume, then healthy.
2. `db-seed` — one-shot; loads the JSONL into Postgres, exits 0.
3. `api` — waits for seed, ensures indices, bulk-indexes if empty
   (~2–5 min for 1M docs), then serves.
4. `nginx` — waits for api health, publishes port 80.

Smoke test:

```bash
curl "http://<VM_IP>/search?q=laptop"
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
# on a dev machine, NOT the VM (benchmark procedure)
docker compose -f docker-compose.yml -f docker-compose.bench.yml up -d
k6 run loadtest/scenario_a_baseline.js
k6 run loadtest/scenario_b_sustained.js      # ~200 QPS, p95 < 100ms
k6 run loadtest/scenario_c_stress.js         # ceiling, not an SLA
k6 run loadtest/scenario_d_cold_start.js     # redis-cli FLUSHALL first
k6 run loadtest/scenario_e_fuzzy_storm.js
k6 run loadtest/scenario_f_highcard_fuzzy.js # 30K unique typos, ~0% cache hit
k6 run loadtest/scenario_g_highcard_sustained.js # 200 QPS paced on the 30K corpus
k6 run loadtest/scenario_h_mixed.js          # 80% warm + 20% high-cardinality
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
| Docker VM | 10 GB RAM / 6 CPU allocated to the Linux VM |
| Stack | OpenSearch 2.14.0, Redis 7.2.4-alpine, PG 16.3-alpine, Nginx 1.27-alpine, k6 v2.1.0 |
| Dataset | 1,000,000 products / 28,965 brands (UCSD Amazon meta, sampled), verified via `_count` |
| Resource caps | `deploy.resources.limits` applied and **verified** via `docker inspect` (api 0.5 CPU/1 GB, ES 1.0/3.5 GB, PG 0.25/1 GB, Redis 0.25/512 MB, nginx 0.25/128 MB) |

## A.1 Benchmark (1,000,000 products / 28,965 brands)

The UCSD Amazon metadata (Electronics, Home & Kitchen, Sports & Outdoors) was
normalized and reservoir-sampled to exactly 1,000,000 ASIN-deduped products;
the high-cardinality corpus is 29,811 unique typo-mangled queries generated
from product titles. Products index store size: 538 MB.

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

### Findings

1. **Cache-hit latency is sub-3 ms**: A/B P95s (2.69 ms / 3.17 ms) — serving
   pre-serialized cached JSON dominates the cost, and the L1 LRU absorbs
   repeated queries before they reach Redis or OpenSearch.
2. **The 1M-doc index is cheap on cache miss** once the L1 absorbs repeats:
   scenario G (200 VU × 1/s over the 30K corpus) held **P95 13 ms at 179 QPS**
   — the 100 ms SLA survives even when Redis/ES must answer.
3. **ES fuzzy cost only shows under sustained novelty.** Scenario F (300 VU
   unpaced over 30K unique queries, ~0% cache hit) is where OpenSearch does
   real fuzzy work: P95 1.2 s at 594 QPS. Scenarios A–E reuse a tiny warm query
   corpus that the L1 LRU absorbs, so ES is never the cost driver there.
4. **The api 0.5-CPU cap is still the ceiling** (C: 1046 QPS, api CPU-bound;
   ES/Redis/PG idle throughout).
5. **Two defects found and fixed during scenario F:**
   - `cache.py` `cache_get_raw` counted cached results via a hard-coded field
     name; product cache entries (which use `products`/`brands`) raised
     `KeyError` on every Redis hit → 69.5% failure rate. Fixed to count any
     list-valued fields.
   - Redis async pool `max_connections=50` was too small for 300 concurrent VUs
     doing ~0%-cache-hit GETs (`Too many connections`) → raised to 1000.
   Both fixed on the api image; F re-ran to 0% errors (figures above).
6. **Products index is 538 MB store (513 MB primary)**, comfortably inside the
   3.5 GB ES container with 1.75 GB heap — matches the A.0 sizing assumption.

### Stable configuration

| Parameter | Value |
|---|---|
| Max sustainable QPS (warm, p95 < 100 ms) | ~200 QPS target: pass (P95 3.2 ms at ~180 QPS) |
| High-cardinality SLA | P95 13 ms @ 179 QPS; P95 1.2 s @ 594 QPS novel-query storm |
| api CPU ceiling capacity | ~1046 QPS max sustained (queuing beyond; P95 ~1.2 s) |
| FastAPI workers | 1 (`UVICORN_WORKERS=1`) |
| ES heap | 1792m (≤ 50% of 3.5g limit) |
| Redis maxmemory | 400mb, `allkeys-lru`, no persistence |
| Index store size | 538 MB (1M products) |
| Redis pool | `max_connections=1000` (raised from 50 for concurrent cache-miss GETs) |
| Cache | L1 LRU 256 + L2 Redis TTL 300 s, hashed keys |
| Public rate limit | 100 r/min per IP (burst 20) |
