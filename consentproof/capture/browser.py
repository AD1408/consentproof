"""Drive a web app (or a web build of a mobile app) through a scripted user
journey and record every network request plus consent markers.

Scenario file (YAML):

    name: Signup journey
    start_url: https://shop.example/
    identity: identity.yaml          # synthetic test identity (canaries), or an inline mapping
    child_user: false
    serve:                           # optional: serve an origin from a local folder (offline demos)
      https://shop.example: ./app
    stub_third_parties: false        # true = answer third-party calls locally, no internet needed
    steps:
      - note: Banner shown
      - wait: 800
      - consent: {analytics: true, marketing: false}   # put it right BEFORE the click that grants it
      - click: "#save-consent"
      - fill: {selector: "#email", value: "{identity.email}"}
      - withdraw: all                                  # right BEFORE the click that withdraws
      - click: "#withdraw"
"""

from __future__ import annotations

import mimetypes
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import yaml

from .session import SessionWriter, clean_headers

DEFAULT_CHROMIUM = "/opt/pw-browsers/chromium"


class ScenarioError(ValueError):
    pass


def load_yaml(path: Path) -> Any:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_scenario(path: str | os.PathLike) -> dict[str, Any]:
    path = Path(path).resolve()
    sc = load_yaml(path) or {}
    if "start_url" not in sc:
        raise ScenarioError("scenario needs `start_url`")
    base = path.parent
    ident = sc.get("identity")
    if isinstance(ident, str):
        sc["identity"] = load_yaml(base / ident) or {}
    serve = {}
    for origin, folder in (sc.get("serve") or {}).items():
        serve[origin.rstrip("/")] = (base / folder).resolve()
    sc["serve"] = serve
    sc["_base"] = base
    return sc


def _fmt(value: Any, identity: dict[str, Any]) -> Any:
    if not isinstance(value, str):
        return value
    return re.sub(r"\{identity\.(\w+)\}", lambda m: str(identity.get(m.group(1), "")), value)


def _origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


_SILENT = {"wait", "wait_for"}


def _auto_title(action: str, arg: Any) -> str:
    if action == "consent" and isinstance(arg, dict):
        parts = [f"{'grants' if v else 'refuses'} {k}" for k, v in arg.items()]
        return "User " + ", ".join(parts)
    if action == "withdraw":
        return "User withdraws consent"
    if action == "fill" and isinstance(arg, dict):
        return f"Type into {arg.get('selector', '')}"
    if action == "note":
        return str(arg)
    if action == "goto":
        return f"Open {arg}"
    return f"{action.capitalize()} {arg}"


