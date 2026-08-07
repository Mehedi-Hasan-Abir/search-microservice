# System Requirements Specification & System Design Proposal

## Search Microservice for Food Discovery Platform

---

**Document Version:** 2.0  
**Date:** August 2026  
**Status:** Updated Draft  
**Prepared For:** Demo Project & Architecture Showcase  
**Scale:** 1M Users | 20K Restaurants | 100K Dishes | ~200 QPS Realistic Peak | 1,000 QPS Stress Ceiling

---

## 1. Executive Summary

This document defines the requirements, architecture, and deployment strategy for a **Search Microservice** designed to power food discovery across a platform aggregating 20,000 restaurants and 100,000 menu items. The service handles text-based fuzzy search queries, returning the top 5 most relevant restaurants and top 5 most relevant dishes per query (10 results total).

The system is architected as an independent microservice using **Python (FastAPI + gRPC)**, decoupled from core business services, and designed to demonstrate production-grade patterns within a **zero-cost infrastructure footprint**. This revision corrects resource assumptions following Oracle Cloud's June 2026 Always Free tier reduction, reframes performance targets to align with realistic traffic patterns, and expands operational rigor through monitoring, CI/CD, security, and local benchmarking disciplines.

---

## 2. Business Requirements

| ID | Requirement | Priority |
|---|---|---|
| BR-01 | Users must discover restaurants and dishes through a single, unified search interface. | High |
| BR-02 | Search must tolerate common typographical errors (fuzzy matching). | High |
| BR-03 | Results must be ranked by relevance, not merely filtered by exact match. | High |
| BR-04 | The system must sustain realistic peak concurrency (~200 QPS) with headroom to stress-test at 1,000 QPS. | High |
| BR-05 | No geospatial filtering is required; search is purely text/relevance driven. | High |
| BR-06 | The demo must be deployable at zero recurring cost for portfolio showcase. | Medium |
| BR-07 | Response latency must remain sub-200ms at the 95th percentile under realistic load. | High |

---

## 3. Functional Requirements

### 3.1 Search API

| ID | Requirement | Details |
|---|---|---|
| FR-01 | Unified Search Endpoint | A single query parameter `q` drives search across both restaurants and dishes. |
| FR-02 | Dual-Index Results | Each response contains two distinct arrays: `restaurants` (max 5) and `dishes` (max 5). |
| FR-03 | Fuzzy Text Matching | Queries must match against names, cuisines, tags, and descriptions with typo tolerance (Levenshtein distance). |
| FR-04 | Relevance Scoring | Results ordered by composite relevance score (text match quality + business signals). |
| FR-05 | Empty Result Handling | Graceful degradation when no matches found (empty arrays, HTTP 200). |
| FR-06 | Input Validation | Minimum query length: 2 characters. Maximum: 100 characters. Sanitization against injection. |

### 3.2 Restaurant Index Fields

- `restaurant_id` (keyword)
- `name` (text, fuzzy-enabled, boost ×3)
- `cuisine_type` (text/keyword, boost ×2)
- `tags` (text/keyword)
- `rating` (float, sort signal)
- `is_active` (boolean, filter)

### 3.3 Dish Index Fields

- `dish_id` (keyword)
- `restaurant_id` (keyword, foreign linkage)
- `name` (text, fuzzy-enabled, boost ×3)
- `description` (text, boost ×1)
- `tags` (text/keyword)
- `price` (float, optional sort)
- `popularity_score` (float, sort signal)

### 3.4 Administrative Functions

| ID | Requirement | Details |
|---|---|---|
| FR-07 | Index Seeding | Bulk ingestion of 20K restaurants and 100K dishes into search engine at deployment. |
| FR-08 | Index Refresh | Ability to manually trigger re-indexing when source data changes (demo scope). |
| FR-09 | Health Checks | Liveness and readiness probes for orchestration and monitoring. |

---

## 4. Non-Functional Requirements

| ID | Requirement | Target | Rationale |
|---|---|---|---|
| NFR-01 | Realistic Peak Throughput | ~200 QPS sustained | 1M users × 20% DAU × 3 searches ÷ peak 2-hour window |
| NFR-02 | Stress Ceiling | 1,000 QPS (aspirational) | Demonstrates architectural headroom; not a committed SLA |
| NFR-03 | Response Latency (P50) | < 30ms | Snappy user experience for cached/common queries |
| NFR-04 | Response Latency (P95) | < 100ms | Acceptable under normal load |
| NFR-05 | Response Latency (P99) | < 200ms | Ceiling for cache misses and complex fuzzy queries |
| NFR-06 | Availability | Best-effort ~99.0% (single-VM demo) | Single-region, single-VM; no redundancy. Documented as limitation, not guarantee |
| NFR-07 | Data Durability | Source of truth in PostgreSQL; search index rebuildable | ES/OpenSearch is a derived view, not authoritative |
| NFR-08 | Horizontal Scalability | Stateless API layer; new nodes join via load balancer | Future-proofing beyond demo |
| NFR-09 | Zero Infrastructure Cost | $0/month for demo hosting | Oracle Cloud Always Free Tier constraint (2 OCPU / 12 GB) |

