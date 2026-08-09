# Benchmarks

Load tests against 1,000,000 products and 28,965 brands, run 2026-08-07.

**All numbers below were measured with the production container limits already
applied** — 0.5 CPU for the API, 1.0 for OpenSearch, 3.5 GB heap ceiling, and so
on. The host is an 8-core desktop, but the containers never saw more than the
target VM would give them. An uncapped run would have produced faster, useless
numbers.

Every scenario finished with **0% HTTP errors**.

## Headline

| Scenario | Users | Throughput | P50 | P95 | Verdict |
|---|---|---|---|---|---|
| **B** Sustained, warm cache | 200 | 179.5 req/s | 1.75 ms | **3.17 ms** | target met, 30x margin |
| **G** Sustained, unseen queries | 200 | 179 req/s | 2.61 ms | **13.1 ms** | target met, 7x margin |
| **F** Unthrottled, all-novel | 300 | 594 req/s | 399 ms | 1.20 s | real fuzzy cost |
| **C** Stress ceiling | 1000 | 1046 req/s | 894 ms | 1.19 s | saturation point |

The design target was P95 under 100 ms at roughly 200 req/s. Scenarios B and G
are the ones that answer it — B for repeat traffic, G for traffic where every
query is new. Both pass comfortably.

## Full results

| Scenario | VUs | Throughput | P50 | P90 | P95 | P99 | Max | What it measures |
|---|---|---|---|---|---|---|---|---|
| A — Baseline | 50 | 43.5 req/s | 1.90 ms | 2.47 ms | 2.69 ms | 3.32 ms | 54.3 ms | Warm cache, light load |
| B — Sustained | 200 | 179.5 req/s | 1.75 ms | 2.69 ms | **3.17 ms** | 4.96 ms | 67.4 ms | The actual SLA target |
| C — Stress | 1000 | 1046 req/s | 894 ms | 1.09 s | 1.19 s | 1.40 s | 1.70 s | Where it breaks down |
| D — Cold start | 500 | 1045 req/s | 402 ms | 517 ms | 604 ms | 815 ms | 1.40 s | Empty caches, restarted API |
| E — Fuzzy storm | 300 | 982 req/s | 290 ms | 398 ms | 495 ms | 604 ms | 1.00 s | Typos from a small corpus |
| F — High-card fuzzy | 300 | 594 req/s | 399 ms | 779 ms | **1.20 s** | 1.69 s | 2.10 s | 30K unique typos, ~0% cache hits |
| G — High-card sustained | 200 | 179 req/s | 2.61 ms | 9.63 ms | **13.1 ms** | 70.5 ms | 377 ms | Same corpus, paced to 200 req/s |
| H — Mixed 80/20 | 300 | 716 req/s | 341 ms | 602 ms | 794 ms | 1.10 s | 2.10 s | Realistic warm + novel blend |

## What the numbers mean

**Cache hits cost almost nothing.** A and B land at 2.69 ms and 3.17 ms P95.
Both cache layers store pre-serialized JSON, so a hit is a dictionary lookup and
a byte copy — no query, no parse, no re-serialization.

**A million documents is not the bottleneck.** Scenario G runs 200 users against
30,000 distinct typo queries, paced to a realistic rate, and holds P95 at 13 ms.
Once the L1 LRU absorbs repeats, the occasional trip to OpenSearch is cheap.
Index size was never the problem.

**Fuzzy matching is expensive when every query is new.** Scenario F removes the
pacing: 300 users, unthrottled, over 30,000 unique queries, so the cache hit
rate is approximately zero. P95 rises to 1.2 s. This is the honest cost of
`fuzziness: AUTO` across 1M documents with no cache to hide behind, and it's the
number worth knowing before promising anything about novel-query traffic.

Scenarios A–E reuse a small warm query corpus that the L1 cache absorbs, so
OpenSearch is barely involved. That's why F and G were added — without them the
benchmark would only be measuring the cache.

**The ceiling is Python, not search.** At 1000 users the system tops out at 1046
req/s with the API pinned at its 0.5 CPU cap while OpenSearch, Redis, and
Postgres sit idle. Scaling further is a matter of raising that cap or adding a
replica — not of tuning search.