def parse_steps(sc: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalise scenario steps into {index, action, arg, title, say, visible}."""
    out = []
    for i, step in enumerate(sc.get("steps") or [], 1):
        if not isinstance(step, dict):
            raise ScenarioError(f"step {i}: each step must be a mapping")
        extra = {k: step[k] for k in ("title", "say") if k in step}
        actions = [k for k in step if k not in ("title", "say")]
        if len(actions) != 1:
            raise ScenarioError(f"step {i}: each step needs exactly one action (plus optional title and say)")
        action = actions[0]
        arg = step[action]
        visible = "title" in extra or action not in _SILENT
        out.append({
            "index": i, "action": action, "arg": arg,
            "title": extra.get("title") or _auto_title(action, arg),
            "say": extra.get("say", ""), "visible": visible,
        })
    return out


def run_scenario(scenario_path: str | os.PathLike, out_path: str | os.PathLike, headed: bool = False,
                 settle_ms: int = 400, overrides: dict[str, Any] | None = None, log=print,
                 on_event: Callable[[dict[str, Any]], None] | None = None, pace_ms: int = 0,
                 screenshots: bool = False, stop: threading.Event | None = None) -> Path:
    """Run a scenario and record a session.

    on_event receives live events (run_started, step_started, request, marker,
    screenshot, step_done, run_finished) for streaming UIs. pace_ms adds a pause
    after each visible step so people can follow along.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("Playwright is not installed: pip install playwright") from exc

    sc = load_scenario(scenario_path)
    if overrides:
        sc.update({k: v for k, v in overrides.items() if v is not None})
    identity = sc.get("identity") or {}
    serve: dict[str, Path] = sc["serve"]
    stub = bool(sc.get("stub_third_parties", False))
    first_party_origins = set(serve) | {_origin(sc["start_url"])}
    steps = parse_steps(sc)
    viewport = sc.get("viewport") or {"width": 1280, "height": 800}
    meta = {
        "scenario": sc.get("name", Path(scenario_path).stem),
        "target": sc["start_url"],
        "identity": identity,
        "child_user": bool(sc.get("child_user", False)),
    }
    writer = SessionWriter(out_path, source="browser", meta=meta)
    emit = on_event or (lambda e: None)
    counter = {"n": 0}

    def marker(event: str, purposes: Any = None, label: str = "") -> None:
        ts = time.time()
        writer.marker(event, purposes, label, ts=ts)
        emit({"type": "marker", "ts": ts, "event": event, "purposes": purposes, "label": label})

    def handle(route, request) -> None:
        url = request.url
        if url.startswith(("data:", "blob:", "chrome-extension:")):
            route.continue_()
            return
        body = request.post_data_buffer or b""
        ts = time.time()
        headers = dict(request.headers)
        writer.request(request.method, url, headers, body, ts=ts)
        emit({"type": "request", "ts": ts, "index": counter["n"], "method": request.method, "url": url,
              "headers": clean_headers(headers), "body": body.decode("utf-8", errors="replace")})
        counter["n"] += 1
        origin = _origin(url)
        if origin in serve:
            rel = urlsplit(url).path.lstrip("/") or "index.html"
            target = (serve[origin] / rel).resolve()
            if serve[origin] not in target.parents and target != serve[origin]:
                route.fulfill(status=403, body="forbidden")
                return
            if target.is_dir():
                target = target / "index.html"
            if not target.exists():
                if request.method != "GET" or rel.startswith("api/"):
                    # Stand-in first-party API for demos: accept and answer with empty JSON.
                    route.fulfill(status=200, body="{}", headers={"content-type": "application/json"})
                else:
                    route.fulfill(status=404, body="not found")
                return
            ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            route.fulfill(status=200, body=target.read_bytes(), headers={"content-type": ctype})
        elif stub and origin not in first_party_origins:
            route.fulfill(status=200, body="{}", headers={
                "content-type": "application/json", "access-control-allow-origin": "*"})
        else:
            route.continue_()

    executable = os.environ.get("CONSENTPROOF_CHROMIUM")
    if not executable and Path(DEFAULT_CHROMIUM).exists():
        executable = DEFAULT_CHROMIUM

    with sync_playwright() as p:
        launch: dict[str, Any] = {"headless": not headed}
        if executable:
            launch["executable_path"] = executable
        if stub:
            # Offline mode: everything is answered locally, so nothing may reach the network,
            # not even speculative preconnects the route handler cannot see.
            launch["args"] = ["--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND"]
        browser = p.chromium.launch(**launch)
        context = browser.new_context(
            service_workers="block", viewport=viewport,
            device_scale_factor=2 if screenshots else 1,
            is_mobile=bool(sc.get("mobile", False)), has_touch=bool(sc.get("mobile", False)),
        )
        context.route("**/*", handle)
        page = context.new_page()
        page.on("console", lambda m: log(f"  [page] {m.text}") if m.type == "error" else None)

        def shot(index: int, phase: str, tap: dict[str, float] | None = None) -> None:
            if not screenshots:
                return
            import base64

            img = page.screenshot(type="jpeg", quality=62)
            emit({"type": "screenshot", "index": index, "phase": phase, "tap": tap,
                  "image": "data:image/jpeg;base64," + base64.b64encode(img).decode()})

        def tap_point(selector: str) -> dict[str, float] | None:
            loc = page.locator(selector).first
            try:
                loc.scroll_into_view_if_needed(timeout=3000)
                box = loc.bounding_box()
            except Exception:
                return None
            if not box:
                return None
            return {"x": (box["x"] + box["width"] / 2) / viewport["width"],
                    "y": (box["y"] + box["height"] / 2) / viewport["height"]}

        emit({"type": "run_started", "scenario": meta["scenario"], "start_url": sc["start_url"],
              "viewport": viewport, "identity": identity,
              "steps": [{k: v for k, v in st.items() if k != "arg"} for st in steps]})
        log(f"Opening {sc['start_url']}")
        emit({"type": "step_started", "index": 0})
        marker("note", label="App opened")
        page.goto(sc["start_url"], wait_until="load")
        page.wait_for_timeout(settle_ms)
        shot(0, "after")
        emit({"type": "step_done", "index": 0})

        for st in steps:
            if stop is not None and stop.is_set():
                log("Run stopped")
                break
            i, action, arg = st["index"], st["action"], st["arg"]
            arg = _fmt(arg, identity) if not isinstance(arg, dict) else {k: _fmt(v, identity) for k, v in arg.items()}
            log(f"  step {i}: {action} {arg if not isinstance(arg, dict) else ''}".rstrip())
            emit({"type": "step_started", "index": i})
            interactive = action in ("click", "check", "uncheck", "fill", "press")
            if interactive and screenshots:
                sel = arg["selector"] if isinstance(arg, dict) else str(arg)
                shot(i, "before", tap_point(sel))
            if action == "note":
                marker("note", label=str(arg))
            elif action == "consent":
                if not isinstance(arg, dict):
                    raise ScenarioError(f"step {i}: consent takes a mapping of purpose: true/false")
                marker("consent", purposes={k: bool(v) for k, v in arg.items()})
            elif action == "withdraw":
                marker("withdraw", purposes="all" if arg in (None, "all") else list(arg))
            elif action == "wait":
                page.wait_for_timeout(int(arg))
            elif action == "wait_for":
                page.wait_for_selector(str(arg))
            elif action == "goto":
                page.goto(str(arg), wait_until="load")
                page.wait_for_timeout(settle_ms)
            elif action == "click":
                page.click(str(arg))
                page.wait_for_timeout(settle_ms)
            elif action in ("check", "uncheck"):
                getattr(page, action)(str(arg))
            elif action == "fill":
                page.fill(arg["selector"], str(arg["value"]))
            elif action == "press":
                page.press(arg["selector"], arg["key"])
                page.wait_for_timeout(settle_ms)
            else:
                raise ScenarioError(f"step {i}: unknown action `{action}`")
            if interactive or action == "goto":
                shot(i, "after")
            emit({"type": "step_done", "index": i})
            if st["visible"] and pace_ms:
                page.wait_for_timeout(pace_ms)

        page.wait_for_timeout(settle_ms)
        context.close()
        browser.close()
    writer.close()
    emit({"type": "run_finished"})
    return Path(out_path)
