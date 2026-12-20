from consentproof.detect.sdks import SdkDatabase


def test_subdomain_match():
    db = SdkDatabase.builtin()
    assert db.match("launches.appsflyer.com").id == "appsflyer"
    assert db.match("o450123.ingest.sentry.io").id == "sentry"
    assert db.match("app-measurement.com").id == "firebase_analytics"


def test_no_suffix_confusion():
    db = SdkDatabase.builtin()
    assert db.match("notappsflyer.com") is None
    assert db.match("example.com") is None


def test_custom_recipient_overrides():
    db = SdkDatabase.builtin([{"id": "our_cdp", "name": "CDP", "category": "analytics", "domains": ["cdp.example"]}])
    assert db.match("events.cdp.example").id == "our_cdp"


def test_signature_ids_unique():
    db = SdkDatabase.builtin()
    assert len(db.by_id) == len(db.sdks)
