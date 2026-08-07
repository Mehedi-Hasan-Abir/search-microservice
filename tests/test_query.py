import pytest

from app.config import Settings
from app.query import cache_key, normalize_query, validate_dataset


def test_normalize_query_lowercases_and_strips():
    assert normalize_query("  BiRyAnI  ") == "biryani"


def test_normalize_query_strips_control_chars():
    assert normalize_query("bir\nyani\x00") == "biryani"


def test_cache_key_uses_sha256_hash_not_raw_text():
    k = cache_key("food", "biryani", 5, 5)
    assert k.startswith("search:")
    assert k == "search:food:{hash}:5:5".format(hash=k.split(":")[2])
    assert len(k.split(":")[2]) == 64
    assert k.endswith(":5:5")


def test_cache_key_namespaced_by_dataset():
    food = cache_key("food", "biryani", 5, 5)
    products = cache_key("products", "biryani", 5, 5)
    assert food != products
    assert food.startswith("search:food:")
    assert products.startswith("search:products:")


def test_cache_key_collision_impossible_beyond_50_chars():
    a = "x" * 60
    b = "x" * 59 + "y"
    assert cache_key("food", a, 5, 5) != cache_key("food", b, 5, 5)


def test_enabled_datasets_defaults_to_products_only(monkeypatch):
    monkeypatch.delenv("DATASETS", raising=False)
    assert Settings(_env_file=None).enabled_datasets == {"products"}


def test_enabled_datasets_parses_comma_separated_list():
    assert Settings(_env_file=None, datasets="products, food").enabled_datasets == {"products", "food"}


def test_validate_dataset_accepts_an_enabled_dataset(monkeypatch):
    monkeypatch.setattr("app.query.settings", Settings(_env_file=None, datasets="products"))
    assert validate_dataset("products") == "products"


def test_validate_dataset_rejects_a_disabled_dataset(monkeypatch):
    monkeypatch.setattr("app.query.settings", Settings(_env_file=None, datasets="products"))
    with pytest.raises(ValueError, match="not enabled"):
        validate_dataset("food")


def test_validate_dataset_rejects_an_unknown_dataset(monkeypatch):
    monkeypatch.setattr("app.query.settings", Settings(_env_file=None, datasets="products,food"))
    with pytest.raises(ValueError, match="must be one of"):
        validate_dataset("widgets")
