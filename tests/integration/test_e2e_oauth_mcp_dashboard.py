import json
import secrets
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import text

from app.core.security import compute_pkce_s256_challenge, verify_bearer_token
from app.db.seed import run_seed
from app.db.session import get_session_factory
from tests.integration.conftest import extract_csrf_token, open_live_ctx

SAMPLE_RUC = "20601820111"
INVALID_MOD11_RUC = "20601820112"
TEMP_RUC_CREATE = "20100047218"
TEMP_RUC_UPDATE_DELETE = "20555123451"
NON_EXISTENT_VALID_RUC = "10444555667"


def _extract_mcp_tool_payload(rpc_body: dict) -> dict:
    """Extract structured JSON payload from MCP tools/call JSON-RPC response."""
    result = rpc_body["result"]
    if "structuredContent" in result and result["structuredContent"] is not None:
        return result["structuredContent"]
    content_items = result.get("content", [])
    assert content_items, f"Unexpected empty MCP content: {rpc_body}"
    return json.loads(content_items[0]["text"])


# === 1. Schema, Seed Idempotency & Healthcheck ===


@pytest.mark.asyncio
async def test_schema_migrations_seed_idempotency_and_health() -> None:
    async with open_live_ctx() as live_ctx:
        session_factory = get_session_factory()
        async with session_factory() as session:
            tables = set(
                (
                    await session.scalars(
                        text(
                            "SELECT tablename FROM pg_tables "
                            "WHERE schemaname = 'public'"
                        )
                    )
                ).all()
            )
            expected_tables = {
                "alembic_version",
                "users",
                "oauth_clients",
                "oauth_auth_codes",
                "rucs",
                "audit_logs",
            }
            assert expected_tables.issubset(tables)

            version = await session.scalar(text("SELECT version_num FROM alembic_version"))
            assert version == "0001_initial_schema"

        # Run seed twice consecutively to verify idempotency against real PostgreSQL.
        await run_seed()
        await run_seed()

        async with session_factory() as session:
            user_rows = (
                await session.execute(
                    text("SELECT username, role, password_hash, is_active FROM users ORDER BY username")
                )
            ).all()
            by_user = {row.username: row for row in user_rows}
            assert {"viewer", "operator", "admin"}.issubset(by_user.keys())
            for role in ("viewer", "operator", "admin"):
                assert by_user[role].role == role
                assert by_user[role].is_active is True
                assert by_user[role].password_hash.startswith("$argon2")

            sample_count = await session.scalar(
                text("SELECT COUNT(*) FROM rucs WHERE ruc = :ruc"),
                {"ruc": SAMPLE_RUC},
            )
            assert sample_count == 1

        r_health = await live_ctx.client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json() == {"status": "ok", "database": "connected"}


# === 2. Full OAuth 2.1 Flow (Discovery + DCR + PKCE S256 + Replay Protection) ===