---

## 5. System Architecture

### 5.1 Architectural Style

**Microservices Architecture** with **Materialized View / Search-Replica Pattern**.

The Search Microservice is a **read-optimized, independently deployable unit**. It does not own the canonical restaurant/dish data; it maintains a **derived search-optimized index** synchronized from the Source-of-Truth database via batch ETL. This is distinct from CQRS: there is no event-driven command side or separate write model; rather, PostgreSQL remains the sole authority and the search index is a periodically refreshed projection.

### 5.2 High-Level Component Diagram

```
┌─────────────────────────────────────────────────────────────────────┐
│                         CLIENT LAYER                                 │
│              (Mobile App / Web Frontend / Demo cURL)                │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│                      API GATEWAY / REVERSE PROXY                     │
│                         (Nginx — Port 80)                            │
│            Rate Limiting │ Request Routing │ Static Assets            │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
              ┌────────────────┴────────────────┐
              │                                 │
              ▼                                 ▼
┌─────────────────────────┐         ┌─────────────────────────┐
│   REST API (FastAPI)    │         │   gRPC API (Internal)   │
│   Public-facing         │         │   Inter-service / Admin │
│   Port: 8000            │         │   Port: 50051           │
└───────────┬─────────────┘         └─────────────────────────┘
            │
            ▼
┌─────────────────────────────────────────────────────────────────────┐
│                      SEARCH SERVICE CORE (Python)                    │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────────┐  │
│  │ Query Parser │  │ Cache Check  │  │ Result Aggregator        │  │
│  │ (Validation) │  │ (Redis)      │  │ (Merge + Deduplicate)    │  │
│  └──────────────┘  └──────────────┘  └──────────────────────────┘  │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
              ┌────────────────┴────────────────┐
              │                                 │
              ▼                                 ▼
┌─────────────────────────┐         ┌─────────────────────────┐
│      Redis Cache        │         │  Elasticsearch /        │
│   Hot Query Results     │         │  OpenSearch Cluster     │
│   Autocomplete Index    │         │  (Single-Node Demo)     │
│   Rate Limit Counters   │         │                         │
└─────────────────────────┘         │  ┌─────────────────┐    │
                                    │  │ restaurants idx │    │
                                    │  │   (20K docs)    │    │
                                    │  └─────────────────┘    │
                                    │  ┌─────────────────┐    │
                                    │  │   dishes idx    │    │
                                    │  │  (100K docs)    │    │
                                    │  └─────────────────┘    │
                                    └─────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│                    SOURCE OF TRUTH (PostgreSQL)                      │
│              restaurants table │ dishes table │ audit_log            │
└─────────────────────────────────────────────────────────────────────┘
```

### 5.3 Communication Patterns

| Pattern | Protocol | Use Case |
|---|---|---|
| Client → Search Service | HTTP/1.1 + JSON | Public API, browser/mobile compatibility |
| Internal Service Mesh | gRPC (HTTP/2) | High-performance internal communication, admin tooling |
| Async Data Sync | Batch / Cron | PostgreSQL → Search Engine index refresh |

---

## 6. Component Specifications

### 6.1 Search Microservice (FastAPI + gRPC)

**Runtime:** Python 3.11+  
**Frameworks:** FastAPI (public REST), grpcio (internal/admin)  
**Responsibilities:**
- Parse, validate, and sanitize incoming search queries
- Check Redis cache layer before hitting search engine
- Dispatch parallel queries to Restaurant Index and Dish Index
- Aggregate, rank, and format unified response
- Expose health check endpoints (`/health/live`, `/health/ready`)
- Expose gRPC admin service for index management

**Resource Allocation (Demo — Oracle 2 OCPU / 12 GB):** 1 GB RAM, 0.75 vCPU (2 Uvicorn workers + gRPC server)

### 6.2 Search Engine: Elasticsearch / OpenSearch

**Role:** Inverted index for full-text + fuzzy search  
**Deployment Mode:** Single-node (demo) / 3-node cluster (production future)  
**Index Strategy:**
- Separate indices per entity type (`restaurants`, `dishes`) for independent scaling
- Custom analyzers: standard tokenizer → lowercase → edge n-gram (autocomplete) → synonym filter
- Fuzziness: `AUTO` (1 edit for 1-2 char terms, 2 edits for 3-5 chars)
- Sharding: 1 primary shard per index (sufficient for 120K docs)
- Replication: 0 replicas (demo) / 1 replica (production)

**Performance Reality Check:** Each API search fans out to **two** fuzzy multi-match queries (restaurants + dishes). At 1,000 API QPS, the index layer sees **2,000 fuzzy queries/sec**. Fuzzy/edit-distance queries are significantly more CPU-intensive than exact-match. The 1,000 QPS target is a **stress ceiling** to measure degradation, not a sustainable operating point on a single-node free-tier VM.

