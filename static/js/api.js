// Typed read-only HTTP client aligned with Handoffs 02, 04, and 05 contracts.
import {
  getMockAuditLogs,
  getMockHealth,
  getMockRucDetail,
  getMockRucList,
} from "./mocks.js";

/**
 * @typedef {Object} HealthResponse
 * @property {"ok"|"degraded"} status
 * @property {"connected"|"unreachable"} database
 */

/**
 * @typedef {Object} RucSummaryDTO
 * @property {string} ruc
 * @property {string} business_name
 * @property {string|null} [trade_name]
 * @property {string} taxpayer_type
 * @property {string} status
 * @property {string} condition
 * @property {string|null} [department]
 * @property {string} updated_at
 */

/**
 * @typedef {Object} RucDetailDTO
 * @property {string} ruc
 * @property {string} business_name
 * @property {string|null} [trade_name]
 * @property {string} taxpayer_type
 * @property {string} status
 * @property {string} condition
 * @property {string|null} [start_date]
 * @property {string|null} [fiscal_address]
 * @property {string|null} [department]
 * @property {string|null} [province]
 * @property {string|null} [district]
 * @property {string|null} [economic_activity]
 * @property {string|null} [source_notes]
 * @property {Record<string, unknown>} extra_data
 * @property {string|null} [created_by_username]
 * @property {string|null} [updated_by_username]
 * @property {string} created_at
 * @property {string} updated_at
 */

/**
 * @typedef {Object} RucListResponse
 * @property {RucSummaryDTO[]} items
 * @property {number} total
 * @property {{ total_rucs: number, active_rucs: number }} stats
 */

/**
 * @typedef {Object} AuditLogDTO
 * @property {number} id
 * @property {string|null} [user_id]
 * @property {string} username
 * @property {string} role
 * @property {string} tool_name
 * @property {string|null} [target_ruc]
 * @property {"ALLOWED"|"DENIED"|"ERROR"} decision
 * @property {string|null} [detail]
 * @property {string} created_at
 */

/**
 * @typedef {Object} AuditLogListResponse
 * @property {AuditLogDTO[]} items
 * @property {number} total
 * @property {{ allowed: number, denied: number, error: number }} stats
 */

export class ApiClientError extends Error {
  /**
   * @param {string} message
   * @param {number} statusCode
   * @param {unknown} [cause]
   */
  constructor(message, statusCode = 0, cause = undefined) {
    super(message);
    this.name = "ApiClientError";
    this.statusCode = statusCode;
    this.cause = cause;
  }
}

function isExplicitMockModeEnabled() {
  return document.body?.dataset?.useMocks === "true";
}

/**
 * Perform a JSON GET request without silent mock fallback on failure.
 * @param {string} path
 * @param {{ signal?: AbortSignal, allowStatusCodes?: number[] }} [options]
 */
async function requestJson(path, options = {}) {
  const { signal, allowStatusCodes = [] } = options;

  let response;
  try {
    response = await fetch(path, {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal,
    });
  } catch (networkError) {
    if (networkError?.name === "AbortError") {
      throw networkError;
    }
    console.error(`[ApiClient] Network failure requesting ${path}:`, networkError);
    throw new ApiClientError(
      "No fue posible establecer conexión con el servidor.",
      0,
      networkError,
    );
  }

  const isAllowedNonOk = allowStatusCodes.includes(response.status);
  if (!response.ok && !isAllowedNonOk) {
    let errorDetail = `HTTP ${response.status}`;
    try {
      const errorPayload = await response.json();
      if (typeof errorPayload?.detail === "string") {
        errorDetail = errorPayload.detail;
      }
    } catch {
      // Non-JSON error body; retain HTTP status detail for logging.
    }
    console.error(`[ApiClient] Request failed on ${path} (${response.status}): ${errorDetail}`);
    throw new ApiClientError(
      response.status === 404
        ? "El registro solicitado no existe."
        : "El servidor no pudo procesar la consulta en este momento.",
      response.status,
      errorDetail,
    );
  }

  try {
    return await response.json();
  } catch (parseError) {
    console.error(`[ApiClient] Invalid JSON payload on ${path}:`, parseError);
    throw new ApiClientError(
      "La respuesta recibida del servidor tiene un formato inválido.",
      response.status,
      parseError,
    );
  }
}

/**
 * Fetch application and database health status from GET /health.
 * @param {{ signal?: AbortSignal }} [options]
 * @returns {Promise<HealthResponse>}
 */
export async function fetchHealth(options = {}) {
  if (isExplicitMockModeEnabled()) {
    return getMockHealth();
  }
  return requestJson("/health", {
    signal: options.signal,
    allowStatusCodes: [503],
  });
}

/**
 * Fetch paginated RUC summaries and KPI counters from GET /api/v1/rucs.
 * @param {{ q?: string, status?: string, limit?: number, offset?: number, signal?: AbortSignal }} [params]
 * @returns {Promise<RucListResponse>}
 */
export async function fetchRucs(params = {}) {
  const { q = "", status = "", limit = 50, offset = 0, signal } = params;
  if (isExplicitMockModeEnabled()) {
    return getMockRucList({ q, status });
  }

  const searchParams = new URLSearchParams();
  if (q.trim()) {
    searchParams.set("q", q.trim());
  }
  if (status.trim()) {
    searchParams.set("status", status.trim());
  }
  searchParams.set("limit", String(limit));
  searchParams.set("offset", String(offset));

  return requestJson(`/api/v1/rucs?${searchParams.toString()}`, { signal });
}

/**
 * Fetch complete RUC taxpayer record from GET /api/v1/rucs/{ruc}.
 * @param {string} ruc
 * @param {{ signal?: AbortSignal }} [options]
 * @returns {Promise<RucDetailDTO>}
 */
export async function fetchRucDetail(ruc, options = {}) {
  const cleanRuc = encodeURIComponent(ruc.trim());
  if (isExplicitMockModeEnabled()) {
    const found = getMockRucDetail(ruc.trim());
    if (!found) {
      throw new ApiClientError("El registro solicitado no existe.", 404);
    }
    return found;
  }
  return requestJson(`/api/v1/rucs/${cleanRuc}`, { signal: options.signal });
}

/**
 * Fetch paginated MCP audit logs and decision KPIs from GET /api/v1/audit-logs.
 * @param {{ role?: string, decision?: string, limit?: number, offset?: number, signal?: AbortSignal }} [params]
 * @returns {Promise<AuditLogListResponse>}
 */
export async function fetchAuditLogs(params = {}) {
  const { role = "", decision = "", limit = 50, offset = 0, signal } = params;
  if (isExplicitMockModeEnabled()) {
    return getMockAuditLogs({ role, decision });
  }

  const searchParams = new URLSearchParams();
  if (role.trim()) {
    searchParams.set("role", role.trim());
  }
  if (decision.trim()) {
    searchParams.set("decision", decision.trim());
  }
  searchParams.set("limit", String(limit));
  searchParams.set("offset", String(offset));

  return requestJson(`/api/v1/audit-logs?${searchParams.toString()}`, { signal });
}
