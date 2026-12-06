from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, patch
import uuid

from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dashboard_routes import get_audit_service, get_ruc_service, router as dashboard_router
from app.core.config import Settings
from app.core.exceptions import ForbiddenError, ValidationError, register_exception_handlers
from app.core.security import AuthenticatedUser, create_access_token
from app.db.models import AuditLog, Ruc, User
from app.mcp.rbac import allowed_tools_for_role
from app.mcp.server import McpBearerAuthASGI, create_mcp_server
from app.repositories.audit_repository import AuditRepository
from app.repositories.ruc_repository import RucRepository
from app.schemas.ruc import RucCreateDTO, RucUpdateDTO
from app.services.audit_service import AuditService
from app.services.ruc_service import RucService, _to_detail_dto


def _make_user(role: str) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid.uuid4(),
        username=role,
        role=role,  # type: ignore[arg-type]
        scope=role,
    )


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        base_url="https://demo.railway.app",
        port=8000,
        postgres_user="user",
        postgres_password="test-password",
        postgres_db="db",
        database_url="postgresql+asyncpg://user:pass@localhost:5432/db",
        jwt_secret_key="k" * 40,
        jwt_algorithm="HS256",
        jwt_expire_minutes=240,
        seed_viewer_password="v",
        seed_operator_password="o",
        seed_admin_password="a",
    )


class InMemoryRucAndAuditStore:
    """In-memory fake repositories to isolate RucService and AuditService unit tests."""

    def __init__(self) -> None:
        self.rucs: dict[str, Ruc] = {}
        self.logs: list[AuditLog] = []
        self._next_log_id = 1

    def add_sample_ruc(self) -> Ruc:
        now = datetime.now(timezone.utc)
        record = Ruc(
            ruc="20601820111",
            business_name="SERVICIOS GENERALES SIHUES E.I.R.L.",
            trade_name=None,
            taxpayer_type="E.I.R.L.",
            status="ACTIVO",
            condition="HABIDO",
            start_date=date(2023, 3, 3),
            department="Ica",
            extra_data={"rubro": "servicios"},
            created_at=now,
            updated_at=now,
        )
        self.rucs[record.ruc] = record
        return record

    def build_services(self) -> tuple[RucService, AuditService, AsyncMock]:
        session = AsyncMock(spec=AsyncSession)

        ruc_repo = AsyncMock(spec=RucRepository)
        ruc_repo.get_by_ruc.side_effect = lambda r: self.rucs.get(r)

        async def search_rucs(
            *,
            query: str | None = None,
            status: str | None = None,
            department: str | None = None,
            limit: int = 50,
            offset: int = 0,
        ) -> tuple[list[Ruc], int]:
            matches = list(self.rucs.values())
            if query:
                q_low = query.lower()
                matches = [
                    r
                    for r in matches
                    if q_low in r.ruc.lower()
                    or q_low in r.business_name.lower()
                    or (r.trade_name and q_low in r.trade_name.lower())
                ]
            if status:
                matches = [r for r in matches if r.status.upper() == status.upper()]
            if department:
                matches = [
                    r for r in matches if r.department and department.lower() in r.department.lower()
                ]
            return matches[offset : offset + limit], len(matches)

        async def create_ruc(record: Ruc) -> Ruc:
            self.rucs[record.ruc] = record
            return record

        async def update_ruc(record: Ruc) -> Ruc:
            self.rucs[record.ruc] = record
            return record

        async def delete_ruc(record: Ruc) -> None:
            self.rucs.pop(record.ruc, None)

        async def get_ruc_stats() -> tuple[int, int]:
            total = len(self.rucs)
            active = sum(1 for r in self.rucs.values() if r.status.upper() == "ACTIVO")
            return total, active

        ruc_repo.search.side_effect = search_rucs
        ruc_repo.create.side_effect = create_ruc
        ruc_repo.update.side_effect = update_ruc
        ruc_repo.delete.side_effect = delete_ruc
        ruc_repo.get_stats.side_effect = get_ruc_stats

        audit_repo = AsyncMock(spec=AuditRepository)

        async def create_log(log: AuditLog) -> AuditLog:
            log.id = self._next_log_id
            self._next_log_id += 1
            log.created_at = datetime.now(timezone.utc)
            self.logs.append(log)
            return log

        async def list_logs(
            *,
            role: str | None = None,
            decision: str | None = None,
            tool_name: str | None = None,
            limit: int = 50,
            offset: int = 0,
        ) -> tuple[list[AuditLog], int]:
            matches = list(reversed(self.logs))
            if role:
                matches = [x for x in matches if x.role == role.lower()]
            if decision:
                matches = [x for x in matches if x.decision == decision.upper()]
            if tool_name:
                matches = [x for x in matches if x.tool_name == tool_name]
            return matches[offset : offset + limit], len(matches)

        async def get_audit_stats() -> tuple[int, int, int]:
            return (
                sum(1 for x in self.logs if x.decision == "ALLOWED"),
                sum(1 for x in self.logs if x.decision == "DENIED"),
                sum(1 for x in self.logs if x.decision == "ERROR"),
            )

        audit_repo.create.side_effect = create_log
        audit_repo.list_logs.side_effect = list_logs
        audit_repo.get_stats.side_effect = get_audit_stats

        audit_service = AuditService(session, audit_repository=audit_repo)
        ruc_service = RucService(session, ruc_repository=ruc_repo, audit_service=audit_service)
        return ruc_service, audit_service, session


