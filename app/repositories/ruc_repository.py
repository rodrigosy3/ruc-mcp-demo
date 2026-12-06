from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Ruc


class RucRepository:
    """Data access layer for SUNAT RUC taxpayer records."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_ruc(self, ruc: str) -> Ruc | None:
        """Fetch a single RUC record with creator and updater user relations."""
        stmt = (
            select(Ruc)
            .options(selectinload(Ruc.creator), selectinload(Ruc.updater))
            .where(Ruc.ruc == ruc)
        )
        return await self._session.scalar(stmt)

    async def search(
        self,
        *,
        query: str | None = None,
        status: str | None = None,
        department: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Ruc], int]:
        """Search RUC records by text, status, and department with total count."""
        filters = []
        if query and query.strip():
            pattern = f"%{query.strip()}%"
            filters.append(
                or_(
                    Ruc.ruc.ilike(pattern),
                    Ruc.business_name.ilike(pattern),
                    Ruc.trade_name.ilike(pattern),
                )
            )
        if status and status.strip():
            filters.append(func.upper(Ruc.status) == status.strip().upper())
        if department and department.strip():
            filters.append(Ruc.department.ilike(f"%{department.strip()}%"))

        count_stmt = select(func.count()).select_from(Ruc).where(*filters)
        total = int(await self._session.scalar(count_stmt) or 0)

        items_stmt = (
            select(Ruc)
            .where(*filters)
            .order_by(Ruc.updated_at.desc(), Ruc.ruc.asc())
            .limit(limit)
            .offset(offset)
        )
        items = list((await self._session.scalars(items_stmt)).all())
        return items, total

    async def get_stats(self) -> tuple[int, int]:
        """Return (total_rucs, active_rucs) aggregate counts."""
        stmt = select(
            func.count(Ruc.ruc),
            func.count(Ruc.ruc).filter(func.upper(Ruc.status) == "ACTIVO"),
        )
        row = (await self._session.execute(stmt)).one()
        return int(row[0] or 0), int(row[1] or 0)

    async def create(self, ruc_record: Ruc) -> Ruc:
        """Persist a new RUC record in the active transaction."""
        self._session.add(ruc_record)
        await self._session.flush()
        return ruc_record

    async def update(self, ruc_record: Ruc) -> Ruc:
        """Flush updates to an existing RUC record in the active transaction."""
        await self._session.flush()
        return ruc_record

    async def delete(self, ruc_record: Ruc) -> None:
        """Delete an existing RUC record in the active transaction."""
        await self._session.delete(ruc_record)
        await self._session.flush()
