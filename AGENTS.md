# AGENTS.md — Contrato Local: `ruc-mcp-demo`

## 1. Propósito y Alcance
Demostración pedagógica de un servidor **MCP** (*Model Context Protocol*) remoto con transporte *Streamable HTTP*, seguridad **OAuth 2.1 (PKCE + DCR)**, control de acceso por roles (**RBAC**: `viewer`, `operator`, `admin`), validación estricta de RUC SUNAT (módulo 11), auditoría persistente (`audit_logs`) y un **Dashboard web SSR de solo lectura**.
- **Fuera de alcance:** Producción de video en Remotion (pertenece a un repositorio separado), registro abierto de usuarios finales y operaciones de escritura desde la interfaz web.

## 2. Stack Tecnológico Obligatorio
- **Lenguaje y Runtime:** Python 3.11+ (gestión de dependencias en `pyproject.toml`).
- **Framework Web y MCP:** FastAPI + SDK oficial de MCP en Python (`mcp` / `FastMCP` sobre *Streamable HTTP* montado en `/mcp`).
- **Base de Datos y ORM:** PostgreSQL + SQLAlchemy 2.0 (asíncrono con `asyncpg`) + Alembic en `migrations/`.
- **Validación y Configuración:** Pydantic v2 + `pydantic-settings`.
- **Seguridad:** Passlib/Argon2 o `bcrypt` para contraseñas, PyJWT (`HS256`) para tokens y SHA-256 (`S256`) para PKCE.
- **Interfaz Web (SSR):** Jinja2 (`templates/`) + CSS nativo con variables CSS (`static/css/`) + JavaScript modular nativo (`static/js/`). Prohibido usar Tailwind por CDN o introducir Node.js/React en este repositorio.
- **Despliegue Objetivo:** Railway (servicio único Python + PostgreSQL gestionado).

## 3. Frontera de Directorios por Rol
- `app/`, `migrations/`, `pyproject.toml`, `alembic.ini`, `tests/unit/` -> Propiedad de `backend`.
- `templates/`, `static/` -> Propiedad de `frontend-ui`.
- `tests/integration/`, `tests/e2e/`, `docs/handoffs/qa-*.md` -> Propiedad de `qa-auditor`.
- `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `railway.toml` -> Propiedad de `devops`.
- `docs/adr/`, `docs/handoffs/[0-9]*.md` -> Propiedad de `architect`.
- `docs/STATE.md` y `.env.example` -> Actualización compartida según contrato de cada rol.

## 4. Convenciones Locales
- Todas las reglas de `C:\Users\Usuario\.agents\AGENTS.md` aplican íntegramente.
- Antes de importar métodos del SDK `mcp`, `backend` debe inspeccionar la versión real instalada en `.venv/` para no alucinar firmas de API.
- **Principio Zero Trust:** Toda entrada proveniente del LLM (herramientas MCP) se valida con el mismo rigor que una petición HTTP pública (DTOs estrictos + módulo 11 SUNAT).
- **Cero secretos en código:** Contraseñas de los usuarios demo (`viewer`, `operator`, `admin`), `JWT_SECRET_KEY` y `DATABASE_URL` se cargan exclusivamente vía variables de entorno documentadas en `.env.example`.

## 5. Sistema de Diseño / UI (Base para Auditoría de `frontend-ui`)
- **Dirección inicial:** Estética B2B sobria y técnica en tema oscuro suave (*soft dark* para evitar brillo agresivo), radios de borde estrictos y jerarquía clara.
- **Cero verborragia:** Prohibido rellenar el dashboard con párrafos promocionales o explicaciones largas de IA; priorizar tablas limpias, etiquetas de estado (`ACTIVO`, `ALLOWED`, `DENIED`), filtros compactos y modal de inspección JSON.
- **Acción obligatoria de `frontend-ui`:** En su primera sesión (`05-frontend-ui-dashboard-y-login.md`), auditar esta base, completar el Discovery UI/UX breve con el usuario y registrar aquí los *Design Tokens* (paleta, tipografía y espaciado) definitivos.