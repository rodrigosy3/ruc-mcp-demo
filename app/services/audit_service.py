import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog
from app.repositories.audit_repository import AuditRepository
from app.schemas.audit import (
    AuditDecision,
    AuditLogDTO,
    AuditLogListResponse,
    AuditStatsDTO,
)

logger = logging.getLogger(__name__)


def _sanitize_target_ruc(target_ruc: str | None) -> str | None:
    """Keep target_ruc compatible with CHAR(11) without failing audit persistence."""
    if not target_ruc:
        return None
    cleaned = target_ruc.strip()
    if len(cleaned) == 11 and cleaned.isdigit():
        return cleaned
    return None


class AuditService:
    """Service responsible for recording and querying MCP audit trails."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        audit_repository: AuditRepository | None = None,
    ) -> None:
        self._session = session
        self._repo = audit_repository or AuditRepository(session)

    async def record_event(
        self,
        *,
        user_id: uuid.UUID | None,
        username: str,
        role: str,
        tool_name: str,
        decision: AuditDecision,
        target_ruc: str | None = None,
        detail: str | None = None,
        commit: bool = True,
    ) -> AuditLogDTO | None:
        """Persist an audit log entry, committing or flushing inside an active tx."""
        log = AuditLog(
            user_id=user_id,
            username=username[:50],
            role=role[:20],
            tool_name=tool_name[:60],
            target_ruc=_sanitize_target_ruc(target_ruc),
            decision=decision,
            detail=detail,
        )
        try:
            await self._repo.create(log)
            if commit:
                await self._session.commit()
        except Exception:
            if commit:
                await self._session.rollback()
            logger.exception("Failed to record audit log for tool=%s", tool_name)
            raise

        if log.id is None or log.created_at is None:
            return None
        return AuditLogDTO.model_validate(log)

    async def list_audit_logs(
        self,
        *,
        role: str | None = None,
        decision: str | None = None,
        tool_name: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AuditLogListResponse:
        """Return paginated audit logs and aggregate decision KPIs as DTOs."""
        items, total = await self._repo.list_logs(
            role=role,
            decision=decision,
            tool_name=tool_name,
            limit=limit,
            offset=offset,
        )
        allowed, denied, error = await self._repo.get_stats()
        return AuditLogListResponse(
            items=[AuditLogDTO.model_validate(item) for item in items],
            total=total,
            stats=AuditStatsDTO(allowed=allowed, denied=denied, error=error),
        )
