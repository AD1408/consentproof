"""ConsentProof website: a small HTTP server with a live simulation API.

    consentproof serve --port 8000

Endpoints
    GET  /                                 the website (static files)
    GET  /api/info                         demo builds, rules, notice of the demo app
    POST /api/simulations {build, pace}    start a live run of the demo app
    GET  /api/simulations/<id>/events      Server-Sent Events stream of that run
    POST /api/analyze                      analyse an uploaded session + notice
    GET  /api/sample                       sample session, notice and identity files

Only one simulation runs at a time; a second request while one is running gets
the running simulation's id back, so every viewer watches the same run.
"""

from __future__ import annotations

import json
import mimetypes
import tempfile
import threading
import time
import traceback
import uuid
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from ..analyze import RULES, LiveAnalyzer, Report, analyze, explain
from ..capture.browser import load_scenario, run_scenario
from ..capture.session import Marker, Request, load_session
from ..detect.sdks import SdkDatabase
from ..notice import NoticeError, load_notice, parse_notice

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "demo"
PACES = {"relaxed": 2200, "normal": 1100, "fast": 0}
MAX_UPLOAD = 20 * 1024 * 1024


def report_dict(report: Report, custom_recipients: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Report as JSON-ready dict, with a plain-language explanation per request."""
    db = SdkDatabase.builtin(custom_recipients or [])
    declared = {c["recipient_id"] for c in report.coverage if c["declared"]}
    d = report.to_dict()
    for v, raw in zip(d["requests"], report.requests):
        v["explanation"] = explain(raw)
        sdk = db.match(raw.host)
        v["category"] = "first_party" if raw.party == "first_party" else (sdk.category if sdk else "unknown")
        v["declared"] = raw.recipient_id in declared
    d["rules"] = RULES
    return d


class Simulation:
    def __init__(self, build: str, pace: str):
        self.id = uuid.uuid4().hex[:10]
        self.build = build
        self.pace = pace
        self.events: list[str] = []
        self.cond = threading.Condition()
        self.done = False
        self.stop = threading.Event()
        self.started = time.time()

    def push(self, event: dict[str, Any]) -> None:
        event.setdefault("sim", self.id)
        data = json.dumps(event, default=str)
        with self.cond:
            self.events.append(data)
            self.cond.notify_all()

    def finish(self) -> None:
        with self.cond:
            self.done = True
            self.cond.notify_all()

    def run(self) -> None:
        try:
            self._run()
        except Exception as exc:  # report the failure to every viewer
            traceback.print_exc()
            self.push({"type": "error", "message": str(exc)})
        finally:
            self.finish()

    def _run(self) -> None:
        db = SdkDatabase.builtin()
        notice = load_notice(DEMO / "notice.yaml", known_sdk_ids=set(db.by_id))
        scenario = load_scenario(DEMO / "scenario.yaml")
        live = LiveAnalyzer(notice, identity=scenario.get("identity"),
                            child_user=bool(scenario.get("child_user")), source="browser",
                            session_id=self.id)
        consent_ids = live.consent_purposes

        def state_payload() -> dict[str, Any]:
            label, kind = live.phase_label()
            score, grade = live.score()
            return {"consent": live.consent_state(), "phase": label, "phase_kind": kind,
                    "score": score, "grade": grade}

        def on_event(e: dict[str, Any]) -> None:
            kind = e["type"]
            if kind == "run_started":
                e.update({
                    "build": self.build, "app": notice.app, "fiduciary": notice.fiduciary,
                    "purposes": [{"id": p.id, "title": p.title, "legal_basis": p.legal_basis,
                                  "data": p.data, "recipients": p.recipients} for p in notice.purposes],
                    "consent_purposes": consent_ids,
                    "recipients": {rid: {"name": db.by_id[rid].name, "category": db.by_id[rid].category}
                                   for rid in sorted(notice.declared_recipients()) if rid in db.by_id},
                    **state_payload(),
                })
                self.push(e)
            elif kind == "request":
                req = Request(ts=e["ts"], method=e["method"], url=e["url"], headers=e["headers"],
                              body=e["body"], index=e["index"])
                verdict, touched = live.request(req)
                v = asdict(verdict)
                v["explanation"] = explain(verdict)
                v["category"] = (db.match(verdict.host).category if db.match(verdict.host)
                                 else ("first_party" if verdict.party == "first_party" else "unknown"))
                v["declared"] = verdict.recipient_id in live.declared
                self.push({"type": "verdict", "verdict": v,
                           "findings": [asdict(f) for f in touched], **state_payload()})
            elif kind == "marker":
                live.marker(Marker(ts=e["ts"], event=e["event"], purposes=e.get("purposes"),
                                   label=e.get("label", "")))
                self.push({**e, **state_payload()})
            elif kind == "run_finished":
                report = live.report()
                self.push({"type": "report", "build": self.build,
                           "report": report_dict(report, notice.custom_recipients)})
            else:
                self.push(e)

        with tempfile.TemporaryDirectory() as tmp:
            run_scenario(
                DEMO / "scenario.yaml", Path(tmp) / "session.jsonl", log=lambda *_: None,
                overrides={"start_url": f"https://bazaarly.example/?build={self.build}"},
                on_event=on_event, pace_ms=PACES.get(self.pace, 1100), screenshots=True, stop=self.stop,
            )

    def stream(self, start: int = 0):
        i = start
        while True:
            with self.cond:
                while i >= len(self.events) and not self.done:
                    if not self.cond.wait(timeout=15):
                        break
                batch = self.events[i:]
                finished = self.done and i + len(batch) >= len(self.events)
            if not batch:
                if finished:
                    return
                yield None  # heartbeat
                continue
            for data in batch:
                yield data
            i += len(batch)
            if finished:
                return


class SimulationManager:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.sims: dict[str, Simulation] = {}
        self.current: Simulation | None = None

    def start(self, build: str, pace: str) -> tuple[Simulation, bool]:
        with self.lock:
            if self.current and not self.current.done:
                return self.current, False
            sim = Simulation(build, pace)
            self.sims = {k: v for k, v in self.sims.items() if time.time() - v.started < 3600}
            self.sims[sim.id] = sim
            self.current = sim
            threading.Thread(target=sim.run, name=f"sim-{sim.id}", daemon=True).start()
            return sim, True

    def stop(self, sim_id: str) -> bool:
        sim = self.sims.get(sim_id)
        if not sim:
            return False
        sim.stop.set()
        return True


MANAGER = SimulationManager()


def static_root():
    return resources.files("consentproof.web").joinpath("static")


class Handler(BaseHTTPRequestHandler):
    server_version = "ConsentProof"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # quieter logs
        if getattr(self.server, "verbose", False):
            super().log_message(fmt, *args)

    # -- helpers --------------------------------------------------------------

    def _send(self, status: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj: Any, status: int = 200) -> None:
        self._send(status, json.dumps(obj, default=str).encode(), "application/json")

    def _error(self, status: int, message: str) -> None:
        self._json({"error": message}, status)

    def _body(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_UPLOAD:
            raise ValueError("upload is larger than 20 MB")
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw or b"{}")

    # -- routes ---------------------------------------------------------------

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/info":
            return self._info()
        if path == "/api/sample":
            return self._sample()
        if path.startswith("/api/simulations/") and path.endswith("/events"):
            return self._events(path.split("/")[3])
        if path.startswith("/api/"):
            return self._error(404, "not found")
        return self._static(path)

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        try:
            if path == "/api/simulations":
                return self._start()
            if path.startswith("/api/simulations/") and path.endswith("/stop"):
                ok = MANAGER.stop(path.split("/")[3])
                return self._json({"stopped": ok}, 200 if ok else 404)
            if path == "/api/analyze":
                return self._analyze()
        except (ValueError, json.JSONDecodeError) as exc:
            return self._error(400, str(exc))
        self._error(404, "not found")

    def _static(self, path: str) -> None:
        root = static_root()
        rel = path.lstrip("/") or "index.html"
        if ".." in rel.split("/"):
            return self._error(403, "forbidden")
        target = root.joinpath(rel)
        if not target.is_file():
            target = root.joinpath("index.html")  # single-page app fallback
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        self._send(200, target.read_bytes(), ctype)

    def _info(self) -> None:
        notice = load_notice(DEMO / "notice.yaml")
        self._json({
            "builds": [
                {"id": "buggy", "title": "Buggy build",
                 "summary": "Five common consent bugs: SDKs start early, refusals ignored, an undeclared SDK, "
                            "email in crash reports, analytics after withdrawal."},
                {"id": "fixed", "title": "Fixed build",
                 "summary": "Every SDK waits for the matching consent and stops when it is withdrawn."},
            ],
            "paces": list(PACES),
            "rules": RULES,
            "app": notice.app,
            "running": MANAGER.current.id if MANAGER.current and not MANAGER.current.done else None,
        })

    def _sample(self) -> None:
        def read(name: str) -> str:
            return (DEMO / name).read_text(encoding="utf-8")

        self._json({"session": read("sample-session.jsonl"), "notice": read("notice.yaml"),
                    "identity": read("identity.yaml")})

    def _start(self) -> None:
        body = self._body()
        build = body.get("build", "buggy")
        pace = body.get("pace", "normal")
        if build not in ("buggy", "fixed"):
            return self._error(400, "build must be buggy or fixed")
        if pace not in PACES:
            return self._error(400, f"pace must be one of {list(PACES)}")
        sim, started = MANAGER.start(build, pace)
        self._json({"id": sim.id, "build": sim.build, "pace": sim.pace, "started": started},
                   201 if started else 200)

    def _events(self, sim_id: str) -> None:
        sim = MANAGER.sims.get(sim_id)
        if not sim:
            return self._error(404, "unknown simulation")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            for data in sim.stream():
                chunk = ": keep-alive\n\n" if data is None else f"data: {data}\n\n"
                self.wfile.write(chunk.encode())
                self.wfile.flush()
            self.wfile.write(b"event: end\ndata: {}\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _analyze(self) -> None:
        body = self._body()
        session_text = body.get("session") or ""
        notice_text = body.get("notice") or ""
        if not session_text.strip() or not notice_text.strip():
            return self._error(400, "a session file and a notice file are both needed")
        try:
            notice = parse_notice(yaml.safe_load(notice_text),
                                  known_sdk_ids=set(SdkDatabase.builtin().by_id))
        except (NoticeError, yaml.YAMLError) as exc:
            return self._error(400, f"notice: {exc}")
        identity = None
        if (body.get("identity") or "").strip():
            try:
                identity = yaml.safe_load(body["identity"]) or {}
            except yaml.YAMLError as exc:
                return self._error(400, f"identity: {exc}")
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as fh:
            fh.write(session_text)
            tmp = Path(fh.name)
        try:
            session = load_session(tmp)
        finally:
            tmp.unlink(missing_ok=True)
        skew = float(body.get("marker_skew") or 0)
        if skew:
            for m in session.markers:
                if m.event == "consent":
                    m.ts -= skew
        report = analyze(session, notice, identity=identity,
                         child_user=True if body.get("child_user") else None)
        self._json({"report": report_dict(report, notice.custom_recipients)})


def serve(host: str = "127.0.0.1", port: int = 8000, open_browser: bool = False, verbose: bool = False) -> None:
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    httpd.verbose = verbose  # type: ignore[attr-defined]
    url = f"http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{httpd.server_address[1]}/"
    print(f"ConsentProof is running at {url}  (Ctrl+C to stop)")
    if open_browser:
        import webbrowser

        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
