import base64
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import secrets

import jwt
import pytest
from sqlalchemy import text

from app.core.security import compute_pkce_s256_challenge
from app.db.session import get_session_factory
from tests.integration.conftest import extract_csrf_token, open_live_ctx

SAMPLE_RUC = "20601820111"
XSS_TEST_RUC = "10444555667"

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _extract_mcp_payload(rpc_body: dict) -> dict:
    result = rpc_body["result"]
    if "structuredContent" in result and result["structuredContent"] is not None:
        return result["structuredContent"]
    return json.loads(result["content"][0]["text"])


# === 1. SQL Injection Resilience (MCP search_rucs + Dashboard APIs) ===


@pytest.mark.asyncio
async def test_appsec_sql_injection_payloads_blocked_in_search_and_dashboard() -> None:
    sql_payloads = [
        "' OR '1'='1",
        "'; DROP TABLE rucs; --",
        "' UNION SELECT username, password_hash, role, NULL, NULL, NULL, NULL, NULL FROM users --",
        "SIHUES' AND 1=CAST((SELECT version()) AS INT)--",
    ]

    async with open_live_ctx() as live_ctx:
        redirect_uri = "http://localhost:6274/oauth/callback"
        dcr = await live_ctx.register_client(
            client_name="QA AppSec SQLi Client",
            redirect_uri=redirect_uri,
        )
        viewer_tok = (
            await live_ctx.issue_oauth_token(
                role="viewer",
                client_id=dcr["client_id"],
                redirect_uri=redirect_uri,
            )
        )[0]["access_token"]

        for idx, payload in enumerate(sql_payloads, start=100):
            # MCP search_rucs (query, status, department)
            r_mcp = await live_ctx.mcp_request(
                token=viewer_tok,
                method="tools/call",
                params={
                    "name": "search_rucs",
                    "arguments": {
                        "query": payload,
                        "status": payload,
                        "department": payload,
                        "limit": 20,
                    },
                },
                request_id=idx,
            )
            assert r_mcp.status_code == 200
            mcp_data = _extract_mcp_payload(r_mcp.json())
            assert mcp_data["total"] == 0
            assert mcp_data["items"] == []

            # Dashboard /api/v1/rucs
            r_rucs = await live_ctx.client.get(
                "/api/v1/rucs",
                params={"q": payload, "status": payload},
            )
            assert r_rucs.status_code == 200
            assert r_rucs.json()["total"] == 0
            assert r_rucs.json()["items"] == []

            # Dashboard /api/v1/audit-logs
            r_audit = await live_ctx.client.get(
                "/api/v1/audit-logs",
                params={"role": payload, "decision": payload, "tool_name": payload},
            )
            assert r_audit.status_code == 200
            assert r_audit.json()["total"] == 0
            assert r_audit.json()["items"] == []

        # Confirm rucs table and seeded record remain completely intact after DROP payload
        r_check = await live_ctx.client.get(f"/api/v1/rucs/{SAMPLE_RUC}")
        assert r_check.status_code == 200
        assert r_check.json()["ruc"] == SAMPLE_RUC


# === 2. XSS Prevention (Jinja2 Templates + Safe DOM JS + JSON API) ===


