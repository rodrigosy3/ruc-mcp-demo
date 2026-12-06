from contextvars import ContextVar
import json
import logging
from typing import Any

from mcp import types
from mcp.server import MCPServer
from mcp.server.context import CallNext, HandlerResult, ServerRequestContext
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import ValidationError as PydanticValidationError
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import Settings, get_settings
from app.core.exceptions import ForbiddenError, UnauthorizedError, ValidationError
from app.core.security import AuthenticatedUser, verify_bearer_token
from app.db.session import get_session_factory
from app.mcp.rbac import allowed_tools_for_role, is_tool_allowed
from app.schemas.ruc import RucCreateDTO, RucUpdateDTO
from app.services.audit_service import AuditService
from app.services.ruc_service import RucService

logger = logging.getLogger(__name__)

_current_mcp_user: ContextVar[AuthenticatedUser | None] = ContextVar(
    "current_mcp_user",
    default=None,
)


def get_current_mcp_user() -> AuthenticatedUser:
    """Return the authenticated user bound to the current MCP HTTP request."""
    user = _current_mcp_user.get()
    if user is None:
        raise UnauthorizedError("Token de acceso Bearer requerido")
    return user


def _extract_bearer_token(scope: Scope) -> str | None:
    """Extract Bearer token from raw ASGI headers."""
    for raw_name, raw_value in scope.get("headers", []):
        if raw_name.lower() == b"authorization":
            value = raw_value.decode("latin-1").strip()
            parts = value.split(" ", 1)
            if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
                return parts[1].strip()
            return None
    return None


class McpBearerAuthASGI:
    """ASGI wrapper enforcing OAuth 2.1 Bearer JWT on /mcp with RFC 9728 WWW-Authenticate."""

    def __init__(
        self,
        inner_app: ASGIApp,
        *,
        settings: Settings | None = None,
    ) -> None:
        self._inner = inner_app
        self._settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._inner(scope, receive, send)
            return

        cfg = self._settings or get_settings()
        token = _extract_bearer_token(scope)
        if not token:
            await self._send_unauthorized(scope, receive, send, cfg)
            return

        try:
            user = verify_bearer_token(token, settings=cfg)
        except UnauthorizedError:
            await self._send_unauthorized(scope, receive, send, cfg)
            return

        ctx_token = _current_mcp_user.set(user)
        try:
            await self._inner(scope, receive, send)
        finally:
            _current_mcp_user.reset(ctx_token)

    async def _send_unauthorized(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        cfg: Settings,
    ) -> None:
        response = JSONResponse(
            status_code=401,
            content={
                "error": "unauthorized",
                "message": "Se requiere un token Bearer OAuth 2.1 válido para acceder a /mcp",
            },
            headers={
                "WWW-Authenticate": (
                    f'Bearer resource_metadata="{cfg.base_url}/.well-known/oauth-protected-resource"'
                ),
                "Cache-Control": "no-store",
            },
        )
        await response(scope, receive, send)


async def _rbac_mcp_middleware(
    ctx: ServerRequestContext[Any, Any],
    call_next: CallNext,
) -> HandlerResult:
    """Double-layer MCP RBAC middleware: filters tools/list and enforces tools/call."""
    if ctx.method == "tools/list":
        result = await call_next(ctx)
        user = get_current_mcp_user()
        allowed = allowed_tools_for_role(user.role)
        if isinstance(result, dict) and isinstance(result.get("tools"), list):
            filtered = [
                tool
                for tool in result["tools"]
                if isinstance(tool, dict) and tool.get("name") in allowed
            ]
            return {**result, "tools": filtered}
        if isinstance(result, types.ListToolsResult):
            filtered_tools = [tool for tool in result.tools if tool.name in allowed]
            return types.ListToolsResult(tools=filtered_tools)
        return result

    if ctx.method == "tools/call":
        user = get_current_mcp_user()
        raw_params = ctx.params if isinstance(ctx.params, dict) else {}
        tool_name = str(raw_params.get("name") or "")
        raw_args = raw_params.get("arguments")
        target_ruc = raw_args.get("ruc") if isinstance(raw_args, dict) else None

        if tool_name and not is_tool_allowed(user.role, tool_name):
            detail = (
                f"RBAC denegado: el rol '{user.role}' no tiene permisos para '{tool_name}'"
            )
            async with get_session_factory()() as session:
                audit_service = AuditService(session)
                await audit_service.record_event(
                    user_id=user.id,
                    username=user.username,
                    role=user.role,
                    tool_name=tool_name,
                    target_ruc=str(target_ruc) if target_ruc is not None else None,
                    decision="DENIED",
                    detail=detail,
                    commit=True,
                )

            payload = {
                "status": "FORBIDDEN",
                "error": "FORBIDDEN",
                "tool": tool_name,
                "role": user.role,
                "message": detail,
            }
            return {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(payload, ensure_ascii=False),
                    }
                ],
                "structuredContent": payload,
            }

    return await call_next(ctx)


