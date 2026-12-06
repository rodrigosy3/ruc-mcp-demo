from datetime import date, datetime, timezone
from unittest.mock import AsyncMock
import uuid

from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dashboard_routes import get_ruc_service, router as dashboard_router
from app.core.exceptions import ConflictError, register_exception_handlers
from app.db.models import Ruc, User
from app.repositories.ruc_repository import RucRepository
from app.schemas.ruc import RucCreateDTO
from app.services.audit_service import AuditService
from app.services.ruc_service import RucService


def _build_test_app(ruc_service: RucService) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(dashboard_router)
    app.dependency_overrides[get_ruc_service] = lambda: ruc_service
    return app


def _build_in_memory_ruc_service() -> tuple[RucService, dict[str, Ruc], AsyncMock, AsyncMock]:
    store: dict[str, Ruc] = {}
    session = AsyncMock(spec=AsyncSession)

    ruc_repo = AsyncMock(spec=RucRepository)
    ruc_repo.get_by_ruc.side_effect = lambda ruc: store.get(ruc)

    async def create_ruc(record: Ruc) -> Ruc:
        store[record.ruc] = record
        return record

    ruc_repo.create.side_effect = create_ruc

    audit_service = AsyncMock(spec=AuditService)
    service = RucService(
        session,
        ruc_repository=ruc_repo,
        audit_service=audit_service,
    )
    return service, store, session, audit_service


@pytest.mark.asyncio
async def test_post_rucs_creates_minimal_record_without_audit_logs() -> None:
    service, store, session, audit_service = _build_in_memory_ruc_service()
    app = _build_test_app(service)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/rucs",
            json={
                "ruc": "20100047218",
                "business_name": "  EMPRESA DEMO MINIMA S.A.C.  ",
                "taxpayer_type": "S.A.C.",
                "status": "ACTIVO",
                "condition": "HABIDO",
            },
        )

    assert response.status_code == 201
    body = response.json()
    assert body["ruc"] == "20100047218"
    assert body["business_name"] == "EMPRESA DEMO MINIMA S.A.C."
    assert body["taxpayer_type"] == "S.A.C."
    assert body["status"] == "ACTIVO"
    assert body["condition"] == "HABIDO"
    assert body["extra_data"] == {}
    assert body["created_by_username"] is None
    assert body["updated_by_username"] is None

    persisted = store["20100047218"]
    assert persisted.created_by is None
    assert persisted.updated_by is None
    session.commit.assert_awaited_once()
    audit_service.record_event.assert_not_called()


@pytest.mark.asyncio
async def test_post_rucs_creates_full_14_field_record_with_extra_data() -> None:
    service, store, session, audit_service = _build_in_memory_ruc_service()
    app = _build_test_app(service)

    payload = {
        "ruc": "20555123451",
        "business_name": "CONSULTORA TRIBUTARIA ANDINA S.A.C.",
        "trade_name": "ANDINA TAX",
        "taxpayer_type": "S.A.C.",
        "status": "ACTIVO",
        "condition": "HABIDO",
        "start_date": "2021-05-10",
        "fiscal_address": "AV. JAVIER PRADO ESTE 1234",
        "department": "Lima",
        "province": "Lima",
        "district": "San Isidro",
        "economic_activity": "ACTIVIDADES DE CONTABILIDAD Y AUDITORÍA",
        "source_notes": "Alta manual desde dashboard demo",
        "extra_data": {"ciiu": "6920", "regimen": "MYPE Tributario", "verificado": True},
    }

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post("/api/v1/rucs", json=payload)

    assert response.status_code == 201
    body = response.json()
    assert body["ruc"] == "20555123451"
    assert body["trade_name"] == "ANDINA TAX"
    assert body["start_date"] == "2021-05-10"
    assert body["fiscal_address"] == "AV. JAVIER PRADO ESTE 1234"
    assert body["department"] == "Lima"
    assert body["province"] == "Lima"
    assert body["district"] == "San Isidro"
    assert body["economic_activity"] == "ACTIVIDADES DE CONTABILIDAD Y AUDITORÍA"
    assert body["source_notes"] == "Alta manual desde dashboard demo"
    assert body["extra_data"] == {"ciiu": "6920", "regimen": "MYPE Tributario", "verificado": True}
    assert body["created_by_username"] is None
    assert body["updated_by_username"] is None
    assert store["20555123451"].start_date == date(2021, 5, 10)
    session.commit.assert_awaited_once()
    audit_service.record_event.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid_payload",
    [
        {
            "ruc": "30601820111",  # Prefijo inválido
            "business_name": "EMPRESA DEMO S.A.C.",
            "taxpayer_type": "S.A.C.",
            "status": "ACTIVO",
            "condition": "HABIDO",
        },
        {
            "ruc": "2060182011",  # Longitud incorrecta (10 dígitos)
            "business_name": "EMPRESA DEMO S.A.C.",
            "taxpayer_type": "S.A.C.",
            "status": "ACTIVO",
            "condition": "HABIDO",
        },
        {
            "ruc": "20601820112",  # Dígito verificador Mod-11 inválido
            "business_name": "EMPRESA DEMO S.A.C.",
            "taxpayer_type": "S.A.C.",
            "status": "ACTIVO",
            "condition": "HABIDO",
        },
        {
            "ruc": "20601820111",
            "business_name": "   ",  # Campo obligatorio en blanco
            "taxpayer_type": "S.A.C.",
            "status": "ACTIVO",
            "condition": "HABIDO",
        },
        {
            "ruc": "20601820111",
            "business_name": "EMPRESA DEMO S.A.C.",
            "taxpayer_type": "",  # Campo obligatorio vacío
            "status": "ACTIVO",
            "condition": "HABIDO",
        },
    ],
)
async def test_post_rucs_rejects_invalid_input_with_422(
    invalid_payload: dict[str, object],
) -> None:
    service, store, session, audit_service = _build_in_memory_ruc_service()
    app = _build_test_app(service)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post("/api/v1/rucs", json=invalid_payload)

    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "validation_error"
    assert body["message"] == "Invalid request parameters"
    assert isinstance(body["details"], list) and len(body["details"]) >= 1
    assert store == {}
    session.commit.assert_not_awaited()
    audit_service.record_event.assert_not_called()


