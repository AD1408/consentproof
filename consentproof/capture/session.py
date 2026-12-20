"""The capture format: one JSON object per line (JSONL).

Every capture source (browser driver, mitmproxy addon, `consentproof mark`)
writes the same three record types, so the analyser never cares where a
session came from.

    {"type": "session", "id": "...", "started": 1734600000.0, "source": "browser", "meta": {...}}
    {"type": "request", "ts": 1734600001.2, "method": "POST", "url": "...", "headers": {...}, "body": "..."}
    {"type": "marker",  "ts": 1734600002.0, "event": "consent", "purposes": {"analytics": true}}

Marker events:
    consent   purposes: {purpose_id: bool}   grant (true) or refuse (false) purposes
    withdraw  purposes: [ids] or "all"       withdraw consent already given
    note      label: "free text"             a step label shown on the timeline
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

MAX_BODY_CHARS = 256_000

# Headers that never carry personal data on their own and only add noise.
_SKIP_HEADERS = {
    "accept", "accept-encoding", "accept-language", "connection", "content-length",
    "content-type", "host", "origin", "pragma", "cache-control", "sec-fetch-dest",
    "sec-fetch-mode", "sec-fetch-site", "sec-ch-ua", "sec-ch-ua-mobile",
    "sec-ch-ua-platform", "upgrade-insecure-requests", "referer", "user-agent", "proxy-connection",
}


@dataclass
class Request:
    ts: float
    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    body: str = ""
    index: int = 0

    @property
    def host(self) -> str:
        from urllib.parse import urlsplit

        return (urlsplit(self.url).hostname or "").lower()


@dataclass
class Marker:
    ts: float
    event: str
    purposes: Any = None
    label: str = ""


@dataclass
class Session:
    id: str
    started: float
    source: str
    meta: dict[str, Any]
    requests: list[Request]
    markers: list[Marker]

    @property
    def ended(self) -> float:
        times = [r.ts for r in self.requests] + [m.ts for m in self.markers]
        return max(times) if times else self.started


def clean_headers(headers: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in _SKIP_HEADERS}


class SessionWriter:
    """Append-only, thread-safe JSONL writer."""

    def __init__(self, path: str | os.PathLike, source: str, meta: dict[str, Any] | None = None,
                 append: bool = False):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        exists = self.path.exists() and self.path.stat().st_size > 0
        self._fh = open(self.path, "a" if append else "w", encoding="utf-8")
        if not (append and exists):
            self._write({
                "type": "session",
                "id": uuid.uuid4().hex[:12],
                "started": time.time(),
                "source": source,
                "meta": meta or {},
            })

    def _write(self, obj: dict[str, Any]) -> None:
        with self._lock:
            self._fh.write(json.dumps(obj, ensure_ascii=False) + "\n")
            self._fh.flush()

    def request(self, method: str, url: str, headers: dict[str, str], body: str | bytes | None,
                ts: float | None = None) -> None:
        if isinstance(body, bytes):
            body = body.decode("utf-8", errors="replace")
        self._write({
            "type": "request",
            "ts": ts if ts is not None else time.time(),
            "method": method.upper(),
            "url": url,
            "headers": clean_headers(headers or {}),
            "body": (body or "")[:MAX_BODY_CHARS],
        })

    def marker(self, event: str, purposes: Any = None, label: str = "", ts: float | None = None) -> None:
        rec: dict[str, Any] = {"type": "marker", "ts": ts if ts is not None else time.time(), "event": event}
        if purposes is not None:
            rec["purposes"] = purposes
        if label:
            rec["label"] = label
        self._write(rec)

    def close(self) -> None:
        with self._lock:
            self._fh.close()

    def __enter__(self) -> "SessionWriter":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def append_marker(path: str | os.PathLike, event: str, purposes: Any = None, label: str = "") -> None:
    """Add one marker to an existing (possibly live) session file."""
    w = SessionWriter(path, source="marker", append=True)
    try:
        w.marker(event, purposes, label)
    finally:
        w.close()


def load_session(path: str | os.PathLike) -> Session:
    header: dict[str, Any] | None = None
    requests: list[Request] = []
    markers: list[Marker] = []
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno}: not valid JSON ({exc})") from exc
            kind = rec.get("type")
            if kind == "session" and header is None:
                header = rec
            elif kind == "request":
                requests.append(Request(
                    ts=float(rec["ts"]), method=rec.get("method", "GET"), url=rec["url"],
                    headers=rec.get("headers") or {}, body=rec.get("body") or "",
                ))
            elif kind == "marker":
                markers.append(Marker(
                    ts=float(rec["ts"]), event=rec["event"], purposes=rec.get("purposes"),
                    label=rec.get("label", ""),
                ))
    requests.sort(key=lambda r: r.ts)
    markers.sort(key=lambda m: m.ts)
    for i, r in enumerate(requests):
        r.index = i
    header = header or {}
    started = header.get("started")
    if started is None:
        times = [r.ts for r in requests] + [m.ts for m in markers]
        started = min(times) if times else time.time()
    return Session(
        id=header.get("id", "unknown"),
        started=float(started),
        source=header.get("source", "unknown"),
        meta=header.get("meta") or {},
        requests=requests,
        markers=markers,
    )


def iter_requests(session: Session) -> Iterable[Request]:
    return iter(session.requests)
