# ADR-003: Escritura en Dos Pasos, Validación SUNAT Módulo 11 y RBAC en Doble Capa

- **Estado:** Aceptado
- **Nivel de abstracción:** Aplicación / Patrones de Diseño

## Contexto
Permitir que un LLM inserte o modifique registros en una base de datos corporativa conlleva riesgos de alucinación de datos, sobrescritura silenciosa de registros válidos y escalamiento de privilegios.

## Decisión
1. **Validación determinística:** Todo RUC ingresado se valida en servidor (11 dígitos, prefijos `10`/`15`/`17`/`20` y algoritmo oficial módulo 11 de SUNAT).
2. **Separación `create_ruc` vs. `update_ruc`:** `create_ruc` rechaza cualquier RUC ya existente devolviendo el registro guardado para forzar confirmación humana antes de invocar `update_ruc`.
3. **RBAC en doble capa + Auditoría:** Los roles (`viewer`, `operator`, `admin`) se aplican filtrando `tools/list` y revalidando obligatoriamente dentro de `tools/call`. Toda invocación queda registrada en `audit_logs` con resultado `ALLOWED`, `DENIED` o `ERROR`.

## Trade-offs
- **Se gana:** Cumplimiento real del principio *Zero Trust* (confianza cero) y evidencia visual inmediata de bloqueos de seguridad en el dashboard.
- **Se sacrifica:** Un turno conversacional extra en ChatGPT cuando el usuario desea sobrescribir un RUC existente.