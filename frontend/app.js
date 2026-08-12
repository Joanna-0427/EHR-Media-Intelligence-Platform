"use strict";

/**
 * EHR Media Intelligence — clinician search UI.
 * Vanilla JS, no build step. Talks to the FastAPI backend mounted at the
 * same origin: POST /search, GET /patients/{id}, POST /pipeline/run.
 */

const els = {
  healthIndicator: document.getElementById("health-indicator"),
  healthDot: document.getElementById("health-dot"),
  healthText: document.getElementById("health-text"),
  runPipelineBtn: document.getElementById("run-pipeline-btn"),
  pipelineStatus: document.getElementById("pipeline-status"),
  searchForm: document.getElementById("search-form"),
  searchInput: document.getElementById("search-input"),
  resourceType: document.getElementById("resource-type"),
  dateFrom: document.getElementById("date-from"),
  dateTo: document.getElementById("date-to"),
  clearFiltersBtn: document.getElementById("clear-filters-btn"),
  loadingIndicator: document.getElementById("loading-indicator"),
  loadingText: document.getElementById("loading-text"),
  emptyState: document.getElementById("empty-state"),
  resultsList: document.getElementById("results-list"),
  resultsCount: document.getElementById("results-count"),
  drawerOverlay: document.getElementById("drawer-overlay"),
  drawer: document.getElementById("patient-drawer"),
  drawerTitle: document.getElementById("drawer-title"),
  drawerSubtitle: document.getElementById("drawer-subtitle"),
  drawerContent: document.getElementById("drawer-content"),
  drawerCloseBtn: document.getElementById("drawer-close-btn"),
};

const RESOURCE_TYPE_LABELS = {
  document: "Document",
  diagnostic_report: "Diagnostic report",
  summary: "AI summary",
};

/** Index of the currently roving-focused result card, or -1 if none. */
let selectedIndex = -1;
let currentHits = [];
let lastFocusedBeforeDrawer = null;

init();

function init() {
  checkHealth();
  els.searchForm.addEventListener("submit", onSearchSubmit);
  els.clearFiltersBtn.addEventListener("click", onClearFilters);
  els.runPipelineBtn.addEventListener("click", onRunPipeline);
  els.resultsList.addEventListener("keydown", onResultsKeydown);
  els.drawerCloseBtn.addEventListener("click", closeDrawer);
  els.drawerOverlay.addEventListener("click", closeDrawer);
  document.addEventListener("keydown", onGlobalKeydown);
}

/* ---------------------------------------------------------------------- */
/* Health check                                                           */
/* ---------------------------------------------------------------------- */

async function checkHealth() {
  els.healthIndicator.classList.remove("hidden");
  try {
    const res = await fetch("/health");
    if (!res.ok) throw new Error("unhealthy");
    setHealth(true);
  } catch (err) {
    setHealth(false);
  }
}

function setHealth(ok) {
  els.healthDot.classList.remove("bg-slate-300", "bg-teal-650", "bg-red-500");
  els.healthDot.classList.add(ok ? "bg-teal-650" : "bg-red-500");
  els.healthText.textContent = ok ? "API online" : "API unreachable";
}

/* ---------------------------------------------------------------------- */
/* Pipeline run                                                           */
/* ---------------------------------------------------------------------- */

async function onRunPipeline() {
  els.runPipelineBtn.disabled = true;
  els.runPipelineBtn.classList.add("opacity-60", "cursor-not-allowed");
  showPipelineStatus("Running pipeline (ingest → FHIR → summarize → index)…", "info");

  try {
    const res = await fetch("/pipeline/run", { method: "POST" });
    if (!res.ok) {
      throw new Error(`Pipeline run failed (${res.status})`);
    }
    const stats = await res.json();
    const parts = [
      `${stats.patients_ingested ?? 0} patients ingested`,
      `${stats.bundles_valid ?? 0} valid bundles`,
      `${stats.summarized ?? 0} summarized`,
      `${stats.indexed_patients ?? 0} indexed`,
    ];
    showPipelineStatus(`Pipeline complete: ${parts.join(", ")}.`, "success");
  } catch (err) {
    showPipelineStatus(
      `Pipeline run failed: ${err.message || "unknown error"}.`,
      "error"
    );
  } finally {
    els.runPipelineBtn.disabled = false;
    els.runPipelineBtn.classList.remove("opacity-60", "cursor-not-allowed");
  }
}

