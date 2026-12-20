import pytest

from consentproof.analyze import analyze
from consentproof.capture.session import load_session

DEVICE = '{"app_instance_id": "f3a9c2e1b4d5a6c7"}'
ADID = '{"advertising_id": "38400000-8cf0-11bd-b23e-10b96e40000d"}'
FB = "https://app-measurement.com/a"
AF = "https://launches.appsflyer.com/api"


def rq(t, url, body=""):
    return ("request", t, {"method": "POST", "url": url, "headers": {}, "body": body})


def consent(t, **purposes):
    return ("marker", t, {"event": "consent", "purposes": purposes})


def withdraw(t):
    return ("marker", t, {"event": "withdraw", "purposes": "all"})


def rules(report):
    return {(f.rule, f.recipient_id) for f in report.findings}


def run(write_session, notice, records, **kw):
    return analyze(load_session(write_session(records, **kw)), notice)


def test_pre_consent(write_session, notice):
    r = run(write_session, notice, [rq(1, FB, DEVICE), consent(2, analytics=True), rq(3, FB, DEVICE)])
    assert rules(r) == {("CP-001", "firebase_analytics")}
    assert r.findings[0].count == 1


def test_refused_purpose(write_session, notice):
    r = run(write_session, notice, [consent(1, analytics=True, marketing=False), rq(2, AF, ADID)])
    assert rules(r) == {("CP-002", "appsflyer")}
    assert r.findings[0].severity == "critical"


def test_withdrawal_respects_grace(write_session, notice):
    r = run(write_session, notice, [
        consent(1, analytics=True), withdraw(2), rq(2.5, FB, DEVICE), rq(4, FB, DEVICE)])
    assert rules(r) == {("CP-005", "firebase_analytics")}
    assert r.findings[0].count == 1  # the request inside the 1 s grace window is allowed


def test_unchecking_a_granted_purpose_is_withdrawal(write_session, notice):
    r = run(write_session, notice, [
        consent(1, analytics=True), consent(2, analytics=False), rq(5, FB, DEVICE)])
    assert rules(r) == {("CP-005", "firebase_analytics")}


def test_undeclared_sdk(write_session, notice):
    r = run(write_session, notice, [consent(1, analytics=True, marketing=True),
                                    rq(2, "https://in1.clevertap-prod.com/a1", '{"Email": "a@b.co"}')])
    assert rules(r) == {("CP-003", "clevertap")}
    assert r.findings[0].severity == "critical"


def test_undeclared_category(write_session, notice):
    r = run(write_session, notice, [consent(1, analytics=True),
                                    rq(2, FB, '{"app_instance_id": "f3a9c2e1b4d5a6c7", "email": "a@b.co"}')])
    assert rules(r) == {("CP-004", "firebase_analytics")}
    assert r.findings[0].data_categories == ["email"]


def test_unknown_third_party(write_session, notice):
    r = run(write_session, notice, [rq(1, "https://collector.unknown-vendor.io/x", '{"email": "a@b.co"}')])
    assert rules(r) == {("CP-006", "host:collector.unknown-vendor.io")}


def test_legitimate_use_and_first_party_allowed(write_session, notice):
    r = run(write_session, notice, [
        rq(1, "https://api.razorpay.com/v1/payments", "email=a%40b.co&contact=%2B919876543210"),
        rq(1, "https://api.testapp.in/signup", '{"email": "a@b.co"}'),
    ])
    assert r.findings == []
    assert r.grade == "A" and r.score == 100
    assert [v.status for v in r.requests] == ["allowed", "first_party"]


def test_contact_without_data_is_low(write_session, notice):
    r = run(write_session, notice, [rq(1, FB, '{"event": "ping"}')])
    assert [(f.rule, f.severity) for f in r.findings] == [("CP-008", "low")]
    assert r.requests[0].status == "no_data"


def test_child_user_tracking(write_session, notice):
    r = run(write_session, notice, [consent(1, analytics=True, marketing=True), rq(2, AF, ADID)],
            meta={"child_user": True})
    assert ("CP-007", "appsflyer") in rules(r)


def test_findings_grouped_by_rule_and_recipient(write_session, notice):
    body = '{"advertising_id": "38400000-8cf0-11bd-b23e-10b96e40000d", "af_id": "abcdef0123456789"}'
    notice.purposes[2].data.append("device_id")
    r = run(write_session, notice, [rq(1, AF, body), rq(2, AF, body)])
    assert len(r.findings) == 1
    f = r.findings[0]
    assert f.count == 2 and set(f.data_categories) == {"advertising_id", "device_id"}


def test_phases_follow_markers(write_session, notice):
    r = run(write_session, notice, [rq(0.5, FB, DEVICE), consent(1, analytics=True, marketing=False),
                                    withdraw(3), rq(4, FB, DEVICE)])
    assert [p.kind for p in r.phases] == ["none", "partial", "withdrawn"]


def test_canary_from_session_meta(write_session, notice):
    import hashlib
    digest = hashlib.sha256(b"asha@example.com").hexdigest()
    r = run(write_session, notice, [consent(1, marketing=False),
                                    rq(2, f"https://graph.facebook.com/x?ud[em]={digest}")],
            meta={"identity": {"email": "asha@example.com"}})
    assert rules(r) == {("CP-002", "meta_sdk")}
    assert r.findings[0].evidence[0].encoding == "sha256"


@pytest.mark.parametrize("bad", [
    {"purposes": []},
    {"purposes": [{"id": "a", "legal_basis": "vibes"}]},
    {"purposes": [{"id": "a"}, {"id": "a"}]},
])
def test_notice_validation(bad):
    from consentproof.notice import NoticeError, parse_notice

    with pytest.raises(NoticeError):
        parse_notice(bad)


def test_notice_warns_about_unknown_recipient():
    from consentproof.notice import parse_notice

    n = parse_notice({"purposes": [{"id": "a", "data": ["emails"], "recipients": ["nope"]}]},
                     known_sdk_ids={"appsflyer"})
    assert len(n.warnings) == 2
