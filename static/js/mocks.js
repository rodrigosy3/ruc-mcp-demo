// Explicit opt-in development mocks (inactive in production; never used as error fallback).

const MOCK_RUCS = [
  {
    ruc: "20601820111",
    business_name: "SERVICIOS GENERALES SIHUES E.I.R.L.",
    trade_name: null,
    taxpayer_type: "E.I.R.L.",
    status: "ACTIVO",
    condition: "HABIDO",
    start_date: "2023-03-03",
    fiscal_address: "AV. MUNICIPALIDAD NRO. 240",
    department: "Ica",
    province: "Ica",
    district: "Ica",
    economic_activity: "Actividades de servicios empresariales",
    source_notes: "Registro de muestra en modo mock explícito",
    extra_data: {
      billing_system: "ELECTRONICO_SEE",
      padrones: ["NINGUNO"],
    },
    created_by_username: "admin",
    updated_by_username: "admin",
    created_at: "2026-01-10T14:00:00Z",
    updated_at: "2026-01-10T14:00:00Z",
  },
];

const MOCK_AUDIT_LOGS = [
  {
    id: 1,
    user_id: null,
    username: "viewer",
    role: "viewer",
    tool_name: "delete_ruc",
    target_ruc: "20601820111",
    decision: "DENIED",
    detail: "El rol 'viewer' no tiene permisos para ejecutar la herramienta 'delete_ruc'",
    created_at: "2026-01-10T14:05:00Z",
  },
];

export function getMockHealth() {
  return { status: "ok", database: "connected" };
}

export function getMockRucList({ q = "", status = "" } = {}) {
  const normalizedQuery = q.trim().toLowerCase();
  const normalizedStatus = status.trim().toUpperCase();

  const filtered = MOCK_RUCS.filter((item) => {
    const matchesQuery =
      !normalizedQuery ||
      item.ruc.includes(normalizedQuery) ||
      item.business_name.toLowerCase().includes(normalizedQuery) ||
      (item.trade_name && item.trade_name.toLowerCase().includes(normalizedQuery));
    const matchesStatus = !normalizedStatus || item.status.toUpperCase() === normalizedStatus;
    return matchesQuery && matchesStatus;
  });

  return {
    items: filtered,
    total: filtered.length,
    stats: {
      total_rucs: MOCK_RUCS.length,
      active_rucs: MOCK_RUCS.filter((r) => r.status === "ACTIVO").length,
    },
  };
}

export function getMockRucDetail(ruc) {
  return MOCK_RUCS.find((item) => item.ruc === ruc) || null;
}

export function getMockAuditLogs({ role = "", decision = "" } = {}) {
  const normalizedRole = role.trim().toLowerCase();
  const normalizedDecision = decision.trim().toUpperCase();

  const filtered = MOCK_AUDIT_LOGS.filter((log) => {
    const matchesRole = !normalizedRole || log.role.toLowerCase() === normalizedRole;
    const matchesDecision = !normalizedDecision || log.decision === normalizedDecision;
    return matchesRole && matchesDecision;
  });

  return {
    items: filtered,
    total: filtered.length,
    stats: {
      allowed: MOCK_AUDIT_LOGS.filter((l) => l.decision === "ALLOWED").length,
      denied: MOCK_AUDIT_LOGS.filter((l) => l.decision === "DENIED").length,
      error: MOCK_AUDIT_LOGS.filter((l) => l.decision === "ERROR").length,
    },
  };
}
