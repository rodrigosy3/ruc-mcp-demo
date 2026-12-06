from datetime import datetime, timedelta, timezone
import logging
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import DomainError, UnauthorizedError
from app.core.security import (
    create_access_token,
    generate_auth_code,
    generate_client_id,
    verify_password,
    verify_pkce_s256,
)
from app.db.models import OAuthAuthCode, OAuthClient
from app.repositories.oauth_repository import OAuthRepository
from app.repositories.user_repository import UserRepository
from app.schemas.oauth import (
    AuthorizationServerMetadata,
    AuthorizeRequestDTO,
    ClientRegistrationRequest,
    ClientRegistrationResponse,
    ProtectedResourceMetadata,
    TokenRequestDTO,
    TokenResponse,
    ValidatedClientDTO,
    validate_code_challenge,
    validate_redirect_uri,
)

logger = logging.getLogger(__name__)

_AUTH_CODE_TTL_MINUTES = 5
_SUPPORTED_SCOPES = ["viewer", "operator", "admin"]
_ALLOWED_DCR_GRANT_TYPES = frozenset({"authorization_code", "refresh_token"})


class OAuthProtocolError(DomainError):
    """Standard RFC 6749 OAuth error mapped to {error, error_description} JSON."""

    def __init__(
        self,
        oauth_error: str,
        error_description: str,
        *,
        status_code: int = status.HTTP_400_BAD_REQUEST,
    ) -> None:
        super().__init__(
            error_description,
            error_code=oauth_error,
            status_code=status_code,
        )
        self.oauth_error = oauth_error
        self.error_description = error_description


