import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

_LOCALHOST_HOSTS = frozenset({"localhost", "127.0.0.1"})
_PKCE_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9\-_]{43,128}$")


def validate_redirect_uri(uri: str) -> str:
    """Validate OAuth redirect URI preventing Open Redirect and unsafe schemes."""
    if not isinstance(uri, str) or not uri or uri != uri.strip():
        raise ValueError("redirect_uri inválida o con espacios")

    parsed = urlsplit(uri)
    if parsed.fragment:
        raise ValueError("redirect_uri no puede contener fragmentos (#)")
    if parsed.username or parsed.password:
        raise ValueError("redirect_uri no puede contener credenciales embebidas")

    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()

    if scheme == "https":
        if not hostname:
            raise ValueError("redirect_uri https requiere un host válido")
        return uri

    if scheme == "http" and hostname in _LOCALHOST_HOSTS:
        return uri

    raise ValueError(
        "redirect_uri debe usar https:// o http://localhost / http://127.0.0.1"
    )


def validate_code_challenge(challenge: str) -> str:
    """Validate base64url-encoded PKCE S256 code_challenge format."""
    if not isinstance(challenge, str) or not _PKCE_CHALLENGE_RE.fullmatch(challenge):
        raise ValueError("code_challenge S256 inválido")
    return challenge


class ProtectedResourceMetadata(BaseModel):
    """RFC 9728 OAuth 2.0 Protected Resource Metadata for /mcp."""

    resource: str
    authorization_servers: list[str]
    scopes_supported: list[str]
    bearer_methods_supported: list[str]


class AuthorizationServerMetadata(BaseModel):
    """RFC 8414 OAuth 2.0 Authorization Server Metadata."""

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str
    response_types_supported: list[str]
    grant_types_supported: list[str]
    code_challenge_methods_supported: list[str]
    token_endpoint_auth_methods_supported: list[str]
    scopes_supported: list[str]


class ClientRegistrationRequest(BaseModel):
    """Dynamic Client Registration (RFC 7591) request payload."""

    client_name: str = Field(min_length=1, max_length=150)
    redirect_uris: list[str] = Field(min_length=1)
    grant_types: list[str] = Field(default_factory=lambda: ["authorization_code"])
    response_types: list[str] = Field(default_factory=lambda: ["code"])
    token_endpoint_auth_method: str = Field(default="none")


class ClientRegistrationResponse(BaseModel):
    """Dynamic Client Registration (RFC 7591) response payload."""

    client_id: str
    client_name: str
    redirect_uris: list[str]
    grant_types: list[str]
    response_types: list[str]
    token_endpoint_auth_method: Literal["none"] = "none"


class ValidatedClientDTO(BaseModel):
    """Lightweight DTO for a validated registered OAuth client."""

    model_config = ConfigDict(frozen=True)

    client_id: str
    client_name: str


class AuthorizeRequestDTO(BaseModel):
    """Validated query/form inputs for /oauth/authorize."""

    response_type: str
    client_id: str
    redirect_uri: str
    code_challenge: str
    code_challenge_method: str
    state: str | None = None
    scope: str | None = None


class TokenRequestDTO(BaseModel):
    """Form inputs for /oauth/token authorization_code exchange."""

    grant_type: str
    code: str
    redirect_uri: str
    client_id: str
    code_verifier: str


class TokenResponse(BaseModel):
    """RFC 6749 successful Bearer token response."""

    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int
    scope: str


class OAuthErrorResponse(BaseModel):
    """RFC 6749 standard OAuth error JSON payload."""

    error: str
    error_description: str
