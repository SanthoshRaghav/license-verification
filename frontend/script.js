/* ============================================================
   License Verification — POC frontend
   Plain Vanilla JS. No build step, no dependencies.

   The UI is served by the local FastAPI app and talks to the
   existing orchestration API on the same origin:

     POST /api/orchestration/runs              upload .xlsx
     POST /api/orchestration/runs/{id}/start   start execution
     GET  /api/orchestration/runs/{id}         snapshot / recovery
     GET  /api/orchestration/runs/{id}/events  run-scoped SSE
     POST /api/orchestration/runs/{id}/stop    cooperative stop

   The backend is authoritative for lifecycle, results and counts.
   The browser only renders what it receives; there is no simulated
   run data, timer or sample result in this file.
   ============================================================ */

(function () {
  "use strict";

  const API = "/api/orchestration";
  const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
  const TERMINAL = new Set(["COMPLETED", "STOPPED", "FAILED"]);

  /* ---------- small helpers ---------- */
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }
  function pad3(n) { return String(n).padStart(3, "0"); }
  function shortId(id) { return String(id || "").slice(0, 8); }
  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  }
  function formatTime(value) {
    if (!value) return "—";
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return "—";
    return d.toTimeString().slice(0, 8);
  }
  function formatDateTime(value) {
    if (!value) return "—";
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return "—";
    const day = String(d.getDate()).padStart(2, "0");
    const mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][d.getMonth()];
    return `${day} ${mon} ${d.getFullYear()}, ${d.toTimeString().slice(0, 8)}`;
  }
  function safeHttpUrl(raw) {
    const text = String(raw == null ? "" : raw).trim();
    if (!text) return null;
    try {
      const url = new URL(text);
      if (url.protocol === "http:" || url.protocol === "https:") return url.href;
    } catch (_) { /* not a valid absolute URL */ }
    return null;
  }
  function safeHost(raw) {
    const text = String(raw == null ? "" : raw).trim();
    if (!text) return "";
    try { return new URL(text).host || ""; } catch (_) { return ""; }
  }
  function uniq(values) {
    return Array.from(new Set(values.filter(Boolean)));
  }
  function isTerminal(status) { return TERMINAL.has(status); }
  function isReviewResult(result) {
    return Boolean(result) && (
      result.review_required === true ||
      result.verification_status === "REVIEW_REQUIRED"
    );
  }

  class ApiError extends Error {
    constructor(message, status) {
      super(message);
      this.name = "ApiError";
      this.status = status;
    }
  }

  async function requestJSON(url, options) {
    let response;
    try {
      response = await fetch(url, options);
    } catch (_) {
      throw new ApiError("Could not reach the local backend.", 0);
    }

    let body = null;
    try { body = await response.json(); } catch (_) { /* non-JSON error body */ }

    if (!response.ok) {
      let detail = body && body.detail;
      if (detail && typeof detail !== "string") detail = JSON.stringify(detail);
      throw new ApiError(
        detail || `Request failed with status ${response.status}.`,
        response.status
      );
    }
    return body;
  }

  /* ---------- inline SVG icons ---------- */
  const ICON = {
    check: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" aria-hidden="true"><path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    cross: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" aria-hidden="true"><path d="M18 6L6 18M6 6l12 12" stroke-linecap="round"/></svg>',
    warn: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M12 8v5M12 16h.01" stroke-linecap="round"/><path d="M10.3 3.9L2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>',
    globe: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18" stroke-linecap="round"/><path d="M12 3a15 15 0 0 1 0 18" stroke-linecap="round"/><path d="M12 3a15 15 0 0 0 0 18" stroke-linecap="round"/></svg>',
    chev: '<svg class="chev" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M9 6l6 6-6 6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    extlink: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9M18 13v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    excel: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" stroke-linejoin="round"/><path d="M14 3v6h6" stroke-linejoin="round"/></svg>'
  };

  /* ---------- application state ---------- */
  const state = {
    transient: null,            // null | uploading | starting | stopping | start-error | reconnecting
    file: null,                 // real File selected locally
    invalidFile: false,
    fileError: "",
    notice: "",                 // runtime message (start/stream/stop errors)
    currentRun: null,           // newest run; kept after terminal for activity display
    runs: [],                   // newest first; this page session only
    counters: { processed: 0, pdf: 0, disc: 0, review: 0 },
    openRuns: new Set(),
    openDetails: new Set()
  };

  /* ---------- DOM refs ---------- */
  const app = $("#app");
  const fileInput = $("#fileInput");
  const uploadBox = $("#uploadBox");
  const actions = $("#actions");
  const activityStatus = $("#activityStatus");
  const activityBody = $("#activityBody");
  const batchProgress = $("#batchProgress");
  const runsEl = $("#runs");

  /* ============================================================
     THEME (existing design-token theme system, unchanged)
     ============================================================ */
  function setTheme(theme) {
    app.setAttribute("data-theme", theme);
    $("#themeLight").setAttribute("aria-pressed", theme === "light");
    $("#themeDark").setAttribute("aria-pressed", theme === "dark");
    try { localStorage.setItem("lv-theme", theme); } catch (_) {}
  }
  $("#themeLight").addEventListener("click", () => setTheme("light"));
  $("#themeDark").addEventListener("click", () => setTheme("dark"));
  (function initTheme() {
    let t = "dark";
    try { const s = localStorage.getItem("lv-theme"); if (s === "light" || s === "dark") t = s; } catch (_) {}
    setTheme(t);
  })();

  /* ============================================================
     LOCAL RUN MODEL
     ============================================================ */
  function isRunActive(run) {
    return Boolean(run) && !run.unavailable && !isTerminal(run.status);
  }
  function activeRun() {
    return isRunActive(state.currentRun) ? state.currentRun : null;
  }
  function canSelectFile() {
    return !state.transient && !activeRun();
  }

  function newRun(snapshot, file) {
    const run = {
      runId: snapshot.run_id,
      file: { name: file.name, size: file.size },
      status: snapshot.status || "READY",
      createdAt: snapshot.created_at || null,
      startedAt: snapshot.started_at || null,
      finishedAt: snapshot.finished_at || null,
      recordCount: Number(snapshot.record_count) || 0,
      processedCount: Number(snapshot.processed_count) || 0,
      unprocessedCount: Number(snapshot.unprocessed_count) || 0,
      statusCounts: snapshot.status_counts || {},
      reviewRequiredCount: Number(snapshot.review_required_count) || 0,
      results: new Map(),
      activity: [],
      lastSequence: 0,
      es: null,
      streamClosed: false,
      terminal: false,
      error: snapshot.error || null,
      unavailable: false,
      reconciling: false,
      summary: null
    };
    mergeSnapshot(run, snapshot);
    state.runs.unshift(run);
    state.openRuns.add(run.runId);
    state.currentRun = run;
    return run;
  }

  function mergeSnapshot(run, snapshot) {
    if (!snapshot) return;
    if (snapshot.status) run.status = snapshot.status;
    if (snapshot.created_at) run.createdAt = snapshot.created_at;
    if (snapshot.started_at) run.startedAt = snapshot.started_at;
    if (snapshot.finished_at) run.finishedAt = snapshot.finished_at;
    if (typeof snapshot.record_count === "number") run.recordCount = snapshot.record_count;
    if (typeof snapshot.processed_count === "number") run.processedCount = snapshot.processed_count;
    if (typeof snapshot.unprocessed_count === "number") run.unprocessedCount = snapshot.unprocessed_count;
    if (snapshot.status_counts && typeof snapshot.status_counts === "object") run.statusCounts = snapshot.status_counts;
    if (typeof snapshot.review_required_count === "number") run.reviewRequiredCount = snapshot.review_required_count;
    if (snapshot.error !== undefined) run.error = snapshot.error;

    (snapshot.results || []).forEach((result) => {
      if (result && result.source_row_number != null) {
        run.results.set(String(result.source_row_number), result);
      }
    });
  }

  function recountRun(run) {
    let review = 0;
    const counts = {};
    run.results.forEach((result) => {
      counts[result.status] = (counts[result.status] || 0) + 1;
      if (isReviewResult(result)) review += 1;
    });
    run.statusCounts = counts;
    run.reviewRequiredCount = review;
    run.processedCount = run.results.size;
    run.unprocessedCount = Math.max(run.recordCount - run.processedCount, 0);
  }

  function recomputeCounters() {
    const seen = new Set();
    const next = { processed: 0, pdf: 0, disc: 0, review: 0 };
    state.runs.forEach((run) => {
      run.results.forEach((result, key) => {
        const identity = run.runId + ":" + key;
        if (seen.has(identity)) return;
        seen.add(identity);
        next.processed += 1;
        if (result.status === "PDF_DOWNLOADED") next.pdf += 1;
        const comparisons = (result.post_processing && result.post_processing.comparisons) || [];
        if (comparisons.some((item) => item.outcome === "MISMATCH")) next.disc += 1;
        if (isReviewResult(result)) next.review += 1;
      });
    });
    state.counters = next;
  }

  /* ============================================================
     FILE SELECTION (real .xlsx input + drag/drop)
     ============================================================ */
  function setFileError(message) {
    state.invalidFile = true;
    state.fileError = message;
    renderAll();
  }

  function handleFile(file) {
    if (!file) return;
    state.fileError = "";

    if (!/\.xlsx$/i.test(file.name || "")) {
      state.file = null;
      setFileError("Unsupported file type. Select a single .xlsx workbook.");
      return;
    }
    if (file.size === 0) {
      state.file = null;
      setFileError("The selected workbook is empty. Select a non-empty .xlsx file.");
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      state.file = null;
      setFileError(`The workbook is ${formatBytes(file.size)}. The maximum upload size is 10 MB.`);
      return;
    }

    state.invalidFile = false;
    state.file = file;
    renderAll();
  }

  function removeFile() {
    if (!canSelectFile()) return;
    state.file = null;
    state.invalidFile = false;
    state.fileError = "";
    if (fileInput) fileInput.value = "";
    renderAll();
  }

  fileInput.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files[0];
    handleFile(file);
    // Allow selecting the same file again after removal or a failed validation.
    fileInput.value = "";
  });

  uploadBox.addEventListener("click", (event) => {
    if (event.target.closest("#browseBtn")) {
      if (canSelectFile()) fileInput.click();
      return;
    }
    if (event.target.closest("#removeFileBtn")) removeFile();
  });

  ["dragenter", "dragover"].forEach((name) => {
    uploadBox.addEventListener(name, (event) => {
      event.preventDefault();
      if (!canSelectFile()) return;
      uploadBox.classList.add("dragover");
    });
  });
  ["dragleave", "dragend"].forEach((name) => {
    uploadBox.addEventListener(name, () => uploadBox.classList.remove("dragover"));
  });
  uploadBox.addEventListener("drop", (event) => {
    event.preventDefault();
    uploadBox.classList.remove("dragover");
    if (!canSelectFile()) return;
    const files = event.dataTransfer && event.dataTransfer.files;
    if (!files || files.length !== 1) {
      setFileError("Drop exactly one .xlsx workbook.");
      return;
    }
    handleFile(files[0]);
  });

  /* ============================================================
     UPLOAD BOX RENDER
     ============================================================ */
  function renderUpload() {
    const run = activeRun();
    let cls = "upload";
    let inner = "";

    if (run) {
      const total = run.recordCount;
      const done = run.processedCount;
      const pct = total ? Math.round((done / total) * 100) : 0;
      let stat = "Verification in progress";
      if (run.status === "READY") stat = "Run ready";
      else if (run.status === "STOP_REQUESTED") stat = "Stopping after the current record";
      else if (state.transient === "reconnecting") stat = "Reconnecting to live updates";
      else if (state.transient === "start-error") stat = "Uploaded; start failed";

      inner = `
        <div class="file-row">
          <div class="file-ic busy">${ICON.excel}</div>
          <div class="file-txt">
            <div class="file-nm" title="${esc(run.file.name)}">${esc(run.file.name)}</div>
            <div class="file-meta2"><span class="runstat"><span class="pulse"></span>${esc(stat)}</span></div>
          </div>
        </div>
        <div class="prog" role="progressbar" aria-label="Verification progress" aria-valuemin="0" aria-valuemax="${total}" aria-valuenow="${done}">
          <div class="prog-top"><span>${done} of ${total} records processed</span><span class="pct">${pct}%</span></div>
          <div class="bar"><span style="width:${pct}%"></span></div>
          <div class="prog-rec">Run ${esc(shortId(run.runId))} · row results arrive as each record completes</div>
        </div>`;
    } else if (state.transient === "uploading") {
      inner = `
        <div class="file-row">
          <div class="file-ic busy">${ICON.excel}</div>
          <div class="file-txt">
            <div class="file-nm" title="${esc(state.file ? state.file.name : "")}">${esc(state.file ? state.file.name : "Workbook")}</div>
            <div class="file-meta2"><span class="runstat"><span class="spin" aria-hidden="true"></span>Uploading workbook…</span></div>
          </div>
        </div>
        <div class="ibar" role="progressbar" aria-label="Uploading workbook"><span></span></div>`;
    } else if (state.transient === "starting") {
      inner = `
        <div class="file-row">
          <div class="file-ic busy">${ICON.excel}</div>
          <div class="file-txt">
            <div class="file-nm">Starting verification…</div>
            <div class="file-meta2"><span class="runstat"><span class="spin" aria-hidden="true"></span>Waiting for the backend run</span></div>
          </div>
        </div>
        <div class="ibar" role="progressbar" aria-label="Starting verification"><span></span></div>`;
    } else if (state.file) {
      inner = `
        <div class="file-row">
          <div class="file-ic">${ICON.excel}</div>
          <div class="file-txt">
            <div class="file-nm" title="${esc(state.file.name)}">${esc(state.file.name)}</div>
            <div class="file-meta2"><span>${formatBytes(state.file.size)}</span><span class="ready">${ICON.check}Ready for verification</span></div>
          </div>
          <div class="file-act"><button type="button" class="linkbtn danger" id="removeFileBtn">Remove</button></div>
        </div>`;
    } else {
      cls += " drophint" + (state.invalidFile ? " invalid" : "");
      inner = `
        <span class="di" aria-hidden="true"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 16V4M8 8l4-4 4 4" stroke-linecap="round" stroke-linejoin="round"/><path d="M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" stroke-linecap="round"/></svg></span>
        <p class="dp">Drag and drop an Excel workbook, or <button type="button" class="browse" id="browseBtn">browse file</button></p>
        <p class="fmt">Supported format: .xlsx · one workbook at a time · maximum 10 MB</p>`;
    }

    if (state.fileError) {
      inner += `<p class="val-msg">${ICON.warn}${esc(state.fileError)}</p>`;
    }

    uploadBox.className = cls;
    uploadBox.innerHTML = inner;
  }

  /* ============================================================
     ACTIONS (Start / Stop / Retry / Reset)
     ============================================================ */
  function renderActions() {
    const run = activeRun();
    const busy = state.transient === "uploading" || state.transient === "starting";
    let html = "";

    if (busy) {
      html += `<button type="button" class="btn primary" disabled>
        <span class="spin" aria-hidden="true"></span>${state.transient === "uploading" ? "Uploading…" : "Starting…"}</button>`;
    } else if (run && state.transient === "start-error") {
      html += `<button type="button" class="btn primary" id="retryStartBtn">Retry Start</button>`;
      html += `<button type="button" class="btn stop" id="stopBtn">Stop Run</button>`;
    } else if (run && (run.status === "RUNNING" || run.status === "STOP_REQUESTED")) {
      if (run.status === "STOP_REQUESTED" || state.transient === "stopping") {
        html += `<button type="button" class="btn stopping" disabled><span class="spin" aria-hidden="true"></span>Stopping…</button>`;
      } else {
        html += `<button type="button" class="btn stop" id="stopBtn">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2"/></svg>
          Stop Verification</button>`;
      }
    } else if (run && run.status === "READY") {
      html += `<button type="button" class="btn primary" id="retryStartBtn">Start Run</button>`;
      html += `<button type="button" class="btn stop" id="stopBtn">Stop Run</button>`;
    } else {
      const ready = Boolean(state.file) && !state.transient;
      html += `<button type="button" class="btn primary" id="startBtn" ${ready ? "" : "disabled"}>
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4-4" stroke-linecap="round"/></svg>
        Start Verification</button>`;
    }

    const resetDisabled = Boolean(run) || Boolean(state.transient);
    html += `<button type="button" class="btn ghost" id="resetBtn" ${resetDisabled ? "disabled" : ""}>Reset Form</button>`;
    actions.innerHTML = html;

    const startBtn = $("#startBtn"); if (startBtn) startBtn.addEventListener("click", startVerification);
    const retryBtn = $("#retryStartBtn"); if (retryBtn) retryBtn.addEventListener("click", () => {
      const target = state.currentRun;
      if (target && target.status === "READY") startRun(target);
    });
    const stopBtn = $("#stopBtn"); if (stopBtn) stopBtn.addEventListener("click", stopVerification);
    const resetBtn = $("#resetBtn"); if (resetBtn) resetBtn.addEventListener("click", resetForm);
  }

  /* ============================================================
     START / STOP / RESET / CLEAR
     ============================================================ */
  async function startVerification() {
    if (state.transient || activeRun() || !state.file) return;
    const file = state.file;
    state.fileError = "";
    state.invalidFile = false;
    state.notice = "";
    state.transient = "uploading";
    renderAll();

    let snapshot;
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      snapshot = await requestJSON(`${API}/runs`, { method: "POST", body: form });
    } catch (err) {
      state.transient = null;
      state.fileError = uploadErrorMessage(err);
      renderAll();
      return;
    }

    if (!snapshot || !snapshot.run_id) {
      state.transient = null;
      state.fileError = "The backend did not return a run ID.";
      renderAll();
      return;
    }

    state.file = null;
    fileInput.value = "";
    const run = newRun(snapshot, file);
    state.transient = "starting";
    renderAll();

    // Subscribe before Start: the SSE endpoint waits while the run is READY.
    openStream(run);
    await startRun(run);
  }

  async function startRun(run) {
    if (!run || run.status !== "READY") return;
    state.transient = "starting";
    state.notice = "";
    renderAll();

    try {
      const snapshot = await requestJSON(`${API}/runs/${run.runId}/start`, { method: "POST" });
      mergeSnapshot(run, snapshot);
      state.transient = null;
    } catch (err) {
      // A lost response or conflict means the start may already have taken
      // effect. Reconcile from the authoritative snapshot before offering retry.
      let snapshot = null;
      try { snapshot = await requestJSON(`${API}/runs/${run.runId}`); } catch (_) {}
      if (snapshot) mergeSnapshot(run, snapshot);

      if (snapshot && (snapshot.status === "RUNNING" || snapshot.status === "STOP_REQUESTED" || isTerminal(snapshot.status))) {
        state.transient = null;
        state.notice = `The start response was not received (${err.message}). Reconciled from the run snapshot.`;
      } else if (snapshot && snapshot.status === "READY") {
        state.transient = "start-error";
        state.notice = `The workbook is uploaded as run ${shortId(run.runId)} but could not be started: ${err.message} Retry Start or stop the run.`;
      } else {
        state.transient = null;
        run.unavailable = true;
        run.error = `Could not start or reconcile this run: ${err.message}`;
        state.notice = run.error;
      }
    }

    ensureStream(run);
    renderAll();
  }

  async function stopVerification() {
    const run = activeRun();
    if (!run || !(run.status === "READY" || run.status === "RUNNING" || run.status === "STOP_REQUESTED")) return;
    if (state.transient === "stopping") return;

    state.transient = "stopping";
    state.notice = "";
    renderAll();

    try {
      const snapshot = await requestJSON(`${API}/runs/${run.runId}/stop`, { method: "POST" });
      mergeSnapshot(run, snapshot);
      if (isTerminal(run.status)) {
        run.terminal = true;
        closeStream(run);
      }
      state.transient = null;
    } catch (err) {
      if (err.status === 409) {
        try { mergeSnapshot(run, await requestJSON(`${API}/runs/${run.runId}`)); } catch (_) {}
        if (isTerminal(run.status)) { run.terminal = true; closeStream(run); }
        state.transient = null;
        state.notice = "This run is already terminal. The results received so far are preserved.";
      } else {
        state.transient = "reconnecting";
        state.notice = `Could not request stop: ${err.message} Live updates may still reconnect.`;
      }
    }
    renderAll();
  }

  function resetForm() {
    if (activeRun() || state.transient) return;
    state.file = null;
    state.invalidFile = false;
    state.fileError = "";
    state.notice = "";
    state.currentRun = null;
    if (fileInput) fileInput.value = "";
    renderAll();
  }

  function clearSession() {
    if (activeRun() || state.transient) return;
    state.runs = [];
    state.currentRun = null;
    state.openRuns.clear();
    state.openDetails.clear();
    state.notice = "";
    state.counters = { processed: 0, pdf: 0, disc: 0, review: 0 };
    renderAll();
  }

  $("#clearBtn").addEventListener("click", clearSession);

  /* ============================================================
     SSE STREAM (one native EventSource per active run)
     ============================================================ */
  function openStream(run) {
    if (!run || run.es || run.terminal || run.streamClosed) return;

    const url = `${API}/runs/${encodeURIComponent(run.runId)}/events?after=${run.lastSequence}`;
    let es;
    try {
      es = new EventSource(url);
    } catch (_) {
      handleStreamError(run);
      return;
    }
    run.es = es;

    es.onopen = () => {
      if (state.transient === "reconnecting") state.transient = null;
      if (state.notice.indexOf("Connection to live updates") === 0) state.notice = "";
      renderAll();
    };
    es.onerror = () => handleStreamError(run);

    es.addEventListener("activity_log", (event) => onActivity(run, event));
    es.addEventListener("verification_result", (event) => onResult(run, event));
    es.addEventListener("batch_completed", (event) => onTerminal(run, event));
    es.addEventListener("batch_stopped", (event) => onTerminal(run, event));
    es.addEventListener("batch_failed", (event) => onTerminal(run, event));
  }

  function ensureStream(run) {
    if (run && (run.status === "RUNNING" || run.status === "STOP_REQUESTED") && !run.terminal && !run.streamClosed) {
      openStream(run);
    }
  }

  function closeStream(run) {
    if (run.es) {
      try { run.es.close(); } catch (_) {}
      run.es = null;
    }
    run.streamClosed = true;
  }

  function parseEvent(event) {
    try { return JSON.parse(event.data); } catch (_) { return null; }
  }

  function acceptSequence(run, sequence) {
    if (run.terminal) return false;
    if (typeof sequence === "number") {
      if (sequence <= run.lastSequence) return false;
      run.lastSequence = sequence;
    }
    return true;
  }

  function onActivity(run, event) {
    const data = parseEvent(event);
    if (!data || !acceptSequence(run, data.sequence)) return;
    run.activity.push({
      stage: data.stage || "activity",
      message: data.message || "",
      timestamp: data.timestamp || null,
      row: data.source_row_number
    });
    renderActivity();
  }

  function onResult(run, event) {
    const data = parseEvent(event);
    if (!data || !acceptSequence(run, data.sequence)) return;
    const result = data.result;
    if (result && result.source_row_number != null) {
      run.results.set(String(result.source_row_number), result);
      recountRun(run);
    }
    renderUpload();
    renderActivity();
    renderResults();
  }

  function onTerminal(run, event) {
    const data = parseEvent(event);
    if (!data || !acceptSequence(run, data.sequence)) return;

    run.terminal = true;
    run.status = data.status || run.status;
    run.finishedAt = data.timestamp || run.finishedAt;
    run.summary = data.summary || null;
    if (run.summary) {
      if (typeof run.summary.record_count === "number") run.recordCount = run.summary.record_count;
      if (typeof run.summary.processed_count === "number") run.processedCount = run.summary.processed_count;
      if (typeof run.summary.unprocessed_count === "number") run.unprocessedCount = run.summary.unprocessed_count;
      if (run.summary.status_counts) run.statusCounts = run.summary.status_counts;
      if (typeof run.summary.review_required_count === "number") run.reviewRequiredCount = run.summary.review_required_count;
    }
    if (event.type !== "batch_failed") {
      run.error = null;
    } else {
      run.error = data.message || "The run failed.";
    }

    run.activity.push({
      stage: event.type,
      message: data.message || terminalDefault(event.type),
      timestamp: data.timestamp || null,
      local: true
    });

    closeStream(run);
    state.transient = null;
    state.notice = "";
    renderAll();
    reconcileRun(run);
  }

  function terminalDefault(type) {
    if (type === "batch_stopped") return "Run stopped.";
    if (type === "batch_failed") return "Run failed.";
    return "Run completed.";
  }

  async function handleStreamError(run) {
    if (!run || run.terminal || run.streamClosed) return;

    if (state.transient !== "starting" && state.transient !== "stopping") {
      state.transient = "reconnecting";
    }
    state.notice = "Connection to live updates was interrupted. Reconnecting…";
    renderAll();

    if (run.reconciling) return;
    run.reconciling = true;
    try {
      const snapshot = await requestJSON(`${API}/runs/${run.runId}`);
      mergeSnapshot(run, snapshot);
      if (isTerminal(snapshot.status)) {
        run.terminal = true;
        closeStream(run);
        state.transient = null;
        state.notice = "";
      }
    } catch (err) {
      if (err.status === 404) {
        run.unavailable = true;
        run.error = "This run is no longer available. The local server may have restarted; received results are preserved locally.";
        run.streamClosed = true;
        closeStream(run);
        state.transient = null;
        state.notice = run.error;
      }
      // Other errors are treated as transient: native EventSource auto-retry
      // continues with Last-Event-ID replay and no duplicate execution occurs.
    } finally {
      run.reconciling = false;
      renderAll();
    }
  }

  async function reconcileRun(run) {
    if (!run || run.unavailable) return;
    if (run.reconciling) return;
    run.reconciling = true;
    try {
      const snapshot = await requestJSON(`${API}/runs/${run.runId}`);
      mergeSnapshot(run, snapshot);
      if (isTerminal(snapshot.status)) {
        run.terminal = true;
        closeStream(run);
      }
      renderAll();
    } catch (_) {
      // Terminal results already came from the SSE event; snapshot recovery is
      // best-effort and never re-executes the run.
    } finally {
      run.reconciling = false;
    }
  }

  /* ============================================================
     LIVE ACTIVITY
     ============================================================ */
  function setStatus(text, cls, withSpin) {
    activityStatus.className = "status-pill" + (cls ? " " + cls : "");
    activityStatus.innerHTML = (withSpin ? '<span class="spin" aria-hidden="true"></span>' : '<span class="sdot"></span>') + esc(text);
  }

  function activityClass(stage) {
    const value = String(stage || "");
    if (value === "batch_failed") return "err";
    if (/(failed|failure|unsupported|ambiguous|stop_requested|security|challenge|review)/.test(value)) return "warn";
    if (/(completed|passed|downloaded|resolved|selected|opened|submitted|identified|extracted|finished|started)/.test(value)) return "ok";
    return "";
  }

  function stageLabel(stage) {
    return String(stage || "").replace(/_/g, " ");
  }

  function ev(cls, time, desc, sub, pend) {
    const icon = cls === "cur" ? '<span class="spin" aria-hidden="true"></span>'
      : cls === "ok" ? ICON.check
      : cls === "warn" ? ICON.warn
      : cls === "err" ? ICON.cross
      : '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><circle cx="12" cy="12" r="9"/></svg>';
    return `<div class="ev ${pend ? "pend" : ""}"><div class="ev-rail"><span class="ev-ic ${cls}">${icon}</span><span class="ev-line"></span></div><div class="ev-body"><div class="ev-top"><span class="ev-t">${esc(time)}</span><span class="ev-d">${esc(desc)}</span></div>${sub ? `<div class="ev-s">${esc(sub)}</div>` : ""}</div></div>`;
  }

  function activityTimelineHtml(run) {
    return run.activity.map((item) => {
      const sub = stageLabel(item.stage) + (item.row != null ? ` · row ${item.row}` : "");
      return ev(activityClass(item.stage), formatTime(item.timestamp), item.message, sub);
    }).join("");
  }

  function renderActivity() {
    const run = activeRun() || state.currentRun;
    const busy = state.transient === "uploading" || state.transient === "starting";

    let label = "Idle";
    let cls = "";
    let spin = false;

    if (state.transient === "uploading") { label = "Uploading"; cls = "running"; spin = true; }
    else if (state.transient === "starting") { label = "Starting"; cls = "running"; spin = true; }
    else if (state.transient === "start-error") { label = "Start failed"; cls = "stopped"; }
    else if (state.transient === "stopping") { label = "Stopping"; cls = "running"; spin = true; }
    else if (state.transient === "reconnecting") { label = "Reconnecting"; cls = "running"; spin = true; }
    else if (run && run.unavailable) { label = "Unavailable"; cls = "stopped"; }
    else if (run) {
      const map = {
        READY: ["Ready", ""],
        RUNNING: ["Running", "running"],
        STOP_REQUESTED: ["Stopping", "running"],
        COMPLETED: ["Completed", "done"],
        STOPPED: ["Stopped", "stopped"],
        FAILED: ["Failed", "stopped"]
      };
      const entry = map[run.status] || [run.status || "Unknown", ""];
      label = entry[0];
      cls = entry[1];
      spin = run.status === "RUNNING" || run.status === "STOP_REQUESTED";
    }
    setStatus(label, cls, spin);

    const timeline = activityBody.querySelector(".timeline");
    const previousScroll = timeline ? timeline.scrollTop : null;

    let progress = "";
    if (run && !isTerminal(run.status) && !run.unavailable && run.recordCount > 0) {
      const done = run.processedCount;
      const total = run.recordCount;
      const pct = total ? Math.round((done / total) * 100) : 0;
      const current = Math.min(done + 1, total);
      progress = `
        <div class="batch">
          <div class="batch-top"><span>Processing record ${current} of ${total}</span><span class="rec">Run ${esc(shortId(run.runId))}</span></div>
          <div class="bar"><span style="width:${pct}%"></span></div>
        </div>`;
    }
    batchProgress.innerHTML = progress;

    const notice = state.notice
      ? `<div class="callout err"><span class="ic">${ICON.warn}</span><div><span class="lab">Notice</span>${esc(state.notice)}</div></div>`
      : "";

    let body = "";
    if (busy && !run) {
      body = `<div class="empty"><div class="ic">${state.transient === "uploading" ? ICON.excel : ICON.globe}</div><p>${state.transient === "uploading" ? "Uploading the workbook to the local backend…" : "Starting the orchestration run…"}</p></div>`;
    } else if (run && run.activity.length) {
      body = `<div class="timeline" role="log" tabindex="0" aria-label="Current run activity">${activityTimelineHtml(run)}</div>`;
    } else if (run) {
      body = `<div class="empty"><div class="ic"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M12 7v5l3 2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="12" cy="12" r="9"/></svg></div><p>${isTerminal(run.status) || run.unavailable ? "No activity events were retained for this run." : "Waiting for backend activity events…"}</p></div>`;
    } else {
      body = `<div class="empty"><div class="ic"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M12 7v5l3 2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="12" cy="12" r="9"/></svg></div><p>No verification activity yet. Start a verification to view live progress.</p></div>`;
    }

    activityBody.innerHTML = notice + body;

    const nextTimeline = activityBody.querySelector(".timeline");
    if (nextTimeline && previousScroll != null) nextTimeline.scrollTop = previousScroll;
  }

  /* ============================================================
     RESULTS / DETAILS
     ============================================================ */
  const FIELD_LABELS = {
    first_name: "First Name",
    middle_name: "Middle Name",
    last_name: "Last Name",
    full_name: "Full Name",
    name_on_license: "Name on License",
    license_number: "License Number",
    license_type: "License Type",
    license_status: "License Status",
    original_issue_date: "Original Issue Date",
    current_issue_date: "Current Issue Date",
    current_expiration_date: "Current Expiration Date",
    compact_status: "Compact Status",
    ncsbn_id: "NCSBN ID",
    disciplinary_actions: "Disciplinary Actions",
    multistate_privilege: "Multistate Privilege",
    issuing_state: "Issuing State",
    governing_agency: "Governing Agency"
  };

  const INPUT_FIELD_ORDER = [
    "first_name", "last_name", "full_name", "name_on_license",
    "license_number", "license_type", "license_status",
    "original_issue_date", "current_issue_date",
    "current_expiration_date", "compact_status"
  ];
  const SOURCE_FIELD_ORDER = [
    "name_on_license", "full_name", "first_name", "middle_name", "last_name",
    "license_number", "license_type", "license_status",
    "original_issue_date", "current_issue_date",
    "current_expiration_date", "compact_status", "ncsbn_id"
  ];

  function fieldLabel(field) {
    return FIELD_LABELS[field] || String(field || "").replace(/_/g, " ");
  }
  function tag(cls, text) { return `<span class="tag ${cls}">${esc(text)}</span>`; }
  function jsonValue(value) {
    if (value === null || value === undefined || value === "") return "";
    return String(value);
  }
  function suppliedText(value) {
    const text = jsonValue(value);
    return text === "" ? '<span class="res-np">Not supplied</span>' : esc(text);
  }
  function sourceText(value) {
    const text = jsonValue(value);
    return text === "" ? '<span class="res-np">Not on source</span>' : esc(text);
  }

  function displayName(input, source) {
    const fromInput = input.full_name || [input.first_name, input.last_name].filter(Boolean).join(" ");
    return fromInput || source.full_name || source.name_on_license || "";
  }

  function outcomeMeta(result) {
    const status = result.status || "";
    switch (status) {
      case "PDF_DOWNLOADED":
        if (result.verification_status === "BUSINESS_VERDICT_PENDING") {
          return { label: "PDF retrieved — verdict pending", cls: "info" };
        }
        if (result.verification_status === "REVIEW_REQUIRED" || result.review_required) {
          return { label: "PDF retrieved — needs review", cls: "warn" };
        }
        return { label: "PDF retrieved", cls: "info" };
      case "INPUT_VALIDATION_ERROR":
        return { label: "Error in source data", cls: "err" };
      case "NO_MATCH":
        return { label: "No matching record", cls: "neutral" };
      case "AMBIGUOUS_RESULT":
        return { label: "Multiple matches — needs review", cls: "warn" };
      case "UNSUPPORTED_WEBSITE":
        return { label: "Unsupported website", cls: "neutral" };
      case "MISSING_ENGINE_CONFIGURATION":
        return { label: "Engine configuration missing", cls: "warn" };
      case "TECHNICAL_FAILURE":
        return { label: "Technical failure — needs review", cls: "warn" };
      case "REVIEW_REQUIRED":
        return { label: "Needs review", cls: "warn" };
      case "CONFIGURATION_ERROR":
        return { label: "Configuration error", cls: "err" };
      default:
        return {
          label: status ? status.replace(/_/g, " ").toLowerCase() : "Unknown outcome",
          cls: "neutral"
        };
    }
  }
  function outcomeTag(result) {
    const meta = outcomeMeta(result);
    return tag(meta.cls, meta.label);
  }

  function runStatusMeta(status) {
    switch (status) {
      case "READY": return { label: "Ready", cls: "neutral" };
      case "RUNNING": return { label: "Running", cls: "info" };
      case "STOP_REQUESTED": return { label: "Stopping", cls: "warn" };
      case "COMPLETED": return { label: "Completed", cls: "ok" };
      case "STOPPED": return { label: "Stopped", cls: "neutral" };
      case "FAILED": return { label: "Failed", cls: "err" };
      default: return { label: status || "Unknown", cls: "neutral" };
    }
  }

  function comparisonMeta(outcome) {
    switch (outcome) {
      case "MATCH": return { cls: "res-match", icon: ICON.check, label: "Match" };
      case "MISMATCH": return { cls: "res-mis", icon: ICON.cross, label: "Mismatch" };
      case "MISSING_SOURCE": return { cls: "res-np", icon: "", label: "Not on source" };
      case "NOT_SUPPLIED": return { cls: "res-np", icon: "", label: "Not supplied" };
      case "UNCERTAIN": return { cls: "res-unc", icon: ICON.warn, label: "Uncertain" };
      default: return { cls: "res-np", icon: "", label: String(outcome || "Unknown") };
    }
  }

  function sourceHosts(run) {
    const hosts = [];
    run.results.forEach((result) => {
      const host = safeHost(result.website_url);
      if (host) hosts.push(host);
    });
    return uniq(hosts);
  }

  function sourceCell(run) {
    const hosts = sourceHosts(run);
    if (hosts.length === 0) return `<span class="src" title="No submitted website URL in the received results">${ICON.globe}<span class="mono">—</span></span>`;
    if (hosts.length > 1) return `<span class="src" title="Distinct hosts from workbook-supplied URLs; not proof of visit">${ICON.globe}Multiple submitted sites</span>`;
    return `<span class="src" title="Workbook-supplied host; not proof of visit">${ICON.globe}<span class="mono">${esc(hosts[0])}</span></span>`;
  }

  function runDiscrepancyCount(run) {
    let count = 0;
    run.results.forEach((result) => {
      const comparisons = (result.post_processing && result.post_processing.comparisons) || [];
      if (comparisons.some((item) => item.outcome === "MISMATCH")) count += 1;
    });
    return count;
  }

  function runMeta(run) {
    const statusMeta = run.unavailable
      ? { label: "Unavailable", cls: "err" }
      : runStatusMeta(run.status);
    const parts = [tag(statusMeta.cls, statusMeta.label)];
    if (run.recordCount) parts.push(`<span class="mini">${run.processedCount} / ${run.recordCount} records</span>`);
    const disc = runDiscrepancyCount(run);
    if (disc) parts.push(tag("err", `${disc} discrepanc${disc === 1 ? "y" : "ies"}`));
    if (run.reviewRequiredCount) parts.push(tag("warn", `${run.reviewRequiredCount} needs review`));
    return parts.join("");
  }

  function runAccordion(run) {
    const expanded = state.openRuns.has(run.runId);
    return `
      <div class="run">
        <button type="button" class="run-head" data-run="${esc(run.runId)}" aria-expanded="${expanded ? "true" : "false"}">
          ${ICON.chev}
          <span class="run-id" title="${esc(run.runId)}">${esc(shortId(run.runId))}</span>
          <span class="run-info">
            <span><span class="k">Excel</span> ${esc(run.file.name)}</span>
            ${sourceCell(run)}
            <span><span class="k">Started</span> ${esc(run.startedAt ? formatDateTime(run.startedAt) : formatDateTime(run.createdAt))}</span>
          </span>
          <span class="run-meta">${runMeta(run)}</span>
        </button>
        <div class="run-body" ${expanded ? "" : "hidden"}>${runBody(run)}</div>
      </div>`;
  }

  function runBody(run) {
    const results = Array.from(run.results.values()).sort((a, b) => {
      return Number(a.source_row_number) - Number(b.source_row_number);
    });

    let head = "";
    if (run.error) {
      head += `<div class="callout err"><span class="ic">${ICON.warn}</span><div><span class="lab">Run problem</span>${esc(run.error)}</div></div>`;
    }

    if (!results.length) {
      let message;
      if (run.unavailable) message = "No record results were received before this run became unavailable.";
      else if (run.terminal) message = "The run finished without a record-level result.";
      else if (run.status === "READY") message = "The run is ready. Starting it will stream record results here.";
      else message = "Waiting for the first record result…";
      return head + `<div class="inflight">${isTerminal(run.status) || run.unavailable ? ICON.warn : '<span class="spin" aria-hidden="true"></span>'}${esc(message)}</div>`;
    }

    const rows = results.map((result) => resultRow(run, result)).join("");
    const statusLine = Object.keys(run.statusCounts || {}).sort().map((key) => {
      return `<span class="mini">${esc(key.replace(/_/g, " ").toLowerCase())}: ${run.statusCounts[key]}</span>`;
    }).join(" · ");

    return `${head}
      <div class="tbl scroll">
        <table>
          <thead><tr><th>Row</th><th>Nurse / Input</th><th>License Number</th><th>License Type</th><th>Source Status</th><th>Verification Outcome</th><th></th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
      ${statusLine ? `<div class="file-meta2" style="margin-top:10px">${statusLine}</div>` : ""}`;
  }

  function resultRow(run, result) {
    const input = result.input_record || {};
    const source = (result.post_processing && result.post_processing.source_fields) || {};
    const rowNumber = result.source_row_number;
    const key = run.runId + ":" + rowNumber;
    const detailId = "det-" + run.runId + "-" + rowNumber;
    const open = state.openDetails.has(key);
    const name = displayName(input, source);
    const license = input.license_number || source.license_number || "";
    const type = input.license_type || source.license_type || "";
    const status = source.license_status || "";

    return `
      <tr>
        <td class="num">Row ${esc(rowNumber)}</td>
        <td class="name">${name ? esc(name) : '<span class="res-np">—</span>'}</td>
        <td class="num">${license ? esc(license) : '<span class="res-np">—</span>'}</td>
        <td>${type ? esc(type) : '<span class="res-np">—</span>'}</td>
        <td>${status ? esc(status) : '<span class="res-np">—</span>'}</td>
        <td>${outcomeTag(result)}</td>
        <td><button type="button" class="linkbtn" data-detail-key="${esc(key)}" data-detail-target="${esc(detailId)}" aria-expanded="${open ? "true" : "false"}">${open ? "Hide Details" : "View Details"}</button></td>
      </tr>
      <tr id="${esc(detailId)}" ${open ? "" : "hidden"}><td colspan="7" class="detail-cell">${detailPanel(result)}</td></tr>`;
  }

  function comparisonRows(comparisons) {
    return comparisons.map((item) => {
      const meta = comparisonMeta(item.outcome);
      const mismatch = item.outcome === "MISMATCH";
      return `<tr class="${mismatch ? "mismatch" : ""}">
        <td>${esc(fieldLabel(item.field))}</td>
        <td>${suppliedText(item.supplied)}</td>
        <td>${sourceText(item.source)}</td>
        <td class="res ${meta.cls}"><span class="cell-ic">${meta.icon}${esc(meta.label)}</span></td>
      </tr>`;
    }).join("");
  }

  function comparisonSummary(comparisons) {
    const counts = { MATCH: 0, MISMATCH: 0, MISSING_SOURCE: 0, NOT_SUPPLIED: 0, UNCERTAIN: 0 };
    comparisons.forEach((item) => { if (counts[item.outcome] != null) counts[item.outcome] += 1; });
    const parts = [];
    if (counts.MATCH) parts.push(`<span class="c ok">${ICON.check}${counts.MATCH} Matched</span>`);
    if (counts.MISMATCH) parts.push(`<span class="c mis">${ICON.cross}${counts.MISMATCH} Mismatch</span>`);
    if (counts.NOT_SUPPLIED) parts.push(`<span class="c np">${counts.NOT_SUPPLIED} Not supplied</span>`);
    if (counts.MISSING_SOURCE) parts.push(`<span class="c np">${counts.MISSING_SOURCE} Not on source</span>`);
    if (counts.UNCERTAIN) parts.push(`<span class="c np">${counts.UNCERTAIN} Uncertain</span>`);
    return parts.length ? `<div class="cmpsum">${parts.join("")}</div>` : "";
  }

  function sourceFactsTable(source) {
    const rows = SOURCE_FIELD_ORDER.map((field) => {
      return `<tr><td>${esc(fieldLabel(field))}</td><td>${sourceText(source[field])}</td></tr>`;
    }).join("");
    return `
      <div class="sechead">Official source details</div>
      <div class="tbl scroll">
        <table><thead><tr><th>Field</th><th>Official Source Value</th></tr></thead><tbody>${rows}</tbody></table>
      </div>`;
  }

  function inputTable(input) {
    const rows = INPUT_FIELD_ORDER.map((field) => {
      return `<tr><td>${esc(fieldLabel(field))}</td><td>${suppliedText(input[field])}</td></tr>`;
    }).join("");
    return `
      <div class="sechead">Submitted workbook record</div>
      <div class="tbl scroll">
        <table><thead><tr><th>Field</th><th>Submitted Value</th></tr></thead><tbody>${rows}</tbody></table>
      </div>`;
  }

  function commentBlock(result, comparisons) {
    const entries = [];
    const add = (text) => {
      const value = String(text || "").trim();
      if (value && !entries.includes(value)) entries.push(value);
    };

    comparisons.forEach((item) => {
      if (item.note) add(`${fieldLabel(item.field)}: ${item.note}`);
    });
    comparisons.filter((item) => item.outcome === "MISMATCH").forEach((item) => {
      add(`${fieldLabel(item.field)} mismatch — submitted ${jsonValue(item.supplied) || "(not supplied)"}, source ${jsonValue(item.source) || "(not on source)"}.`);
    });
    (result.validation_errors || []).forEach((issue) => {
      add(`${fieldLabel(issue.field)}: ${issue.message || issue.code}`);
    });
    if (result.review_reason) add(result.review_reason);
    if (result.message) add(result.message);

    if (!entries.length) return "";
    const warn = comparisons.some((item) => item.outcome === "MISMATCH" || item.outcome === "UNCERTAIN") ||
      (result.validation_errors && result.validation_errors.length) ||
      result.review_required ||
      (result.post_processing && result.post_processing.status && result.post_processing.status !== "COMPLETED");
    return `<div class="comments ${warn ? "warn" : "ok"}">
      <span class="lab">Comments &amp; discrepancies</span>
      ${entries.map((entry) => esc(entry)).join(" ")}
    </div>`;
  }

  function websiteBlock(result) {
    const raw = result.website_url || "";
    const safe = safeHttpUrl(raw);
    let value;
    if (!raw) {
      value = '<span class="res-np">Not supplied</span>';
    } else if (safe) {
      value = `<a href="${esc(safe)}" target="_blank" rel="noopener noreferrer">${esc(raw)}</a>`;
    } else {
      value = esc(raw);
    }
    return `
      <div class="kv">
        <div class="i"><span class="k">Submitted website URL (workbook value — not proof of visit)</span><span class="v">${value}</span></div>
        <div class="i"><span class="k">Website ID</span><span class="v">${result.website_id ? esc(result.website_id) : '<span class="res-np">—</span>'}</span></div>
        <div class="i"><span class="k">Engine</span><span class="v">${result.engine ? esc(result.engine) : '<span class="res-np">—</span>'}</span></div>
      </div>`;
  }

  function pdfBlock(result) {
    if (!result.pdf_available) return "";
    return `<div class="kv">
      <div class="i"><span class="k">PDF artifact</span><span class="v">${result.pdf_filename ? esc(result.pdf_filename) : "Retrieved"} — download is not available in this POC.</span></div>
    </div>`;
  }

  function detailPanel(result) {
    const input = result.input_record || {};
    const source = (result.post_processing && result.post_processing.source_fields) || null;
    const comparisons = (result.post_processing && result.post_processing.comparisons) || [];
    const name = displayName(input, source || {});

    let html = `
      <div class="detail">
        <div class="idrow">
          <div>
            <div class="nm">${name ? esc(name) : "Record " + esc(result.source_row_number)}</div>
            <div class="meta">
              <span>Row ${esc(result.source_row_number)}</span>
              ${input.license_number ? `<span>License ${esc(input.license_number)}</span>` : ""}
              ${input.license_type ? `<span>${esc(input.license_type)}</span>` : ""}
            </div>
          </div>
          ${outcomeTag(result)}
        </div>`;

    html += websiteBlock(result);

    if (result.validation_errors && result.validation_errors.length) {
      html += `<div class="callout err"><span class="ic">${ICON.warn}</span><div><span class="lab">Input validation errors</span>${result.validation_errors.map((issue) => {
        return `<div>${esc(fieldLabel(issue.field))}: ${esc(issue.message || issue.code)}</div>`;
      }).join("")}</div></div>`;
    }

    if (result.review_reason) {
      html += `<div class="callout warn"><span class="ic">${ICON.warn}</span><div><span class="lab">Review reason</span>${esc(result.review_reason)}</div></div>`;
    }

    if (comparisons.length) {
      html += comparisonSummary(comparisons);
      html += `<div class="sechead">Field-by-field comparison</div>
        <div class="tbl scroll cmp">
          <table>
            <thead><tr><th>Field</th><th>Claimed Information</th><th>Official Source</th><th>Result</th></tr></thead>
            <tbody>${comparisonRows(comparisons)}</tbody>
          </table>
        </div>`;
    } else {
      const ppStatus = result.post_processing && result.post_processing.status;
      html += `<p class="hint" style="margin-top:12px">${ppStatus ? `Post-processing status: ${esc(ppStatus.replace(/_/g, " ").toLowerCase())}.` : "No field comparison was performed for this outcome."}</p>`;
    }

    if (source) html += sourceFactsTable(source);
    html += inputTable(input);
    html += commentBlock(result, comparisons);
    html += pdfBlock(result);
    html += `</div>`;
    return html;
  }

  function renderResults() {
    recomputeCounters();
    const c = state.counters;

    setStatVal("#sumProcessed", c.processed);
    setStatVal("#sumPdf", c.pdf, "ok");
    setStatVal("#sumDisc", c.disc, "err");
    setStatVal("#sumReview", c.review, "warn");

    $("#resSub").textContent = `Current session · ${state.runs.length} verification run${state.runs.length === 1 ? "" : "s"}`;

    const hasRuns = state.runs.length > 0;
    $("#emptyRes").hidden = hasRuns;
    $("#clearBtn").disabled = !hasRuns || Boolean(activeRun()) || Boolean(state.transient);

    // Incremental result renders must not steal keyboard focus from an open
    // run or detail control.
    const active = document.activeElement;
    const focusDetail = active && active.getAttribute ? active.getAttribute("data-detail-key") : null;
    const focusRun = active && active.getAttribute ? active.getAttribute("data-run") : null;

    runsEl.innerHTML = state.runs.map((run) => runAccordion(run)).join("");
    runsEl.hidden = !hasRuns;

    if (focusDetail) {
      const target = Array.from(runsEl.querySelectorAll("[data-detail-key]"))
        .find((el) => el.getAttribute("data-detail-key") === focusDetail);
      if (target) target.focus();
    } else if (focusRun) {
      const target = Array.from(runsEl.querySelectorAll(".run-head"))
        .find((el) => el.getAttribute("data-run") === focusRun);
      if (target) target.focus();
    }
  }

  function setStatVal(sel, n, cls) {
    const el = $(sel);
    if (!el) return;
    el.textContent = n;
    el.className = "stat-v" + (n > 0 ? " has" + (cls ? " " + cls : "") : "");
  }

  runsEl.addEventListener("click", (event) => {
    const head = event.target.closest(".run-head");
    if (head) {
      const runId = head.getAttribute("data-run");
      if (runId) {
        if (state.openRuns.has(runId)) state.openRuns.delete(runId);
        else state.openRuns.add(runId);
        renderResults();
      }
      return;
    }

    const toggle = event.target.closest("[data-detail-key]");
    if (toggle) {
      const key = toggle.getAttribute("data-detail-key");
      if (key) {
        if (state.openDetails.has(key)) state.openDetails.delete(key);
        else state.openDetails.add(key);
        renderResults();
      }
    }
  });

  /* ============================================================
     ERROR TEXT
     ============================================================ */
  function uploadErrorMessage(err) {
    if (err && err.status === 400) return err.message;
    if (err && err.status === 413) return "The workbook exceeds the 10 MB upload limit.";
    if (err && err.status === 422) return "Select one .xlsx workbook before starting.";
    return err && err.message ? err.message : "The workbook could not be uploaded.";
  }

  /* ============================================================
     BOOT
     ============================================================ */
  function renderAll() {
    renderUpload();
    renderActions();
    renderActivity();
    renderResults();
  }

  renderAll();
})();
