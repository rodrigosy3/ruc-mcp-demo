# ADR-001: Monolito Python con SSR (Jinja2 + CSS/JS Nativo) en Servicio Único

- **Estado:** Aceptado
- **Nivel de abstracción:** Sistemas / Frontend

## Contexto
El proyecto es una demostración pedagógica de un servidor MCP remoto para el dueño de una empresa de software, con un dashboard web estrictamente de solo lectura para visualizar RUCs y logs de auditoría en tiempo real (o por recarga).

## Decisión
Construir la aplicación como un monolito modular 100% Python (`FastAPI` + `MCP SDK` + `Jinja2` + CSS y JS nativos en `templates/` y `static/`), desplegado en un único servicio en Railway junto a PostgreSQL gestionado.

## Trade-offs
- **Se gana:** Un solo runtime (sin Node.js ni compilación dual), cero problemas de CORS, estructura de carpetas limpia para explicar el código MCP al docente y despliegue simple en Railway.
- **Se sacrifica:** Menor reactividad automática que una SPA en React; se mitiga con un botón de actualización y llamadas `fetch` ligeras contra `/api/v1/rucs` y `/api/v1/audit-logs`.