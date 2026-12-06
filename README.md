# ruc-mcp-demo

Servidor **MCP** (*Model Context Protocol*) remoto con transporte *Streamable HTTP*, seguridad **OAuth 2.1 (PKCE `S256` + DCR)**, control de acceso por roles (**RBAC** en doble capa), validación de **RUC SUNAT (módulo 11)**, auditoría persistente (`audit_logs`) y un **Dashboard web SSR** en FastAPI + Jinja2 + PostgreSQL.

---

## Arquitectura General

```mermaid
flowchart LR
    Client["Cliente MCP (ChatGPT / MCP Inspector)"] -->|1. Discovery + OAuth 2.1 PKCE| OAuth["/oauth/* & /.well-known/*"]
    OAuth -->|2. JWT HS256 con role| Client
    Client -->|3. Bearer JWT + JSON-RPC| MCP["/mcp (Streamable HTTP)"]
    MCP --> RBAC["Middleware RBAC (tools/list + tools/call)"]
    RBAC --> Services["RucService (Mod-11) + AuditService"]
    Services --> PG[("PostgreSQL (5 tablas)")]
    Browser["Navegador"] -->|GET / y POST /api/v1/rucs| Dashboard["Dashboard SSR (Jinja2)"]
    Dashboard --> Services
```

Documentación detallada de diseño y decisiones:
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/STATE.md](docs/STATE.md)
- ADRs en [docs/adr/](docs/adr/)

---

## Capacidades Implementadas

1. **Proveedor OAuth 2.1 propio (`app/api/oauth_routes.py`, `app/services/oauth_service.py`):**
   - Metadatos RFC 9728 y RFC 8414 en `/.well-known/oauth-protected-resource` y `/.well-known/oauth-authorization-server`.
   - Registro Dinámico de Clientes (DCR) en `POST /oauth/register` con validación anti-*Open Redirect*.
   - Formulario de autorización (`GET`/`POST /oauth/authorize`) protegido con token CSRF (`HttpOnly`, `SameSite=Lax`) y contraseñas almacenadas con Argon2id (`pwdlib`).
   - Intercambio `POST /oauth/token` con verificación PKCE `S256` en tiempo constante, códigos de un solo uso y emisión de JWT `HS256` (TTL configurable, 240 min por defecto).
2. **Servidor MCP remoto sobre Streamable HTTP (`app/mcp/server.py`):**
   - Montado en `/mcp` en modo `stateless_http=True` y `json_response=True`.
   - Guardia ASGI `McpBearerAuthASGI` que responde `401 Unauthorized` con cabecera `WWW-Authenticate` apuntando a `/.well-known/oauth-protected-resource` ante tokens ausentes o inválidos.
3. **RBAC en doble capa (`app/mcp/rbac.py`) y auditoría (`audit_logs`):**
   - **Capa 1 (`tools/list`):** filtra el catálogo expuesto al LLM según el rol del JWT.
   - **Capa 2 (`tools/call`):** revalida el permiso antes de ejecutar; cualquier intento no autorizado responde `FORBIDDEN` y registra `DENIED` en `audit_logs`.
4. **Validación SUNAT Módulo 11 y regla anti-sobrescritura (`app/schemas/ruc.py`, `app/services/ruc_service.py`):**
   - Valida longitud de 11 dígitos, prefijos permitidos (`10`, `15`, `17`, `20`) y dígito verificador módulo 11 con pesos `(5, 4, 3, 2, 7, 6, 5, 4, 3, 2)`.
   - `create_ruc` rechaza RUC duplicados sin sobrescribir (`CONFLICT_EXISTS` + `existing_record`) y registra `DENIED` en `audit_logs`, exigiendo confirmación explícita del usuario antes de invocar `update_ruc`.
5. **Dashboard SSR (`templates/`, `static/`):**
   - Consulta paginada y filtrada del padrón RUC (`GET /api/v1/rucs`, `GET /api/v1/rucs/{ruc}`) con modal de detalle y visor `extra_data` (JSONB).
   - Pestaña **Auditoría MCP** (`GET /api/v1/audit-logs`) con filtros por `role` y `decision` (`ALLOWED`, `DENIED`, `ERROR`).
   - Modal **Registrar RUC** (`POST /api/v1/rucs`) para alta manual demostrativa sin login y sin escritura en `audit_logs` (ADR-004).

---

## Matriz RBAC y Herramientas MCP

| Herramienta MCP | `viewer` | `operator` | `admin` | Descripción |
| :--- | :---: | :---: | :---: | :--- |
| `get_ruc` | Sí | Sí | Sí | Consulta detalle completo por número RUC validado Mod-11. |
| `search_rucs` | Sí | Sí | Sí | Búsqueda paginada (`limit` 1..50) por RUC, razón social, estado o departamento. |
| `create_ruc` | No | Sí | Sí | Alta de RUC nuevo; devuelve `CONFLICT_EXISTS` si ya existe. |
| `update_ruc` | No | Sí | Sí | Actualización parcial tras confirmación; fusiona claves dentro de `extra_data`. |
| `delete_ruc` | No | No | Sí | Eliminación permanente con motivo (`reason` mínimo 5 caracteres) auditado. |

---

## Endpoints Principales

