export const BASE_URL = __ENV.K6_BASE_URL || "http://localhost:9080/bench";

// SRS 10.3 query corpus, weighted by expected frequency (high/mid/low/typo).
export const QUERIES = [
  { q: "biryani", w: 10 },
  { q: "pizza", w: 10 },
  { q: "burger", w: 10 },
  { q: "coffee", w: 10 },
  { q: "tea", w: 10 },
  { q: "sushi", w: 3 },
  { q: "pasta", w: 3 },
  { q: "steak", w: 3 },
  { q: "salad", w: 3 },
  { q: "sandwich", w: 3 },
  { q: "ramen", w: 1 },
  { q: "tacos", w: 1 },
  { q: "dim sum", w: 1 },
  { q: "falafel", w: 1 },
  { q: "kebab", w: 1 },
  { q: "biriyani", w: 2 },
  { q: "piza", w: 2 },
  { q: "brger", w: 2 },
  { q: "coffe", w: 2 },
  { q: "susshi", w: 2 },
];

const pool = [];
for (const entry of QUERIES) {
  for (let i = 0; i < entry.w; i++) pool.push(entry.q);
}

export function randomQuery() {
  return pool[Math.floor(Math.random() * pool.length)];
}

export function checkOk(res) {
  return res.status === 200;
}
