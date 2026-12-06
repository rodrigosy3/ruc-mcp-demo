# ADR-004: Alta Manual de RUC desde el Dashboard sin Login ni Auditoría MCP

- **Estado:** Aceptado
- **Nivel de abstracción:** Sistemas / Aplicación

## Contexto
Durante la demostración pedagógica se requiere poder registrar manualmente un RUC desde la interfaz web (`/`) mediante un modal, con el fin de visualizar e inspeccionar la estructura completa exigida (`RucCreateDTO`) antes o durante las pruebas con el servidor MCP.

## Decisión
1. **Endpoint REST dedicado en Dashboard:** Exponer `POST /api/v1/rucs` en `app/api/dashboard_routes.py` reutilizando `RucCreateDTO` (validación estricta y algoritmo SUNAT módulo 11) y `RucRepository`, a través de un método separado `RucService.create_ruc_from_dashboard`.
2. **Acceso abierto en demo (sin login en `/`):** No exigir autenticación OAuth ni credenciales en el formulario web de alta manual, manteniendo `rucs.created_by = NULL` y `rucs.updated_by = NULL` (columnas ya opcionales en el esquema). Las operaciones de actualización (`update_ruc`) y eliminación (`delete_ruc`) siguen exclusivas de `/mcp` bajo OAuth 2.1 + RBAC.
3. **Separación de `audit_logs`:** El alta manual desde `/` **no** inserta filas en `audit_logs`, reservando dicha tabla estrictamente para la trazabilidad de llamadas al servidor MCP (`/mcp`).
4. **Regla de duplicados:** Si el RUC ya existe, `POST /api/v1/rucs` rechaza la operación con `409 Conflict` devolviendo los datos actuales sin sobrescribir.

## Trade-offs
- **Se gana:** Fricción cero para demostrar la estructura real de registro RUC en vivo, reutilizando íntegramente las validaciones Pydantic/SUNAT existentes y sin requerir migraciones de base de datos.
- **Se sacrifica:** Superficie de escritura abierta si la URL pública del Dashboard queda expuesta sin red privada o control de acceso externo; aceptado explícitamente para el alcance pedagógico del proyecto.
