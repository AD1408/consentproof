"""Render a Report as a self-contained HTML file, a JSON file or a Markdown summary."""

from __future__ import annotations

import datetime as dt
import json
from html import escape
from importlib import resources
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, select_autoescape

from ..analyze import RULES, Report

SEV_COLOR = {
    "critical": "#b42318", "high": "#e8590c", "medium": "#b7791f", "low": "#6b7280",
}
STATUS_COLOR = {"allowed": "#2f9e44", "no_data": "#adb5bd", "first_party": "#cbd5e1"}
PHASE_FILL = {"none": "#fff4e0", "partial": "#e8f1ff", "full": "#e7f6ec", "withdrawn": "#eef0f3"}


def _short_url(url: str, n: int = 70) -> str:
    p = urlsplit(url)
    s = p.netloc + p.path
    return s if len(s) <= n else s[: n - 1] + "…"


def timeline_svg(report: Report, width: int = 1100) -> str:
    left, right, top, lane_h, axis_h = 210, 20, 64, 30, 26
    lanes: list[tuple[str, str]] = []
    seen: set[str] = set()
    for v in report.requests:
        key = v.recipient_id
        if key not in seen:
            seen.add(key)
            lanes.append((key, "First party (your servers)" if v.party == "first_party" else v.recipient_name))
    lanes.sort(key=lambda l: l[0] != "first_party")
    if not lanes:
        lanes = [("none", "No requests captured")]
    plot_w = width - left - right
    height = top + lane_h * len(lanes) + axis_h
    span = max(report.ended - report.started, 0.001)

    def x(ts: float) -> float:
        return left + (ts - report.started) / span * plot_w

    out = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
           f'aria-label="Timeline of requests by recipient and consent phase" '
           f'xmlns="http://www.w3.org/2000/svg" font-family="inherit">']
    # Phase bands
    for ph in report.phases:
        x0, x1 = x(ph.start), max(x(ph.end), x(ph.start) + 1)
        out.append(f'<rect x="{x0:.1f}" y="{top - 22}" width="{x1 - x0:.1f}" '
                   f'height="{lane_h * len(lanes) + 22}" fill="{PHASE_FILL.get(ph.kind, "#fff")}"/>')
        if x1 - x0 > 60:
            label = ph.label if len(ph.label) * 6.2 < x1 - x0 - 10 else ph.label[: int((x1 - x0 - 10) / 6.2)] + "…"
            out.append(f'<text x="{x0 + 6:.1f}" y="{top - 8}" font-size="11" fill="#475467">{escape(label)}</text>')
    # Lanes
    for i, (_, name) in enumerate(lanes):
        y = top + i * lane_h
        out.append(f'<line x1="{left}" x2="{width - right}" y1="{y + lane_h:.1f}" y2="{y + lane_h:.1f}" '
                   f'stroke="#e4e7ec" stroke-width="1"/>')
        nm = name if len(name) <= 30 else name[:29] + "…"
        out.append(f'<text x="{left - 10}" y="{y + lane_h / 2 + 4:.1f}" font-size="12" text-anchor="end" '
                   f'fill="#344054">{escape(nm)}</text>')
    # Markers
    marker_y = 18
    for j, m in enumerate(report.markers):
        mx = x(m["ts"])
        if m["event"] == "consent":
            ps = m.get("purposes") or {}
            label = "Consent: " + ", ".join(f"{k} {'yes' if v else 'no'}" for k, v in ps.items())
            color = "#1d4ed8"
        elif m["event"] == "withdraw":
            label, color = "Withdraw consent", "#b42318"
        else:
            label, color = m.get("label") or "note", "#667085"
        out.append(f'<line x1="{mx:.1f}" x2="{mx:.1f}" y1="{marker_y + 6}" '
                   f'y2="{top + lane_h * len(lanes)}" stroke="{color}" stroke-dasharray="3 3" stroke-width="1.2"/>')
        ty = marker_y + (j % 2) * 16
        anchor = "end" if mx > width - 180 else "start"
        dx = -4 if anchor == "end" else 4
        out.append(f'<text x="{mx + dx:.1f}" y="{ty}" font-size="11" fill="{color}" '
                   f'text-anchor="{anchor}" font-weight="600">{escape(label)}</text>')
    # Requests
    lane_index = {k: i for i, (k, _) in enumerate(lanes)}
    for v in report.requests:
        cy = top + lane_index[v.recipient_id] * lane_h + lane_h / 2
        if v.status == "violation":
            fill, r, stroke = SEV_COLOR.get(v.worst, "#b42318"), 6, "#fff"
        else:
            fill, r, stroke = STATUS_COLOR.get(v.status, "#adb5bd"), 4.5, "#fff"
        tip = f"{v.method} {_short_url(v.url, 90)}"
        if v.data:
            tip += "\nData: " + ", ".join(d["label"] for d in v.data)
        if v.rules:
            tip += "\nRules: " + ", ".join(f"{r_} {RULES[r_]['title']}" for r_ in v.rules)
        out.append(f'<circle cx="{x(v.ts):.1f}" cy="{cy:.1f}" r="{r}" fill="{fill}" stroke="{stroke}" '
                   f'stroke-width="1.5"><title>{escape(tip)}</title></circle>')
    # Axis
    ay = top + lane_h * len(lanes) + 16
    steps = 6
    for k in range(steps + 1):
        t = span * k / steps
        ax = left + plot_w * k / steps
        out.append(f'<text x="{ax:.1f}" y="{ay}" font-size="11" fill="#667085" text-anchor="middle">'
                   f'{t:.1f}s</text>')
    out.append("</svg>")
    return "".join(out)


def _env() -> Environment:
    env = Environment(autoescape=select_autoescape(["html", "j2"]), trim_blocks=True, lstrip_blocks=True)
    env.filters["short_url"] = _short_url
    env.filters["clock"] = lambda ts: dt.datetime.fromtimestamp(ts).strftime("%d %b %Y, %H:%M:%S")
    return env


def render_html(report: Report) -> str:
    template_src = resources.files("consentproof.report").joinpath("template.html.j2").read_text("utf-8")
    tpl = _env().from_string(template_src)
    return tpl.render(
        r=report, rules=RULES, sev_color=SEV_COLOR, timeline=timeline_svg(report),
        rel=lambda ts: f"+{ts - report.started:.1f}s",
        total_requests=len(report.requests),
        third_party=sum(1 for v in report.requests if v.party != "first_party"),
        violating=sum(1 for v in report.requests if v.status == "violation"),
    )


def write_html(report: Report, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html(report), encoding="utf-8")
    return path


def write_json(report: Report, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2, default=str), encoding="utf-8")
    return path


def render_markdown(report: Report) -> str:
    lines = [
        f"## ConsentProof: {report.app}",
        "",
        f"**Score {report.score}/100 (grade {report.grade})** · "
        f"{report.counts['critical']} critical · {report.counts['high']} high · "
        f"{report.counts['medium']} medium · {report.counts['low']} low",
        "",
    ]
    if not report.findings:
        lines.append("No consent violations found in this session.")
        return "\n".join(lines) + "\n"
    lines += ["| Severity | Rule | Recipient | Data | Requests | First seen |",
              "| --- | --- | --- | --- | --- | --- |"]
    for f in report.findings:
        lines.append(f"| {f.severity} | {f.rule} {f.title} | {f.recipient_name} | {f.data_label} | "
                     f"{f.count} | +{f.first_ts - report.started:.1f}s |")
    return "\n".join(lines) + "\n"


def write_markdown(report: Report, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_markdown(report), encoding="utf-8")
    return path
