import asyncio

from grpc import aio

import search_pb2
import search_pb2_grpc

from .cache import cache_flush
from .config import settings
from .logging_config import get_logger
from .reindex import reindex
from .search import get_index_stats

logger = get_logger()


class AdminService(search_pb2_grpc.AdminServiceServicer):
    async def Health(self, request, context):
        from .cache import cache_ping
        from .search import opensearch_ping

        os_ok = await opensearch_ping()
        redis_ok = await cache_ping()
        return search_pb2.HealthResponse(
            status="ok" if os_ok and redis_ok else "degraded",
            opensearch="up" if os_ok else "down",
            redis="up" if redis_ok else "down",
            postgres="up",
        )

    async def Reindex(self, request, context):
        logger.info("reindex_started", full=request.full)
        rest_count, dish_count, prod_count, brand_count = await reindex(full=request.full)
        logger.info(
            "reindex_finished",
            restaurants=rest_count,
            dishes=dish_count,
            products=prod_count,
            brands=brand_count,
        )
        return search_pb2.ReindexResponse(
            started=True,
            restaurants_count=rest_count,
            dishes_count=dish_count,
            products_count=prod_count,
            brands_count=brand_count,
        )

    async def FlushCache(self, request, context):
        deleted = await cache_flush()
        logger.info("cache_flushed", keys_deleted=deleted)
        return search_pb2.FlushCacheResponse(keys_deleted=deleted)

    async def GetIndexStats(self, request, context):
        stats = await get_index_stats()
        return search_pb2.GetIndexStatsResponse(
            restaurants_count=stats["restaurants_count"],
            dishes_count=stats["dishes_count"],
            products_count=stats["products_count"],
            brands_count=stats["brands_count"],
            status="ready",
        )


async def serve() -> None:
    server = aio.server()
    search_pb2_grpc.add_AdminServiceServicer_to_server(AdminService(), server)
    server.add_insecure_port(f"0.0.0.0:{settings.grpc_port}")
    logger.info("grpc_server_started", port=settings.grpc_port)
    await server.start()
    await server.wait_for_termination()


if __name__ == "__main__":
    asyncio.run(serve())
