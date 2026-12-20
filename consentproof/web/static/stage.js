// The live stage: narration, phone screen, consent chips, network map,
// event feed, score gauge and findings. Used by the live simulation and by
// the replay of an uploaded session.

import { CAT_COLOR, CAT_LABEL, SEV_COLOR, SEV_RANK, el, esc, shortName, shortUrl, tween } from "./util.js";
import { typeInto } from "./fx.js";

const W = 480, H = 440;
const APP = { x: 58, y: H / 2 };
const NODE_X = 300;
const CIRC = 2 * Math.PI * 50;
const STATE_TEXT = { unset: "undecided", granted: "granted", denied: "refused", withdrawn: "withdrawn" };

const TEMPLATE = `
<div class="now" aria-live="polite">
  <div class="now-top"><span class="live idle"><i></i><span class="status">Ready</span></span><span class="stepno"></span></div>
  <div class="now-body"><h2 class="title">Press start to begin</h2>
    <p class="say">Each step of the user's journey appears here, with what ConsentProof sees as it happens.</p></div>
  <div class="catches"></div>
  <div class="progress"></div>
</div>
<div class="stage">
  <div class="phone-col">
    <div class="phone"><div class="screen">
      <div class="placeholder idle"><div class="ph-spin"></div><span class="ph-text">The app appears here when the simulation starts.</span></div>
      <img class="a" alt="Live view of the app under test" style="opacity:0"><img class="b" alt="" style="opacity:0">
    </div></div>
    <div class="phone-caption">Live view of the app under test</div>
  </div>
  <div class="center-col">
    <div class="card">
      <div class="card-title"><span>Consent and network</span></div>
      <div class="phase"></div>
      <div class="consent-bar"></div>
      <div class="netmap"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Requests flowing from the app to each recipient">
        <defs>
          <filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
          <linearGradient id="brandStroke" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#38bdf8"/><stop offset=".6" stop-color="#a78bfa"/><stop offset="1" stop-color="#f472d0"/></linearGradient>
        </defs>
        <g class="edges"></g>
        <g class="app-node" transform="translate(${APP.x} ${APP.y})">
          <rect class="ring" x="-32" y="-52" width="64" height="104" rx="16"/>
          <rect x="-30" y="-50" width="60" height="100" rx="14"/>
          <rect x="-18" y="-34" width="36" height="6" rx="3" fill="#2a3556"/>
          <rect x="-18" y="-22" width="24" height="5" rx="2.5" fill="#2a3556"/>
          <rect x="-18" y="-8" width="36" height="22" rx="5" fill="#1f2a48"/>
          <rect x="-18" y="20" width="36" height="14" rx="7" fill="url(#brandStroke)" opacity=".85"/>
          <text class="app-label" y="72">App</text>
        </g>
        <g class="nodes"></g>
        <g class="packets"></g>
        <g class="tags"></g>
      </svg></div>
      <div class="map-legend">
        <span><i style="background:#ff4d6d"></i>Breaks consent</span>
        <span><i style="background:#2ee6a6"></i>Personal data, allowed</span>
        <span><i style="background:#6b7a99"></i>No personal data</span>
        <span><i style="background:transparent;border:1.5px dashed #97a3c0"></i>Not in the notice</span>
      </div>
    </div>
    <div class="card" style="margin-top:18px">
      <div class="card-title"><span>What just happened</span><span class="feed-count"></span></div>
      <ul class="feed"><li class="empty-li" style="border:0;background:none"><span class="empty">Requests and consent events will stream in here.</span></li></ul>
    </div>
  </div>
  <div class="side-col">
    <div class="card">
      <div class="card-title"><span>Consent integrity</span></div>
      <div class="score-card">
        <div class="gauge"><svg viewBox="0 0 120 120"><circle class="track" cx="60" cy="60" r="50"/>
          <circle class="bar" cx="60" cy="60" r="50" stroke-dasharray="${CIRC}" stroke-dashoffset="0"/></svg>
          <div class="val"><div><b class="score">100</b><span>OUT OF 100</span></div></div></div>
        <div><span class="grade-pill g-A">A</span><div class="counts"></div></div>
      </div>
      <div class="card-title" style="margin-top:18px"><span>Findings</span><span class="fcount">0</span></div>
      <div class="findings-live"><div class="empty">No findings yet. They appear the moment a request breaks consent.</div></div>
    </div>
  </div>
</div>`;