**Resource Allocation (Demo — Oracle 2 OCPU / 12 GB):** 3 GB heap, 3.5 GB container limit, 1 vCPU

### 6.3 Cache Layer: Redis

**Role:** Reduce search engine load, absorb repeated queries  
**Data Structures:**
- `STRING` with TTL: Cached search results (`search:{query_hash}`)
- `ZSET`: Trending query suggestions
- `STRING`: Rate limit counters (sliding window)

**Eviction Policy:** `allkeys-lru`  
**Resource Allocation (Demo):** 512 MB RAM

### 6.4 Source of Truth: PostgreSQL

**Role:** Canonical data store for restaurants and dishes  
**Schema:** Normalized relational schema with indexes on `id`, `name`, `updated_at`  
**Sync Strategy:** Batch full-refresh on deployment; demo scope does not require CDC  
**Resource Allocation (Demo):** 1 GB RAM

### 6.5 Reverse Proxy: Nginx

**Role:** TLS termination (if domain attached), static file serving, upstream load balancing  
**Configuration:**
- Upstream to FastAPI Uvicorn workers
- **Public rate limiting:** 100 req/min per IP (demo-facing traffic)
- **Load-test bypass:** Separate internal port or allowlisted source IPs for k6 benchmarking (resolves contradiction with 1,000-VU stress tests)
- Gzip compression for JSON responses

---

## 7. Data Flow & Integration

### 7.1 Search Query Flow (Happy Path)

1. **Client** sends `GET /search?q=biryani`
2. **Nginx** receives request, applies rate limit check (public tier)
3. **FastAPI** validates query (length, sanitization)
4. **Cache Check:** Redis queried for key `search:biryani`
   - **Cache Hit:** Return stored JSON immediately (< 10ms)
   - **Cache Miss:** Proceed to Step 5
5. **Parallel Search:** Two async queries dispatched to ES:
   - Query A: `restaurants` index, `size: 5`, fuzzy multi-match on `name^3`, `cuisine^2`, `tags`
   - Query B: `dishes` index, `size: 5`, fuzzy multi-match on `name^3`, `description`, `tags`
6. **Aggregation:** Results merged into unified JSON structure
7. **Cache Write:** Result stored in Redis with 5-minute TTL
8. **Response:** JSON returned to client

### 7.2 Index Population Flow

1. **Seed Script** connects to PostgreSQL
2. Fetches all 20K restaurants and 100K dishes
3. Transforms to ES bulk index format
4. Submits `_bulk` request to Elasticsearch
5. Verifies index health and document count
6. Marks service as `ready` for traffic

---

## 8. Search Strategy & Relevance Design

### 8.1 Fuzzy Matching Configuration

| Parameter | Value | Justification |
|---|---|---|
| Algorithm | Levenshtein distance (Damerau-Levenshtein) | Industry standard typo tolerance |
| `fuzziness` | `AUTO` | Adapts to query length |
| `prefix_length` | 1 | First character must match (performance + accuracy) |
| `max_expansions` | 50 | Limits combinatorial explosion on fuzzy terms |
| `operator` | `OR` | Broader match surface for discovery |

### 8.2 Scoring & Ranking

**Restaurant Ranking Signals:**
1. Text relevance score (BM25) — primary
2. `rating` (float) — tiebreaker
3. `is_active` (boolean filter, must be true)

**Dish Ranking Signals:**
1. Text relevance score (BM25) — primary
2. `popularity_score` (float) — tiebreaker
3. `price` (optional user sort, not default)

### 8.3 Search Quality Improvements

| Enhancement | Implementation | Scope |
|---|---|---|
| Typo Normalization | Pre-process common misspellings (`biriyani` → `biryani`) before ES query | Immediate |
| Unicode Normalization | NFKC normalization for consistent handling of special characters | Immediate |
| Lowercasing | Standard tokenizer lowercases all terms | Immediate |
| Synonyms | `synonyms.txt` file in ES analyzer (`burger` ↔ `hamburger`) | Immediate |
| Bangla / Banglish Normalization | Transliteration map for Romanized Bengali (`bhuna` → `ভুনা`) | Future |
| Edge N-gram Autocomplete | `min_gram: 2`, `max_gram: 10` on name fields for typeahead | Future |

---

## 9. Caching Strategy

### 9.1 Multi-Layer Cache Hierarchy (Cascading)

These figures represent **cumulative** absorption of remaining traffic at each layer, not independent hit rates against total traffic.

| Layer | Technology | Effect | Remaining Traffic After Layer |
|---|---|---|---|
| L1 — Application | Python LRU (in-process) | Absorbs ~10-15% of repeated queries | 85-90% reaches L2 |
| L2 — Distributed | Redis | Absorbs ~50-60% of remaining traffic | ~35-40% reaches ES |
| L3 — Search Engine | ES Request Cache / Filter Cache | Minimal impact on scored fuzzy multi-match queries; primarily benefits exact-repeat filter clauses | ~30-35% executes fresh fuzzy search |

