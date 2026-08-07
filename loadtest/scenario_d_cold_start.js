import http from "k6/http";
import { check } from "k6";
import { BASE_URL, DATASET_PARAM, randomQuery, checkOk } from "./common.js";

// Precondition: redis-cli FLUSHALL and restart the api (clears the L1 LRU too).
export const options = {
  stages: [
    { duration: "30s", target: 500 },
    { duration: "1m30s", target: 500 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.005"],
  },
};

export default function () {
  const res = http.get(`${BASE_URL}/search?q=${encodeURIComponent(randomQuery())}${DATASET_PARAM}`);
  check(res, { "200": checkOk });
}
