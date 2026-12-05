# ARCHITECTURE.md — Arquitectura del Sistema (`ruc-mcp-demo`)

## 1. Estructura de Directorios
```text
ruc-mcp-demo/
├── AGENTS.md
├── .env.example
├── .dockerignore
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── alembic.ini
├── migrations/
│   └── versions/
├── docs/
│   ├── ARCHITECTURE.md
│   ├── STATE.md
│   ├── adr/
│   └── handoffs/
├── app/
│   ├── main.py
│   ├── core/          # config.py, security.py, exceptions.py
│   ├── db/            # session.py, models.py, seed.py
│   ├── schemas/       # ruc.py (Mod-11), oauth.py, audit.py
│   ├── repositories/  # ruc, user, oauth, audit
│   ├── services/      # ruc, oauth, audit
│   ├── mcp/           # rbac.py, server.py (Streamable HTTP en /mcp)
│   └── api/           # oauth_routes.py, dashboard_routes.py, health_routes.py
├── templates/         # Vistas Jinja2 (base.html, dashboard.html, oauth_login.html, partials/)
├── static/            # css/ (tokens.css, app.css) y js/ (api.js, dashboard.js)
└── tests/
    ├── unit/
    └── integration/
```

## 2. Arquitectura del Sistema (Nivel: Sistemas)
```mermaid
flowchart TB
    subgraph Clients["Clientes Externos"]
        CGPT["ChatGPT Web / Móvil"]
        INSP["MCP Inspector (Auditoría Local)"]
        BROW["Navegador (Docente / Demo)"]
    end

    subgraph Railway["Servicio Único en Railway (HTTPS)"]
        subgraph FastAPI["Aplicación FastAPI (Python)"]
            OAUTH["OAuth 2.1 Router\n/.well-known/* | /oauth/*\nPKCE + DCR + Login"]
            MCP["Servidor MCP (/mcp)\nStreamable HTTP\n5 Tools CRUD"]
            RBAC["Guardia RBAC (Doble Capa)\n1. Filtra tools/list\n2. Valida tools/call"]
            SVC["Capa de Servicios\nRucService + Validador SUNAT Mod-11\n+ AuditService"]
            UI["Dashboard SSR (/)\nJinja2 + CSS/JS Nativo\nSolo Lectura"]
        end
    end

    subgraph Storage["Persistencia (Railway / Docker Local)"]
        PG[("PostgreSQL\nusers | oauth_clients | oauth_auth_codes\nrucs (JSONB) | audit_logs")]
    end

    CGPT -- "1. Descubre metadatos y autentica" --> OAUTH
    INSP -- "1. Prueba flujo OAuth 2.1" --> OAUTH
    OAUTH -- "2. Emite JWT con rol" --> CGPT
    OAUTH -- "2. Emite JWT con rol" --> INSP

    CGPT -- "3. Llama /mcp con Bearer JWT" --> MCP
    INSP -- "3. Llama /mcp con Bearer JWT" --> MCP

    MCP --> RBAC
    RBAC -- "Autorizado / Denegado" --> SVC
    SVC --> PG
    OAUTH --> PG

    BROW -- "Consulta en vivo (sin login)" --> UI
    UI -- "Lectura directa (rucs + audit_logs)" --> SVC
```

## 3. Modelo Entidad-Relación (Nivel: Aplicación / Datos)
```mermaid
erDiagram
    users {
        uuid id PK
        varchar username UK "Ej: viewer, operator, admin"
        varchar password_hash "Hash Argon2 o bcrypt"
        varchar role "viewer | operator | admin"
        boolean is_active
        timestamptz created_at
    }

    oauth_clients {
        varchar client_id PK "Generado en DCR (/oauth/register)"
        varchar client_name
        jsonb redirect_uris "Lista de URIs permitidas"
        jsonb grant_types "authorization_code"
        timestamptz created_at
    }

    oauth_auth_codes {
        varchar code PK "Código temporal de un solo uso"
        varchar client_id FK
        uuid user_id FK
        varchar redirect_uri
        varchar code_challenge "Hash S256 de PKCE"
        varchar code_challenge_method "S256"
        varchar scope "Rol/permisos concedidos"
        timestamptz expires_at "TTL corto: 5 min"
        boolean used "Evita reutilización (replay attack)"
    }

    rucs {
        varchar ruc PK "CHAR(11) validado Mod-11 SUNAT"
        varchar business_name "NOT NULL - Razón social"
        varchar trade_name "NULL - Nombre comercial"
        varchar taxpayer_type "NOT NULL - E.I.R.L., S.A.C., etc."
        varchar status "NOT NULL - ACTIVO, BAJA, etc."
        varchar condition "NOT NULL - HABIDO, NO HABIDO"
        date start_date "NULL - Fecha inicio actividades"
        text fiscal_address "NULL - Domicilio fiscal"
        varchar department "NULL"
        varchar province "NULL"
        varchar district "NULL"
        text economic_activity "NULL"
        text source_notes "NULL - Fuente pública reportada"
        jsonb extra_data "NOT NULL default {} - Datos adicionales"
        uuid created_by FK
        uuid updated_by FK
        timestamptz created_at
        timestamptz updated_at
    }

    audit_logs {
        bigserial id PK
        uuid user_id FK "NULL si falla autenticación"
        varchar username "Snapshot del usuario"
        varchar role "Snapshot del rol activo"
        varchar tool_name "get_ruc, create_ruc, delete_ruc, etc."
        varchar target_ruc "CHAR(11) NULL"
        varchar decision "ALLOWED | DENIED | ERROR"
        text detail "Motivo de rechazo o resumen de operación"
        timestamptz created_at
    }

    users ||--o{ rucs : "crea (created_by)"
    users ||--o{ rucs : "actualiza (updated_by)"
    users ||--o{ audit_logs : "genera"
    users ||--o{ oauth_auth_codes : "autoriza"
    oauth_clients ||--o{ oauth_auth_codes : "solicita"
```