from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from app.db.session import DbSessionDep, check_database_health

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Typed healthcheck response DTO."""

    status: Literal["ok", "degraded"]
    database: Literal["connected", "unreachable"]


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={
        status.HTTP_200_OK: {"model": HealthResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse},
    },
)
async def health_check(
    session: DbSessionDep,
    response: Response,
) -> HealthResponse:
    """Verify PostgreSQL connectivity and report application health."""
    is_healthy = await check_database_health(session)
    if is_healthy:
        return HealthResponse(status="ok", database="connected")

    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(status="degraded", database="unreachable")
