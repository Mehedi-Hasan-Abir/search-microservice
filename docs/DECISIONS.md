# Decisions

The spec for this service was written before the code. Reviewing it line by line
turned up twelve problems — some contradictions, some factual errors about how
Elasticsearch behaves, one number that didn't survive its own arithmetic.

This document records what the spec said, why it was wrong, and what was built
instead. It's here because catching a bad requirement before implementing it is
cheaper than debugging the result, and because "we followed the spec" is not a
defence when the spec was wrong.

---

## The spec's throughput target didn't match its own math

**The spec said:** 1M users × 20% daily active × 3 searches each, over a 2-hour
peak, therefore **~200 queries/second**.

**The problem:** that arithmetic gives 200,000 × 3 ÷ 7,200s = **~83 QPS**. The
stated figure was 2.4x its own derivation. Either number could be defensible;
presenting one as the consequence of the other is not.

**Built instead:** kept 200 QPS as the target, and labelled it a rounded-up
figure with deliberate headroom over the ~83 QPS the model implies. Same target,
honest provenance. The benchmarks measure against 200.

## Benchmarks would have measured the wrong machine

**The spec said:** deploy to a 2 OCPU / 12 GB VM; benchmark locally on a Ryzen 7
5700X with 32 GB.

**The problem:** no instruction to constrain the local stack. Run as written,
every performance number would come from ~4x the cores and ~2.7x the RAM of the
actual target, then be published as if it described the VM.

**Built instead:** [docker-compose.bench.yml](../docker-compose.bench.yml) pins
the same `deploy.resources.limits` used in production, and the limits were
verified active with `docker inspect` before the run rather than assumed. The
[benchmark report](BENCHMARKS.md) states this in its first paragraph, because a
number without its constraints is not a measurement.

## The cache key was specified two incompatible ways — one with a live collision bug

**The spec said:** in one section, `search:{query_hash}`. In another,
`search:{normalized_query}:{limit_rest}:{limit_dish}`, truncated to 50
characters.

**The problem:** beyond being contradictory, the second version is broken. The
API accepts queries up to 100 characters, but the key truncates at 50. Any two
distinct queries sharing their first 50 characters collide, and one silently
serves the other's cached results. Silently — no error, no log line, just wrong
answers for whoever queried second.

It also puts raw user input into Redis keyspace, readable by anything that can
run `KEYS`.

**Built instead:**

```
search:{dataset}:{sha256(normalized_query)}:{limit_a}:{limit_b}
```

Full-length hash, so no truncation and no collisions. No user text in the
keyspace. Fixed-width keys, which Redis accounts for more predictably. The
`{dataset}` prefix namespaces datasets against each other. There's a
[test](../tests/test_query.py) asserting that two 60-character queries differing
only in the last character produce different keys.

## The OpenSearch heap was sized against Elastic's own guidance

**The spec said:** 3 GB JVM heap inside a 3.5 GB container. 85%.

**The problem:** Lucene keeps its most performance-critical structures in the OS
page cache, not the JVM heap. Elastic's documented guidance is to cap heap at
~50% of available memory for exactly this reason. At 85%, the page cache is
starved, GC pressure rises, and the container becomes a candidate for a cgroup
OOM kill — the precise failure the spec's own risk table was trying to avoid.

**Built instead:** `-Xms1792m -Xmx1792m` in a 3.5 GB container. Exactly half.
The [benchmarks](BENCHMARKS.md) confirm the 1M-product index occupies 538 MB of
store, so there's ample room.

## The fuzzy matching description was factually wrong

**The spec said:** `fuzziness: AUTO` allows 1 edit for 1–2 character terms and 2
edits for 3–5.

**The problem:** that's not what AUTO does. The real behaviour (`AUTO:3,6`) is:

| Term length | Spec claimed | Actually |
|---|---|---|
| 1–2 chars | 1 edit | **0 edits** |
| 3–5 chars | 2 edits | 1 edit |
| 6+ chars | — | 2 edits |

Combined with the spec's own 2-character minimum query length, this means the
shortest queries the API accepts get **zero** typo tolerance — the opposite of
what the spec implied. Anyone writing tests against the spec's description would
have written failing tests and then "fixed" working code.

**Built instead:** passing `"fuzziness": "AUTO"` to OpenSearch, which behaves
correctly regardless of what the spec said, and documenting the real behaviour
in [ARCHITECTURE.md](ARCHITECTURE.md). The 2-character floor is kept: at that
length, one edit reaches a large fraction of the dictionary and precision
collapses anyway.