# === 1. RBAC Matrix Tests ===


def test_rbac_allowed_tools_matrix() -> None:
    assert allowed_tools_for_role("viewer") == frozenset({"get_ruc", "search_rucs"})
    assert allowed_tools_for_role("operator") == frozenset(
        {"get_ruc", "search_rucs", "create_ruc", "update_ruc"}
    )
    assert allowed_tools_for_role("admin") == frozenset(
        {"get_ruc", "search_rucs", "create_ruc", "update_ruc", "delete_ruc"}
    )
    assert allowed_tools_for_role("unknown") == frozenset()


# === 2. Anti-Overwrite & RBAC Enforcement Tests ===


@pytest.mark.asyncio
async def test_create_ruc_blocks_duplicate_and_returns_existing_record() -> None:
    store = InMemoryRucAndAuditStore()
    store.add_sample_ruc()
    service, _, _ = store.build_services()
    operator = _make_user("operator")

    payload = RucCreateDTO(
        ruc="20601820111",
        business_name="INTENTO SOBRESCRITURA S.A.C.",
        taxpayer_type="S.A.C.",
        status="ACTIVO",
        condition="HABIDO",
    )
    result = await service.mcp_create_ruc(operator, payload)

    assert result["status"] == "CONFLICT_EXISTS"
    assert "update_ruc" in result["message"]
    assert result["existing_record"]["ruc"] == "20601820111"
    assert result["existing_record"]["business_name"] == "SERVICIOS GENERALES SIHUES E.I.R.L."
    # Original record must remain untouched
    assert store.rucs["20601820111"].business_name == "SERVICIOS GENERALES SIHUES E.I.R.L."
    # Audit log must register DENIED with exact duplicate detail
    assert len(store.logs) == 1
    assert store.logs[0].decision == "DENIED"
    assert store.logs[0].tool_name == "create_ruc"
    assert store.logs[0].detail == "Duplicado: RUC ya registrado; requiere confirmación para update_ruc"


@pytest.mark.asyncio
async def test_viewer_blocked_from_write_tools_and_audited() -> None:
    store = InMemoryRucAndAuditStore()
    store.add_sample_ruc()
    service, _, _ = store.build_services()
    viewer = _make_user("viewer")

    create_dto = RucCreateDTO(
        ruc="20601820111",
        business_name="TEST S.A.C.",
        taxpayer_type="S.A.C.",
        status="ACTIVO",
        condition="HABIDO",
    )
    with pytest.raises(ForbiddenError):
        await service.mcp_create_ruc(viewer, create_dto)

    with pytest.raises(ForbiddenError):
        await service.mcp_update_ruc(viewer, "20601820111", RucUpdateDTO(status="BAJA"))

    with pytest.raises(ForbiddenError):
        await service.mcp_delete_ruc(viewer, "20601820111", "Registro de prueba")

    assert len(store.logs) == 3
    assert all(log.decision == "DENIED" and log.role == "viewer" for log in store.logs)


@pytest.mark.asyncio
async def test_operator_blocked_from_delete_ruc_and_audited() -> None:
    store = InMemoryRucAndAuditStore()
    store.add_sample_ruc()
    service, _, _ = store.build_services()
    operator = _make_user("operator")

    with pytest.raises(ForbiddenError):
        await service.mcp_delete_ruc(operator, "20601820111", "Solicitud de borrado no autorizada")

    assert "20601820111" in store.rucs
    assert len(store.logs) == 1
    assert store.logs[0].decision == "DENIED"
    assert store.logs[0].tool_name == "delete_ruc"
    assert store.logs[0].role == "operator"


