import http from "k6/http";
import { check } from "k6";
import { BASE_URL } from "./common.js";

const TYPO_QUERIES = ["biriyani", "piza", "brger", "coffe", "susshi"];

export const options = {
  stages: [
    { duration: "30s", target: 300 },
    { duration: "1m30s", target: 300 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.005"],
  },
};

export default function () {
  const q = TYPO_QUERIES[Math.floor(Math.random() * TYPO_QUERIES.length)];
  const res = http.get(`${BASE_URL}/search?q=${encodeURIComponent(q)}`);
  check(res, { "200": (r) => r.status === 200 });
}
