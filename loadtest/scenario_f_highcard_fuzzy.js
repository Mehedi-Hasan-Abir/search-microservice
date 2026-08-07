import http from "k6/http";
import { check } from "k6";
import { BASE_URL } from "./common.js";

// Scenario F: high-cardinality fuzzy storm (SRS 10.2 + 20% plan).
// 30,000 unique typo queries -> ~0% L1/L2 cache hit rate, so OpenSearch does
// real fuzzy work. 300 VU, 5 minutes, open model (unpaced).
const QUERIES = JSON.parse(open("./corpus/highcard_fuzzy.json"));

export const options = {
  stages: [
    { duration: "30s", target: 300 },
    { duration: "4m", target: 300 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.01"],
  },
};

export default function () {
  // Random query without replacement within a single VU iteration.
  const q = QUERIES[Math.floor(Math.random() * QUERIES.length)];
  const res = http.get(`${BASE_URL}/search?dataset=products&q=${encodeURIComponent(q)}`);
  check(res, { "200": (r) => r.status === 200 });
}