@pytest.mark.asyncio
async def test_oauth21_discovery_dcr_pkce_all_roles_and_replay_protection() -> None:
    async with open_live_ctx() as live_ctx:
        base_url = live_ctx.settings.base_url

        # A. Well-known discovery endpoints
        for prm_path in (
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-protected-resource/mcp",
        ):
            r_prm = await live_ctx.client.get(prm_path)
            assert r_prm.status_code == 200
            assert r_prm.json() == {
                "resource": f"{base_url}/mcp",
                "authorization_servers": [base_url],
                "scopes_supported": ["viewer", "operator", "admin"],
                "bearer_methods_supported": ["header"],
            }

        r_asm = await live_ctx.client.get("/.well-known/oauth-authorization-server")
        assert r_asm.status_code == 200
        assert r_asm.json() == {
            "issuer": base_url,
            "authorization_endpoint": f"{base_url}/oauth/authorize",
            "token_endpoint": f"{base_url}/oauth/token",
            "registration_endpoint": f"{base_url}/oauth/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "scopes_supported": ["viewer", "operator", "admin"],
        }

        # B. DCR rejects unsafe redirect_uris (anti-Open Redirect)
        unsafe_uris = [
            "javascript:alert(1)",
            "http://evil.example.com/callback",
            "http://localhost.evil.com/callback",
            "https://chatgpt.com/callback#fragment",
        ]
        for bad_uri in unsafe_uris:
            r_bad_dcr = await live_ctx.client.post(
                "/oauth/register",
                json={
                    "client_name": "Malicious Client",
                    "redirect_uris": [bad_uri],
                    "grant_types": ["authorization_code"],
                    "response_types": ["code"],
                    "token_endpoint_auth_method": "none",
                },
            )
            assert r_bad_dcr.status_code == 400, f"Unsafe URI was not rejected with 400: {bad_uri}"
            assert r_bad_dcr.json()["error"] == "invalid_redirect_uri"

        # Valid DCR persists client in PostgreSQL
        redirect_uri = "http://localhost:6274/oauth/callback"
        dcr_data = await live_ctx.register_client(
            client_name="MCP Inspector QA",
            redirect_uri=redirect_uri,
        )
        client_id = dcr_data["client_id"]
        assert client_id.startswith("mcp_cli_")
        assert dcr_data["token_endpoint_auth_method"] == "none"

        # Reject unregistered redirect_uri on /oauth/authorize without redirecting
        verifier_check = secrets.token_urlsafe(48)
        challenge_check = compute_pkce_s256_challenge(verifier_check)
        r_unreg = await live_ctx.client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": "https://unregistered.example.com/cb",
                "code_challenge": challenge_check,
                "code_challenge_method": "S256",
            },
            follow_redirects=False,
        )
        assert r_unreg.status_code == 400
        assert r_unreg.json()["error"] == "invalid_redirect_uri"

        # Verify login HTML renders safely and rejects bad password with 401
        live_ctx.client.cookies.clear()
        r_login_page = await live_ctx.client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge_check,
                "code_challenge_method": "S256",
                "state": "qa-login-check",
            },
        )
        assert r_login_page.status_code == 200
        assert "MCP Inspector QA" in r_login_page.text
        for role in ("viewer", "operator", "admin"):
            assert live_ctx.password_for_role(role) not in r_login_page.text
        csrf_tok = extract_csrf_token(r_login_page.text)

        r_bad_creds = await live_ctx.client.post(
            "/oauth/authorize",
            data={
                "username": "viewer",
                "password": "definitely-wrong-password",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge_check,
                "code_challenge_method": "S256",
                "state": "qa-login-check",
                "csrf_token": csrf_tok,
            },
            follow_redirects=False,
        )
        assert r_bad_creds.status_code == 401
        assert "Credenciales inválidas" in r_bad_creds.text

        # Reject wrong PKCE code_verifier
        csrf_tok_2 = extract_csrf_token(r_bad_creds.text)
        r_ok_auth = await live_ctx.client.post(
            "/oauth/authorize",
            data={
                "username": "viewer",
                "password": live_ctx.password_for_role("viewer"),
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge_check,
                "code_challenge_method": "S256",
                "state": "qa-pkce-check",
                "csrf_token": csrf_tok_2,
            },
            follow_redirects=False,
        )
        assert r_ok_auth.status_code == 302
        code_pkce = parse_qs(urlsplit(r_ok_auth.headers["location"]).query)["code"][0]

        r_wrong_verifier = await live_ctx.client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": code_pkce,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "code_verifier": secrets.token_urlsafe(48),
            },
        )
        assert r_wrong_verifier.status_code == 400
        assert r_wrong_verifier.json()["error"] == "invalid_grant"

        # Valid exchange succeeds for all 3 roles and replay is rejected
        for role in ("viewer", "operator", "admin"):
            token_data, auth_code, verifier = await live_ctx.issue_oauth_token(
                role=role,
                client_id=client_id,
                redirect_uri=redirect_uri,
            )
            assert token_data["token_type"] == "Bearer"
            assert token_data["expires_in"] == 14400
            assert token_data["scope"] == role

            user = verify_bearer_token(token_data["access_token"], settings=live_ctx.settings)
            assert user.username == role
            assert user.role == role
            assert user.scope == role

            # Replay attack must be rejected with 400 invalid_grant
            r_replay = await live_ctx.client.post(
                "/oauth/token",
                data={
                    "grant_type": "authorization_code",
                    "code": auth_code,
                    "redirect_uri": redirect_uri,
                    "client_id": client_id,
                    "code_verifier": verifier,
                },
            )
            assert r_replay.status_code == 400
            assert r_replay.json()["error"] == "invalid_grant"


