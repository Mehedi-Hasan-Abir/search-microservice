"""Build the high-cardinality fuzzy typo corpus for load-test scenario F/G/H.

Reads data/products.jsonl (produced by prepare_products.py), tokenizes
product titles, keeps the top-K most frequent *meaningful* words (stop-words
removed), and generates 3 deterministic realistic typo variants per word
(adjacent-key substitution, missing character, double-letter collapse,
transposition). Writes loadtest/corpus/highcard_fuzzy.json as a JSON array.

Length distribution target per the plan: ~40% 3-5 char words (AUTO 1-edit
zone), ~60% 6+ char words (AUTO 2-edit zone).

Run: python db/seed/build_fuzzy_corpus.py
"""

import json
import os
import random
import re
import sys
from collections import Counter

KEEP_TOP = 10_000
VARIANTS_PER_WORD = 3
RNG_SEED = 20260807

STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "this",
    "that",
    "your",
    "you",
    "from",
    "have",
    "has",
    "are",
    "was",
    "not",
    "but",
    "its",
    "all",
    "can",
    "will",
    "just",
    "than",
    "then",
    "them",
    "they",
    "into",
    "over",
    "when",
    "only",
    "very",
    "much",
    "many",
    "one",
    "two",
    "new",
    "set",
    "use",
    "using",
    "used",
    "out",
    "see",
    "any",
    "our",
    "his",
    "her",
    "she",
    "him",
    "who",
    "what",
    "more",
    "some",
    "would",
    "could",
    "should",
    "make",
    "made",
    "been",
    "also",
    "each",
    "com",
    "www",
    "http",
    "https",
    "size",
    "color",
    "model",
    "gift",
    "ideal",
    "bpa",
    "free",
    "plus",
    "easy",
    "good",
    "best",
    "like",
    "love",
    "does",
}

# Keyboard adjacency for realistic substitution typos (QWERTY).
ADJACENT = {
    "q": "wa",
    "w": "qes",
    "e": "wrd",
    "r": "etf",
    "t": "ryg",
    "y": "tuh",
    "u": "yij",
    "i": "uok",
    "o": "ipl",
    "p": "o",
    "a": "qs",
    "s": "adw",
    "d": "sfe",
    "f": "dgr",
    "g": "fht",
    "h": "gjy",
    "j": "hku",
    "k": "jli",
    "l": "ko",
    "z": "ax",
    "x": "zs",
    "c": "xd",
    "v": "cb",
    "b": "vn",
    "n": "bm",
    "m": "n",
}

WORD_RE = re.compile(r"[a-z]{3,}")


def base_words(path: str, keep: int = KEEP_TOP) -> list[str]:
    counter: Counter = Counter()
    with open(path, newline="", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            title = json.loads(line).get("title", "").lower()
            for word in WORD_RE.findall(title):
                if word in STOPWORDS:
                    continue
                counter[word] += 1
    words = [w for w, _ in counter.most_common(keep)]
    print(f"candidate words: {len(counter)}, kept: {len(words)}", flush=True)
    return words


def _adjacent_sub(word: str, rng: random.Random) -> str:
    i = rng.randrange(len(word))
    opts = ADJACENT.get(word[i], "")
    if not opts:
        return word
    j = rng.randrange(len(opts))
    return word[:i] + opts[j] + word[i + 1 :]


def _drop_char(word: str, rng: random.Random) -> str:
    i = rng.randrange(len(word))
    return word[:i] + word[i + 1 :]


def _collapse_double(word: str, rng: random.Random) -> str:
    for i in range(len(word) - 1):
        if word[i] == word[i + 1]:
            return word[: i + 1] + word[i + 2 :]
    return word[:-1]


def _transpose(word: str, rng: random.Random) -> str:
    if len(word) < 2:
        return word
    i = rng.randrange(len(word) - 1)
    chars = list(word)
    chars[i], chars[i + 1] = chars[i + 1], chars[i]
    return "".join(chars)


MUTATORS = [_adjacent_sub, _drop_char, _collapse_double, _transpose]


def typo(word: str, rng: random.Random) -> str:
    """One realistic single-edit typo, applied on the base word."""
    mutator = rng.choice(MUTATORS)
    return mutator(word, rng)


def build(words: list[str]) -> list[str]:
    rng = random.Random(RNG_SEED)  # nosec B311 - deterministic typo gen, not crypto
    variants: list[str] = []
    for word in words:
        attempts = 0
        produced = 0
        while produced < VARIANTS_PER_WORD and attempts < 20:
            v = typo(word, rng)
            attempts += 1
            if v != word and v not in variants:
                variants.append(v)
                produced += 1
    return variants


def main() -> None:
    root = os.path.join(os.path.dirname(__file__), "..", "..")
    products_path = os.path.join(root, "data", "products.jsonl")
    out_dir = os.path.join(root, "loadtest", "corpus")
    os.makedirs(out_dir, exist_ok=True)

    if not os.path.exists(products_path):
        print(f"missing {products_path} — run prepare_products.py first", file=sys.stderr)
        sys.exit(1)

    words = base_words(products_path)
    variants = build(words)

    short = [v for v in variants if 3 <= len(v) <= 5]
    long = [v for v in variants if len(v) >= 6]
    print(
        f"variants: {len(variants)} (3-5 chars: {len(short)} = {100*len(short)/len(variants):.0f}%, "
        f"6+ chars: {len(long)} = {100*len(long)/len(variants):.0f}%)",
        flush=True,
    )

    out_path = os.path.join(out_dir, "highcard_fuzzy.json")
    with open(out_path, "w", encoding="utf-8") as out:
        json.dump(variants, out)
    print(f"wrote {len(variants)} unique typo queries -> {out_path}", flush=True)


if __name__ == "__main__":
    main()
