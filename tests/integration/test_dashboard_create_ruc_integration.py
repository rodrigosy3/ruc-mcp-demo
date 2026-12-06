from pathlib import Path
import re

import pytest
from sqlalchemy import text

from app.db.session import get_session_factory
from tests.integration.conftest import open_live_ctx

SAMPLE_RUC = "20601820111"
INVALID_MOD11_RUC = "20601820112"
INVALID_PREFIX_RUC = "30601820111"
VALID_MANUAL_RUC = "20100047218"
VALID_XSS_RUC = "10444555667"

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


async def _audit_logs_snapshot() -> tuple[int, int]:
    """Return (row_count, max_id) from audit_logs in PostgreSQL."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        row = (
            await session.execute(
                text("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM audit_logs")
            )
        ).one()
        return int(row[0] or 0), int(row[1] or 0)


# === 1, 2, 3 & 4. POST /api/v1/rucs (201, 422, 409) + ADR-004 Audit Invariant ===


@pytest.mark.asyncio
async def test_dashboard_manual_create_ruc_201_422_409_and_audit_invariant() -> None:
    async with open_live_ctx() as live_ctx:
        # Baseline KPIs and audit_logs snapshot before manual dashboard operations
        r_before_list = await live_ctx.client.get("/api/v1/rucs")
        assert r_before_list.status_code == 200
        before_stats = r_before_list.json()["stats"]
        audit_count_before, audit_max_id_before = await _audit_logs_snapshot()

        # --- Case 1: 422 Validation Error on invalid Mod-11 RUC (must not insert or audit) ---
        r_invalid_mod11 = await live_ctx.client.post(
            "/api/v1/rucs",
            json={
                "ruc": INVALID_MOD11_RUC,
                "business_name": "EMPRESA RUC INVALIDO S.A.C.",
                "taxpayer_type": "S.A.C.",
                "status": "ACTIVO",
                "condition": "HABIDO",
            },
        )
        assert r_invalid_mod11.status_code == 422
        body_422 = r_invalid_mod11.json()
        assert body_422["error"] == "validation_error"
        assert isinstance(body_422["details"], list) and len(body_422["details"]) >= 1

        # Also verify invalid prefix returns clean 422 JSON (no 500 serialization failure)
        r_invalid_prefix = await live_ctx.client.post(
            "/api/v1/rucs",
            json={
                "ruc": INVALID_PREFIX_RUC,
                "business_name": "PREFIJO INVALIDO S.A.C.",
                "taxpayer_type": "S.A.C.",
                "status": "ACTIVO",
                "condition": "HABIDO",
            },
        )
        assert r_invalid_prefix.status_code == 422

        session_factory = get_session_factory()
        async with session_factory() as session:
            count_invalid = await session.scalar(
                text("SELECT COUNT(*) FROM rucs WHERE ruc IN (:r1, :r2)"),
                {"r1": INVALID_MOD11_RUC, "r2": INVALID_PREFIX_RUC},
            )
            assert count_invalid == 0

        # --- Case 2: 409 Conflict on existing RUC 20601820111 (no overwrite, no audit) ---
        r_conflict = await live_ctx.client.post(
            "/api/v1/rucs",
            json={
                "ruc": SAMPLE_RUC,
                "business_name": "INTENTO DE SOBRESCRITURA MANUAL S.A.C.",
                "taxpayer_type": "S.A.C.",
                "status": "BAJA DEFINITIVA",
                "condition": "NO HABIDO",
            },
        )
        assert r_conflict.status_code == 409
        body_409 = r_conflict.json()
        assert body_409["error"] == "conflict"
        existing_record = body_409["details"]["existing_record"]
        assert existing_record["ruc"] == SAMPLE_RUC
        assert existing_record["business_name"] == "SERVICIOS GENERALES SIHUES E.I.R.L."
        assert existing_record["status"] == "ACTIVO"

        # Verify original row in PostgreSQL was not modified
        r_sample_after = await live_ctx.client.get(f"/api/v1/rucs/{SAMPLE_RUC}")
        assert r_sample_after.status_code == 200
        assert r_sample_after.json()["business_name"] == "SERVICIOS GENERALES SIHUES E.I.R.L."
        assert r_sample_after.json()["status"] == "ACTIVO"

        # --- Case 3: 201 Created with all 14 fields including JSONB extra_data ---
        live_ctx.created_rucs.append(VALID_MANUAL_RUC)
        full_payload = {
            "ruc": VALID_MANUAL_RUC,
            "business_name": "COMERCIAL ANDINA DE PRUEBAS S.A.C.",
            "trade_name": "ANDINA TECH",
            "taxpayer_type": "SOCIEDAD ANONIMA CERRADA",
            "status": "ACTIVO",
            "condition": "HABIDO",
            "start_date": "2020-05-15",
            "fiscal_address": "AV. JAVIER PRADO ESTE NRO. 420",
            "department": "Lima",
            "province": "Lima",
            "district": "San Isidro",
            "economic_activity": "CIIU 6201 - Programación informática",
            "source_notes": "Alta manual verificada en integración",
            "extra_data": {
                "billing_system": "ELECTRONICO_SEE",
                "regimen": "GENERAL",
                "tags": ["b2b", "demo"],
            },
        }
        r_created = await live_ctx.client.post("/api/v1/rucs", json=full_payload)
        assert r_created.status_code == 201, f"Unexpected status: {r_created.status_code} {r_created.text}"
        created_dto = r_created.json()

        assert created_dto["ruc"] == VALID_MANUAL_RUC
        assert created_dto["business_name"] == full_payload["business_name"]
        assert created_dto["trade_name"] == full_payload["trade_name"]
        assert created_dto["taxpayer_type"] == full_payload["taxpayer_type"]
        assert created_dto["status"] == "ACTIVO"
        assert created_dto["condition"] == "HABIDO"
        assert created_dto["start_date"] == "2020-05-15"
        assert created_dto["fiscal_address"] == full_payload["fiscal_address"]
        assert created_dto["department"] == "Lima"
        assert created_dto["province"] == "Lima"
        assert created_dto["district"] == "San Isidro"
        assert created_dto["economic_activity"] == full_payload["economic_activity"]
        assert created_dto["source_notes"] == full_payload["source_notes"]
        assert created_dto["extra_data"] == full_payload["extra_data"]
        assert created_dto["created_by_username"] is None
        assert created_dto["updated_by_username"] is None

        # Confirm DB persistence, GET /api/v1/rucs/{ruc}, and updated KPI counters
        r_get_created = await live_ctx.client.get(f"/api/v1/rucs/{VALID_MANUAL_RUC}")
        assert r_get_created.status_code == 200
        detail_dto = r_get_created.json()
        assert detail_dto["ruc"] == VALID_MANUAL_RUC
        assert detail_dto["extra_data"] == full_payload["extra_data"]
        assert detail_dto["created_by_username"] is None
        assert detail_dto["updated_by_username"] is None

        r_after_list = await live_ctx.client.get("/api/v1/rucs")
        assert r_after_list.status_code == 200
        after_data = r_after_list.json()
        assert after_data["stats"]["total_rucs"] == before_stats["total_rucs"] + 1
        assert after_data["stats"]["active_rucs"] == before_stats["active_rucs"] + 1
        assert any(item["ruc"] == VALID_MANUAL_RUC for item in after_data["items"])

        # --- Case 4: ADR-004 Audit Invariant: zero new rows in audit_logs ---
        audit_count_after, audit_max_id_after = await _audit_logs_snapshot()
        assert audit_count_after == audit_count_before
        assert audit_max_id_after == audit_max_id_before


# === 5. SSR Dashboard HTML Modal Presence & XSS Safety ===


@pytest.mark.asyncio
async def test_dashboard_ssr_create_modal_markup_and_xss_safety() -> None:
    xss_business = '<script>alert(1)</script> RAZON SOCIAL'
    xss_notes = '<script>alert(1)</script><img src=x onerror=alert(1)>'

    async with open_live_ctx() as live_ctx:
        # Verify GET / renders trigger button and all 14 inputs from ruc_create_modal.html
        r_home = await live_ctx.client.get("/")
        assert r_home.status_code == 200
        assert "text/html" in r_home.headers["content-type"]

        html = r_home.text
        expected_ids = [
            "open-create-ruc-btn",
            "ruc-create-modal-backdrop",
            "ruc-create-modal-dialog",
            "ruc-create-form",
            "create-ruc",
            "create-business-name",
            "create-taxpayer-type",
            "create-status",
            "create-condition",
            "create-trade-name",
            "create-start-date",
            "create-fiscal-address",
            "create-department",
            "create-province",
            "create-district",
            "create-economic-activity",
            "create-source-notes",
            "create-extra-data",
            "ruc-create-payload-preview",
            "ruc-create-submit-btn",
        ]
        for element_id in expected_ids:
            assert f'id="{element_id}"' in html, f"Missing element id in GET /: {element_id}"

        # Register RUC with XSS payload via POST /api/v1/rucs
        live_ctx.created_rucs.append(VALID_XSS_RUC)
        r_xss = await live_ctx.client.post(
            "/api/v1/rucs",
            json={
                "ruc": VALID_XSS_RUC,
                "business_name": xss_business,
                "taxpayer_type": "PERSONA NATURAL CON NEGOCIO",
                "status": "ACTIVO",
                "condition": "HABIDO",
                "source_notes": xss_notes,
                "extra_data": {"xss_probe": "<script>alert(1)</script>"},
            },
        )
        assert r_xss.status_code == 201
        assert "application/json" in r_xss.headers["content-type"]
        assert r_xss.json()["business_name"] == xss_business
        assert r_xss.json()["source_notes"] == xss_notes

        # GET /api/v1/rucs and GET /api/v1/rucs/{ruc} must serve strict JSON
        r_list = await live_ctx.client.get("/api/v1/rucs", params={"q": VALID_XSS_RUC})
        assert r_list.status_code == 200
        assert "application/json" in r_list.headers["content-type"]
        assert r_list.json()["items"][0]["business_name"] == xss_business

        r_detail = await live_ctx.client.get(f"/api/v1/rucs/{VALID_XSS_RUC}")
        assert r_detail.status_code == 200
        assert "application/json" in r_detail.headers["content-type"]
        assert r_detail.json()["source_notes"] == xss_notes

        # GET / stays unaffected by stored XSS strings
        r_home_after = await live_ctx.client.get("/")
        assert r_home_after.status_code == 200
        assert "<script>alert(1)</script>" not in r_home_after.text

    # Confirm static JS and modal templates do not introduce unsafe DOM/HTML sinks
    unsafe_js_re = re.compile(
        r"\.(innerHTML|outerHTML)\s*=|insertAdjacentHTML\s*\(|document\.write\s*\(|\beval\s*\(|new\s+Function\s*\("
    )
    for js_file in (_PROJECT_ROOT / "static" / "js").glob("*.js"):
        source = js_file.read_text(encoding="utf-8")
        assert not unsafe_js_re.search(source), f"Unsafe DOM sink in {js_file.name}"