function bezier(p0, p1, p2, p3, t) {
  const u = 1 - t;
  return {
    x: u * u * u * p0.x + 3 * u * u * t * p1.x + 3 * u * t * t * p2.x + t * t * t * p3.x,
    y: u * u * u * p0.y + 3 * u * u * t * p1.y + 3 * u * t * t * p2.y + t * t * t * p3.y,
  };
}

function svg(tag, attrs = {}) {
  const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  return n;
}

export class Stage {
  constructor(root, { replay = false } = {}) {
    this.root = root;
    root.innerHTML = TEMPLATE;
    const q = (s) => root.querySelector(s);
    this.ui = {
      live: q(".live"), status: q(".status"), stepno: q(".stepno"), body: q(".now-body"),
      catches: q(".catches"), progress: q(".progress"), stage: q(".stage"),
      screen: q(".screen"), imgs: [q("img.a"), q("img.b")], placeholder: q(".placeholder"),
      consent: q(".consent-bar"), phase: q(".phase"), edges: q(".edges"), nodes: q(".nodes"),
      packets: q(".packets"), tags: q(".tags"), app: q(".app-node"), appLabel: q(".app-label"),
      feed: q(".feed"), feedCount: q(".feed-count"), score: q(".score"), bar: q(".gauge .bar"),
      grade: q(".grade-pill"), counts: q(".counts"), findings: q(".findings-live"), fcount: q(".fcount"),
    };
    if (replay) this.ui.stage.classList.add("replay");
    this.replay = replay;
    this.imgIdx = 0;
    this.renderCounts();
  }

  // ------------------------------------------------------------------ setup

  reset(info) {
    this.info = info;
    this.t0 = null;
    this.nodes = new Map();
    this.findings = new Map();
    this.feedN = 0;
    this.scoreNow = 100;
    this.steps = (info.steps || []).filter(s => s.visible);
    this.ui.appLabel.textContent = info.app || "App";
    this.ui.nodes.innerHTML = ""; this.ui.edges.innerHTML = ""; this.ui.packets.innerHTML = ""; this.ui.tags.innerHTML = "";
    this.ui.feed.innerHTML = `<li style="border:0;background:none"><span class="empty">Requests and consent events will stream in here.</span></li>`;
    this.ui.findings.innerHTML = `<div class="empty">No findings yet. They appear the moment a request breaks consent.</div>`;
    this.ui.fcount.textContent = "0";
    this.ui.feedCount.textContent = "";
    this.ui.catches.innerHTML = "";
    this.ui.progress.innerHTML = this.steps.map(s => `<span title="${esc(s.title)}" data-i="${s.index}"></span>`).join("");
    this.ui.imgs.forEach(i => { i.style.opacity = 0; i.removeAttribute("src"); });
    this.ui.placeholder.style.display = "";
    this.ui.placeholder.classList.toggle("idle", !(info.steps || []).length);
    this.ui.placeholder.querySelector(".ph-text").textContent = (info.steps || []).length
      ? "Launching Chromium and opening the app…" : "The app appears here when the simulation starts.";
    this.setScore(info.score ?? 100, info.grade ?? "A", true);
    this.renderConsent(info.consent || {}, info.consent_purposes || [], info.phase || "");
    this.addNode("first_party", `${info.app || "App"} servers`, "first_party", true, true);
    for (const [rid, r] of Object.entries(info.recipients || {})) this.addNode(rid, r.name, r.category, true, true);
    this.renderCounts();
    this.setNow("Getting ready", this.replay ? "Replaying the recorded session." : "Launching a headless browser with the app.", "");
  }

  setStatus(kind, text) {
    this.ui.live.className = `live ${kind === "running" ? "" : kind}`;
    this.ui.stage.classList.toggle("running", kind === "running");
    this.root.querySelector(".now").classList.toggle("busy", kind === "running");
    this.ui.status.textContent = text;
  }

  setNow(title, say, stepno) {
    this.ui.body.innerHTML = `<h2 class="title swap"></h2><p class="say swap">${esc(say || "")}</p>`;
    typeInto(this.ui.body.querySelector("h2"), title);
    this.ui.stepno.textContent = stepno || "";
  }

  rel(ts) {
    if (this.t0 == null) this.t0 = ts;
    return `+${Math.max(0, ts - this.t0).toFixed(1)}s`;
  }

