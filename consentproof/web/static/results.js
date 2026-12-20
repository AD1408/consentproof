// Results view shown when a simulation ends or an upload is analysed.

import { SEV_COLOR, esc, el, shortName, shortUrl } from "./util.js";

const GRADE_GLOW = { A: "rgba(46,230,166,.28)", B: "rgba(124,194,58,.28)", C: "rgba(217,165,32,.28)", D: "rgba(240,123,42,.28)", F: "rgba(255,77,109,.3)" };

function headline(r) {
  const n = r.findings.length;
  if (!n) return ["Consent respected", "Every third-party request matched the consent the user gave and the notice."];
  const crit = r.counts.critical;
  const bad = r.requests.filter(v => v.status === "violation").length;
  const third = r.requests.filter(v => v.party !== "first_party").length;
  return [
    `${n} finding${n === 1 ? "" : "s"}${crit ? `, ${crit} critical` : ""}`,
    `${bad} of ${third} third-party requests broke the consent the user gave.`,
  ];
}

function timelineSvg(r) {
  const lanes = [];
  const seen = new Set();
  for (const v of r.requests) {
    const id = v.party === "first_party" ? "first_party" : v.recipient_id;
    if (!seen.has(id)) { seen.add(id); lanes.push([id, v.party === "first_party" ? "Your servers" : shortName(id, v.recipient_name)[1]]); }
  }
  lanes.sort((a, b) => (a[0] === "first_party" ? -1 : b[0] === "first_party" ? 1 : 0));
  const Wd = 1100, left = 170, right = 20, top = 58, lane = 30;
  const Ht = top + lane * Math.max(lanes.length, 1) + 30;
  const span = Math.max(r.ended - r.started, 0.001);
  const x = (ts) => left + ((ts - r.started) / span) * (Wd - left - right);
  const fills = { none: "rgba(255,159,67,.08)", partial: "rgba(91,140,255,.1)", full: "rgba(46,230,166,.08)", withdrawn: "rgba(180,140,255,.1)" };
  let s = `<svg viewBox="0 0 ${Wd} ${Ht}" class="timeline-svg" role="img" aria-label="Requests over time by recipient">`;
  for (const p of r.phases) {
    const x0 = x(p.start), x1 = Math.max(x(p.end), x0 + 1);
    s += `<rect x="${x0}" y="${top - 20}" width="${x1 - x0}" height="${lane * lanes.length + 20}" fill="${fills[p.kind] || "transparent"}"/>`;
    if (x1 - x0 > 80) s += `<text x="${x0 + 6}" y="${top - 6}" font-size="11" fill="#97a3c0">${esc(p.label.length * 6 > x1 - x0 ? p.label.slice(0, Math.floor((x1 - x0) / 6.2)) + "…" : p.label)}</text>`;
  }
  lanes.forEach(([, name], i) => {
    const y = top + i * lane;
    s += `<line x1="${left}" x2="${Wd - right}" y1="${y + lane}" y2="${y + lane}" stroke="rgba(148,163,199,.12)"/>`;
    s += `<text x="${left - 10}" y="${y + lane / 2 + 4}" font-size="12" text-anchor="end" fill="#e9eefa">${esc(name)}</text>`;
  });
  r.markers.forEach((m, j) => {
    if (m.event === "note") return;
    const mx = x(m.ts);
    const color = m.event === "withdraw" ? "#b48cff" : "#5b8cff";
    const label = m.event === "withdraw" ? "Withdraw" : "Consent: " + Object.entries(m.purposes || {}).map(([k, v]) => `${k} ${v ? "yes" : "no"}`).join(", ");
    s += `<line x1="${mx}" x2="${mx}" y1="14" y2="${top + lane * lanes.length}" stroke="${color}" stroke-dasharray="3 3"/>`;
    s += `<text x="${mx + 4}" y="${12 + (j % 2) * 14}" font-size="11" font-weight="700" fill="${color}">${esc(label)}</text>`;
  });
  const idx = Object.fromEntries(lanes.map(([id], i) => [id, i]));
  for (const v of r.requests) {
    const id = v.party === "first_party" ? "first_party" : v.recipient_id;
    const cy = top + idx[id] * lane + lane / 2;
    const fill = v.status === "violation" ? SEV_COLOR[v.worst] || SEV_COLOR.critical : v.status === "allowed" ? "#2ee6a6" : "#6b7a99";
    const rr = v.status === "violation" ? 6 : 4.5;
    s += `<circle cx="${x(v.ts)}" cy="${cy}" r="${rr}" fill="${fill}" stroke="#0b1224" stroke-width="1.5"><title>${esc(v.explanation || v.url)}</title></circle>`;
  }
  for (let k = 0; k <= 6; k++) {
    s += `<text x="${left + (Wd - left - right) * k / 6}" y="${Ht - 8}" font-size="11" fill="#6b7896" text-anchor="middle">${(span * k / 6).toFixed(1)}s</text>`;
  }
  return s + "</svg>";
}

