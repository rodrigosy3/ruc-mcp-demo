# Handoff 01 — Entorno Local de Base de Datos (PostgreSQL)

- **Rol asignado:** `devops`
- **Dependencias previas:** Ninguna.
- **Archivos dentro de alcance:** `docker-compose.yml`, `.dockerignore`, `.env.example`, `docs/STATE.md`.

## 1. Objetivo
Preparar el entorno local de PostgreSQL mediante Docker Compose y la estructura inicial de `.env.example` para que `backend` ejecute migraciones Alembic y pruebas locales en paridad con Railway.

## 2. Especificaciones Técnicas
- **`docker-compose.yml`:**
  - Servicio `postgres` con imagen `postgres:16-alpine`.
  - Variables leídas desde `.env` con valores por defecto locales seguros para desarrollo (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`).
  - Puerto expuesto `5432:5432` y volumen nombrado `pg_data` para persistencia.
  - `healthcheck` usando `pg_isready -U ${POSTGRES_USER} -d${POSTGRES_DB}`.
- **`.dockerignore`:** Excluir `.git`, `.venv`, `__pycache__`, `.env`, `docs/`, `tests/`, `.agents/`, `.pytest_cache`.
- **`.env.example`:** Crear el archivo agrupado por secciones comentadas claras:
  - `# === APP ===` (`APP_ENV`, `BASE_URL`, `PORT`)
  - `# === DATABASE ===` (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `DATABASE_URL`)
  - `# === SECURITY / OAUTH 2.1 ===` (`JWT_SECRET_KEY`, `JWT_ALGORITHM`, `JWT_EXPIRE_MINUTES`)
  - `# === DEMO SEED USERS ===` (`SEED_VIEWER_PASSWORD`, `SEED_OPERATOR_PASSWORD`, `SEED_ADMIN_PASSWORD`)

## 3. Reglas y Restricciones
- Prohibido crear `.env` real ni incluir contraseñas reales en `.env.example` (usar marcadores claros tipo `CHANGE_ME_...`).
- Prohibido crear código Python o modificar `app/`.

## 4. Criterios de Aceptación
- [ ] `docker compose config` valida sin errores de sintaxis.
- [ ] Al levantar `docker compose up -d`, el contenedor `postgres` pasa a estado `healthy`.
- [ ] `.env.example` contiene todas las secciones y variables requeridas claramente separadas.
- [ ] `docs/STATE.md` actualizado con la tarea 01 completada.