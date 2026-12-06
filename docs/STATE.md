# STATE.md — Estado Vivo del Proyecto (`ruc-mcp-demo`)

## Fase Actual
- **Fase:** Implementación completada (10/10 handoffs cerrados; listo para despliegue manual en Railway).
- **Rama activa esperada:** `dev` (creada a partir del commit inicial en `main`).

## Decisiones Cerradas
- **ADR-001:** Monolito Python (`FastAPI` + `MCP` + `Jinja2` + CSS/JS nativo) en un único servicio en Railway.
- **ADR-002:** Proveedor OAuth 2.1 propio (PKCE `S256` + DCR `/oauth/register`) persistido en PostgreSQL, emitiendo JWT `HS256` (TTL 4h).
- **ADR-003:** Escritura controlada en dos pasos (`create_ruc` rechaza duplicados devolviendo el registro actual; `update_ruc` actualiza tras confirmación) + validación SUNAT módulo 11 + RBAC en doble capa (`tools/list` y `tools/call`) + tabla `audit_logs`.
- **ADR-004:** Alta manual de RUC desde `/` vía modal y `POST /api/v1/rucs` sin login (modo demo) y sin registrar en `audit_logs`; modificación/eliminación y auditoría RBAC permanecen exclusivos de `/mcp`.

## Tablero de Tareas (Handoffs)
| Orden | Archivo de Handoff | Rol | Estado | Notas |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `docs/handoffs/01-devops-entorno-local.md` | `devops` | COMPLETADO | `docker-compose.yml`, `.dockerignore`, `.env.example` creados; `ruc-mcp-postgres` activo y `healthy` |
| 2 | `docs/handoffs/02-backend-core-y-bd.md` | `backend` | COMPLETADO | `pyproject.toml` (Python 3.12, `mcp 2.3.0`, `pwdlib[argon2]`), ORM 5 tablas, Alembic `0001_initial_schema` (`alembic check` OK), seed idempotente, `/health` (`200`/`503`) y `pytest` unitario (6/6) |
| 3 | `docs/handoffs/03-backend-oauth21.md` | `backend` | COMPLETADO | Metadatos `/.well-known/*`, DCR `/oauth/register` (anti-Open Redirect), `/oauth/authorize` (CSRF + fallback HTML), `/oauth/token` (PKCE `S256` single-use + JWT `HS256` 4h), `verify_bearer_token` y `pytest` unitario (23/23) |
| 4 | `docs/handoffs/04-backend-mcp-y-ruc.md` | `backend` | COMPLETADO | Validador SUNAT Mod-11, RBAC doble capa (`tools/list` y `tools/call`), 5 tools MCP en `/mcp` (`mcp 2.3.0` Streamable HTTP stateless + Bearer JWT `401` RFC 9728), API lectura Dashboard (`/`, `/api/v1/rucs`, `/api/v1/audit-logs`), `/static` montado y `pytest` unitario (47/47) |
| 5 | `docs/handoffs/05-frontend-ui-dashboard-y-login.md` | `frontend-ui` | COMPLETADO | Design Tokens en `AGENTS.md`, plantillas SSR Jinja2 (`base`, `dashboard` + 5 parciales, `oauth_login`), CSS nativo (`tokens.css`, `app.css`) y JS modular tipado (`api.js`, `dashboard.js`, `modal.js`, `mocks.js`) verificados |
| 6 | `docs/handoffs/06-qa-auditor-verificacion.md` | `qa-auditor` | COMPLETADO | Auditoría Fase A + Compuerta AppSec Fase B **APROBADAS** contra PostgreSQL real (`tests/unit`: 49/49 PASS, `tests/integration`: 10/10 PASS, `alembic check` OK). Reporte persistido en `docs/handoffs/qa-ruc-mcp.md` (0 hallazgos bloqueantes; 1 Medio y 1 Bajo no bloqueantes documentados) |
| 7 | `docs/handoffs/07-devops-despliegue-railway.md` | `devops` | COMPLETADO | `Dockerfile` multi-stage + `non-root` (`uid=10001`) + `HEALTHCHECK`, `railway.toml` (`/health` + `ON_FAILURE`), `.github/workflows/ci.yml` y validación local `200 OK` contra PostgreSQL |
| 8 | `docs/handoffs/08-backend-dashboard-create-ruc.md` | `backend` | COMPLETADO | `RucService.create_ruc_from_dashboard`, `POST /api/v1/rucs` (`201`/`409`/`422`), `jsonable_encoder` en `exceptions.py` y `pytest` unitario (59/59) + integración (10/10) |
| 9 | `docs/handoffs/09-frontend-ui-create-ruc-modal.md` | `frontend-ui` | COMPLETADO | Botón `Registrar RUC`, modal `ruc_create_modal.html` (14 campos `RucCreateDTO` + vista previa JSON), `createRuc` en `api.js`/`mocks.js` y manejo `201`/`422`/`409` en `modal.js`/`dashboard.js` verificados |
| 10 | `docs/handoffs/10-qa-auditor-create-ruc.md` | `qa-auditor` | COMPLETADO | Integración contra PostgreSQL real **APROBADA** (`POST /api/v1/rucs`: `201`/`422`/`409`, invariante `audit_logs` ADR-004, SSR `ruc_create_modal.html` y XSS). Regresión completa: `tests/unit` (59/59 PASS) + `tests/integration` (12/12 PASS) |

## Notas de Traspaso
- Al finalizar los 10 hitos, exportar `docs/video-brief.md` para el proyecto independiente de video en Remotion.
- **Incidencia reportada a `backend` (desde pruebas en Railway con cliente MCP / DCR):** `POST /oauth/register` rechaza con `HTTP 400` (`invalid_client_metadata: Solo se admite grant_types=['authorization_code']`) cuando clientes MCP reales (como MCP Inspector / ChatGPT) envían `grant_types: ["authorization_code", "refresh_token"]` en `app/services/oauth_service.py` (líneas 121-127). Se solicita a `backend` revisar y admitir `refresh_token` dentro de `payload.grant_types` durante el registro DCR (manteniendo `authorization_code` como obligatorio y rechazando flujos inseguros como `implicit`/`password`) y revalidar `pytest`.