function findingsHtml(r) {
  if (!r.findings.length) return `<div class="ok-banner">No consent violations found in this session.</div>`;
  return r.findings.map((f, i) => `
    <details class="acc" style="--sev:${SEV_COLOR[f.severity]}" ${i === 0 ? "open" : ""}>
      <summary><span class="sev-badge" style="--sev:${SEV_COLOR[f.severity]}">${f.severity}</span>
        <span class="t">${esc(f.title)}</span><code class="mono" style="color:#6b7896">${f.rule}</code>
        <span class="r">${esc(f.recipient_name)}<br>${f.count} request${f.count === 1 ? "" : "s"}</span><span class="chev">›</span></summary>
      <div class="acc-body">
        <div class="kv">
          <div>Recipient</div><div><b>${esc(f.recipient_name)}</b> (${esc(f.recipient_category)})</div>
          <div>Data</div><div>${esc(f.data_label)}</div>
          <div>First seen</div><div>+${(f.first_ts - r.started).toFixed(1)}s</div>
          <div>DPDP Act</div><div>${esc(f.dpdp)}</div>
        </div>
        <div class="tbl-wrap"><table class="t">
          <tr><th>Time</th><th>Request</th><th>Data</th><th>Field</th><th>Form</th><th>Value</th><th>Consent at that moment</th></tr>
          ${f.evidence.map(e => `<tr><td>+${(e.ts - r.started).toFixed(1)}s</td><td class="mono">${esc(e.method)} ${esc(shortUrl(e.url, 46))}</td>
            <td>${esc(e.data)}</td><td class="mono">${esc(e.field || "—")}</td><td>${esc(e.encoding || "—")}</td><td class="mono">${esc(e.sample || "—")}</td>
            <td>${Object.entries(e.consent_state).map(([k, s]) => `<span class="tag">${esc(k)}: ${esc(s)}</span>`).join("")}</td></tr>`).join("")}
        </table></div>
        <div class="fix"><b>Fix.</b> ${esc(f.fix)}${f.sdk_tip ? `<br><b>${esc(f.recipient_name)}.</b> ${esc(f.sdk_tip)}` : ""}</div>
      </div>
    </details>`).join("");
}

function coverageHtml(r) {
  return `<div class="tbl-wrap"><table class="t">
    <tr><th>Recipient</th><th>In notice</th><th>Purposes</th><th>Declared data</th><th>Data observed</th><th>Requests</th></tr>
    ${r.coverage.map(c => `<tr><td><b>${esc(c.recipient_name)}</b></td>
      <td>${c.declared ? '<span class="tag ok">Yes</span>' : '<span class="tag bad">No</span>'}</td>
      <td>${c.purposes.map(p => `<span class="tag">${esc(p)}</span>`).join("") || "—"}</td>
      <td>${c.declared_data.map(d => `<span class="tag">${esc(d)}</span>`).join("") || "—"}</td>
      <td>${c.observed.map(d => `<span class="tag ${c.undeclared_data.includes(d) ? "bad" : "ok"}">${esc(d)}</span>`).join("") || "—"}</td>
      <td>${c.requests}</td></tr>`).join("")}
  </table></div>`;
}