  // ------------------------------------------------------------------ steps

  stepStarted(index) {
    if (index === 0) {
      this.setNow("Opening the app", "The browser loads the app's first screen.", "");
      return;
    }
    const pos = this.steps.findIndex(s => s.index === index);
    if (pos < 0) return;
    const s = this.steps[pos];
    this.setNow(s.title, s.say, `Step ${pos + 1} of ${this.steps.length}`);
    this.ui.catches.innerHTML = "";
    [...this.ui.progress.children].forEach((seg, i) => {
      seg.className = i < pos ? "done" : i === pos ? "active" : "";
    });
  }

  finishProgress() {
    [...this.ui.progress.children].forEach(seg => (seg.className = "done"));
  }

  screenshot(e) {
    const next = this.ui.imgs[1 - this.imgIdx];
    const cur = this.ui.imgs[this.imgIdx];
    next.onload = () => {
      next.style.opacity = 1;
      cur.style.opacity = 0;
      this.ui.placeholder.style.display = "none";
      this.imgIdx = 1 - this.imgIdx;
      if (e.tap) {
        const t = el(`<div class="tap" style="left:${e.tap.x * 100}%;top:calc(28px + ${e.tap.y} * (100% - 28px))"></div>`);
        this.ui.screen.appendChild(t);
        setTimeout(() => t.remove(), 1100);
      }
    };
    next.src = e.image;
  }

  // ------------------------------------------------------------------ consent

  renderConsent(consent, ids, phase, flash = []) {
    this.ui.consent.innerHTML = ids.map(id => {
      const st = consent[id] || "unset";
      const title = (this.info.purposes || []).find(p => p.id === id)?.title || id;
      return `<span class="chip ${st} ${flash.includes(id) ? "flash" : ""}" title="${esc(title)}"><i></i>${esc(id)} <em>${STATE_TEXT[st] || st}</em></span>`;
    }).join("") || `<span class="empty">No consent-based purposes in the notice.</span>`;
    this.ui.phase.textContent = phase || "";
  }

  marker(e) {
    const prev = this.consentNow || {};
    const consent = e.consent || prev;
    const changed = Object.keys(consent).filter(k => consent[k] !== prev[k]);
    this.consentNow = consent;
    this.renderConsent(consent, this.info.consent_purposes || [], e.phase, changed);
    let text;
    if (e.event === "consent") {
      text = "Consent recorded: " + Object.entries(e.purposes || {}).map(([k, v]) => `${k} ${v ? "granted" : "refused"}`).join(", ");
    } else if (e.event === "withdraw") {
      text = "User withdrew consent. From now on, SDKs must stop.";
    } else {
      text = e.label || "Note";
    }
    this.feedItem(`marker ${e.event}`, text, `${this.rel(e.ts)} · ${e.event}`);
    if (e.score != null) this.setScore(e.score, e.grade);
  }

  // ------------------------------------------------------------------ network

  addNode(id, name, category, declared, dim = false) {
    if (this.nodes.has(id)) return this.nodes.get(id);
    const [abbr, label] = shortName(id, name);
    const cat = category || "unknown";
    const g = svg("g", { class: `node${declared ? "" : " undeclared"}`, style: `--cat:${CAT_COLOR[cat] || CAT_COLOR.unknown}` });
    const inner = svg("g", { class: "pop" });
    inner.append(
      svg("circle", { class: "halo", r: 30 }),
      svg("circle", { class: "core", r: 22 }),
    );
    const t = svg("text", { class: "abbr" }); t.textContent = abbr;
    const nm = svg("text", { class: "name", x: 30, y: -6 }); nm.textContent = label;
    const sub = svg("text", { class: "sub", x: 30, y: 10 });
    sub.textContent = (CAT_LABEL[cat] || cat) + (declared ? "" : " · not in notice");
    const cnt = svg("text", { x: 30, y: 26 });
    const ok = svg("tspan", { class: "cnt-ok" }); const bad = svg("tspan", { class: "cnt-bad", dx: 8 });
    cnt.append(ok, bad);
    inner.append(t, nm, sub, cnt);
    g.appendChild(inner);
    if (dim) g.style.opacity = 0.45;
    this.ui.nodes.appendChild(g);
    const edge = svg("path", { class: "edge" });
    this.ui.edges.appendChild(edge);
    const node = { id, g, edge, ok: 0, bad: 0, okEl: ok, badEl: bad, x: NODE_X, y: H / 2 };
    this.nodes.set(id, node);
    this.layout();
    return node;
  }

