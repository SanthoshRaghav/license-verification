/* ============================================================
   License Verification — POC (frontend only)
   Plain Vanilla JS. No build step, no dependencies.

   SCOPE: This file drives the UI only. Every verification
   result produced here is SIMULATED sample data generated in
   the clearly-marked `simulate()` section below. There is no
   backend, no Excel parsing and no live website verification.
   Backend integration replaces `simulate()` with real calls
   that return the same run-object shape documented there.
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
    const d = new Date(Date.now() + offsetSec * 1000);
    return d.toTimeString().slice(0, 8);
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
  function hostOf(url) {
    try {
      const u = new URL(/^https?:\/\//i.test(url) ? url : "https://" + url);
      return u.hostname.replace(/^www\./, "");
    } catch (_) {
      return (url || "").replace(/^https?:\/\//i, "").replace(/^www\./, "").split("/")[0] || "licensing-website.example";
    }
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
    imageSm: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="3" y="4" width="18" height="14" rx="2"/><path d="M3 15l5-4 4 3 4-4 5 5" stroke-linecap="round" stroke-linejoin="round"/></svg>'
  };

  /* ---------- application state ---------- */
  const state = {
    method: "license",          // 'license' | 'name' | 'excel'
    run: "idle",                // 'idle' | 'running' | 'stopping'
    tab: "lookup",              // 'lookup' | 'compare'
    fileLoaded: false,          // simulated Excel workbook attached
    invalidFile: false,
    runCounter: 0,
    runs: [],                   // completed run objects (this session only)
    counters: { processed: 0, success: 0, disc: 0, review: 0 }
  };
  let timers = [];
  function clearTimers() { timers.forEach((t) => { clearTimeout(t); clearInterval(t); }); timers = []; }
  function later(fn, ms) { const t = setTimeout(fn, ms); timers.push(t); return t; }

  /* ---------- DOM refs ---------- */
  const app = $("#app");
  const urlInput = $("#url");
  const urlHint = $("#urlHint");
  const methodFields = $("#methodFields");
  const actions = $("#actions");
  const activityStatus = $("#activityStatus");
  const activityBody = $("#activityBody");
  const batchProgress = $("#batchProgress");

  /* ============================================================
     THEME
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
     METHOD SWITCHER
     ============================================================ */
  $$(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (state.run !== "idle") return;
      state.method = btn.dataset.method;
      $$(".seg-btn").forEach((b) => b.setAttribute("aria-pressed", b === btn));
      renderMethodFields();
      renderActions();
    });
  });

  function renderMethodFields() {
    const locked = state.run !== "idle";
    const running = state.run === "running" || state.run === "stopping";
    let html = "";

    if (state.method === "license") {
      if (running) {
        html = `
          <div class="field">
            <label class="f">License Number <span class="req">*</span></label>
            <div class="readrun">
              <div class="file-ic busy"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 15h4M15 15h2M7 9h10" stroke-linecap="round"/></svg></div>
              <div class="file-txt">
                <div class="rr-val mono">${esc($("#lic") ? $("#lic").value : state._lic || "")}</div>
                <div class="file-meta2"><span class="runstat"><span class="pulse"></span>Verification in progress</span></div>
              </div>
            </div>
            <div class="ibar" role="progressbar" aria-label="Verification in progress"><span></span></div>
          </div>`;
      } else {
        html = `
          <div class="field">
            <label class="f" for="lic">License Number <span class="req">*</span></label>
            <input class="input-c" id="lic" type="text" placeholder="e.g. RN123456" value="${esc(state._lic || "")}" />
            <p class="hint">Retrieve the official license record using its license number. May contain letters, prefixes and leading zeros.</p>
          </div>`;
      }
    } else if (state.method === "name") {
      if (running) {
        html = `
          <div class="field">
            <label class="f">Full Name <span class="req">*</span></label>
            <div class="readrun">
              <div class="file-ic busy"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 20c0-4 4-6 8-6s8 2 8 6" stroke-linecap="round"/></svg></div>
              <div class="file-txt">
                <div class="rr-val">${esc((state._fn || "") + " " + (state._ln || "")).trim()}</div>
                <div class="file-meta2"><span class="runstat"><span class="pulse"></span>Verification in progress</span></div>
              </div>
            </div>
            <div class="ibar" role="progressbar" aria-label="Verification in progress"><span></span></div>
          </div>`;
      } else {
        html = `
          <div class="field">
            <div class="two">
              <div>
                <label class="f" for="fn">First Name <span class="req">*</span></label>
                <input class="input-c" id="fn" type="text" placeholder="e.g. Jennifer" value="${esc(state._fn || "")}" />
              </div>
              <div>
                <label class="f" for="ln">Last Name <span class="req">*</span></label>
                <input class="input-c" id="ln" type="text" placeholder="e.g. Lee" value="${esc(state._ln || "")}" />
              </div>
            </div>
            <p class="hint">Find matching license records by name. A name search may return multiple records.</p>
          </div>`;
      }
    } else if (state.method === "excel") {
      const inner = excelInner();
      html = `
        <div class="field">
          <label class="f">Excel workbook <span class="req">*</span></label>
          <div class="upload ${excelCls()}">${inner}</div>
          <p class="hint">Search records and compare any supplied information against the official source.</p>
        </div>`;
    }

    methodFields.innerHTML = html;

    // wire inputs → state (so values survive re-render)
    const lic = $("#lic"); if (lic) lic.addEventListener("input", (e) => { state._lic = e.target.value; refreshStartEnabled(); });
    const fn = $("#fn"); if (fn) fn.addEventListener("input", (e) => { state._fn = e.target.value; refreshStartEnabled(); });
    const ln = $("#ln"); if (ln) ln.addEventListener("input", (e) => { state._ln = e.target.value; refreshStartEnabled(); });
    const browse = $("#browseBtn"); if (browse) browse.addEventListener("click", simulatePickFile);
  }

  function excelCls() {
    if (state.run === "running" || state.run === "stopping") return "";
    if (state.fileLoaded) return "";
    return "drophint" + (state.invalidFile ? " invalid" : "");
  }

  function excelInner() {
    const running = state.run === "running" || state.run === "stopping";
    if (running) {
      const done = state._excelDone || 0, total = state._excelTotal || 5;
      const pct = total ? Math.round((done / total) * 100) : 0;
      return `
        <div class="file-row">
          <div class="file-ic busy"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" stroke-linejoin="round"/><path d="M14 3v6h6" stroke-linejoin="round"/></svg></div>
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
    }
    if (state.fileLoaded) {
      return `
        <div class="file-row">
          <div class="file-ic"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" stroke-linejoin="round"/><path d="M14 3v6h6" stroke-linejoin="round"/></svg></div>
          <div class="file-txt">
            <div class="file-nm" title="sample_batch.xlsx">sample_batch.xlsx</div>
            <div class="file-meta2"><span>18 KB (sample)</span><span class="ready">${ICON.check}Ready for verification</span></div>
          </div>
          <div class="file-act"><button type="button" class="linkbtn danger" id="removeFileBtn">Remove</button></div>
        </div>`;
    }
    return `
      <span class="di" aria-hidden="true"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 16V4M8 8l4-4 4 4" stroke-linecap="round" stroke-linejoin="round"/><path d="M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" stroke-linecap="round"/></svg></span>
      <p class="dp">Drag and drop an Excel workbook, or <button type="button" class="browse" id="browseBtn">browse file</button></p>
      <p class="fmt">Supported format: .xlsx · one workbook at a time</p>
      ${state.invalidFile ? `<p class="val-msg">${ICON.warn}Unsupported or empty file. Upload a single .xlsx workbook.</p>` : ""}`;
  }

  // Simulated file picker — no real file is read. Attaches a sample workbook.
  function simulatePickFile() {
    if (state.run !== "idle") return;
    state.fileLoaded = true;
    state.invalidFile = false;
    renderMethodFields();
    renderActions();
  }

  /* ============================================================
     ACTIONS (Start / Stop / Reset)
     ============================================================ */
  function renderActions() {
    let html = "";
    if (state.run === "idle") {
      html += `<button type="button" class="btn primary" id="startBtn">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4-4" stroke-linecap="round"/></svg>
        Start Verification</button>`;
    } else if (state.run === "running") {
      html += `<button type="button" class="btn stop" id="stopBtn">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2"/></svg>
        Stop Verification</button>`;
    } else if (state.run === "stopping") {
      html += `<button type="button" class="btn stopping" disabled><span class="spin" aria-hidden="true"></span>Stopping…</button>`;
    }
    html += `<button type="button" class="btn ghost" id="resetBtn" ${state.run !== "idle" ? "disabled" : ""}>Reset Form</button>`;
    actions.innerHTML = html;

    const startBtn = $("#startBtn");
    if (startBtn) { startBtn.addEventListener("click", startVerification); refreshStartEnabled(); }
    const stopBtn = $("#stopBtn"); if (stopBtn) stopBtn.addEventListener("click", stopVerification);
    const resetBtn = $("#resetBtn"); if (resetBtn) resetBtn.addEventListener("click", resetForm);
    const removeBtn = $("#removeFileBtn"); if (removeBtn) removeBtn.addEventListener("click", () => { state.fileLoaded = false; renderMethodFields(); renderActions(); });
  }

  function formReady() {
    if (!urlInput.value.trim()) return false;
    if (state.method === "license") return !!(state._lic && state._lic.trim());
    if (state.method === "name") return !!((state._fn && state._fn.trim()) && (state._ln && state._ln.trim()));
    if (state.method === "excel") return state.fileLoaded;
    return false;
  }
  function refreshStartEnabled() {
    const btn = $("#startBtn");
    if (btn) btn.disabled = !formReady();
  }

  function lockInputs(locked) {
    urlInput.disabled = locked;
    $$(".seg-btn").forEach((b) => (b.disabled = locked));
  }

  /* ============================================================
     RUN LIFECYCLE
     ============================================================ */
  function startVerification() {
    if (state.run !== "idle") return;
    // validate
    if (!urlInput.value.trim()) {
      urlInput.classList.add("invalid");
      urlHint.classList.add("err");
      urlHint.textContent = "A verification website URL is required.";
      urlInput.focus();
      return;
    }
    urlInput.classList.remove("invalid");
    urlHint.classList.remove("err");
    urlHint.textContent = "Enter the official licensing website to verify against.";
    if (!formReady()) return;

    clearTimers();
    state.run = "running";
    lockInputs(true);
    renderMethodFields();
    renderActions();

    if (state.method === "excel") {
      state._excelTotal = 5; state._excelDone = 0;
      renderRunningActivity();
      // advance record-by-record
      const step = () => {
        state._excelDone += 1;
        renderMethodFields();     // progress bar in input panel
        renderRunningActivity();  // batch + timeline
        if (state._excelDone >= state._excelTotal) {
          later(finishRun, 700);
        } else {
          later(step, 850);
        }
      };
      later(step, 850);
    } else {
      renderRunningActivity();
      later(finishRun, 2600);
    }
  }

  function stopVerification() {
    if (state.run !== "running") return;
    clearTimers();
    state.run = "stopping";
    renderActions();
    renderMethodFields();
    later(() => {
      state.run = "idle";
      lockInputs(false);
      renderMethodFields();
      renderActions();
      renderStoppedActivity();
    }, 1100);
  }

  function finishRun() {
    clearTimers();
    const run = simulate();            // <-- SIMULATED result (see below)
    state.runCounter += 1;
    run.id = "#" + pad3(state.runCounter);
    state.runs.unshift(run);           // newest first
    applyCounters(run);

    state.run = "idle";
    lockInputs(false);
    // Excel file is consumed by the run, matching the design (form clears the workbook).
    if (state.method === "excel") state.fileLoaded = false;
    renderMethodFields();
    renderActions();
    renderCompletedActivity(run);
    renderResults();
  }

  function resetForm() {
    if (state.run !== "idle") return;
    clearTimers();
    state._lic = ""; state._fn = ""; state._ln = "";
    state.fileLoaded = false; state.invalidFile = false;
    urlInput.value = "";
    urlInput.classList.remove("invalid");
    urlHint.classList.remove("err");
    urlHint.textContent = "Enter the official licensing website to verify against.";
    renderMethodFields();
    renderActions();
    renderIdleActivity();
  }

  /* ============================================================
     ACTIVITY PANEL  (current run only — replaced each run)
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
    const host = hostOf(urlInput.value);
    if (state.method === "excel") {
      const total = state._excelTotal, done = state._excelDone;
      const rec = SAMPLE.batchRecords[Math.min(done, total - 1)];
      batchProgress.innerHTML = `
        <div class="batch">
          <div class="batch-top"><span>Processing record ${Math.min(done + 1, total)} of ${total}</span><span class="rec">${esc(rec.lic)} · ${esc(rec.name)}</span></div>
          <div class="bar"><span style="width:${Math.round((done / total) * 100)}%"></span></div>
        </div>`;
      let rows = "";
      rows += ev("ok", nowClock(-90), "Verification run started", `${total} records queued from workbook`);
      rows += ev("ok", nowClock(-87), "Connecting to cloud browser");
      rows += ev("ok", nowClock(-85), "Official licensing website opened", host);
      for (let i = 0; i < done; i++) {
        const r = SAMPLE.batchRecords[i];
        rows += ev("ok", nowClock(-70 + i * 8), `Record ${i + 1} verified — ${r.name}`, r.note);
      }
      if (done < total) {
        const r = SAMPLE.batchRecords[done];
        rows += ev("cur", nowClock(), "Comparing submitted fields", `Record ${done + 1} of ${total} · ${r.lic}`);
        rows += ev("", "—", "Verification completed", `Records ${done + 2}–${total} pending`, true);
      } else {
        rows += ev("ok", nowClock(), "Verification completed", `${total} of ${total} records processed`);
      }
      activityBody.innerHTML = `<div class="timeline" role="log" tabindex="0" aria-label="Current run activity">${rows}</div>`;
    } else {
      batchProgress.innerHTML = "";
      const subject = state.method === "license" ? state._lic : ((state._fn || "") + " " + (state._ln || "")).trim();
      let rows = "";
      rows += ev("ok", nowClock(-6), "Verification run started", `${state.method === "license" ? "License number" : "Name"}: ${subject}`);
      rows += ev("ok", nowClock(-4), "Connecting to cloud browser");
      rows += ev("ok", nowClock(-2), "Official licensing website opened", host);
      rows += ev("cur", nowClock(), "Searching official source", "Locating matching license record");
      rows += ev("", "—", "Source evidence captured", "", true);
      activityBody.innerHTML = `<div class="timeline" role="log" tabindex="0" aria-label="Current run activity">${rows}</div>`;
    }
  }

  function renderStoppedActivity() {
    setStatus("Stopped", "stopped", false);
    batchProgress.innerHTML = "";
    activityBody.innerHTML = `
      <div class="timeline" role="log" tabindex="0" aria-label="Current run activity">
        ${ev("ok", nowClock(-4), "Verification run started")}
        ${ev("ok", nowClock(-2), "Official licensing website opened", hostOf(urlInput.value))}
        ${ev("err", nowClock(), "Verification stopped by user", "The run was cancelled before completion. No result was recorded.")}
      </div>`;
  }

  function renderCompletedActivity(run) {
    const host = hostOf(urlInput.value);
    setStatus("Completed", "done", false);
    batchProgress.innerHTML = "";
    let rows = "";
    rows += ev("ok", nowClock(-70), "Verification run started", run.activityStart);
    rows += ev("ok", nowClock(-67), "Connecting to cloud browser");
    rows += ev("ok", nowClock(-65), "Official licensing website opened", host);
    (run.activityEvents || []).forEach((e, i) => { rows += ev(e.cls, nowClock(-40 + i * 8), e.desc, e.sub); });
    rows += ev("ok", nowClock(), "Verification completed", run.activityEnd);
    activityBody.innerHTML = `<div class="timeline" role="log" tabindex="0" aria-label="Current verification activity">${rows}</div>`;
  }

  /* ============================================================
     RESULTS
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

    const lookupRuns = state.runs.filter((r) => r.category === "lookup");
    const compareRuns = state.runs.filter((r) => r.category === "compare");
    $("#cntLookup").textContent = lookupRuns.length;
    $("#cntCompare").textContent = compareRuns.length;
    $("#resSub").textContent = `Current session · ${state.runs.length} verification run${state.runs.length === 1 ? "" : "s"}`;

    const hasRuns = state.runs.length > 0;
    $("#pills").hidden = !hasRuns;
    $("#emptyRes").hidden = hasRuns;
    $("#downloadBtn").disabled = !hasRuns;
    $("#clearBtn").disabled = !hasRuns;

    const lookupEl = $("#runsLookup"), compareEl = $("#runsCompare");
    lookupEl.innerHTML = lookupRuns.map((r, i) => runAccordion(r, state.tab === "lookup" && i === 0)).join("");
    compareEl.innerHTML = compareRuns.map((r, i) => runAccordion(r, state.tab === "compare" && i === 0)).join("");

    lookupEl.hidden = !(hasRuns && state.tab === "lookup");
    compareEl.hidden = !(hasRuns && state.tab === "compare");

    wireAccordions();
  }

  function setStatVal(sel, n, cls) {
    const el = $(sel);
    el.textContent = n;
    el.className = "stat-v" + (n > 0 ? " has" + (cls ? " " + cls : "") : "");
  }

  function runAccordion(run, expanded) {
    return `
      <div class="run">
        <button type="button" class="run-head" aria-expanded="${expanded ? "true" : "false"}" data-run="${run.id}">
          ${ICON.chev}
          <span class="run-id">${esc(run.id)}</span>
          <span class="run-info">
            <span><span class="k">${esc(run.methodLabel)}</span> ${run.methodValue}</span>
            <span class="src">${ICON.globe}<span class="mono">${esc(run.host)}</span></span>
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
    // "View Details" buttons toggle inline detail rows
    $$("[data-toggle-detail]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const row = document.getElementById(btn.getAttribute("data-toggle-detail"));
        if (!row) return;
        const open = row.hasAttribute("hidden") ? false : true;
        if (open) { row.setAttribute("hidden", ""); btn.setAttribute("aria-expanded", "false"); }
        else { row.removeAttribute("hidden"); btn.setAttribute("aria-expanded", "true"); }
      });
    });
    // screenshot modal
    $$("[data-screenshot]").forEach((btn) => btn.addEventListener("click", () => openModal(btn.getAttribute("data-screenshot"))));
  }

  // tab (pill) switching
  $$("#pills .pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      state.tab = pill.dataset.tab;
      $$("#pills .pill").forEach((p) => p.setAttribute("aria-selected", p === pill));
      renderResults();
    });
  });

  $("#clearBtn").addEventListener("click", () => {
    if (!state.runs.length) return;
    state.runs = [];
    state.runCounter = 0;
    state.counters = { processed: 0, success: 0, disc: 0, review: 0 };
    renderResults();
    renderIdleActivity();
  });

  $("#downloadBtn").addEventListener("click", () => {
    // Simulated export of the current session's runs (sample data).
    const payload = {
      _note: "SIMULATED sample data generated by the License Verification POC. Not a real verification record.",
      generatedAt: new Date().toISOString(),
      website: urlInput.value || null,
      summary: state.counters,
      runs: state.runs.map((r) => ({ id: r.id, category: r.category, method: r.methodLabel, value: r.plainValue, host: r.host, outcomes: r.records }))
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "license-verification-session-sample.json";
    document.body.appendChild(a); a.click(); a.remove();
    URL.revokeObjectURL(a.href);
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
     ============  SIMULATED VERIFICATION (sample data)  ========
     Everything below produces illustrative sample results so the
     populated UI states can be reviewed. Replace `simulate()`
     with real backend calls returning the same run-object shape:
       { category:'lookup'|'compare', methodLabel, methodValue(html),
         plainValue, host, started, metaTags(html), body(html),
         records:[outcome...], activityStart/End/Events }
     outcome ∈ 'success' | 'discrepancy' | 'review'
     ============================================================ */
  const SAMPLE = {
    batchRecords: [
      { name: "Jane Smith", lic: "RN123456", note: "Expiration date differs" },
      { name: "Robert Chen", lic: "RN889201", note: "All comparable fields matched" },
      { name: "Maria Alvarez", lic: "RN447120", note: "All comparable fields matched" },
      { name: "David Okoro", lic: "LPN203755", note: "All comparable fields matched" },
      { name: "Susan Park", lic: "RN771004", note: "All comparable fields matched" }
    ]
  };

  function simulate() {
    const host = hostOf(urlInput.value);
    const started = startedLabel();
    if (state.method === "excel") return scenarioBatch(host, started);
    if (state.method === "name") return scenarioMultiple(host, started);
    // license — outcome keyed off the entered number (documented in README)
    const lic = (state._lic || "").trim();
    if (/000/.test(lic)) return scenarioNotFound(host, started, lic);
    if (/timeout/i.test(lic)) return scenarioTechFailure(host, started, lic);
    if (/captcha|block/i.test(lic)) return scenarioNeedsReview(host, started, lic);
    return scenarioRecordFound(host, started, lic);
  }

  function tag(cls, text) { return `<span class="tag ${cls}">${esc(text)}</span>`; }

  /* ---- Scenario: Excel batch → Detailed Verification (compare) ---- */
  function scenarioBatch(host, started) {
    const detailId = "det-" + Date.now();
    const body = `
      <div class="tbl scroll">
        <table>
          <thead><tr><th>Full Name</th><th>License Number</th><th>License Type</th><th>License Status</th><th>Verification Outcome</th><th></th></tr></thead>
          <tbody>
            <tr><td class="name">Jane Smith</td><td class="num">RN123456</td><td>Registered Nurse</td><td>${tag("ok","Active")}</td><td>${tag("err","Discrepancy Found")}</td><td><button type="button" class="linkbtn" aria-expanded="false" data-toggle-detail="${detailId}">View Details</button></td></tr>
            <tr id="${detailId}" hidden><td colspan="6" style="padding:0;background:transparent">${janeDetail(host)}</td></tr>
            <tr><td class="name">Robert Chen</td><td class="num">RN889201</td><td>Registered Nurse</td><td>${tag("ok","Active")}</td><td>${tag("ok","Verified")}</td><td><span class="mini">No discrepancies</span></td></tr>
            <tr><td class="name">Maria Alvarez</td><td class="num">RN447120</td><td>Registered Nurse</td><td>${tag("ok","Active")}</td><td>${tag("ok","Verified")}</td><td><span class="mini">No discrepancies</span></td></tr>
            <tr><td class="name">David Okoro</td><td class="num">LPN203755</td><td>Licensed Practical Nurse</td><td>${tag("neutral","Expired")}</td><td>${tag("ok","Verified")}</td><td><span class="mini">No discrepancies</span></td></tr>
            <tr><td class="name">Susan Park</td><td class="num">RN771004</td><td>Registered Nurse</td><td>${tag("ok","Active")}</td><td>${tag("ok","Verified")}</td><td><span class="mini">No discrepancies</span></td></tr>
          </tbody>
        </table>
      </div>`;
    return {
      category: "compare",
      methodLabel: "Excel", methodValue: "sample_batch.xlsx", plainValue: "sample_batch.xlsx",
      host, started,
      metaTags: `<span class="mini">5 records · 5 shown</span>${tag("warn","1 discrepancy")}${tag("ok","Completed")}`,
      body,
      records: ["discrepancy", "success", "success", "success", "success"],
      activityStart: "5 records queued from workbook",
      activityEnd: "5 of 5 records processed",
      activityEvents: [
        { cls: "ok", desc: "Matching license record found", sub: "Record 1 of 5 · RN123456" },
        { cls: "ok", desc: "Comparing submitted fields" },
        { cls: "warn", desc: "Discrepancy identified", sub: "Expiration date differs for RN123456" },
        { cls: "ok", desc: "Source evidence captured" }
      ]
    };
  }

  function janeDetail(host) {
    const m = (label) => `<td class="res res-match"><span class="cell-ic">${ICON.check}Match</span></td>`;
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
              <tr><td>Full Name</td><td>Jane Smith</td><td>Jane Smith</td>${m()}</tr>
              <tr><td>Date of Birth</td><td>—</td><td>—</td><td class="res res-np">Not on Source</td></tr>
              <tr><td>License Type</td><td>Registered Nurse</td><td>Registered Nurse</td>${m()}</tr>
              <tr><td>Governing Agency</td><td>NC Board of Nursing</td><td>NC Board of Nursing</td>${m()}</tr>
              <tr><td>License Number</td><td class="num">RN123456</td><td class="num">RN123456</td>${m()}</tr>
              <tr><td>Issuing State</td><td>NC</td><td>NC</td>${m()}</tr>
              <tr class="mismatch"><td>Expiration Date</td><td class="num">06/30/2027</td><td class="num">06/30/2028</td><td class="res res-mis"><span class="cell-ic">${ICON.cross}Mismatch</span></td></tr>
              <tr><td>License Status</td><td>Active</td><td>Active</td>${m()}</tr>
              <tr><td>Original Issuing Date</td><td>—</td><td class="num">07/01/2020</td><td class="res res-np">Not Provided</td></tr>
              <tr><td>Disciplinary Actions</td><td>No</td><td>No</td>${m()}</tr>
              <tr><td>Multistate Privilege</td><td>—</td><td>Yes</td><td class="res res-np">Not Provided</td></tr>
            </tbody>
          </table>
        </div>
        <div class="comments warn">
          <span class="lab">Comments &amp; discrepancies</span>
          Expiration date discrepancy identified. The submitted expiration date is <b>06/30/2027</b>, while the official source reports <b>06/30/2028</b>. All other comparable fields matched.
        </div>
        ${evidence(host, "/verify/RN123456")}
      </div>`;
  }

  /* ---- Scenario: license lookup → Record Found (lookup) ---- */
  function scenarioRecordFound(host, started, lic) {
    const num = lic || "RN559876";
    const body = `
      <div class="detail">
        <div class="idrow">
          <div>
            <div class="nm">Daniel Whitfield</div>
            <div class="meta"><span>License ${esc(num)}</span><span>Registered Nurse</span><span>Issuing State NC</span></div>
          </div>
          ${tag("ok","Record Found")}
        </div>
        <p class="hint" style="margin:12px 0 2px">No additional claimed information was supplied, so no field comparison was performed. The official source record is shown below.</p>
        <div class="sechead">Official source details</div>
        <div class="tbl scroll">
          <table>
            <thead><tr><th>Field</th><th>Official Source Value</th></tr></thead>
            <tbody>
              <tr><td>Full Name</td><td>Daniel Whitfield</td></tr>
              <tr><td>Date of Birth</td><td class="res-np">Not Available</td></tr>
              <tr><td>License Type</td><td>Registered Nurse</td></tr>
              <tr><td>Governing Agency</td><td>NC Board of Nursing</td></tr>
              <tr><td>License Number</td><td class="num">${esc(num)}</td></tr>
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
        ${evidence(host, "/verify/" + num)}
      </div>`;
    return {
      category: "lookup",
      methodLabel: "License No.", methodValue: `<span class="mono">${esc(num)}</span>`, plainValue: num,
      host, started,
      metaTags: `<span class="mini">1 record</span>${tag("ok","Record Found")}`,
      body,
      records: ["success"],
      activityStart: `License number: ${num}`,
      activityEnd: "1 record found",
      activityEvents: [
        { cls: "ok", desc: "Matching license record found", sub: num },
        { cls: "ok", desc: "Source evidence captured" }
      ]
    };
  }

  /* ---- Scenario: name search → Multiple matches / Needs Review (lookup) ---- */
  function scenarioMultiple(host, started) {
    const name = ((state._fn || "Jennifer") + " " + (state._ln || "Lee")).trim();
    const body = `
      <div class="callout warn">
        <span class="ic">${ICON.warn.replace('width="12" height="12"','width="18" height="18"')}</span>
        <div><span class="lab">Further identification required</span>This name returned 3 candidate records. Identity has not been conclusively established — review the candidates below and confirm the correct record. The first match is not presented as the confirmed individual.</div>
      </div>
      <div class="tbl scroll">
        <table>
          <thead><tr><th>Full Name</th><th>License Number</th><th>License Type</th><th>Issuing State</th><th>Expiration</th><th>Status</th></tr></thead>
          <tbody>
            <tr><td class="name">${esc(name)}</td><td class="num">RN300218</td><td>Registered Nurse</td><td>NC</td><td class="num">04/30/2028</td><td>${tag("ok","Active")}</td></tr>
            <tr><td class="name">${esc(name)}</td><td class="num">RN415677</td><td>Registered Nurse</td><td>NC</td><td class="num">09/30/2025</td><td>${tag("neutral","Expired")}</td></tr>
            <tr><td class="name">${esc(name)}</td><td class="num">LPN118904</td><td>Licensed Practical Nurse</td><td>NC</td><td class="num">01/31/2027</td><td>${tag("ok","Active")}</td></tr>
          </tbody>
        </table>
      </div>`;
    return {
      category: "lookup",
      methodLabel: "Name", methodValue: `&ldquo;${esc(name)}&rdquo;`, plainValue: name,
      host, started,
      metaTags: `<span class="mini">3 matches</span>${tag("warn","Multiple Matches")}`,
      body,
      records: ["review"],
      activityStart: `Name: ${name}`,
      activityEnd: "3 candidate records returned",
      activityEvents: [
        { cls: "warn", desc: "Multiple matching records found", sub: "3 candidates — identity not conclusively established" },
        { cls: "ok", desc: "Source evidence captured" }
      ]
    };
  }

  /* ---- Scenario: Record Not Found (lookup) ---- */
  function scenarioNotFound(host, started, lic) {
    const num = lic || "RN000999";
    const body = `
      <div class="callout muted">
        <span class="ic"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4-4M8 11h6" stroke-linecap="round"/></svg></span>
        <div><span class="lab">No matching record returned</span>No license record matched the submitted information on the official source. Confirm the license number and licensing website, then try again.</div>
      </div>
      <div class="kv">
        <div class="i"><span class="k">Submitted license number</span><span class="v">${esc(num)}</span></div>
        <div class="i"><span class="k">Searched source</span><span class="v">${esc(host)}</span></div>
        <div class="i"><span class="k">Attempted</span><span class="v">${esc(stamp())}</span></div>
      </div>`;
    return {
      category: "lookup",
      methodLabel: "License No.", methodValue: `<span class="mono">${esc(num)}</span>`, plainValue: num,
      host, started,
      metaTags: tag("neutral", "Not Found"),
      body,
      records: ["review"],
      activityStart: `License number: ${num}`,
      activityEnd: "No matching record returned",
      activityEvents: [{ cls: "warn", desc: "No matching record found", sub: num }]
    };
  }

  /* ---- Scenario: Needs Review — access restricted / CAPTCHA (lookup) ---- */
  function scenarioNeedsReview(host, started, lic) {
    const num = lic || "RN662130";
    const body = `
      <div class="callout warn">
        <span class="ic"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="4" y="10" width="16" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3" stroke-linecap="round"/></svg></span>
        <div><span class="lab">Verification Incomplete — access restricted</span>The licensing website presented a CAPTCHA / access challenge that prevented automated completion. No license determination could be made. This record is classified as <b style="color:var(--warning)">Needs Review</b>, not as invalid, and is recommended for manual verification.</div>
      </div>
      <div class="kv">
        <div class="i"><span class="k">Outcome</span><span class="v">Verification Incomplete</span></div>
        <div class="i"><span class="k">License status</span><span class="v">Unknown</span></div>
        <div class="i"><span class="k">Last step reached</span><span class="v">Search form located</span></div>
        <div class="i"><span class="k">Attempted</span><span class="v">${esc(stamp())}</span></div>
      </div>
      <div class="run-acts"><button type="button" class="btn ghost">Retry verification</button><button type="button" class="btn ghost">Flag for manual review</button></div>`;
    return {
      category: "lookup",
      methodLabel: "License No.", methodValue: `<span class="mono">${esc(num)}</span>`, plainValue: num,
      host, started,
      metaTags: tag("warn", "Needs Review"),
      body,
      records: ["review"],
      activityStart: `License number: ${num}`,
      activityEnd: "Verification incomplete — needs review",
      activityEvents: [{ cls: "warn", desc: "Access challenge encountered", sub: "CAPTCHA / access challenge blocked automation" }]
    };
  }

  /* ---- Scenario: Technical failure — website unavailable (lookup) ---- */
  function scenarioTechFailure(host, started, lic) {
    const num = lic || "RN774510";
    const body = `
      <div class="callout err">
        <span class="ic"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
        <div><span class="lab">Technical failure — website unavailable</span>The official licensing website did not respond within the allowed time (connection timed out). License validity <b>could not be determined</b>. A failure to reach the source does not indicate that the license is invalid.</div>
      </div>
      <div class="kv">
        <div class="i"><span class="k">Outcome</span><span class="v">Verification Incomplete</span></div>
        <div class="i"><span class="k">Error</span><span class="v">Source timeout after 60s</span></div>
        <div class="i"><span class="k">License status</span><span class="v">Unknown</span></div>
        <div class="i"><span class="k">Attempted</span><span class="v">${esc(stamp())}</span></div>
      </div>
      <div class="run-acts"><button type="button" class="btn ghost">Retry verification</button></div>`;
    return {
      category: "lookup",
      methodLabel: "License No.", methodValue: `<span class="mono">${esc(num)}</span>`, plainValue: num,
      host, started,
      metaTags: tag("err", "Failed"),
      body,
      records: ["review"],
      activityStart: `License number: ${num}`,
      activityEnd: "Technical failure — source unavailable",
      activityEvents: [{ cls: "err", desc: "Source did not respond", sub: "Connection timed out after 60s" }]
    };
  }

  /* ---- shared: Source Evidence block ---- */
  function evidence(host, path) {
    const url = host + (path || "");
    const foot = url + " · captured " + stamp();
    return `
      <div class="evid">
        <div class="evid-h">Source evidence</div>
        <div class="evid-g">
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

  /* ============================================================
     BOOT
     ============================================================ */
  renderMethodFields();
  renderActions();
  renderIdleActivity();
  renderResults();
})();
