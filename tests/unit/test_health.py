from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock
import uuid

from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.health_routes import router as health_router
from app.core.config import Settings
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
    register_exception_handlers,
)
from app.db.seed import seed_database
from app.db.session import get_db_session


def _build_test_app() -> FastAPI:
    """Create a FastAPI app without running startup DB seed."""
    test_app = FastAPI()
    register_exception_handlers(test_app)
    test_app.include_router(health_router)
    return test_app


def _build_test_settings(database_url: str = "postgresql://user:pass@localhost:5432/db") -> Settings:
    """Construct isolated Settings instance bypassing local .env file."""
    return Settings(
        _env_file=None,
        app_env="test",
        base_url="http://localhost:8000/",
        port=8000,
        postgres_user="user",
        postgres_password="test-password",
        postgres_db="db",
        database_url=database_url,
        jwt_secret_key="a" * 32,
        jwt_algorithm="HS256",
        jwt_expire_minutes=240,
        seed_viewer_password="viewer-test-password",
        seed_operator_password="operator-test-password",
        seed_admin_password="admin-test-password",
    )


@pytest.mark.asyncio
async def test_health_returns_200_when_database_is_connected() -> None:
    app = _build_test_app()
    mock_session = AsyncMock(spec=AsyncSession)
    mock_session.execute.return_value = 1

    async def override_db_session() -> AsyncGenerator[AsyncSession, None]:
        yield mock_session

    app.dependency_overrides[get_db_session] = override_db_session

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}
    mock_session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_health_returns_503_when_database_is_unreachable() -> None:
    app = _build_test_app()
    mock_session = AsyncMock(spec=AsyncSession)
    mock_session.execute.side_effect = RuntimeError("connection refused")

    async def override_db_session() -> AsyncGenerator[AsyncSession, None]:
        yield mock_session

    app.dependency_overrides[get_db_session] = override_db_session

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "unreachable"}


def test_settings_normalizes_database_url_and_base_url() -> None:
    pg_settings = _build_test_settings("postgresql://user:pass@db.railway.internal:5432/app")
    assert pg_settings.database_url == "postgresql+asyncpg://user:pass@db.railway.internal:5432/app"
    assert pg_settings.base_url == "http://localhost:8000"

    legacy_settings = _build_test_settings("postgres://user:pass@localhost:5432/app")
    assert legacy_settings.database_url == "postgresql+asyncpg://user:pass@localhost:5432/app"

    async_settings = _build_test_settings("postgresql+asyncpg://user:pass@localhost:5432/app")
    assert async_settings.database_url == "postgresql+asyncpg://user:pass@localhost:5432/app"


@pytest.mark.asyncio
async def test_global_exception_handlers_hide_internal_traces() -> None:
    app = _build_test_app()

    @app.get("/test/not-found")
    async def raise_not_found() -> None:
        raise NotFoundError("RUC no encontrado")

    @app.get("/test/conflict")
    async def raise_conflict() -> None:
        raise ConflictError("RUC duplicado")

    @app.get("/test/unauthorized")
    async def raise_unauthorized() -> None:
        raise UnauthorizedError("Token invalido")

    @app.get("/test/forbidden")
    async def raise_forbidden() -> None:
        raise ForbiddenError("Acceso denegado")

    @app.get("/test/validation")
    async def raise_validation() -> None:
        raise ValidationError("RUC invalido")

    @app.get("/test/crash")
    async def raise_crash() -> None:
        raise RuntimeError("sensitive internal db detail")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        r404 = await client.get("/test/not-found")
        r409 = await client.get("/test/conflict")
        r401 = await client.get("/test/unauthorized")
        r403 = await client.get("/test/forbidden")
        r422 = await client.get("/test/validation")
        r500 = await client.get("/test/crash")

    assert r404.status_code == 404 and r404.json()["error"] == "not_found"
    assert r409.status_code == 409 and r409.json()["error"] == "conflict"
    assert r401.status_code == 401 and r401.json()["error"] == "unauthorized"
    assert r403.status_code == 403 and r403.json()["error"] == "forbidden"
    assert r422.status_code == 422 and r422.json()["error"] == "validation_error"
    assert r500.status_code == 500
    assert r500.json() == {
        "error": "internal_server_error",
        "message": "Internal server error",
    }
    assert "sensitive internal db detail" not in r500.text


@pytest.mark.asyncio
async def test_seed_database_executes_idempotent_inserts_and_commits() -> None:
    settings = _build_test_settings()
    mock_session = AsyncMock(spec=AsyncSession)
    mock_session.scalar.return_value = uuid.uuid4()

    await seed_database(mock_session, settings)

    # 3 users + 1 sample RUC inserted via ON CONFLICT DO NOTHING
    assert mock_session.execute.await_count == 4
    mock_session.commit.assert_awaited_once()
    mock_session.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_seed_database_rolls_back_on_error() -> None:
    settings = _build_test_settings()
    mock_session = AsyncMock(spec=AsyncSession)
    mock_session.execute.side_effect = RuntimeError("db write error")

    with pytest.raises(RuntimeError, match="db write error"):
        await seed_database(mock_session, settings)

    mock_session.rollback.assert_awaited_once()
    mock_session.commit.assert_not_awaited()
