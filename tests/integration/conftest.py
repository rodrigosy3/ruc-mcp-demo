from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import re
import secrets
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.security import compute_pkce_s256_challenge
from app.db.session import get_session_factory
from app.main import create_app

_CSRF_INPUT_RE = re.compile(
    r'name="csrf_token"\s+value="([^"]+)"|value="([^"]+)"\s+name="csrf_token"'
)


def extract_csrf_token(html_body: str) -> str:
    """Extract hidden csrf_token value from rendered OAuth login HTML."""
    match = _CSRF_INPUT_RE.search(html_body)
    assert match is not None, "csrf_token hidden input not found in OAuth login HTML"
    return match.group(1) or match.group(2)


class IntegrationTestContext:
    """Helper bundle wrapping live FastAPI/PostgreSQL HTTP client and cleanup tracking."""

    def __init__(self, client: httpx.AsyncClient, settings: Settings) -> None:
        self.client = client
        self.settings = settings
        self.created_client_ids: list[str] = []
        self.created_rucs: list[str] = []
        self.baseline_audit_id: int = 0

    def password_for_role(self, role: str) -> str:
        mapping = {
            "viewer": self.settings.seed_viewer_password.get_secret_value(),
            "operator": self.settings.seed_operator_password.get_secret_value(),
            "admin": self.settings.seed_admin_password.get_secret_value(),
        }
        return mapping[role]

    async def register_client(
        self,
        *,
        client_name: str = "QA Integration MCP Client",
        redirect_uri: str = "http://localhost:6274/oauth/callback",
    ) -> dict[str, Any]:
        resp = await self.client.post(
            "/oauth/register",
            json={
                "client_name": client_name,
                "redirect_uris": [redirect_uri],
                "grant_types": ["authorization_code"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
        )
        assert resp.status_code == 201, f"DCR failed: {resp.status_code} {resp.text}"
        data = resp.json()
        self.created_client_ids.append(data["client_id"])
        return data

    async def issue_oauth_token(
        self,
        *,
        role: str,
        client_id: str,
        redirect_uri: str = "http://localhost:6274/oauth/callback",
    ) -> tuple[dict[str, Any], str, str]:
        """Execute full GET /oauth/authorize -> POST /oauth/authorize -> POST /oauth/token flow."""
        code_verifier = secrets.token_urlsafe(48)
        code_challenge = compute_pkce_s256_challenge(code_verifier)
        state = f"qa-state-{role}-{secrets.token_hex(6)}"

        self.client.cookies.clear()
        r_get = await self.client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "state": state,
            },
        )
        assert r_get.status_code == 200, f"GET /oauth/authorize failed: {r_get.status_code}"
        csrf_token = extract_csrf_token(r_get.text)

        r_post = await self.client.post(
            "/oauth/authorize",
            data={
                "username": role,
                "password": self.password_for_role(role),
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "state": state,
                "csrf_token": csrf_token,
            },
            follow_redirects=False,
        )
        assert r_post.status_code == 302, f"POST /oauth/authorize failed: {r_post.status_code}"
        location = r_post.headers["location"]
        parsed = urlsplit(location)
        query = parse_qs(parsed.query)
        assert query.get("state") == [state]
        auth_code = query["code"][0]

        r_token = await self.client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": auth_code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "code_verifier": code_verifier,
            },
        )
        assert r_token.status_code == 200, f"POST /oauth/token failed: {r_token.status_code} {r_token.text}"
        return r_token.json(), auth_code, code_verifier

    async def mcp_request(
        self,
        *,
        token: str | None,
        method: str,
        params: dict[str, Any] | None = None,
        request_id: int = 1,
    ) -> httpx.Response:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"

        return await self.client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": request_id,
                "method": method,
                "params": params or {},
            },
        )


@asynccontextmanager
async def open_live_ctx() -> AsyncIterator[IntegrationTestContext]:
    """Run FastAPI lifespan (seed + MCP session manager) in the caller's asyncio task."""
    settings = get_settings()
    app = create_app()

    async with app.router.lifespan_context(app):
        session_factory = get_session_factory()
        async with session_factory() as session:
            baseline_id = int(
                (await session.scalar(text("SELECT COALESCE(MAX(id), 0) FROM audit_logs"))) or 0
            )

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=settings.base_url,
        ) as client:
            ctx = IntegrationTestContext(client=client, settings=settings)
            ctx.baseline_audit_id = baseline_id
            try:
                yield ctx
            finally:
                # Clean up only synthetic records created by this test execution.
                async with session_factory() as cleanup_session:
                    try:
                        for ruc in ctx.created_rucs:
                            await cleanup_session.execute(
                                text("DELETE FROM rucs WHERE ruc = :ruc"),
                                {"ruc": ruc},
                            )
                        for cid in ctx.created_client_ids:
                            await cleanup_session.execute(
                                text("DELETE FROM oauth_clients WHERE client_id = :cid"),
                                {"cid": cid},
                            )
                        await cleanup_session.execute(
                            text("DELETE FROM audit_logs WHERE id > :baseline_id"),
                            {"baseline_id": baseline_id},
                        )
                        await cleanup_session.commit()
                    except Exception:
                        await cleanup_session.rollback()
                        raise
