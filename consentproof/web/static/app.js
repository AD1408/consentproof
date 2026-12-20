// ConsentProof website: routing, home page, live simulation, upload and replay.

import { Stage } from "./stage.js";
import { renderResults } from "./results.js";
import { PENALTY, api, esc, gradeFor, toast } from "./util.js";
import { confetti, countUp, moveNavIndicator, ripples, scrollProgress, spotlight, startLoader } from "./fx.js";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

let INFO = null;
const BUILD_NOTES = {
  buggy: "<b>Buggy build.</b> Five common consent bugs: SDKs start before the banner, a refusal is ignored, an undeclared SDK gets the profile, crash reports carry the email, and analytics keeps going after withdrawal.",
  fixed: "<b>Fixed build.</b> The same app, with every SDK waiting for the matching consent and stopping the moment it is withdrawn.",
};

// ---------------------------------------------------------------- routing

function route() {
  const hash = location.hash.replace(/^#\/?/, "");
  const view = ["simulate", "analyze"].includes(hash) ? hash : "home";
  $$(".view").forEach(v => v.classList.toggle("active", v.id === `view-${view}`));
  $$("[data-nav]").forEach(a => a.classList.toggle("active", a.dataset.nav === view));
  requestAnimationFrame(moveNavIndicator);
  if (view === "home" && hash === "how") $("#how")?.scrollIntoView();
  else window.scrollTo({ top: 0, behavior: "instant" in window ? "instant" : "auto" });
  if (view === "simulate") Sim.ensure();
  if (view === "home") revealAll();
}
window.addEventListener("hashchange", route);

// ---------------------------------------------------------------- home

function revealAll() {
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) if (e.isIntersecting) {
      e.target.classList.add("in"); io.unobserve(e.target);
      e.target.querySelectorAll("[data-count]").forEach(countUp);
    }
  }, { threshold: 0.12 });
  $$(".reveal:not(.in)").forEach(n => io.observe(n));
}

function renderRules(rules) {
  const short = {
    "CP-001": "SDKs that send personal data before the user decides.",
    "CP-002": "Data sent for a purpose the user said no to.",
    "CP-003": "An SDK the notice never mentions.",
    "CP-004": "A data field the notice never declared for that SDK.",
    "CP-005": "Data that keeps flowing after the user withdraws.",
    "CP-006": "Personal data going to a host nobody declared.",
    "CP-007": "Tracking or ad profiling of a child.",
    "CP-008": "An SDK contacted without consent, even with no data.",
  };
  $("#rules-grid").innerHTML = Object.entries(rules).map(([id, r], i) => `
    <div class="rule-card reveal sev-${r.severity}" style="--rd:${(i % 4) * 0.08}s"><code>${id} · ${r.severity}</code>
      <h4>${esc(r.title)}</h4><p>${esc(short[id] || "")}</p>
      <p style="margin-top:8px;color:#6b7896;font-size:12px">${esc(r.dpdp.split(":")[0])}</p></div>`).join("");
  revealAll();
}

// ---------------------------------------------------------------- live simulation

