from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import OAuthAuthCode, OAuthClient


class OAuthRepository:
    """Data access layer for OAuth 2.1 clients and authorization codes."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_client(self, client: OAuthClient) -> OAuthClient:
        """Persist a new dynamically registered OAuth client."""
        self._session.add(client)
        await self._session.flush()
        return client

    async def get_client_by_id(self, client_id: str) -> OAuthClient | None:
        """Fetch an OAuth client by client_id."""
        stmt = select(OAuthClient).where(OAuthClient.client_id == client_id)
        return await self._session.scalar(stmt)

    async def create_auth_code(self, auth_code: OAuthAuthCode) -> OAuthAuthCode:
        """Persist a new short-lived PKCE authorization code."""
        self._session.add(auth_code)
        await self._session.flush()
        return auth_code

    async def get_auth_code_for_update(self, code: str) -> OAuthAuthCode | None:
        """Lock and fetch an authorization code row to prevent replay races."""
        stmt = (
            select(OAuthAuthCode)
            .where(OAuthAuthCode.code == code)
            .with_for_update()
        )
        return await self._session.scalar(stmt)

    async def mark_auth_code_used(self, auth_code: OAuthAuthCode) -> None:
        """Mark an authorization code as consumed within the active transaction."""
        auth_code.used = True
        await self._session.flush()
