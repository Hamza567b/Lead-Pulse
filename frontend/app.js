"use strict";
/* LeadPulse UI. Plain JS, no build step.
   Every piece of scraped or AI text is inserted with textContent, never innerHTML. */

const $ = (selector, root = document) => root.querySelector(selector);

const state = {
  mode: "csv",
  jobId: null,
  status: "",
  total: 0,
  completed: 0,
  results: [],
  open: new Set(),
  running: false,
};
const ICP_KEY = "leadpulse.icp";

/* ------------------------------------------------------------ DOM helper */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) if (child != null) node.append(child);
  return node;
}

/* ------------------------------------------------------------ API */
async function api(path, options) {
  const resp = await fetch(path, options);
  if (!resp.ok) {
    let message = `Request failed (${resp.status})`;
    try {
      const body = await resp.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (resp.status === 422) message = "Some input is missing or invalid. Check the form and try again.";
    } catch { /* keep generic message */ }
    throw new Error(message);
  }
  return resp.json();
}

/* ------------------------------------------------------------ ICP persistence (browser only) */
function readICP() {
  const form = $("#run-form");
  const icp = {};
  for (const name of ["what_you_sell", "target_industries", "company_size", "signals"]) {
    icp[name] = form.elements[name].value.trim();
  }
  return icp;
}
function saveICP(icp) {
  try { localStorage.setItem(ICP_KEY, JSON.stringify(icp)); } catch { /* private mode */ }
}
function loadICP() {
  try {
    const icp = JSON.parse(localStorage.getItem(ICP_KEY) || "{}");
    for (const [name, value] of Object.entries(icp)) {
      const field = $("#run-form").elements[name];
      if (field && typeof value === "string") field.value = value;
    }
  } catch { /* ignore corrupt storage */ }
}