const Sim = {
  build: "buggy",
  pace: "normal",
  stage: null,
  source: null,
  running: false,
  reports: {},

  ensure() {
    if (this.stage) return;
    this.stage = new Stage($("#sim-stage"));
    this.stage.reset({ steps: [], consent_purposes: ["analytics", "marketing"], consent: {}, app: "Bazaarly", purposes: [], recipients: {} });
    this.stage.setNow("Press start to watch the test", "Pick a build and a speed. The relaxed speed pauses on each step so an audience can follow.", "");
    $("#build-note").innerHTML = BUILD_NOTES[this.build];
  },

  bind() {
    $$("#build-seg button").forEach(b => b.addEventListener("click", () => {
      if (this.running) return;
      this.build = b.dataset.build;
      $$("#build-seg button").forEach(x => { x.className = x === b ? `on ${x.dataset.build === "buggy" ? "bug" : "fix"}` : ""; });
      $("#build-note").innerHTML = BUILD_NOTES[this.build];
    }));
    $$("#pace-seg button").forEach(b => b.addEventListener("click", () => {
      if (this.running) return;
      this.pace = b.dataset.pace;
      $$("#pace-seg button").forEach(x => x.classList.toggle("on", x === b));
    }));
    $("#start-btn").addEventListener("click", () => this.start());
  },

  setRunning(on) {
    this.running = on;
    const btn = $("#start-btn");
    btn.disabled = on;
    btn.querySelector("span").textContent = on ? "Running…" : "Run again";
    btn.classList.toggle("pulse-cta", !on && !Object.keys(this.reports).length);
    $$("#build-seg button, #pace-seg button").forEach(b => (b.disabled = on));
  },

  async start(build = this.build) {
    this.ensure();
    if (this.running) return;
    if (build !== this.build) $(`#build-seg [data-build="${build}"]`).click();
    $("#sim-results").innerHTML = "";
    let res;
    try {
      res = await api("/api/simulations", { method: "POST", body: { build: this.build, pace: this.pace } });
    } catch (e) {
      toast(`Could not start: ${e.message}`);
      return;
    }
    if (!res.started) toast("A simulation is already running. Joining it.");
    this.watch(res.id, res.build);
  },

  watch(id, build) {
    this.setRunning(true);
    this.stage.setStatus("running", "Live");
    const es = new EventSource(`/api/simulations/${id}/events`);
    this.source = es;
    let finished = false;
    es.onmessage = (msg) => {
      const e = JSON.parse(msg.data);
      switch (e.type) {
        case "run_started": this.stage.reset(e); this.stage.setStatus("running", `Live · ${e.build} build`); break;
        case "step_started": this.stage.stepStarted(e.index); break;
        case "screenshot": this.stage.screenshot(e); break;
        case "marker": this.stage.marker(e); break;
        case "verdict": this.stage.verdict(e); break;
        case "error": toast(`Simulation failed: ${e.message}`, 8000); break;
        case "report":
          finished = true;
          this.finish(e.report, e.build || build);
          break;
      }
    };
    es.addEventListener("end", () => { es.close(); if (!finished) this.setRunning(false); });
    es.onerror = () => {
      es.close();
      if (!finished) { this.setRunning(false); this.stage.setStatus("idle", "Disconnected"); toast("Lost the connection to the ConsentProof server."); }
    };
  },

  finish(report, build) {
    this.reports[build] = report;
    this.stage.finishProgress();
    this.stage.setStatus("done", "Finished");
    const n = report.findings.length;
    this.stage.setNow(
      n ? `Done: ${n} finding${n === 1 ? "" : "s"}, grade ${report.grade}` : "Done: consent respected, grade A",
      n ? "Scroll down for every finding with its evidence, the DPDP section it touches, and the fix."
        : "Every third-party request matched the user's consent. Scroll down for the full record.",
      "");
    this.setRunning(false);
    const other = build === "buggy" ? "fixed" : "buggy";
    const compare = this.reports.buggy && this.reports.fixed
      ? { buggy: this.reports.buggy, fixed: this.reports.fixed } : null;
    const node = renderResults($("#sim-results"), report, {
      label: `${build === "buggy" ? "Buggy" : "Fixed"} build`,
      compare,
      actions: [{ label: `Run the ${other} build`, primary: true, onClick: () => { window.scrollTo({ top: 0, behavior: "smooth" }); this.start(other); } }],
    });
    if (report.grade === "A") setTimeout(() => confetti(), 400);
    setTimeout(() => node.scrollIntoView({ behavior: "smooth", block: "start" }), 900);
  },
};

// ---------------------------------------------------------------- analyze and replay

const Up = { files: { session: null, notice: null, identity: null }, names: {}, stage: null, timers: [] };

function setSlot(slot, text, name) {
  Up.files[slot] = text;
  Up.names[slot] = name;
  const card = $(`.drop[data-slot="${slot}"]`);
  card.classList.toggle("filled", !!text);
  card.querySelector(".file").textContent = text ? `✓ ${name}` : "";
}

function bindUploads() {
  $$(".drop").forEach(card => {
    const slot = card.dataset.slot;
    const input = card.querySelector("input");
    const read = (file) => file && file.text().then(t => setSlot(slot, t, file.name));
    input.addEventListener("change", () => read(input.files[0]));
    card.addEventListener("dragover", (e) => { e.preventDefault(); card.classList.add("over"); });
    card.addEventListener("dragleave", () => card.classList.remove("over"));
    card.addEventListener("drop", (e) => { e.preventDefault(); card.classList.remove("over"); read(e.dataTransfer.files[0]); });
  });
  $("#use-sample").addEventListener("click", async () => {
    try {
      const s = await api("/api/sample");
      setSlot("session", s.session, "sample-session.jsonl");
      setSlot("notice", s.notice, "notice.yaml");
      setSlot("identity", s.identity, "identity.yaml");
      toast("Sample files loaded: a recorded run of the buggy Bazaarly build.");
    } catch (e) { toast(e.message); }
  });
  $("#analyze-btn").addEventListener("click", analyzeUpload);
}

async function analyzeUpload() {
  const err = $("#analyze-error");
  err.innerHTML = "";
  if (!Up.files.session || !Up.files.notice) {
    err.innerHTML = `<div class="error-box">Add a session file and a consent notice first, or use the sample files.</div>`;
    return;
  }
  const btn = $("#analyze-btn");
  btn.disabled = true; btn.classList.add("loading"); btn.textContent = "Analysing…";
  try {
    const { report } = await api("/api/analyze", { method: "POST", body: {
      session: Up.files.session, notice: Up.files.notice, identity: Up.files.identity,
      child_user: $("#opt-child").checked, marker_skew: Number($("#opt-skew").value || 0),
    } });
    $("#analyze-stage").innerHTML = "";
    const node = renderResults($("#analyze-results"), report, {
      label: Up.names.session || "Uploaded session",
      actions: [{ label: "Replay this session", primary: true, onClick: () => replay(report) }],
    });
    node.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    err.innerHTML = `<div class="error-box">${esc(e.message)}</div>`;
  } finally {
    btn.disabled = false; btn.classList.remove("loading"); btn.textContent = "Analyze session";
  }
}

