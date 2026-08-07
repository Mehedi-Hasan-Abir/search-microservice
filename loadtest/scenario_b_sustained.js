import http from "k6/http";
import { check, sleep } from "k6";
import { BASE_URL, DATASET_PARAM, randomQuery, checkOk } from "./common.js";

// SRS 10.2 Scenario B: ~200 QPS arrival rate (200 VUs x 1 req/s).
export const options = {
  stages: [
    { duration: "30s", target: 200 },
    { duration: "4m", target: 200 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    http_req_duration: ["p(95)<100"],
    http_req_failed: ["rate<0.001"],
  },
};

export default function () {
  const res = http.get(`${BASE_URL}/search?q=${encodeURIComponent(randomQuery())}${DATASET_PARAM}`);
  check(res, { "200": checkOk });
  sleep(1);
}
