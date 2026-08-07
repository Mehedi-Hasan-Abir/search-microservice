# AGENTS.md

Working rules for this repo. Human readers want [README.md](README.md) — this
file is the short list of constraints that are easy to get wrong. The reasoning
behind each one is in [docs/DECISIONS.md](docs/DECISIONS.md); don't re-explain it
here or elsewhere, link to it.

If you find a conflict between this file and another doc, stop and flag it rather
than silently picking a side.

## Commands

```bash
docker compose up -d --build                                            # full stack
docker compose -f docker-compose.yml -f docker-compose.bench.yml up -d  # benchmark profile
pytest tests -m "not integration"                                       # unit
pytest tests -m integration                                             # Testcontainers
ruff check api tests db/seed && black --check api tests db/seed && mypy api
k6 run loadtest/<scenario>.js
```

Lint, format, and type-check must pass before a change counts as done.

## Constraints

**Resource limits.** Hard ceiling for the 2 OCPU / 12 GB target:

| Service | RAM | CPU |
|---|---|---|
| opensearch | 3.5g | 1.0 |
| postgres | 1g | 0.25 |
| redis | 512m | 0.25 |
| api (FastAPI + gRPC) | 1g | 0.5 |
| nginx | 128m | 0.25 |

CPU sums to 2.25 against 2 available. The oversubscription is deliberate — don't
"fix" it by raising limits. Adding a service means adding a row here and checking
it still fits.

**OpenSearch heap stays ≤50% of its container limit** —
`OPENSEARCH_JAVA_OPTS=-Xms1792m -Xmx1792m` for a 3.5g container.

**Benchmarks run with these limits applied**, on any host. Numbers from an
uncapped run don't transfer to the VM and shouldn't be published.

**Cache keys are hashed**, never raw query text:
`search:{dataset}:{sha256(normalized_query)}:{limit_a}:{limit_b}`

**Redis has no persistence.** Don't enable AOF or RDB. Postgres is the source of
truth; losing the cache is expected and fine.

**No zero-downtime deploy exists** with one API replica behind a static Nginx
upstream. Don't claim or test for it.

**Port 22 stays open** on the Oracle security list alongside port 80 — CI/CD
deploys over SSH.

**The gRPC contract lives in [api/proto/search.proto](api/proto/search.proto)**,
not inline in Python.

**`fuzziness: AUTO` is `AUTO:3,6`** — 0 edits at 1–2 chars, 1 at 3–5, 2 at 6+.
The 2-char minimum query gets no fuzzy tolerance. Don't write tests against any
other description of it.

**Monitoring has no resource budget.** Size it against remaining headroom and add
a table row before deploying it.

**Deployment target is Docker Compose on Oracle Ampere A1, 2 OCPU / 12 GB.** Not
Kubernetes. Not 4 OCPU / 24 GB — Oracle cut that tier in June 2026.

## Datasets

`DATASETS` selects which are active; default `products`. `?dataset=` picks one
per request.

| Dataset | Indices | Data |
|---|---|---|
| `products` | `products`, `brands` | 1M products / 28,965 brands, rebuildable — see [docs/DATA.md](docs/DATA.md) |
| `food` | `restaurants`, `dishes` | **local-only, gitignored** |

The food dataset's source CSVs and mappings (`data/*.csv`,
`es/restaurants-index.json`, `es/dishes-index.json`) are private. Never commit
them.

Code must keep working when they're absent: skip disabled datasets instead of
raising, and mark tests that need the private mappings `skipif`.

## Conventions

- Python 3.11+, async throughout — no blocking calls in request handlers
- `structlog` JSON logs with `timestamp`, `level`, `service`, `trace_id`,
  `query`, `latency_ms`, `cache_hit`, `results_count`
- Secrets in `.env` only, never committed

## Don't

- Don't restate the constraints above in code comments or other docs — link here
  or to [docs/DECISIONS.md](docs/DECISIONS.md).
- Don't cite the private SRS from tracked files. Anyone who clones this repo
  doesn't have it, so `FR-xx` references are dead ends.
