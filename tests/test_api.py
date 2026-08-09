import os
import time
from urllib.request import urlopen

import pytest

from conftest import HAS_FOOD_MAPPINGS

pytest.importorskip("testcontainers")
pytestmark = pytest.mark.integration

from testcontainers.core.container import DockerContainer
from testcontainers.postgres import PostgresContainer
from testcontainers.redis import RedisContainer

needs_food = pytest.mark.skipif(
    not HAS_FOOD_MAPPINGS,
    reason="food dataset ES mappings are local-only and not present in this checkout",
)


@pytest.fixture(scope="session")
def stack():
    repo_root = os.path.join(os.path.dirname(__file__), "..")
    with PostgresContainer(
        "postgres:16.3-alpine", username="search", password="search_dev_only", dbname="search_db"
    ) as pg, RedisContainer("redis:7.2.4-alpine") as redis, DockerContainer(
        "opensearchproject/opensearch:2.14.0"
    ).with_env(
        "discovery.type", "single-node"
    ).with_env(
        "DISABLE_SECURITY_PLUGIN", "true"
    ).with_env(
        "DISABLE_INSTALL_DEMO_CONFIG", "true"
    ).with_volume_mapping(
        os.path.join(repo_root, "es", "analysis", "synonyms.txt"),
        "/usr/share/opensearch/config/analysis/synonyms.txt",
    ).with_exposed_ports(
        9200
    ) as os_cont:
        os_port = os_cont.get_exposed_port(9200)
        for _ in range(120):
            try:
                urlopen(f"http://127.0.0.1:{os_port}/_cluster/health?wait_for_status=yellow", timeout=2)
                break
            except Exception:
                time.sleep(1)
        else:
            raise RuntimeError("OpenSearch did not become healthy")

        os.environ["OPENSEARCH_URL"] = f"http://127.0.0.1:{os_port}"
        os.environ["REDIS_URL"] = f"redis://127.0.0.1:{redis.get_exposed_port(6379)}/0"
        db_url = pg.get_connection_url().replace("+psycopg2", "+asyncpg")
        os.environ["DATABASE_URL"] = db_url
        os.environ["AUTO_REINDEX"] = "false"
        datasets = "products,food" if HAS_FOOD_MAPPINGS else "products"
        os.environ["DATASETS"] = datasets

        # settings is a module-level singleton built at import time, so pydantic
        # reads env vars once and keeps the stale values (host "postgres" from
        # .env) unless we push the runtime values back into the instance.
        from app.config import settings

        settings.opensearch_url = os.environ["OPENSEARCH_URL"]
        settings.redis_url = os.environ["REDIS_URL"]
        settings.database_url = db_url
        settings.auto_reindex = False
        settings.datasets = datasets
        yield os_port


