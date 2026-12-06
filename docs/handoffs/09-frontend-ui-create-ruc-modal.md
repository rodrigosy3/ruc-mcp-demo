# Handoff 09 — Modal UI para Registro Manual de RUC en el Dashboard

- **Rol asignado:** `frontend-ui`
- **Dependencias previas:** `05-frontend-ui-dashboard-y-login.md` completado; contrato API definido en `08-backend-dashboard-create-ruc.md`.
- **Archivos dentro de alcance:** `templates/dashboard.html`, `templates/partials/dashboard_header.html`, `templates/partials/ruc_tab.html`, `templates/partials/ruc_create_modal.html` (nuevo), `static/css/app.css`, `static/js/api.js`, `static/js/modal.js`, `static/js/dashboard.js`, `static/js/mocks.js`, `docs/STATE.md`.

## 1. Objetivo
Agregar en la pestaña **Directorio RUC** un botón `"Registrar RUC"` y su modal accesible para crear manualmente un contribuyente vía `POST /api/v1/rucs`, exponiendo claramente la estructura completa de `RucCreateDTO` (5 campos obligatorios + 9 opcionales, incluido `extra_data` JSON) dentro del sistema de diseño vigente (`AGENTS.md` §5).

## 2. Contrato de Interfaz y Estructura de Datos
1. **Ajuste de etiqueta de ámbito (`templates/partials/dashboard_header.html`):**
   - Actualizar `<span class="brand-scope">Solo lectura</span>` a un texto coherente con el nuevo alcance (ej. `Consola web + Auditoría`).
2. **Disparador (`templates/partials/ruc_tab.html`):**
   - Agregar botón primario `<button type="button" id="open-create-ruc-btn" class="btn btn--primary">Registrar RUC</button>` dentro de `.filter-bar` (junto al resumen o controles de filtro, manteniendo alineación limpia en escritorio y móvil).
3. **Nuevo Modal (`templates/partials/ruc_create_modal.html`, incluido en `templates/dashboard.html` dentro de `{% block overlays %}`):**
   - Respetar estructura accesible de `ruc_detail_modal.html` (`role="dialog"`, `aria-modal="true"`, trap de foco, cierre por `Escape`, botón cerrar y clic en backdrop; sin perder datos del formulario si falla el envío).
   - **Sección 1 — Campos obligatorios (marcados visualmente con etiqueta `"Obligatorio"`):**
     - `ruc`: `<input type="text" maxlength="11" inputmode="numeric" pattern="\d{11}" required>` + texto de ayuda indicando prefijos válidos (`10`, `15`, `17`, `20`) y validación módulo 11 SUNAT.
     - `business_name`: texto requerido (`maxlength="255"`).
     - `taxpayer_type`: texto o selector con sugerencias comunes (`SOCIEDAD ANONIMA CERRADA`, `EMPRESA INDIVIDUAL DE RESP. LTDA`, `PERSONA NATURAL CON NEGOCIO`, etc. vía `<datalist>` para permitir texto libre hasta `maxlength="100"`).
     - `status`: `<select required>` con valores `ACTIVO`, `SUSPENSION TEMPORAL`, `BAJA DE OFICIO`, `BAJA DEFINITIVA`.
     - `condition`: `<select required>` con valores `HABIDO`, `NO HABIDO`, `PENDIENTE`.
   - **Sección 2 — Campos opcionales:**
     - `trade_name` (`maxlength="255"`), `start_date` (`type="date"`), `fiscal_address` (`textarea` o `input`), `department` (`maxlength="100"`), `province` (`maxlength="100"`), `district` (`maxlength="100"`), `economic_activity`, `source_notes`.
     - `extra_data`: `<textarea class="mono">` inicializado con `{}` para editar el objeto JSONB (mostrar ejemplo discreto de estructura JSON válida).
   - **Sección 3 — Vista previa / ayuda opcional de estructura (colapsable o discreta, sin verborragia):**
     - Mostrar o actualizar una nota sobria con los nombres exactos de clave (`ruc`, `business_name`, `extra_data`, etc.) para cumplir el objetivo pedagógico de conocer la estructura real de registro.

## 3. Contrato JavaScript (`static/js/`)
- **`static/js/api.js`:**
  - Agregar `createRuc(payload, { signal } = {})` enviando `POST /api/v1/rucs` con `Content-Type: application/json`.
  - Si `response.status === 422` o `409`, extraer `message` y `details` del cuerpo JSON y lanzar `ApiClientError` preservando `details` para renderizar mensajes accionables en el modal.
  - Soportar modo mock en `static/js/mocks.js` cuando `window.__RUC_MOCKS__` esté activo.
- **Validación cliente previa al envío:**
  - Verificar que los campos requeridos no estén vacíos tras `.trim()`.
  - Parsear `extra_data`: si está vacío enviar `{}`; si no es JSON válido o no es un objeto plano (ej. es array, número o string), bloquear envío y mostrar error claro en el modal sin llamar a la API.
  - Omitir o enviar `null` en campos opcionales vacíos (especialmente `start_date: null` cuando el input `date` queda vacío, para evitar error `422` de Pydantic).
- **Manejo de respuesta en el modal:**
  - Estado de envío: deshabilitar botón `"Guardar RUC"` con texto `"Guardando..."` durante la petición.
  - `201 Created`: limpiar formulario, cerrar modal, recargar tabla RUC + KPIs (`GET /api/v1/rucs`) manteniendo los filtros actuales (o limpiándolos si ocultaran el nuevo registro) y notificar brevemente en un banner o región `aria-live`.
  - `422` (ej. módulo 11 inválido) o `409 Conflict` (duplicado): mostrar banner de error dentro del modal (incluyendo si `409` trae `existing_record.business_name`) sin borrar los campos tipeados.

## 4. Restricciones Estrictas
- Cero librerías externas, cero CDN, cero estilos inline y respeto total a los tokens de `static/css/tokens.css` y `AGENTS.md` §5.
- Cero `innerHTML` con datos de usuario (prevenir XSS usando `textContent` / creación DOM segura).

## 5. Criterios de Aceptación
- [ ] Botón `"Registrar RUC"` abre el modal con los 14 campos de `RucCreateDTO` claramente diferenciados entre obligatorios y opcionales.
- [ ] Validación local de `extra_data` JSON objeto y manejo limpio de `start_date` vacío (`null`).
- [ ] Errores `422` (Mod-11) y `409` (duplicado) se muestran dentro del modal conservando los datos ingresados.
- [ ] Tras `201 Created`, el nuevo RUC aparece en la tabla y actualiza los KPIs de `Directorio RUC` sin recargar la página.
- [ ] Navegación por teclado, foco trap, cierre con `Escape` y diseño responsive verificados.
- [ ] `docs/STATE.md` actualizado marcando este handoff como `COMPLETADO`.
