// Main Dashboard controller: global error boundary, KPIs, accessible tabs, filters, and tables.
import { fetchAuditLogs, fetchHealth, fetchRucs } from "./api.js";
import { createRucDetailModal, createRucFormModal } from "./modal.js";

const DATE_TIME_FORMATTER = new Intl.DateTimeFormat("es-PE", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

function formatTimestamp(isoString) {
  if (!isoString) {
    return "—";
  }
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) {
    return String(isoString);
  }
  return DATE_TIME_FORMATTER.format(parsed);
}

function resolveStatusVariant(rawStatus) {
  const upper = String(rawStatus || "").trim().toUpperCase();
  if (upper === "ACTIVO" || upper === "HABIDO" || upper === "ALLOWED") {
    return "badge--ok";
  }
  if (
    upper === "DENIED" ||
    upper.startsWith("BAJA") ||
    upper === "INACTIVO"
  ) {
    return "badge--danger";
  }
  if (
    upper === "ERROR" ||
    upper.includes("SUSPENSION") ||
    upper === "NO HABIDO" ||
    upper === "PENDIENTE"
  ) {
    return "badge--warn";
  }
  return "";
}

function createStatusBadge(label) {
  const span = document.createElement("span");
  const variant = resolveStatusVariant(label);
  span.className = variant ? `badge ${variant}` : "badge";

  const dot = document.createElement("span");
  dot.className = "badge__dot";
  dot.setAttribute("aria-hidden", "true");

  const text = document.createElement("span");
  text.textContent = label || "—";

  span.appendChild(dot);
  span.appendChild(text);
  return span;
}

function createRoleBadge(role) {
  const normalized = String(role || "").trim().toLowerCase();
  const span = document.createElement("span");
  if (normalized === "admin") {
    span.className = "badge badge--admin";
  } else if (normalized === "operator") {
    span.className = "badge badge--operator";
  } else {
    span.className = "badge";
  }
  span.textContent = normalized || "—";
  return span;
}

function registerGlobalErrorBoundary() {
  const banner = document.getElementById("runtime-error-banner");
  const bannerText = document.getElementById("runtime-error-text");
  const dismissBtn = document.getElementById("runtime-error-dismiss");

  if (!banner || !bannerText) {
    return;
  }

  function showSafeRuntimeBanner() {
    bannerText.textContent =
      "Ocurrió un error inesperado en la interfaz. Puedes actualizar los datos para continuar.";
    banner.hidden = false;
  }

  window.addEventListener("error", (event) => {
    console.error("[GlobalErrorHandler] Uncaught runtime exception:", event.error || event.message);
    showSafeRuntimeBanner();
  });

  window.addEventListener("unhandledrejection", (event) => {
    if (event.reason?.name === "AbortError") {
      return;
    }
    console.error("[GlobalErrorHandler] Unhandled promise rejection:", event.reason);
    showSafeRuntimeBanner();
  });

  dismissBtn?.addEventListener("click", () => {
    banner.hidden = true;
  });
}

