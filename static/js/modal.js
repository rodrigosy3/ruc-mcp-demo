// Accessible modal controllers for RUC inspection and manual registration.
import { createRuc, fetchRucDetail } from "./api.js";

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';

const FIELD_LABELS = {
  ruc: "Número RUC",
  business_name: "Razón social",
  taxpayer_type: "Tipo de contribuyente",
  status: "Estado SUNAT",
  condition: "Condición domiciliaria",
  trade_name: "Nombre comercial",
  start_date: "Fecha de inicio",
  fiscal_address: "Domicilio fiscal",
  department: "Departamento",
  province: "Provincia",
  district: "Distrito",
  economic_activity: "Actividad económica",
  source_notes: "Notas de origen",
  extra_data: "Metadatos extendidos (extra_data)",
};

function trapDialogFocus(event, dialog) {
  if (event.key !== "Tab") {
    return;
  }
  const focusable = Array.from(dialog.querySelectorAll(FOCUSABLE_SELECTOR)).filter(
    (el) => !el.closest("[hidden]"),
  );
  if (focusable.length === 0) {
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

export function createRucDetailModal({ formatTimestamp, createStatusBadge }) {
  const backdrop = document.getElementById("ruc-modal-backdrop");
  const dialog = document.getElementById("ruc-modal-dialog");
  const titleEl = document.getElementById("ruc-modal-title");
  const subtitleEl = document.getElementById("ruc-modal-subtitle");
  const closeBtn = document.getElementById("ruc-modal-close-btn");
  const footerCloseBtn = document.getElementById("ruc-modal-footer-close-btn");

  const loadingEl = document.getElementById("ruc-modal-loading");
  const errorEl = document.getElementById("ruc-modal-error");
  const errorMsgEl = document.getElementById("ruc-modal-error-msg");
  const retryBtn = document.getElementById("ruc-modal-retry-btn");
  const contentEl = document.getElementById("ruc-modal-content");

  const gridEl = document.getElementById("ruc-detail-grid");
  const notesEl = document.getElementById("ruc-detail-notes");
  const jsonPreEl = document.getElementById("ruc-detail-json");
  const copyJsonBtn = document.getElementById("copy-json-btn");
  const attributionEl = document.getElementById("ruc-detail-attribution");

  let activeRuc = null;
  let activeController = null;
  let lastTriggerElement = null;
  let rawFormattedJson = "{}";
  let copyResetTimer = null;

  function setModalState(state) {
    loadingEl.hidden = state !== "loading";
    errorEl.hidden = state !== "error";
    contentEl.hidden = state !== "success";
  }

  function appendDetailItem(term, valueNodeOrText, fullWidth = false) {
    const wrapper = document.createElement("div");
    wrapper.className = fullWidth ? "detail-item detail-item--full" : "detail-item";

    const dt = document.createElement("dt");
    dt.className = "detail-term";
    dt.textContent = term;

    const dd = document.createElement("dd");
    dd.className = "detail-value";
    if (valueNodeOrText instanceof Node) {
      dd.appendChild(valueNodeOrText);
    } else {
      dd.textContent = valueNodeOrText || "—";
    }

    wrapper.appendChild(dt);
    wrapper.appendChild(dd);
    gridEl.appendChild(wrapper);
  }

  function renderDetail(detail) {
    titleEl.textContent = detail.business_name;
    subtitleEl.textContent = `RUC ${detail.ruc}`;
    gridEl.replaceChildren();

    const rucMono = document.createElement("span");
    rucMono.className = "mono";
    rucMono.textContent = detail.ruc;
    appendDetailItem("Número RUC", rucMono);
    appendDetailItem("Tipo de contribuyente", detail.taxpayer_type);
    appendDetailItem("Nombre comercial", detail.trade_name || "No registrado");
    appendDetailItem("Fecha de inicio", detail.start_date || "No registrada");
    appendDetailItem("Estado SUNAT", createStatusBadge(detail.status));
    appendDetailItem("Condición domiciliaria", createStatusBadge(detail.condition));

    const locationParts = [detail.department, detail.province, detail.district].filter(Boolean);
    appendDetailItem(
      "Ubicación geográfica",
      locationParts.length > 0 ? locationParts.join(" / ") : "No registrada",
    );
    appendDetailItem("Actividad económica", detail.economic_activity || "No registrada");
    appendDetailItem("Domicilio fiscal", detail.fiscal_address || "No registrado", true);

    notesEl.textContent = detail.source_notes || "Sin notas de origen registradas.";

    rawFormattedJson = JSON.stringify(detail.extra_data ?? {}, null, 2);
    jsonPreEl.textContent = rawFormattedJson;
    copyJsonBtn.textContent = "Copiar JSON";

    const createdBy = detail.created_by_username || "sistema";
    const updatedBy = detail.updated_by_username || createdBy;
    attributionEl.textContent =
      `Creado por ${createdBy} (${formatTimestamp(detail.created_at)}) | ` +
      `Actualizado por ${updatedBy} (${formatTimestamp(detail.updated_at)})`;
  }

  async function loadRuc(ruc) {
    if (activeController) {
      activeController.abort();
    }
    activeController = new AbortController();
    setModalState("loading");
    attributionEl.textContent = "Consultando registro...";

    try {
      const detail = await fetchRucDetail(ruc, { signal: activeController.signal });
      renderDetail(detail);
      setModalState("success");
    } catch (error) {
      if (error?.name === "AbortError") {
        return;
      }
      console.error(`[RucDetailModal] Failed loading RUC ${ruc}:`, error);
      errorMsgEl.textContent =
        error?.message || "No fue posible cargar la ficha del contribuyente.";
      attributionEl.textContent = "Consulta fallida";
      setModalState("error");
    }
  }

  function open(ruc, triggerElement = null) {
    activeRuc = ruc;
    lastTriggerElement = triggerElement || document.activeElement;
    titleEl.textContent = "Ficha de contribuyente";
    subtitleEl.textContent = `RUC ${ruc}`;

    backdrop.hidden = false;
    document.body.style.overflow = "hidden";
    closeBtn.focus();

    void loadRuc(ruc);
  }

  function close() {
    if (backdrop.hidden) {
      return;
    }
    if (activeController) {
      activeController.abort();
      activeController = null;
    }
    if (copyResetTimer) {
      window.clearTimeout(copyResetTimer);
      copyResetTimer = null;
    }
    backdrop.hidden = true;
    document.body.style.overflow = "";

    if (lastTriggerElement && typeof lastTriggerElement.focus === "function") {
      lastTriggerElement.focus();
    }
    lastTriggerElement = null;
  }

  function handleKeydown(event) {
    if (backdrop.hidden) {
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      close();
      return;
    }
    trapDialogFocus(event, dialog);
  }

  async function handleCopyJson() {
    try {
      await navigator.clipboard.writeText(rawFormattedJson);
      copyJsonBtn.textContent = "JSON copiado";
      if (copyResetTimer) {
        window.clearTimeout(copyResetTimer);
      }
      copyResetTimer = window.setTimeout(() => {
        copyJsonBtn.textContent = "Copiar JSON";
      }, 1800);
    } catch (clipboardError) {
      console.error("[RucDetailModal] Clipboard write failed:", clipboardError);
      copyJsonBtn.textContent = "No disponible";
    }
  }

  closeBtn.addEventListener("click", close);
  footerCloseBtn.addEventListener("click", close);
  backdrop.addEventListener("click", (event) => {
    if (event.target === backdrop) {
      close();
    }
  });
  retryBtn.addEventListener("click", () => {
    if (activeRuc) {
      void loadRuc(activeRuc);
    }
  });
  copyJsonBtn.addEventListener("click", () => {
    void handleCopyJson();
  });
  document.addEventListener("keydown", handleKeydown);

  return { open, close };
}

export function createRucFormModal({ onCreated }) {
  const backdrop = document.getElementById("ruc-create-modal-backdrop");
  const dialog = document.getElementById("ruc-create-modal-dialog");
  const form = document.getElementById("ruc-create-form");
  const closeBtn = document.getElementById("ruc-create-close-btn");
  const cancelBtn = document.getElementById("ruc-create-cancel-btn");
  const submitBtn = document.getElementById("ruc-create-submit-btn");

  const errorBanner = document.getElementById("ruc-create-error-banner");
  const errorTitle = document.getElementById("ruc-create-error-title");
  const errorList = document.getElementById("ruc-create-error-list");
  const schemaDetails = document.getElementById("ruc-create-schema-details");
  const payloadPreview = document.getElementById("ruc-create-payload-preview");

  const fields = {
    ruc: document.getElementById("create-ruc"),
    business_name: document.getElementById("create-business-name"),
    taxpayer_type: document.getElementById("create-taxpayer-type"),
    status: document.getElementById("create-status"),
    condition: document.getElementById("create-condition"),
    trade_name: document.getElementById("create-trade-name"),
    start_date: document.getElementById("create-start-date"),
    fiscal_address: document.getElementById("create-fiscal-address"),
    department: document.getElementById("create-department"),
    province: document.getElementById("create-province"),
    district: document.getElementById("create-district"),
    economic_activity: document.getElementById("create-economic-activity"),
    source_notes: document.getElementById("create-source-notes"),
    extra_data: document.getElementById("create-extra-data"),
  };

  let isSubmitting = false;
  let lastTriggerElement = null;

  function clearFieldErrors() {
    for (const input of Object.values(fields)) {
      input.classList.remove("field-input--error");
      input.removeAttribute("aria-invalid");
    }
  }

  function markFieldError(fieldName) {
    const input = fields[fieldName];
    if (input) {
      input.classList.add("field-input--error");
      input.setAttribute("aria-invalid", "true");
    }
  }

  function hideErrorBanner() {
    errorBanner.hidden = true;
    errorTitle.textContent = "";
    errorList.replaceChildren();
    errorList.hidden = true;
  }

  function showErrorBanner(title, detailItems = []) {
    errorTitle.textContent = title;
    errorList.replaceChildren();
    for (const itemText of detailItems) {
      const li = document.createElement("li");
      li.textContent = itemText;
      errorList.appendChild(li);
    }
    errorList.hidden = detailItems.length === 0;
    errorBanner.hidden = false;
  }

  function parseExtraDataInput(rawText) {
    const trimmed = String(rawText ?? "").trim();
    if (!trimmed) {
      return {};
    }
    let parsed;
    try {
      parsed = JSON.parse(trimmed);
    } catch {
      throw new Error("El campo extra_data debe contener JSON válido (ejemplo: {}).");
    }
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("El campo extra_data debe ser un objeto JSON plano (ejemplo: {\"clave\": \"valor\"}).");
    }
    return parsed;
  }

  function buildPayload({ strictExtraData = true } = {}) {
    const optionalString = (inputEl) => {
      const trimmed = inputEl.value.trim();
      return trimmed ? trimmed : null;
    };

    let extraDataValue;
    if (strictExtraData) {
      extraDataValue = parseExtraDataInput(fields.extra_data.value);
    } else {
      try {
        extraDataValue = parseExtraDataInput(fields.extra_data.value);
      } catch {
        extraDataValue = "<JSON inválido pendiente de corregir>";
      }
    }

    return {
      ruc: fields.ruc.value.trim(),
      business_name: fields.business_name.value.trim(),
      taxpayer_type: fields.taxpayer_type.value.trim(),
      status: fields.status.value.trim(),
      condition: fields.condition.value.trim(),
      trade_name: optionalString(fields.trade_name),
      start_date: optionalString(fields.start_date),
      fiscal_address: optionalString(fields.fiscal_address),
      department: optionalString(fields.department),
      province: optionalString(fields.province),
      district: optionalString(fields.district),
      economic_activity: optionalString(fields.economic_activity),
      source_notes: optionalString(fields.source_notes),
      extra_data: extraDataValue,
    };
  }

  function updatePayloadPreview() {
    if (!schemaDetails.open) {
      return;
    }
    const previewPayload = buildPayload({ strictExtraData: false });
    payloadPreview.textContent = JSON.stringify(previewPayload, null, 2);
  }

  function setSubmittingState(submitting) {
    isSubmitting = submitting;
    submitBtn.disabled = submitting;
    submitBtn.textContent = submitting ? "Guardando..." : "Guardar RUC";
    cancelBtn.disabled = submitting;
    closeBtn.disabled = submitting;
  }

  function validateClientFields() {
    const errors = [];
    let firstInvalidInput = null;

    const requiredOrder = ["ruc", "business_name", "taxpayer_type", "status", "condition"];
    for (const key of requiredOrder) {
      if (!fields[key].value.trim()) {
        markFieldError(key);
        errors.push(`${FIELD_LABELS[key]} es obligatorio.`);
        if (!firstInvalidInput) {
          firstInvalidInput = fields[key];
        }
      }
    }

    try {
      parseExtraDataInput(fields.extra_data.value);
    } catch (jsonError) {
      markFieldError("extra_data");
      errors.push(jsonError.message);
      if (!firstInvalidInput) {
        firstInvalidInput = fields.extra_data;
      }
    }

    if (errors.length > 0) {
      showErrorBanner("Corrige los siguientes campos antes de guardar:", errors);
      firstInvalidInput?.focus();
      return false;
    }
    return true;
  }

  function formatApiErrorDetails(error) {
    if (error?.statusCode === 409) {
      const existing = error?.details?.existing_record;
      const items = [];
      if (existing && typeof existing === "object") {
        items.push(
          `Registro actual en padrón: RUC ${existing.ruc || "—"} — ${existing.business_name || "Sin razón social"} (${existing.status || "—"}).`,
        );
      }
      return {
        title: error.message || "El RUC ya se encuentra registrado en la base de datos.",
        items,
      };
    }

    if (error?.statusCode === 422 && Array.isArray(error?.details)) {
      const items = [];
      for (const issue of error.details) {
        const loc = Array.isArray(issue?.loc) ? issue.loc : [];
        const fieldKey = loc[loc.length - 1];
        if (typeof fieldKey === "string") {
          markFieldError(fieldKey);
        }
        const label = FIELD_LABELS[fieldKey] || fieldKey || "Campo";
        const msg = typeof issue?.msg === "string" ? issue.msg : "Valor inválido";
        items.push(`${label}: ${msg.replace(/^Value error,\s*/i, "")}`);
      }
      return {
        title: "El servidor rechazó los datos por validación (HTTP 422):",
        items,
      };
    }

    return {
      title: error?.message || "No fue posible registrar el RUC en este momento.",
      items: [],
    };
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (isSubmitting) {
      return;
    }

    clearFieldErrors();
    hideErrorBanner();

    if (!validateClientFields()) {
      return;
    }

    const payload = buildPayload({ strictExtraData: true });
    setSubmittingState(true);

    try {
      const createdRecord = await createRuc(payload);
      form.reset();
      fields.extra_data.value = "{}";
      clearFieldErrors();
      hideErrorBanner();
      updatePayloadPreview();
      close();
      await onCreated(createdRecord);
    } catch (error) {
      console.error("[RucCreateModal] Failed creating RUC:", error);
      const { title, items } = formatApiErrorDetails(error);
      showErrorBanner(title, items);
      errorBanner.scrollIntoView({ block: "nearest" });
    } finally {
      setSubmittingState(false);
    }
  }

  function open(triggerElement = null) {
    lastTriggerElement = triggerElement || document.activeElement;
    hideErrorBanner();
    clearFieldErrors();
    updatePayloadPreview();
    backdrop.hidden = false;
    document.body.style.overflow = "hidden";
    fields.ruc.focus();
  }

  function close() {
    if (backdrop.hidden || isSubmitting) {
      return;
    }
    backdrop.hidden = true;
    document.body.style.overflow = "";

    if (lastTriggerElement && typeof lastTriggerElement.focus === "function") {
      lastTriggerElement.focus();
    }
    lastTriggerElement = null;
  }

  form.addEventListener("submit", (event) => {
    void handleSubmit(event);
  });
  form.addEventListener("input", updatePayloadPreview);
  form.addEventListener("change", updatePayloadPreview);
  schemaDetails.addEventListener("toggle", updatePayloadPreview);

  closeBtn.addEventListener("click", close);
  cancelBtn.addEventListener("click", close);
  backdrop.addEventListener("click", (event) => {
    if (event.target === backdrop) {
      close();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (backdrop.hidden) {
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      close();
      return;
    }
    trapDialogFocus(event, dialog);
  });

  return { open, close };
}
