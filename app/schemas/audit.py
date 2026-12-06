from datetime import datetime
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field

AuditDecision = Literal["ALLOWED", "DENIED", "ERROR"]


class AuditLogCreateDTO(BaseModel):
    """Input DTO to record an MCP tool invocation or RBAC decision."""

    user_id: uuid.UUID | None = None
    username: str = Field(min_length=1, max_length=50)
    role: str = Field(min_length=1, max_length=20)
    tool_name: str = Field(min_length=1, max_length=60)
    target_ruc: str | None = Field(default=None, max_length=11)
    decision: AuditDecision
    detail: str | None = None


class AuditLogDTO(BaseModel):
    """Read-only DTO representing a persisted audit_logs entry."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: uuid.UUID | None = None
    username: str
    role: str
    tool_name: str
    target_ruc: str | None = None
    decision: AuditDecision
    detail: str | None = None
    created_at: datetime


class AuditStatsDTO(BaseModel):
    """Aggregate audit decision counts for dashboard KPIs."""

    allowed: int
    denied: int
    error: int


class AuditLogListResponse(BaseModel):
    """Read-only paginated response for GET /api/v1/audit-logs."""

    items: list[AuditLogDTO]
    total: int
    stats: AuditStatsDTO