function showPipelineStatus(message, kind) {
  const styles = {
    info: "border-slate-200 bg-slate-50 text-slate-600",
    success: "border-teal-650/30 bg-teal-650/10 text-teal-800",
    error: "border-red-200 bg-red-50 text-red-700",
  };
  els.pipelineStatus.className =
    "mt-3 rounded-lg border px-3 py-2 text-sm " + (styles[kind] || styles.info);
  els.pipelineStatus.textContent = message;
  els.pipelineStatus.classList.remove("hidden");
}

/* ---------------------------------------------------------------------- */
/* Search                                                                 */
/* ---------------------------------------------------------------------- */

async function onSearchSubmit(event) {
  event.preventDefault();
  const query = els.searchInput.value.trim();
  if (!query) {
    els.searchInput.focus();
    renderError("Enter a search term to begin.");
    return;
  }

  const body = { query };
  if (els.resourceType.value) body.resource_type = els.resourceType.value;
  if (els.dateFrom.value) body.date_from = els.dateFrom.value;
  if (els.dateTo.value) body.date_to = els.dateTo.value;

  setLoading(true, "Searching…");
  try {
    const res = await fetch("/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const detail = await safeErrorDetail(res);
      renderError(detail || `Search failed (${res.status}).`);
      return;
    }
    const hits = await res.json();
    renderResults(hits);
  } catch (err) {
    renderError("Could not reach the search API. Is the server running?");
  } finally {
    setLoading(false);
  }
}

async function safeErrorDetail(res) {
  try {
    const data = await res.json();
    return data && data.detail;
  } catch {
    return null;
  }
}

function onClearFilters() {
  els.searchForm.reset();
  els.searchInput.focus();
}

function setLoading(isLoading, text) {
  if (text) els.loadingText.textContent = text;
  els.loadingIndicator.classList.toggle("hidden", !isLoading);
  els.loadingIndicator.classList.toggle("flex", isLoading);
  const submitBtn = document.getElementById("search-submit");
  submitBtn.disabled = isLoading;
  submitBtn.classList.toggle("opacity-60", isLoading);
}

/* ---------------------------------------------------------------------- */
/* Results rendering                                                      */
/* ---------------------------------------------------------------------- */

function renderError(message) {
  currentHits = [];
  selectedIndex = -1;
  els.resultsList.innerHTML = "";
  els.resultsList.classList.add("hidden");
  els.resultsCount.textContent = "";
  els.emptyState.classList.remove("hidden");
  els.emptyState.querySelector("p.text-sm.font-medium").textContent =
    "Something went wrong";
  els.emptyState.querySelector("p.mx-auto").textContent = message;
}

function renderResults(hits) {
  currentHits = Array.isArray(hits) ? hits : [];
  selectedIndex = -1;

  if (currentHits.length === 0) {
    els.resultsList.innerHTML = "";
    els.resultsList.classList.add("hidden");
    els.resultsCount.textContent = "0 results";
    els.emptyState.classList.remove("hidden");
    els.emptyState.querySelector("p.text-sm.font-medium").textContent =
      "No matching records";
    els.emptyState.querySelector("p.mx-auto").textContent =
      "Try a broader query or different filters.";
    return;
  }

  els.emptyState.classList.add("hidden");
  els.resultsCount.textContent = `${currentHits.length} result${
    currentHits.length === 1 ? "" : "s"
  }`;
  els.resultsList.innerHTML = currentHits.map(renderCard).join("");
  els.resultsList.classList.remove("hidden");

  const cards = Array.from(els.resultsList.querySelectorAll(".result-card"));
  cards.forEach((card, idx) => {
    card.addEventListener("click", () => selectAndOpen(idx));
  });
  setSelectedIndex(0, cards);
}