# === 3. Unauthenticated / Invalid Token Access to /mcp ===


@pytest.mark.asyncio
async def test_mcp_rejects_missing_or_invalid_bearer_with_401_and_rfc9728_header() -> None:
    async with open_live_ctx() as live_ctx:
        expected_www_auth = (
            f'Bearer resource_metadata="{live_ctx.settings.base_url}'
            '/.well-known/oauth-protected-resource"'
        )

        r_no_token = await live_ctx.mcp_request(token=None, method="tools/list")
        assert r_no_token.status_code == 401
        assert r_no_token.headers.get("www-authenticate") == expected_www_auth

        r_bad_token = await live_ctx.mcp_request(
            token="not-a-valid-jwt-token",
            method="tools/list",
        )
        assert r_bad_token.status_code == 401
        assert r_bad_token.headers.get("www-authenticate") == expected_www_auth


# === 4. RBAC Double Layer, Read Tools, Mod-11 Rejection & Duplicate Protection ===


@pytest.mark.asyncio
async def test_mcp_rbac_double_layer_and_duplicate_or_invalid_ruc_blocking() -> None:
    async with open_live_ctx() as live_ctx:
        redirect_uri = "http://localhost:6274/oauth/callback"
        dcr = await live_ctx.register_client(
            client_name="QA RBAC Suite",
            redirect_uri=redirect_uri,
        )
        client_id = dcr["client_id"]

        viewer_tok = (
            await live_ctx.issue_oauth_token(role="viewer", client_id=client_id, redirect_uri=redirect_uri)
        )[0]["access_token"]
        operator_tok = (
            await live_ctx.issue_oauth_token(role="operator", client_id=client_id, redirect_uri=redirect_uri)
        )[0]["access_token"]
        admin_tok = (
            await live_ctx.issue_oauth_token(role="admin", client_id=client_id, redirect_uri=redirect_uri)
        )[0]["access_token"]

        # Layer 1: tools/list per role
        r_v_list = await live_ctx.mcp_request(token=viewer_tok, method="tools/list", request_id=1)
        assert r_v_list.status_code == 200
        assert sorted(t["name"] for t in r_v_list.json()["result"]["tools"]) == [
            "get_ruc",
            "search_rucs",
        ]

        r_o_list = await live_ctx.mcp_request(token=operator_tok, method="tools/list", request_id=2)
        assert r_o_list.status_code == 200
        assert sorted(t["name"] for t in r_o_list.json()["result"]["tools"]) == [
            "create_ruc",
            "get_ruc",
            "search_rucs",
            "update_ruc",
        ]

        r_a_list = await live_ctx.mcp_request(token=admin_tok, method="tools/list", request_id=3)
        assert r_a_list.status_code == 200
        assert sorted(t["name"] for t in r_a_list.json()["result"]["tools"]) == [
            "create_ruc",
            "delete_ruc",
            "get_ruc",
            "search_rucs",
            "update_ruc",
        ]

        # Layer 2: viewer reads succeed
        r_v_get = await live_ctx.mcp_request(
            token=viewer_tok,
            method="tools/call",
            params={"name": "get_ruc", "arguments": {"ruc": SAMPLE_RUC}},
            request_id=4,
        )
        assert r_v_get.status_code == 200
        assert _extract_mcp_tool_payload(r_v_get.json())["business_name"] == (
            "SERVICIOS GENERALES SIHUES E.I.R.L."
        )

        r_v_search = await live_ctx.mcp_request(
            token=viewer_tok,
            method="tools/call",
            params={"name": "search_rucs", "arguments": {"query": "SIHUES", "limit": 10}},
            request_id=5,
        )
        assert r_v_search.status_code == 200
        search_payload = _extract_mcp_tool_payload(r_v_search.json())
        assert search_payload["total"] >= 1
        assert any(item["ruc"] == SAMPLE_RUC for item in search_payload["items"])

        # Layer 2: viewer blocked on create_ruc and delete_ruc
        r_v_create = await live_ctx.mcp_request(
            token=viewer_tok,
            method="tools/call",
            params={
                "name": "create_ruc",
                "arguments": {
                    "ruc": TEMP_RUC_CREATE,
                    "business_name": "NO PERMITIDO VIEWER S.A.C.",
                    "taxpayer_type": "S.A.C.",
                    "status": "ACTIVO",
                    "condition": "HABIDO",
                },
            },
            request_id=6,
        )
        assert r_v_create.status_code == 200
        assert r_v_create.json()["result"]["isError"] is True
        assert _extract_mcp_tool_payload(r_v_create.json())["status"] == "FORBIDDEN"

        r_v_delete = await live_ctx.mcp_request(
            token=viewer_tok,
            method="tools/call",
            params={
                "name": "delete_ruc",
                "arguments": {"ruc": SAMPLE_RUC, "reason": "Intento forzado por viewer"},
            },
            request_id=7,
        )
        assert r_v_delete.status_code == 200
        assert r_v_delete.json()["result"]["isError"] is True
        assert _extract_mcp_tool_payload(r_v_delete.json())["status"] == "FORBIDDEN"

        # Layer 2: operator blocked on delete_ruc
        r_o_delete = await live_ctx.mcp_request(
            token=operator_tok,
            method="tools/call",
            params={
                "name": "delete_ruc",
                "arguments": {"ruc": SAMPLE_RUC, "reason": "Intento forzado por operator"},
            },
            request_id=8,
        )
        assert r_o_delete.status_code == 200
        assert r_o_delete.json()["result"]["isError"] is True
        assert _extract_mcp_tool_payload(r_o_delete.json())["status"] == "FORBIDDEN"

        # Mod-11 rejection on create_ruc
        r_bad_ruc = await live_ctx.mcp_request(
            token=operator_tok,
            method="tools/call",
            params={
                "name": "create_ruc",
                "arguments": {
                    "ruc": INVALID_MOD11_RUC,
                    "business_name": "RUC INVALIDO S.A.C.",
                    "taxpayer_type": "S.A.C.",
                    "status": "ACTIVO",
                    "condition": "HABIDO",
                },
            },
            request_id=9,
        )
        assert r_bad_ruc.status_code == 200
        bad_payload = _extract_mcp_tool_payload(r_bad_ruc.json())
        assert bad_payload["status"] == "VALIDATION_ERROR"
        assert "módulo 11" in bad_payload["message"].lower()

        # Duplicate anti-overwrite protection on create_ruc
        r_dup = await live_ctx.mcp_request(
            token=operator_tok,
            method="tools/call",
            params={
                "name": "create_ruc",
                "arguments": {
                    "ruc": SAMPLE_RUC,
                    "business_name": "INTENTO SOBRESCRITURA S.A.C.",
                    "taxpayer_type": "S.A.C.",
                    "status": "BAJA DEFINITIVA",
                    "condition": "NO HABIDO",
                },
            },
            request_id=10,
        )
        assert r_dup.status_code == 200
        dup_payload = _extract_mcp_tool_payload(r_dup.json())
        assert dup_payload["status"] == "CONFLICT_EXISTS"
        assert dup_payload["existing_record"]["ruc"] == SAMPLE_RUC
        assert dup_payload["existing_record"]["business_name"] == (
            "SERVICIOS GENERALES SIHUES E.I.R.L."
        )

        # Verify audit_logs via Dashboard API reflects all events
        r_audit = await live_ctx.client.get("/api/v1/audit-logs", params={"limit": 100})
        assert r_audit.status_code == 200
        new_logs = [
            item for item in r_audit.json()["items"] if item["id"] > live_ctx.baseline_audit_id
        ]
        assert any(
            x["role"] == "viewer" and x["tool_name"] == "create_ruc" and x["decision"] == "DENIED"
            for x in new_logs
        )
        assert any(
            x["role"] == "viewer" and x["tool_name"] == "delete_ruc" and x["decision"] == "DENIED"
            for x in new_logs
        )
        assert any(
            x["role"] == "operator" and x["tool_name"] == "delete_ruc" and x["decision"] == "DENIED"
            for x in new_logs
        )
        assert any(
            x["role"] == "operator"
            and x["tool_name"] == "create_ruc"
            and x["target_ruc"] == SAMPLE_RUC
            and x["decision"] == "DENIED"
            and "Duplicado" in (x["detail"] or "")
            for x in new_logs
        )


