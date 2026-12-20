import hashlib

from consentproof.capture.session import Request
from consentproof.detect.pii import build_needles, detect, verhoeff_check_digit, verhoeff_valid

IDENTITY = {"email": "Asha.Verma.Test@example.com", "phone": "+91 98765 43210", "name": "Asha Verma"}


def cats(hits):
    return {h.category for h in hits}


def req(url, body="", headers=None):
    return Request(ts=0, method="POST" if body else "GET", url=url, headers=headers or {}, body=body)


def test_raw_email_in_json_body():
    hits = detect(req("https://x.example/a", '{"user": {"email": "someone@example.org"}}'))
    assert "email" in cats(hits)
    assert hits[0].field == "body.user.email"


def test_hashed_email_found_only_with_canary():
    digest = hashlib.sha256(b"asha.verma.test@example.com").hexdigest()
    r = req(f"https://graph.facebook.com/x?ud[em]={digest}")
    assert "email" not in cats(detect(r))
    hits = detect(r, build_needles(IDENTITY))
    assert [h.encoding for h in hits if h.category == "email"] == ["sha256"]


def test_phone_matched_whatever_the_formatting():
    needles = build_needles(IDENTITY)
    for value in ("9876543210", "+919876543210", "+91 98765 43210", "098765-43210"):
        assert "phone" in cats(detect(req("https://x.example/a", f'{{"contact": "{value}"}}'), needles)), value


def test_hashed_phone_with_country_code():
    digest = hashlib.sha256(b"919876543210").hexdigest()
    hits = detect(req(f"https://x.example/a?ph={digest}"), build_needles(IDENTITY))
    assert "phone" in cats(hits)


def test_aadhaar_needs_valid_checksum():
    base = "23456789012"
    valid = base + verhoeff_check_digit(base)
    assert verhoeff_valid(valid)
    invalid = base + str((int(valid[-1]) + 1) % 10)
    assert "aadhaar" in cats(detect(req("https://x.example/a", f'{{"id": "{valid}"}}')))
    assert "aadhaar" not in cats(detect(req("https://x.example/a", f'{{"id": "{invalid}"}}')))


def test_pan_upi_and_email_not_confused():
    hits = detect(req("https://x.example/a", '{"pan": "ABCPE1234F", "vpa": "asha@okaxis"}'))
    assert {"pan", "upi_id"} <= cats(hits)
    assert "email" not in cats(hits)


def test_advertising_and_device_ids_by_key():
    body = '{"advertising_id": "38400000-8cf0-11bd-b23e-10b96e40000d", "app_instance_id": "f3a9c2e1b4d5a6c7"}'
    assert {"advertising_id", "device_id"} <= cats(detect(req("https://x.example/a", body)))


def test_zero_advertising_id_is_ignored():
    body = '{"advertising_id": "00000000-0000-0000-0000-000000000000"}'
    assert "advertising_id" not in cats(detect(req("https://x.example/a", body)))


def test_precise_location():
    hits = detect(req("https://x.example/a?lat=28.613939&lng=77.209021"))
    assert "precise_location" in cats(hits)


def test_form_body_and_ndjson():
    form = detect(req("https://x.example/a", "email=a.b%40example.com&amount=100"))
    assert "email" in cats(form)
    nd = detect(req("https://x.example/a", '{"h": 1}\n{"type": "event"}\n{"user": {"email": "z@example.com"}}'))
    assert "email" in cats(nd)


def test_no_false_positive_on_timestamps():
    hits = detect(req("https://x.example/a", '{"ts": 1734600000123, "count": 9876543210}'))
    assert "phone" not in cats(hits)