**Note:** Elasticsearch's query cache primarily accelerates **filter context** (e.g., `is_active: true`, `term` queries) and repeated **exact** queries. Scored fuzzy `multi_match` queries in **query context** bypass the request cache. The L3 figure above reflects filter-context caching only; fuzzy query results are not cached by ES internally.

### 9.2 Cache Key Design

```
Key Pattern: search:{normalized_query}:{limit_rest}:{limit_dish}
Example: search:biryani:5:5
Normalization: lowercase, stripped punctuation, max 50 chars
```

### 9.3 Cache Invalidation

- **Time-based:** 5-minute TTL on all search result keys
- **Manual:** Admin endpoint to flush search cache on index refresh
- **No active invalidation** in demo scope (acceptable staleness window)

---

## 10. Load Testing & Performance Validation Plan

### 10.1 Testing Objectives

| Objective | Metric | Tool |
|---|---|---|
| Validate latency targets | P50, P95, P99 response times | k6 |
| Validate throughput ceiling | Max sustainable QPS | k6 |
| Identify saturation points | CPU, RAM, ES heap pressure | htop, ES monitoring API, Prometheus |
| Cache effectiveness | Hit/miss ratio | Redis INFO, Prometheus |

### 10.2 Test Scenarios

**Scenario A — Baseline Warmup**
- Duration: 2 minutes
- Load: 50 virtual users, constant arrival
- Purpose: Establish baseline metrics

**Scenario B — Sustained Realistic Load**
- Duration: 5 minutes
- Load: 200 virtual users (~200 QPS)
- Purpose: Validate P95 < 100ms under expected production peak

**Scenario C — Stress Ceiling**
- Duration: 3 minutes
- Load: 1,000 virtual users
- **Prerequisite:** k6 traffic routed through internal Nginx upstream (bypasses 100 req/min public rate limit) OR source IP allowlisted
- Purpose: Measure degradation point and architectural headroom; **not** a committed SLA

**Scenario D — Cache Cold Start**
- Duration: 2 minutes
- Precondition: Redis flushed
- Load: 500 virtual users
- Purpose: Measure ES direct-query performance without cache assistance

**Scenario E — Fuzzy Storm**
- Duration: 2 minutes
- Query pattern: Intentionally misspelled terms (`biriyani`, `piza`, `brger`, `coffe`, `susshi`)
- Load: 300 virtual users
- Purpose: Measure CPU impact of fuzzy expansions on ES single-node

### 10.3 Query Corpus for Testing

A representative set of 20 queries will be used, weighted by expected real-world frequency:
- High frequency: `biryani`, `pizza`, `burger`, `coffee`, `tea`
- Medium frequency: `sushi`, `pasta`, `steak`, `salad`, `sandwich`
- Low frequency: `ramen`, `tacos`, `dim sum`, `falafel`, `kebab`
- Typo variants: `biriyani`, `piza`, `brger`, `coffe`, `susshi`

### 10.4 Success Criteria

| Metric | Target | Failure Action |
|---|---|---|
| P50 Latency | ≤ 30ms | Investigate cache configuration |
| P95 Latency | ≤ 100ms | Add Redis memory or tune ES query complexity |
| P99 Latency | ≤ 200ms | Consider query result size reduction or disable fuzzy at high load |
| Error Rate | < 0.1% | Review connection pooling and timeouts |
| ES CPU | < 80% sustained | Reduce `max_expansions` or shard count |

---

## 11. Local Performance Benchmark Environment

Before cloud deployment, all performance validation occurs on local hardware to establish a reproducible baseline independent of cloud provider capacity constraints.

### 11.1 Benchmark Hardware

| Component | Specification |
|---|---|
| CPU | AMD Ryzen 7 5700X (8C/16T) |
| RAM | 32 GB DDR4 |
| Storage | NVMe SSD |
| OS | Ubuntu 22.04 LTS / WSL2 |

### 11.2 Benchmark Software Stack

| Component | Version |
|---|---|
| Docker Engine | 26.x |
| Docker Compose | 2.26.x |
| Python | 3.11+ |
| k6 | 0.50+ |
| Elasticsearch / OpenSearch | 8.14 / 2.14 |

### 11.3 Metrics to Collect

| Category | Metric | Tool |
|---|---|---|
| Throughput | Queries per second (QPS) | k6 |
| Latency | P50, P95, P99, max | k6 |
| System | CPU utilization (% per core) | `htop`, Prometheus `node_exporter` |
| System | RAM utilization (GB, %) | `htop`, Prometheus |
| JVM | ES heap usage (GB, %) | ES `_nodes/stats` API, Prometheus |
| JVM | GC pause times | ES `_nodes/stats` API |
| Cache | Redis hit/miss ratio | `redis-cli INFO stats`, Prometheus |
| Cache | Redis memory usage | `redis-cli INFO memory`, Prometheus |
| Network | Request/response throughput | k6, Nginx access logs |
| Errors | HTTP 4xx/5xx rate, timeout rate | k6, Nginx error logs |

