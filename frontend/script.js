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
      result.verification_outcome === "NEEDS_HUMAN_REVIEW" ||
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
    runSeq: 0,                  // per-session sequential run number (#001, #002, …)
    counters: { processed: 0, success: 0, disc: 0, review: 0, notFound: 0 },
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
    state.runSeq += 1;
    run.seq = state.runSeq;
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

  // Session counters mirror the backend summary (runs.py `_summary`) exactly:
  //   successful_count         = VERIFIED + RECORD_FOUND
  //   discrepancy_count        = DISCREPANCY_FOUND only
  //   needs_human_review_count = NEEDS_HUMAN_REVIEW only
  //   Not Found                = NO_MATCHING_RECORD only
  //                              (verification_outcome_counts.NO_MATCHING_RECORD)
  // These outcome categories are mutually exclusive. INPUT_ERROR contributes
  // to Processed only, so Processed may exceed the sum of the other cards.
  // `review_required` remains an independent internal flag and is not used for
  // the Needs Human Review card.
  function recomputeCounters() {
    const seen = new Set();
    const next = { processed: 0, success: 0, disc: 0, review: 0, notFound: 0 };
    state.runs.forEach((run) => {
      run.results.forEach((result, key) => {
        const identity = run.runId + ":" + key;
        if (seen.has(identity)) return;
        seen.add(identity);
        next.processed += 1;
        switch (result.verification_outcome) {
          case "VERIFIED":
          case "RECORD_FOUND": next.success += 1; break;
          case "DISCREPANCY_FOUND": next.disc += 1; break;
          case "NEEDS_HUMAN_REVIEW": next.review += 1; break;
          case "NO_MATCHING_RECORD": next.notFound += 1; break;
          default: break;
        }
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
    state.runSeq = 0;
    state.counters = { processed: 0, success: 0, disc: 0, review: 0, notFound: 0 };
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

  // Every timeline entry gets a per-run id at the moment its real SSE event is
  // accepted, so the Live Activity renderer can append new entries without
  // re-creating (or re-animating) the ones already shown.
  function pushTimeline(run, entry) {
    run.timelineSeq = (run.timelineSeq || 0) + 1;
    entry.id = run.timelineSeq;
    run.activity.push(entry);
  }

  function onActivity(run, event) {
    const data = parseEvent(event);
    if (!data || !acceptSequence(run, data.sequence)) return;
    pushTimeline(run, {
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
      const rowKey = String(result.source_row_number);
      run.results.set(rowKey, result);
      recountRun(run);
      // One record-completion timeline entry per processed record, driven by
      // the authoritative verification_result. Sequence replay is already
      // rejected by acceptSequence; the row set additionally guards against a
      // record being described twice (e.g. after snapshot recovery + replay).
      if (!run.outcomeRows) run.outcomeRows = new Set();
      if (!run.outcomeRows.has(rowKey)) {
        run.outcomeRows.add(rowKey);
        pushTimeline(run, {
          kind: "outcome",
          row: result.source_row_number,
          position: run.outcomeRows.size,
          timestamp: data.timestamp || null
        });
      }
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

    pushTimeline(run, {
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

  const NEUTRAL_NODE = '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><circle cx="12" cy="12" r="9"/></svg>';
  const NOT_FOUND_NODE = '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" aria-hidden="true"><path d="M6 12h12" stroke-linecap="round"/></svg>';

  function activityIcon(cls) {
    return cls === "ok" ? ICON.check : cls === "warn" ? ICON.warn : cls === "err" ? ICON.cross : NEUTRAL_NODE;
  }

  // Record-completion treatment per authoritative verification_outcome:
  // node class (status circle) and tinted card class.
  const OUTCOME_TIMELINE = {
    VERIFIED: { node: "ok", card: "ok" },
    RECORD_FOUND: { node: "ok", card: "ok" },
    DISCREPANCY_FOUND: { node: "err", card: "disc" },
    NEEDS_HUMAN_REVIEW: { node: "warn", card: "warn" },
    NO_MATCHING_RECORD: { node: "nf", card: "nf" },
    INPUT_ERROR: { node: "err", card: "err" }
  };

  // The `record_outcome` activity milestone reports the intermediate
  // acquisition status (e.g. PDF_DOWNLOADED) for a record whose final
  // verification_result follows immediately. The result entry represents that
  // completion, so the milestone is kept in run.activity but not rendered twice.
  function timelineItems(run) {
    return run.activity.filter((item) => item.stage !== "record_outcome");
  }

  // Concise relevant fact for a completion entry, using only backend data.
  function outcomeEntrySub(result) {
    const findings = result.findings || [];
    const finding = findings.find((f) => f && COMPARISON_FINDING_CODES.has(f.code) && hasText(f.message)) ||
      findings.find((f) => f && hasText(f.message));
    if (finding) return String(finding.message).trim();
    const summary = result.comparison_summary;
    if (summary && summary.compared > 0) return `${summary.matched} of ${summary.compared} compared fields matched`;
    return "";
  }

  function timelineEntryHtml(run, item, index, count, enter) {
    const animate = enter && !prefersReducedMotion();
    const inCls = index === 0 ? "none" : "done" + (animate ? " grow" : "");
    const lineCls = index === count - 1 ? "none" : "done";
    const isOutcome = item.kind === "outcome";
    let node;
    let icon;
    let bodyCls = "ev-body";
    let title;
    let sub;

    if (isOutcome) {
      const result = run.results.get(String(item.row)) || {};
      const look = OUTCOME_TIMELINE[result.verification_outcome] || OUTCOME_TIMELINE.NEEDS_HUMAN_REVIEW;
      const input = result.input_record || {};
      const source = (result.post_processing && result.post_processing.source_fields) || {};
      const who = displayName(input, source) || input.license_number || source.license_number || `Row ${item.row}`;
      const position = `Record ${item.position}${run.recordCount ? ` of ${run.recordCount}` : ""}`;
      node = look.node;
      icon = node === "nf" ? NOT_FOUND_NODE : activityIcon(node);
      bodyCls += ` ev-out ${look.card}`;
      title = `${position} · ${who} — ${outcomeMeta(result).label}`;
      sub = outcomeEntrySub(result);
    } else {
      node = activityClass(item.stage);
      icon = activityIcon(node);
      title = item.message;
      sub = stageLabel(item.stage) + (item.row != null ? ` · row ${item.row}` : "");
    }

    return `<div class="ev${isOutcome ? " ev-o" : ""}${animate ? " enter" : ""}" data-tl="${item.id}">` +
      `<div class="ev-rail"><span class="ev-in ${inCls}"></span><span class="ev-ic ${node}">${icon}</span><span class="ev-line ${lineCls}"></span></div>` +
      `<div class="${bodyCls}"><div class="ev-top"><span class="ev-t">${esc(formatTime(item.timestamp))}</span><span class="ev-d">${esc(title)}</span></div>` +
      `${sub ? `<div class="ev-s">${esc(sub)}</div>` : ""}</div></div>`;
  }

  /* ---------- motion & auto-follow ---------- */
  const reducedMotionQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  function prefersReducedMotion() {
    return Boolean(reducedMotionQuery && reducedMotionQuery.matches);
  }

  // Auto-follow for the Live Activity log container only. `programmatic` marks
  // our own smooth scroll so its intermediate scroll events are not mistaken
  // for the user scrolling up.
  const follow = { on: true, programmatic: false };

  function bindFollow(timeline) {
    const userIntent = () => { follow.programmatic = false; };
    ["wheel", "touchstart", "pointerdown", "keydown"].forEach((type) => {
      timeline.addEventListener(type, userIntent, { passive: true });
    });
    timeline.addEventListener("scroll", () => {
      const atBottom = timeline.scrollHeight - timeline.scrollTop - timeline.clientHeight <= 24;
      if (follow.programmatic) {
        if (atBottom) follow.programmatic = false;
        return;
      }
      follow.on = atBottom;   // scrolled up: pause; back at the bottom: resume
    }, { passive: true });
  }

  function scrollToLatest(timeline, smooth) {
    const target = timeline.scrollHeight - timeline.clientHeight;
    const distance = target - timeline.scrollTop;
    if (distance <= 1) return;
    follow.programmatic = true;
    // Bursts of events restart the smooth scroll before it settles; once the
    // log has fallen more than one viewport behind, jump so it keeps up.
    const glide = smooth && !prefersReducedMotion() && distance <= timeline.clientHeight;
    timeline.scrollTo({ top: target, behavior: glide ? "smooth" : "auto" });
  }

  /* ---------- current-step glow ---------- */
  // The glow marks the latest reported activity while execution is ongoing.
  // Backend activity events are milestones, so the node keeps its own status
  // icon (no spinner) and no claim is made that a specific operation is still
  // running. Completion entries, terminal runs, disconnects and unavailable
  // runs never glow.
  function glowTargetId(run, items) {
    const live = !run.terminal && !run.unavailable &&
      (run.status === "RUNNING" || run.status === "STOP_REQUESTED") &&
      state.transient !== "reconnecting";
    if (!live || !items.length) return null;
    const last = items[items.length - 1];
    return last.kind === "outcome" ? null : last.id;
  }

  function applyGlow(timeline, run, items) {
    const target = glowTargetId(run, items);
    timeline.querySelectorAll(".ev-ic.glow").forEach((el) => {
      if (Number(el.closest(".ev").getAttribute("data-tl")) !== target) el.classList.remove("glow");
    });
    if (target != null) {
      const node = timeline.querySelector(`.ev[data-tl="${target}"] .ev-ic`);
      if (node) node.classList.add("glow");   // no-op if already glowing: no restart
    }
  }

  // Append-only timeline update: existing nodes stay in the DOM (stable, no
  // re-animation); only genuinely new entries are added. Falls back to a full
  // rebuild when the run changes or the rendered list is not a prefix.
  function updateTimeline(content, run) {
    const items = timelineItems(run);
    let timeline = content.querySelector(".timeline");
    const sameRun = Boolean(timeline) && timeline.getAttribute("data-run") === run.runId;
    const renderedIds = sameRun ? Array.from(timeline.children).map((el) => Number(el.getAttribute("data-tl"))) : null;
    const isPrefix = Boolean(renderedIds) && renderedIds.length <= items.length &&
      renderedIds.every((id, i) => items[i].id === id);

    if (!isPrefix) {
      const previousScroll = sameRun ? timeline.scrollTop : null;
      if (!sameRun) follow.on = true;
      content.innerHTML = `<div class="timeline" role="log" tabindex="0" aria-label="Current run activity" data-run="${esc(run.runId)}">` +
        items.map((item, i) => timelineEntryHtml(run, item, i, items.length, false)).join("") + `</div>`;
      timeline = content.querySelector(".timeline");
      bindFollow(timeline);
      applyGlow(timeline, run, items);
      if (follow.on) scrollToLatest(timeline, false);
      else if (previousScroll != null) timeline.scrollTop = previousScroll;
      return;
    }

    if (renderedIds.length < items.length) {
      const previousLast = timeline.lastElementChild;
      if (previousLast) {
        // Extend the green connector from the former last node towards the new one.
        const line = previousLast.querySelector(".ev-line");
        if (line) line.className = "ev-line done" + (prefersReducedMotion() ? "" : " grow");
      }
      timeline.insertAdjacentHTML("beforeend", items.slice(renderedIds.length)
        .map((item, k) => timelineEntryHtml(run, item, renderedIds.length + k, items.length, true)).join(""));
      applyGlow(timeline, run, items);
      if (follow.on) scrollToLatest(timeline, true);
      return;
    }

    applyGlow(timeline, run, items);
  }

  // Live Activity keeps two stable children: the notice and the content, so a
  // notice change never re-creates the timeline.
  activityBody.innerHTML = '<div class="act-notice"></div><div class="act-content"></div>';
  const activityNotice = activityBody.querySelector(".act-notice");
  const activityContent = activityBody.querySelector(".act-content");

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

    activityNotice.innerHTML = state.notice
      ? `<div class="callout err"><span class="ic">${ICON.warn}</span><div><span class="lab">Notice</span>${esc(state.notice)}</div></div>`
      : "";

    if (!(busy && !run) && run && timelineItems(run).length) {
      updateTimeline(activityContent, run);
      return;
    }

    let body;
    if (busy && !run) {
      body = `<div class="empty"><div class="ic">${state.transient === "uploading" ? ICON.excel : ICON.globe}</div><p>${state.transient === "uploading" ? "Uploading the workbook to the local backend…" : "Starting the orchestration run…"}</p></div>`;
    } else if (run) {
      body = `<div class="empty"><div class="ic"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M12 7v5l3 2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="12" cy="12" r="9"/></svg></div><p>${isTerminal(run.status) || run.unavailable ? "No activity events were retained for this run." : "Waiting for backend activity events…"}</p></div>`;
    } else {
      body = `<div class="empty"><div class="ic"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M12 7v5l3 2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="12" cy="12" r="9"/></svg></div><p>No verification activity yet. Start a verification to view live progress.</p></div>`;
    }
    activityContent.innerHTML = body;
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
    ncsbn_id: "NCSBN ID"
  };

  // Order used for the "Official source details" table (lookup / review panels).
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
  function hasText(value) {
    return !(value === null || value === undefined || String(value).trim() === "");
  }
  // Render a value, or an em dash placeholder when the backend supplied none.
  function textOr(value) {
    return hasText(value) ? esc(String(value)) : '<span class="res-np">—</span>';
  }

  function displayName(input, source) {
    source = source || {};
    const fromInput = input.full_name || [input.first_name, input.last_name].filter(Boolean).join(" ");
    return fromInput || source.full_name || source.name_on_license || "";
  }

  // "01 Dec 09:14" — matches the design's run-header "Started" format.
  function formatStarted(value) {
    if (!value) return "—";
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return "—";
    const day = String(d.getDate()).padStart(2, "0");
    const mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][d.getMonth()];
    return `${day} ${mon} ${d.toTimeString().slice(0, 5)}`;
  }

  // The Verification Outcome column reflects the authoritative, final
  // `verification_outcome` code from the backend — never the intermediate
  // acquisition status. The six codes map one-to-one onto the design badges.
  const OUTCOME_META = {
    VERIFIED: { label: "Verified", cls: "ok" },
    RECORD_FOUND: { label: "Record Found", cls: "ok" },
    DISCREPANCY_FOUND: { label: "Discrepancy Found", cls: "err" },
    NEEDS_HUMAN_REVIEW: { label: "Needs Human Review", cls: "warn" },
    NO_MATCHING_RECORD: { label: "Not Found", cls: "neutral" },
    INPUT_ERROR: { label: "Input Error", cls: "err" }
  };
  function outcomeMeta(result) {
    return OUTCOME_META[result.verification_outcome] || { label: "Needs Human Review", cls: "warn" };
  }
  function outcomeTag(result) {
    const meta = outcomeMeta(result);
    return tag(meta.cls, meta.label);
  }

  // License Status badge classes, per the design: Active=ok, Suspended=warn,
  // Expired=neutral, anything else (incl. Unknown / empty)=neutral.
  function statusTagClass(status) {
    const s = String(status || "").trim().toLowerCase();
    if (!s) return "neutral";
    if (s.includes("active")) return "ok";
    if (s.includes("suspend")) return "warn";
    if (s.includes("expire")) return "neutral";
    return "neutral";
  }
  function statusCell(input, source) {
    const status = (source && source.license_status) || input.license_status || "";
    if (!String(status).trim()) return '<span class="res-np">—</span>';
    return tag(statusTagClass(status), status);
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
      case "MISSING_SOURCE": return { cls: "res-np", icon: "", label: "Not on Source" };
      case "NOT_SUPPLIED": return { cls: "res-np", icon: "", label: "Not Provided" };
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

  function pad3(n) { return String(n == null ? 0 : n).padStart(3, "0"); }

  // Per-run tally mirroring the backend summary buckets exactly: successful =
  // VERIFIED + RECORD_FOUND, discrepancies = DISCREPANCY_FOUND only, and
  // needs human review = NEEDS_HUMAN_REVIEW only. Outcome categories are
  // mutually exclusive; review_required remains an independent internal flag.
  function runOutcomeCounts(run) {
    const counts = { success: 0, disc: 0, review: 0, notFound: 0, inputError: 0 };
    run.results.forEach((result) => {
      switch (result.verification_outcome) {
        case "VERIFIED":
        case "RECORD_FOUND": counts.success += 1; break;
        case "DISCREPANCY_FOUND": counts.disc += 1; break;
        case "NEEDS_HUMAN_REVIEW": counts.review += 1; break;
        case "NO_MATCHING_RECORD": counts.notFound += 1; break;
        case "INPUT_ERROR": counts.inputError += 1; break;
        default: break;
      }
    });
    return counts;
  }

  function runMeta(run) {
    const statusMeta = run.unavailable
      ? { label: "Unavailable", cls: "err" }
      : runStatusMeta(run.status);
    // Order per the approved design: record count, outcome counts, then the
    // run status badge last (rightmost).
    const parts = [];
    if (run.recordCount) parts.push(`<span class="mini">${run.processedCount} / ${run.recordCount} records</span>`);
    const c = runOutcomeCounts(run);
    if (c.success) parts.push(tag("ok", `${c.success} successful`));
    if (c.disc) parts.push(tag("err", `${c.disc} discrepanc${c.disc === 1 ? "y" : "ies"}`));
    if (c.review) parts.push(tag("warn", `${c.review} needs human review`));
    if (c.notFound) parts.push(tag("neutral", `${c.notFound} not found`));
    parts.push(tag(statusMeta.cls, statusMeta.label));
    return parts.join("");
  }

  function runAccordion(run) {
    const expanded = state.openRuns.has(run.runId);
    return `
      <div class="run">
        <button type="button" class="run-head" data-run="${esc(run.runId)}" aria-expanded="${expanded ? "true" : "false"}">
          ${ICON.chev}
          <span class="run-id" title="${esc(run.runId)}">#${esc(pad3(run.seq))}</span>
          <span class="run-info">
            <span><span class="k">Excel</span> ${esc(run.file.name)}</span>
            ${sourceCell(run)}
            <span><span class="k">Started</span> ${esc(formatStarted(run.startedAt || run.createdAt))}</span>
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

    return `${head}
      <div class="tbl scroll">
        <table>
          <thead><tr><th>Nurse Name</th><th>License Number</th><th>License Type</th><th>License Status</th><th>Verification Outcome</th><th></th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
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

    return `
      <tr>
        <td class="name">${name ? esc(name) : '<span class="res-np">—</span>'}</td>
        <td class="num">${license ? esc(license) : '<span class="res-np">—</span>'}</td>
        <td>${type ? esc(type) : '<span class="res-np">—</span>'}</td>
        <td>${statusCell(input, source)}</td>
        <td>${outcomeTag(result)}</td>
        <td><button type="button" class="linkbtn" data-detail-key="${esc(key)}" data-detail-target="${esc(detailId)}" aria-expanded="${open ? "true" : "false"}">${open ? "Hide Details" : "View Details"}</button></td>
      </tr>
      <tr id="${esc(detailId)}" ${open ? "" : "hidden"}><td colspan="6" class="detail-cell">${detailPanel(result)}</td></tr>`;
  }

  // ---- Detail-panel building blocks (design: idrow, cmpsum, comparison
  //      table, comments, source evidence) -------------------------------

  function idRowHtml(result, input, source) {
    const name = displayName(input, source || {});
    const meta = [`<span>Row ${esc(result.source_row_number)}</span>`];
    const lic = input.license_number || (source && source.license_number) || "";
    if (lic) meta.push(`<span>License ${esc(lic)}</span>`);
    const type = input.license_type || (source && source.license_type) || "";
    if (type) meta.push(`<span>${esc(type)}</span>`);
    return `
      <div class="idrow">
        <div>
          <div class="nm">${name ? esc(name) : "Record " + esc(result.source_row_number)}</div>
          <div class="meta">${meta.join("")}</div>
        </div>
        ${outcomeTag(result)}
      </div>`;
  }

  // Comparison counters come from the backend's authoritative
  // comparison_summary, not from re-counting the comparison rows.
  function cmpSummaryHtml(summary) {
    if (!summary) return "";
    const parts = [];
    if (summary.matched) parts.push(`<span class="c ok">${ICON.check}${summary.matched} Matched</span>`);
    if (summary.mismatched) parts.push(`<span class="c mis">${ICON.cross}${summary.mismatched} Mismatch</span>`);
    if (summary.not_supplied) parts.push(`<span class="c np">${summary.not_supplied} Not Provided</span>`);
    if (summary.missing_source) parts.push(`<span class="c np">${summary.missing_source} Not on Source</span>`);
    if (summary.uncertain) parts.push(`<span class="c np">${summary.uncertain} Uncertain</span>`);
    return parts.length ? `<div class="cmpsum">${parts.join("")}</div>` : "";
  }

  function comparisonTableHtml(comparisons) {
    const rows = comparisons.map((item) => {
      const meta = comparisonMeta(item.outcome);
      const mismatch = item.outcome === "MISMATCH";
      return `<tr class="${mismatch ? "mismatch" : ""}">
        <td>${esc(fieldLabel(item.field))}</td>
        <td>${textOr(item.supplied)}</td>
        <td>${textOr(item.source)}</td>
        <td class="res ${meta.cls}"><span class="cell-ic">${meta.icon}${esc(meta.label)}</span></td>
      </tr>`;
    }).join("");
    return `
      <div class="sechead">Field-by-field comparison</div>
      <div class="tbl scroll cmp">
        <table>
          <thead><tr><th>Field</th><th>Claimed Information</th><th>Official Source</th><th>Result</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
  }

  // Official source details (lookup-only / record-found): only populated
  // fields, so the panel is not padded with empty placeholder rows.
  function sourceDetailsHtml(source) {
    if (!source) return "";
    const rows = SOURCE_FIELD_ORDER
      .filter((field) => hasText(source[field]))
      .map((field) => `<tr><td>${esc(fieldLabel(field))}</td><td>${esc(String(source[field]))}</td></tr>`)
      .join("");
    if (!rows) return "";
    return `
      <div class="sechead">Official source details</div>
      <div class="tbl scroll">
        <table><thead><tr><th>Field</th><th>Official Source Value</th></tr></thead><tbody>${rows}</tbody></table>
      </div>`;
  }

  // Comments & discrepancies — driven purely by the backend's findings, so
  // routine "not supplied"/PDF noise never reaches the panel.
  // Only these finding codes are comparison-level outcomes that belong in the
  // "Comments & Discrepancies" section. Every other code (multiple matches,
  // technical/configuration failures, post-processing noise, no-match notes,
  // input-validation) is surfaced by the outcome callouts, not duplicated here.
  const COMPARISON_FINDING_CODES = new Set([
    "field_mismatch", "comparison_uncertain", "source_field_missing"
  ]);

  // Build one concise, design-aligned explanation from a finding's structured
  // fields (code/field/supplied/source), highlighting the submitted and
  // official values. Falls back to the backend message only when the structured
  // values cannot form a sentence. Confirmed mismatches use red emphasis (<b>);
  // uncertain / missing-source use neutral emphasis (<strong>), so the three
  // kinds are visually distinct even inside one block.
  function findingCommentHtml(finding) {
    const label = fieldLabel(finding.field);
    const labelLower = label.toLowerCase();
    const supplied = finding.supplied == null ? "" : String(finding.supplied);
    const source = finding.source == null ? "" : String(finding.source);
    const em = (v) => `<b>${esc(v)}</b>`;             // red emphasis
    const st = (v) => `<strong>${esc(v)}</strong>`;   // neutral emphasis

    if (finding.code === "field_mismatch" && (hasText(supplied) || hasText(source))) {
      return `<div class="cmt">${tag("err", "Mismatch")}<span>${esc(label)} discrepancy identified. ` +
        `The submitted value is ${em(supplied || "—")}, while the official source reports ${em(source || "—")}.</span></div>`;
    }
    if (finding.code === "comparison_uncertain" && (hasText(supplied) || hasText(source))) {
      return `<div class="cmt">${tag("warn", "Uncertain")}<span>The submitted ${esc(label)} is ${st(supplied || "—")}, ` +
        `while the official source reports ${st(source || "—")}. Human review is required to confirm the ${esc(labelLower)}.</span></div>`;
    }
    if (finding.code === "source_field_missing") {
      const chip = tag("neutral", "Not on source");
      if (hasText(supplied)) {
        return `<div class="cmt">${chip}<span>The submitted ${esc(label)} is ${st(supplied)}, ` +
          `but this information is not available in the official source. Human review is required.</span></div>`;
      }
      return `<div class="cmt">${chip}<span>${esc(label)} is not available in the official source. Human review is required.</span></div>`;
    }

    // Structured values unavailable: preserve the backend's own explanation.
    const chip = finding.code === "field_mismatch" ? tag("err", "Mismatch")
      : finding.code === "comparison_uncertain" ? tag("warn", "Uncertain")
      : tag("neutral", "Review");
    const msg = String(finding.message || "").trim();
    return msg ? `<div class="cmt">${chip}<span>${esc(msg)}</span></div>` : "";
  }

  function commentsHtml(result) {
    const lines = [];
    const seen = new Set();
    (result.findings || []).forEach((finding) => {
      if (!finding || !COMPARISON_FINDING_CODES.has(finding.code)) return;
      const key = [finding.code, finding.field || "", finding.supplied || "", finding.source || ""].join("|");
      if (seen.has(key)) return;
      seen.add(key);
      const html = findingCommentHtml(finding);
      if (html) lines.push(html);
    });
    if (!lines.length) return "";
    return `<div class="comments warn">
      <span class="lab">Comments &amp; Discrepancies</span>
      ${lines.join("")}
    </div>`;
  }

  // Search criteria actually used for the lookup (field names + the values
  // supplied for them), shown for the not-found state.
  function searchCriteriaHtml(result, input) {
    const items = (result.search_criteria || [])
      .map((field) => ({ k: fieldLabel(field), v: input[field] }))
      .filter((item) => hasText(item.v));
    if (!items.length) return "";
    const cells = items
      .map((item) => `<div class="i"><span class="k">${esc(item.k)}</span><span class="v">${esc(String(item.v))}</span></div>`)
      .join("");
    return `<div class="sechead">Search criteria used</div><div class="kv">${cells}</div>`;
  }

  // Source evidence card (verified configuration + observed execution).
  // No screenshot is surfaced; the captured-screenshot control is omitted.
  // Renders independently of Comments & Discrepancies, whenever meaningful
  // source evidence is available. Uses the approved official URL (never the
  // workbook-supplied URL), the completion time for the Verification Timestamp
  // (retrieved_at is a separate retrieval time and is not shown), and reports
  // observed execution facts honestly without claiming an unconfirmed visit.
  function evidenceHtml(result) {
    const ev = result.source_evidence;
    if (!ev) return "";
    // Only ever surface an official URL that validates as a real http(s) link,
    // never an unvalidated or workbook-supplied value.
    const officialSafe = safeHttpUrl(ev.official_url || "");
    // Anchor the card on a real official source; without any of these there is
    // nothing meaningful to show, so render nothing rather than an empty panel.
    if (!(hasText(ev.authority) || officialSafe || hasText(ev.completed_at))) {
      return "";
    }

    const items = [];
    if (hasText(ev.authority)) {
      items.push(`<div class="evid-i"><span class="k">Official Source</span><span class="v">${esc(ev.authority)}</span></div>`);
    }
    if (officialSafe) {
      const display = officialSafe.replace(/^https?:\/\//i, "");
      items.push(`<div class="evid-i"><span class="k">Official Licensing Website</span><span class="v">${esc(display)}</span></div>`);
    }
    if (hasText(ev.completed_at)) {
      items.push(`<div class="evid-i"><span class="k">Verification Timestamp</span><span class="v">${esc(formatDateTime(ev.completed_at))}</span></div>`);
    }
    // Observed execution facts, kept distinct from the configured source above.
    const visitText = ev.visited === true ? "Official source visited"
      : ev.visited === false ? "Official source not visited"
      : "Visit not recorded";
    items.push(`<div class="evid-i"><span class="k">Source Visit Information</span><span class="v">${esc(visitText)}</span></div>`);
    const retrievedText = ev.source_fields_available === true
      ? "Source details retrieved"
      : "No source details retrieved";
    items.push(`<div class="evid-i"><span class="k">Retrieved Source Information</span><span class="v">${esc(retrievedText)}</span></div>`);

    const act = officialSafe
      ? `<div class="evid-act"><a class="btn ghost" href="${esc(officialSafe)}" target="_blank" rel="noopener noreferrer">${ICON.extlink}Open Official Website</a></div>`
      : "";
    return `<div class="evid"><div class="evid-h">Source Evidence</div><div class="evid-g">${items.join("")}</div>${act}</div>`;
  }

  // Branch strictly on the authoritative verification_outcome.
  function detailPanel(result) {
    const input = result.input_record || {};
    const source = (result.post_processing && result.post_processing.source_fields) || null;
    const comparisons = (result.post_processing && result.post_processing.comparisons) || [];
    const outcome = result.verification_outcome;

    let html = `<div class="detail">` + idRowHtml(result, input, source);

    if (outcome === "INPUT_ERROR") {
      const errs = result.validation_errors || [];
      const body = errs.length
        ? errs.map((issue) => `<div>${esc(fieldLabel(issue.field))}: ${esc(issue.message || issue.code)}</div>`).join("")
        : esc(result.message || "The submitted record could not be validated.");
      html += `<div class="callout err"><span class="ic">${ICON.warn}</span><div><span class="lab">Input error</span>${body}</div></div>`;
      return html + `</div>`;
    }

    if (outcome === "NO_MATCHING_RECORD") {
      html += `<div class="callout muted"><span class="ic">${ICON.warn}</span><div><span class="lab">No matching record</span>${esc(result.message || "No record matched the supplied search criteria on the official source.")}</div></div>`;
      html += searchCriteriaHtml(result, input);
      html += commentsHtml(result);
      html += evidenceHtml(result);
      return html + `</div>`;
    }

    if (outcome === "NEEDS_HUMAN_REVIEW") {
      const reason = result.review_reason || result.message || "This record needs human review before a verification result can be issued.";
      html += `<div class="callout warn"><span class="ic">${ICON.warn}</span><div><span class="lab">Needs Human Review</span>${esc(reason)}</div></div>`;
      if (comparisons.length) {
        html += cmpSummaryHtml(result.comparison_summary);
        html += comparisonTableHtml(comparisons);
      }
      html += commentsHtml(result);
      html += evidenceHtml(result);
      return html + `</div>`;
    }

    if (outcome === "RECORD_FOUND") {
      html += `<p class="hint">Record located on the official source. No additional information was supplied to compare, so only the official source details are shown.</p>`;
      html += sourceDetailsHtml(source);
      html += commentsHtml(result);
      html += evidenceHtml(result);
      return html + `</div>`;
    }

    // VERIFIED or DISCREPANCY_FOUND: a field-by-field comparison was run.
    html += cmpSummaryHtml(result.comparison_summary);
    if (comparisons.length) html += comparisonTableHtml(comparisons);
    else html += sourceDetailsHtml(source);
    html += commentsHtml(result);
    html += evidenceHtml(result);
    return html + `</div>`;
  }

  function renderResults() {
    recomputeCounters();
    const c = state.counters;

    setStatVal("#sumProcessed", c.processed);
    setStatVal("#sumSuccess", c.success, "ok");
    setStatVal("#sumDisc", c.disc, "err");
    setStatVal("#sumReview", c.review, "warn");
    setStatVal("#sumNotFound", c.notFound, "nf");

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