@pytest.mark.asyncio
async def test_update_ruc_merges_extra_data_and_admin_delete_records_reason() -> None:
    store = InMemoryRucAndAuditStore()
    store.add_sample_ruc()
    service, _, _ = store.build_services()
    operator = _make_user("operator")
    admin = _make_user("admin")

    updated = await service.mcp_update_ruc(
        operator,
        "20601820111",
        RucUpdateDTO(department="Lima", extra_data={"verificado": True}),
    )
    assert updated["department"] == "Lima"
    assert updated["extra_data"] == {"rubro": "servicios", "verificado": True}

    with pytest.raises(ValidationError):
        await service.mcp_delete_ruc(admin, "20601820111", "abc")

    deleted = await service.mcp_delete_ruc(admin, "20601820111", "Baja definitiva verificada")
    assert deleted == {"status": "DELETED", "ruc": "20601820111"}
    assert "20601820111" not in store.rucs
    assert store.logs[-1].decision == "ALLOWED"
    assert store.logs[-1].detail == "Baja definitiva verificada"


@pytest.mark.asyncio
async def test_write_operations_rollback_on_commit_failure() -> None:
    store = InMemoryRucAndAuditStore()
    service, _, session = store.build_services()
    operator = _make_user("operator")
    session.commit.side_effect = RuntimeError("db commit error")

    payload = RucCreateDTO(
        ruc="20601820111",
        business_name="SERVICIOS GENERALES SIHUES E.I.R.L.",
        taxpayer_type="E.I.R.L.",
        status="ACTIVO",
        condition="HABIDO",
    )
    with pytest.raises(RuntimeError, match="db commit error"):
        await service.mcp_create_ruc(operator, payload)

    session.rollback.assert_awaited_once()


# === 3. Dashboard Read-Only API & /mcp Bearer Auth Tests ===


@pytest.mark.asyncio
async def test_dashboard_read_api_endpoints_and_404() -> None:
    store = InMemoryRucAndAuditStore()
    store.add_sample_ruc()
    ruc_service, audit_service, _ = store.build_services()
    viewer = _make_user("viewer")
    await ruc_service.mcp_get_ruc(viewer, "20601820111")

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(dashboard_router)
    app.dependency_overrides[get_ruc_service] = lambda: ruc_service
    app.dependency_overrides[get_audit_service] = lambda: audit_service

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        r_list = await client.get("/api/v1/rucs")
        r_detail = await client.get("/api/v1/rucs/20601820111")
        r_missing = await client.get("/api/v1/rucs/20100047218")
        r_logs = await client.get("/api/v1/audit-logs")

    assert r_list.status_code == 200
    assert r_list.json()["total"] == 1
    assert r_list.json()["stats"] == {"total_rucs": 1, "active_rucs": 1}

    assert r_detail.status_code == 200
    assert r_detail.json()["ruc"] == "20601820111"
    assert r_detail.json()["extra_data"] == {"rubro": "servicios"}

    assert r_missing.status_code == 404
    assert r_missing.json() == {"error": "not_found", "message": "RUC no encontrado"}

    assert r_logs.status_code == 200
    assert r_logs.json()["total"] == 1
    assert r_logs.json()["stats"] == {"allowed": 1, "denied": 0, "error": 0}