  layout() {
    const list = [...this.nodes.values()];
    const top = 34, bottom = H - 34;
    const gap = (bottom - top) / Math.max(list.length, 1);
    list.forEach((n, i) => {
      n.x = NODE_X; n.y = top + gap * (i + 0.5);
      n.g.style.transform = `translate(${n.x}px, ${n.y}px)`;
      n.edge.setAttribute("d", this.edgePath(n));
    });
  }

  edgePath(n) {
    const [p0, p1, p2, p3] = this.ctrl(n);
    return `M${p0.x} ${p0.y} C ${p1.x} ${p1.y}, ${p2.x} ${p2.y}, ${p3.x} ${p3.y}`;
  }

  ctrl(n) {
    const p0 = { x: APP.x + 32, y: APP.y };
    const p3 = { x: n.x - 26, y: n.y };
    return [p0, { x: p0.x + 100, y: p0.y }, { x: p3.x - 100, y: p3.y }, p3];
  }

  sendPacket(node, color, onArrive) {
    this.ui.app.classList.remove("send"); void this.ui.app.getBBox(); this.ui.app.classList.add("send");
    const c = svg("circle", { class: "packet", r: 6, fill: color });
    this.ui.packets.appendChild(c);
    const pts = this.ctrl(node);
    const dur = 950, start = performance.now();
    const step = (now) => {
      const k = Math.min(1, (now - start) / dur);
      const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      const p = bezier(...pts, e);
      c.setAttribute("cx", p.x); c.setAttribute("cy", p.y);
      if (k < 1) requestAnimationFrame(step);
      else { c.remove(); onArrive(); }
    };
    requestAnimationFrame(step);
  }

  floatTag(node, text, color) {
    const t = svg("text", { class: "float-tag", x: node.x - 34, y: node.y - 18, "text-anchor": "end", fill: color });
    t.textContent = text;
    this.ui.tags.appendChild(t);
    setTimeout(() => t.remove(), 1700);
  }

  // ------------------------------------------------------------------ verdicts

  verdict(e) {
    const v = e.verdict;
    const id = v.party === "first_party" ? "first_party" : v.recipient_id;
    const node = this.addNode(id, v.party === "first_party" ? `${this.info.app} servers` : v.recipient_name,
      v.party === "first_party" ? "first_party" : v.category, v.party === "first_party" || v.declared);
    node.g.style.opacity = 1;
    const bad = v.status === "violation";
    const color = bad ? (SEV_COLOR[v.worst] || SEV_COLOR.critical) : v.status === "allowed" ? "#2ee6a6" : "#6b7a99";
    this.sendPacket(node, color, () => {
      if (bad && v.worst === "critical") {
        this.ui.stage.classList.remove("alarm"); void this.ui.stage.offsetWidth; this.ui.stage.classList.add("alarm");
      }
      if (bad) node.bad++; else node.ok++;
      node.okEl.textContent = node.ok ? `✓ ${node.ok}` : "";
      node.badEl.textContent = node.bad ? `✕ ${node.bad}` : "";
      node.g.classList.remove("hit-ok", "hit-bad"); void node.g.getBBox();
      node.g.classList.add(bad ? "hit-bad" : "hit-ok");
      if (bad) node.edge.setAttribute("class", "edge bad");
      else if (v.status === "allowed" && !node.edge.classList.contains("bad")) node.edge.setAttribute("class", "edge good");
      if (v.data && v.data.length) {
        const tag = v.data.slice(0, 2).map(d => d.label.split(" ")[0] + (["md5", "sha1", "sha256"].includes(d.encoding) ? ` (${d.encoding})` : "")).join(", ");
        this.floatTag(node, tag, color);
      }
    });

    if (v.party !== "first_party") {
      const cls = bad ? `violation ${v.worst}` : v.status;
      const rules = v.rules && v.rules.length ? ` · ${v.rules.join(", ")}` : "";
      this.feedItem(cls, v.explanation, `${this.rel(v.ts)} · ${v.method} ${shortUrl(v.url, 42)}${rules}`);
      if (bad || v.status === "allowed") this.catch(v);
    } else {
      this.rel(v.ts);
    }
    for (const f of e.findings || []) this.upsertFinding(f);
    if (e.consent) this.consentNow = e.consent;
    if (e.score != null) this.setScore(e.score, e.grade);
  }

