# Reporte de Auditoría QA y AppSec — `ruc-mcp-demo` (Handoff 06)

- **Rol ejecutor:** `qa-auditor`
- **Rama auditada:** `dev` (tras corrección `backend` en commit `29956a8`)
- **Entorno verificado:** PostgreSQL local (`ruc-mcp-postgres` healthy), Alembic `0001_initial_schema (head)`, Python `3.12.10`, `pytest 9.2.0`
- **Veredicto Final (Fase A + Fase B):** **APROBADO** (0 hallazgos Críticos/Altos bloqueantes)

---

## 1. Resumen de Ejecución Automatizada

| Suite | Archivo | Resultado | Cobertura |
| :--- | :--- | :---: | :--- |
| Unitarias | `tests/unit/` | **49 / 49 PASS** | Health, config, seed, OAuth/PKCE, validador Mod-11, RBAC y regresión ORM |
| Integración E2E (Fase A) | `tests/integration/test_e2e_oauth_mcp_dashboard.py` | **6 / 6 PASS** | Alembic/seed, OAuth 2.1 (DCR + PKCE + replay), `/mcp` 401 RFC 9728, doble capa RBAC, integridad RUC (`create_ruc`/`update_ruc`/`delete_ruc`), Dashboard SSR y APIs |
| Compuerta AppSec (Fase B) | `tests/integration/test_appsec_gate.py` | **4 / 4 PASS** | SQLi (`search_rucs`, `/api/v1/rucs`, `/api/v1/audit-logs`), XSS (Jinja2 + DOM JS), CSRF (`POST /oauth/authorize`), JWT tampering (`alg=none`/firma), cross-client code binding y ausencia de fugas |
| Esquema BD | `alembic current` + `alembic check` | **OK** | `0001_initial_schema (head)`, sin diferencias pendientes |

**Comando reproducible:**
```powershell
.\.venv\Scripts\pytest.exe tests/unit tests/integration -v --tb=short
```
**Resultado observado:** `59 passed in 10.71s`.

---

## 2. Hallazgos Resueltos Durante la Auditoría (Fase A)

1. **[RESUELTO — Crítico] `MissingGreenlet` en `create_ruc` tras `commit()`**
   - **Ubicación original:** `app/services/ruc_service.py` (`_to_detail_dto` y `mcp_create_ruc`).
   - **Corrección verificada (`29956a8`):** `_loaded_relationship_username` inspecciona `state.unloaded` con `sqlalchemy.inspect` evitando *lazy loads* síncronos en `AsyncSession`, y `mcp_create_ruc` inyecta `created_by_username_override`/`updated_by_username_override`.
   - **Evidencia:** `test_mcp_create_ruc_succeeds_and_returns_detail_dto` — **PASS**.

2. **[RESUELTO — Medio] `updated_by_username` obsoleto en respuesta inmediata de `update_ruc`**
   - **Ubicación original:** `app/services/ruc_service.py` (`mcp_update_ruc`).
   - **Corrección verificada (`29956a8`):** `mcp_update_ruc` pasa `updated_by_username_override=user.username` con precedencia sobre la relación cargada en memoria.
   - **Evidencia:** `test_mcp_update_ruc_merge_attribution_admin_delete_and_dashboard_views` — **PASS**.

---

## 3. Resultados de Compuerta AppSec (Fase B)

| Vector Evaluado | Estado | Evidencia |
| :--- | :---: | :--- |
| Inyección SQL (`search_rucs`, `/api/v1/rucs`, `/api/v1/audit-logs`) | **PASS** | Payloads `' OR '1'='1`, `'; DROP TABLE rucs; --`, `UNION SELECT` y `CAST` neutralizados por consultas parametrizadas SQLAlchemy (`total == 0`, tabla `rucs` intacta). |
| XSS en Jinja2 y Dashboard/Modal JS | **PASS** | Auto-escape activo en `templates/oauth_login.html` (`client_name`, `state`), `0` filtros `\|safe` en `templates/`, `0` sinks `innerHTML`/`outerHTML`/`insertAdjacentHTML`/`document.write`/`eval` en `static/js/*.js`, API JSON con `Content-Type: application/json`. |
| Validación CSRF en `POST /oauth/authorize` | **PASS** | Cookie `oauth_csrf_token` con `HttpOnly`, `SameSite=Lax`, `Path=/oauth/authorize`, `Cache-Control: no-store`; ausencia de cookie o discrepancia de token devuelve `403 Forbidden`. |
| Manipulación JWT y robo de código OAuth | **PASS** | JWT `alg=none` y firma inválida devuelven `401 Unauthorized`; código emitido para `Client A` rechazado al canjearlo con `Client B` (`400 invalid_grant`). |
| Fugas de trazas, contraseñas o secretos | **PASS** | Sin `Traceback`, errores internos SQL, hashes `$argon2` ni secretos en respuestas HTTP/HTML/JWT; contraseñas persistidas únicamente como Argon2id. |

---

## 4. Hallazgos Menores Abiertos (No Bloqueantes)

### Hallazgo A — [MEDIO — No bloqueante] Ausencia de encabezados HTTP de endurecimiento en vistas HTML
- **Ubicación:** `app/main.py` (`create_app`) y `app/api/oauth_routes.py` (`get_authorize_login`).
- **Rol responsable:** `backend`
- **Pasos para reproducir:** Ejecutar `GET /` o `GET /oauth/authorize?...` e inspeccionar los encabezados de respuesta HTTP.
- **Resultado esperado:** Encabezados defensivos básicos (`X-Frame-Options: DENY` o `Content-Security-Policy: frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`), especialmente en `/oauth/authorize` para mitigar *clickjacking* del formulario OAuth.
- **Resultado real:** `GET /` responde únicamente con `{'content-length': '11960', 'content-type': 'text/html; charset=utf-8'}` (sin encabezados anti-clickjacking ni `nosniff`).
- **Clasificación:** No bloqueante para el alcance pedagógico del Handoff 06; recomendado como mejora de endurecimiento previa o posterior al despliegue.

### Hallazgo B — [BAJO — No bloqueante] Desajuste de clave de error en logging de `static/js/api.js`
- **Ubicación:** `static/js/api.js` (líneas 126–129) frente a `app/core/exceptions.py` (líneas 83–86).
- **Rol responsable:** `frontend-ui`
- **Descripción:** `api.js` intenta leer `errorPayload?.detail`, mientras el manejador global de FastAPI devuelve `{"error": ..., "message": ...}`. Solo afecta el mensaje de diagnóstico en `console.error` (la UI muestra su mensaje seguro genérico correctamente).
