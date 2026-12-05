# Handoff 06 — Auditoría Funcional, Pruebas de Integración y Compuerta AppSec

- **Rol asignado:** `qa-auditor`
- **Dependencias previas:** Handoffs `01` al `05` completados.
- **Archivos dentro de alcance:** `tests/integration/**`, `docs/handoffs/qa-ruc-mcp.md` (solo bajo autorización del usuario), `docs/STATE.md`.

## 1. Objetivo
Ejecutar una revisión adversarial independiente sobre todo el flujo OAuth 2.1 + Servidor MCP + RBAC + Regla anti-sobrescritura + Dashboard contra PostgreSQL real local.

## 2. Fase A — Matriz de Verificación Funcional (Por Defecto)
Escribir y ejecutar pruebas de integración en `tests/integration/` verificando:
1. **Despliegue de esquema y seed:** Migración Alembic limpia + seed idempotente (3 roles + RUC `20601820111`).
2. **Flujo OAuth 2.1 completo (DCR + PKCE):**
   - Descubrimiento en `/.well-known/oauth-protected-resource` y `/.well-known/oauth-authorization-server`.
   - Registro dinámico en `POST /oauth/register` + rechazo de `redirect_uri` insegura.
   - Autorización con login real para `viewer`, `operator` y `admin` + intercambio en `POST /oauth/token` verificando `code_verifier` S256.
   - Rechazo ante reutilización del mismo `code` (*replay attack*).
3. **Acceso sin token a `/mcp`:** Devuelve `401 Unauthorized` con header `WWW-Authenticate` apuntando a `/.well-known/oauth-protected-resource`.
4. **Doble capa RBAC en `/mcp`:**
   - `viewer`: `tools/list` muestra solo 2 herramientas; llamada forzada a `create_ruc` y `delete_ruc` retorna error de permisos y genera registro `DENIED` en `audit_logs`.
   - `operator`: `tools/list` muestra 4 herramientas; puede crear y actualizar, pero llamada forzada a `delete_ruc` queda bloqueada (`DENIED`).
   - `admin`: `tools/list` muestra las 5 herramientas y puede ejecutar `delete_ruc` con `reason`.
5. **Integridad de datos RUC:**
   - `create_ruc` con RUC inválido (`20601820112`) es rechazado por módulo 11.
   - `create_ruc` con RUC existente (`20601820111`) NO sobrescribe, devuelve `CONFLICT_EXISTS` con el registro actual y registra `DENIED`.
   - `update_ruc` actualiza campos parciales y preserva/fusiona `extra_data` (JSONB).
6. **Dashboard y API de lectura:** `GET /`, `GET /api/v1/rucs`, `GET /api/v1/rucs/20601820111` y `GET /api/v1/audit-logs` responden `200 OK` reflejando los eventos reales de la prueba.

## 3. Fase B — Compuerta de Seguridad AppSec (Bajo Autorización)
Al presentar los resultados de la Fase A en el chat, preguntar explícitamente al usuario si autoriza ejecutar la auditoría profunda de seguridad (inyección SQL en `search_rucs`, XSS en campos `business_name`/`source_notes` renderizados en Jinja2 y modal JS, validación CSRF en `POST /oauth/authorize` y ausencia de fugas de trazas/secretos).

## 4. Criterios de Aceptación
- [ ] Veredicto explícito (`APROBADO` o `BLOQUEADO`) presentado en el chat con evidencia real de `pytest`.
- [ ] Ningún archivo de producción modificado por `qa-auditor`.
- [ ] Solicitar autorización antes de persistir `docs/handoffs/qa-ruc-mcp.md` si existen hallazgos relevantes.
- [ ] `docs/STATE.md` actualizado.