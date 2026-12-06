from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status as http_status
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.db.session import DbSessionDep
from app.schemas.audit import AuditLogListResponse
from app.schemas.ruc import RucCreateDTO, RucDetailDTO, RucListResponse
from app.services.audit_service import AuditService
from app.services.ruc_service import RucService

router = APIRouter(tags=["dashboard"])

_TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"


def get_ruc_service(session: DbSessionDep) -> RucService:
    """Provide request-scoped RucService for dashboard queries and manual RUC creation."""
    return RucService(session)


def get_audit_service(session: DbSessionDep) -> AuditService:
    """Provide request-scoped AuditService for read-only audit queries."""
    return AuditService(session)


RucServiceDep = Annotated[RucService, Depends(get_ruc_service)]
AuditServiceDep = Annotated[AuditService, Depends(get_audit_service)]


@router.get("/")
async def render_dashboard(request: Request) -> Response:
    """Render templates/dashboard.html when present, else a minimal read-only HTML shell."""
    template_file = _TEMPLATES_DIR / "dashboard.html"
    if template_file.is_file():
        templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
        return templates.TemplateResponse(
            request=request,
            name="dashboard.html",
            context={},
        )

    return HTMLResponse(
        content=(
            "<!doctype html>"
            '<html lang="es"><head><meta charset="utf-8">'
            "<title>RUC MCP Demo — Dashboard</title></head><body>"
            "<h1>RUC MCP Demo</h1>"
            "<p>API de solo lectura activa en <code>/api/v1/rucs</code> y "
            "<code>/api/v1/audit-logs</code>. Pendiente plantilla SSR del Handoff 05.</p>"
            "</body></html>"
        ),
        status_code=200,
    )


@router.get("/api/v1/rucs")
async def list_rucs(
    ruc_service: RucServiceDep,
    q: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RucListResponse:
    """Return read-only paginated RUC summaries and dashboard statistics."""
    return await ruc_service.list_rucs_for_dashboard(
        q=q,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/api/v1/rucs",
    status_code=http_status.HTTP_201_CREATED,
)
async def create_ruc(
    payload: RucCreateDTO,
    ruc_service: RucServiceDep,
) -> RucDetailDTO:
    """Register a new RUC manually from the dashboard without login or audit_logs."""
    return await ruc_service.create_ruc_from_dashboard(payload)


@router.get("/api/v1/rucs/{ruc}")
async def get_ruc_detail(
    ruc: str,
    ruc_service: RucServiceDep,
) -> RucDetailDTO:
    """Return full RUC detail DTO or 404 Not Found."""
    return await ruc_service.get_ruc_detail_for_dashboard(ruc)


@router.get("/api/v1/audit-logs")
async def list_audit_logs(
    audit_service: AuditServiceDep,
    role: Annotated[str | None, Query()] = None,
    decision: Annotated[str | None, Query()] = None,
    tool_name: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditLogListResponse:
    """Return read-only paginated audit logs and decision KPIs."""
    return await audit_service.list_audit_logs(
        role=role,
        decision=decision,
        tool_name=tool_name,
        limit=limit,
        offset=offset,
    )