/* ------------------------------------------------------------ helpers */
function hostname(url) {
  try { return new URL(/^[a-z]+:\/\//i.test(url) ? url : `https://${url}`).hostname.replace(/^www\./, ""); }
  catch { return url; }
}
function safeHref(url) {
  try {
    const parsed = new URL(/^[a-z]+:\/\//i.test(url) ? url : `https://${url}`);
    return ["http:", "https:"].includes(parsed.protocol) ? parsed.href : null;
  } catch { return null; }
}
function tier(score) { return score >= 8 ? "high" : score >= 5 ? "mid" : "low"; }
const emailText = (r) => `Subject: ${r.email_subject}\n\n${r.email_body}`;

async function copyText(text, button) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Fallback for plain-http origins where the Clipboard API is unavailable
    const area = el("textarea", { style: "position:fixed;opacity:0" });
    area.value = text;
    document.body.append(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
  const original = button.dataset.label || button.textContent;
  button.dataset.label = original;
  button.textContent = "Copied";
  setTimeout(() => { button.textContent = original; }, 1500);
}

/* ------------------------------------------------------------ rendering */
function meter(score) {
  const ticks = Array.from({ length: 10 }, (_, i) => el("i", { class: i < score ? "on" : "" }));
  return el("span", { class: "meter", "data-tier": tier(score), role: "img", "aria-label": `Score ${score} out of 10` }, ticks);
}

function copyButton(label, getText) {
  const button = el("button", { type: "button", class: "btn", text: label });
  button.addEventListener("click", () => copyText(getText(), button));
  return button;
}

function detailRow(r) {
  const pains = r.pain_points.length
    ? el("ul", {}, r.pain_points.map((p) => el("li", { text: p })))
    : el("p", { class: "muted", text: "None detected." });

  const left = el("div", {},
    el("h3", { text: "Why this score" }),
    el("p", { text: r.score_rationale || "No rationale returned." }),
    el("h3", { text: "Pain points and opportunities" }),
    pains,
    el("p", { class: "muted", text: `Pages read: ${r.pages_scraped.join(", ") || "none"}` }),
  );

  const right = el("div", {},
    el("div", { class: "msg-head" },
      el("h3", { text: "Cold email" }),
      copyButton("Copy email", () => emailText(r))),
    el("p", { class: "msg" }, el("strong", { text: r.email_subject }), "\n\n", r.email_body),
    el("p", { class: "muted", text: `${r.email_body.split(/\s+/).filter(Boolean).length} words` }),
    el("div", { class: "msg-head" },
      el("h3", { text: "LinkedIn message" }),
      copyButton("Copy DM", () => r.linkedin_dm)),
    el("p", { class: "msg", text: r.linkedin_dm }),
    el("p", { class: "muted", text: `${r.linkedin_dm.length} of 300 characters` }),
  );

  return el("tr", { class: "detail" }, el("td", { colspan: "4" }, el("div", { class: "detail-grid" }, left, right)));
}

function rowsFor(r) {
  const failed = r.status === "error";
  const href = safeHref(r.website_url);
  const who = [r.contact_name, r.role].filter(Boolean).join(", ");
  const isOpen = state.open.has(r.row) && !failed;

  const company = el("td", { class: "company" },
    el("strong", { text: r.company_name || hostname(r.website_url) }),
    href ? el("a", { href, target: "_blank", rel: "noopener noreferrer", text: hostname(r.website_url) })
         : el("span", { class: "muted", text: r.website_url }),
    who ? el("span", { class: "who", text: who }) : null,
  );

  const fit = el("td", { class: "fit" },
    failed ? el("span", { class: "badge-fail", text: "Failed" })
           : [meter(r.score), el("span", { class: "num" }, String(r.score), el("small", { text: "/10" }))],
  );

  const what = el("td", { class: failed ? "what failed" : "what", text: failed ? r.error : r.summary });

  const actions = el("td", { class: "actions" });
  if (!failed) {
    actions.append(
      copyButton("Copy email", () => emailText(r)),
      copyButton("Copy DM", () => r.linkedin_dm),
      el("button", {
        type: "button", class: "btn link", "aria-expanded": String(isOpen),
        text: isOpen ? "Hide details" : "Details",
        onclick: () => { isOpen ? state.open.delete(r.row) : state.open.add(r.row); render(); },
      }),
    );
  }

  const main = el("tr", { class: isOpen ? "has-detail" : "" }, company, fit, what, actions);
  return isOpen ? [main, detailRow(r)] : [main];
}

function visibleResults() {
  const min = Number($("#min-score").value);
  const rows = state.results.filter((r) => min <= 1 || (r.status === "ok" && r.score >= min));
  if ($("#sort").value === "score") {
    rows.sort((a, b) => (b.score ?? -1) - (a.score ?? -1) || a.row - b.row);
  } else {
    rows.sort((a, b) => a.row - b.row);
  }
  return rows;
}

function render() {
  const hasJob = Boolean(state.jobId) || state.running;
  $("#empty").hidden = hasJob;
  $("#toolbar").hidden = !state.jobId;
  $("#table-wrap").hidden = state.results.length === 0;

  const rows = visibleResults();
  $("#rows").replaceChildren(...rows.flatMap(rowsFor));
  $("#count").textContent = state.results.length
    ? `Showing ${rows.length} of ${state.results.length}`
    : "";
  if (state.jobId) {
    $("#download").href = `/api/jobs/${state.jobId}/export.csv?min_score=${$("#min-score").value}`;
  }
}

function renderProgress(warnings = []) {
  const box = $("#progress");
  box.hidden = !state.running && state.status !== "done" && state.status !== "failed";
  const fill = $("#bar-fill");
  const indeterminate = state.running && state.total === 0;
  fill.classList.toggle("busy", indeterminate);
  fill.style.width = state.total ? `${Math.round((state.completed / state.total) * 100)}%` : "0";

  let text = "";
  if (indeterminate) text = "Reading the website and writing outreach…";
  else if (state.status === "failed") text = "The job stopped unexpectedly. Results so far are shown below.";
  else if (state.running) text = `Analyzed ${state.completed} of ${state.total}`;
  else if (state.status === "done") {
    const failed = state.results.filter((r) => r.status === "error").length;
    text = `Done: ${state.total} lead${state.total === 1 ? "" : "s"} analyzed` + (failed ? `, ${failed} failed.` : ".");
  }
  $("#progress-text").textContent = text;
  $("#warnings").replaceChildren(...warnings.map((w) => el("li", { text: w })));
}

/* ------------------------------------------------------------ job lifecycle */
function applyJob(view) {
  state.jobId = view.job_id;
  state.status = view.status;
  state.total = view.total;
  state.completed = view.completed;
  state.results = view.results;
  state.running = view.status === "queued" || view.status === "running";
  renderProgress(view.warnings);
  render();
}

async function poll(jobId, failures = 0) {
  try {
    const view = await api(`/api/jobs/${jobId}`);
    applyJob(view);
    if (state.running) setTimeout(() => poll(jobId), 1500);
    else setRunning(false);
  } catch (err) {
    if (failures < 3) return setTimeout(() => poll(jobId, failures + 1), 2500);
    showError(err.message);
    state.running = false;
    setRunning(false);
  }
}

function setRunning(running) {
  $("#submit").disabled = running;
}
function showError(message) {
  const box = $("#error");
  box.textContent = message;
  box.hidden = false;
}
function clearError() { $("#error").hidden = true; }

function resetResults() {
  Object.assign(state, { jobId: null, status: "", total: 0, completed: 0, results: [], running: true });
  state.open.clear();
  $("#rows").replaceChildren();
}

async function submit(event) {
  event.preventDefault();
  clearError();
  const icp = readICP();
  saveICP(icp);

  try {
    if (state.mode === "csv") {
      const file = $("#csv-file").files[0];
      if (!file) throw new Error("Choose a CSV file first.");
      setRunning(true);
      const body = new FormData();
      body.append("file", file);
      body.append("icp", JSON.stringify(icp));
      const created = await api("/api/jobs", { method: "POST", body });
      resetResults();
      state.total = created.total;
      state.jobId = created.job_id;
      renderProgress(created.warnings);
      render();
      poll(created.job_id);
    } else {
      const url = $("#single-url").value.trim();
      if (!url) throw new Error("Enter a website address first.");
      setRunning(true);
      resetResults();
      renderProgress();
      render();
      const view = await api("/api/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url, icp,
          company_name: $("#single-company").value,
          contact_name: $("#single-contact").value,
          role: $("#single-role").value,
        }),
      });
      state.open.add(0); // single result opens expanded
      applyJob(view);
      setRunning(false);
    }
  } catch (err) {
    state.running = false;
    renderProgress();
    render();
    setRunning(false);
    showError(err.message);
  }
}

