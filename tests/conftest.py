import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "db", "seed"))

REPO_ROOT = os.path.join(os.path.dirname(__file__), "..")

# The food dataset's ES mappings are local-only. Tests that need them are
# skipped on a public checkout instead of failing it.
FOOD_MAPPINGS = [
    os.path.join(REPO_ROOT, "es", "restaurants-index.json"),
    os.path.join(REPO_ROOT, "es", "dishes-index.json"),
]
HAS_FOOD_MAPPINGS = all(os.path.exists(path) for path in FOOD_MAPPINGS)