function initDashboard() {
  registerGlobalErrorBoundary();

  // Header & KPI elements
  const healthBadge = document.getElementById("health-badge");
  const healthLabel = document.getElementById("health-label");
  const refreshAllBtn = document.getElementById("refresh-all-btn");

  const kpiTotalRucs = document.getElementById("kpi-total-rucs");
  const kpiActiveRucs = document.getElementById("kpi-active-rucs");
  const kpiAllowedOps = document.getElementById("kpi-allowed-ops");
  const kpiDeniedOps = document.getElementById("kpi-denied-ops");
  const kpiDeniedMeta = document.getElementById("kpi-denied-meta");

  // Tabs elements
  const tabButtons = [
    document.getElementById("tab-rucs"),
    document.getElementById("tab-audit"),
  ];
  const tabRucsCount = document.getElementById("tab-rucs-count");
  const tabAuditCount = document.getElementById("tab-audit-count");
  const panelRucs = document.getElementById("panel-rucs");
  const panelAudit = document.getElementById("panel-audit");

  // RUC tab elements
  const rucFilterForm = document.getElementById("ruc-filter-form");
  const rucSearchInput = document.getElementById("ruc-search-input");
  const rucStatusSelect = document.getElementById("ruc-status-select");
  const rucResultsSummary = document.getElementById("ruc-results-summary");
  const rucLoadingState = document.getElementById("ruc-loading-state");
  const rucEmptyState = document.getElementById("ruc-empty-state");
  const rucEmptyDesc = document.getElementById("ruc-empty-desc");
  const rucClearFiltersBtn = document.getElementById("ruc-clear-filters-btn");
  const rucErrorState = document.getElementById("ruc-error-state");
  const rucErrorMessage = document.getElementById("ruc-error-message");
  const rucRetryBtn = document.getElementById("ruc-retry-btn");
  const rucTableWrapper = document.getElementById("ruc-table-wrapper");
  const rucTableBody = document.getElementById("ruc-table-body");
  const openCreateRucBtn = document.getElementById("open-create-ruc-btn");
  const rucCreateFeedback = document.getElementById("ruc-create-feedback");
  const rucCreateFeedbackText = document.getElementById("ruc-create-feedback-text");
  const rucCreateFeedbackDismiss = document.getElementById("ruc-create-feedback-dismiss");

  // Audit tab elements
  const auditFilterForm = document.getElementById("audit-filter-form");
  const auditRoleSelect = document.getElementById("audit-role-select");
  const auditDecisionSelect = document.getElementById("audit-decision-select");
  const auditResultsSummary = document.getElementById("audit-results-summary");
  const auditLoadingState = document.getElementById("audit-loading-state");
  const auditEmptyState = document.getElementById("audit-empty-state");
  const auditEmptyDesc = document.getElementById("audit-empty-desc");
  const auditClearFiltersBtn = document.getElementById("audit-clear-filters-btn");
  const auditErrorState = document.getElementById("audit-error-state");
  const auditErrorMessage = document.getElementById("audit-error-message");
  const auditRetryBtn = document.getElementById("audit-retry-btn");
  const auditTableWrapper = document.getElementById("audit-table-wrapper");
  const auditTableBody = document.getElementById("audit-table-body");

  const rucModal = createRucDetailModal({ formatTimestamp, createStatusBadge });

  async function handleRucCreated(createdRecord) {
    const activeQuery = rucSearchInput.value.trim().toLowerCase();
    const activeStatus = rucStatusSelect.value.trim().toUpperCase();

    const matchesActiveQuery =
      !activeQuery ||
      createdRecord.ruc.toLowerCase().includes(activeQuery) ||
      createdRecord.business_name.toLowerCase().includes(activeQuery) ||
      (createdRecord.trade_name &&
        createdRecord.trade_name.toLowerCase().includes(activeQuery));
    const matchesActiveStatus =
      !activeStatus || createdRecord.status.toUpperCase() === activeStatus;

    if (!matchesActiveQuery) {
      rucSearchInput.value = "";
    }
    if (!matchesActiveStatus) {
      rucStatusSelect.value = "";
    }

    await loadRucs();

    if (rucCreateFeedback && rucCreateFeedbackText) {
      rucCreateFeedbackText.textContent =
        `RUC ${createdRecord.ruc} (${createdRecord.business_name}) registrado correctamente.`;
      rucCreateFeedback.hidden = false;
    }
  }

  const rucCreateModal = createRucFormModal({ onCreated: handleRucCreated });

  let rucsAbortController = null;
  let auditAbortController = null;
  let searchDebounceTimer = null;

  // Set 1 of the 4 exclusive view states per tab.
  function setRucState(state) {
    rucLoadingState.hidden = state !== "loading";
    rucEmptyState.hidden = state !== "empty";
    rucErrorState.hidden = state !== "error";
    rucTableWrapper.hidden = state !== "success";
  }

  function setAuditState(state) {
    auditLoadingState.hidden = state !== "loading";
    auditEmptyState.hidden = state !== "empty";
    auditErrorState.hidden = state !== "error";
    auditTableWrapper.hidden = state !== "success";
  }

  // Accessible tab switching with WAI-ARIA keyboard navigation.
  function activateTab(targetTabId, moveFocus = false) {
    for (const btn of tabButtons) {
      const isSelected = btn.id === targetTabId;
      btn.setAttribute("aria-selected", String(isSelected));
      btn.tabIndex = isSelected ? 0 : -1;
      if (isSelected && moveFocus) {
        btn.focus();
      }
    }
    panelRucs.hidden = targetTabId !== "tab-rucs";
    panelAudit.hidden = targetTabId !== "tab-audit";
  }

  for (let index = 0; index < tabButtons.length; index += 1) {
    const btn = tabButtons[index];
    btn.addEventListener("click", () => activateTab(btn.id, false));
    btn.addEventListener("keydown", (event) => {
      if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
        event.preventDefault();
        const nextIndex =
          event.key === "ArrowRight"
            ? (index + 1) % tabButtons.length
            : (index - 1 + tabButtons.length) % tabButtons.length;
        activateTab(tabButtons[nextIndex].id, true);
      } else if (event.key === "Home") {
        event.preventDefault();
        activateTab(tabButtons[0].id, true);
      } else if (event.key === "End") {
        event.preventDefault();
        activateTab(tabButtons[tabButtons.length - 1].id, true);
      }
    });
  }

  // Healthcheck status indicator
  async function loadHealth() {
    try {
      const health = await fetchHealth();
      const isOk = health.status === "ok" && health.database === "connected";
      healthBadge.className = isOk
        ? "health-pill health-pill--ok"
        : "health-pill health-pill--degraded";
      healthLabel.textContent = isOk
        ? "PostgreSQL conectado"
        : "Servicio degradado";
    } catch (error) {
      console.error("[Dashboard] Health check failed:", error);
      healthBadge.className = "health-pill health-pill--degraded";
      healthLabel.textContent = "Sin conexión al servidor";
    }
  }

  // Render RUC rows using safe DOM APIs (zero innerHTML interpolation).
  function renderRucRows(items) {
    rucTableBody.replaceChildren();

    for (const item of items) {
      const tr = document.createElement("tr");

      const tdRuc = document.createElement("td");
      tdRuc.className = "cell-ruc";
      tdRuc.textContent = item.ruc;

      const tdName = document.createElement("td");
      tdName.className = "cell-primary";
      tdName.textContent = item.business_name;
      if (item.trade_name) {
        const sub = document.createElement("span");
        sub.className = "cell-subtext";
        sub.textContent = item.trade_name;
        tdName.appendChild(sub);
      }

      const tdType = document.createElement("td");
      tdType.textContent = item.taxpayer_type;

      const tdStatus = document.createElement("td");
      tdStatus.appendChild(createStatusBadge(item.status));

      const tdCondition = document.createElement("td");
      tdCondition.appendChild(createStatusBadge(item.condition));

      const tdLocation = document.createElement("td");
      tdLocation.textContent = item.department || "—";

      const tdUpdated = document.createElement("td");
      tdUpdated.className = "cell-timestamp";
      tdUpdated.textContent = formatTimestamp(item.updated_at);

      const tdAction = document.createElement("td");
      tdAction.className = "cell-actions";
      const detailBtn = document.createElement("button");
      detailBtn.type = "button";
      detailBtn.className = "btn btn--compact";
      detailBtn.textContent = "Ver detalle";
      detailBtn.setAttribute("aria-label", `Ver detalle del RUC ${item.ruc}`);
      detailBtn.addEventListener("click", () => {
        rucModal.open(item.ruc, detailBtn);
      });
      tdAction.appendChild(detailBtn);

      tr.append(tdRuc, tdName, tdType, tdStatus, tdCondition, tdLocation, tdUpdated, tdAction);
      rucTableBody.appendChild(tr);
    }
  }

  async function loadRucs() {
    if (rucsAbortController) {
      rucsAbortController.abort();
    }
    rucsAbortController = new AbortController();

    const q = rucSearchInput.value;
    const status = rucStatusSelect.value;
    const hasActiveFilters = Boolean(q.trim() || status.trim());

    setRucState("loading");
    rucResultsSummary.textContent = "Consultando directorio...";

    try {
      const data = await fetchRucs({
        q,
        status,
        limit: 50,
        offset: 0,
        signal: rucsAbortController.signal,
      });

      kpiTotalRucs.textContent = String(data.stats.total_rucs);
      kpiActiveRucs.textContent = String(data.stats.active_rucs);
      tabRucsCount.textContent = String(data.total);

      if (data.items.length === 0) {
        rucResultsSummary.textContent = "0 coincidencias";
        rucEmptyDesc.textContent = hasActiveFilters
          ? "No se encontraron contribuyentes que coincidan con la búsqueda o el estado seleccionado."
          : "Aún no existen contribuyentes registrados en el padrón.";
        rucClearFiltersBtn.hidden = !hasActiveFilters;
        setRucState("empty");
        return;
      }

      renderRucRows(data.items);
      rucResultsSummary.textContent =
        data.total === 1
          ? "1 contribuyente mostrado"
          : `Mostrando ${data.items.length} de ${data.total} contribuyentes`;
      setRucState("success");
    } catch (error) {
      if (error?.name === "AbortError") {
        return;
      }
      console.error("[Dashboard] Failed loading RUCs:", error);
      rucResultsSummary.textContent = "Error de consulta";
      rucErrorMessage.textContent =
        error?.message || "No fue posible obtener el listado de RUCs.";
      setRucState("error");
    }
  }

  // Render chronological MCP audit_logs rows safely.
  function renderAuditRows(items) {
    auditTableBody.replaceChildren();

    for (const log of items) {
      const tr = document.createElement("tr");

      const tdDate = document.createElement("td");
      tdDate.className = "cell-timestamp";
      tdDate.textContent = formatTimestamp(log.created_at);

      const tdActor = document.createElement("td");
      const userSpan = document.createElement("span");
      userSpan.className = "actor-username";
      userSpan.textContent = log.username;
      tdActor.append(userSpan, createRoleBadge(log.role));

      const tdTool = document.createElement("td");
      const toolCode = document.createElement("code");
      toolCode.textContent = log.tool_name;
      tdTool.appendChild(toolCode);

      const tdRuc = document.createElement("td");
      tdRuc.className = "cell-ruc";
      tdRuc.textContent = log.target_ruc || "—";

      const tdDecision = document.createElement("td");
      tdDecision.appendChild(createStatusBadge(log.decision));

      const tdDetail = document.createElement("td");
      tdDetail.className = "cell-detail";
      tdDetail.textContent = log.detail || "—";

      tr.append(tdDate, tdActor, tdTool, tdRuc, tdDecision, tdDetail);
      auditTableBody.appendChild(tr);
    }
  }

  async function loadAuditLogs() {
    if (auditAbortController) {
      auditAbortController.abort();
    }
    auditAbortController = new AbortController();

    const role = auditRoleSelect.value;
    const decision = auditDecisionSelect.value;
    const hasActiveFilters = Boolean(role.trim() || decision.trim());

    setAuditState("loading");
    auditResultsSummary.textContent = "Consultando auditoría...";

    try {
      const data = await fetchAuditLogs({
        role,
        decision,
        limit: 50,
        offset: 0,
        signal: auditAbortController.signal,
      });

      kpiAllowedOps.textContent = String(data.stats.allowed);
      kpiDeniedOps.textContent = String(data.stats.denied);
      kpiDeniedMeta.textContent =
        data.stats.error > 0
          ? `Decisión DENIED (${data.stats.error} errores)`
          : "Decisión DENIED";
      tabAuditCount.textContent = String(data.total);

      if (data.items.length === 0) {
        auditResultsSummary.textContent = "0 eventos";
        auditEmptyDesc.textContent = hasActiveFilters
          ? "No hay eventos en audit_logs para la combinación de rol y decisión seleccionada."
          : "Aún no se registraron invocaciones desde clientes MCP conectados.";
        auditClearFiltersBtn.hidden = !hasActiveFilters;
        setAuditState("empty");
        return;
      }

      renderAuditRows(data.items);
      auditResultsSummary.textContent =
        data.total === 1
          ? "1 evento registrado"
          : `Mostrando ${data.items.length} de ${data.total} eventos`;
      setAuditState("success");
    } catch (error) {
      if (error?.name === "AbortError") {
        return;
      }
      console.error("[Dashboard] Failed loading audit logs:", error);
      auditResultsSummary.textContent = "Error de consulta";
      auditErrorMessage.textContent =
        error?.message || "No fue posible obtener la bitácora de auditoría.";
      setAuditState("error");
    }
  }

  async function refreshAll() {
    refreshAllBtn.disabled = true;
    refreshAllBtn.textContent = "Actualizando...";
    try {
      await Promise.all([loadHealth(), loadRucs(), loadAuditLogs()]);
    } finally {
      refreshAllBtn.disabled = false;
      refreshAllBtn.textContent = "Actualizar";
    }
  }

  // Wire up RUC filters & retry actions
  rucFilterForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (searchDebounceTimer) {
      window.clearTimeout(searchDebounceTimer);
    }
    void loadRucs();
  });

  rucSearchInput.addEventListener("input", () => {
    if (searchDebounceTimer) {
      window.clearTimeout(searchDebounceTimer);
    }
    searchDebounceTimer = window.setTimeout(() => {
      void loadRucs();
    }, 240);
  });

  rucStatusSelect.addEventListener("change", () => {
    void loadRucs();
  });

  rucClearFiltersBtn.addEventListener("click", () => {
    rucSearchInput.value = "";
    rucStatusSelect.value = "";
    void loadRucs();
  });

  rucRetryBtn.addEventListener("click", () => {
    void loadRucs();
  });

  openCreateRucBtn?.addEventListener("click", () => {
    rucCreateModal.open(openCreateRucBtn);
  });

  rucCreateFeedbackDismiss?.addEventListener("click", () => {
    if (rucCreateFeedback) {
      rucCreateFeedback.hidden = true;
    }
  });

  // Wire up Audit filters & retry actions
  auditFilterForm.addEventListener("submit", (event) => {
    event.preventDefault();
    void loadAuditLogs();
  });

  auditRoleSelect.addEventListener("change", () => {
    void loadAuditLogs();
  });

  auditDecisionSelect.addEventListener("change", () => {
    void loadAuditLogs();
  });

  auditClearFiltersBtn.addEventListener("click", () => {
    auditRoleSelect.value = "";
    auditDecisionSelect.value = "";
    void loadAuditLogs();
  });

  auditRetryBtn.addEventListener("click", () => {
    void loadAuditLogs();
  });

  // Wire up explicit top-bar refresh button
  refreshAllBtn.addEventListener("click", () => {
    void refreshAll();
  });

  // Initial load
  void refreshAll();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initDashboard);
} else {
  initDashboard();
}
