from datetime import datetime, timezone
import logging
from typing import Any

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError, ValidationError
from app.core.security import AuthenticatedUser
from app.db.models import Ruc
from app.mcp.rbac import is_tool_allowed
from app.repositories.ruc_repository import RucRepository
from app.schemas.ruc import (
    RucCreateDTO,
    RucDetailDTO,
    RucListResponse,
    RucStatsDTO,
    RucSummaryDTO,
    RucUpdateDTO,
    validate_sunat_ruc,
)
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)

_DUPLICATE_AUDIT_DETAIL = (
    "Duplicado: RUC ya registrado; requiere confirmación para update_ruc"
)
_DUPLICATE_RESPONSE_MESSAGE = (
    "El RUC ya existe en la base de datos. Muestra los datos actuales al usuario "
    "y solicita confirmación explícita antes de usar update_ruc."
)
_DASHBOARD_DUPLICATE_MESSAGE = (
    "El RUC ya existe en la base de datos. No se permite sobrescribir desde el alta manual."
)


def _loaded_relationship_username(record: Ruc, attr_name: str) -> str | None:
    """Read username from an already-loaded relationship without triggering async lazy load."""
    state = sa_inspect(record, raiseerr=False)
    if state is not None and attr_name in state.unloaded:
        return None
    related = record.__dict__.get(attr_name)
    return related.username if related is not None else None


def _to_detail_dto(
    record: Ruc,
    *,
    created_by_username_override: str | None = None,
    updated_by_username_override: str | None = None,
) -> RucDetailDTO:
    """Convert a Ruc ORM model into a public RucDetailDTO without leaking ORM state."""
    created_by_username = (
        created_by_username_override
        if created_by_username_override is not None
        else _loaded_relationship_username(record, "creator")
    )
    updated_by_username = (
        updated_by_username_override
        if updated_by_username_override is not None
        else _loaded_relationship_username(record, "updater")
    )
    now = datetime.now(timezone.utc)
    return RucDetailDTO(
        ruc=record.ruc,
        business_name=record.business_name,
        trade_name=record.trade_name,
        taxpayer_type=record.taxpayer_type,
        status=record.status,
        condition=record.condition,
        start_date=record.start_date,
        fiscal_address=record.fiscal_address,
        department=record.department,
        province=record.province,
        district=record.district,
        economic_activity=record.economic_activity,
        source_notes=record.source_notes,
        extra_data=dict(record.extra_data or {}),
        created_by_username=created_by_username,
        updated_by_username=updated_by_username,
        created_at=record.created_at or now,
        updated_at=record.updated_at or now,
    )