@pytest.mark.asyncio
async def test_mcp_bearer_auth_returns_401_with_www_authenticate_header() -> None:
    settings = _make_settings()

    async def dummy_inner(scope, receive, send):  # pragma: no cover
        raise AssertionError("Inner MCP app must not execute without valid Bearer token")

    protected_app = McpBearerAuthASGI(dummy_inner, settings=settings)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=protected_app),
        base_url="http://test",
    ) as client:
        r_missing = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        r_bad = await client.post(
            "/mcp",
            headers={"Authorization": "Bearer invalid.jwt.token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )

    expected_header = 'Bearer resource_metadata="https://demo.railway.app/.well-known/oauth-protected-resource"'
    assert r_missing.status_code == 401
    assert r_missing.headers["www-authenticate"] == expected_header
    assert r_bad.status_code == 401
    assert r_bad.headers["www-authenticate"] == expected_header


@pytest.mark.asyncio
async def test_mcp_streamable_http_double_layer_rbac_list_and_call() -> None:
    settings = _make_settings()
    _mcp_server, session_manager, _default_asgi = create_mcp_server()
    from mcp.server.streamable_http_manager import StreamableHTTPASGIApp

    mcp_asgi = McpBearerAuthASGI(StreamableHTTPASGIApp(session_manager), settings=settings)

    recorded_events: list[dict[str, object]] = []

    class FakeAuditService:
        def __init__(self, _session: object) -> None:
            pass

        async def record_event(self, **kwargs: object) -> None:
            recorded_events.append(kwargs)

    @asynccontextmanager
    async def fake_session_cm():
        yield AsyncMock(spec=AsyncSession)

    headers_base = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }

    with (
        patch("app.mcp.server.get_session_factory", return_value=fake_session_cm),
        patch("app.mcp.server.AuditService", FakeAuditService),
    ):
        async with session_manager.run():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=mcp_asgi),
                base_url="http://test",
            ) as client:
                expected_by_role = {
                    "viewer": ["get_ruc", "search_rucs"],
                    "operator": ["create_ruc", "get_ruc", "search_rucs", "update_ruc"],
                    "admin": ["create_ruc", "delete_ruc", "get_ruc", "search_rucs", "update_ruc"],
                }

                for role, expected_tools in expected_by_role.items():
                    token, _ = create_access_token(
                        user_id=uuid.uuid4(),
                        username=role,
                        role=role,
                        settings=settings,
                    )
                    h = {**headers_base, "Authorization": f"Bearer {token}"}
                    r_list = await client.post(
                        "/mcp",
                        headers=h,
                        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                    )
                    assert r_list.status_code == 200
                    names = sorted(t["name"] for t in r_list.json()["result"]["tools"])
                    assert names == expected_tools

                # Layer 2: viewer attempting delete_ruc directly via tools/call
                viewer_tok, _ = create_access_token(
                    user_id=uuid.uuid4(),
                    username="viewer",
                    role="viewer",
                    settings=settings,
                )
                r_forbidden = await client.post(
                    "/mcp",
                    headers={**headers_base, "Authorization": f"Bearer {viewer_tok}"},
                    json={
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "delete_ruc",
                            "arguments": {"ruc": "20601820111", "reason": "Intento directo"},
                        },
                    },
                )
                assert r_forbidden.status_code == 200
                body = r_forbidden.json()["result"]
                assert body["isError"] is True
                assert body["structuredContent"]["status"] == "FORBIDDEN"

    assert len(recorded_events) == 1
    assert recorded_events[0]["decision"] == "DENIED"
    assert recorded_events[0]["tool_name"] == "delete_ruc"
    assert recorded_events[0]["role"] == "viewer"


@pytest.mark.asyncio
async def test_update_ruc_overrides_stale_loaded_updater_username_and_preserves_creator() -> None:
    store = InMemoryRucAndAuditStore()
    record = store.add_sample_ruc()
    admin_orm = User(
        id=uuid.uuid4(),
        username="admin",
        password_hash="hash",
        role="admin",
        is_active=True,
    )
    record.creator = admin_orm
    record.updater = admin_orm

    service, _, _ = store.build_services()
    operator = _make_user("operator")

    updated = await service.mcp_update_ruc(
        operator,
        "20601820111",
        RucUpdateDTO(department="Cusco"),
    )
    assert updated["created_by_username"] == "admin"
    assert updated["updated_by_username"] == "operator"


def test_to_detail_dto_does_not_trigger_lazy_load_on_unloaded_relationships() -> None:
    now = datetime.now(timezone.utc)
    record = Ruc(
        ruc="20100047218",
        business_name="EMPRESA SIN RELACIONES CARGADAS S.A.C.",
        taxpayer_type="S.A.C.",
        status="ACTIVO",
        condition="HABIDO",
        extra_data={},
        created_at=now,
        updated_at=now,
    )
    # Simulate an unloaded SQLAlchemy relationship that would raise MissingGreenlet if accessed
    from sqlalchemy import inspect as sa_inspect

    state = sa_inspect(record)
    state.expired_attributes.update({"creator", "updater"})

    dto = _to_detail_dto(
        record,
        created_by_username_override="operator",
        updated_by_username_override="operator",
    )
    assert dto.created_by_username == "operator"
    assert dto.updated_by_username == "operator"

    dto_unloaded = _to_detail_dto(record)
    assert dto_unloaded.created_by_username is None
    assert dto_unloaded.updated_by_username is None