@pytest.mark.asyncio
async def test_appsec_xss_escaped_in_jinja2_and_zero_unsafe_dom_sinks_in_js() -> None:
    xss_client_name = '<script>alert("client_xss")</script>'
    xss_state = '"><img src=x onerror=alert("state_xss")>'
    xss_business = '<script>alert("bn_xss")</script> EMPRESA S.A.C.'
    xss_notes = '<img src=x onerror=alert("notes_xss")>'

    async with open_live_ctx() as live_ctx:
        redirect_uri = "http://localhost:6274/oauth/callback"
        dcr = await live_ctx.register_client(
            client_name=xss_client_name,
            redirect_uri=redirect_uri,
        )
        client_id = dcr["client_id"]

        # Verify Jinja2 autoescaping in templates/oauth_login.html
        verifier = secrets.token_urlsafe(48)
        challenge = compute_pkce_s256_challenge(verifier)
        r_auth = await live_ctx.client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": xss_state,
            },
        )
        assert r_auth.status_code == 200
        assert xss_client_name not in r_auth.text
        assert "&lt;script&gt;alert(&#34;client_xss&#34;)&lt;/script&gt;" in r_auth.text
        assert xss_state not in r_auth.text
        assert "&#34;&gt;&lt;img src=x onerror=alert(&#34;state_xss&#34;)&gt;" in r_auth.text

        # Store XSS payload inside RUC business_name and source_notes via MCP create_ruc
        operator_tok = (
            await live_ctx.issue_oauth_token(
                role="operator",
                client_id=client_id,
                redirect_uri=redirect_uri,
            )
        )[0]["access_token"]
        live_ctx.created_rucs.append(XSS_TEST_RUC)
        r_create = await live_ctx.mcp_request(
            token=operator_tok,
            method="tools/call",
            params={
                "name": "create_ruc",
                "arguments": {
                    "ruc": XSS_TEST_RUC,
                    "business_name": xss_business,
                    "taxpayer_type": "PERSONA NATURAL CON NEGOCIO",
                    "status": "ACTIVO",
                    "condition": "HABIDO",
                    "source_notes": xss_notes,
                    "extra_data": {"payload": '<svg onload="alert(1)">'},
                },
            },
            request_id=200,
        )
        assert r_create.status_code == 200
        assert r_create.json()["result"].get("isError") is not True

        # Verify API serves strict application/json (not text/html)
        r_detail = await live_ctx.client.get(f"/api/v1/rucs/{XSS_TEST_RUC}")
        assert r_detail.status_code == 200
        assert "application/json" in r_detail.headers["content-type"]
        assert r_detail.json()["business_name"] == xss_business
        assert r_detail.json()["source_notes"] == xss_notes

    # Static invariant check: zero unsafe HTML/JS execution sinks in static/js and zero |safe in templates
    unsafe_js_re = re.compile(
        r"\.(innerHTML|outerHTML)\s*=|insertAdjacentHTML\s*\(|document\.write\s*\(|\beval\s*\(|new\s+Function\s*\("
    )
    for js_file in (_PROJECT_ROOT / "static" / "js").glob("*.js"):
        source = js_file.read_text(encoding="utf-8")
        assert not unsafe_js_re.search(source), f"Unsafe DOM/JS sink detected in {js_file.name}"

    unsafe_jinja_re = re.compile(r"\|\s*safe\b")
    for tpl_file in (_PROJECT_ROOT / "templates").rglob("*.html"):
        source = tpl_file.read_text(encoding="utf-8")
        assert not unsafe_jinja_re.search(source), f"Unsafe |safe filter detected in {tpl_file.name}"


# === 3. CSRF Validation & Cookie Hardening on POST /oauth/authorize ===


@pytest.mark.asyncio
async def test_appsec_csrf_protection_on_oauth_authorize() -> None:
    async with open_live_ctx() as live_ctx:
        redirect_uri = "http://localhost:6274/oauth/callback"
        dcr = await live_ctx.register_client(
            client_name="QA AppSec CSRF Client",
            redirect_uri=redirect_uri,
        )
        client_id = dcr["client_id"]
        verifier = secrets.token_urlsafe(48)
        challenge = compute_pkce_s256_challenge(verifier)

        # GET /oauth/authorize must set HttpOnly SameSite=Lax cookie and Cache-Control: no-store
        live_ctx.client.cookies.clear()
        r_get = await live_ctx.client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "csrf-test",
            },
        )
        assert r_get.status_code == 200
        set_cookie = r_get.headers.get("set-cookie", "").lower()
        assert "oauth_csrf_token=" in set_cookie
        assert "httponly" in set_cookie
        assert "samesite=lax" in set_cookie
        assert "path=/oauth/authorize" in set_cookie
        assert r_get.headers.get("cache-control") == "no-store"
        valid_csrf = extract_csrf_token(r_get.text)

        # Case A: Valid cookie + mismatched form csrf_token -> 403 Forbidden
        r_mismatch = await live_ctx.client.post(
            "/oauth/authorize",
            data={
                "username": "viewer",
                "password": live_ctx.password_for_role("viewer"),
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "csrf-test",
                "csrf_token": "tampered-csrf-token",
            },
            follow_redirects=False,
        )
        assert r_mismatch.status_code == 403
        assert "Sesión de formulario inválida o expirada" in r_mismatch.text

        # Case B: Missing cookie + valid form token -> 403 Forbidden
        live_ctx.client.cookies.clear()
        r_no_cookie = await live_ctx.client.post(
            "/oauth/authorize",
            data={
                "username": "viewer",
                "password": live_ctx.password_for_role("viewer"),
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "csrf-test",
                "csrf_token": valid_csrf,
            },
            follow_redirects=False,
        )
        assert r_no_cookie.status_code == 403

        # Case C: Missing both cookie and form token -> 403 Forbidden
        live_ctx.client.cookies.clear()
        r_empty = await live_ctx.client.post(
            "/oauth/authorize",
            data={
                "username": "viewer",
                "password": live_ctx.password_for_role("viewer"),
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "csrf-test",
            },
            follow_redirects=False,
        )
        assert r_empty.status_code == 403


# === 4. JWT Tampering, Cross-Client Code Theft & Secret/Trace Non-Leakage ===


