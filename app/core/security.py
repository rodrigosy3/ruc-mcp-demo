import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
import re
import secrets
from typing import Literal
import uuid

import jwt
from jwt import InvalidTokenError
from pwdlib import PasswordHash
from pydantic import BaseModel, ConfigDict

from app.core.config import Settings, get_settings
from app.core.exceptions import UnauthorizedError

logger = logging.getLogger(__name__)

_password_hasher = PasswordHash.recommended()
_PKCE_VERIFIER_RE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
_VALID_ROLES = frozenset({"viewer", "operator", "admin"})

RoleType = Literal["viewer", "operator", "admin"]


class AuthenticatedUser(BaseModel):
    """Verified bearer token identity propagated to protected endpoints and MCP."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    username: str
    role: RoleType
    scope: str


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id PHC hash."""
    try:
        return _password_hasher.verify(plain_password, password_hash)
    except Exception:
        logger.warning("Password verification failed due to malformed hash")
        return False


def generate_client_id() -> str:
    """Generate a unique public OAuth client identifier for DCR."""
    return f"mcp_cli_{secrets.token_urlsafe(18)}"


def generate_auth_code() -> str:
    """Generate a cryptographically secure single-use authorization code."""
    return secrets.token_urlsafe(48)


def generate_csrf_token() -> str:
    """Generate a cryptographically secure CSRF token for login forms."""
    return secrets.token_urlsafe(32)


def verify_csrf_token(cookie_token: str | None, form_token: str | None) -> bool:
    """Compare CSRF cookie and form token in constant time."""
    if not cookie_token or not form_token:
        return False
    return hmac.compare_digest(cookie_token, form_token)


def compute_pkce_s256_challenge(code_verifier: str) -> str:
    """Compute BASE64URL_NO_PAD(SHA256(code_verifier)) per RFC 7636."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_pkce_s256(code_verifier: str, code_challenge: str) -> bool:
    """Validate PKCE S256 verifier format and constant-time digest match."""
    if not code_verifier or not code_challenge:
        return False
    if not _PKCE_VERIFIER_RE.fullmatch(code_verifier):
        return False
    computed = compute_pkce_s256_challenge(code_verifier)
    return hmac.compare_digest(computed, code_challenge)


def create_access_token(
    *,
    user_id: uuid.UUID,
    username: str,
    role: str,
    settings: Settings | None = None,
) -> tuple[str, int]:
    """Issue a signed HS256 JWT access token and return (token, expires_in_seconds)."""
    cfg = settings or get_settings()
    if role not in _VALID_ROLES:
        raise ValueError(f"Unsupported role for token issuance: {role}")

    now = datetime.now(timezone.utc)
    expires_in = cfg.jwt_expire_minutes * 60
    exp = now + timedelta(seconds=expires_in)

    payload = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "scope": role,
        "iss": cfg.base_url,
        "aud": f"{cfg.base_url}/mcp",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }

    encoded = jwt.encode(
        payload,
        cfg.jwt_secret_key.get_secret_value(),
        algorithm=cfg.jwt_algorithm,
    )
    return encoded, expires_in


def verify_bearer_token(
    token: str,
    settings: Settings | None = None,
) -> AuthenticatedUser:
    """Verify JWT signature, expiration, issuer, audience, and return AuthenticatedUser."""
    cfg = settings or get_settings()
    if not token or not token.strip():
        raise UnauthorizedError("Token de acceso faltante o inválido")

    try:
        claims = jwt.decode(
            token,
            cfg.jwt_secret_key.get_secret_value(),
            algorithms=[cfg.jwt_algorithm],
            issuer=cfg.base_url,
            audience=f"{cfg.base_url}/mcp",
            options={
                "require": ["sub", "username", "role", "scope", "iss", "aud", "iat", "exp"],
            },
        )
        user_id = uuid.UUID(str(claims["sub"]))
        username = str(claims["username"])
        role = str(claims["role"])
        scope = str(claims["scope"])
        if role not in _VALID_ROLES or not username:
            raise UnauthorizedError("Token de acceso con claims inválidos")
    except UnauthorizedError:
        raise
    except (InvalidTokenError, ValueError, KeyError) as exc:
        logger.warning("Bearer token verification failed: %s", type(exc).__name__)
        raise UnauthorizedError("Token de acceso inválido o expirado") from exc

    return AuthenticatedUser(
        id=user_id,
        username=username,
        role=role,  # type: ignore[arg-type]
        scope=scope,
    )
