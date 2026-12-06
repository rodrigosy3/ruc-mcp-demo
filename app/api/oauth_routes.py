import html
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Form, Query, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.core.config import get_settings
from app.core.exceptions import UnauthorizedError
from app.core.security import generate_csrf_token, verify_csrf_token
from app.db.session import DbSessionDep
from app.schemas.oauth import (
    AuthorizationServerMetadata,
    AuthorizeRequestDTO,
    ClientRegistrationRequest,
    ClientRegistrationResponse,
    ProtectedResourceMetadata,
    TokenRequestDTO,
    TokenResponse,
)
from app.services.oauth_service import OAuthProtocolError, OAuthService

router = APIRouter(tags=["oauth"])

_CSRF_COOKIE_NAME = "oauth_csrf_token"
_TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"


def get_oauth_service(session: DbSessionDep) -> OAuthService:
    """Provide request-scoped OAuthService backed by the async DB session."""
    return OAuthService(session)


OAuthServiceDep = Annotated[OAuthService, Depends(get_oauth_service)]


def _render_oauth_login(
    *,
    request: Request,
    context: dict[str, str | None],
    status_code: int = status.HTTP_200_OK,
) -> Response:
    """Render templates/oauth_login.html when available, else a minimal safe HTML fallback."""
    template_file = _TEMPLATES_DIR / "oauth_login.html"
    if template_file.is_file():
        templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
        return templates.TemplateResponse(
            request=request,
            name="oauth_login.html",
            context=context,
            status_code=status_code,
        )

    client_name = html.escape(context.get("client_name") or "")
    client_id = html.escape(context.get("client_id") or "")
    redirect_uri = html.escape(context.get("redirect_uri") or "")
    code_challenge = html.escape(context.get("code_challenge") or "")
    code_challenge_method = html.escape(context.get("code_challenge_method") or "S256")
    state = html.escape(context.get("state") or "")
    csrf_token = html.escape(context.get("csrf_token") or "")
    error_message = context.get("error_message")
    error_block = (
        f'<p role="alert">{html.escape(error_message)}</p>' if error_message else ""
    )

    body = (
        "<!doctype html>"
        '<html lang="es"><head><meta charset="utf-8">'
        "<title>Autorizar Acceso MCP</title></head><body>"
        f"<h1>Autorizar a {client_name}</h1>"
        f"{error_block}"
        '<form method="post" action="/oauth/authorize">'
        f'<input type="hidden" name="client_id" value="{client_id}">'
        f'<input type="hidden" name="redirect_uri" value="{redirect_uri}">'
        f'<input type="hidden" name="code_challenge" value="{code_challenge}">'
        f'<input type="hidden" name="code_challenge_method" value="{code_challenge_method}">'
        f'<input type="hidden" name="state" value="{state}">'
        f'<input type="hidden" name="csrf_token" value="{csrf_token}">'
        '<label for="username">Usuario</label>'
        '<input id="username" name="username" type="text" required autocomplete="username">'
        '<label for="password">Contraseña</label>'
        '<input id="password" name="password" type="password" required autocomplete="current-password">'
        '<button type="submit">Autorizar</button>'
        "</form></body></html>"
    )
    return HTMLResponse(content=body, status_code=status_code)


