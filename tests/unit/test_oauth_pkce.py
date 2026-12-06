from datetime import datetime, timedelta, timezone
import re
from unittest.mock import AsyncMock
import uuid

from fastapi import FastAPI
import httpx
import jwt
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.oauth_routes import get_oauth_service, router as oauth_router
from app.core.config import Settings
from app.core.exceptions import UnauthorizedError, register_exception_handlers
from app.core.security import (
    compute_pkce_s256_challenge,
    create_access_token,
    hash_password,
    verify_bearer_token,
    verify_pkce_s256,
)
from app.db.models import OAuthAuthCode, OAuthClient, User
from app.main import register_oauth_exception_handler
from app.repositories.oauth_repository import OAuthRepository
from app.repositories.user_repository import UserRepository
from app.schemas.oauth import TokenRequestDTO, validate_redirect_uri
from app.services.oauth_service import OAuthProtocolError, OAuthService


def _build_settings(base_url: str = "https://mcp.example.com") -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        base_url=base_url,
        port=8000,
        postgres_user="user",
        postgres_password="test-password",
        postgres_db="db",
        database_url="postgresql+asyncpg://user:pass@localhost:5432/db",
        jwt_secret_key="s" * 40,
        jwt_algorithm="HS256",
        jwt_expire_minutes=240,
        seed_viewer_password="viewer-password",
        seed_operator_password="operator-password",
        seed_admin_password="admin-password",
    )


class InMemoryOAuthStore:
    """In-memory fake repositories to exercise full OAuth flows in unit tests."""

    def __init__(self) -> None:
        self.users_by_username: dict[str, User] = {}
        self.users_by_id: dict[uuid.UUID, User] = {}
        self.clients: dict[str, OAuthClient] = {}
        self.codes: dict[str, OAuthAuthCode] = {}

    def add_user(self, username: str, password: str, role: str, *, active: bool = True) -> User:
        user = User(
            id=uuid.uuid4(),
            username=username,
            password_hash=hash_password(password),
            role=role,
            is_active=active,
        )
        self.users_by_username[username] = user
        self.users_by_id[user.id] = user
        return user

    def build_service(self, settings: Settings) -> tuple[OAuthService, AsyncMock]:
        session = AsyncMock(spec=AsyncSession)

        user_repo = AsyncMock(spec=UserRepository)
        user_repo.get_by_username.side_effect = lambda u: self.users_by_username.get(u)
        user_repo.get_by_id.side_effect = lambda uid: self.users_by_id.get(uid)

        oauth_repo = AsyncMock(spec=OAuthRepository)

        async def create_client(client: OAuthClient) -> OAuthClient:
            self.clients[client.client_id] = client
            return client

        async def create_auth_code(auth_code: OAuthAuthCode) -> OAuthAuthCode:
            self.codes[auth_code.code] = auth_code
            return auth_code

        async def mark_used(auth_code: OAuthAuthCode) -> None:
            auth_code.used = True

        oauth_repo.create_client.side_effect = create_client
        oauth_repo.get_client_by_id.side_effect = lambda cid: self.clients.get(cid)
        oauth_repo.create_auth_code.side_effect = create_auth_code
        oauth_repo.get_auth_code_for_update.side_effect = lambda c: self.codes.get(c)
        oauth_repo.mark_auth_code_used.side_effect = mark_used

        service = OAuthService(
            session,
            user_repository=user_repo,
            oauth_repository=oauth_repo,
            settings=settings,
        )
        return service, session


def _build_oauth_app(service: OAuthService) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    register_oauth_exception_handler(app)
    app.include_router(oauth_router)
    app.dependency_overrides[get_oauth_service] = lambda: service
    return app


# === 1. PKCE S256 & JWT Unit Tests ===


def test_pkce_s256_valid_and_invalid_verifiers() -> None:
    # RFC 7636 Appendix B test vector
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    expected_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

    assert compute_pkce_s256_challenge(verifier) == expected_challenge
    assert verify_pkce_s256(verifier, expected_challenge) is True
    assert verify_pkce_s256(verifier + "x", expected_challenge) is False
    assert verify_pkce_s256("too-short", expected_challenge) is False
    assert verify_pkce_s256("", expected_challenge) is False