@pytest.mark.asyncio
async def test_post_rucs_rejects_duplicate_with_409_and_existing_record() -> None:
    service, store, session, audit_service = _build_in_memory_ruc_service()
    now = datetime.now(timezone.utc)
    admin_user = User(
        id=uuid.uuid4(),
        username="admin",
        password_hash="hash",
        role="admin",
        is_active=True,
    )
    existing = Ruc(
        ruc="20601820111",
        business_name="SERVICIOS GENERALES SIHUES E.I.R.L.",
        taxpayer_type="E.I.R.L.",
        status="ACTIVO",
        condition="HABIDO",
        start_date=date(2023, 3, 3),
        department="Ica",
        extra_data={},
        created_by=admin_user.id,
        updated_by=admin_user.id,
        created_at=now,
        updated_at=now,
        creator=admin_user,
        updater=admin_user,
    )
    store[existing.ruc] = existing

    app = _build_test_app(service)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/rucs",
            json={
                "ruc": "20601820111",
                "business_name": "INTENTO SOBRESCRITURA S.A.C.",
                "taxpayer_type": "S.A.C.",
                "status": "BAJA DEFINITIVA",
                "condition": "NO HABIDO",
            },
        )

    assert response.status_code == 409
    body = response.json()
    assert body["error"] == "conflict"
    assert (
        body["message"]
        == "El RUC ya existe en la base de datos. No se permite sobrescribir desde el alta manual."
    )
    assert body["details"]["existing_record"]["ruc"] == "20601820111"
    assert (
        body["details"]["existing_record"]["business_name"]
        == "SERVICIOS GENERALES SIHUES E.I.R.L."
    )
    assert body["details"]["existing_record"]["created_by_username"] == "admin"
    assert store["20601820111"].business_name == "SERVICIOS GENERALES SIHUES E.I.R.L."
    session.commit.assert_not_awaited()
    audit_service.record_event.assert_not_called()


@pytest.mark.asyncio
async def test_create_ruc_from_dashboard_rolls_back_and_translates_integrity_error() -> None:
    service, _store, session, audit_service = _build_in_memory_ruc_service()
    session.commit.side_effect = IntegrityError("INSERT INTO rucs", {}, Exception("duplicate key"))

    payload = RucCreateDTO(
        ruc="20100047218",
        business_name="EMPRESA RACE CONDITION S.A.C.",
        taxpayer_type="S.A.C.",
        status="ACTIVO",
        condition="HABIDO",
    )
    with pytest.raises(ConflictError) as exc_info:
        await service.create_ruc_from_dashboard(payload)

    assert (
        exc_info.value.message
        == "El RUC ya existe en la base de datos. No se permite sobrescribir desde el alta manual."
    )
    session.rollback.assert_awaited_once()
    audit_service.record_event.assert_not_called()


@pytest.mark.asyncio
async def test_create_ruc_from_dashboard_rolls_back_on_generic_db_error() -> None:
    service, _store, session, audit_service = _build_in_memory_ruc_service()
    session.commit.side_effect = RuntimeError("db connection lost")

    payload = RucCreateDTO(
        ruc="20100047218",
        business_name="EMPRESA FALLO DB S.A.C.",
        taxpayer_type="S.A.C.",
        status="ACTIVO",
        condition="HABIDO",
    )
    with pytest.raises(RuntimeError, match="db connection lost"):
        await service.create_ruc_from_dashboard(payload)

    session.rollback.assert_awaited_once()
    audit_service.record_event.assert_not_called()
