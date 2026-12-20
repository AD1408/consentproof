"""Command-line interface.

    consentproof run       scenario.yaml -o out/session.jsonl      capture a browser journey
    consentproof analyze   out/session.jsonl --notice notice.yaml   judge it against the notice
    consentproof check     ...same as analyze, exits 1 on findings (for CI)
    consentproof mark      out/session.jsonl consent --grant analytics --deny marketing
    consentproof sdks                                               list known SDK signatures
    consentproof demo                                               run the bundled demo end to end
    consentproof serve                                              start the website with the live simulation
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml

from . import __version__
from .analyze import SEVERITY_ORDER, analyze
from .capture.session import append_marker, load_session
from .detect.sdks import SdkDatabase
from .notice import NoticeError, load_notice
from .report.html import render_markdown, write_html, write_json, write_markdown

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"


def _load_identity(path: str | None) -> dict[str, Any] | None:
    if not path:
        return None
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _analyze(args: argparse.Namespace):
    session = load_session(args.session)
    db = SdkDatabase.builtin()
    notice = load_notice(args.notice, known_sdk_ids=set(db.by_id))
    if args.marker_skew:
        for m in session.markers:
            if m.event == "consent":
                m.ts -= args.marker_skew
    return analyze(session, notice, identity=_load_identity(args.identity),
                   child_user=True if args.child_user else None)


def _write_outputs(report, args: argparse.Namespace) -> None:
    out_dir = Path(args.out_dir) if args.out_dir else None
    html = args.html or (out_dir / "report.html" if out_dir else None)
    js = args.json or (out_dir / "findings.json" if out_dir else None)
    md = args.markdown or (out_dir / "summary.md" if out_dir else None)
    if html:
        print(f"HTML report:  {write_html(report, html)}")
    if js:
        print(f"JSON results: {write_json(report, js)}")
    if md:
        print(f"Markdown:     {write_markdown(report, md)}")


def _print_summary(report) -> None:
    print(render_markdown(report))
    for w in report.notice_warnings:
        print(f"notice warning: {w}", file=sys.stderr)


def cmd_analyze(args: argparse.Namespace) -> int:
    report = _analyze(args)
    _print_summary(report)
    _write_outputs(report, args)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    report = _analyze(args)
    _print_summary(report)
    _write_outputs(report, args)
    threshold = SEVERITY_ORDER[args.fail_on]
    failing = [f for f in report.findings if SEVERITY_ORDER[f.severity] >= threshold]
    if failing:
        print(f"FAIL: {len(failing)} finding(s) at or above '{args.fail_on}'", file=sys.stderr)
        return 1
    print(f"PASS: no findings at or above '{args.fail_on}'")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from .capture.browser import run_scenario

    overrides = {"start_url": args.url} if args.url else None
    path = run_scenario(args.scenario, args.output, headed=args.headed, overrides=overrides)
    print(f"Session written to {path}")
    return 0


def cmd_mark(args: argparse.Namespace) -> int:
    if args.event == "consent":
        purposes = {p: True for p in args.grant or []}
        purposes.update({p: False for p in args.deny or []})
        if not purposes:
            print("consent needs --grant and/or --deny", file=sys.stderr)
            return 2
        append_marker(args.session, "consent", purposes=purposes)
    elif args.event == "withdraw":
        append_marker(args.session, "withdraw", purposes=args.purposes or "all")
    else:
        append_marker(args.session, "note", label=args.label or "note")
    print(f"Marker '{args.event}' added to {args.session}")
    return 0


def cmd_sdks(args: argparse.Namespace) -> int:
    db = SdkDatabase.builtin()
    width = max(len(s.id) for s in db.sdks)
    for s in sorted(db.sdks, key=lambda s: (s.category, s.id)):
        print(f"{s.id:<{width}}  {s.category:<15} {s.name}  [{', '.join(s.domains)}]")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from .capture.browser import run_scenario

    out = Path(args.out_dir)
    notice = load_notice(DEMO / "notice.yaml", known_sdk_ids=set(SdkDatabase.builtin().by_id))
    results = {}
    for build in ("buggy", "fixed"):
        session_path = out / f"{build}.jsonl"
        print(f"\n=== Bazaarly demo, {build} build ===")
        run_scenario(DEMO / "scenario.yaml", session_path, headed=args.headed,
                     overrides={"start_url": f"https://bazaarly.example/?build={build}"})
        report = analyze(load_session(session_path), notice)
        write_html(report, out / f"report-{build}.html")
        write_json(report, out / f"findings-{build}.json")
        results[build] = report
        print(f"Grade {report.grade} ({report.score}/100): "
              f"{report.counts['critical']} critical, {report.counts['high']} high, "
              f"{report.counts['medium']} medium, {report.counts['low']} low")
    print(f"\nReports: {out / 'report-buggy.html'}  and  {out / 'report-fixed.html'}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .web.server import serve

    serve(host=args.host, port=args.port, open_browser=args.open, verbose=args.verbose)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="consentproof",
                                 description="Check an app's real network traffic against its DPDP consent notice.")
    ap.add_argument("--version", action="version", version=f"consentproof {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def analysis_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("session", help="session file (.jsonl) from `run` or the mitmproxy addon")
        p.add_argument("--notice", "-n", required=True, help="consent notice YAML")
        p.add_argument("--identity", "-i", help="synthetic identity YAML used during the test (canaries)")
        p.add_argument("--child-user", action="store_true", help="treat the tested user as a child (DPDP s.9)")
        p.add_argument("--marker-skew", type=float, default=0.0,
                       help="seconds to move consent markers earlier, for markers added by hand after the tap")
        p.add_argument("--out-dir", "-o", help="write report.html, findings.json and summary.md here")
        p.add_argument("--html", help="HTML report path")
        p.add_argument("--json", help="JSON findings path")
        p.add_argument("--markdown", help="Markdown summary path")

    p = sub.add_parser("analyze", help="analyse a session and write reports")
    analysis_args(p)
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("check", help="like analyze, but exit 1 when findings reach --fail-on (for CI)")
    analysis_args(p)
    p.add_argument("--fail-on", choices=["critical", "high", "medium", "low"], default="high")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("run", help="drive a web journey in Chromium and record a session")
    p.add_argument("scenario", help="scenario YAML")
    p.add_argument("--output", "-o", default="out/session.jsonl")
    p.add_argument("--url", help="override the scenario's start_url")
    p.add_argument("--headed", action="store_true", help="show the browser window")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("mark", help="add a consent, withdraw or note marker to a session file")
    p.add_argument("session")
    p.add_argument("event", choices=["consent", "withdraw", "note"])
    p.add_argument("--grant", nargs="*", help="purposes granted")
    p.add_argument("--deny", nargs="*", help="purposes refused")
    p.add_argument("--purposes", nargs="*", help="purposes withdrawn (default: all)")
    p.add_argument("--label", help="label for a note")
    p.set_defaults(func=cmd_mark)

    p = sub.add_parser("sdks", help="list built-in SDK signatures")
    p.set_defaults(func=cmd_sdks)

    p = sub.add_parser("serve", help="start the ConsentProof website with the live simulation")
    p.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to share on your network")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--open", action="store_true", help="open the website in your browser")
    p.add_argument("--verbose", action="store_true", help="log every HTTP request")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("demo", help="run the bundled Bazaarly demo (buggy and fixed builds)")
    p.add_argument("--out-dir", "-o", default="out")
    p.add_argument("--headed", action="store_true")
    p.set_defaults(func=cmd_demo)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (NoticeError, FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
