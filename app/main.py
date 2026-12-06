from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.health_routes import router as health_router
from app.api.oauth_routes import router as oauth_router
from app.core.exceptions import register_exception_handlers
from app.db.seed import run_seed
from app.db.session import dispose_engine
from app.services.oauth_service import OAuthProtocolError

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


def register_oauth_exception_handler(app: FastAPI) -> None:
    """Render RFC 6749 OAuth protocol errors as {error, error_description} JSON."""

    @app.exception_handler(OAuthProtocolError)
    async def oauth_protocol_error_handler(
        request: Request,
        exc: OAuthProtocolError,
    ) -> JSONResponse:
        logger.warning(
            "OAuth protocol error [%s] on %s %s: %s",
            exc.oauth_error,
            request.method,
            request.url.path,
            exc.error_description,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": exc.oauth_error,
                "error_description": exc.error_description,
            },
            headers={
                "Cache-Control": "no-store",
                "Pragma": "no-cache",
            },
        )


def create_app() -> FastAPI:
    """Build and configure the FastAPI application instance."""
    application = FastAPI(
        title="RUC MCP Demo",
        version="0.1.0",
        lifespan=lifespan,
    )
    register_exception_handlers(application)
    register_oauth_exception_handler(application)
    application.include_router(health_router)
    application.include_router(oauth_router)
    return application


app = create_app()
