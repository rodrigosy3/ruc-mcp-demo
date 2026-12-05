# Handoff 04 — Validador SUNAT, Lógica RUC, RBAC, Servidor MCP y API de Lectura

- **Rol asignado:** `backend`
- **Dependencias previas:** `03-backend-oauth21.md` completado.
- **Archivos dentro de alcance:** `app/schemas/ruc.py`, `app/schemas/audit.py`, `app/repositories/ruc_repository.py`, `app/repositories/audit_repository.py`, `app/services/ruc_service.py`, `app/services/audit_service.py`, `app/mcp/**`, `app/api/dashboard_routes.py`, `app/main.py`, `tests/unit/test_ruc_validator.py`, `tests/unit/test_ruc_service_rbac.py`, `docs/STATE.md`.

## 1. Objetivo
Implementar el dominio RUC con validación SUNAT módulo 11, regla anti-sobrescritura, registro de auditoría, servidor MCP sobre *Streamable HTTP* en `/mcp` protegido por OAuth 2.1 + RBAC en doble capa, y endpoints de lectura para el Dashboard.

## 2. Regla Matemática — Validador SUNAT Módulo 11 (`app/schemas/ruc.py`)
- Exactamente 11 dígitos numéricos (`^\d{11}$`).
- Prefijo obligatorio en `{"10", "15", "17", "20"}`.
- Pesos para los primeros 10 dígitos: `[5, 4, 3, 2, 7, 6, 5, 4, 3, 2]`.
- `remainder = sum(digit[i] * weight[i]) % 11`; `diff = 11 - remainder`.
- Dígito esperado: `0` si `diff == 10`, `1` si `diff == 11`, en otro caso `diff`.
- Debe coincidir con el dígito en posición 10 (ej. `20601820111` -> válido).

## 3. Matriz RBAC y Doble Capa de Seguridad (`app/mcp/rbac.py`)
| Herramienta MCP | `viewer` | `operator` | `admin` |
| :--- | :---: | :---: | :---: |
| `get_ruc` | Sí | Sí | Sí |
| `search_rucs` | Sí | Sí | Sí |
| `create_ruc` | No | Sí | Sí |
| `update_ruc` | No | Sí | Sí |
| `delete_ruc` | No | No | Sí |

- **Autenticación en `/mcp`:** Si falta el header `Authorization: Bearer <jwt>` o el token es inválido/expirado, responder `401 Unauthorized` con header:
  `WWW-Authenticate: Bearer resource_metadata="<BASE_URL>/.well-known/oauth-protected-resource"`
- **Capa 1 (`tools/list`):** Retornar únicamente las herramientas autorizadas para el `role` del token actual.
- **Capa 2 (`tools/call`):** Revalidar el permiso antes de ejecutar. Si el rol no tiene acceso -> registrar en `audit_logs` con `decision='DENIED'` y devolver error estructurado `FORBIDDEN`.

## 4. Contrato Estricto de las 5 Herramientas MCP (`app/mcp/server.py`)
Inspeccionar previamente la versión exacta instalada de `mcp` en `.venv/` para montar el transporte *Streamable HTTP* en `/mcp` sobre FastAPI. Todas las llamadas deben auditarse en `audit_logs`:

1. **`get_ruc(ruc: str)`**
   - Valida RUC módulo 11. Devuelve el DTO completo si existe o `{"status": "NOT_FOUND", "ruc": ruc}`. Registra `ALLOWED`.
2. **`search_rucs(query: str | None = None, status: str | None = None, department: str | None = None, limit: int = 20)`**
   - `limit` acotado entre `1` y `50`. Busca por `business_name`, `trade_name` o `ruc` (`ILIKE`). Devuelve lista de DTOs resumidos + total. Registra `ALLOWED`.
3. **`create_ruc(...)`**
   - Campos obligatorios: `ruc`, `business_name`, `taxpayer_type`, `status`, `condition`.
   - Campos opcionales: `trade_name`, `start_date` (`YYYY-MM-DD`), `fiscal_address`, `department`, `province`, `district`, `economic_activity`, `source_notes`, `extra_data` (`dict`, default `{}`).
   - **Regla anti-sobrescritura:** Si el RUC **ya existe**, NO escribir; registrar `DENIED` en `audit_logs` con detalle `"Duplicado: RUC ya registrado; requiere confirmación para update_ruc"` y devolver:
     `{"status": "CONFLICT_EXISTS", "message": "El RUC ya existe en la base de datos. Muestra los datos actuales al usuario y solicita confirmación explícita antes de usar update_ruc.", "existing_record": {...}}`
   - Si no existe -> insertar con `created_by = current_user.id`, `updated_by = current_user.id`, registrar `ALLOWED` y devolver el DTO creado.
4. **`update_ruc(ruc: str, ...campos opcionales...)`**
   - Requiere al menos un campo a actualizar. Si el RUC no existe -> devolver `{"status": "NOT_FOUND", "ruc": ruc}` y registrar `ERROR`.
   - Actualiza únicamente los campos enviados (para `extra_data`, fusiona claves nuevas sobre el JSON existente), actualiza `updated_by` y `updated_at`, registra `ALLOWED` y devuelve el DTO actualizado.
5. **`delete_ruc(ruc: str, reason: str)`**
   - Solo `admin`. `reason` obligatorio (mínimo 5 caracteres). Si no existe -> `NOT_FOUND`. Elimina dentro de transacción, registra `ALLOWED` guardando `reason` en `audit_logs.detail` y devuelve `{"status": "DELETED", "ruc": ruc}`.

## 5. Contrato de API REST de Solo Lectura (Para el Dashboard)
Sin autenticación (según decisión aprobada de demo):
- **`GET /`:** Renderiza `templates/dashboard.html` (dejar respuesta mínima funcional hasta que `frontend-ui` ejecute el Handoff 05).
- **`GET /api/v1/rucs`**
  - Query params: `q` (opcional), `status` (opcional), `limit` (default `50`, máx `100`), `offset` (default `0`).
  - `200 OK`: `{"items": [RucSummaryDTO], "total": int, "stats": {"total_rucs": int, "active_rucs": int}}`
- **`GET /api/v1/rucs/{ruc}`**
  - `200 OK`: `RucDetailDTO` completo (incluye `extra_data`, `source_notes`, `created_by_username`, `updated_by_username`, `created_at`, `updated_at`).
  - `404 Not Found`: `{"error": "not_found", "message": "RUC no encontrado"}`
- **`GET /api/v1/audit-logs`**
  - Query params: `role`, `decision`, `tool_name`, `limit` (default `50`, máx `100`), `offset` (default `0`).
  - `200 OK`: `{"items": [AuditLogDTO], "total": int, "stats": {"allowed": int, "denied": int, "error": int}}`
- Montar archivos estáticos en `/static` apuntando a la carpeta raíz `static/`.

## 6. Criterios de Aceptación
- [ ] Pruebas unitarias en `tests/unit/test_ruc_validator.py` validan `20601820111` (válido), prefijos inválidos (`30...`), longitud incorrecta y dígito verificador alterado (`20601820112`).
- [ ] Pruebas unitarias en `tests/unit/test_ruc_service_rbac.py` verifican: bloqueo de duplicado en `create_ruc` devolviendo `existing_record`, bloqueo RBAC de `viewer` al intentar escribir y de `operator` al intentar borrar.
- [ ] Todas las escrituras ejecutan *rollback* ante fallos y nunca exponen entidades ORM directamente.
- [ ] `docs/STATE.md` actualizado.