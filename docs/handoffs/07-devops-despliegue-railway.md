# Handoff 07 — Empaquetado para Railway y Guía de Auditoría con MCP Inspector

- **Rol asignado:** `devops`
- **Dependencias previas:** Handoff `06-qa-auditor-verificacion.md` en estado `APROBADO`.
- **Archivos dentro de alcance:** `Dockerfile`, `railway.toml`, `.dockerignore`, `.env.example`, `docs/STATE.md`.

## 1. Objetivo
Preparar el empaquetado Docker y configuración específica de Railway para desplegar el servicio único conectado a PostgreSQL gestionado, más la guía de verificación paso a paso con MCP Inspector y ChatGPT.

## 2. Especificaciones Técnicas
- **`Dockerfile`:**
  - Imagen base Python 3.11-slim (por defecto etapa simple según política de `devops.md`, verificando `.dockerignore` actualizado).
  - **Compuerta obligatoria:** Antes de escribir la versión final para producción en Railway, preguntar al usuario si autoriza aplicar optimización (*multi-stage build* + usuario `non-root`) y añadir configuración de `HEALTHCHECK` en `/health`.
  - Comando de arranque que ejecute migraciones versionadas (`alembic upgrade head`) antes de iniciar Uvicorn escuchando en `0.0.0.0` y el puerto dinámico `${PORT:-8000}` con `--proxy-headers --forwarded-allow-ips="*"` (indispensable detrás del proxy HTTPS de Railway para que OAuth genere URLs `https://` correctas).
- **`railway.toml`:** Configurar `healthcheckPath = "/health"` y política de reinicio (`ON_FAILURE`) si el usuario aprueba la compuerta de observabilidad.
- **Validación local obligatoria:** Construir la imagen en local (`docker build`) y verificar arranque contra el PostgreSQL de `docker-compose.yml` sin errores.

## 3. Prohibiciones y Entrega Manual
- Prohibido ejecutar `railway up`, `git push` o manipular secretos reales en la nube.
- Entregar al usuario en el cierre:
  1. Lista exacta de variables de entorno a cargar en el panel de Railway (`DATABASE_URL` vinculada al plugin Postgres, `BASE_URL` con el dominio `https://<app>.up.railway.app`, `JWT_SECRET_KEY` generada aleatoriamente y `SEED_*_PASSWORD`).
  2. Comandos exactos para auditar el servidor local y remoto usando `npx @modelcontextprotocol/inspector` (probando login OAuth con `viewer`, `operator` y `admin`).
  3. Pasos exactos para conectar `https://<app>.up.railway.app/mcp` en ChatGPT y demostrar el cambio de rol.

## 4. Criterios de Aceptación
- [ ] `docker build` completa sin errores en local.
- [ ] Contenedor ejecuta `alembic upgrade head` y levanta respondiendo `200 OK` en `/health`.
- [ ] Cero secretos incrustados en `Dockerfile` ni `railway.toml`.
- [ ] `docs/STATE.md` actualizado cerrando la Fase de Implementación.