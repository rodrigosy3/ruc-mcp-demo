# Handoff 08 — Endpoint y Servicio de Alta Manual de RUC en Dashboard

- **Rol asignado:** `backend`
- **Dependencias previas:** Handoffs `01` al `04` completados (`RucCreateDTO`, `RucDetailDTO`, `RucRepository`, `ConflictError` ya existen).
- **Archivos dentro de alcance:** `app/services/ruc_service.py`, `app/api/dashboard_routes.py`, `tests/unit/test_dashboard_create_ruc.py`, `docs/STATE.md`.

## 1. Objetivo
Exponer el alta manual de registros RUC desde el Dashboard web mediante `POST /api/v1/rucs`, aplicando la validación estricta `RucCreateDTO` + módulo 11 SUNAT y protección contra duplicados (`409 Conflict`), sin requerir autenticación ni generar registros en `audit_logs` (ADR-004).

## 2. Contrato de Servicio (`app/services/ruc_service.py`)
Agregar método público en `RucService`:
```python
async def create_ruc_from_dashboard(self, payload: RucCreateDTO) -> RucDetailDTO:
```
- **Reglas obligatorias:**
  1. No invoca `_enforce_rbac` ni `self._audit.record_event(...)` (no escribe en `audit_logs`).
  2. Verifica existencia previa con `await self._ruc_repo.get_by_ruc(payload.ruc)`.
  3. Si el RUC ya existe: lanza `ConflictError` (de `app.core.exceptions`) con:
     - `message`: `"El RUC ya existe en la base de datos. No se permite sobrescribir desde el alta manual."`
     - `details`: `{"existing_record": _to_detail_dto(existing).model_dump(mode="json")}`
  4. Si no existe: instancia `Ruc(...)` con todos los campos de `payload`, `extra_data=dict(payload.extra_data)`, `created_by=None`, `updated_by=None`, `created_at=now`, `updated_at=now` (`datetime.now(timezone.utc)`).
  5. Persiste con `await self._ruc_repo.create(record)` y `await self._session.commit()`, haciendo `await self._session.rollback()` y re-lanzando ante cualquier error de BD (si ocurre `IntegrityError` por condición de carrera en clave primaria, traducir a `ConflictError` tras `rollback`).
  6. Retorna `_to_detail_dto(record)`.

## 3. Contrato HTTP (`app/api/dashboard_routes.py`)
Agregar ruta en `router`:
- **Método y ruta:** `POST /api/v1/rucs`
- **Status code de éxito:** `201 Created` (`status.HTTP_201_CREATED`)
- **Entrada (JSON body):** `RucCreateDTO`
  - Obligatorios: `ruc` (11 dígitos, prefijo `10`/`15`/`17`/`20`, Mod-11), `business_name`, `taxpayer_type`, `status`, `condition`.
  - Opcionales: `trade_name`, `start_date` (`YYYY-MM-DD` o `null`), `fiscal_address`, `department`, `province`, `district`, `economic_activity`, `source_notes`, `extra_data` (`dict`, default `{}`).
- **Salida `201 Created`:** `RucDetailDTO` (JSON completo, con `created_by_username: null` y `updated_by_username: null`).
- **Errores esperados (vía `register_exception_handlers` en `app/core/exceptions.py`):**
  - `422 Unprocessable Content`: `{"error": "validation_error", "message": "Invalid request parameters", "details": [...]}` cuando falla Pydantic o el dígito verificador SUNAT Mod-11.
  - `409 Conflict`: `{"error": "conflict", "message": "...", "details": {"existing_record": {...}}}` cuando el RUC ya existe.

## 4. Pruebas Unitarias (`tests/unit/test_dashboard_create_ruc.py`)
Cubrir al menos:
1. Alta exitosa (`201 Created`) con campos mínimos y con los 14 campos completos (`extra_data` JSONB incluido), verificando `created_by=None`, `updated_by=None` y **cero** llamadas a `AuditService.record_event`.
2. Rechazo `422` por RUC con prefijo inválido (`30601820111`), longitud incorrecta o dígito verificador Mod-11 inválido (`20601820112`), y por campos obligatorios en blanco.
3. Rechazo `409 Conflict` cuando el RUC ya existe, verificando que devuelve `details.existing_record` y no sobrescribe ni audita.

## 5. Criterios de Aceptación
- [ ] `POST /api/v1/rucs` implementado en `app/api/dashboard_routes.py` y `create_ruc_from_dashboard` en `app/services/ruc_service.py`.
- [ ] Ninguna escritura en `audit_logs` desde `POST /api/v1/rucs`.
- [ ] Suite completa `pytest tests/unit` en verde sin regresiones.
- [ ] `docs/STATE.md` actualizado marcando este handoff como `COMPLETADO`.
