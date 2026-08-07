import http from "k6/http";
import { check } from "k6";
import { BASE_URL, randomProductQuery } from "./common.js";

// Scenario H: mixed realistic load (20% unique high-card fuzzy + 80% warm
// common product queries). Represents a real user mix: most searches repeat,
// a minority are novel. 300 VU, 5 minutes, unpaced.
const HIGH_CARD = JSON.parse(open("./corpus/highcard_fuzzy.json"));

export const options = {
  stages: [
    { duration: "30s", target: 300 },
    { duration: "4m", target: 300 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.005"],
  },
};

export default function () {
  let q;
  if (Math.random() < 0.2) {
    q = HIGH_CARD[Math.floor(Math.random() * HIGH_CARD.length)];
  } else {
    q = randomProductQuery();
  }
  const res = http.get(`${BASE_URL}/search?dataset=products&q=${encodeURIComponent(q)}`);
  check(res, { "200": (r) => r.status === 200 });
}
