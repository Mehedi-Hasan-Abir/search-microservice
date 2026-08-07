from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    opensearch_url: str = "http://localhost:9200"
    redis_url: str = "redis://localhost:6379/0"
    database_url: str = "postgresql+asyncpg://search:search_dev_only@localhost:5432/food_search"
    grpc_port: int = 50051
    cache_ttl_seconds: int = 300
    query_min_length: int = 2
    query_max_length: int = 100
    limit_restaurants: int = 5
    limit_dishes: int = 5
    limit_products: int = 8
    limit_brands: int = 2
    rate_limit_bypass: bool = False
    auto_reindex: bool = True

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
