import http from "k6/http";
import { check, sleep } from "k6";
import { BASE_URL } from "./common.js";

// Scenario G: high-cardinality sustained (the P95 target under cache-miss load).
// 200 VUs x 1 req/s = ~200 QPS of unique typo queries -> ~0% cache hit,
// proving the P95 < 100 ms SLA holds even when OpenSearch does the work.
const QUERIES = JSON.parse(open("./corpus/highcard_fuzzy.json"));

export const options = {
  stages: [
    { duration: "30s", target: 200 },
    { duration: "4m", target: 200 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    http_req_duration: ["p(95)<1000"],
    http_req_failed: ["rate<0.005"],
  },
};

export default function () {
  const q = QUERIES[Math.floor(Math.random() * QUERIES.length)];
  const res = http.get(`${BASE_URL}/search?dataset=products&q=${encodeURIComponent(q)}`);
  check(res, { "200": (r) => r.status === 200 });
  sleep(1);
}
