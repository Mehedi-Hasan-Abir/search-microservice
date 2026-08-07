import os
import time
from urllib.request import urlopen

import pytest

pytest.importorskip("testcontainers")
pytestmark = pytest.mark.integration

from testcontainers.core.container import DockerContainer
from testcontainers.postgres import PostgresContainer
from testcontainers.redis import RedisContainer


@pytest.fixture(scope="session")
def stack():
    repo_root = os.path.join(os.path.dirname(__file__), "..")
    with PostgresContainer(
        "postgres:16.3-alpine", username="search", password="search_dev_only", dbname="food_search"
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
        os.environ["DATABASE_URL"] = pg.get_connection_url().replace("+psycopg2", "+asyncpg")
        os.environ["AUTO_REINDEX"] = "false"
        yield os_port


@pytest.fixture(scope="session")
def seeded(stack):
    import asyncpg

    from app.reindex import reindex

    dsn = os.environ["DATABASE_URL"].replace("+asyncpg", "")

    async def seed():
        conn = await asyncpg.connect(dsn)
        try:
            with open(os.path.join(os.path.dirname(__file__), "..", "db", "init.sql")) as fh:
                await conn.execute(fh.read())
            await conn.executemany(
                "INSERT INTO restaurants (restaurant_id, name, cuisine_type, tags, rating, is_active) VALUES ($1,$2,$3,$4,$5,$6)",
                [
                    (1, "kacchi bhai", "biryani", ["biryani", "kacchi"], 4.8, True),
                    (2, "pizza palace", "pizza", ["pizza", "italian"], 4.2, True),
                ],
            )
            await conn.executemany(
                "INSERT INTO dishes (dish_id, restaurant_id, name, description, tags, price, popularity_score) VALUES ($1,$2,$3,$4,$5,$6,$7)",
                [
                    (1, 1, "kacchi biryani", "mutton kacchi", ["biryani", "mutton"], 450, 0.9),
                    (2, 1, "borhani", "yogurt drink", ["drink"], 80, 0.7),
                    (3, 2, "margherita pizza", "tomato cheese", ["pizza"], 650, 0.8),
                    (4, 2, "pepperoni pizza", "spicy", ["pizza"], 750, 0.6),
                ],
            )
        finally:
            await conn.close()

    import asyncio

    asyncio.run(seed())
    rest, dishes = asyncio.run(reindex(full=True))
    assert rest == 2 and dishes == 4

    from app.search import close_client

    asyncio.run(close_client())
    return True


def test_search_endpoint_returns_dual_arrays(stack, seeded):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        resp = client.get("/search?q=biryani")
        assert resp.status_code == 200
        body = resp.json()
        assert "restaurants" in body and "dishes" in body
        assert any(r["name"] == "kacchi bhai" for r in body["restaurants"])
        assert any(d["name"] == "kacchi biryani" for d in body["dishes"])


def test_fuzzy_matches_typo(stack, seeded):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        resp = client.get("/search?q=piza")
        assert resp.status_code == 200
        names = [d["name"] for d in resp.json()["dishes"]]
        assert any("pizza" in n for n in names)


def test_empty_result_graceful(stack, seeded):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        resp = client.get("/search?q=zzzzqqqq")
        assert resp.status_code == 200
        body = resp.json()
        assert body["restaurants"] == []
        assert body["dishes"] == []


def test_rejects_short_query(stack, seeded):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        assert client.get("/search?q=a").status_code == 422
        assert client.get("/search?q=" + "x" * 101).status_code == 422


def test_cache_hit_second_call(stack, seeded):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        first = client.get("/search?q=pizza").json()
        second = client.get("/search?q=pizza").json()
        assert first == second
