import http from "k6/http";
import { check } from "k6";
import { BASE_URL, DATASET_PARAM, randomQuery, checkOk } from "./common.js";

export const options = {
  stages: [
    { duration: "30s", target: 1000 },
    { duration: "2m", target: 1000 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.01"],
  },
};

export default function () {
  const res = http.get(`${BASE_URL}/search?q=${encodeURIComponent(randomQuery())}${DATASET_PARAM}`);
  check(res, { "200": checkOk });
}
