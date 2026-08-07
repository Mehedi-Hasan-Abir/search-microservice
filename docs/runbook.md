# Deployment runbook

Deploying to an Oracle Cloud Always Free VM (Ampere A1, 2 OCPU / 12 GB) with
Docker Compose.

> **Not yet executed.** This procedure is written and reviewed but has not been
> run against a live VM. Treat it as a considered plan, not a verified one.
> Benchmarks in [BENCHMARKS.md](BENCHMARKS.md) *are* real, and were measured
> locally under the same container limits this VM would impose.

## 1. Provision

Oracle Cloud Console → Compute → Instances → Create instance.

- **Shape:** Ampere A1, 2 OCPU / 12 GB (Always Free). If the console says "Out of
  capacity", retry later — this is common. The AMD free shape (1 OCPU / 1 GB) is
  too small for this stack.
- **Image:** Ubuntu 22.04 LTS, 200 GB boot volume.
- **Ports:** open **80** (public HTTP) and **22** (SSH). Nothing else. Redis,
  OpenSearch, Postgres, and gRPC stay on the internal Docker network.

Port 22 is not optional — the CI/CD pipeline deploys over SSH. Without it the
pipeline cannot reach the VM at all.

The 4 OCPU / 24 GB tier is gone; Oracle cut it from the free plan in June 2026.
The resource budget assumes 2 OCPU / 12 GB.

## 2. Bootstrap

```bash
ssh ubuntu@<VM_IP>
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git
sudo usermod -aG docker ubuntu    # log out and back in for this to apply
```

## 3. First deploy

```bash
ssh ubuntu@<VM_IP>
git clone <repo-url> /opt/search-microservice && cd /opt/search-microservice
cp .env.example .env
```

Edit `.env`: set `NGINX_PORT=80` and a real `POSTGRES_PASSWORD`. Never commit
this file.

The repo contains no product data. Copy the generated files across — only the
products files, not the whole directory:

```bash
rsync -avz data/products.jsonl data/brands.jsonl \
  ubuntu@<VM_IP>:/opt/search-microservice/data/
```

Then:

```bash
docker compose up -d --build
```

Startup order, observable with `docker compose ps`:

1. `postgres` — runs `db/init.sql` on a fresh volume, becomes healthy
2. `db-seed` — one-shot, `COPY`s the JSONL into Postgres, exits 0
3. `api` — waits for the seed, creates indices, bulk-indexes (~2–5 min for 1M
   docs), then serves
4. `nginx` — waits for API health, publishes port 80

Smoke test:

```bash
curl "http://<VM_IP>/health/ready"
curl "http://<VM_IP>/search?q=lapotp"
```

## 4. CI/CD

[.github/workflows/ci.yml](../.github/workflows/ci.yml): lint (ruff, black,
mypy) → security scan (bandit, pip-audit) → unit + integration tests
(Testcontainers) → multi-arch image build (amd64 + arm64) → push to ghcr.io →
deploy over SSH.

Multi-arch matters here: Ampere A1 is ARM64, while CI runners and most dev
machines are x86. A single-arch image would build fine and fail to run on the
target.

To enable automatic deployment, set these repository secrets:

| Secret | Value |
|---|---|
| `ORACLE_VM_HOST` | VM public IP |
| `ORACLE_VM_USER` | `ubuntu` |
| `ORACLE_VM_SSH_KEY` | deploy key, private half |

…and set the repository variable `DEPLOY_ENABLED` to `true`. Until then the
deploy job is skipped rather than failed, so CI stays green without a configured
target.

**Deploys are not zero-downtime.** One API container behind a static Nginx
upstream means a brief connection gap while the container is recreated. Closing
it needs a second replica and a round-robin upstream — see
[DECISIONS.md](DECISIONS.md).

## 5. Operations

```bash
docker compose ps                    # health
docker compose logs -f api nginx     # structured JSON logs
```

Admin operations run over gRPC from inside the network:

```bash
docker compose exec api sh -c 'python - <<EOF
import grpc, search_pb2, search_pb2_grpc
s = search_pb2_grpc.AdminServiceStub(grpc.insecure_channel("localhost:50051"))
print(s.GetIndexStats(search_pb2.GetIndexStatsRequest()))
print(s.Reindex(search_pb2.ReindexRequest(full=True)))
print(s.FlushCache(search_pb2.FlushCacheRequest()))
EOF'
```

**Changing data.** Write to Postgres first — it is the source of truth — then
`Reindex`. Search results are a derived view, so the index can always be
rebuilt.

**Cache.** The 5-minute TTL self-heals stale entries; `FlushCache` forces it.
Redis has no persistence, so losing it costs nothing but a slower next request.

**Backups.** The Postgres volume lives on the boot disk; a weekly Oracle console
snapshot covers it. The OpenSearch index needs no backup — it is rebuildable
from Postgres via `Reindex`.

**Monitoring.** No Prometheus/Grafana stack is deployed. It would need 1.5–2.5 GB
against ~4.9 GB of headroom, and the reasoning is in
[DECISIONS.md](DECISIONS.md). The app already exposes `/metrics` and structured
logs, so the data is there when the stack is.

## 6. Load testing

Run these from a dev machine, not the VM — a load generator competing with the
service for 2 OCPUs measures the generator.

```bash
docker compose -f docker-compose.yml -f docker-compose.bench.yml up -d
k6 run loadtest/scenario_b_sustained.js
```

The overlay applies the production resource limits explicitly. Benchmark traffic
goes through Nginx's `/bench` path, which bypasses the 100 req/min public rate
limit — otherwise you measure the rate limiter.

Scenarios and results: [BENCHMARKS.md](BENCHMARKS.md).

## Troubleshooting

**`api` never becomes healthy.** Check `docker compose logs api`. Most likely
OpenSearch isn't up yet — it takes ~60 s on first boot and the API waits on its
health check.

**Empty search results, healthy stack.** The indices are empty. Confirm
`db-seed` exited 0 (`docker compose logs db-seed`) and that `data/*.jsonl` is
actually present on the VM.

**OpenSearch OOM-killed.** Heap is set to 1792 MB against a 3.5 GB container
limit. If you raise the limit, keep heap at ~50% — Lucene needs the other half
for page cache.

**Port 80 refused from outside.** Oracle security lists are separate from the
VM's own firewall. Check both the console's ingress rules and `iptables` on
Ubuntu.
