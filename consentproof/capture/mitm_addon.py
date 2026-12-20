"""mitmproxy addon: record an Android/iOS app's traffic in ConsentProof format.

Run:
    mitmdump -s consentproof/capture/mitm_addon.py --set consentproof_out=out/android.jsonl

Point the emulator or phone at the proxy and install the mitmproxy CA
(see docs/android.md). While you use the app, record consent moments in
either of two ways:

  * from a terminal:   consentproof mark out/android.jsonl consent --grant analytics --deny marketing
  * from the device:   open http://consentproof.mark/consent?grant=analytics&deny=marketing
                       open http://consentproof.mark/withdraw            (all purposes)
                       open http://consentproof.mark/note?label=Signed+up

Requests to consentproof.mark are answered by the addon and never leave the proxy.
"""

from __future__ import annotations

import time
from urllib.parse import parse_qs, urlsplit

from mitmproxy import ctx, http

try:
    from consentproof.capture.session import SessionWriter
except ImportError:  # running the file directly without installing the package
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from consentproof.capture.session import SessionWriter

MARK_HOST = "consentproof.mark"


class ConsentProofRecorder:
    def __init__(self) -> None:
        self.writer: SessionWriter | None = None

    def load(self, loader) -> None:
        loader.add_option("consentproof_out", str, "out/session.jsonl", "ConsentProof session file")
        loader.add_option("consentproof_append", bool, False, "Append to an existing session file")
        loader.add_option("consentproof_child_user", bool, False, "Mark the session as a child user")

    def running(self) -> None:
        self.writer = SessionWriter(
            ctx.options.consentproof_out, source="mitmproxy",
            meta={"child_user": ctx.options.consentproof_child_user},
            append=ctx.options.consentproof_append,
        )
        ctx.log.info(f"ConsentProof recording to {ctx.options.consentproof_out}")

    def _marker(self, flow: http.HTTPFlow) -> None:
        assert self.writer is not None
        parts = urlsplit(flow.request.pretty_url)
        q = {k: v for k, v in parse_qs(parts.query).items()}
        event = parts.path.strip("/") or "note"

        def ids(key: str) -> list[str]:
            return [x for v in q.get(key, []) for x in v.split(",") if x]

        if event == "consent":
            purposes = {p: True for p in ids("grant")}
            purposes.update({p: False for p in ids("deny")})
            self.writer.marker("consent", purposes=purposes)
        elif event == "withdraw":
            ps = ids("purposes")
            self.writer.marker("withdraw", purposes=ps or "all")
        else:
            self.writer.marker("note", label=(q.get("label") or [event])[0])
        flow.response = http.Response.make(
            200, f"ConsentProof marker recorded: {event}".encode(), {"content-type": "text/plain"})

    def request(self, flow: http.HTTPFlow) -> None:
        if self.writer is None:
            return
        if flow.request.pretty_host == MARK_HOST:
            self._marker(flow)
            return
        try:
            body = flow.request.get_text(strict=False) or ""
        except Exception:  # undecodable body: keep what we can
            body = (flow.request.raw_content or b"").decode("utf-8", errors="replace")
        self.writer.request(
            flow.request.method, flow.request.pretty_url, dict(flow.request.headers), body,
            ts=flow.request.timestamp_start or time.time(),
        )

    def done(self) -> None:
        if self.writer:
            self.writer.close()


addons = [ConsentProofRecorder()]
