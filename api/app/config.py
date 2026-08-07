from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    opensearch_url: str = "http://localhost:9200"
    redis_url: str = "redis://localhost:6379/0"
    database_url: str = "postgresql+asyncpg://search:search_dev_only@localhost:5432/search_db"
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
    # Comma-separated datasets to serve. "products" is the public dataset shipped
    # with the repo; "food" needs local-only source data and ES mappings, so it
    # stays off unless explicitly enabled.
    datasets: str = "products"

    @property
    def enabled_datasets(self) -> set[str]:
        return {d.strip() for d in self.datasets.split(",") if d.strip()}

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
