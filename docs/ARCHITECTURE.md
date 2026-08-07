# Architecture

How a search request is served, and why each piece is shaped the way it is.

## The shape of the problem

Search over a million rows, on a machine with 2 CPUs and 12 GB of RAM, answering
in under 100 ms at ~200 requests/second. Nothing here is exotic. The constraint
is that the budget is small enough that lazy choices show up immediately as
latency.

Three decisions follow from that budget:

- **Postgres stays out of the read path.** It owns the data; OpenSearch owns
  the queries. A search never touches Postgres.
- **Cache before you search.** Most real query traffic repeats. Two cache layers
  absorb it before OpenSearch is asked anything.
- **Cap everything explicitly.** Every container has a CPU and memory limit, and
  benchmarks run with those limits applied. Numbers from an unconstrained laptop
  would be meaningless for the target VM.

## Request lifecycle

```
GET /search?q=Wireless%20Hedphones
     │
     ▼
┌─────────────────────────────────────────────────────────────┐
│ nginx        rate limit: 100 req/min per IP, burst 20        │
│              /bench/* bypasses the limit (load testing only) │
└──────────────────────────┬──────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────┐
│ FastAPI                                                      │
│  1. validate    2–100 chars, known + enabled dataset          │
│  2. normalize   lowercase, trim, strip control chars          │
│  3. key         search:{dataset}:{sha256(query)}:{limits}     │
└──────────────────────────┬──────────────────────────────────┘
                           ▼
                  ┌────────────────┐   hit   ┌──────────────────┐
                  │ L1: dict LRU   ├────────►│ return stored    │
                  │ 256 entries    │         │ JSON string      │
                  └────────┬───────┘         └──────────────────┘
                           │ miss
                           ▼
                  ┌────────────────┐   hit   ┌──────────────────┐
                  │ L2: Redis      ├────────►│ return + fill L1 │
                  │ 5 min TTL      │         └──────────────────┘
                  └────────┬───────┘
                           │ miss
                           ▼
                  ┌──────────────────────────────────────┐
                  │ OpenSearch — two queries, concurrent  │
                  │   products: title^3 brand^2 desc^1    │
                  │   brands:   brand^3                   │
                  │   fuzziness AUTO, prefix_length 1     │
                  └────────────────┬─────────────────────┘
                                   ▼
                        serialize once, write L1 + L2, return
```

### Why the cache key is hashed

The key is `sha256` of the normalized query, not the query itself:

```
search:products:a3f5…{64 hex chars}:8:2
```

Two reasons. Raw query text in a key means user input lands in Redis keyspace,
visible to anything with `KEYS` access. And an earlier draft of the spec
truncated raw keys at 50 characters while the API accepts 100 — any two queries
sharing their first 50 characters would have collided and served each other's
results. Hashing removes both problems, and a fixed-width key is friendlier to
Redis memory accounting.

The `{dataset}` segment namespaces the key so two datasets can't collide.

### Why two cache layers

Redis is fast, but it's still a network hop and a deserialization. The L1 is a
plain `OrderedDict` used as an LRU inside the process — a dictionary lookup, no
socket, no parse.

The payoff is visible in the benchmarks: the P95 for repeat queries is 3.2 ms,
and profiling attributes most of that to the HTTP layer rather than the lookup.
The L1 also protects Redis during traffic spikes on popular queries, which is
what keeps the 1000-user stress scenario from turning into a Redis bottleneck.

Both layers store the **already-serialized JSON string**. A cache hit does no
`json.dumps` — it hands the stored bytes straight to the response. This is why
cached responses cost almost nothing.

### Why Redis has no persistence

Redis runs with `--appendonly no` and no RDB snapshots, capped at 400 MB with
`allkeys-lru` eviction. It is a disposable cache. Every value in it can be
rebuilt from Postgres and OpenSearch, so durability would buy nothing and cost
write latency and disk. If Redis dies, the next request is slower. That is the
entire consequence.

## Data model

Postgres holds the canonical rows; OpenSearch holds a denormalized view built
for querying.

```
PostgreSQL                     OpenSearch
──────────                     ──────────
products  ──── reindex ──►     products    (title, brand, description,
  asin, title, brand,                       categories, popularity_score)
  description_indexed,
  price, categories       ──►  brands      (brand, product_count)
brands
```

Writes go to Postgres first, then a `Reindex` rebuilds the search view. Search
results are derived data, and treating them that way means a corrupted or
mis-mapped index is always recoverable without data loss.

`description_indexed` is a separate column from `description` — the indexed copy
is truncated and cleaned for search, while the original is kept intact. It keeps
index size down without discarding source data.

### Index design

Both indices use a custom analyzer: standard tokenizer, lowercase, and a synonym
filter loaded from [es/analysis/synonyms.txt](../es/analysis/synonyms.txt).

Field boosts encode what a match is worth:

| Field | Boost | Reasoning |
|---|---|---|
| `title` | 3.0 | The strongest signal of what a product is |
| `brand` | 2.0 | Users search brand names directly |
| `description` | 1.0 | Broad but noisy |
| `category_keywords` | 1.0 | Catches category-level intent |

### How fuzzy matching actually behaves