# === 5. MCP create_ruc Against Real PostgreSQL ===


@pytest.mark.asyncio
async def test_mcp_create_ruc_succeeds_and_returns_detail_dto() -> None:
    async with open_live_ctx() as live_ctx:
        redirect_uri = "http://localhost:6274/oauth/callback"
        dcr = await live_ctx.register_client(
            client_name="QA Create RUC Client",
            redirect_uri=redirect_uri,
        )
        operator_tok = (
            await live_ctx.issue_oauth_token(
                role="operator",
                client_id=dcr["client_id"],
                redirect_uri=redirect_uri,
            )
        )[0]["access_token"]

        live_ctx.created_rucs.append(TEMP_RUC_CREATE)
        r_create = await live_ctx.mcp_request(
            token=operator_tok,
            method="tools/call",
            params={
                "name": "create_ruc",
                "arguments": {
                    "ruc": TEMP_RUC_CREATE,
                    "business_name": "EMPRESA PRUEBA QA S.A.C.",
                    "taxpayer_type": "S.A.C.",
                    "status": "ACTIVO",
                    "condition": "HABIDO",
                    "department": "Lima",
                    "source_notes": "Alta de integración QA",
                    "extra_data": {"origen": "qa-inicial", "nivel": 1},
                },
            },
            request_id=20,
        )
        assert r_create.status_code == 200
        rpc_body = r_create.json()
        assert rpc_body["result"].get("isError") is not True, (
            f"create_ruc returned MCP tool error: {rpc_body}"
        )
        payload = _extract_mcp_tool_payload(rpc_body)
        assert payload["ruc"] == TEMP_RUC_CREATE
        assert payload["created_by_username"] == "operator"
        assert payload["updated_by_username"] == "operator"
        assert payload["extra_data"] == {"origen": "qa-inicial", "nivel": 1}


