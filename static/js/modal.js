// Accessible RUC detail modal controller with keyboard trap, Escape close, and JSON copy.
import { fetchRucDetail } from "./api.js";

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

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
    if (event.key === "Tab") {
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