**The index is small.** 538 MB of store (513 MB primary) for 1M products, inside
a 3.5 GB container with a 1.75 GB heap. Comfortable margin.

## Two bugs the load tests found

Both were invisible until scenario F, and both had the same root cause: code
written when the food dataset was the only dataset, never re-examined when
products was added.

**1. Cache reads crashed on every product hit — 69.5% failure rate.**

`cache_get_raw` counted cached results using a hard-coded field name from the
food dataset. Product cache entries use `products`/`brands` keys, so every Redis
hit raised `KeyError`. It went unnoticed because scenarios A–E hit the L1 cache
almost exclusively; F was the first test to exercise the Redis path at volume.
Fixed by counting any list-valued field in the payload.

**2. Redis connection pool exhaustion.**

`max_connections=50` was sized for cache-warm traffic. 300 concurrent users at
roughly 0% cache hit rate all reach Redis simultaneously, and the pool ran dry
with `Too many connections`. Raised to 1000.

Both were fixed and F was re-run clean — the table above is the post-fix run.

The takeaway isn't the bugs themselves; it's that a benchmark which only
exercises the happy path finds nothing. Scenario F was designed to defeat the
cache, and that's exactly why it found what the other seven missed.

## Method

### Environment

| | |
|---|---|
| Host | AMD Ryzen 7 5700X, 8C/16T, 32 GB, Windows + Docker Desktop 29.6.1 |
| Docker VM | 10 GB RAM, 6 CPU |
| Stack | OpenSearch 2.14.0, Redis 7.2.4, PostgreSQL 16.3, Nginx 1.27, k6 v2.1.0 |
| Data | 1,000,000 products / 28,965 brands, verified via `_count` |
| Limits | `deploy.resources.limits` applied and **verified via `docker inspect`** |

The last row matters most. Benchmarking on unconstrained hardware and reporting
those numbers as if they described a 2-CPU VM is the easiest way to produce
impressive fiction. The limits were confirmed active on the running containers,
not merely written in a compose file.

### Query corpus

The high-cardinality corpus is 29,811 unique queries generated from actual
product titles: the top 10,000 meaningful words (stop-words removed), each given
three deterministic typo variants — adjacent-key substitution, dropped
character, collapsed double letter, and transposition.

Roughly 47% land in the 3–5 character range where `fuzziness: AUTO` allows one
edit, and 52% are 6+ characters where it allows two. (The remaining 1.6% are
under 3 characters and get no fuzzy tolerance at all — see
[ARCHITECTURE.md](ARCHITECTURE.md).) This makes the corpus a genuine test of
fuzzy matching, not just of cache lookups.

### Running them

```bash
docker compose -f docker-compose.yml -f docker-compose.bench.yml up -d
k6 run loadtest/scenario_b_sustained.js
```

The overlay pins the resource limits explicitly, so a benchmark can't
accidentally run uncapped. Traffic goes through Nginx's `/bench` path, which
skips the 100 req/min public rate limit — otherwise the rate limiter, not the
service, would be what you measured.

Scenario D requires flushing Redis first (`redis-cli FLUSHALL`) and restarting
the API to clear the in-process L1 cache. Skipping the restart measures a warm
L1 against a cold Redis, which is not a cold start.

Raw artifacts — k6 JSON exports, metric streams, per-container stats — are under
`loadtest/out/` and are gitignored for size.

## Caveats

- **One host, one run per scenario.** No repeat trials, no confidence intervals.
  These are indicative, not statistically rigorous.
- **The host is not the target VM.** Container limits match Oracle's Ampere A1
  shape, but CPU architecture (x86 vs ARM), memory bandwidth, and disk differ.
  Expect different absolute numbers there.
- **Scenario C is a ceiling, not an SLA.** 1046 req/s comes with a 1.19 s P95.
  It describes where the system saturates, not what it should be asked to serve.
- **No sustained soak test.** The longest run is minutes, not hours, so slow
  memory leaks or index-merge pressure over time would not show up here.

## Charts

A rendered version of these tables lives in
[assets/benchmarks.html](assets/benchmarks.html) — open it in a browser.
[assets/VISUALS.md](assets/VISUALS.md) covers how to turn these numbers into
presentable images.