def _set_csrf_cookie(response: Response, csrf_token: str) -> None:
    """Attach HttpOnly SameSite=Lax CSRF cookie scoped to /oauth/authorize."""
    settings = get_settings()
    response.set_cookie(
        key=_CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=True,
        samesite="lax",
        secure=settings.base_url.startswith("https://"),
        max_age=600,
        path="/oauth/authorize",
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


# === A. Discovery Metadata ===


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
async def oauth_protected_resource_metadata(
    oauth_service: OAuthServiceDep,
) -> ProtectedResourceMetadata:
    """Return RFC 9728 OAuth 2.0 Protected Resource Metadata for /mcp."""
    return oauth_service.get_protected_resource_metadata()


@router.get("/.well-known/oauth-authorization-server")
async def oauth_authorization_server_metadata(
    oauth_service: OAuthServiceDep,
) -> AuthorizationServerMetadata:
    """Return RFC 8414 OAuth 2.0 Authorization Server Metadata."""
    return oauth_service.get_authorization_server_metadata()


# === B. Dynamic Client Registration (DCR) ===


@router.post(
    "/oauth/register",
    status_code=status.HTTP_201_CREATED,
)
async def register_oauth_client(
    payload: ClientRegistrationRequest,
    oauth_service: OAuthServiceDep,
) -> ClientRegistrationResponse:
    """Register a public PKCE OAuth 2.1 client dynamically."""
    return await oauth_service.register_client(payload)


# === C. Authorization & Login ===


@router.get("/oauth/authorize")
async def get_authorize_login(
    request: Request,
    oauth_service: OAuthServiceDep,
    response_type: Annotated[str, Query()] = "",
    client_id: Annotated[str, Query()] = "",
    redirect_uri: Annotated[str, Query()] = "",
    code_challenge: Annotated[str, Query()] = "",
    code_challenge_method: Annotated[str, Query()] = "",
    state: Annotated[str | None, Query()] = None,
    scope: Annotated[str | None, Query()] = None,
) -> Response:
    """Validate OAuth authorization query parameters and render the login page."""
    params = AuthorizeRequestDTO(
        response_type=response_type,
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        state=state,
        scope=scope,
    )
    client = await oauth_service.validate_authorize_request(params)

    csrf_token = generate_csrf_token()
    response = _render_oauth_login(
        request=request,
        context={
            "client_name": client.client_name,
            "client_id": client.client_id,
            "redirect_uri": params.redirect_uri,
            "code_challenge": params.code_challenge,
            "code_challenge_method": params.code_challenge_method,
            "state": params.state or "",
            "csrf_token": csrf_token,
            "error_message": None,
        },
        status_code=status.HTTP_200_OK,
    )
    _set_csrf_cookie(response, csrf_token)
    return response


@router.post("/oauth/authorize")
async def post_authorize_login(
    request: Request,
    oauth_service: OAuthServiceDep,
    username: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    client_id: Annotated[str, Form()] = "",
    redirect_uri: Annotated[str, Form()] = "",
    code_challenge: Annotated[str, Form()] = "",
    code_challenge_method: Annotated[str, Form()] = "S256",
    state: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
    oauth_csrf_token: Annotated[str | None, Cookie()] = None,
) -> Response:
    """Authenticate user credentials with CSRF validation and issue an auth code."""
    params = AuthorizeRequestDTO(
        response_type="code",
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        state=state or None,
    )
    client = await oauth_service.validate_authorize_request(params)

    if not verify_csrf_token(oauth_csrf_token, csrf_token):
        new_csrf = generate_csrf_token()
        response = _render_oauth_login(
            request=request,
            context={
                "client_name": client.client_name,
                "client_id": client.client_id,
                "redirect_uri": params.redirect_uri,
                "code_challenge": params.code_challenge,
                "code_challenge_method": params.code_challenge_method,
                "state": state,
                "csrf_token": new_csrf,
                "error_message": "Sesión de formulario inválida o expirada",
            },
            status_code=status.HTTP_403_FORBIDDEN,
        )
        _set_csrf_cookie(response, new_csrf)
        return response

    try:
        redirect_url = await oauth_service.authenticate_and_issue_code(
            username=username,
            password=password,
            params=params,
        )
    except UnauthorizedError:
        new_csrf = generate_csrf_token()
        response = _render_oauth_login(
            request=request,
            context={
                "client_name": client.client_name,
                "client_id": client.client_id,
                "redirect_uri": params.redirect_uri,
                "code_challenge": params.code_challenge,
                "code_challenge_method": params.code_challenge_method,
                "state": state,
                "csrf_token": new_csrf,
                "error_message": "Credenciales inválidas",
            },
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
        _set_csrf_cookie(response, new_csrf)
        return response

    redirect = RedirectResponse(
        url=redirect_url,
        status_code=status.HTTP_302_FOUND,
    )
    redirect.delete_cookie(key=_CSRF_COOKIE_NAME, path="/oauth/authorize")
    redirect.headers["Cache-Control"] = "no-store"
    redirect.headers["Pragma"] = "no-cache"
    return redirect


# === D. Token Exchange ===


@router.post("/oauth/token")
async def exchange_oauth_token(
    response: Response,
    oauth_service: OAuthServiceDep,
    grant_type: Annotated[str, Form()] = "",
    code: Annotated[str, Form()] = "",
    redirect_uri: Annotated[str, Form()] = "",
    client_id: Annotated[str, Form()] = "",
    code_verifier: Annotated[str, Form()] = "",
) -> TokenResponse:
    """Exchange a single-use PKCE authorization code for a signed HS256 JWT."""
    if not all([grant_type, code, redirect_uri, client_id, code_verifier]):
        raise OAuthProtocolError(
            "invalid_request",
            "Faltan parámetros obligatorios en /oauth/token",
        )

    payload = TokenRequestDTO(
        grant_type=grant_type,
        code=code,
        redirect_uri=redirect_uri,
        client_id=client_id,
        code_verifier=code_verifier,
    )
    token_response = await oauth_service.exchange_code_for_token(payload)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return token_response
