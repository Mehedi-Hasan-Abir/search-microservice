import logging
import uuid

import structlog

structlog.configure(
    processors=[
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
)

SERVICE = "search-microservice"


def get_logger() -> structlog.stdlib.BoundLogger:
    return structlog.get_logger()


def new_trace_id() -> str:
    return uuid.uuid4().hex[:16]


def log_request(
    query: str,
    latency_ms: float,
    cache_hit: bool,
    results_count: int,
    trace_id: str,
) -> None:
    structlog.get_logger().info(
        "search_request",
        service=SERVICE,
        trace_id=trace_id,
        query=query,
        latency_ms=round(latency_ms, 2),
        cache_hit=cache_hit,
        results_count=results_count,
    )