@pytest.fixture(scope="session")
def seeded(stack):
    import asyncio

    import asyncpg

    from app.reindex import reindex

    dsn = os.environ["DATABASE_URL"].replace("+asyncpg", "")

    async def seed():
        conn = await asyncpg.connect(dsn)
        try:
            with open(os.path.join(os.path.dirname(__file__), "..", "db", "init.sql")) as fh:
                await conn.execute(fh.read())
            await conn.executemany(
                "INSERT INTO products "
                "(asin, title, description_indexed, brand, price, categories, popularity_score) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7)",
                [
                    (
                        "B001",
                        "wireless bluetooth headphones",
                        "over-ear noise cancelling",
                        "sony",
                        199.99,
                        ["audio"],
                        0.9,
                    ),
                    ("B002", "mechanical keyboard rgb", "blue switches", "corsair", 89.50, ["computer"], 0.8),
                    ("B003", "gaming laptop 16gb", "rtx graphics", "asus", 1299.00, ["computer"], 0.7),
                    ("B004", "stainless steel blender", "kitchen appliance", "ninja", 79.99, ["kitchen"], 0.6),
                ],
            )
            await conn.executemany(
                "INSERT INTO brands (brand, product_count) VALUES ($1,$2)",
                [("sony", 1), ("corsair", 1), ("asus", 1), ("ninja", 1)],
            )
            if HAS_FOOD_MAPPINGS:
                await conn.executemany(
                    "INSERT INTO restaurants (restaurant_id, name, cuisine_type, tags, rating, is_active) "
                    "VALUES ($1,$2,$3,$4,$5,$6)",
                    [
                        (1, "kacchi bhai", "biryani", ["biryani", "kacchi"], 4.8, True),
                        (2, "pizza palace", "pizza", ["pizza", "italian"], 4.2, True),
                    ],
                )
                await conn.executemany(
                    "INSERT INTO dishes "
                    "(dish_id, restaurant_id, name, description, tags, price, popularity_score) "
                    "VALUES ($1,$2,$3,$4,$5,$6,$7)",
                    [
                        (1, 1, "kacchi biryani", "mutton kacchi", ["biryani", "mutton"], 450, 0.9),
                        (2, 1, "borhani", "yogurt drink", ["drink"], 80, 0.7),
                        (3, 2, "margherita pizza", "tomato cheese", ["pizza"], 650, 0.8),
                        (4, 2, "pepperoni pizza", "spicy", ["pizza"], 750, 0.6),
                    ],
                )
        finally:
            await conn.close()

    asyncio.run(seed())
    counts = asyncio.run(reindex(full=True))
    assert counts["products"] == 4
    assert counts["brands"] == 4
    if HAS_FOOD_MAPPINGS:
        assert counts["restaurants"] == 2
        assert counts["dishes"] == 4

    from app.search import close_client

    asyncio.run(close_client())
    return True


def _client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def test_search_returns_products_and_brands(stack, seeded):
    with _client() as client:
        resp = client.get("/search?q=headphones")
        assert resp.status_code == 200
        body = resp.json()
        assert "products" in body and "brands" in body
        assert any("headphones" in p["title"] for p in body["products"])


def test_products_is_the_default_dataset(stack, seeded):
    with _client() as client:
        body = client.get("/search?q=laptop").json()
        assert "products" in body and "brands" in body


def test_fuzzy_matches_product_typo(stack, seeded):
    with _client() as client:
        titles = [p["title"] for p in client.get("/search?q=keybord").json()["products"]]
        assert any("keyboard" in t for t in titles)


def test_brand_search_matches(stack, seeded):
    with _client() as client:
        brands = [b["brand"] for b in client.get("/search?q=corsair").json()["brands"]]
        assert "corsair" in brands


def test_empty_result_graceful(stack, seeded):
    with _client() as client:
        resp = client.get("/search?q=zzzzqqqq")
        assert resp.status_code == 200
        body = resp.json()
        assert body["products"] == []
        assert body["brands"] == []


def test_rejects_out_of_range_query(stack, seeded):
    with _client() as client:
        assert client.get("/search?q=a").status_code == 422
        assert client.get("/search?q=" + "x" * 101).status_code == 422


def test_rejects_unknown_dataset(stack, seeded):
    with _client() as client:
        assert client.get("/search?q=laptop&dataset=nope").status_code == 422


def test_cache_hit_returns_identical_payload(stack, seeded):
    with _client() as client:
        first = client.get("/search?q=blender").json()
        second = client.get("/search?q=blender").json()
        assert first == second


def test_health_endpoints_respond(stack, seeded):
    with _client() as client:
        assert client.get("/health/live").json()["status"] == "ok"
        assert client.get("/health/ready").status_code == 200


@needs_food
def test_food_dataset_returns_restaurants_and_dishes(stack, seeded):
    with _client() as client:
        body = client.get("/search?q=biryani&dataset=food").json()
        assert any(r["name"] == "kacchi bhai" for r in body["restaurants"])
        assert any(d["name"] == "kacchi biryani" for d in body["dishes"])
