import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User


class UserRepository:
    """Data access layer for application users."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_username(self, username: str) -> User | None:
        """Fetch a user by exact username."""
        stmt = select(User).where(User.username == username)
        return await self._session.scalar(stmt)

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        """Fetch a user by primary UUID."""
        stmt = select(User).where(User.id == user_id)
        return await self._session.scalar(stmt)