def test_jwt_create_and_verify_bearer_token() -> None:
    settings = _build_settings()
    user_id = uuid.uuid4()
    token, expires_in = create_access_token(
        user_id=user_id,
        username="operator",
        role="operator",
        settings=settings,
    )

    assert expires_in == 14400
    auth_user = verify_bearer_token(token, settings=settings)
    assert auth_user.id == user_id
    assert auth_user.username == "operator"
    assert auth_user.role == "operator"
    assert auth_user.scope == "operator"


def test_verify_bearer_token_rejects_expired_wrong_aud_and_wrong_secret() -> None:
    settings = _build_settings()
    now = datetime.now(timezone.utc)
    secret = settings.jwt_secret_key.get_secret_value()

    expired = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "username": "viewer",
            "role": "viewer",
            "scope": "viewer",
            "iss": settings.base_url,
            "aud": f"{settings.base_url}/mcp",
            "iat": int((now - timedelta(hours=5)).timestamp()),
            "exp": int((now - timedelta(minutes=1)).timestamp()),
        },
        secret,
        algorithm="HS256",
    )
    with pytest.raises(UnauthorizedError):
        verify_bearer_token(expired, settings=settings)

    wrong_aud = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "username": "viewer",
            "role": "viewer",
            "scope": "viewer",
            "iss": settings.base_url,
            "aud": "https://other.example.com/mcp",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(hours=1)).timestamp()),
        },
        secret,
        algorithm="HS256",
    )
    with pytest.raises(UnauthorizedError):
        verify_bearer_token(wrong_aud, settings=settings)

    other_settings = _build_settings("https://different.example.com")
    token, _ = create_access_token(
        user_id=uuid.uuid4(),
        username="admin",
        role="admin",
        settings=settings,
    )
    with pytest.raises(UnauthorizedError):
        verify_bearer_token(token, settings=other_settings)


# === 2. Anti-Open Redirect Tests ===


@pytest.mark.parametrize(
    "uri",
    [
        "https://chatgpt.com/connector_platform_oauth_redirect",
        "http://localhost:6274/oauth/callback",
        "http://127.0.0.1:8000/callback",
    ],
)
def test_validate_redirect_uri_accepts_safe_uris(uri: str) -> None:
    assert validate_redirect_uri(uri) == uri


@pytest.mark.parametrize(
    "uri",
    [
        "javascript:alert(1)",
        "http://evil.example.com/callback",
        "http://localhost.evil.com/callback",
        "https://chatgpt.com/callback#fragment",
        "data:text/html,<script>alert(1)</script>",
        "ftp://localhost/cb",
        "",
    ],
)
def test_validate_redirect_uri_rejects_unsafe_uris(uri: str) -> None:
    with pytest.raises(ValueError):
        validate_redirect_uri(uri)


# === 3. Full OAuth 2.1 HTTP Contract Tests ===


@pytest.mark.asyncio
async def test_well_known_discovery_metadata_endpoints() -> None:
    settings = _build_settings("https://demo.railway.app")
    store = InMemoryOAuthStore()
    service, _ = store.build_service(settings)
    app = _build_oauth_app(service)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        res_protected = await client.get("/.well-known/oauth-protected-resource")
        res_protected_mcp = await client.get("/.well-known/oauth-protected-resource/mcp")
        res_authz = await client.get("/.well-known/oauth-authorization-server")

    expected_protected = {
        "resource": "https://demo.railway.app/mcp",
        "authorization_servers": ["https://demo.railway.app"],
        "scopes_supported": ["viewer", "operator", "admin"],
        "bearer_methods_supported": ["header"],
    }
    assert res_protected.status_code == 200
    assert res_protected.json() == expected_protected
    assert res_protected_mcp.status_code == 200
    assert res_protected_mcp.json() == expected_protected

    assert res_authz.status_code == 200
    assert res_authz.json() == {
        "issuer": "https://demo.railway.app",
        "authorization_endpoint": "https://demo.railway.app/oauth/authorize",
        "token_endpoint": "https://demo.railway.app/oauth/token",
        "registration_endpoint": "https://demo.railway.app/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": ["viewer", "operator", "admin"],
    }