function applyConsent(state, m) {
  const next = { ...state };
  if (m.event === "consent") {
    for (const [k, v] of Object.entries(m.purposes || {})) {
      if (!(k in next)) continue;
      if (v) next[k] = "granted";
      else if (next[k] === "granted") next[k] = "withdrawn";
      else if (next[k] !== "withdrawn") next[k] = "denied";
    }
  } else if (m.event === "withdraw") {
    const ids = !m.purposes || m.purposes === "all" ? Object.keys(next) : m.purposes;
    for (const k of ids) next[k] = next[k] === "granted" ? "withdrawn" : next[k] === "unset" ? "denied" : next[k];
  }
  return next;
}

function markerTitle(m) {
  if (m.event === "consent") return "User " + Object.entries(m.purposes || {}).map(([k, v]) => `${v ? "grants" : "refuses"} ${k}`).join(", ");
  if (m.event === "withdraw") return "User withdraws consent";
  return m.label || "Note";
}

function replay(r) {
  Up.timers.forEach(clearTimeout);
  Up.timers = [];
  const host = $("#analyze-stage");
  if (!Up.stage) Up.stage = new Stage(host, { replay: true });
  const stage = Up.stage;
  const consentIds = r.purposes.filter(p => p.legal_basis === "consent").map(p => p.id);
  const steps = r.markers.map((m, i) => ({ index: i + 1, title: markerTitle(m), say: "", visible: true }));
  stage.reset({
    app: r.app, steps, consent_purposes: consentIds, purposes: r.purposes, recipients: {},
    consent: Object.fromEntries(consentIds.map(id => [id, "unset"])), score: 100, grade: "A",
  });
  stage.setStatus("running", "Replaying");
  stage.setNow("Session starts", "Replaying the recorded requests against the consent timeline.", "");
  host.scrollIntoView({ behavior: "smooth", block: "start" });

  const real = Math.max(r.ended - r.started, 0.1);
  const target = Math.min(Math.max(real, 10), 24);
  const k = (target * 1000) / real;
  let consent = Object.fromEntries(consentIds.map(id => [id, "unset"]));
  const seen = new Set();
  const events = [
    ...r.markers.map((m, i) => ({ ts: m.ts, kind: "marker", m, i })),
    ...r.requests.map(v => ({ ts: v.ts, kind: "verdict", v })),
  ].sort((a, b) => a.ts - b.ts || (a.kind === "marker" ? -1 : 1));

  for (const ev of events) {
    Up.timers.push(setTimeout(() => {
      if (ev.kind === "marker") {
        consent = applyConsent(consent, ev.m);
        stage.stepStarted(ev.i + 1);
        stage.marker({ ...ev.m, consent, phase: "" });
        return;
      }
      const v = ev.v;
      const touched = r.findings.filter(f => f.request_indexes.includes(v.index)).map(f => {
        seen.add(`${f.rule}|${f.recipient_id}`);
        return { ...f, count: f.request_indexes.filter(i => i <= v.index).length };
      });
      const active = r.findings.filter(f => seen.has(`${f.rule}|${f.recipient_id}`));
      const score = Math.max(0, 100 - active.reduce((s, f) => s + (PENALTY[f.severity] || 0), 0));
      stage.verdict({ verdict: v, findings: touched, score, grade: gradeFor(score) });
    }, (ev.ts - r.started) * k + 300));
  }
  Up.timers.push(setTimeout(() => {
    stage.finishProgress();
    stage.setStatus("done", "Replay finished");
    stage.setNow(`Replay finished: grade ${r.grade}`, `${r.findings.length} finding${r.findings.length === 1 ? "" : "s"}. The full record is below.`, "");
  }, real * k + 1200));
}

// ---------------------------------------------------------------- boot

async function boot() {
  const loader = startLoader();
  spotlight();
  ripples();
  scrollProgress();
  Sim.bind();
  bindUploads();
  route();
  try {
    INFO = await api("/api/info");
    renderRules(INFO.rules);
    if (INFO.running && location.hash.includes("simulate")) {
      Sim.ensure();
      Sim.watch(INFO.running, "buggy");
      toast("A simulation is already running. You are watching it live.");
    }
  } catch {
    toast("The ConsentProof server is not reachable. Start it with: consentproof serve", 8000);
  }
  await loader.done();
  moveNavIndicator();
}

boot();
