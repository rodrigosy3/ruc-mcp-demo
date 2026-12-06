# Handoff 10 — Verificación de Integración del Alta Manual de RUC

- **Rol asignado:** `qa-auditor`
- **Dependencias previas:** Handoffs `08-backend-dashboard-create-ruc.md` y `09-frontend-ui-create-ruc-modal.md` completados.
- **Archivos dentro de alcance:** `tests/integration/test_dashboard_create_ruc_integration.py`, `docs/handoffs/qa-ruc-mcp.md` (solo si el usuario autoriza actualizar/ampliar el reporte), `docs/STATE.md`.

## 1. Objetivo
Verificar contra PostgreSQL real local y la aplicación FastAPI completa el flujo `POST /api/v1/rucs` y el renderizado SSR del modal de registro manual, confirmando cumplimiento de ADR-004 y ausencia de regresiones en `tests/unit` y `tests/integration`.

## 2. Matriz de Verificación Obligatoria
1. **Alta real en PostgreSQL (`201 Created`):**
   - Enviar `POST /api/v1/rucs` con un RUC SUNAT Mod-11 válido no existente (con los 14 campos incluyendo `extra_data` JSONB).
   - Confirmar respuesta `201`, `created_by_username: null`, `updated_by_username: null`, persistencia visible vía `GET /api/v1/rucs/{ruc}` y actualización de KPIs en `GET /api/v1/rucs`.
2. **Validación SUNAT Mod-11 (`422`):**
   - Enviar RUC inválido (`20601820112`) y verificar `422` sin inserción en `rucs`.
3. **Anti-sobrescritura (`409 Conflict`):**
   - Enviar `POST /api/v1/rucs` con RUC ya existente (`20601820111`).
   - Confirmar `409 Conflict` con `details.existing_record` y que el registro original no fue alterado.
4. **Invariante de Auditoría (ADR-004):**
   - Verificar que el conteo y filas de `audit_logs` **no cambian** tras intentos `201`, `422` y `409` ejecutados en `POST /api/v1/rucs`.
5. **Renderizado HTML SSR y Seguridad XSS:**
   - `GET /` retorna `200 OK` e incluye el botón `open-create-ruc-btn` y los inputs del modal `ruc_create_modal.html`.
   - Registrar un RUC con carga de prueba `<script>alert(1)</script>` en `business_name` y `source_notes` y confirmar que el endpoint y las vistas/API no rompen escaping ni introducen ejecución XSS.
6. **Regresión completa:**
   - Ejecutar `pytest` completo (`tests/unit` + `tests/integration`) y verificar cero fallos.

## 3. Criterios de Aceptación
- [ ] Veredicto explícito (`APROBADO` o `BLOQUEADO`) respaldado por evidencia real de `pytest` contra PostgreSQL.
- [ ] Ningún archivo de producción modificado por `qa-auditor`.
- [ ] `docs/STATE.md` actualizado marcando este handoff como `COMPLETADO`.