function requestsHtml(r) {
  return `<div class="tbl-wrap"><table class="t">
    <tr><th>Time</th><th>Recipient</th><th>Request</th><th>Personal data</th><th>Result</th></tr>
    ${r.requests.map(v => `<tr><td>+${(v.ts - r.started).toFixed(1)}s</td><td>${esc(v.recipient_name)}</td>
      <td class="mono">${esc(v.method)} ${esc(shortUrl(v.url, 50))}</td>
      <td>${v.data.map(d => `<span class="tag">${esc(d.category)}${["md5", "sha1", "sha256"].includes(d.encoding) ? ` (${d.encoding})` : ""}</span>`).join("") || "—"}</td>
      <td>${v.status === "violation" ? `<span class="tag bad">${esc(v.rules.join(", "))}</span>` : v.status === "allowed" ? '<span class="tag ok">allowed</span>' : esc(v.status.replace("_", " "))}</td></tr>`).join("")}
  </table></div>`;
}

export function renderResults(container, r, opts = {}) {
  const [title, sentence] = headline(r);
  const compare = opts.compare;
  const node = el(`<div class="results">
    <div class="results-hero" style="--glow:${GRADE_GLOW[r.grade]}">
      <div class="big-grade g-${r.grade}">${r.grade}</div>
      <div>
        <div class="kicker">${esc(opts.label || "Result")}</div>
        <h2>${esc(title)}</h2>
        <p>${esc(sentence)} Score ${r.score}/100 · ${r.counts.critical} critical · ${r.counts.high} high · ${r.counts.medium} medium · ${r.counts.low} low.</p>
        ${compare ? `<div class="compare"><span>Buggy build <span class="grade-pill g-${compare.buggy.grade}" style="width:30px;height:30px;font-size:15px;vertical-align:middle">${compare.buggy.grade}</span> ${compare.buggy.score}</span>
          <span class="arrow">→</span><span>Fixed build <span class="grade-pill g-${compare.fixed.grade}" style="width:30px;height:30px;font-size:15px;vertical-align:middle">${compare.fixed.grade}</span> ${compare.fixed.score}</span></div>` : ""}
      </div>
      <div class="results-actions"></div>
    </div>
    <div class="tabs" role="tablist">
      <button class="on" data-tab="findings">Findings (${r.findings.length})</button>
      <button data-tab="timeline">Timeline</button>
      <button data-tab="coverage">Notice coverage</button>
      <button data-tab="requests">All requests (${r.requests.length})</button>
    </div>
    <div class="tab-panel on" data-panel="findings">${findingsHtml(r)}</div>
    <div class="tab-panel" data-panel="timeline">${timelineSvg(r)}
      <p style="color:#6b7896;font-size:13px">Bands show the consent state over time. Hover a dot to see what that request did.</p></div>
    <div class="tab-panel" data-panel="coverage">${coverageHtml(r)}</div>
    <div class="tab-panel" data-panel="requests">${requestsHtml(r)}</div>
  </div>`);
  const actions = node.querySelector(".results-actions");
  for (const a of opts.actions || []) {
    const b = el(`<button class="btn ${a.primary ? "btn-primary" : "btn-ghost"} btn-sm">${esc(a.label)}</button>`);
    b.onclick = a.onClick;
    actions.appendChild(b);
  }
  const dl = el(`<button class="btn btn-ghost btn-sm">Download findings (JSON)</button>`);
  dl.onclick = () => {
    const blob = new Blob([JSON.stringify(r, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `consentproof-${(opts.label || "results").toLowerCase().replace(/\W+/g, "-")}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  actions.appendChild(dl);
  node.querySelectorAll(".tabs button").forEach(b => b.addEventListener("click", () => {
    node.querySelectorAll(".tabs button").forEach(x => x.classList.toggle("on", x === b));
    node.querySelectorAll(".tab-panel").forEach(p => p.classList.toggle("on", p.dataset.panel === b.dataset.tab));
  }));
  container.innerHTML = "";
  container.appendChild(node);
  return node;
}