def _format_validation_error(exc: PydanticValidationError) -> str:
    """Format concise human-readable validation messages from Pydantic errors."""
    messages = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", []))
        msg = err.get("msg", "Valor inválido")
        messages.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(messages)


def create_mcp_server() -> tuple[MCPServer[Any], StreamableHTTPSessionManager, ASGIApp]:
    """Create the MCPServer with 5 RBAC-protected SUNAT RUC tools and Streamable HTTP ASGI."""
    server = MCPServer(
        name="ruc-mcp-demo",
        title="RUC SUNAT MCP Server",
        description=(
            "Servidor MCP remoto con OAuth 2.1, RBAC en doble capa, validación SUNAT "
            "módulo 11 y auditoría persistente."
        ),
        instructions=(
            "Usa create_ruc para registrar un RUC nuevo; si devuelve CONFLICT_EXISTS, "
            "muestra existing_record al usuario y solicita confirmación explícita antes "
            "de llamar a update_ruc."
        ),
        version="0.1.0",
        middleware=[_rbac_mcp_middleware],
    )

    @server.tool(
        name="get_ruc",
        description="Consulta un registro de RUC peruano validado por módulo 11 de SUNAT.",
        annotations=types.ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def get_ruc(ruc: str) -> dict[str, Any]:
        """Fetch full RUC detail by 11-digit SUNAT RUC number."""
        user = get_current_mcp_user()
        async with get_session_factory()() as session:
            service = RucService(session)
            try:
                return await service.mcp_get_ruc(user, ruc)
            except ValidationError as exc:
                return {"status": "VALIDATION_ERROR", "message": exc.message}
            except ForbiddenError as exc:
                return {"status": "FORBIDDEN", "message": exc.message}

    @server.tool(
        name="search_rucs",
        description=(
            "Busca RUCs por razón social, nombre comercial o número de RUC, "
            "con filtros opcionales de estado y departamento (limit entre 1 y 50)."
        ),
        annotations=types.ToolAnnotations(
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def search_rucs(
        query: str | None = None,
        status: str | None = None,
        department: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Search RUCs by text, status, and department."""
        user = get_current_mcp_user()
        async with get_session_factory()() as session:
            service = RucService(session)
            try:
                return await service.mcp_search_rucs(
                    user,
                    query=query,
                    status=status,
                    department=department,
                    limit=limit,
                )
            except ValidationError as exc:
                return {"status": "VALIDATION_ERROR", "message": exc.message}
            except ForbiddenError as exc:
                return {"status": "FORBIDDEN", "message": exc.message}

    @server.tool(
        name="create_ruc",
        description=(
            "Registra un nuevo RUC validado por módulo 11 de SUNAT. "
            "Si el RUC ya existe, rechaza la sobrescritura devolviendo CONFLICT_EXISTS y existing_record."
        ),
        annotations=types.ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def create_ruc(
        ruc: str,
        business_name: str,
        taxpayer_type: str,
        status: str,
        condition: str,
        trade_name: str | None = None,
        start_date: str | None = None,
        fiscal_address: str | None = None,
        department: str | None = None,
        province: str | None = None,
        district: str | None = None,
        economic_activity: str | None = None,
        source_notes: str | None = None,
        extra_data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a new SUNAT RUC record with duplicate protection."""
        user = get_current_mcp_user()
        async with get_session_factory()() as session:
            audit_service = AuditService(session)
            try:
                dto = RucCreateDTO(
                    ruc=ruc,
                    business_name=business_name,
                    taxpayer_type=taxpayer_type,
                    status=status,
                    condition=condition,
                    trade_name=trade_name,
                    start_date=start_date,  # type: ignore[arg-type]
                    fiscal_address=fiscal_address,
                    department=department,
                    province=province,
                    district=district,
                    economic_activity=economic_activity,
                    source_notes=source_notes,
                    extra_data=extra_data or {},
                )
            except PydanticValidationError as exc:
                msg = _format_validation_error(exc)
                await audit_service.record_event(
                    user_id=user.id,
                    username=user.username,
                    role=user.role,
                    tool_name="create_ruc",
                    target_ruc=ruc,
                    decision="ERROR",
                    detail=f"Validación fallida en create_ruc: {msg}",
                    commit=True,
                )
                return {"status": "VALIDATION_ERROR", "message": msg}

            service = RucService(session, audit_service=audit_service)
            try:
                return await service.mcp_create_ruc(user, dto)
            except ValidationError as exc:
                return {"status": "VALIDATION_ERROR", "message": exc.message}
            except ForbiddenError as exc:
                return {"status": "FORBIDDEN", "message": exc.message}

    @server.tool(
        name="update_ruc",
        description=(
            "Actualiza parcialmente un RUC existente tras confirmación del usuario. "
            "Fusiona claves nuevas dentro de extra_data sin perder las existentes."
        ),
        annotations=types.ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def update_ruc(
        ruc: str,
        business_name: str | None = None,
        trade_name: str | None = None,
        taxpayer_type: str | None = None,
        status: str | None = None,
        condition: str | None = None,
        start_date: str | None = None,
        fiscal_address: str | None = None,
        department: str | None = None,
        province: str | None = None,
        district: str | None = None,
        economic_activity: str | None = None,
        source_notes: str | None = None,
        extra_data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Update supplied fields of an existing SUNAT RUC record."""
        user = get_current_mcp_user()
        raw_fields = {
            "business_name": business_name,
            "trade_name": trade_name,
            "taxpayer_type": taxpayer_type,
            "status": status,
            "condition": condition,
            "start_date": start_date,
            "fiscal_address": fiscal_address,
            "department": department,
            "province": province,
            "district": district,
            "economic_activity": economic_activity,
            "source_notes": source_notes,
            "extra_data": extra_data,
        }
        supplied = {k: v for k, v in raw_fields.items() if v is not None}

        async with get_session_factory()() as session:
            audit_service = AuditService(session)
            try:
                dto = RucUpdateDTO(**supplied)
            except PydanticValidationError as exc:
                msg = _format_validation_error(exc)
                await audit_service.record_event(
                    user_id=user.id,
                    username=user.username,
                    role=user.role,
                    tool_name="update_ruc",
                    target_ruc=ruc,
                    decision="ERROR",
                    detail=f"Validación fallida en update_ruc: {msg}",
                    commit=True,
                )
                return {"status": "VALIDATION_ERROR", "message": msg}

            service = RucService(session, audit_service=audit_service)
            try:
                return await service.mcp_update_ruc(user, ruc, dto)
            except ValidationError as exc:
                return {"status": "VALIDATION_ERROR", "message": exc.message}
            except ForbiddenError as exc:
                return {"status": "FORBIDDEN", "message": exc.message}

    @server.tool(
        name="delete_ruc",
        description=(
            "Elimina permanentemente un registro de RUC (solo rol admin). "
            "Requiere un motivo (reason) obligatorio de al menos 5 caracteres para auditoría."
        ),
        annotations=types.ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def delete_ruc(ruc: str, reason: str) -> dict[str, Any]:
        """Delete an existing RUC record (admin only) with mandatory audit reason."""
        user = get_current_mcp_user()
        async with get_session_factory()() as session:
            service = RucService(session)
            try:
                return await service.mcp_delete_ruc(user, ruc, reason)
            except ValidationError as exc:
                return {"status": "VALIDATION_ERROR", "message": exc.message}
            except ForbiddenError as exc:
                return {"status": "FORBIDDEN", "message": exc.message}

    # Initialize the SDK's StreamableHTTPSessionManager in stateless JSON mode for Railway/remote clients.
    server.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False,
        ),
    )
    session_manager = server.session_manager
    asgi_app: ASGIApp = McpBearerAuthASGI(StreamableHTTPASGIApp(session_manager))
    return server, session_manager, asgi_app
