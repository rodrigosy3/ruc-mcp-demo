from datetime import date
import logging
import uuid

from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models import Ruc, User
from app.db.session import get_session_factory

logger = logging.getLogger(__name__)

_password_hasher = PasswordHash.recommended()

SAMPLE_RUC_DATA: dict[str, object] = {
    "ruc": "20601820111",
    "business_name": "SERVICIOS GENERALES SIHUES E.I.R.L.",
    "taxpayer_type": "E.I.R.L.",
    "status": "ACTIVO",
    "condition": "HABIDO",
    "start_date": date(2023, 3, 3),
    "department": "Ica",
    "source_notes": "Registro inicial de muestra cargado por seed",
    "extra_data": {},
}


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(plain_password)


async def seed_database(session: AsyncSession, settings: Settings) -> None:
    """Idempotently insert demo users and sample RUC using ON CONFLICT DO NOTHING."""
    demo_users = [
        ("viewer", settings.seed_viewer_password.get_secret_value(), "viewer"),
        ("operator", settings.seed_operator_password.get_secret_value(), "operator"),
        ("admin", settings.seed_admin_password.get_secret_value(), "admin"),
    ]

    try:
        # Insert demo users only if their username does not exist yet.
        for username, plain_password, role in demo_users:
            stmt = (
                pg_insert(User)
                .values(
                    id=uuid.uuid4(),
                    username=username,
                    password_hash=hash_password(plain_password),
                    role=role,
                    is_active=True,
                )
                .on_conflict_do_nothing(index_elements=["username"])
            )
            await session.execute(stmt)

        admin_id = await session.scalar(
            select(User.id).where(User.username == "admin")
        )

        # Insert real sample RUC only if it does not exist yet.
        ruc_stmt = (
            pg_insert(Ruc)
            .values(
                **SAMPLE_RUC_DATA,
                created_by=admin_id,
                updated_by=admin_id,
            )
            .on_conflict_do_nothing(index_elements=["ruc"])
        )
        await session.execute(ruc_stmt)

        await session.commit()
        logger.info("Database seed completed idempotently")
    except Exception:
        await session.rollback()
        logger.exception("Database seed failed; transaction rolled back")
        raise


async def run_seed() -> None:
    """Open a managed async session and run idempotent database seeding."""
    settings = get_settings()
    session_factory = get_session_factory()
    async with session_factory() as session:
        await seed_database(session, settings)
