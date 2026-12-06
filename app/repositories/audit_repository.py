from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog


class AuditRepository:
    """Data access layer for immutable MCP audit logs."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, log: AuditLog) -> AuditLog:
        """Insert a new audit_logs entry and flush it."""
        self._session.add(log)
        await self._session.flush()
        return log

    async def list_logs(
        self,
        *,
        role: str | None = None,
        decision: str | None = None,
        tool_name: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditLog], int]:
        """List audit logs ordered newest-first with optional filters and total count."""
        filters = []
        if role and role.strip():
            filters.append(AuditLog.role == role.strip().lower())
        if decision and decision.strip():
            filters.append(AuditLog.decision == decision.strip().upper())
        if tool_name and tool_name.strip():
            filters.append(AuditLog.tool_name == tool_name.strip())

        count_stmt = select(func.count()).select_from(AuditLog).where(*filters)
        total = int(await self._session.scalar(count_stmt) or 0)

        items_stmt = (
            select(AuditLog)
            .where(*filters)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list((await self._session.scalars(items_stmt)).all())
        return items, total

    async def get_stats(self) -> tuple[int, int, int]:
        """Return (allowed, denied, error) aggregate decision counts."""
        stmt = select(
            func.count(AuditLog.id).filter(AuditLog.decision == "ALLOWED"),
            func.count(AuditLog.id).filter(AuditLog.decision == "DENIED"),
            func.count(AuditLog.id).filter(AuditLog.decision == "ERROR"),
        )
        row = (await self._session.execute(stmt)).one()
        return int(row[0] or 0), int(row[1] or 0), int(row[2] or 0)