### 11.4 Benchmark Procedure

1. **Environment Setup:** Start full Docker Compose stack on benchmark machine
2. **Data Seeding:** Load 20K restaurants and 100K dishes; verify index counts
3. **Warm-up Run:** 5-minute sustained load at 50 VUs to warm caches and JVM
4. **Baseline Capture:** Run Scenarios A-E sequentially, recording all metrics
5. **Bottleneck Identification:** Identify first component to saturate (CPU, memory, I/O, network)
6. **Tuning Iteration:** Adjust resource limits, worker counts, or query parameters; re-run
7. **Final Report:** Document stable configuration and maximum sustainable QPS

---

## 12. Infrastructure & Deployment

### 12.1 Hosting Strategy: Oracle Cloud Always Free Tier

**Critical Update (June 2026):** Oracle reduced the Always Free Ampere A1 allocation from **4 OCPU / 24 GB RAM** to **2 OCPU / 12 GB RAM** for free-tier accounts. Pay-As-You-Go (PAYG) accounts may still receive 4/24 at no charge, but this requires attaching a payment method and trusting Oracle's billing discipline. Additionally, ARM capacity provisioning frequently returns "Out of Capacity" errors in popular regions.

**This document assumes the conservative free-only tier: 2 OCPU / 12 GB RAM.**

**VM Specification (Conservative):**
- Shape: Ampere A1 (ARM)
- OCPUs: 2
- RAM: 12 GB
- Boot Volume: 200 GB
- Cost: $0/month (Always Free eligible)

### 12.2 Container Orchestration: Docker Compose

All components containerized and orchestrated via Docker Compose on a single VM. No Kubernetes overhead required for demo scale.

**Revised Resource Budget (2 OCPU / 12 GB):**

| Component | RAM Limit | vCPU Share | Notes |
|---|---|---|---|
| Elasticsearch | 3.5 GB | 1.0 | Reduced from 4 GB; single-node only |
| PostgreSQL | 1 GB | 0.25 | Sufficient for 120K rows |
| Redis | 512 MB | 0.25 | Increased for better hit rate |
| FastAPI + gRPC | 1 GB | 0.75 | 2 Uvicorn workers + gRPC thread pool |
| Nginx | 128 MB | 0.25 | Reverse proxy + rate limiting |
| System / Docker overhead | ~1 GB | 0.25 | Kernel, container runtime, logs |
| **Total Reserved** | **~7.1 GB** | **~2.75** | |
| **Headroom** | **~4.9 GB** | **~0** (oversubscribed) | vCPU fully committed; rely on burst |

**Note:** On a single-tenant VM, components should consume available resources rather than artificially under-provisioning. The above allocation gives Elasticsearch and FastAPI the lion's share because they bear the query load.

### 12.3 Networking

- **Public:** Port 80 (Nginx) exposed via Oracle Cloud Security List
- **Internal:** All other ports bound to `127.0.0.1` or Docker bridge network
- **No TLS** in demo (HTTP only); production would add Let's Encrypt

### 12.4 Backup & Recovery (Demo Scope)

- PostgreSQL data volume persisted on boot disk
- Elasticsearch index rebuildable from seed script (no backup required)
- Weekly snapshot of VM boot volume via Oracle Cloud console (free tier allows manual snapshots)

---

## 13. CI/CD Pipeline

### 13.1 GitHub Actions Workflow

```
┌─────────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────────┐
│   Push /    │───▶│   Lint &     │───▶│   Unit &     │───▶│   Build &    │
│   PR        │    │   Format     │    │   Integration│    │   Push       │
│             │    │   (ruff,     │    │   Tests      │    │   Docker     │
│             │    │   black)     │    │   (pytest)   │    │   Image      │
└─────────────┘    └──────────────┘    └──────────────┘    └──────┬───────┘
                                                                   │
                                                                   ▼
                                                          ┌──────────────┐
                                                          │   Deploy to  │
                                                          │   Oracle VM  │
                                                          │   (SSH +     │
                                                          │   docker-compose pull)│
                                                          └──────────────┘
```

### 13.2 Pipeline Stages

| Stage | Tools | Purpose |
|---|---|---|
| Lint & Format | `ruff`, `black`, `mypy` | Code quality, type safety |
| Security Scan | `bandit`, `pip-audit` | Dependency vulnerability detection |
| Unit Tests | `pytest`, `pytest-asyncio` | FastAPI handler logic, validation |
| Integration Tests | `pytest`, `Testcontainers` | PostgreSQL + Redis + ES integration |
| Build | `docker build` | Multi-stage image (Python slim) |
| Push | `docker push ghcr.io/...` | GitHub Container Registry |
| Deploy | `ssh` + `docker-compose pull && up` | Rolling update on Oracle VM |