@pytest.mark.asyncio
async def test_dcr_rejects_unsafe_redirect_uris_with_400() -> None:
    settings = _build_settings()
    store = InMemoryOAuthStore()
    service, _ = store.build_service(settings)
    app = _build_oauth_app(service)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        for bad_uri in ["javascript:alert(1)", "http://attacker.com/cb"]:
            resp = await client.post(
                "/oauth/register",
                json={
                    "client_name": "Evil Client",
                    "redirect_uris": [bad_uri],
                    "grant_types": ["authorization_code"],
                    "response_types": ["code"],
                    "token_endpoint_auth_method": "none",
                },
            )
            assert resp.status_code == 400
            assert resp.json()["error"] == "invalid_redirect_uri"


@pytest.mark.asyncio
async def test_full_oauth21_pkce_flow_and_replay_rejection() -> None:
    settings = _build_settings("https://demo.railway.app")
    store = InMemoryOAuthStore()
    store.add_user("operator", "CorrectPass!2026", "operator")
    service, _ = store.build_service(settings)
    app = _build_oauth_app(service)

    verifier = "a" * 64
    challenge = compute_pkce_s256_challenge(verifier)
    redirect_uri = "https://chatgpt.com/connector_platform_oauth_redirect"

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        follow_redirects=False,
    ) as client:
        # 1. Dynamic Client Registration
        reg_resp = await client.post(
            "/oauth/register",
            json={
                "client_name": "ChatGPT MCP Connector",
                "redirect_uris": [redirect_uri],
                "grant_types": ["authorization_code"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
        )
        assert reg_resp.status_code == 201
        reg_data = reg_resp.json()
        client_id = reg_data["client_id"]
        assert client_id.startswith("mcp_cli_")
        assert reg_data["token_endpoint_auth_method"] == "none"

        # 2. Reject unregistered redirect_uri on /oauth/authorize with 400
        bad_authz = await client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": "https://other.example.com/cb",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
        )
        assert bad_authz.status_code == 400
        assert bad_authz.json()["error"] == "invalid_redirect_uri"

        # 3. GET /oauth/authorize renders form + sets CSRF cookie
        get_authz = await client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "xyz123",
            },
        )
        assert get_authz.status_code == 200
        csrf_cookie = get_authz.cookies.get("oauth_csrf_token")
        assert csrf_cookie is not None
        csrf_match = re.search(r'name="csrf_token" value="([^"]+)"', get_authz.text)
        assert csrf_match is not None
        csrf_token = csrf_match.group(1)
        assert csrf_token == csrf_cookie

        # 3b. POST /oauth/authorize with invalid CSRF -> 403 Forbidden
        bad_csrf = await client.post(
            "/oauth/authorize",
            data={
                "username": "operator",
                "password": "CorrectPass!2026",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "xyz123",
                "csrf_token": "tampered-csrf-token",
            },
        )
        assert bad_csrf.status_code == 403
        csrf_match_after_403 = re.search(r'name="csrf_token" value="([^"]+)"', bad_csrf.text)
        assert csrf_match_after_403 is not None
        csrf_token = csrf_match_after_403.group(1)

        # 4. POST /oauth/authorize with invalid credentials -> 401 generic error
        bad_login = await client.post(
            "/oauth/authorize",
            data={
                "username": "operator",
                "password": "WrongPassword",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "xyz123",
                "csrf_token": csrf_token,
            },
        )
        assert bad_login.status_code == 401
        assert "Credenciales inválidas" in bad_login.text

        # Rotate CSRF token from the 401 response
        csrf_cookie_2 = bad_login.cookies.get("oauth_csrf_token")
        assert csrf_cookie_2 is not None
        csrf_match_2 = re.search(r'name="csrf_token" value="([^"]+)"', bad_login.text)
        assert csrf_match_2 is not None
        csrf_token_2 = csrf_match_2.group(1)

        # 5. POST /oauth/authorize with valid credentials -> 302 with code & state
        ok_login = await client.post(
            "/oauth/authorize",
            data={
                "username": "operator",
                "password": "CorrectPass!2026",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "xyz123",
                "csrf_token": csrf_token_2,
            },
        )
        assert ok_login.status_code == 302
        location = ok_login.headers["location"]
        assert location.startswith(f"{redirect_uri}?")
        assert "state=xyz123" in location
        code_match = re.search(r"code=([^&]+)", location)
        assert code_match is not None
        auth_code = code_match.group(1)

        # 6. POST /oauth/token with wrong PKCE verifier -> 400 invalid_grant
        wrong_pkce = await client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": auth_code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "code_verifier": "b" * 64,
            },
        )
        assert wrong_pkce.status_code == 400
        assert wrong_pkce.json()["error"] == "invalid_grant"

        # 7. POST /oauth/token with valid PKCE verifier -> 200 JWT
        ok_token = await client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": auth_code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "code_verifier": verifier,
            },
        )
        assert ok_token.status_code == 200
        token_data = ok_token.json()
        assert token_data["token_type"] == "Bearer"
        assert token_data["expires_in"] == 14400
        assert token_data["scope"] == "operator"

        verified = verify_bearer_token(token_data["access_token"], settings=settings)
        assert verified.username == "operator"
        assert verified.role == "operator"

        # 8. Replay attack (reused code) -> 400 invalid_grant
        replay_resp = await client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": auth_code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "code_verifier": verifier,
            },
        )
        assert replay_resp.status_code == 400
        assert replay_resp.json()["error"] == "invalid_grant"


