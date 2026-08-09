# Making the benchmark visuals

Everything needed to produce presentable images of the load-test results, for a
portfolio page or a Medium post.

## Read this first

**Do not ask an image model (Midjourney, DALL·E, Imagen) to draw a chart.** They
cannot render accurate text or numbers. You get a picture that *looks* like a
bar chart with garbled labels and invented values, which is worse than no chart
— an engineer reading your post will spot it immediately and stop trusting the
rest of the numbers.

Use one of the two reliable routes below instead. Both give you real numbers and
a real screenshot.

---

## Route 1 — screenshot the page in this repo (fastest)

[benchmarks.html](benchmarks.html) is already built with the real figures.

```bash
# from the repo root
start docs/assets/benchmarks.html      # Windows
```

Then:

1. Set the browser window to about **1200 px wide** — the layout is tuned for it.
2. Zoom to 125–150% before capturing, so the text stays sharp when scaled down.
3. Capture the region you want. Windows: `Win + Shift + S`.
4. For a full-page shot: F12 → `Ctrl+Shift+P` → type "screenshot" → **Capture
   full size screenshot**. This gives a clean 2x image with no window chrome.

Three separate images worth capturing:

| Crop | Use it for |
|---|---|
| The four KPI tiles | Post header, LinkedIn preview |
| The P95 bar chart | The main "does it hit the target" visual |
| The scenario table | Supporting detail, mid-post |

## Route 2 — generate a fresh chart with an LLM

Works well because the model writes chart *code*, not pixels. Paste the prompt
below into Claude (ask for an artifact) or ChatGPT (ask for a rendered chart).

### Prompt

> Create a single dark-themed bar chart, rendered as clean HTML/CSS (no chart
> library), showing P95 latency for a search API load test. Use a log scale on
> the value axis because the range spans 3 ms to 1.2 s.
>
> Data:
> - B — Sustained, warm cache (200 VUs, 180 req/s): 3.17 ms
> - G — Sustained, novel queries (200 VUs, 179 req/s): 13.1 ms
> - Target SLA: 100 ms
> - F — Novel-query storm (300 VUs, 594 req/s): 1200 ms
> - C — Stress ceiling (1000 VUs, 1046 req/s): 1190 ms
>
> Requirements:
> - Draw the 100 ms target as a labelled reference line, not a bar.
> - Bars under the target in teal (#5eead4), bars over it in amber (#fbbf24).
> - Background #0b0f14, panel #131a22, body text #e8eef6, muted #8ba0b8.
> - Monospace for all numbers; sans-serif for labels.
> - Each bar labelled with scenario name, VU count, and its exact value.
> - Title: "P95 latency vs. 100 ms target — 1M product index, 2 vCPU budget".
> - Subtitle: "Measured with production container limits applied. 0% errors."
> - Wide aspect ratio suitable for a blog header. No gridline clutter.

Adjust colours if your portfolio uses a different palette. Keep the log scale —
on a linear axis the 3 ms bar is one pixel tall and the chart says nothing.

---

## The data

Everything below is measured, from [../BENCHMARKS.md](../BENCHMARKS.md).

### Headline figures

| Metric | Value |
|---|---|
| P95, cache warm | 3.17 ms @ 180 req/s |
| P95, unseen queries | 13.1 ms @ 179 req/s |
| Throughput ceiling | 1046 req/s |
| HTTP errors, all runs | 0% |
| Index size | 538 MB for 1M products |
| Documents | 1,000,000 products + 28,965 brands |

### All scenarios

| Scenario | VUs | req/s | P50 | P90 | P95 | P99 | Max |
|---|---|---|---|---|---|---|---|
| A — Baseline | 50 | 43.5 | 1.90 ms | 2.47 ms | 2.69 ms | 3.32 ms | 54.3 ms |
| B — Sustained | 200 | 179.5 | 1.75 ms | 2.69 ms | 3.17 ms | 4.96 ms | 67.4 ms |
| C — Stress | 1000 | 1046 | 894 ms | 1.09 s | 1.19 s | 1.40 s | 1.70 s |
| D — Cold start | 500 | 1045 | 402 ms | 517 ms | 604 ms | 815 ms | 1.40 s |
| E — Fuzzy storm | 300 | 982 | 290 ms | 398 ms | 495 ms | 604 ms | 1.00 s |
| F — High-card fuzzy | 300 | 594 | 399 ms | 779 ms | 1.20 s | 1.69 s | 2.10 s |
| G — High-card sustained | 200 | 179 | 2.61 ms | 9.63 ms | 13.1 ms | 70.5 ms | 377 ms |
| H — Mixed 80/20 | 300 | 716 | 341 ms | 602 ms | 794 ms | 1.10 s | 2.10 s |

### Resource budget

| Service | RAM | CPU |
|---|---|---|
| OpenSearch | 3.5 GB | 1.0 |
| PostgreSQL | 1 GB | 0.25 |
| Redis | 512 MB | 0.25 |
| api | 1 GB | 0.5 |
| nginx | 128 MB | 0.25 |

### Typo corpus composition

29,811 unique misspelled queries generated from product titles.

| Term length | Share | Fuzzy tolerance |
|---|---|---|
| < 3 chars | 1.6% | 0 edits |
| 3–5 chars | 46.6% | 1 edit |
| 6+ chars | 51.8% | 2 edits |

---

## Which charts are worth making

Ranked by how much they add to a post.

**1. P95 vs. the target, log scale.** The core claim in one image. Log scale is
mandatory — the spread is 3 ms to 1.2 s.

**2. Cache layer latency.** Three bars: L1 in-process ~1.8 ms, L2 Redis ~13 ms,
OpenSearch cache-miss ~400 ms. Explains the entire architecture visually and
justifies why two cache layers exist rather than one.

**3. The scenario F story.** A before/after pair: 69.5% request failure rate
before the fix, 0% after. This is your best narrative beat and almost nobody
puts failure data in a portfolio post, which is exactly why it stands out.

**4. Typo corpus composition.** A small stacked bar of the three length buckets.
Supporting detail — include it only if the post discusses fuzzy matching depth.

Skip the architecture diagram as a generated image. The ASCII one in
[../ARCHITECTURE.md](../ARCHITECTURE.md) reads better in a code block, and
image models produce nonsense box-and-arrow diagrams with misspelled labels.

## Captions

Charts get scrolled past unless the caption carries the point.

- *"P95 stays at 3.2 ms warm and 13 ms on completely unseen queries — against a
  100 ms target, on a 2-vCPU budget."*
- *"Seven load-test scenarios passed. The eighth was built to defeat the cache,
  and failed 69.5% of requests — exposing two real bugs."*
- *"Every number measured with production container limits applied. Benchmarking
  on unconstrained hardware produces impressive fiction."*
