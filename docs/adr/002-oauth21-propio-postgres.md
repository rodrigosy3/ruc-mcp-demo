# ADR-002: Proveedor OAuth 2.1 Propio (PKCE + DCR) Persistido en PostgreSQL

- **Estado:** Aceptado
- **Nivel de abstracción:** Sistemas / Seguridad

## Contexto
Los clientes MCP remotos (ChatGPT web/móvil y MCP Inspector) requieren autenticación OAuth 2.1 con descubrimiento de metadatos (`/.well-known/*`), registro dinámico de clientes (**DCR**) y **PKCE** (`S256`). La demo debe además ser replicable en los servidores privados locales de una empresa sin depender de SaaS externos.

## Decisión
Implementar los endpoints estándar de OAuth 2.1 dentro del propio backend FastAPI, persistiendo `oauth_clients` y `oauth_auth_codes` en PostgreSQL y emitiendo JWT firmados (`HS256`, vigencia 4 horas) que transportan el rol del usuario en el claim `role` y `scope`.

## Trade-offs
- **Se gana:** Independencia total de proveedores pagos (Auth0/Clerk), transparencia pedagógica del flujo en código y resistencia ante reinicios de contenedor en Railway al no guardar códigos PKCE en memoria RAM.
- **Se sacrifica:** Se omite rotación compleja de *refresh tokens* por tratarse de una demo; se mitiga el riesgo de *Open Redirect* en DCR validando estrictamente esquemas `https://` (o `http://localhost` / `http://127.0.0.1` en local) y exigiendo coincidencia exacta de `redirect_uri`.