# === 6. MCP update_ruc (JSONB Merge + Attribution), Admin delete_ruc & Dashboard API ===


@pytest.mark.asyncio
async def test_mcp_update_ruc_merge_attribution_admin_delete_and_dashboard_views() -> None:
    async with open_live_ctx() as live_ctx:
        redirect_uri = "http://localhost:6274/oauth/callback"
        dcr = await live_ctx.register_client(
            client_name="QA Update/Delete Client",
            redirect_uri=redirect_uri,
        )
        client_id = dcr["client_id"]
        operator_tok = (
            await live_ctx.issue_oauth_token(
                role="operator", client_id=client_id, redirect_uri=redirect_uri
            )
        )[0]["access_token"]
        admin_tok = (
            await live_ctx.issue_oauth_token(
                role="admin", client_id=client_id, redirect_uri=redirect_uri
            )
        )[0]["access_token"]

        # Seed a synthetic test RUC owned by admin directly so update/delete can be tested independently.
        live_ctx.created_rucs.append(TEMP_RUC_UPDATE_DELETE)
        session_factory = get_session_factory()
        async with session_factory() as session:
            admin_id = await session.scalar(text("SELECT id FROM users WHERE username = 'admin'"))
            await session.execute(
                text(
                    "INSERT INTO rucs (ruc, business_name, taxpayer_type, status, condition, "
                    "department, source_notes, extra_data, created_by, updated_by) "
                    "VALUES (:ruc, :bn, :tt, :st, :cond, :dept, :notes, CAST(:extra AS jsonb), :uid, :uid)"
                ),
                {
                    "ruc": TEMP_RUC_UPDATE_DELETE,
                    "bn": "EMPRESA UPDATE QA S.A.C.",
                    "tt": "S.A.C.",
                    "st": "ACTIVO",
                    "cond": "HABIDO",
                    "dept": "Lima",
                    "notes": "Pre-insertado para test QA",
                    "extra": json.dumps({"origen": "qa-inicial", "nivel": 1}),
                    "uid": admin_id,
                },
            )
            await session.commit()

        # Operator updates partial fields and merges extra_data JSONB
        r_update = await live_ctx.mcp_request(
            token=operator_tok,
            method="tools/call",
            params={
                "name": "update_ruc",
                "arguments": {
                    "ruc": TEMP_RUC_UPDATE_DELETE,
                    "trade_name": "QA UPDATE PERU",
                    "department": "Arequipa",
                    "extra_data": {"verificado": True, "nivel": 2},
                },
            },
            request_id=30,
        )
        assert r_update.status_code == 200
        assert r_update.json()["result"].get("isError") is not True
        updated_dto = _extract_mcp_tool_payload(r_update.json())
        assert updated_dto["business_name"] == "EMPRESA UPDATE QA S.A.C."
        assert updated_dto["trade_name"] == "QA UPDATE PERU"
        assert updated_dto["department"] == "Arequipa"
        assert updated_dto["extra_data"] == {
            "origen": "qa-inicial",
            "nivel": 2,
            "verificado": True,
        }

        # Verify Dashboard SSR, static assets, and read-only JSON endpoints
        r_dash = await live_ctx.client.get("/")
        assert r_dash.status_code == 200
        assert "text/html" in r_dash.headers["content-type"]
        assert "Directorio RUC" in r_dash.text
        assert "Auditoría MCP" in r_dash.text
        assert "/static/js/dashboard.js" in r_dash.text
        assert 'data-use-mocks="false"' in r_dash.text

        for static_path in (
            "/static/css/tokens.css",
            "/static/css/app.css",
            "/static/js/api.js",
            "/static/js/dashboard.js",
            "/static/js/modal.js",
        ):
            r_asset = await live_ctx.client.get(static_path)
            assert r_asset.status_code == 200

        r_api_list = await live_ctx.client.get("/api/v1/rucs")
        assert r_api_list.status_code == 200
        list_json = r_api_list.json()
        assert {SAMPLE_RUC, TEMP_RUC_UPDATE_DELETE}.issubset(
            {item["ruc"] for item in list_json["items"]}
        )

        r_api_sample = await live_ctx.client.get(f"/api/v1/rucs/{SAMPLE_RUC}")
        assert r_api_sample.status_code == 200
        assert r_api_sample.json()["business_name"] == "SERVICIOS GENERALES SIHUES E.I.R.L."

        r_api_updated = await live_ctx.client.get(f"/api/v1/rucs/{TEMP_RUC_UPDATE_DELETE}")
        assert r_api_updated.status_code == 200
        persisted = r_api_updated.json()
        assert persisted["created_by_username"] == "admin"
        assert persisted["updated_by_username"] == "operator"
        assert persisted["extra_data"] == {
            "origen": "qa-inicial",
            "nivel": 2,
            "verificado": True,
        }

        r_api_404 = await live_ctx.client.get(f"/api/v1/rucs/{NON_EXISTENT_VALID_RUC}")
        assert r_api_404.status_code == 404
        assert r_api_404.json() == {"error": "not_found", "message": "RUC no encontrado"}

        # Admin delete_ruc rejects short reason, then succeeds with valid reason
        r_del_short = await live_ctx.mcp_request(
            token=admin_tok,
            method="tools/call",
            params={
                "name": "delete_ruc",
                "arguments": {"ruc": TEMP_RUC_UPDATE_DELETE, "reason": "abc"},
            },
            request_id=31,
        )
        assert r_del_short.status_code == 200
        assert _extract_mcp_tool_payload(r_del_short.json())["status"] == "VALIDATION_ERROR"

        reason = "Eliminación controlada de prueba QA"
        r_del_ok = await live_ctx.mcp_request(
            token=admin_tok,
            method="tools/call",
            params={
                "name": "delete_ruc",
                "arguments": {"ruc": TEMP_RUC_UPDATE_DELETE, "reason": reason},
            },
            request_id=32,
        )
        assert r_del_ok.status_code == 200
        assert _extract_mcp_tool_payload(r_del_ok.json()) == {
            "status": "DELETED",
            "ruc": TEMP_RUC_UPDATE_DELETE,
        }

        # Verify audit_logs reflects update and delete with exact reason
        r_audit = await live_ctx.client.get("/api/v1/audit-logs", params={"limit": 100})
        assert r_audit.status_code == 200
        new_logs = [
            item for item in r_audit.json()["items"] if item["id"] > live_ctx.baseline_audit_id
        ]
        assert any(
            x["role"] == "admin"
            and x["tool_name"] == "delete_ruc"
            and x["target_ruc"] == TEMP_RUC_UPDATE_DELETE
            and x["decision"] == "ALLOWED"
            and x["detail"] == reason
            for x in new_logs
        )

        # Adversarial attribution check: MCP update_ruc response must report the actual updater
        assert updated_dto["updated_by_username"] == "operator", (
            f"Stale updated_by_username returned by update_ruc: "
            f"expected 'operator', got {updated_dto['updated_by_username']!r}"
        )