### 13.3 Deployment Strategy

- **Blue/Green:** Not applicable at single-VM demo scale
- **Rolling:** `docker-compose pull` new images, `up -d` recreates containers with zero-downtime for stateless FastAPI; ES/Postgres/Redis persist via named volumes
- **Rollback:** Revert to previous image tag, `docker-compose up -d`

---

## 14. Monitoring & Observability

### 14.1 Metrics Collection (Prometheus)

| Exporter | Target | Metrics |
|---|---|---|
| `prometheus-fastapi-instrumentator` | FastAPI app | Request count, latency histogram, status code distribution |
| `prometheus-redis-exporter` | Redis | Memory usage, hit/miss ratio, connected clients, command rate |
| `prometheus-postgres-exporter` | PostgreSQL | Connection count, query rate, lock waits, table bloat |
| Elasticsearch `_prometheus/metrics` | ES / OpenSearch | JVM heap, GC rate, query latency, index size, shard count |
| `cadvisor` | Docker containers | Per-container CPU, memory, network, I/O |
| `node_exporter` | Host VM | System-level CPU, RAM, disk, network |

### 14.2 Visualization (Grafana)

**Dashboards:**
- **Search Service Overview:** QPS, P50/P95/P99 latency, error rate, active connections
- **Cache Performance:** Redis hit rate, memory usage, evicted keys, TTL distribution
- **Search Engine Health:** ES query rate, JVM heap, GC pauses, index document count, merge activity
- **Infrastructure:** Per-container CPU/RAM, host disk I/O, network throughput

### 14.3 Logging

| Aspect | Implementation |
|---|---|
| Format | Structured JSON (`structlog`) |
| Fields | `timestamp`, `level`, `service`, `trace_id`, `query`, `latency_ms`, `cache_hit`, `results_count` |
| Aggregation | Docker Compose `json-file` driver + optional Loki (future) |
| Sampling | 100% at demo scale; production would sample info/debug logs |

### 14.4 Service Level Indicators (SLIs)

| SLI | Measurement | SLO (Demo) |
|---|---|---|
| Availability | Ratio of successful health checks | 99.0% |
| Latency | P95 of `/search` endpoint | < 100ms |
| Error Rate | Ratio of 5xx responses | < 0.1% |
| Cache Hit Rate | Redis `keyspace_hits / (hits + misses)` | > 50% |

---

## 15. Security

### 15.1 Application Security

| Control | Implementation |
|---|---|
| Input Validation | Pydantic schemas enforce min/max length, regex patterns, type coercion |
| Query Sanitization | Parameterized ES queries (no string interpolation); reject control characters |
| CORS | Restricted to known origins; `*` not used in production config |
| Rate Limiting | Nginx `limit_req_zone` at 100 req/min per IP for public-facing port |
| Load-Test Bypass | Internal Nginx upstream or IP allowlist for k6 / benchmark traffic |

### 15.2 Infrastructure Security

| Control | Implementation |
|---|---|
| Non-Root Containers | All services run as unprivileged user (`uid: 1000`) |
| Read-Only Filesystems | ES data, PG data, Redis AOF on named volumes only; app containers read-only root |
| Secret Management | Environment variables injected via `.env` file (never committed); production would use Vault / OCI Secrets |
| Network Segmentation | Internal services on Docker bridge network; only Nginx port 80 exposed to host |
| Dependency Scanning | `pip-audit` + `safety` in CI pipeline; Dependabot alerts enabled |

### 15.3 Data Security

| Control | Implementation |
|---|---|
| No PII in Search Index | Restaurant/dish names, tags, descriptions only — no user data |
| PostgreSQL | Default user with strong password; no remote access (localhost/Docker network only) |
| Redis | Protected mode enabled; bind to Docker network only |

---

## 16. Risk Assessment & Mitigation

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Oracle free-tier VM CPU insufficient for fuzzy load under stress | High | Medium | Implement aggressive Redis caching; benchmark locally first; document degradation curve |
| Elasticsearch OOM on single-node | Medium | High | Heap capped at 3.5 GB; JVM flags tuned; container restart policy set |
| Single point of failure (one VM) | Certain | High | Accept for demo; document multi-node path for production |
| Data sync lag between PostgreSQL and ES | Low | Low | Full re-index on deployment; document CDC path (Debezium) for production |
| Oracle "Out of Capacity" on ARM provisioning | Medium | High | Fallback to AMD free-tier (1 OCPU / 1 GB) + external Meilisearch or Render; document in runbook |
| Rate limiter blocks legitimate load tests | Low | Medium | Separate internal Nginx upstream for benchmark traffic; explicitly documented in Section 6.5 |

---

## 17. Future Production Roadmap

