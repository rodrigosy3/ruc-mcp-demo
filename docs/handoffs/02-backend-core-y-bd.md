# Handoff 02 — Core de Aplicación, Esquema ORM, Migración Alembic y Seed

- **Rol asignado:** `backend`
- **Dependencias previas:** `01-devops-entorno-local.md` completado y PostgreSQL local activo.
- **Archivos dentro de alcance:** `pyproject.toml`, `alembic.ini`, `migrations/**`, `app/main.py`, `app/core/**`, `app/db/**`, `app/api/health_routes.py`, `tests/unit/test_health.py`, `.env.example`, `docs/STATE.md`.

## 1. Objetivo
Inicializar el paquete Python, configuración validada, conexión asíncrona a PostgreSQL, modelos ORM completos, primera migración versionada con Alembic, carga inicial idempotente (*seed*) y manejador global de excepciones.

## 2. Dependencias a Proponer (Aprobación Obligatoria Previa)
Antes de instalar, presenta al usuario la propuesta de librerías con versión y justificación según `AGENTS.md` global: `fastapi`, `uvicorn[standard]`, `mcp`, `sqlalchemy[asyncio]`, `asyncpg`, `alembic`, `pydantic-settings`, `pyjwt`, `pwdlib[argon2]` (o `bcrypt`), `jinja2`, `python-multipart`, y dependencias de dev (`pytest`, `pytest-asyncio`, `httpx`).

## 3. Contrato Exacto de Base de Datos (PostgreSQL)
Implementar modelos SQLAlchemy 2.0 y generar migración inicial en `migrations/versions/`:

1. **`users`**
   - `id`: `UUID` PK (default `uuid4`)
   - `username`: `VARCHAR(50)` UNIQUE NOT NULL
   - `password_hash`: `VARCHAR(255)` NOT NULL
   - `role`: `VARCHAR(20)` NOT NULL + CHECK (`role IN ('viewer', 'operator', 'admin')`)
   - `is_active`: `BOOLEAN` NOT NULL default `true`
   - `created_at`: `TIMESTAMPTZ` NOT NULL default `now()`
2. **`oauth_clients`**
   - `client_id`: `VARCHAR(128)` PK
   - `client_name`: `VARCHAR(150)` NOT NULL
   - `redirect_uris`: `JSONB` NOT NULL
   - `grant_types`: `JSONB` NOT NULL
   - `created_at`: `TIMESTAMPTZ` NOT NULL default `now()`
3. **`oauth_auth_codes`**
   - `code`: `VARCHAR(128)` PK
   - `client_id`: `VARCHAR(128)` FK -> `oauth_clients.client_id` ON DELETE CASCADE
   - `user_id`: `UUID` FK -> `users.id` ON DELETE CASCADE
   - `redirect_uri`: `VARCHAR(500)` NOT NULL
   - `code_challenge`: `VARCHAR(128)` NOT NULL
   - `code_challenge_method`: `VARCHAR(10)` NOT NULL default `'S256'`
   - `scope`: `VARCHAR(100)` NOT NULL
   - `expires_at`: `TIMESTAMPTZ` NOT NULL
   - `used`: `BOOLEAN` NOT NULL default `false`
   - Índice en `(expires_at)` y `(client_id)`.
4. **`rucs`**
   - `ruc`: `CHAR(11)` PK
   - `business_name`: `VARCHAR(255)` NOT NULL
   - `trade_name`: `VARCHAR(255)` NULL
   - `taxpayer_type`: `VARCHAR(100)` NOT NULL
   - `status`: `VARCHAR(50)` NOT NULL
   - `condition`: `VARCHAR(50)` NOT NULL
   - `start_date`: `DATE` NULL
   - `fiscal_address`: `TEXT` NULL
   - `department`: `VARCHAR(100)` NULL
   - `province`: `VARCHAR(100)` NULL
   - `district`: `VARCHAR(100)` NULL
   - `economic_activity`: `TEXT` NULL
   - `source_notes`: `TEXT` NULL
   - `extra_data`: `JSONB` NOT NULL default `'{}'::jsonb`
   - `created_by`: `UUID` FK -> `users.id` ON DELETE SET NULL NULL
   - `updated_by`: `UUID` FK -> `users.id` ON DELETE SET NULL NULL
   - `created_at`: `TIMESTAMPTZ` NOT NULL default `now()`
   - `updated_at`: `TIMESTAMPTZ` NOT NULL default `now()`
   - Índices: índice en `business_name`, índice en `status` e índice en `created_by`.
5. **`audit_logs`**
   - `id`: `BIGSERIAL` PK
   - `user_id`: `UUID` FK -> `users.id` ON DELETE SET NULL NULL
   - `username`: `VARCHAR(50)` NOT NULL
   - `role`: `VARCHAR(20)` NOT NULL
   - `tool_name`: `VARCHAR(60)` NOT NULL
   - `target_ruc`: `CHAR(11)` NULL
   - `decision`: `VARCHAR(20)` NOT NULL + CHECK (`decision IN ('ALLOWED', 'DENIED', 'ERROR')`)
   - `detail`: `TEXT` NULL
   - `created_at`: `TIMESTAMPTZ` NOT NULL default `now()`
   - Índices: `(created_at DESC)`, `(decision)` y `(user_id)`.

## 4. Contrato de Core, Seed y Healthcheck
- **`app/core/config.py`:** Validar todas las variables de `.env.example`. Normalizar `DATABASE_URL` si Railway entrega `postgresql://` en lugar de `postgresql+asyncpg://`.
- **`app/core/exceptions.py`:** Excepciones de dominio (`DomainError`, `NotFoundError`, `ConflictError`, `UnauthorizedError`, `ForbiddenError`, `ValidationError`) + Manejador Global en `app/main.py` que registre la traza completa en logs (`logging`) y devuelva JSON limpio sin filtrar trazas internas al cliente.
- **`app/db/seed.py`:** Función idempotente ejecutada en el `lifespan` de FastAPI que inserta únicamente si no existen:
  - 3 usuarios: `viewer` (rol `viewer`), `operator` (rol `operator`), `admin` (rol `admin`), leyendo sus contraseñas desde `SEED_*_PASSWORD` y almacenando solo hashes.
  - 1 RUC de muestra real (`20601820111` — `SERVICIOS GENERALES SIHUES E.I.R.L.`, `E.I.R.L.`, `ACTIVO`, `HABIDO`, `2023-03-03`, `Ica`).
- **Endpoint `GET /health`:**
  - Ejecuta `SELECT 1` contra PostgreSQL.
  - `200 OK`: `{"status": "ok", "database": "connected"}`
  - `503 Service Unavailable`: `{"status": "degraded", "database": "unreachable"}`

## 5. Criterios de Aceptación
- [ ] Prohibido usar `Base.metadata.create_all()`; las tablas se crean exclusivamente ejecutando `alembic upgrade head`.
- [ ] Ejecutar `seed` dos veces seguidas no produce errores ni duplica usuarios ni RUCs.
- [ ] `GET /health` responde `200 OK` contra PostgreSQL local y `503` si falla la conexión.
- [ ] Pruebas unitarias en `tests/unit/` pasan sin errores.
- [ ] `docs/STATE.md` actualizado.