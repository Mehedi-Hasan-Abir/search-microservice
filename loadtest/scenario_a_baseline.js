import http from "k6/http";
import { check, sleep } from "k6";
import { BASE_URL, DATASET_PARAM, randomQuery, checkOk } from "./common.js";

export const options = {
  stages: [
    { duration: "30s", target: 50 },
    { duration: "1m30s", target: 50 },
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