| Phase | Enhancement | Complexity |
|---|---|---|
| Phase 2 | Add geo-distance scoring (`geo_point` + `geo_distance`) | Medium |
| Phase 3 | Implement CDC with Debezium for real-time index sync | High |
| Phase 4 | Multi-node ES cluster with dedicated master/data nodes | Medium |
| Phase 5 | Kubernetes deployment (EKS/GKE) with HPA | High |
| Phase 6 | Dedicated autocomplete microservice with prefix tries | Medium |
| Phase 7 | A/B testing framework for ranking algorithm tuning | High |
| Phase 8 | Bangla/Banglish transliteration support | Medium |

---

## 18. Deliverables Checklist

- [ ] Docker Compose manifest for full stack deployment
- [ ] FastAPI REST specification (OpenAPI/Swagger)
- [ ] gRPC service definition (`.proto`) for admin operations
- [ ] PostgreSQL seed dataset (20K restaurants, 100K dishes)
- [ ] Elasticsearch index mappings and analyzer configuration
- [ ] k6 load testing scripts and result dashboards
- [ ] Deployment runbook for Oracle Cloud Always Free
- [ ] Architecture diagram (C4 Level 2 — Container diagram)
- [ ] GitHub Actions CI/CD pipeline definition
- [ ] Grafana dashboard JSON exports
- [ ] Local benchmark report (Appendix A)
- [ ] Architecture Decision Records (Appendix B)

---

## 19. Approval

| Role | Name | Signature | Date |
|---|---|---|---|
| System Architect | — | — | — |
| Business Analyst | — | — | — |
| Tech Lead | — | — | — |

---

# Appendix A — Benchmark Results (Template)

## A.1 Hardware & Environment

| Attribute | Value |
|---|---|
| CPU | AMD Ryzen 7 5700X (8C/16T, 3.4 GHz base) |
| RAM | 32 GB DDR4-3200 |
| Storage | 1 TB NVMe SSD (PCIe 4.0) |
| OS | Ubuntu 22.04.4 LTS |
| Docker | 26.1.0 |
| Docker Compose | 2.26.1 |

## A.2 Software Versions

| Component | Version |
|---|---|
| Python | 3.11.9 |
| FastAPI | 0.111.0 |
| Uvicorn | 0.30.0 |
| grpcio | 1.64.0 |
| Elasticsearch | 8.14.0 |
| Redis | 7.2.4 |
| PostgreSQL | 16.3 |
| k6 | 0.51.0 |

## A.3 Dataset Size

| Entity | Count | Index Size |
|---|---|---|
| Restaurants | 20,000 | ~12 MB |
| Dishes | 100,000 | ~45 MB |
| Total Indexed Documents | 120,000 | ~57 MB |

## A.4 Test Methodology

- **Tool:** k6
- **Virtual Users:** 50 → 200 → 500 → 1,000 (ramp stages)
- **Duration:** 2 min warmup + 5 min sustained per stage
- **Query Distribution:** Weighted random from 20-term corpus (Section 10.3)
- **Metrics Collected:** QPS, latency (P50/P95/P99), CPU%, RAM%, ES heap%, Redis hit rate

## A.5 Results Table

| Scenario | VUs | Avg QPS | P50 (ms) | P95 (ms) | P99 (ms) | Error % | ES CPU % | Redis Hit % |
|---|---|---|---|---|---|---|---|---|
| Baseline | 50 | — | — | — | — | — | — | — |
| Sustained | 200 | — | — | — | — | — | — | — |
| Stress | 500 | — | — | — | — | — | — | — |
| Ceiling | 1,000 | — | — | — | — | — | — | — |
| Fuzzy Storm | 300 | — | — | — | — | — | — | — |
| Cold Start | 500 | — | — | — | — | — | — | 0% |

## A.6 Bottleneck Analysis

| Bottleneck | Observed At | Root Cause | Mitigation Applied |
|---|---|---|---|
| — | — | — | — |

## A.7 Stable Configuration

| Parameter | Value |
|---|---|
| Max Sustainable QPS | — |
| FastAPI Workers | — |
| ES Heap | — |
| Redis Memory | — |
| Recommended Public Rate Limit | — |

---

# Appendix B — Architecture Decision Records (ADR)

## ADR-001: Search Engine — OpenSearch vs. PostgreSQL Full-Text Search

**Context:** Need full-text + fuzzy search across 120K documents with sub-100ms latency.

**Decision:** Use OpenSearch (Elasticsearch-compatible) instead of PostgreSQL `tsvector` / `pg_trgm`.

**Rationale:**
- PostgreSQL full-text search lacks native fuzzy matching with relevance scoring
- `pg_trgm` similarity queries degrade significantly beyond 50K rows without aggressive indexing
- OpenSearch provides BM25 scoring, analyzers, sharding, and horizontal scaling path out-of-the-box
- At 120K documents, OpenSearch single-node is lightweight and purpose-built

**Consequences:**
- (+) Superior relevance tuning, typo tolerance, and scalability
- (-) Additional operational component; requires index sync discipline
- (-) Higher memory footprint than PostgreSQL alone