Queries use `"fuzziness": "AUTO"`, which is Elasticsearch/OpenSearch shorthand
for `AUTO:3,6`:

| Term length | Edits allowed |
|---|---|
| 1–2 chars | **0** |
| 3–5 chars | 1 |
| 6+ chars | 2 |

Worth stating plainly because it's easy to get wrong: the shortest queries the
API accepts (2 characters) get **no** typo tolerance at all. That's correct
behaviour, not a bug — at two characters, one edit reaches most of the
dictionary and precision collapses.

`prefix_length: 1` requires the first character to match exactly. This is the
single most important performance setting in the query: without it, every fuzzy
term scans a far larger slice of the term dictionary. `max_expansions: 50` caps
how many variants each term expands into.

The high-cardinality benchmark exists to measure exactly this cost — see
[BENCHMARKS.md](BENCHMARKS.md) scenario F, where P95 rises to 1.2 s because
every query is novel and OpenSearch does real fuzzy work on all of them.

## Resource budget

Every container is capped. These are the same limits used during benchmarking.

| Service | RAM | CPU |
|---|---|---|
| OpenSearch | 3.5 GB | 1.0 |
| PostgreSQL | 1 GB | 0.25 |
| Redis | 512 MB | 0.25 |
| api (FastAPI + gRPC) | 1 GB | 0.5 |
| Nginx | 128 MB | 0.25 |
| **Total** | **~6.1 GB** | **2.25** |

Two things to notice.

**CPU is deliberately oversubscribed** — 2.25 allocated against 2 available.
Docker allows this; containers throttle each other only when all of them
saturate simultaneously, which doesn't happen in this workload. OpenSearch is
idle while the API is CPU-bound, and vice versa. Sizing each service for
simultaneous peak would waste most of the machine.

**The OpenSearch heap is 1792 MB, exactly half its 3.5 GB container.** Lucene
relies on the OS page cache for its data structures, so giving the JVM more than
half starves the thing that actually makes search fast. An earlier spec draft
called for a 3 GB heap in the same container — 85% — which risks GC pressure and
cgroup OOM-kills under load.

The API's 0.5 CPU cap is the system's real ceiling. The stress benchmark tops
out at 1046 req/s with OpenSearch, Redis, and Postgres all idle: it's Python
serializing JSON, nothing else.

## The admin interface

Index management runs over gRPC on port 50051, never exposed publicly — only
Nginx's port 80 is. The contract is in
[api/proto/search.proto](../api/proto/search.proto):

| Method | Does |
|---|---|
| `Reindex(full)` | Rebuild indices from Postgres |
| `FlushCache` | Drop all `search:*` keys |
| `GetIndexStats` | Per-index document counts |
| `Health` | Dependency status |

gRPC rather than REST because these are internal operations with a typed
contract, invoked by operators and scripts rather than browsers. Keeping them
off the public API surface means there's no admin route to accidentally expose.

## Multiple datasets

The service can serve more than one dataset from one deployment. `DATASETS`
controls which are active:

```bash
DATASETS=products        # default
DATASETS=products,food   # both, if the food data is present locally
```

A dataset maps to a pair of indices and a response shape:

| Dataset | Indices | Returns |
|---|---|---|
| `products` | `products`, `brands` | `{products, brands}` |
| `food` | `restaurants`, `dishes` | `{restaurants, dishes}` |

Requesting a disabled dataset returns 422 with an explicit message rather than a
confusing empty result. Startup skips indices belonging to disabled datasets, so
a deployment that lacks a dataset's mapping files boots normally instead of
crashing.

This exists because the project began as a food-delivery search corpus. That
data is personal and stays local, but the code paths are still real, tested, and
useful as a demonstration that the service isn't hardcoded to one schema.

## Observability

Structured JSON logs via `structlog`, one line per request:

```json
{"event":"search","trace_id":"a3f5c2","query":"wireless hedphones",
 "latency_ms":2.7,"cache_hit":true,"results_count":10,"level":"info"}
```

`cache_hit` and `latency_ms` on every line are what make it possible to reason
about cache behaviour under load without a profiler. Prometheus metrics are
exposed at `/metrics` via `prometheus-fastapi-instrumentator`.

There is no Prometheus/Grafana stack deployed. It would need 1.5–2.5 GB of RAM,
and adding it without a line in the resource table above is how you get an OOM
kill during the exact load test the dashboards were meant to observe.

## What this deliberately doesn't do

Being explicit about the edges:

- **No zero-downtime deploys.** One API container behind a static Nginx upstream
  means `docker compose up -d` has a real gap while the container restarts. That
  would need a second replica and round-robin upstream.
- **No authentication.** The public API is read-only search. The admin gRPC
  service is unauthenticated but reachable only from inside the Docker network.
- **No Kubernetes.** Docker Compose on one VM. At this scale, an orchestrator
  would cost more resources than the service it manages.
- **Health checks don't gate traffic.** Compose's `healthcheck` affects startup
  ordering via `depends_on`, and nothing more. Nginx has a static upstream, so
  `/health/ready` reports readiness — it doesn't remove a container from
  rotation the way a Kubernetes readiness probe would.
