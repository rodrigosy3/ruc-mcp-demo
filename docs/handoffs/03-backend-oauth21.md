# Handoff 03 — Servidor de Autorización OAuth 2.1 (PKCE + DCR + JWT)

- **Rol asignado:** `backend`
- **Dependencias previas:** `02-backend-core-y-bd.md` completado.
- **Archivos dentro de alcance:** `app/core/security.py`, `app/schemas/oauth.py`, `app/repositories/user_repository.py`, `app/repositories/oauth_repository.py`, `app/services/oauth_service.py`, `app/api/oauth_routes.py`, `app/main.py`, `tests/unit/test_oauth_pkce.py`, `docs/STATE.md`.

## 1. Objetivo
Implementar el flujo completo de OAuth 2.1 con descubrimiento de metadatos, registro dinámico de clientes (**DCR**), **PKCE** (`S256`) y emisión/verificación de JWT firmados para autenticar clientes MCP remotos (ChatGPT y MCP Inspector).

## 2. Contrato Estricto de Endpoints

### A. Metadatos de Descubrimiento
1. **`GET /.well-known/oauth-protected-resource`** (y alias `/.well-known/oauth-protected-resource/mcp` si el cliente consulta con sufijo de ruta)
   - `200 OK` JSON:
```json
{
  "resource": "<BASE_URL>/mcp",
  "authorization_servers": ["<BASE_URL>"],
  "scopes_supported": ["viewer", "operator", "admin"],
  "bearer_methods_supported": ["header"]
}
```
2. **`GET /.well-known/oauth-authorization-server`**
   - `200 OK` JSON:
```json
{
  "issuer": "<BASE_URL>",
  "authorization_endpoint": "<BASE_URL>/oauth/authorize",
  "token_endpoint": "<BASE_URL>/oauth/token",
  "registration_endpoint": "<BASE_URL>/oauth/register",
  "response_types_supported": ["code"],
  "grant_types_supported": ["authorization_code"],
  "code_challenge_methods_supported": ["S256"],
  "token_endpoint_auth_methods_supported": ["none"],
  "scopes_supported": ["viewer", "operator", "admin"]
}
```

### B. Registro Dinámico de Clientes (DCR)
3. **`POST /oauth/register`**
   - Entrada JSON: `{"client_name": "string", "redirect_uris": ["https://..."], "grant_types": ["authorization_code"], "response_types": ["code"], "token_endpoint_auth_method": "none"}`
   - **Validación anti-Open Redirect:** Cada URI en `redirect_uris` debe usar `https://`, o `http://localhost` / `http://127.0.0.1` únicamente para pruebas locales. Rechazar cualquier otro esquema (`javascript:`, `http://` externo) con `400 Bad Request`.
   - Respuesta `201 Created`:
```json
{
  "client_id": "mcp_cli_<random>",
  "client_name": "string",
  "redirect_uris": ["..."],
  "grant_types": ["authorization_code"],
  "response_types": ["code"],
  "token_endpoint_auth_method": "none"
}
```

### C. Autorización y Login
4. **`GET /oauth/authorize`**
   - Query params obligatorios: `response_type=code`, `client_id`, `redirect_uri`, `code_challenge`, `code_challenge_method=S256`; opcional: `state`, `scope`.
   - Valida que `client_id` exista y que `redirect_uri` coincida **exactamente** con una URI registrada. Si falla -> `400 Bad Request` (nunca redirigir a URI no validada).
   - Renderiza la plantilla `templates/oauth_login.html` (dejar un fallback HTML plano mínimo si `frontend-ui` aún no ejecutó el Handoff 05, pasando el contexto: `client_name`, `client_id`, `redirect_uri`, `code_challenge`, `code_challenge_method`, `state`, `csrf_token`, `error_message`).
5. **`POST /oauth/authorize`**
   - Form data (`application/x-www-form-urlencoded`): `username`, `password`, `client_id`, `redirect_uri`, `code_challenge`, `code_challenge_method`, `state`, `csrf_token`.
   - Valida `csrf_token` (cookie `HttpOnly`, `SameSite=Lax`), credenciales y `is_active=True`.
   - Si credenciales inválidas -> re-renderiza login con `401 Unauthorized` y mensaje genérico `"Credenciales inválidas"`.
   - Si válidas -> genera `code` criptográfico (TTL 5 min), guarda en `oauth_auth_codes` con `scope=user.role` y responde `302 Found` a `<redirect_uri>?code=<code>&state=<state>`.

### D. Intercambio de Token
6. **`POST /oauth/token`**
   - Form data (`application/x-www-form-urlencoded`): `grant_type=authorization_code`, `code`, `redirect_uri`, `client_id`, `code_verifier`.
   - Verifica en transacción: `code` existe, `used == False`, no expirado, coincide `client_id` y `redirect_uri`, y `BASE64URL_NO_PAD(SHA256(code_verifier)) == code_challenge`.
   - Marca `used = True` con *rollback* ante cualquier fallo.
   - Emite JWT (`HS256`, TTL 4 horas) con claims: `sub` (UUID usuario), `username`, `role`, `scope`, `iss` (`BASE_URL`), `aud` (`<BASE_URL>/mcp`), `iat`, `exp`.
   - Respuesta `200 OK`:
```json
{
  "access_token": "<jwt>",
  "token_type": "Bearer",
  "expires_in": 14400,
  "scope": "operator"
}
```
   - Errores OAuth estándar (`400 Bad Request` JSON `{"error": "invalid_grant", "error_description": "..."}`).

### E. Dependencia de Verificación Bearer (Para Handoff 04)
- Exponer utilidad `verify_bearer_token(token: str) -> AuthenticatedUser` en `app/core/security.py` que valide firma, expiración, `iss` y `aud`.

## 3. Criterios de Aceptación
- [ ] Pruebas unitarias en `tests/unit/test_oauth_pkce.py` cubren: verificación S256 válida/inválida, rechazo de código reutilizado (`used=True`), rechazo de código expirado y rechazo de `redirect_uri` no registrada o insegura.
- [ ] Todos los endpoints respetan los códigos HTTP y estructuras JSON contratadas.
- [ ] `docs/STATE.md` actualizado.