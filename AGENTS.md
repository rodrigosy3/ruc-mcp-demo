# AGENTS.md — Contrato Local: `ruc-mcp-demo`

## 1. Propósito y Alcance
Demostración pedagógica de un servidor **MCP** (*Model Context Protocol*) remoto con transporte *Streamable HTTP*, seguridad **OAuth 2.1 (PKCE + DCR)**, control de acceso por roles (**RBAC**: `viewer`, `operator`, `admin`), validación estricta de RUC SUNAT (módulo 11), auditoría persistente (`audit_logs`) y un **Dashboard web SSR** de consulta, auditoría y alta manual de RUC (sin login para demostración).
- **Fuera de alcance:** Producción de video en Remotion (pertenece a un repositorio separado), registro abierto de usuarios finales y operaciones de modificación o eliminación (`update`/`delete`) desde la interfaz web.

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

## 5. Sistema de Diseño / UI (Auditado y Aprobado por `frontend-ui`)
- **Identidad y Dirección Visual:** Consola forense de padrón tributario y auditoría Zero-Trust en modo oscuro suave (*Pizarra Grafito Institucional*), evitando negro puro (`#000000`), neones agresivos, sombras infladas y verborragia promocional.
- **Paleta de Colores (WCAG AA >= 4.5:1):**
  - Superficies: `--bg-canvas: #111418`, `--bg-surface: #171B21`, `--bg-subtle: #14181E`, `--bg-elevated: #1E242C`.
  - Bordes estructurales: `--border-subtle: #262C36`, `--border-strong: #343D4B`.
  - Texto: `--text-primary: #E6EDF3`, `--text-secondary: #9BA7B4`, `--text-muted: #768390`.
  - Acento interactivo: `--accent-primary: #4C8DFF`, `--accent-hover: #6CA1FF`, foco visible `--focus-ring: rgba(76, 141, 255, 0.45)`.
  - Estados semánticos (fondo translúcido `12%` + borde `35%` + punto indicador):
    - Positivo (`ACTIVO`, `HABIDO`, `ALLOWED`, `/health ok`): `#56D364` sobre `rgba(46, 160, 67, 0.12)`.
    - Rechazo / Baja (`DENIED`, `BAJA DE OFICIO`, `BAJA DEFINITIVA`, `/health degraded`): `#FF7B72` sobre `rgba(248, 81, 73, 0.12)`.
    - Advertencia / Fallo (`ERROR`, `SUSPENSION TEMPORAL`, `NO HABIDO`): `#E3B341` sobre `rgba(210, 153, 34, 0.12)`.
- **Tipografía (Cero CDN externo):**
  - Interfaz (`--font-sans`): `"Segoe UI Variable Text", "Segoe UI", Inter, -apple-system, BlinkMacSystemFont, system-ui, sans-serif`.
  - Datos técnicos, RUCs, fechas y JSONB (`--font-mono`): `"Cascadia Mono", "JetBrains Mono", Consolas, ui-monospace, monospace` con `font-variant-numeric: tabular-nums` obligatorio en columnas numéricas y KPIs.
- **Espaciado, Densidad y Radios:**
  - Escala base `4px` (`0.25rem` a `2rem`), contenedor principal `max-width: 1280px` alineado a la izquierda, tablas compactas de auditoría (altura de fila base `38px`) y KPIs integrados en franja estructural dividida por líneas de `1px`.
  - Radios estrictos: `--radius-sm: 4px` (controles, botones y etiquetas de estado) y `--radius-md: 6px` (contenedores de tabla, franja KPI, tarjeta OAuth y modal).