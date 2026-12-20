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
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from .session import SessionWriter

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


def run_scenario(scenario_path: str | os.PathLike, out_path: str | os.PathLike, headed: bool = False,
                 settle_ms: int = 400, overrides: dict[str, Any] | None = None, log=print) -> Path:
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
    meta = {
        "scenario": sc.get("name", Path(scenario_path).stem),
        "target": sc["start_url"],
        "identity": identity,
        "child_user": bool(sc.get("child_user", False)),
    }
    writer = SessionWriter(out_path, source="browser", meta=meta)

    def handle(route, request) -> None:
        url = request.url
        if url.startswith(("data:", "blob:", "chrome-extension:")):
            route.continue_()
            return
        body = request.post_data_buffer or b""
        writer.request(request.method, url, dict(request.headers), body, ts=time.time())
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
        browser = p.chromium.launch(**launch)
        context = browser.new_context(service_workers="block")
        context.route("**/*", handle)
        page = context.new_page()
        page.on("console", lambda m: log(f"  [page] {m.text}") if m.type == "error" else None)
        log(f"Opening {sc['start_url']}")
        writer.marker("note", label="App opened")
        page.goto(sc["start_url"], wait_until="load")
        page.wait_for_timeout(settle_ms)

        for i, step in enumerate(sc.get("steps") or [], 1):
            if not isinstance(step, dict) or len(step) != 1:
                raise ScenarioError(f"step {i}: each step must be a single `action: value` mapping")
            action, arg = next(iter(step.items()))
            arg = _fmt(arg, identity) if not isinstance(arg, dict) else {k: _fmt(v, identity) for k, v in arg.items()}
            log(f"  step {i}: {action} {arg if not isinstance(arg, dict) else ''}".rstrip())
            if action == "note":
                writer.marker("note", label=str(arg))
            elif action == "consent":
                if not isinstance(arg, dict):
                    raise ScenarioError(f"step {i}: consent takes a mapping of purpose: true/false")
                writer.marker("consent", purposes={k: bool(v) for k, v in arg.items()})
            elif action == "withdraw":
                writer.marker("withdraw", purposes="all" if arg in (None, "all") else list(arg))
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

        page.wait_for_timeout(settle_ms)
        context.close()
        browser.close()
    writer.close()
    return Path(out_path)
