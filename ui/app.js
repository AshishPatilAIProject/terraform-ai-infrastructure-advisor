/* Showcase UI for the Terraform AI Infrastructure Advisor.
   Talks to api/ui.py: GET /api/meta, POST /api/jobs, GET /api/jobs/{id},
   GET /api/reports/{id}[/download]. All dynamic text goes in via textContent. */

(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const SOURCE_LABELS = {
    "rule-engine": "Rule engine",
    "llm": "AI security agent",
    "compliance-agent": "Compliance agent",
    "cost-agent": "Cost agent",
  };

  const POLL_MS = 1000;

  let meta = null;
  let selectedFile = null;
  let pollTimer = null;
  let clockTimer = null;
  let startedAt = 0;
  let running = false;

  /* ── setup ─────────────────────────────────────────────── */

  async function init() {
    try {
      const res = await fetch("/api/meta");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      meta = await res.json();
    } catch (err) {
      showError($("formError"), `Could not reach the API (${err.message}). Is the server running?`);
      return;
    }

    const select = $("sampleSelect");
    for (const s of meta.samples) {
      const opt = document.createElement("option");
      opt.value = s.id;
      opt.textContent = `${s.label} (${s.file})`;
      select.appendChild(opt);
    }
    select.addEventListener("change", renderSample);
    renderSample();

    $("navDocs").hidden = !meta.api_docs;
    if (meta.limits) {
      const l = meta.limits;
      $("limitsNote").textContent =
        `Each review makes live OpenAI calls, so this demo allows ${l.per_ip_per_hour} reviews per visitor per hour, ` +
        `${l.per_day} per day in total, and ${l.max_concurrent === 1 ? "one review" : `${l.max_concurrent} reviews`} at a time.`;
      $("limitsNote").hidden = false;
    }
    renderPipeline(null);

    $("btnSample").disabled = false;
    $("btnSample").addEventListener("click", () => {
      const body = new FormData();
      body.append("sample", select.value);
      const s = meta.samples.find((x) => x.id === select.value);
      startJob(body, `sample ${s ? s.file : select.value}`);
    });

    $("btnUpload").addEventListener("click", () => {
      if (!selectedFile) return;
      const body = new FormData();
      body.append("terraform_file", selectedFile);
      startJob(body, `upload ${selectedFile.name}`);
    });

    setupDropzone();
  }

  function renderSample() {
    const s = meta.samples.find((x) => x.id === $("sampleSelect").value);
    $("sampleDesc").textContent = s ? s.description : "";
    $("sampleCode").textContent = s ? s.content : "";
  }

  function setupDropzone() {
    const dz = $("dropzone");
    const input = $("fileInput");

    input.addEventListener("change", () => pickFile(input.files[0]));

    ["dragenter", "dragover"].forEach((ev) =>
      dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("is-over"); })
    );
    ["dragleave", "drop"].forEach((ev) =>
      dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("is-over"); })
    );
    dz.addEventListener("drop", (e) => pickFile(e.dataTransfer.files[0]));
  }

  function pickFile(file) {
    hide($("formError"));
    if (!file) return;

    if (!file.name.toLowerCase().endsWith(".tf")) {
      selectedFile = null;
      resetDropzone();
      showError($("formError"), `"${file.name}" is not a .tf file.`);
      return;
    }
    if (meta && file.size > meta.max_upload_bytes) {
      selectedFile = null;
      resetDropzone();
      showError($("formError"), `"${file.name}" is larger than ${Math.round(meta.max_upload_bytes / 1024)} KB.`);
      return;
    }

    selectedFile = file;
    $("dropzone").classList.add("has-file");
    $("dzTitle").textContent = file.name;
    $("dzHint").textContent = `${formatBytes(file.size)} · click to choose a different file`;
    $("btnUpload").disabled = running;
  }

  function resetDropzone() {
    $("dropzone").classList.remove("has-file");
    $("dzTitle").textContent = "Drop a .tf file here, or click to browse";
    $("dzHint").textContent = "Terraform HCL, up to 256 KB";
    $("btnUpload").disabled = true;
  }

  /* ── run a job ─────────────────────────────────────────── */

  async function startJob(body, sourceText) {
    if (running) return;
    hide($("formError"));
    hide($("runError"));
    hide($("routeNote"));
    $("resultsCard").hidden = true;

    setRunning(true);
    $("progressCard").hidden = false;
    setStatus("queued", "Queued");
    renderPipeline({ status: "queued", steps: [], current: "parse" });
    $("progressCard").scrollIntoView({ behavior: "smooth", block: "start" });

    startedAt = Date.now();
    const metaLine = () => {
      const secs = Math.round((Date.now() - startedAt) / 1000);
      return `Source: ${sourceText} · ${formatClock(secs)} elapsed`;
    };
    $("progressMeta").textContent = metaLine();
    clockTimer = setInterval(() => {
      const extra = $("progressMeta").dataset.extra || "";
      $("progressMeta").textContent = metaLine() + extra;
    }, 500);
    $("progressMeta").dataset.extra = "";

    let job;
    try {
      const res = await fetch("/api/jobs", { method: "POST", body });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      job = data;
    } catch (err) {
      finish();
      $("progressCard").hidden = true;
      showError($("formError"), `Could not start the review: ${err.message}`);
      return;
    }

    poll(job.id);
  }

  async function poll(jobId) {
    let job;
    try {
      const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
      if (!res.ok) throw new Error(res.status === 404 ? "the job was lost (did the server restart?)" : `HTTP ${res.status}`);
      job = await res.json();
    } catch (err) {
      finish();
      setStatus("error", "Error");
      showError($("runError"), `Lost track of the review: ${err.message}`);
      return;
    }

    renderPipeline(job);

    if (job.status === "running" || job.status === "queued") {
      setStatus("running", job.status === "queued" ? "Queued" : "Running");
      const live = job.live || {};
      $("progressMeta").dataset.extra = job.steps.length
        ? ` · ${live.findings} finding${live.findings === 1 ? "" : "s"} so far`
        : "";
      pollTimer = setTimeout(() => poll(jobId), POLL_MS);
      return;
    }

    finish();
    $("progressMeta").dataset.extra = ` · finished in ${job.seconds}s`;
    $("progressMeta").textContent = `Source: ${describeSource(job.source)} · finished in ${job.seconds}s`;

    if (job.status === "error") {
      setStatus("error", "Failed");
      showError($("runError"), `The review failed: ${job.error}`);
      return;
    }

    setStatus("done", "Done");
    renderRoute(job.result);
    renderResults(job);
  }

  function finish() {
    clearTimeout(pollTimer);
    clearInterval(clockTimer);
    setRunning(false);
  }

  function setRunning(on) {
    running = on;
    $("btnSample").disabled = on || !meta;
    $("btnUpload").disabled = on || !selectedFile;
    $("btnSample").textContent = on ? "Review running…" : "Run with sample file";
    $("btnUpload").textContent = on ? "Review running…" : "Analyze uploaded file";
  }

  function setStatus(kind, text) {
    const pill = $("statusPill");
    pill.className = `status-pill ${kind}`;
    pill.textContent = text;
  }

  /* ── rendering ─────────────────────────────────────────── */

  function renderPipeline(job) {
    const list = $("pipeline");
    list.textContent = "";
    if (!meta) return;

    const doneTimes = new Map();
    for (const s of (job && job.steps) || []) doneTimes.set(s.node, s.seconds);
    const finished = job && (job.status === "done" || job.status === "error");

    for (const node of meta.pipeline) {
      const li = document.createElement("li");
      let state = "pending";
      if (doneTimes.has(node.id)) state = "done";
      else if (job && !finished && job.current === node.id) state = "running";
      else if (job && job.status === "done") state = "skipped";
      li.className = state;
      li.title = node.kind === "llm" ? "LLM call (gpt-4.1-mini)" : "Rule-based, no LLM";

      const label = document.createElement("span");
      label.className = "n-label";
      label.textContent = node.label;

      const time = document.createElement("span");
      time.className = "n-time";
      time.textContent =
        state === "done" ? `${doneTimes.get(node.id)}s`
        : state === "running" ? "running"
        : state === "skipped" ? "skipped"
        : "";

      const kind = document.createElement("span");
      kind.className = `kind ${node.kind}`;
      kind.setAttribute("aria-hidden", "true");

      li.append(label, time, kind);
      list.appendChild(li);
    }
  }

  function renderRoute(result) {
    const note = $("routeNote");
    const thr = result.risk_threshold;
    const score = result.total_score;
    if (result.route === "high_risk") {
      note.textContent = `Risk score ${score} ≥ ${thr}: the router took the high-risk path, so an AI remediation plan was generated before the Terratest.`;
    } else if (result.route === "low_risk") {
      note.textContent = `Risk score ${score} < ${thr}: the router took the low-risk path and skipped the remediation plan.`;
    } else {
      note.textContent = "No findings: the router went straight to the report, skipping the summary, remediation and Terratest steps.";
    }
    note.hidden = false;
  }

  function renderResults(job) {
    const r = job.result;

    $("tScore").textContent = r.total_score;
    const badge = $("tRisk");
    badge.className = `risk-badge ${r.risk_level}`;
    badge.textContent = `${r.risk_level} RISK`;

    $("tHigh").textContent = r.severity.HIGH;
    $("tMed").textContent = r.severity.MEDIUM;
    $("tLow").textContent = r.severity.LOW;
    $("tSec").textContent = r.agents.security;
    $("tComp").textContent = r.agents.compliance;
    $("tCost").textContent = r.agents.cost;
    $("tRes").textContent = r.resources.length;
    $("tResList").textContent = r.resources.map((x) => `${x.type}.${x.name}`).join(", ");

    const body = $("findingsBody");
    body.textContent = "";
    if (!r.findings.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 5;
      td.textContent = "No findings.";
      tr.appendChild(td);
      body.appendChild(tr);
    }
    const rank = { HIGH: 0, MEDIUM: 1, LOW: 2 };
    const sorted = [...r.findings].sort((a, b) => (rank[a.severity] ?? 3) - (rank[b.severity] ?? 3));
    for (const f of sorted) {
      const tr = document.createElement("tr");
      tr.append(
        cell(tag("span", `sev-tag ${f.severity}`, f.severity)),
        cell(f.title),
        cell(tag("span", "chip", f.category)),
        cell(SOURCE_LABELS[f.source] || f.source),
        cell(String(f.score), "num"),
      );
      body.appendChild(tr);
    }

    const base = `/api/reports/${encodeURIComponent(job.id)}`;
    $("btnOpen").href = base;
    $("btnDownload").href = `${base}/download`;
    $("reportFrame").src = base;

    $("resultsCard").hidden = false;
  }

  /* ── helpers ───────────────────────────────────────────── */

  function cell(content, className) {
    const td = document.createElement("td");
    if (className) td.className = className;
    if (content instanceof Node) td.appendChild(content);
    else td.textContent = content;
    return td;
  }

  function tag(name, className, text) {
    const el = document.createElement(name);
    el.className = className;
    el.textContent = text;
    return el;
  }

  function describeSource(src) {
    return src ? `${src.type} ${src.name}` : "";
  }

  function showError(el, text) {
    el.textContent = text;
    el.hidden = false;
  }

  function hide(el) {
    el.hidden = true;
  }

  function formatBytes(n) {
    return n < 1024 ? `${n} B` : `${(n / 1024).toFixed(1)} KB`;
  }

  function formatClock(secs) {
    const m = Math.floor(secs / 60);
    const s = String(secs % 60).padStart(2, "0");
    return `${m}:${s}`;
  }

  init();
})();
