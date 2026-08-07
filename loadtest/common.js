export const BASE_URL = __ENV.K6_BASE_URL || "http://localhost:9080/bench";

// Default dataset: "food" (backward compatible with the original scenarios).
// Set K6_DATASET=products to target the e-commerce index.
export const DATASET = __ENV.K6_DATASET || "food";
export const DATASET_PARAM = DATASET === "food" ? "" : `&dataset=${DATASET}`;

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

// E-commerce product query corpus (dataset=products), weighted the same way.
export const PRODUCT_QUERIES = [
  { q: "laptop", w: 10 },
  { q: "phone", w: 10 },
  { q: "headphones", w: 10 },
  { q: "keyboard", w: 10 },
  { q: "mouse", w: 10 },
  { q: "camera", w: 3 },
  { q: "speaker", w: 3 },
  { q: "monitor", w: 3 },
  { q: "charger", w: 3 },
  { q: "cable", w: 3 },
  { q: "blender", w: 1 },
  { q: "toaster", w: 1 },
  { q: "vacuum", w: 1 },
  { q: "coffee maker", w: 1 },
  { q: "air fryer", w: 1 },
  { q: "labtop", w: 2 },
  { q: "headphons", w: 2 },
  { q: "keybord", w: 2 },
  { q: "cofee maker", w: 2 },
  { q: "chearing", w: 2 },
];

function buildPool(entries) {
  const pool = [];
  for (const entry of entries) {
    for (let i = 0; i < entry.w; i++) pool.push(entry.q);
  }
  return pool;
}

const pool = buildPool(QUERIES);
const productPool = buildPool(PRODUCT_QUERIES);

export function randomQuery() {
  const source = DATASET === "products" ? productPool : pool;
  return source[Math.floor(Math.random() * source.length)];
}

export function randomProductQuery() {
  return productPool[Math.floor(Math.random() * productPool.length)];
}

export function checkOk(res) {
  return res.status === 200;
}
