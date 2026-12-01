/* ============================================================
   License Verification — POC (frontend only)
   Plain Vanilla JS. No build step, no dependencies.

   SCOPE: UI only. Input is a single .xlsx workbook; each record
   in the workbook carries its own official licensing website URL
   and search criteria. There is no backend, no Excel parsing and
   no live website verification in this layer. Every result shown
   is SIMULATED sample data generated in the clearly-marked
   `SCENARIOS` section so the approved populated/expanded UI states
   can be reviewed. Backend integration replaces the simulated run
   objects with real runs of the same shape (see SCENARIOS).
   ============================================================ */

(function () {
  "use strict";

  /* ---------- small helpers ---------- */
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }
  function pad3(n) { return String(n).padStart(3, "0"); }
  function nowClock(offsetSec = 0) {
    return new Date(Date.now() + offsetSec * 1000).toTimeString().slice(0, 8);
  }
  function stamp() {
    const d = new Date();
    const day = String(d.getDate()).padStart(2, "0");
    const mon = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"][d.getMonth()];
    return `${day} ${mon} ${d.getFullYear()}, ${d.toTimeString().slice(0, 8)}`;
  }
  function startedLabel() {
    const d = new Date();
    const day = String(d.getDate()).padStart(2, "0");
    const mon = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"][d.getMonth()];
    return `${day} ${mon} ${d.toTimeString().slice(0, 5)}`;
  }

  /* ---------- inline SVG icons ---------- */
  const ICON = {
    check: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" aria-hidden="true"><path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    cross: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" aria-hidden="true"><path d="M18 6L6 18M6 6l12 12" stroke-linecap="round"/></svg>',
    warn: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M12 8v5M12 16h.01" stroke-linecap="round"/><path d="M10.3 3.9L2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>',
    globe: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18" stroke-linecap="round"/><path d="M12 3a15 15 0 0 1 0 18" stroke-linecap="round"/><path d="M12 3a15 15 0 0 0 0 18" stroke-linecap="round"/></svg>',
    chev: '<svg class="chev" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M9 6l6 6-6 6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    extlink: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9M18 13v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    image: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="3" y="4" width="18" height="14" rx="2"/><path d="M3 15l5-4 4 3 4-4 5 5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    imageSm: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="3" y="4" width="18" height="14" rx="2"/><path d="M3 15l5-4 4 3 4-4 5 5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    excel: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" stroke-linejoin="round"/><path d="M14 3v6h6" stroke-linejoin="round"/></svg>'
  };

  /* ---------- application state ---------- */
  const state = {
    run: "idle",                // 'idle' | 'running' | 'stopping'
    fileLoaded: false,          // simulated .xlsx workbook attached
    invalidFile: false,
    runCounter: 0,
    scenarioIdx: 0,             // rotates the simulated sample run on each Start
    activeScenario: null,       // scenario chosen at Start (drives progress + result)
    excelDone: 0,
    runs: [],                   // completed run objects (this session only)
    counters: { processed: 0, success: 0, disc: 0, review: 0 }
  };
  let timers = [];
  function clearTimers() { timers.forEach((t) => { clearTimeout(t); clearInterval(t); }); timers = []; }
  function later(fn, ms) { const t = setTimeout(fn, ms); timers.push(t); return t; }

  /* ---------- DOM refs ---------- */
  const app = $("#app");
  const uploadBox = $("#uploadBox");
  const actions = $("#actions");
  const activityStatus = $("#activityStatus");
  const activityBody = $("#activityBody");
  const batchProgress = $("#batchProgress");

  /* ============================================================
     THEME (unchanged design-token theme system)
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
     VERIFICATION INPUT — single .xlsx workbook
     ============================================================ */
  function renderUpload() {
    const running = state.run === "running" || state.run === "stopping";
    let cls = "upload", inner = "";

    if (running) {
      const total = state.activeScenario ? state.activeScenario.recordCount : 0;
      const done = state.excelDone;
      const pct = total ? Math.round((done / total) * 100) : 0;
      inner = `
        <div class="file-row">
          <div class="file-ic busy">${ICON.excel}</div>
          <div class="file-txt">
            <div class="file-nm" title="sample_batch.xlsx">sample_batch.xlsx</div>
            <div class="file-meta2"><span class="runstat"><span class="pulse"></span>Verification in progress</span></div>
          </div>
        </div>
        <div class="prog" role="progressbar" aria-label="Verification progress">
          <div class="prog-top"><span>${done} of ${total} records processed</span><span class="pct">${pct}%</span></div>
          <div class="bar"><span style="width:${pct}%"></span></div>
          <div class="prog-rec">Processing record ${Math.min(done + 1, total)} of ${total}</div>
        </div>`;
    } else if (state.fileLoaded) {
      inner = `
        <div class="file-row">
          <div class="file-ic">${ICON.excel}</div>
          <div class="file-txt">
            <div class="file-nm" title="sample_batch.xlsx">sample_batch.xlsx</div>
            <div class="file-meta2"><span>18 KB (sample)</span><span class="ready">${ICON.check}Ready for verification</span></div>
          </div>
          <div class="file-act"><button type="button" class="linkbtn danger" id="removeFileBtn">Remove</button></div>
        </div>`;
    } else {
      cls += " drophint" + (state.invalidFile ? " invalid" : "");
      inner = `
        <span class="di" aria-hidden="true"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 16V4M8 8l4-4 4 4" stroke-linecap="round" stroke-linejoin="round"/><path d="M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" stroke-linecap="round"/></svg></span>
        <p class="dp">Drag and drop an Excel workbook, or <button type="button" class="browse" id="browseBtn">browse file</button></p>
        <p class="fmt">Supported format: .xlsx · one workbook at a time</p>
        ${state.invalidFile ? `<p class="val-msg">${ICON.warn}Unsupported or empty file. Upload a single .xlsx workbook.</p>` : ""}`;
    }

    uploadBox.className = cls;
    uploadBox.innerHTML = inner;

    const browse = $("#browseBtn"); if (browse) browse.addEventListener("click", simulatePickFile);
    const remove = $("#removeFileBtn"); if (remove) remove.addEventListener("click", removeFile);
  }

  // Simulated file picker — no real file is read. Attaches a sample workbook.
  function simulatePickFile() {
    if (state.run !== "idle") return;
    state.fileLoaded = true;
    state.invalidFile = false;
    renderUpload();
    renderActions();
  }
  function removeFile() {
    if (state.run !== "idle") return;      // workbook is locked while running
    state.fileLoaded = false;
    renderUpload();
    renderActions();
  }

  /* ============================================================
     ACTIONS (Start / Stop / Reset)
     ============================================================ */
  function renderActions() {
    let html = "";
    if (state.run === "idle") {
      html += `<button type="button" class="btn primary" id="startBtn" ${state.fileLoaded ? "" : "disabled"}>
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4-4" stroke-linecap="round"/></svg>
        Start Verification</button>`;
    } else if (state.run === "running") {
      html += `<button type="button" class="btn stop" id="stopBtn">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2"/></svg>
        Stop Verification</button>`;
    } else if (state.run === "stopping") {
      html += `<button type="button" class="btn stopping" disabled><span class="spin" aria-hidden="true"></span>Stopping…</button>`;
    }
    // Reset Form affects the current input only; unavailable while running.
    html += `<button type="button" class="btn ghost" id="resetBtn" ${state.run !== "idle" ? "disabled" : ""}>Reset Form</button>`;
    actions.innerHTML = html;

    const startBtn = $("#startBtn"); if (startBtn) startBtn.addEventListener("click", startVerification);
    const stopBtn = $("#stopBtn"); if (stopBtn) stopBtn.addEventListener("click", stopVerification);
    const resetBtn = $("#resetBtn"); if (resetBtn) resetBtn.addEventListener("click", resetForm);
  }

  /* ============================================================
     RUN LIFECYCLE (retained prototype behavior, Excel-only)
     ============================================================ */
  function startVerification() {
    if (state.run !== "idle" || !state.fileLoaded) return;
    clearTimers();
    // Choose the sample run for this verification (rotates through the approved
    // sample scenarios so each populated state remains reviewable).
    state.activeScenario = SCENARIOS[state.scenarioIdx % SCENARIOS.length]();
    state.scenarioIdx += 1;
    state.excelDone = 0;
    state.run = "running";
    renderUpload();
    renderActions();
    renderRunningActivity();

    const total = state.activeScenario.recordCount;
    const step = () => {
      state.excelDone += 1;
      renderUpload();
      renderRunningActivity();
      if (state.excelDone >= total) {
        later(finishRun, 700);
      } else {
        later(step, 850);
      }
    };
    later(step, 850);
  }

  function stopVerification() {
    if (state.run !== "running") return;
    clearTimers();
    state.run = "stopping";
    renderActions();
    renderUpload();
    later(() => {
      state.run = "idle";
      state.activeScenario = null;
      state.excelDone = 0;
      renderUpload();
      renderActions();
      renderStoppedActivity();
    }, 1100);
  }

  function finishRun() {
    clearTimers();
    const run = state.activeScenario;     // SIMULATED result (see SCENARIOS)
    state.runCounter += 1;
    run.id = "#" + pad3(state.runCounter);
    state.runs.unshift(run);              // newest first
    applyCounters(run);

    state.run = "idle";
    state.activeScenario = null;
    state.excelDone = 0;
    state.fileLoaded = false;             // workbook consumed by the run
    renderUpload();
    renderActions();
    renderCompletedActivity(run);
    renderResults();
  }

  function resetForm() {
    if (state.run !== "idle") return;
    clearTimers();
    state.fileLoaded = false;
    state.invalidFile = false;
    renderUpload();
    renderActions();
    renderIdleActivity();
  }

  /* ============================================================
     LIVE ACTIVITY (current run only — replaced each run)
     ============================================================ */
  function setStatus(text, cls, withSpin) {
    activityStatus.className = "status-pill" + (cls ? " " + cls : "");
    activityStatus.innerHTML = (withSpin ? '<span class="spin" aria-hidden="true"></span>' : '<span class="sdot"></span>') + esc(text);
  }

  function renderIdleActivity() {
    setStatus("Idle", "", false);
    batchProgress.innerHTML = "";
    activityBody.innerHTML = `
      <div class="empty">
        <div class="ic"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M12 7v5l3 2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="12" cy="12" r="9"/></svg></div>
        <p>No verification activity yet. Start a verification to view live progress.</p>
      </div>`;
  }

  function ev(cls, time, desc, sub, pend) {
    const icon = cls === "cur" ? '<span class="spin" aria-hidden="true"></span>'
      : cls === "ok" ? ICON.check
      : cls === "warn" ? ICON.warn
      : cls === "err" ? ICON.cross
      : '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><circle cx="12" cy="12" r="9"/></svg>';
    return `<div class="ev ${pend ? "pend" : ""}"><div class="ev-rail"><span class="ev-ic ${cls}">${icon}</span><span class="ev-line"></span></div><div class="ev-body"><div class="ev-top"><span class="ev-t">${esc(time)}</span><span class="ev-d">${esc(desc)}</span></div>${sub ? `<div class="ev-s">${esc(sub)}</div>` : ""}</div></div>`;
  }

  function renderRunningActivity() {
    setStatus("Running", "running", true);
    const sc = state.activeScenario;
    const total = sc.recordCount, done = state.excelDone;
    const first = sc.records0;  // first record descriptor for sample copy
    batchProgress.innerHTML = `
      <div class="batch">
        <div class="batch-top"><span>Processing record ${Math.min(done + 1, total)} of ${total}</span><span class="rec">${esc(first.lic)} · ${esc(first.name)}</span></div>
        <div class="bar"><span style="width:${total ? Math.round((done / total) * 100) : 0}%"></span></div>
      </div>`;
    let rows = "";
    rows += ev("ok", nowClock(-30), "Verification run started", `${total} record${total === 1 ? "" : "s"} queued from workbook`);
    rows += ev("ok", nowClock(-27), "Connecting to cloud browser");
    rows += ev("ok", nowClock(-24), `Opened website for record 1 · ${first.lic}`, `${first.board} · ${first.host}`);
    if (done < total) {
      rows += ev("cur", nowClock(), "Verifying record", `Record ${done + 1} of ${total} · ${first.lic}`);
      rows += ev("", "—", "Verification completed", `Records ${Math.min(done + 2, total)}–${total} pending`, true);
    } else {
      rows += ev("ok", nowClock(), "Verification completed", `${total} of ${total} records processed · ${sc.websites.length} website${sc.websites.length === 1 ? "" : "s"}`);
    }
    activityBody.innerHTML = `<div class="timeline" role="log" tabindex="0" aria-label="Current run activity">${rows}</div>`;
  }

  function renderStoppedActivity() {
    setStatus("Stopped", "stopped", false);
    batchProgress.innerHTML = "";
    activityBody.innerHTML = `
      <div class="timeline" role="log" tabindex="0" aria-label="Current run activity">
        ${ev("ok", nowClock(-4), "Verification run started")}
        ${ev("ok", nowClock(-2), "Connecting to cloud browser")}
        ${ev("err", nowClock(), "Verification stopped by user", "The run was cancelled before completion. No result was recorded.")}
      </div>`;
  }

  function renderCompletedActivity(run) {
    setStatus("Completed", "done", false);
    batchProgress.innerHTML = "";
    let rows = "";
    rows += ev("ok", nowClock(-60), "Verification run started", `${run.recordCount} record${run.recordCount === 1 ? "" : "s"} queued from workbook`);
    rows += ev("ok", nowClock(-57), "Connecting to cloud browser");
    (run.activityEvents || []).forEach((e, i) => { rows += ev(e.cls, nowClock(-45 + i * 7), e.desc, e.sub); });
    rows += ev("ok", nowClock(), "Verification completed", `${run.recordCount} of ${run.recordCount} records processed · ${run.websites.length} website${run.websites.length === 1 ? "" : "s"}`);
    activityBody.innerHTML = `<div class="timeline" role="log" tabindex="0" aria-label="Current verification activity">${rows}</div>`;
  }

  /* ============================================================
     RESULTS (single run list; records of all kinds within a run)
     ============================================================ */
  function applyCounters(run) {
    run.records.forEach((o) => {
      state.counters.processed += 1;
      if (o === "success") state.counters.success += 1;
      else if (o === "discrepancy") state.counters.disc += 1;
      else if (o === "review") state.counters.review += 1;
    });
  }

  function renderResults() {
    const c = state.counters;
    setStatVal("#sumProcessed", c.processed);
    setStatVal("#sumSuccess", c.success, "ok");
    setStatVal("#sumDisc", c.disc, "err");
    setStatVal("#sumReview", c.review, "warn");

    $("#resSub").textContent = `Current session · ${state.runs.length} verification run${state.runs.length === 1 ? "" : "s"}`;

    const hasRuns = state.runs.length > 0;
    $("#emptyRes").hidden = hasRuns;
    $("#clearBtn").disabled = !hasRuns;

    const runsEl = $("#runs");
    runsEl.innerHTML = state.runs.map((r, i) => runAccordion(r, i === 0)).join("");
    runsEl.hidden = !hasRuns;

    wireAccordions();
  }

  function setStatVal(sel, n, cls) {
    const el = $(sel);
    el.textContent = n;
    el.className = "stat-v" + (n > 0 ? " has" + (cls ? " " + cls : "") : "");
  }

  // Source metadata: distinct websites across the run's records.
  // Multiple distinct hosts → "Multiple websites"; exactly one → the hostname.
  function sourceCell(websites) {
    if (!websites || websites.length === 0) return `<span class="src">${ICON.globe}<span class="mono">—</span></span>`;
    if (websites.length > 1) return `<span class="src">${ICON.globe}Multiple websites</span>`;
    return `<span class="src">${ICON.globe}<span class="mono">${esc(websites[0])}</span></span>`;
  }

  function runAccordion(run, expanded) {
    return `
      <div class="run">
        <button type="button" class="run-head" aria-expanded="${expanded ? "true" : "false"}">
          ${ICON.chev}
          <span class="run-id">${esc(run.id)}</span>
          <span class="run-info">
            <span><span class="k">Excel</span> ${esc(run.file)}</span>
            ${sourceCell(run.websites)}
            <span><span class="k">Started</span> ${esc(run.started)}</span>
          </span>
          <span class="run-meta">${run.metaTags}</span>
        </button>
        <div class="run-body" ${expanded ? "" : "hidden"}>${run.body}</div>
      </div>`;
  }

  function wireAccordions() {
    $$(".run-head").forEach((head) => {
      head.addEventListener("click", () => {
        const body = head.nextElementSibling;
        const open = head.getAttribute("aria-expanded") === "true";
        head.setAttribute("aria-expanded", !open);
        if (body) body.hidden = open;
      });
    });
    // "View Details" toggles inline detail rows
    $$("[data-toggle-detail]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const row = document.getElementById(btn.getAttribute("data-toggle-detail"));
        if (!row) return;
        const open = !row.hasAttribute("hidden");
        if (open) { row.setAttribute("hidden", ""); btn.setAttribute("aria-expanded", "false"); }
        else { row.removeAttribute("hidden"); btn.setAttribute("aria-expanded", "true"); }
      });
    });
    // screenshot modal
    $$("[data-screenshot]").forEach((btn) => btn.addEventListener("click", () => openModal(btn.getAttribute("data-screenshot"))));
  }

  $("#clearBtn").addEventListener("click", () => {
    if (!state.runs.length) return;
    state.runs = [];
    state.runCounter = 0;
    state.counters = { processed: 0, success: 0, disc: 0, review: 0 };
    renderResults();
    renderIdleActivity();
  });

  /* ============================================================
     MODAL
     ============================================================ */
  function openModal(footer) {
    $("#modalFoot").textContent = footer || "";
    $("#modal").hidden = false;
    document.addEventListener("keydown", escClose);
  }
  function closeModal() { $("#modal").hidden = true; document.removeEventListener("keydown", escClose); }
  function escClose(e) { if (e.key === "Escape") closeModal(); }
  $("#modalClose").addEventListener("click", closeModal);
  $("#modal").addEventListener("click", (e) => { if (e.target === $("#modal")) closeModal(); });

  /* ============================================================
     ================  SIMULATED SAMPLE RUNS  ===================
     Each builder returns one run object representing a processed
     .xlsx workbook. Shape (what a real backend run must provide):
       { file, websites:[host,...], recordCount, records:[outcome],
         records0:{name,lic,board,host}, started, metaTags(html),
         body(html), activityEvents:[{cls,desc,sub}] }
     outcome ∈ 'success' | 'discrepancy' | 'review'
     `websites` is the DISTINCT set of per-record source hosts — the
     run header derives "Multiple websites" vs a single hostname from
     it, never from the row count. The rotation keeps every approved
     populated state reviewable without live verification.
     ============================================================ */
  const NCBON = "licensing.ncbon.portal.example";
  const TXBON = "bon.texas.portal.example";
  const STATE_PORTAL = "bon.state-portal.example";

  function tag(cls, text) { return `<span class="tag ${cls}">${esc(text)}</span>`; }
  const matchCell = () => `<td class="res res-match"><span class="cell-ic">${ICON.check}Match</span></td>`;

  // shared Source Evidence block
  function evidence(host, path, board) {
    const url = host + (path || "");
    const foot = url + " · captured " + stamp();
    return `
      <div class="evid">
        <div class="evid-h">Source evidence</div>
        <div class="evid-g">
          ${board ? `<div class="evid-i"><span class="k">Official source</span><span class="v">${esc(board)}</span></div>` : ""}
          <div class="evid-i"><span class="k">Official Licensing Website</span><span class="v">${esc(url)}</span></div>
          <div class="evid-i"><span class="k">Verification Timestamp</span><span class="v">${esc(stamp())}</span></div>
        </div>
        <div class="evid-act">
          <button type="button" class="btn ghost">${ICON.extlink}Open Official Website</button>
          <button type="button" class="btn ghost" data-screenshot="${esc(foot)}">${ICON.image}View Captured Screenshot</button>
        </div>
        <p class="evid-note">${ICON.imageSm}Screenshot captured automatically during verification.</p>
      </div>`;
  }

  /* ---- Scenario 1: mixed workbook → one run, multiple websites ----
     Contains comparison rows (claimed info) and lookup-only rows,
     shown together in one table (no result-type tabs). */
  function scenarioMixedBatch() {
    const jane = "det-" + Math.random().toString(36).slice(2, 8);
    const daniel = "det-" + Math.random().toString(36).slice(2, 8);
    const body = `
      <p class="hint" style="margin:10px 0">This workbook mixes rows with claimed information (field comparison) and rows with search criteria only (official-source lookup). All records are shown together below.</p>
      <div class="tbl scroll">
        <table>
          <thead><tr><th>Full Name</th><th>License Number</th><th>License Type</th><th>License Status</th><th>Verification Outcome</th><th></th></tr></thead>
          <tbody>
            <tr><td class="name">Jane Smith</td><td class="num">RN123456</td><td>Registered Nurse</td><td>${tag("ok","Active")}</td><td>${tag("err","Discrepancy Found")}</td><td><button type="button" class="linkbtn" aria-expanded="false" data-toggle-detail="${jane}">View Details</button></td></tr>
            <tr id="${jane}" hidden><td colspan="6" class="detail-cell">${janeDetail()}</td></tr>
            <tr><td class="name">Robert Chen</td><td class="num">RN889201</td><td>Registered Nurse</td><td>${tag("ok","Active")}</td><td>${tag("ok","Verified")}</td><td><span class="mini">No discrepancies</span></td></tr>
            <tr><td class="name">Maria Alvarez</td><td class="num">RN447120</td><td>Registered Nurse</td><td>${tag("ok","Active")}</td><td>${tag("ok","Verified")}</td><td><span class="mini">No discrepancies</span></td></tr>
            <tr><td class="name">Daniel Whitfield</td><td class="num">RN559876</td><td>Registered Nurse</td><td>${tag("ok","Active")}</td><td>${tag("ok","Record Found")}</td><td><button type="button" class="linkbtn" aria-expanded="false" data-toggle-detail="${daniel}">View Details</button></td></tr>
            <tr id="${daniel}" hidden><td colspan="6" class="detail-cell">${danielDetail()}</td></tr>
            <tr><td class="name">Susan Park</td><td class="num">RN771004</td><td>Registered Nurse</td><td>${tag("ok","Active")}</td><td>${tag("ok","Verified")}</td><td><span class="mini">No discrepancies</span></td></tr>
          </tbody>
        </table>
      </div>`;
    return {
      file: "nc_rn_batch_2026-12.xlsx",
      websites: [NCBON, TXBON, STATE_PORTAL],
      recordCount: 5,
      records: ["discrepancy", "success", "success", "success", "success"],
      records0: { name: "Jane Smith", lic: "RN123456", board: "NC Board of Nursing", host: NCBON },
      started: startedLabel(),
      metaTags: `<span class="mini">5 records</span>${tag("warn","1 discrepancy")}${tag("ok","Completed")}`,
      body,
      activityEvents: [
        { cls: "ok", desc: "Opened website for record 1 · RN123456", sub: `NC Board of Nursing · ${NCBON}` },
        { cls: "ok", desc: "Matching license record found", sub: "Record 1 of 5 · RN123456" },
        { cls: "ok", desc: "Comparing submitted fields" },
        { cls: "warn", desc: "Discrepancy identified", sub: "Expiration date differs for RN123456" },
        { cls: "ok", desc: "Source evidence captured" }
      ]
    };
  }

  function janeDetail() {
    return `
      <div class="detail">
        <div class="idrow">
          <div>
            <div class="nm">Jane Smith</div>
            <div class="meta"><span>License RN123456</span><span>NC Board of Nursing</span><span>Registered Nurse</span></div>
          </div>
          ${tag("err","Discrepancy Found")}
        </div>
        <div class="cmpsum">
          <span class="c ok">${ICON.check}7 Matched</span>
          <span class="c mis">${ICON.cross}1 Mismatch</span>
          <span class="c np">2 Not Provided</span>
          <span class="c np">1 Not on Source</span>
        </div>
        <div class="sechead">Field-by-field comparison</div>
        <div class="tbl scroll cmp">
          <table>
            <thead><tr><th>Field</th><th>Claimed Information</th><th>Official Source</th><th>Result</th></tr></thead>
            <tbody>
              <tr><td>Full Name</td><td>Jane Smith</td><td>Jane Smith</td>${matchCell()}</tr>
              <tr><td>Date of Birth</td><td>—</td><td>—</td><td class="res res-np">Not on Source</td></tr>
              <tr><td>License Type</td><td>Registered Nurse</td><td>Registered Nurse</td>${matchCell()}</tr>
              <tr><td>Governing Agency</td><td>NC Board of Nursing</td><td>NC Board of Nursing</td>${matchCell()}</tr>
              <tr><td>License Number</td><td class="num">RN123456</td><td class="num">RN123456</td>${matchCell()}</tr>
              <tr><td>Issuing State</td><td>NC</td><td>NC</td>${matchCell()}</tr>
              <tr class="mismatch"><td>Expiration Date</td><td class="num">06/30/2027</td><td class="num">06/30/2028</td><td class="res res-mis"><span class="cell-ic">${ICON.cross}Mismatch</span></td></tr>
              <tr><td>License Status</td><td>Active</td><td>Active</td>${matchCell()}</tr>
              <tr><td>Original Issuing Date</td><td>—</td><td class="num">07/01/2020</td><td class="res res-np">Not Provided</td></tr>
              <tr><td>Disciplinary Actions</td><td>No</td><td>No</td>${matchCell()}</tr>
              <tr><td>Multistate Privilege</td><td>—</td><td>Yes</td><td class="res res-np">Not Provided</td></tr>
            </tbody>
          </table>
        </div>
        <div class="comments warn">
          <span class="lab">Comments &amp; discrepancies</span>
          Expiration date discrepancy identified. The submitted expiration date is <b>06/30/2027</b>, while the official source reports <b>06/30/2028</b>. All other comparable fields matched.
        </div>
        ${evidence(NCBON, "/verify/RN123456", "NC Board of Nursing")}
      </div>`;
  }

  function danielDetail() {
    return `
      <div class="detail">
        <div class="idrow">
          <div>
            <div class="nm">Daniel Whitfield</div>
            <div class="meta"><span>License RN559876</span><span>Registered Nurse</span><span>Issuing State NC</span></div>
          </div>
          ${tag("ok","Record Found")}
        </div>
        <p class="hint" style="margin:12px 0 2px">This row contained only a license number, so no field comparison was performed. The official source record is shown below.</p>
        <div class="sechead">Official source details</div>
        <div class="tbl scroll">
          <table>
            <thead><tr><th>Field</th><th>Official Source Value</th></tr></thead>
            <tbody>
              <tr><td>Full Name</td><td>Daniel Whitfield</td></tr>
              <tr><td>Date of Birth</td><td class="res-np">Not Available</td></tr>
              <tr><td>License Type</td><td>Registered Nurse</td></tr>
              <tr><td>Governing Agency</td><td>NC Board of Nursing</td></tr>
              <tr><td>License Number</td><td class="num">RN559876</td></tr>
              <tr><td>Issuing State</td><td>NC</td></tr>
              <tr><td>Expiration Date</td><td class="num">10/31/2027</td></tr>
              <tr><td>License Status</td><td>${tag("ok","Active")}</td></tr>
              <tr><td>Original Issuing Date</td><td class="num">08/15/2016</td></tr>
              <tr><td>Disciplinary Actions</td><td>None reported</td></tr>
              <tr><td>Multistate Privilege</td><td>Yes</td></tr>
            </tbody>
          </table>
        </div>
        <div class="comments ok">
          <span class="lab">Comments</span>
          License record found on the official source. No additional claimed information was supplied for field comparison.
        </div>
        ${evidence(NCBON, "/verify/RN559876")}
      </div>`;
  }

  /* ---- Scenario 2: name row → multiple candidate matches (needs review) ---- */
  function scenarioMultiple() {
    const body = `
      <div class="callout warn">
        <span class="ic">${ICON.warn.replace('width="12" height="12"','width="18" height="18"')}</span>
        <div><span class="lab">Further identification required</span>A workbook row (name: Jennifer Lee) returned 3 candidate records. Identity has not been conclusively established — review the candidates below and confirm the correct record. The first match is not presented as the confirmed individual.</div>
      </div>
      <div class="tbl scroll">
        <table>
          <thead><tr><th>Full Name</th><th>License Number</th><th>License Type</th><th>Issuing State</th><th>Expiration</th><th>Status</th></tr></thead>
          <tbody>
            <tr><td class="name">Jennifer A. Lee</td><td class="num">RN300218</td><td>Registered Nurse</td><td>NC</td><td class="num">04/30/2028</td><td>${tag("ok","Active")}</td></tr>
            <tr><td class="name">Jennifer M. Lee</td><td class="num">RN415677</td><td>Registered Nurse</td><td>NC</td><td class="num">09/30/2025</td><td>${tag("neutral","Expired")}</td></tr>
            <tr><td class="name">Jennifer Lee</td><td class="num">LPN118904</td><td>Licensed Practical Nurse</td><td>NC</td><td class="num">01/31/2027</td><td>${tag("ok","Active")}</td></tr>
          </tbody>
        </table>
      </div>`;
    return {
      file: "name_match_batch.xlsx",
      websites: [NCBON],
      recordCount: 1,
      records: ["review"],
      records0: { name: "Jennifer Lee", lic: "name search", board: "NC Board of Nursing", host: NCBON },
      started: startedLabel(),
      metaTags: `<span class="mini">3 matches</span>${tag("warn","Multiple Matches")}`,
      body,
      activityEvents: [
        { cls: "warn", desc: "Multiple matching records found", sub: "3 candidates — identity not conclusively established" },
        { cls: "ok", desc: "Source evidence captured" }
      ]
    };
  }

  /* ---- Scenario 3: access challenge / CAPTCHA → needs review (not invalid) ---- */
  function scenarioNeedsReview() {
    const body = `
      <div class="callout warn">
        <span class="ic"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="4" y="10" width="16" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3" stroke-linecap="round"/></svg></span>
        <div><span class="lab">Verification Incomplete — access restricted</span>The licensing website presented a CAPTCHA / access challenge that prevented automated completion. No license determination could be made. This record is classified as <b style="color:var(--warning)">Needs Review</b>, not as invalid, and is recommended for manual verification.</div>
      </div>
      <div class="kv">
        <div class="i"><span class="k">Outcome</span><span class="v">Verification Incomplete</span></div>
        <div class="i"><span class="k">License status</span><span class="v">Unknown</span></div>
        <div class="i"><span class="k">Last step reached</span><span class="v">Search form located</span></div>
        <div class="i"><span class="k">Record</span><span class="v">RN662130</span></div>
        <div class="i"><span class="k">Attempted</span><span class="v">${esc(stamp())}</span></div>
      </div>
      <div class="run-acts"><button type="button" class="btn ghost">Retry verification</button><button type="button" class="btn ghost">Flag for manual review</button></div>`;
    return {
      file: "captcha_batch.xlsx",
      websites: [STATE_PORTAL],
      recordCount: 1,
      records: ["review"],
      records0: { name: "Record RN662130", lic: "RN662130", board: "State Board of Nursing", host: STATE_PORTAL },
      started: startedLabel(),
      metaTags: tag("warn", "Needs Review"),
      body,
      activityEvents: [{ cls: "warn", desc: "Access challenge encountered", sub: "CAPTCHA / access challenge blocked automation" }]
    };
  }

  /* ---- Scenario 4: technical failure — website unavailable (not invalid) ---- */
  function scenarioTechFailure() {
    const body = `
      <div class="callout err">
        <span class="ic"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
        <div><span class="lab">Technical failure — website unavailable</span>The official licensing website did not respond within the allowed time (connection timed out). License validity <b>could not be determined</b>. A failure to reach the source does not indicate that the license is invalid.</div>
      </div>
      <div class="kv">
        <div class="i"><span class="k">Outcome</span><span class="v">Verification Incomplete</span></div>
        <div class="i"><span class="k">Error</span><span class="v">Source timeout after 60s</span></div>
        <div class="i"><span class="k">License status</span><span class="v">Unknown</span></div>
        <div class="i"><span class="k">Record</span><span class="v">RN774510</span></div>
        <div class="i"><span class="k">Attempted</span><span class="v">${esc(stamp())}</span></div>
      </div>
      <div class="run-acts"><button type="button" class="btn ghost">Retry verification</button></div>`;
    return {
      file: "timeout_batch.xlsx",
      websites: [STATE_PORTAL],
      recordCount: 1,
      records: ["review"],
      records0: { name: "Record RN774510", lic: "RN774510", board: "State Board of Nursing", host: STATE_PORTAL },
      started: startedLabel(),
      metaTags: tag("err", "Failed"),
      body,
      activityEvents: [{ cls: "err", desc: "Source did not respond", sub: "Connection timed out after 60s" }]
    };
  }

  /* ---- Scenario 5: record not found ---- */
  function scenarioNotFound() {
    const body = `
      <div class="callout muted">
        <span class="ic"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4-4M8 11h6" stroke-linecap="round"/></svg></span>
        <div><span class="lab">No matching record returned</span>No license record matched the submitted information on the official source. Confirm the license number and licensing website, then try again.</div>
      </div>
      <div class="kv">
        <div class="i"><span class="k">Submitted license number</span><span class="v">RN000999</span></div>
        <div class="i"><span class="k">Searched source</span><span class="v">${esc(NCBON)}</span></div>
        <div class="i"><span class="k">Attempted</span><span class="v">${esc(stamp())}</span></div>
      </div>`;
    return {
      file: "notfound_batch.xlsx",
      websites: [NCBON],
      recordCount: 1,
      records: ["review"],
      records0: { name: "Record RN000999", lic: "RN000999", board: "NC Board of Nursing", host: NCBON },
      started: startedLabel(),
      metaTags: tag("neutral", "Not Found"),
      body,
      activityEvents: [{ cls: "warn", desc: "No matching record found", sub: "RN000999" }]
    };
  }

  const SCENARIOS = [scenarioMixedBatch, scenarioMultiple, scenarioNeedsReview, scenarioTechFailure, scenarioNotFound];

  /* ============================================================
     BOOT (clean, genuine empty state)
     ============================================================ */
  renderUpload();
  renderActions();
  renderIdleActivity();
  renderResults();
})();
