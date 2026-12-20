"""Runs the bundled demo in a real headless Chromium. Skipped when Playwright is missing."""

import pytest

pytest.importorskip("playwright")

from consentproof.analyze import analyze  # noqa: E402
from consentproof.capture.browser import run_scenario  # noqa: E402
from consentproof.capture.session import load_session  # noqa: E402
from consentproof.detect.sdks import SdkDatabase  # noqa: E402
from consentproof.notice import load_notice  # noqa: E402

from .conftest import ROOT  # noqa: E402

DEMO = ROOT / "demo"


def _run(build, tmp_path):
    out = tmp_path / f"{build}.jsonl"
    run_scenario(DEMO / "scenario.yaml", out, log=lambda *_: None,
                 overrides={"start_url": f"https://bazaarly.example/?build={build}"})
    notice = load_notice(DEMO / "notice.yaml", known_sdk_ids=set(SdkDatabase.builtin().by_id))
    return analyze(load_session(out), notice)


def test_buggy_build_has_every_planted_bug(tmp_path):
    r = _run("buggy", tmp_path)
    found = {(f.rule, f.recipient_id) for f in r.findings}
    assert {
        ("CP-001", "firebase_analytics"), ("CP-001", "appsflyer"),   # bug 1: SDKs start before consent
        ("CP-002", "appsflyer"), ("CP-002", "meta_sdk"),               # bugs 2 and 4: refusal ignored
        ("CP-005", "firebase_analytics"),                              # bug 3: analytics after withdrawal
        ("CP-003", "clevertap"),                                       # bug 5: undeclared SDK
        ("CP-004", "sentry"),                                          # email in crash reports
    } <= found
    meta = next(f for f in r.findings if f.rule == "CP-002" and f.recipient_id == "meta_sdk")
    assert {"email", "phone"} <= set(meta.data_categories)
    assert r.grade == "F"


def test_fixed_build_is_clean(tmp_path):
    r = _run("fixed", tmp_path)
    assert r.findings == []
    assert r.grade == "A"
    assert any(v.status == "allowed" for v in r.requests)
