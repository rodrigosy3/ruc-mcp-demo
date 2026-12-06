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

const SUNAT_WEIGHTS = [5, 4, 3, 2, 7, 6, 5, 4, 3, 2];
const VALID_RUC_PREFIXES = new Set(["10", "15", "17", "20"]);

function validateSunatRucMock(value) {
  if (typeof value !== "string" || !/^\d{11}$/.test(value)) {
    return "El RUC debe contener exactamente 11 dígitos numéricos";
  }
  if (!VALID_RUC_PREFIXES.has(value.slice(0, 2))) {
    return "El RUC debe iniciar con un prefijo válido SUNAT (10, 15, 17 o 20)";
  }
  let weightedSum = 0;
  for (let i = 0; i < 10; i += 1) {
    weightedSum += Number(value[i]) * SUNAT_WEIGHTS[i];
  }
  const diff = 11 - (weightedSum % 11);
  const expectedDigit = diff === 10 ? 0 : diff === 11 ? 1 : diff;
  if (Number(value[10]) !== expectedDigit) {
    return "Dígito verificador SUNAT (módulo 11) inválido";
  }
  return null;
}

export function getMockRucDetail(ruc) {
  return MOCK_RUCS.find((item) => item.ruc === ruc) || null;
}

export function createMockRuc(payload) {
  const rucError = validateSunatRucMock(payload?.ruc);
  if (rucError) {
    throw {
      statusCode: 422,
      message: "Invalid request parameters",
      details: [{ loc: ["body", "ruc"], msg: rucError, type: "value_error" }],
    };
  }

  const requiredFields = ["business_name", "taxpayer_type", "status", "condition"];
  const missingDetails = [];
  for (const field of requiredFields) {
    if (typeof payload?.[field] !== "string" || !payload[field].trim()) {
      missingDetails.push({
        loc: ["body", field],
        msg: "El campo no puede estar vacío",
        type: "value_error",
      });
    }
  }
  if (missingDetails.length > 0) {
    throw {
      statusCode: 422,
      message: "Invalid request parameters",
      details: missingDetails,
    };
  }

  const existing = getMockRucDetail(payload.ruc);
  if (existing) {
    throw {
      statusCode: 409,
      message: "El RUC ya existe en la base de datos. No se permite sobrescribir desde el alta manual.",
      details: { existing_record: existing },
    };
  }

  const nowIso = new Date().toISOString();
  const created = {
    ruc: payload.ruc.trim(),
    business_name: payload.business_name.trim(),
    trade_name: payload.trade_name || null,
    taxpayer_type: payload.taxpayer_type.trim(),
    status: payload.status.trim(),
    condition: payload.condition.trim(),
    start_date: payload.start_date || null,
    fiscal_address: payload.fiscal_address || null,
    department: payload.department || null,
    province: payload.province || null,
    district: payload.district || null,
    economic_activity: payload.economic_activity || null,
    source_notes: payload.source_notes || null,
    extra_data: payload.extra_data && typeof payload.extra_data === "object" ? payload.extra_data : {},
    created_by_username: null,
    updated_by_username: null,
    created_at: nowIso,
    updated_at: nowIso,
  };
  MOCK_RUCS.unshift(created);
  return created;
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