/* ------------------------------------------------------------ setup */
function setMode(mode) {
  state.mode = mode;
  $("#pane-csv").hidden = mode !== "csv";
  $("#pane-single").hidden = mode !== "single";
}

async function showEngineStatus() {
  const box = $("#engine");
  try {
    const info = await api("/api/health");
    if (info.configured) {
      box.textContent = `${info.provider}, ${info.model}`;
    } else {
      box.textContent = `No API key for ${info.provider}. Add it to .env and restart.`;
      box.classList.add("bad");
    }
  } catch {
    box.textContent = "Server not reachable";
    box.classList.add("bad");
  }
}

function init() {
  const minSelect = $("#min-score");
  for (let i = 1; i <= 10; i++) {
    minSelect.append(el("option", { value: String(i), text: i === 1 ? "Any" : `${i} or higher` }));
  }
  loadICP();
  showEngineStatus();

  document.querySelectorAll('input[name="mode"]').forEach((radio) =>
    radio.addEventListener("change", (e) => setMode(e.target.value)));
  $("#csv-file").addEventListener("change", (e) => {
    $("#file-label").textContent = e.target.files[0]?.name || "Choose a CSV file";
  });
  minSelect.addEventListener("change", render);
  $("#sort").addEventListener("change", render);
  $("#run-form").addEventListener("submit", submit);
  render();
}

init();
