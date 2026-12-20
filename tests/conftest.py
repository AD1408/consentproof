import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def write_session(tmp_path):
    """Write a session file from (kind, offset_seconds, payload) tuples."""

    def _write(records, meta=None, name="s.jsonl"):
        start = 1_000_000.0
        lines = [{"type": "session", "id": "test", "started": start, "source": "test", "meta": meta or {}}]
        for kind, t, payload in records:
            rec = {"type": kind, "ts": start + t}
            rec.update(payload)
            lines.append(rec)
        path = tmp_path / name
        path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
        return path

    return _write


NOTICE = {
    "fiduciary": "Test Pvt Ltd",
    "app": "TestApp",
    "first_party_domains": ["testapp.in"],
    "withdrawal_grace_seconds": 1,
    "purposes": [
        {"id": "essential", "legal_basis": "legitimate_use", "data": ["email", "phone"], "recipients": ["razorpay"]},
        {"id": "analytics", "legal_basis": "consent", "data": ["device_id"], "recipients": ["firebase_analytics"]},
        {"id": "marketing", "legal_basis": "consent", "data": ["advertising_id", "email"],
         "recipients": ["appsflyer", "meta_sdk"]},
    ],
}


@pytest.fixture
def notice():
    from consentproof.notice import parse_notice

    return parse_notice(json.loads(json.dumps(NOTICE)))


@pytest.fixture
def notice_file(tmp_path):
    import yaml

    p = tmp_path / "notice.yaml"
    p.write_text(yaml.safe_dump(NOTICE))
    return p