## "Zero-downtime deployment" was not achievable as designed

**The spec said:** deploys are zero-downtime.

**The problem:** one FastAPI container behind a static Nginx upstream. During
`docker compose up -d`, Nginx returns connection-refused until the replacement
container passes its health check. That's a real gap, and no amount of health
checking closes it — Compose's `healthcheck` governs startup ordering, not
traffic routing.

**Built instead:** dropped the claim. [The runbook](runbook.md) documents the
expected gap. Closing it needs a second replica and a round-robin upstream,
which is a legitimate improvement but wasn't built, so it isn't claimed.

## CPU was oversubscribed by 37.5% without saying so

**The spec said:** a resource table summing to 2.75 vCPU of limits, against 2
OCPU available, annotated "Headroom: ~0".

**The problem:** "~0 headroom" describes being fully used. This is 37.5% *over*
the physical ceiling. Docker accepts it silently and containers throttle each
other under simultaneous load. The risk isn't the oversubscription — it's that
an undocumented one looks like an arithmetic mistake, and the next person
"fixes" it by raising limits, or spends an afternoon debugging OpenSearch
underperforming its nominal 1.0 CPU share.

**Built instead:** trimmed to 2.25 vCPU and documented as deliberate, in
[ARCHITECTURE.md](ARCHITECTURE.md) and in a comment in
[docker-compose.bench.yml](../docker-compose.bench.yml). The workload doesn't
saturate all services at once — OpenSearch idles while the API is CPU-bound, and
the reverse — so sizing each for simultaneous peak would waste most of a small
machine.

## The monitoring stack had no resource budget

**The spec said:** deploy Prometheus, Grafana, three exporters, cAdvisor, and
node_exporter.

**The problem:** the resource table had no line for any of it. That's 1.5–2.5 GB
of RAM against ~4.9 GB of headroom, and the most likely moment to hit the
ceiling is during a load test — exactly when the dashboards are supposed to be
useful.

**Built instead:** the app exposes Prometheus metrics at `/metrics` and logs
structured JSON, so the data is available. The collection stack is not deployed,
and the reason is written down rather than left as an unexplained gap. Adding it
means adding a row to the resource table first.

## Smaller things

**SSH wasn't in the exposed-ports list.** The spec named only port 80 as public,
while the CI/CD pipeline deploys over SSH from GitHub Actions. Port 22 has to be
open for the pipeline to work at all. Now stated explicitly in the
[runbook](runbook.md) instead of discovered during the first deploy.

**Redis AOF was listed as a security control but never enabled.** The spec
mentioned "Redis AOF on named volumes" in one section and never set
`appendonly yes` anywhere. Resolved by dropping the reference: Redis here is a
disposable cache, Postgres is the source of truth, and durability for a cache
buys write latency in exchange for nothing.

**"Readiness probe" implied orchestration that doesn't exist.** A
`/health/ready` endpoint doesn't remove a container from Nginx's upstream the
way a Kubernetes readiness gate would. Compose has no such mechanism. The
endpoint is genuinely useful for humans and scripts; it just doesn't gate
traffic, and [ARCHITECTURE.md](ARCHITECTURE.md) says so.

**The gRPC service had no contract.** "gRPC admin service for index management"
appeared three times in the spec with no method definitions anywhere. Not an
error — just genuinely unspecified. The contract now lives in
[api/proto/search.proto](../api/proto/search.proto) as an actual `.proto` file
rather than prose.

---

## Decisions made during the build

Not everything came from the spec review. Two changes came from running the
thing.

**The dataset abstraction.** The project started as food-delivery search. When a
1M-product e-commerce corpus was added, the choice was to fork the service or
generalize it. Generalizing won: `?dataset=` selects the index pair and response
shape, and `DATASETS` controls which are active per deployment. This also solved
a practical problem — the food data is personal and stays local, so a public
checkout runs products-only without the food code paths breaking startup.

**Benchmark scenarios F, G, and H were added after A–E proved too easy.** The
original scenarios reused a small query corpus that the in-process cache
absorbed entirely, so they measured cache lookups and never touched OpenSearch.
Adding 30,000 unique typo queries changed the picture and immediately exposed
two real bugs — a `KeyError` on every product cache hit and a Redis pool
exhaustion — that seven passing scenarios had missed. Details in
[BENCHMARKS.md](BENCHMARKS.md).
