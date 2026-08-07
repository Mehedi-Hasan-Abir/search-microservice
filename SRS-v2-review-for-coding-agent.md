# Review: SRS v2 — Defects That Could Misdirect an Implementing Agent

**Reviewed:** `Search_Microservice_SRS_v2_Updated.md`
**Purpose:** Flag spec-level contradictions, factual errors, and gaps that would cause a coding agent to build something broken, misleading, or insecure if implemented literally. This is not a general feasibility review — v2 already fixed the resource-tier and rate-limiter issues from v1. This is a line-level pass for correctness.

**How to use this:** Hand this alongside the SRS and `AGENTS.md`. Where this document and the SRS disagree, this document — and `AGENTS.md` — win.

---

## Critical — produces wrong output or a fabricated number

### 1. Local benchmark hardware isn't capped to match the deployment target
**Where:** §11 (Local Performance Benchmark Environment)
**Problem:** Benchmarking happens on a Ryzen 7 5700X (8C/16T, 32GB) with no instruction to constrain Docker Compose to the actual 2 OCPU / 12GB target from §12.2. Run as written, the agent will populate Appendix A with numbers from ~4x the cores and ~2.7x the RAM of the real deployment.
**Fix:** Apply the §12.2 resource limits during local benchmarking too — same `deploy.resources.limits` block, or `--cpus=2 --memory=12g` on the Compose invocation. Otherwise every number in Appendix A is fiction relative to the $0 VM.

### 2. Cache key format is defined two different, incompatible ways
**Where:** §6.3 (`search:{query_hash}`) vs. §9.2 (`search:{normalized_query}:{limit_rest}:{limit_dish}`, truncated to 50 chars)
**Problem:** Two different specs for the same key. The §9.2 version has a live bug: FR-06 allows queries up to 100 characters, but the key truncates at 50 — any two distinct 51–100 char queries sharing the first 50 characters collide and one serves the other's cached results.
**Fix:** Hash the normalized query (§6.3's approach). Delete the raw-text pattern in §9.2.

### 3. Monitoring stack has zero budget in the resource table
**Where:** §14 (Prometheus, Grafana, 3 exporters, cAdvisor, node_exporter) vs. §12.2 (resource budget)
**Problem:** §12.2 is already fully committed on CPU with ~4.9GB RAM headroom. §14's stack realistically adds 1.5–2.5GB RAM and non-trivial CPU, with no line item anywhere accounting for it. Built as-is, this risks OOM exactly during the load tests where the dashboards matter most.
**Fix:** Add a monitoring-stack row to the §12.2 table before deploying it, sized against actual headroom.

### 4. NFR-01's derivation doesn't produce its own stated number
**Where:** §4, NFR-01
**Problem:** "1M users × 20% DAU × 3 searches ÷ peak 2-hour window" = 200,000 × 3 ÷ 7,200s = **~83 QPS**, not the ~200 QPS stated next to it. Off by ~2.4x.
**Fix:** Either adjust an input so the math lands near 200 (e.g., a shorter peak window or more searches/session), or relabel 200 QPS as a rounded-up target with explicit margin over the ~83 QPS baseline.

---

## Should fix — technical inaccuracies that would misdirect implementation

### 5. Elasticsearch heap-to-container ratio violates Elastic's own sizing guidance
**Where:** §6.2 (3GB heap inside a 3.5GB container limit = 85%)
**Problem:** Elastic's documented guidance caps heap at ~50% of container memory, reserving the rest for the OS page cache Lucene depends on. 85% risks GC pressure and cgroup OOM-kill under load — the exact failure mode §16's risk table is trying to mitigate.
**Fix:** Either drop heap to ~1.75GB, or raise the container limit to ~6GB using available RAM headroom.

### 6. Fuzziness AUTO description is factually wrong
**Where:** §8.1
**Problem:** States "1 edit for 1-2 char terms, 2 edits for 3-5 chars." Elasticsearch's real default (`AUTO:3,6`) is 0 edits for 1–2 chars, 1 edit for 3–5, 2 edits for 6+. Combined with FR-06's 2-character minimum query length, this means the shortest allowed queries get **zero** fuzzy tolerance in reality — not the leniency the doc implies.
**Fix:** Correct the table. Passing `"fuzziness": "AUTO"` straight to ES will behave correctly regardless — just don't write tests or demo expectations against the wrong description.

### 7. "Zero-downtime" deploy claim doesn't hold for a single-instance service
**Where:** §13.3
**Problem:** A single FastAPI container behind a static Nginx upstream has a real gap during `docker-compose pull && up -d` — Nginx gets connection-refused until the new container passes its health check. True zero-downtime needs 2+ replicas with Nginx round-robin, which nothing here sets up.
**Fix:** Don't claim zero-downtime unless replicas are added. Otherwise, document the expected gap and factor it into the 99.0% availability SLI.

### 8. CPU budget is oversubscribed by 37.5%
**Where:** §12.2
**Problem:** 1.0 + 0.25 + 0.25 + 0.75 + 0.25 + 0.25 = **2.75 vCPU** of limits against **2 OCPU** available. Docker accepts this silently — containers just throttle each other under simultaneous full load. The table's "Headroom: ~0 (oversubscribed)" undersells that this is over the physical ceiling, not just fully used.
**Fix:** State explicitly in the compose file that this is intentional oversubscription, so the agent doesn't "fix" it by raising limits further, and doesn't mistake ES underperforming its nominal 1.0 vCPU share for a bug.

---

## Worth flagging — gaps the agent will otherwise fill in on its own, inconsistently

### 9. SSH access isn't in the exposed-ports list
**Where:** §12.3 only names port 80 as public; §13's CI/CD deploy step requires SSH from GitHub Actions.
**Fix:** State explicitly that port 22 stays open for CI, or move to a self-hosted runner on the VM.

### 10. Redis AOF referenced as a security control but never enabled
**Where:** §15.2 lists "Redis AOF on named volumes" but §6.3 never sets `appendonly yes`.
**Fix:** Since Redis here is a disposable cache (Postgres is the source of truth), drop the AOF reference rather than implement persistence that isn't needed.

### 11. "Readiness probe" language implies traffic gating that plain Nginx + Compose doesn't provide
**Where:** FR-09
**Problem:** A `/health/ready` endpoint alone doesn't remove a not-yet-ready container from Nginx's upstream the way a Kubernetes readiness gate would. Compose's `healthcheck:` only affects `depends_on` startup ordering.
**Fix:** One-line clarification so the agent doesn't assume more orchestration intelligence than Compose provides.

### 12. gRPC admin service has no method contract anywhere
**Where:** §6.1, §13.2, Deliverables checklist
**Problem:** "gRPC admin service for index management" is mentioned three times but no `.proto` exists — it's still an unchecked deliverable.
**Fix:** Not a bug, just know it's genuinely unspecified. The agent will have to design the contract; make sure it lands in a `.proto` file, not more prose.

---

*See `AGENTS.md` for these facts expressed as directives rather than descriptions — that's the file the agent should treat as authoritative during implementation.*