@pytest.mark.asyncio
async def test_appsec_jwt_tampering_cross_client_binding_and_no_secret_leaks() -> None:
    async with open_live_ctx() as live_ctx:
        redirect_uri = "http://localhost:6274/oauth/callback"
        client_a = await live_ctx.register_client(
            client_name="Client A",
            redirect_uri=redirect_uri,
        )
        client_b = await live_ctx.register_client(
            client_name="Client B",
            redirect_uri=redirect_uri,
        )

        # 1. Forged alg=none JWT must be rejected with 401
        header_b64 = base64.urlsafe_b64encode(
            json.dumps({"alg": "none", "typ": "JWT"}).encode()
        ).rstrip(b"=").decode()
        now = datetime.now(timezone.utc)
        payload_b64 = base64.urlsafe_b64encode(
            json.dumps(
                {
                    "sub": "00000000-0000-0000-0000-000000000001",
                    "username": "admin",
                    "role": "admin",
                    "scope": "admin",
                    "iss": live_ctx.settings.base_url,
                    "aud": f"{live_ctx.settings.base_url}/mcp",
                    "iat": int(now.timestamp()),
                    "exp": int((now + timedelta(hours=1)).timestamp()),
                }
            ).encode()
        ).rstrip(b"=").decode()
        alg_none_token = f"{header_b64}.{payload_b64}."
        r_alg_none = await live_ctx.mcp_request(token=alg_none_token, method="tools/list")
        assert r_alg_none.status_code == 401

        # 2. JWT signed with wrong secret must be rejected with 401
        wrong_sig_token = jwt.encode(
            {
                "sub": "00000000-0000-0000-0000-000000000001",
                "username": "admin",
                "role": "admin",
                "scope": "admin",
                "iss": live_ctx.settings.base_url,
                "aud": f"{live_ctx.settings.base_url}/mcp",
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(hours=1)).timestamp()),
            },
            "wrong-secret-key-000000000000000000000000",
            algorithm="HS256",
        )
        r_wrong_sig = await live_ctx.mcp_request(token=wrong_sig_token, method="tools/list")
        assert r_wrong_sig.status_code == 401

        # 3. Cross-client authorization code theft must fail with 400 invalid_grant
        verifier = secrets.token_urlsafe(48)
        challenge = compute_pkce_s256_challenge(verifier)
        live_ctx.client.cookies.clear()
        r_get = await live_ctx.client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_a["client_id"],
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "cross-client",
            },
        )
        csrf_tok = extract_csrf_token(r_get.text)
        r_post = await live_ctx.client.post(
            "/oauth/authorize",
            data={
                "username": "admin",
                "password": live_ctx.password_for_role("admin"),
                "client_id": client_a["client_id"],
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "cross-client",
                "csrf_token": csrf_tok,
            },
            follow_redirects=False,
        )
        assert r_post.status_code == 302
        from urllib.parse import parse_qs, urlsplit

        stolen_code = parse_qs(urlsplit(r_post.headers["location"]).query)["code"][0]
        r_theft = await live_ctx.client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": stolen_code,
                "redirect_uri": redirect_uri,
                "client_id": client_b["client_id"],
                "code_verifier": verifier,
            },
        )
        assert r_theft.status_code == 400
        assert r_theft.json()["error"] == "invalid_grant"

        # 4. Verify JWT payload and public endpoints do not leak secrets, hashes, or stack traces
        token_data, _, _ = await live_ctx.issue_oauth_token(
            role="viewer",
            client_id=client_a["client_id"],
            redirect_uri=redirect_uri,
        )
        unverified_claims = jwt.decode(
            token_data["access_token"],
            options={"verify_signature": False},
        )
        assert "password" not in unverified_claims
        assert "password_hash" not in unverified_claims

        # Check error responses and HTML do not leak tracebacks or secrets
        forbidden_leaks = [
            "Traceback (most recent call last)",
            "sqlalchemy.exc",
            "asyncpg",
            "$argon2",
            live_ctx.settings.jwt_secret_key.get_secret_value(),
            live_ctx.settings.postgres_password.get_secret_value(),
        ]
        responses_to_inspect = [
            await live_ctx.client.get("/"),
            await live_ctx.client.get("/api/v1/rucs/99999999999"),
            await live_ctx.client.get("/api/v1/rucs", params={"limit": 999}),
            r_alg_none,
            r_theft,
        ]
        for resp in responses_to_inspect:
            for leak in forbidden_leaks:
                assert leak not in resp.text, f"Sensitive leak detected on {resp.request.url}"

        # Verify no plaintext passwords stored in users table
        session_factory = get_session_factory()
        async with session_factory() as session:
            hashes = list((await session.scalars(text("SELECT password_hash FROM users"))).all())
            assert len(hashes) >= 3
            for h in hashes:
                assert h.startswith("$argon2")
                for role in ("viewer", "operator", "admin"):
                    assert live_ctx.password_for_role(role) not in h