---

## ADR-002: Container Orchestration — Docker Compose vs. Kubernetes

**Context:** Single-VM demo deployment; zero-cost constraint.

**Decision:** Use Docker Compose instead of Kubernetes.

**Rationale:**
- Kubernetes control plane overhead (~2 GB RAM, 1 vCPU) is unjustifiable on a 2 OCPU / 12 GB free VM
- Docker Compose provides sufficient service lifecycle management for a single-host demo
- No need for pod scheduling, service discovery, or ingress controllers at this scale

**Consequences:**
- (+) Minimal resource overhead; simple deployment model
- (-) No native auto-scaling or self-healing beyond container restart policies
- (-) Migration to Kubernetes later requires re-packaging (Helm charts, manifests)

---

## ADR-003: Hosting Provider — Oracle Cloud vs. AWS/GCP/Azure Free Tiers

**Context:** Need a perpetually free VM with enough RAM to run ES + PG + Redis + App.

**Decision:** Oracle Cloud Always Free Tier (Ampere A1 ARM).

**Rationale:**
- AWS free tier expires after 12 months; EC2 `t2.micro` (1 GB RAM) cannot run the stack
- GCP free tier `e2-micro` (1 GB RAM) is insufficient
- Azure free tier VM sizes are similarly constrained
- Oracle offers the only perpetually free VM with >4 GB RAM (12 GB as of June 2026)

**Consequences:**
- (+) $0/month truly perpetual (for free-tier accounts)
- (-) ARM architecture requires multi-arch Docker builds
- (-) "Out of Capacity" provisioning risk in popular regions
- (-) June 2026 reduction from 4 OCPU/24 GB to 2 OCPU/12 GB tightens resource budget

---

## ADR-004: Relevance Algorithm — BM25 vs. Vector Search (k-NN)

**Context:** Need to rank restaurants and dishes by text relevance.

**Decision:** Use BM25 (default in OpenSearch) instead of dense vector k-NN search.

**Rationale:**
- BM25 is deterministic, explainable, and requires no model training or embedding pipeline
- Vector search introduces embedding model dependency, dimensionality constraints, and approximate nearest-neighbor complexity
- At 120K documents, BM25 with fuzzy matching and business-signal tiebreakers is sufficient
- Vector search becomes advantageous at millions of documents or semantic similarity requirements beyond literal text match

**Consequences:**
- (+) Simpler stack, no ML ops, faster indexing
- (-) No semantic understanding (e.g., "cheap eats" won't match "budget-friendly restaurant" without synonym expansion)
- (-) Future semantic search requires migration path to vector index

---

## ADR-005: Caching Layer — Redis vs. In-Process Only

**Context:** Need to reduce ES query load and improve latency for repeated searches.

**Decision:** Use Redis (distributed cache) alongside small in-process LRU.

**Rationale:**
- In-process cache is node-local and invalidates on deployment/restart
- Redis provides shared cache across multiple FastAPI worker processes and future replicas
- Redis data structures (ZSET for trending, STRING for results) are purpose-fit
- Memory overhead (~512 MB) is acceptable within 12 GB budget

**Consequences:**
- (+) Shared state, persistence option, rich data structures
- (-) Network hop adds ~1-2ms vs. in-process memory access
- (-) Additional component to monitor and operate

---

## ADR-006: API Protocols — FastAPI REST + gRPC vs. REST Only

**Context:** Public clients need HTTP/JSON; internal/admin operations need efficiency.

**Decision:** Expose FastAPI REST on port 8000 for public traffic; gRPC on port 50051 for internal/admin.

**Rationale:**
- REST/JSON is universally compatible with browsers, mobile apps, and curl
- gRPC provides binary serialization, strong typing via `.proto`, and streaming for admin bulk operations
- FastAPI supports ASGI (Uvicorn) for high-concurrency async handling
- Separating protocols allows independent scaling and security policies

**Consequences:**
- (+) Best of both worlds: compatibility + performance
- (-) Two server processes increase memory footprint vs. single-protocol
- (-) gRPC requires `grpcio` dependency and `.proto` code generation in CI

---

## ADR-007: Future Migration Path — Oracle Free Tier → Production

**Context:** Demo must be demonstrably upgradable without architectural rewrite.

**Decision:** Design for horizontal scaling from day one: stateless FastAPI, externalized state (Redis, PostgreSQL, ES), and Docker Compose as a local/CI analog to Kubernetes.

**Rationale:**
- Stateless containers can be replicated behind a load balancer with zero code changes
- Named volumes in Docker Compose map directly to PVCs in Kubernetes
- Environment-based configuration (no hardcoded hosts/ports) enables multi-environment deployment
- Documented CI/CD pipeline already builds production-ready container images

**Consequences:**
- (+) Portfolio piece demonstrates systems thinking beyond demo scale
- (-) Slightly more abstraction in configuration management

---

**End of Document**
