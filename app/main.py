from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI

from app.api.health_routes import router as health_router
from app.core.exceptions import register_exception_handlers
from app.db.seed import run_seed
from app.db.session import dispose_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Run idempotent seed on startup and dispose DB pool on shutdown."""
    logger.info("Starting ruc-mcp-demo application")
    await run_seed()
    try:
        yield
    finally:
        await dispose_engine()
        logger.info("Stopped ruc-mcp-demo application")


def create_app() -> FastAPI:
    """Build and configure the FastAPI application instance."""
    application = FastAPI(
        title="RUC MCP Demo",
        version="0.1.0",
        lifespan=lifespan,
    )
    register_exception_handlers(application)
    application.include_router(health_router)
    return application


app = create_app()