function renderCard(hit, idx) {
  const badgeClass = `badge badge-${hit.resource_type || "fallback"}`;
  const label =
    RESOURCE_TYPE_LABELS[hit.resource_type] || hit.resource_type || "Record";
  const score = typeof hit.score === "number" ? hit.score.toFixed(2) : "—";
  const mrn = hit.mrn ? ` · MRN ${escapeHtml(hit.mrn)}` : "";

  return `
    <li
      class="result-card rounded-xl border border-slate-200 bg-white p-4 shadow-sm shadow-slate-200/50 transition hover:border-teal-650/40 hover:shadow-md focus:outline-none"
      data-index="${idx}"
      tabindex="${idx === 0 ? "0" : "-1"}"
      role="option"
      aria-selected="${idx === 0 ? "true" : "false"}"
    >
      <div class="flex items-start justify-between gap-3">
        <div class="min-w-0">
          <p class="truncate font-serif text-base font-semibold text-slate-900">
            ${escapeHtml(hit.patient_name || "Unknown patient")}${mrn}
          </p>
          <p class="mt-0.5 text-xs text-slate-500">${escapeHtml(hit.record_date || "")}</p>
        </div>
        <div class="flex shrink-0 items-center gap-2">
          <span class="${badgeClass}">${escapeHtml(label)}</span>
          <span
            class="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-600"
            title="Relevance score"
          >
            ${score}
          </span>
        </div>
      </div>
      <p class="mt-2 line-clamp-2 text-sm text-slate-600">
        ${escapeHtml(hit.summary_snippet || "")}
      </p>
    </li>
  `;
}

function escapeHtml(value) {
  const div = document.createElement("div");
  div.textContent = String(value ?? "");
  return div.innerHTML;
}

/* ---------------------------------------------------------------------- */
/* Keyboard navigation across result cards                                */
/* ---------------------------------------------------------------------- */

function onResultsKeydown(event) {
  const cards = Array.from(els.resultsList.querySelectorAll(".result-card"));
  if (cards.length === 0) return;

  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    const delta = event.key === "ArrowDown" ? 1 : -1;
    const nextIndex =
      selectedIndex === -1
        ? 0
        : (selectedIndex + delta + cards.length) % cards.length;
    setSelectedIndex(nextIndex, cards);
  } else if (event.key === "Enter" || event.key === " ") {
    const target = event.target.closest(".result-card");
    if (target) {
      event.preventDefault();
      selectAndOpen(Number(target.dataset.index));
    }
  }
}

function setSelectedIndex(index, cards) {
  cards.forEach((card, idx) => {
    const isSelected = idx === index;
    card.setAttribute("aria-selected", String(isSelected));
    card.tabIndex = isSelected ? 0 : -1;
  });
  selectedIndex = index;
  cards[index].focus();
}

function selectAndOpen(index) {
  const cards = Array.from(els.resultsList.querySelectorAll(".result-card"));
  setSelectedIndex(index, cards);
  const hit = currentHits[index];
  if (hit) openPatientDrawer(hit);
}

/* ---------------------------------------------------------------------- */
/* Patient drawer                                                         */
/* ---------------------------------------------------------------------- */

async function openPatientDrawer(hit) {
  lastFocusedBeforeDrawer = document.activeElement;

  els.drawerSubtitle.textContent = `${hit.patient_name || "Unknown patient"} · ${
    hit.mrn ? `MRN ${hit.mrn}` : "MRN unavailable"
  }`;
  els.drawerContent.innerHTML = `<p class="text-sm text-slate-500">Loading patient detail&hellip;</p>`;
  showDrawer();

  try {
    const res = await fetch(`/patients/${encodeURIComponent(hit.patient_id)}`);
    if (!res.ok) {
      els.drawerContent.innerHTML = `<p class="text-sm text-red-600">Could not load patient detail (${res.status}).</p>`;
      return;
    }
    const detail = await res.json();
    els.drawerContent.innerHTML = renderDrawerContent(detail, hit);
  } catch (err) {
    els.drawerContent.innerHTML = `<p class="text-sm text-red-600">Could not reach the API to load patient detail.</p>`;
  }
}