@pytest.mark.asyncio
async def test_token_exchange_rejects_expired_code_and_rolls_back_on_commit_error() -> None:
    settings = _build_settings()
    store = InMemoryOAuthStore()
    user = store.add_user("viewer", "ViewerPass!2026", "viewer")
    service, session = store.build_service(settings)

    verifier = "c" * 64
    challenge = compute_pkce_s256_challenge(verifier)
    redirect_uri = "http://localhost:6274/oauth/callback"

    expired_code = OAuthAuthCode(
        code="expired-code-123",
        client_id="mcp_cli_test",
        user_id=user.id,
        redirect_uri=redirect_uri,
        code_challenge=challenge,
        code_challenge_method="S256",
        scope="viewer",
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=10),
        used=False,
    )
    store.codes[expired_code.code] = expired_code

    with pytest.raises(OAuthProtocolError) as exc_info:
        await service.exchange_code_for_token(
            TokenRequestDTO(
                grant_type="authorization_code",
                code=expired_code.code,
                redirect_uri=redirect_uri,
                client_id="mcp_cli_test",
                code_verifier=verifier,
            )
        )
    assert exc_info.value.oauth_error == "invalid_grant"
    assert session.rollback.await_count >= 1

    # Verify rollback on DB commit failure
    valid_code = OAuthAuthCode(
        code="valid-code-456",
        client_id="mcp_cli_test",
        user_id=user.id,
        redirect_uri=redirect_uri,
        code_challenge=challenge,
        code_challenge_method="S256",
        scope="viewer",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        used=False,
    )
    store.codes[valid_code.code] = valid_code
    session.commit.side_effect = RuntimeError("db commit failed")

    with pytest.raises(RuntimeError, match="db commit failed"):
        await service.exchange_code_for_token(
            TokenRequestDTO(
                grant_type="authorization_code",
                code=valid_code.code,
                redirect_uri=redirect_uri,
                client_id="mcp_cli_test",
                code_verifier=verifier,
            )
        )
    assert session.rollback.await_count >= 2


@pytest.mark.asyncio
async def test_dcr_accepts_authorization_code_with_refresh_token() -> None:
    settings = _build_settings()
    store = InMemoryOAuthStore()
    service, _ = store.build_service(settings)
    app = _build_oauth_app(service)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp = await client.post(
            "/oauth/register",
            json={
                "client_name": "MCP Inspector",
                "redirect_uris": ["http://localhost:6274/oauth/callback"],
                "grant_types": ["authorization_code", "refresh_token", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
        )

    assert resp.status_code == 201
    body = resp.json()
    assert body["client_id"].startswith("mcp_cli_")
    assert body["grant_types"] == ["authorization_code", "refresh_token"]
    assert store.clients[body["client_id"]].grant_types == ["authorization_code", "refresh_token"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "grant_types",
    [
        ["refresh_token"],
        ["authorization_code", "implicit"],
        ["authorization_code", "password"],
        ["client_credentials"],
        [],
    ],
)
async def test_dcr_rejects_missing_auth_code_or_insecure_grant_types(
    grant_types: list[str],
) -> None:
    settings = _build_settings()
    store = InMemoryOAuthStore()
    service, _ = store.build_service(settings)
    app = _build_oauth_app(service)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp = await client.post(
            "/oauth/register",
            json={
                "client_name": "Unsupported Client",
                "redirect_uris": ["https://client.example.com/callback"],
                "grant_types": grant_types,
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
        )

    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_client_metadata"
    assert store.clients == {}
