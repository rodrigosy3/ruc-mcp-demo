from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from app.api.dashboard_routes import router as dashboard_router
from app.api.health_routes import router as health_router
from app.api.oauth_routes import router as oauth_router
from app.core.exceptions import register_exception_handlers
from app.db.seed import run_seed
from app.db.session import dispose_engine
from app.mcp.server import create_mcp_server
from app.services.oauth_service import OAuthProtocolError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)

_STATIC_DIR = Path(__file__).resolve().parents[1] / "static"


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
    """Build and configure the FastAPI monolith with OAuth 2.1, MCP /mcp, and Dashboard."""
    _mcp_server, mcp_session_manager, mcp_asgi_app = create_mcp_server()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info("Starting ruc-mcp-demo application")
        await run_seed()
        async with mcp_session_manager.run():
            try:
                yield
            finally:
                await dispose_engine()
                logger.info("Stopped ruc-mcp-demo application")

    application = FastAPI(
        title="RUC MCP Demo",
        version="0.1.0",
        lifespan=lifespan,
    )
    register_exception_handlers(application)
    register_oauth_exception_handler(application)

    application.include_router(health_router)
    application.include_router(oauth_router)
    application.include_router(dashboard_router)

    # Mount /mcp Streamable HTTP endpoint directly without trailing-slash redirects.
    application.router.routes.append(
        Route(
            "/mcp",
            endpoint=mcp_asgi_app,
            name="mcp_streamable_http",
            include_in_schema=False,
        )
    )

    # Mount /static pointing to root static/ without failing before Handoff 05 creates it.
    application.mount(
        "/static",
        StaticFiles(directory=str(_STATIC_DIR), check_dir=False),
        name="static",
    )
    return application


app = create_app()