| Método | Ruta | Propósito |
| :--- | :--- | :--- |
| `GET` | `/` | Dashboard SSR de padrón RUC, auditoría MCP y alta manual. |
| `GET` | `/health` | Healthcheck con verificación real de PostgreSQL (`200 ok` / `503 degraded`). |
| `GET` | `/api/v1/rucs` | Listado filtrado y KPIs de contribuyentes. |
| `POST` | `/api/v1/rucs` | Alta manual de RUC desde el Dashboard (`201`, `409`, `422`). |
| `GET` | `/api/v1/rucs/{ruc}` | Detalle completo de un RUC incluyendo `extra_data` JSONB. |
| `GET` | `/api/v1/audit-logs` | Historial forense de eventos MCP y KPIs por decisión. |
| `GET` | `/.well-known/oauth-protected-resource` | Metadatos RFC 9728 del recurso protegido (`/mcp`). |
| `GET` | `/.well-known/oauth-authorization-server` | Metadatos RFC 8414 del servidor de autorización. |
| `POST` | `/oauth/register` | Registro dinámico de clientes OAuth 2.1 (DCR). |
| `GET`/`POST` | `/oauth/authorize` | Pantalla de login y emisión de código de autorización PKCE `S256`. |
| `POST` | `/oauth/token` | Canje de código PKCE de un solo uso por token JWT `HS256`. |
| `POST`/`GET` | `/mcp` | Endpoint MCP sobre *Streamable HTTP* protegido por Bearer JWT. |

---

## Ejecución Local

### Requisitos
- Python 3.11+
- Docker y Docker Compose (para PostgreSQL 16)

### 1. Levantar PostgreSQL local
```bash
docker compose up -d
```

### 2. Configurar variables de entorno
Copia [.env.example](.env.example) como `.env` y reemplaza los valores `CHANGE_ME_*`:

| Variable | Uso |
| :--- | :--- |
| `APP_ENV` | Entorno (`development` en local, `production` en Railway). |
| `BASE_URL` | URL base pública sin slash final (`http://localhost:8000` o `https://<app>.up.railway.app`). |
| `PORT` | Puerto HTTP de escucha (por defecto `8000`). |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Credenciales del contenedor PostgreSQL local. |
| `DATABASE_URL` | Cadena de conexión SQLAlchemy (`postgresql+asyncpg://...`; acepta `postgresql://` de Railway). |
| `JWT_SECRET_KEY` | Secreto de firma `HS256` (mínimo 32 caracteres recomendados). |
| `JWT_ALGORITHM`, `JWT_EXPIRE_MINUTES` | Algoritmo (`HS256`) y TTL del token (`240` minutos). |
| `SEED_VIEWER_PASSWORD`, `SEED_OPERATOR_PASSWORD`, `SEED_ADMIN_PASSWORD` | Contraseñas iniciales para los usuarios demo `viewer`, `operator` y `admin`. |

### 3. Instalar dependencias, migrar e iniciar
```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux / macOS: source .venv/bin/activate

pip install --upgrade pip
pip install -e ".[dev]"

alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Al iniciar, la aplicación ejecuta `run_seed()` de forma idempotente creando los tres usuarios demo (`viewer`, `operator`, `admin`) y el RUC de muestra `20601820111`.

---

## Pruebas Automatizadas y CI

Con PostgreSQL activo y variables de entorno configuradas:

```bash
alembic check
pytest tests/unit -v
pytest tests/integration -v
```

El flujo de GitHub Actions en [.github/workflows/ci.yml](.github/workflows/ci.yml) ejecuta `alembic upgrade head`, `alembic check`, `pytest tests/unit`, `pytest tests/integration`, validación de `docker-compose.yml` y build de la imagen Docker.

---

## Inspección MCP y Despliegue en Railway

### Prueba con MCP Inspector
```bash
npx @modelcontextprotocol/inspector
```
Conecta usando transporte **Streamable HTTP** hacia `http://localhost:8000/mcp` (o la URL HTTPS de Railway) para probar el flujo completo de OAuth 2.1 DCR + PKCE con los roles `viewer`, `operator` y `admin`.

### Despliegue en Railway
El repositorio incluye [Dockerfile](Dockerfile) (build multi-stage *non-root* con `HEALTHCHECK` y `alembic upgrade head` previo al arranque de Uvicorn con `--proxy-headers --forwarded-allow-ips='*'`) y [railway.toml](railway.toml) configurado con `healthcheckPath = "/health"`.

---

## Estructura del Proyecto

```text
ruc-mcp-demo/
├── app/
│   ├── api/            # Rutas HTTP: health, OAuth 2.1 y Dashboard SSR/API
│   ├── core/           # Configuración, seguridad (Argon2id/PKCE/JWT) y excepciones
│   ├── db/             # Modelos ORM, sesión asyncpg y seed idempotente
│   ├── mcp/            # Matriz RBAC y servidor MCP Streamable HTTP (/mcp)
│   ├── repositories/   # Acceso a datos (ruc, user, oauth, audit)
│   ├── schemas/        # DTOs Pydantic y validador SUNAT módulo 11
│   ├── services/       # Lógica de negocio (ruc, oauth, audit)
│   └── main.py         # Fábrica FastAPI y montaje ASGI
├── migrations/         # Migraciones Alembic
├── templates/          # Plantillas Jinja2 SSR
├── static/             # CSS nativo con tokens y JS modular
├── tests/              # Suites unitarias y de integración/AppSec
├── docs/               # Arquitectura, estado, ADRs y handoffs
├── Dockerfile
├── docker-compose.yml
├── railway.toml
└── pyproject.toml
```