function renderDrawerContent(detail, hit) {
  const summary = detail.summary;
  const validBadge = detail.valid
    ? `<span class="badge confidence-high">Valid FHIR bundle</span>`
    : `<span class="badge confidence-low">Invalid FHIR bundle</span>`;

  const summaryBlock = summary
    ? `
      <div class="rounded-xl border border-teal-650/20 bg-teal-650/5 p-4">
        <div class="mb-2 flex items-center justify-between gap-2">
          <h3 class="text-sm font-semibold text-slate-800">AI-generated summary</h3>
          <span class="badge confidence-${escapeHtml(summary.confidence || "low")}">
            ${escapeHtml(summary.confidence || "unknown")} confidence
          </span>
        </div>
        <p class="text-sm leading-relaxed text-slate-700">${escapeHtml(summary.summary_text)}</p>
        <p class="mt-3 text-xs italic text-slate-500">${escapeHtml(summary.disclaimer)}</p>
        <p class="mt-1 text-xs text-slate-400">Source: ${escapeHtml(summary.source)}</p>
      </div>
    `
    : `<p class="text-sm text-slate-500">No summary available for this patient yet.</p>`;

  const resources = Array.isArray(detail.resources) ? detail.resources : [];
  const resourcesBlock = resources.length
    ? `
      <ul class="space-y-1.5">
        ${resources
          .map(
            (r) => `
              <li class="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm">
                <span class="font-medium text-slate-700">${escapeHtml(r.resource_type)}</span>
                <span class="text-slate-400">${escapeHtml(r.id)}</span>
              </li>
            `
          )
          .join("")}
      </ul>
    `
    : `<p class="text-sm text-slate-500">No resources found in the bundle.</p>`;

  return `
    <div class="space-y-5">
      <div class="flex items-center gap-2">${validBadge}</div>
      ${summaryBlock}
      <div>
        <h3 class="mb-2 text-sm font-semibold text-slate-800">FHIR resources</h3>
        ${resourcesBlock}
      </div>
      <div>
        <h3 class="mb-1 text-sm font-semibold text-slate-800">Matched record</h3>
        <p class="text-sm text-slate-600">${escapeHtml(hit.summary_snippet || "")}</p>
        <p class="mt-1 text-xs text-slate-400">${escapeHtml(hit.record_date || "")} · ${escapeHtml(
    RESOURCE_TYPE_LABELS[hit.resource_type] || hit.resource_type || ""
  )}</p>
      </div>
    </div>
  `;
}

function showDrawer() {
  els.drawerOverlay.classList.remove("hidden");
  els.drawer.classList.remove("hidden");
  requestAnimationFrame(() => {
    els.drawer.classList.add("drawer-open");
  });
  els.drawer.focus();
}

function closeDrawer() {
  if (els.drawer.classList.contains("hidden")) return;
  els.drawer.classList.remove("drawer-open");
  els.drawerOverlay.classList.add("hidden");
  setTimeout(() => {
    els.drawer.classList.add("hidden");
  }, 200);
  if (lastFocusedBeforeDrawer && typeof lastFocusedBeforeDrawer.focus === "function") {
    lastFocusedBeforeDrawer.focus();
  }
}

function isDrawerOpen() {
  return !els.drawer.classList.contains("hidden");
}

function onGlobalKeydown(event) {
  if (event.key === "Escape" && isDrawerOpen()) {
    closeDrawer();
    return;
  }
  if (isDrawerOpen() && event.key === "Tab") {
    trapFocusInDrawer(event);
  }
}

function trapFocusInDrawer(event) {
  const focusable = els.drawer.querySelectorAll(
    'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
  );
  if (focusable.length === 0) return;
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  const active = document.activeElement;

  if (active === els.drawer) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
  } else if (event.shiftKey && active === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus();
  }
}
