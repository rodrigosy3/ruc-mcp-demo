# Handoff 05 — Discovery UI/UX, Dashboard SSR de Auditoría y Pantalla Login OAuth

- **Rol asignado:** `frontend-ui`
- **Dependencias previas:** `03-backend-oauth21.md` y `04-backend-mcp-y-ruc.md` (puede trabajarse en paralelo usando *mocks* controlados por configuración o directamente contra los contratos de lectura).
- **Archivos dentro de alcance:** `AGENTS.md` (solo sección 5 Sistema de Diseño), `templates/**`, `static/**`, `docs/STATE.md`.

## 1. Objetivo
Completar el Discovery UI/UX inicial con el usuario y construir las interfaces SSR en Jinja2 + CSS nativo + JS modular: (1) el Dashboard de solo lectura de RUCs y `audit_logs`, y (2) la pantalla minimalista de autenticación OAuth 2.1.

## 2. Paso Obligatorio Previo (Discovery UI/UX)
Antes de escribir el primer archivo HTML/CSS:
1. Revisa la Sección 5 de `AGENTS.md` local y la *skill* local `.agents/skills/frontend-design`.
2. Presenta al usuario una propuesta concreta y breve con opciones cerradas para confirmar: paleta exacta en modo oscuro suave (*soft dark*), tipografía (ej. fuente sans técnica + monoespaciada para RUCs y JSON), densidad de tablas y estilo de etiquetas de estado.
3. Tras aprobación, registra los *Design Tokens* definitivos en la Sección 5 de `AGENTS.md` local.

## 3. Vistas y Contratos Obligatorios

### A. Layout Base (`templates/base.html`)
- HTML5 semántico (`header`, `main`, `nav`), metadatos responsivos, enlace a `/static/css/tokens.css` y `/static/css/app.css`. Sin CDN de Tailwind ni librerías pesadas externas.

### B. Dashboard de Auditoría (`templates/dashboard.html` + parciales en `templates/partials/`)
- **Encabezado compacto:** Título del sistema, indicador de estado de conexión (`/health`) y botón explícito **"Actualizar"** (dispara `fetch` a `/api/v1/rucs` y `/api/v1/audit-logs` sin recargar toda la página).
- **Tarjetas KPI compactas (máximo 4):** Total RUCs, RUCs Activos, Operaciones Permitidas (`ALLOWED`) y Bloqueos RBAC/Duplicados (`DENIED`).
- **Navegación por 2 pestañas claras:**
  1. **Directorio RUC:** Barra de búsqueda (`q`) + filtro de estado (`status`), tabla limpia (`RUC` en fuente monoespaciada, `Razón Social`, `Tipo`, `Estado`, `Condición`, `Ubicación`, `Última Actualización`, botón `"Ver detalle"`).
  2. **Auditoría MCP (`audit_logs`):** Filtros por `role` (`viewer`/`operator`/`admin`) y `decision` (`ALLOWED`/`DENIED`/`ERROR`), tabla cronológica (`Fecha`, `Usuario / Rol`, `Herramienta`, `RUC`, `Decisión` con badge de alto contraste, `Detalle`).
- **Modal accesible de detalle de RUC:** Al hacer clic en `"Ver detalle"`, consulta `GET /api/v1/rucs/{ruc}`, muestra todos los campos estructurados, `source_notes` y el bloque `extra_data` (JSONB) formateado con indentación y botón para copiar JSON. Cierre por tecla `Escape`, botón explícito y clic fuera.
- **4 estados obligatorios en ambas pestañas:** Carga (*skeleton* o indicador discreto), Vacío (*empty state* sobrio), Error (mensaje seguro + botón reintentar) y Éxito.

### C. Pantalla de Autorización OAuth 2.1 (`templates/oauth_login.html`)
- Diseño centrado minimalista y profesional (simula el consentimiento de acceso de una app empresarial al conectar ChatGPT).
- Muestra el nombre del cliente que solicita acceso (`client_name`), aviso claro de que los permisos dependen del rol de la cuenta, formulario `POST /oauth/authorize` con campos `username`, `password`, campos ocultos (`client_id`, `redirect_uri`, `code_challenge`, `code_challenge_method`, `state`, `csrf_token`), manejo visible de `error_message` (si falla login) y pie discreto recordando los 3 roles demo disponibles (`viewer`, `operator`, `admin`, **sin mostrar contraseñas**).

## 4. Restricciones Estrictas
- **Cero verborragia:** Prohibido agregar párrafos largos explicando qué es MCP o textos de relleno.
- **Cero código monolítico:** Separar CSS en `tokens.css` y `app.css`; separar JS en módulos pequeños (`static/js/api.js`, `static/js/dashboard.js`).
- **Accesibilidad y Responsive:** Navegación por teclado, etiquetas `<label>` vinculadas, contraste legible y tablas con desplazamiento horizontal controlado en pantallas móviles.

## 5. Criterios de Aceptación
- [ ] *Design Tokens* documentados en `AGENTS.md` local tras aprobación del usuario.
- [ ] Dashboard renderiza correctamente en escritorio y móvil sin desbordamientos.
- [ ] El modal muestra `extra_data` formateado y responde a teclado (`Escape`).
- [ ] El formulario OAuth envía todos los parámetros ocultos requeridos por `POST /oauth/authorize` y nunca expone contraseñas en el HTML.
- [ ] `docs/STATE.md` actualizado.