class OAuthService:
    """Business logic and transaction coordinator for OAuth 2.1 (DCR + PKCE + JWT)."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        user_repository: UserRepository | None = None,
        oauth_repository: OAuthRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._session = session
        self._user_repo = user_repository or UserRepository(session)
        self._oauth_repo = oauth_repository or OAuthRepository(session)
        self._settings = settings or get_settings()

    def get_protected_resource_metadata(self) -> ProtectedResourceMetadata:
        """Return RFC 9728 metadata for the /mcp protected resource."""
        base_url = self._settings.base_url
        return ProtectedResourceMetadata(
            resource=f"{base_url}/mcp",
            authorization_servers=[base_url],
            scopes_supported=list(_SUPPORTED_SCOPES),
            bearer_methods_supported=["header"],
        )

    def get_authorization_server_metadata(self) -> AuthorizationServerMetadata:
        """Return RFC 8414 metadata for the authorization server."""
        base_url = self._settings.base_url
        return AuthorizationServerMetadata(
            issuer=base_url,
            authorization_endpoint=f"{base_url}/oauth/authorize",
            token_endpoint=f"{base_url}/oauth/token",
            registration_endpoint=f"{base_url}/oauth/register",
            response_types_supported=["code"],
            grant_types_supported=["authorization_code"],
            code_challenge_methods_supported=["S256"],
            token_endpoint_auth_methods_supported=["none"],
            scopes_supported=list(_SUPPORTED_SCOPES),
        )

    async def register_client(
        self,
        payload: ClientRegistrationRequest,
    ) -> ClientRegistrationResponse:
        """Validate DCR metadata, prevent Open Redirect, and persist the client."""
        client_name = payload.client_name.strip()
        if not client_name:
            raise OAuthProtocolError(
                "invalid_client_metadata",
                "client_name es obligatorio",
            )

        validated_uris: list[str] = []
        for uri in payload.redirect_uris:
            try:
                validated_uris.append(validate_redirect_uri(uri))
            except ValueError as exc:
                raise OAuthProtocolError(
                    "invalid_redirect_uri",
                    str(exc),
                ) from exc

        grant_types = list(dict.fromkeys(payload.grant_types))
        if "authorization_code" not in grant_types or any(
            grant not in _ALLOWED_DCR_GRANT_TYPES for grant in grant_types
        ):
            raise OAuthProtocolError(
                "invalid_client_metadata",
                "grant_types debe incluir 'authorization_code' y solo admite 'authorization_code' y 'refresh_token'",
            )

        if "code" not in payload.response_types or any(
            resp != "code" for resp in payload.response_types
        ):
            raise OAuthProtocolError(
                "invalid_client_metadata",
                "Solo se admite response_types=['code']",
            )

        if payload.token_endpoint_auth_method != "none":
            raise OAuthProtocolError(
                "invalid_client_metadata",
                "Solo se admite token_endpoint_auth_method='none' (cliente público PKCE)",
            )

        client = OAuthClient(
            client_id=generate_client_id(),
            client_name=client_name,
            redirect_uris=validated_uris,
            grant_types=grant_types,
        )

        try:
            await self._oauth_repo.create_client(client)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to register OAuth client")
            raise

        return ClientRegistrationResponse(
            client_id=client.client_id,
            client_name=client.client_name,
            redirect_uris=list(client.redirect_uris),
            grant_types=list(client.grant_types),
            response_types=["code"],
            token_endpoint_auth_method="none",
        )

    async def validate_authorize_request(
        self,
        params: AuthorizeRequestDTO,
    ) -> ValidatedClientDTO:
        """Validate client_id, exact redirect_uri match, and PKCE S256 parameters."""
        if params.response_type != "code":
            raise OAuthProtocolError(
                "unsupported_response_type",
                "response_type debe ser 'code'",
            )

        if params.code_challenge_method != "S256":
            raise OAuthProtocolError(
                "invalid_request",
                "code_challenge_method debe ser 'S256'",
            )

        try:
            validate_code_challenge(params.code_challenge)
            validate_redirect_uri(params.redirect_uri)
        except ValueError as exc:
            raise OAuthProtocolError("invalid_request", str(exc)) from exc

        client = await self._oauth_repo.get_client_by_id(params.client_id)
        if client is None:
            raise OAuthProtocolError(
                "invalid_client",
                "client_id no registrado",
            )

        if params.redirect_uri not in client.redirect_uris:
            raise OAuthProtocolError(
                "invalid_redirect_uri",
                "redirect_uri no coincide exactamente con las URIs registradas del cliente",
            )

        return ValidatedClientDTO(
            client_id=client.client_id,
            client_name=client.client_name,
        )

    async def authenticate_and_issue_code(
        self,
        *,
        username: str,
        password: str,
        params: AuthorizeRequestDTO,
    ) -> str:
        """Authenticate active user, store single-use PKCE code, and return redirect URL."""
        await self.validate_authorize_request(params)

        user = await self._user_repo.get_by_username(username.strip())
        if (
            user is None
            or not user.is_active
            or not verify_password(password, user.password_hash)
        ):
            raise UnauthorizedError("Credenciales inválidas")

        code = generate_auth_code()
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=_AUTH_CODE_TTL_MINUTES)

        auth_code = OAuthAuthCode(
            code=code,
            client_id=params.client_id,
            user_id=user.id,
            redirect_uri=params.redirect_uri,
            code_challenge=params.code_challenge,
            code_challenge_method="S256",
            scope=user.role,
            expires_at=expires_at,
            used=False,
        )

        try:
            await self._oauth_repo.create_auth_code(auth_code)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to persist OAuth authorization code")
            raise

        return _build_redirect_url(
            params.redirect_uri,
            code=code,
            state=params.state,
        )

    async def exchange_code_for_token(
        self,
        payload: TokenRequestDTO,
    ) -> TokenResponse:
        """Validate single-use code + PKCE verifier transactionally and issue JWT."""
        if payload.grant_type != "authorization_code":
            raise OAuthProtocolError(
                "unsupported_grant_type",
                "grant_type debe ser 'authorization_code'",
            )

        try:
            auth_code = await self._oauth_repo.get_auth_code_for_update(payload.code)
            if auth_code is None:
                raise OAuthProtocolError(
                    "invalid_grant",
                    "Código de autorización inválido",
                )

            if auth_code.used:
                raise OAuthProtocolError(
                    "invalid_grant",
                    "El código de autorización ya fue utilizado",
                )

            now = datetime.now(timezone.utc)
            expires_at = auth_code.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= now:
                raise OAuthProtocolError(
                    "invalid_grant",
                    "El código de autorización ha expirado",
                )

            if auth_code.client_id != payload.client_id:
                raise OAuthProtocolError(
                    "invalid_grant",
                    "client_id no coincide con el código de autorización",
                )

            if auth_code.redirect_uri != payload.redirect_uri:
                raise OAuthProtocolError(
                    "invalid_grant",
                    "redirect_uri no coincide con el código de autorización",
                )

            if auth_code.code_challenge_method != "S256" or not verify_pkce_s256(
                payload.code_verifier,
                auth_code.code_challenge,
            ):
                raise OAuthProtocolError(
                    "invalid_grant",
                    "Verificación PKCE S256 fallida",
                )

            user = await self._user_repo.get_by_id(auth_code.user_id)
            if user is None or not user.is_active:
                raise OAuthProtocolError(
                    "invalid_grant",
                    "Usuario no disponible o inactivo",
                )

            await self._oauth_repo.mark_auth_code_used(auth_code)
            access_token, expires_in = create_access_token(
                user_id=user.id,
                username=user.username,
                role=user.role,
                settings=self._settings,
            )
            await self._session.commit()
        except OAuthProtocolError:
            await self._session.rollback()
            raise
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to exchange authorization code for JWT")
            raise

        return TokenResponse(
            access_token=access_token,
            token_type="Bearer",
            expires_in=expires_in,
            scope=user.role,
        )


def _build_redirect_url(redirect_uri: str, *, code: str, state: str | None) -> str:
    """Append code and optional state query parameters to a validated redirect_uri."""
    parsed = urlsplit(redirect_uri)
    query_items = list(parse_qsl(parsed.query, keep_blank_values=True))
    query_items.append(("code", code))
    if state is not None and state != "":
        query_items.append(("state", state))
    new_query = urlencode(query_items)
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, new_query, "")
    )