  catch(v) {
    const bad = v.status === "violation";
    const rule = (v.rules || []).filter(r => r !== "CP-008")[0] || "";
    const item = el(`<div class="catch ${bad ? v.worst : "ok"}"><span class="ico">${bad ? "!" : "✓"}</span>
      <div>${esc(v.explanation)}${rule ? `<code>${rule}</code>` : ""}</div></div>`);
    this.ui.catches.appendChild(item);
    while (this.ui.catches.children.length > 3) this.ui.catches.firstElementChild.remove();
  }

  feedItem(cls, text, meta) {
    const empty = this.ui.feed.querySelector(".empty");
    if (empty) empty.parentElement.remove();
    const li = el(`<li class="${cls}"><span class="dot"></span><div><p>${esc(text)}</p><small>${esc(meta)}</small></div></li>`);
    this.ui.feed.prepend(li);
    while (this.ui.feed.children.length > 80) this.ui.feed.lastElementChild.remove();
    this.feedN++;
    this.ui.feedCount.textContent = `${this.feedN} events`;
  }

  // ------------------------------------------------------------------ findings and score

  upsertFinding(f) {
    const key = `${f.rule}|${f.recipient_id}`;
    const html = `<div class="top"><span class="sev-badge">${f.severity}</span><code>${f.rule}</code>
      <span class="count">${f.count} request${f.count === 1 ? "" : "s"}</span></div>
      <h4>${esc(f.title)}</h4><p><b>${esc(f.recipient_name)}</b> · ${esc(f.data_label || "")}</p>`;
    let card = this.findings.get(key);
    if (!card) {
      const empty = this.ui.findings.querySelector(".empty");
      if (empty) empty.remove();
      card = el(`<div class="fcard" data-rank="${SEV_RANK[f.severity]}" style="--sev:${SEV_COLOR[f.severity]}">${html}</div>`);
      const after = [...this.ui.findings.children].find(c => Number(c.dataset.rank) < SEV_RANK[f.severity]);
      this.ui.findings.insertBefore(card, after || null);
      this.findings.set(key, card);
    } else {
      card.innerHTML = html;
      card.dataset.rank = SEV_RANK[f.severity];
      card.style.setProperty("--sev", SEV_COLOR[f.severity]);
      card.classList.remove("bump"); void card.offsetWidth; card.classList.add("bump");
    }
    card.dataset.sev = f.severity;
    this.ui.fcount.textContent = String(this.findings.size);
    this.renderCounts();
  }

  renderCounts() {
    const c = { critical: 0, high: 0, medium: 0, low: 0 };
    for (const card of (this.findings || new Map()).values()) c[card.dataset.sev] = (c[card.dataset.sev] || 0) + 1;
    this.ui.counts.innerHTML = `<span><b style="color:${SEV_COLOR.critical}">${c.critical}</b> critical</span>
      <span><b style="color:${SEV_COLOR.high}">${c.high}</b> high</span>
      <span><b style="color:${SEV_COLOR.medium}">${c.medium}</b> medium</span>
      <span><b>${c.low}</b> low</span>`;
  }

  setScore(score, grade, instant = false) {
    const from = this.scoreNow ?? 100;
    this.scoreNow = score;
    const color = { A: "#19b67f", B: "#7cc23a", C: "#d9a520", D: "#f07b2a", F: "#e5384f" }[grade] || "#19b67f";
    this.ui.bar.style.stroke = color;
    this.ui.bar.style.strokeDashoffset = String(CIRC * (1 - score / 100));
    const changed = this.ui.grade.textContent !== grade;
    this.ui.grade.className = `grade-pill g-${grade}`;
    if (changed && !instant) { void this.ui.grade.offsetWidth; this.ui.grade.classList.add("pop"); }
    if (score < from && !instant) {
      const g = this.root.querySelector(".gauge");
      g.classList.remove("hit"); void g.offsetWidth; g.classList.add("hit");
    }
    this.ui.grade.textContent = grade;
    if (instant) this.ui.score.textContent = String(score);
    else tween(from, score, 900, (x) => (this.ui.score.textContent = String(Math.round(x))));
  }
}