class RucService:
    """Business logic for SUNAT RUC management, RBAC enforcement, and dashboard reads."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        ruc_repository: RucRepository | None = None,
        audit_service: AuditService | None = None,
    ) -> None:
        self._session = session
        self._ruc_repo = ruc_repository or RucRepository(session)
        self._audit = audit_service or AuditService(session)

    # === Dashboard Read-Only Methods (No Auth Required) ===

    async def list_rucs_for_dashboard(
        self,
        *,
        q: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> RucListResponse:
        """Return paginated RUC summary DTOs and aggregate stats for the dashboard."""
        items, total = await self._ruc_repo.search(
            query=q,
            status=status,
            limit=limit,
            offset=offset,
        )
        total_rucs, active_rucs = await self._ruc_repo.get_stats()
        return RucListResponse(
            items=[RucSummaryDTO.model_validate(item) for item in items],
            total=total,
            stats=RucStatsDTO(total_rucs=total_rucs, active_rucs=active_rucs),
        )

    async def get_ruc_detail_for_dashboard(self, ruc: str) -> RucDetailDTO:
        """Return full RucDetailDTO for a single RUC or raise NotFoundError."""
        record = await self._ruc_repo.get_by_ruc(ruc.strip())
        if record is None:
            raise NotFoundError("RUC no encontrado")
        return _to_detail_dto(record)

    async def create_ruc_from_dashboard(self, payload: RucCreateDTO) -> RucDetailDTO:
        """Create a RUC manually from the demo dashboard without auth or audit_logs."""
        existing = await self._ruc_repo.get_by_ruc(payload.ruc)
        if existing is not None:
            raise ConflictError(
                _DASHBOARD_DUPLICATE_MESSAGE,
                details={"existing_record": _to_detail_dto(existing).model_dump(mode="json")},
            )

        now = datetime.now(timezone.utc)
        record = Ruc(
            ruc=payload.ruc,
            business_name=payload.business_name,
            trade_name=payload.trade_name,
            taxpayer_type=payload.taxpayer_type,
            status=payload.status,
            condition=payload.condition,
            start_date=payload.start_date,
            fiscal_address=payload.fiscal_address,
            department=payload.department,
            province=payload.province,
            district=payload.district,
            economic_activity=payload.economic_activity,
            source_notes=payload.source_notes,
            extra_data=dict(payload.extra_data),
            created_by=None,
            updated_by=None,
            created_at=now,
            updated_at=now,
        )

        try:
            await self._ruc_repo.create(record)
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            logger.warning("Duplicate RUC race detected during dashboard create for %s", payload.ruc)
            existing_after_race = await self._ruc_repo.get_by_ruc(payload.ruc)
            details = (
                {"existing_record": _to_detail_dto(existing_after_race).model_dump(mode="json")}
                if existing_after_race is not None
                else None
            )
            raise ConflictError(_DASHBOARD_DUPLICATE_MESSAGE, details=details) from exc
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to create RUC %s from dashboard", payload.ruc)
            raise

        return _to_detail_dto(record)

    # === RBAC Layer 2 Guard + Audit Helper ===

    async def _enforce_rbac(
        self,
        user: AuthenticatedUser,
        tool_name: str,
        target_ruc: str | None = None,
    ) -> None:
        if not is_tool_allowed(user.role, tool_name):
            detail = (
                f"RBAC denegado: el rol '{user.role}' no tiene permiso para '{tool_name}'"
            )
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name=tool_name,
                target_ruc=target_ruc,
                decision="DENIED",
                detail=detail,
                commit=True,
            )
            raise ForbiddenError(detail)

    # === MCP Tool Operations (Double-Layer RBAC + Audited) ===

    async def mcp_get_ruc(
        self,
        user: AuthenticatedUser,
        ruc: str,
    ) -> dict[str, Any]:
        """Validate SUNAT modulo-11 RUC, fetch detail, and record ALLOWED."""
        await self._enforce_rbac(user, "get_ruc", target_ruc=ruc)

        try:
            validated_ruc = validate_sunat_ruc(ruc)
        except ValueError as exc:
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="get_ruc",
                target_ruc=ruc,
                decision="ERROR",
                detail=f"RUC inválido ({ruc}): {exc}",
                commit=True,
            )
            raise ValidationError(str(exc)) from exc

        record = await self._ruc_repo.get_by_ruc(validated_ruc)
        if record is None:
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="get_ruc",
                target_ruc=validated_ruc,
                decision="ALLOWED",
                detail="Consulta ejecutada: RUC no encontrado",
                commit=True,
            )
            return {"status": "NOT_FOUND", "ruc": validated_ruc}

        await self._audit.record_event(
            user_id=user.id,
            username=user.username,
            role=user.role,
            tool_name="get_ruc",
            target_ruc=validated_ruc,
            decision="ALLOWED",
            detail="Consulta de RUC exitosa",
            commit=True,
        )
        return _to_detail_dto(record).model_dump(mode="json")

    async def mcp_search_rucs(
        self,
        user: AuthenticatedUser,
        *,
        query: str | None = None,
        status: str | None = None,
        department: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Search RUCs with bounded limit (1..50) and record ALLOWED."""
        await self._enforce_rbac(user, "search_rucs")

        if limit < 1 or limit > 50:
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="search_rucs",
                decision="ERROR",
                detail=f"Parámetro limit fuera de rango (1..50): {limit}",
                commit=True,
            )
            raise ValidationError("El parámetro limit debe estar entre 1 y 50")

        items, total = await self._ruc_repo.search(
            query=query,
            status=status,
            department=department,
            limit=limit,
            offset=0,
        )
        summaries = [
            RucSummaryDTO.model_validate(item).model_dump(mode="json")
            for item in items
        ]

        await self._audit.record_event(
            user_id=user.id,
            username=user.username,
            role=user.role,
            tool_name="search_rucs",
            decision="ALLOWED",
            detail=f"Búsqueda ejecutada (query={query!r}, status={status!r}, department={department!r}, resultados={len(summaries)}/{total})",
            commit=True,
        )
        return {"items": summaries, "total": total}

    async def mcp_create_ruc(
        self,
        user: AuthenticatedUser,
        payload: RucCreateDTO,
    ) -> dict[str, Any]:
        """Create a new RUC enforcing anti-overwrite protection and atomic audit logging."""
        await self._enforce_rbac(user, "create_ruc", target_ruc=payload.ruc)

        existing = await self._ruc_repo.get_by_ruc(payload.ruc)
        if existing is not None:
            existing_dto = _to_detail_dto(existing).model_dump(mode="json")
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="create_ruc",
                target_ruc=payload.ruc,
                decision="DENIED",
                detail=_DUPLICATE_AUDIT_DETAIL,
                commit=True,
            )
            return {
                "status": "CONFLICT_EXISTS",
                "message": _DUPLICATE_RESPONSE_MESSAGE,
                "existing_record": existing_dto,
            }

        now = datetime.now(timezone.utc)
        record = Ruc(
            ruc=payload.ruc,
            business_name=payload.business_name,
            trade_name=payload.trade_name,
            taxpayer_type=payload.taxpayer_type,
            status=payload.status,
            condition=payload.condition,
            start_date=payload.start_date,
            fiscal_address=payload.fiscal_address,
            department=payload.department,
            province=payload.province,
            district=payload.district,
            economic_activity=payload.economic_activity,
            source_notes=payload.source_notes,
            extra_data=dict(payload.extra_data),
            created_by=user.id,
            updated_by=user.id,
            created_at=now,
            updated_at=now,
        )

        try:
            await self._ruc_repo.create(record)
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="create_ruc",
                target_ruc=payload.ruc,
                decision="ALLOWED",
                detail=f"RUC creado: {payload.business_name}",
                commit=False,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to create RUC %s", payload.ruc)
            raise

        return _to_detail_dto(
            record,
            created_by_username_override=user.username,
            updated_by_username_override=user.username,
        ).model_dump(mode="json")

    async def mcp_update_ruc(
        self,
        user: AuthenticatedUser,
        ruc: str,
        payload: RucUpdateDTO,
    ) -> dict[str, Any]:
        """Partially update an existing RUC (merging extra_data) with atomic audit."""
        await self._enforce_rbac(user, "update_ruc", target_ruc=ruc)

        try:
            validated_ruc = validate_sunat_ruc(ruc)
        except ValueError as exc:
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="update_ruc",
                target_ruc=ruc,
                decision="ERROR",
                detail=f"RUC inválido ({ruc}): {exc}",
                commit=True,
            )
            raise ValidationError(str(exc)) from exc

        updates = payload.provided_fields()
        if not updates:
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="update_ruc",
                target_ruc=validated_ruc,
                decision="ERROR",
                detail="Solicitud de actualización sin campos enviados",
                commit=True,
            )
            raise ValidationError("Debe enviar al menos un campo para actualizar el RUC")

        record = await self._ruc_repo.get_by_ruc(validated_ruc)
        if record is None:
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="update_ruc",
                target_ruc=validated_ruc,
                decision="ERROR",
                detail="Intento de actualización sobre RUC inexistente",
                commit=True,
            )
            return {"status": "NOT_FOUND", "ruc": validated_ruc}

        try:
            for field_name, field_value in updates.items():
                if field_name == "extra_data":
                    merged_extra = dict(record.extra_data or {})
                    merged_extra.update(field_value)
                    record.extra_data = merged_extra
                else:
                    setattr(record, field_name, field_value)

            record.updated_by = user.id
            record.updated_at = datetime.now(timezone.utc)
            await self._ruc_repo.update(record)

            changed_keys = ", ".join(sorted(updates.keys()))
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="update_ruc",
                target_ruc=validated_ruc,
                decision="ALLOWED",
                detail=f"RUC actualizado (campos: {changed_keys})",
                commit=False,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to update RUC %s", validated_ruc)
            raise

        return _to_detail_dto(
            record,
            updated_by_username_override=user.username,
        ).model_dump(mode="json")

    async def mcp_delete_ruc(
        self,
        user: AuthenticatedUser,
        ruc: str,
        reason: str,
    ) -> dict[str, Any]:
        """Delete an existing RUC (admin only) requiring an audit reason >= 5 chars."""
        await self._enforce_rbac(user, "delete_ruc", target_ruc=ruc)

        try:
            validated_ruc = validate_sunat_ruc(ruc)
        except ValueError as exc:
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="delete_ruc",
                target_ruc=ruc,
                decision="ERROR",
                detail=f"RUC inválido ({ruc}): {exc}",
                commit=True,
            )
            raise ValidationError(str(exc)) from exc

        cleaned_reason = (reason or "").strip()
        if len(cleaned_reason) < 5:
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="delete_ruc",
                target_ruc=validated_ruc,
                decision="ERROR",
                detail="Motivo de eliminación ausente o menor a 5 caracteres",
                commit=True,
            )
            raise ValidationError("El motivo (reason) es obligatorio y debe tener al menos 5 caracteres")

        record = await self._ruc_repo.get_by_ruc(validated_ruc)
        if record is None:
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="delete_ruc",
                target_ruc=validated_ruc,
                decision="ERROR",
                detail="Intento de eliminación sobre RUC inexistente",
                commit=True,
            )
            return {"status": "NOT_FOUND", "ruc": validated_ruc}

        try:
            await self._ruc_repo.delete(record)
            await self._audit.record_event(
                user_id=user.id,
                username=user.username,
                role=user.role,
                tool_name="delete_ruc",
                target_ruc=validated_ruc,
                decision="ALLOWED",
                detail=cleaned_reason,
                commit=False,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.exception("Failed to delete RUC %s", validated_ruc)
            raise

        return {"status": "DELETED", "ruc": validated_ruc}
