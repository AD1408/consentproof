import json

from consentproof.capture.session import load_session
from consentproof.cli import main


def test_mark_appends_markers(tmp_path):
    s = tmp_path / "s.jsonl"
    assert main(["mark", str(s), "consent", "--grant", "analytics", "--deny", "marketing"]) == 0
    assert main(["mark", str(s), "withdraw"]) == 0
    assert main(["mark", str(s), "note", "--label", "Signed up"]) == 0
    sess = load_session(s)
    assert [m.event for m in sess.markers] == ["consent", "withdraw", "note"]
    assert sess.markers[0].purposes == {"analytics": True, "marketing": False}


def test_check_exit_codes_and_outputs(tmp_path, write_session, notice_file):
    bad = write_session([("request", 1, {"method": "POST", "url": "https://app-measurement.com/a",
                                         "headers": {}, "body": '{"app_instance_id": "f3a9c2e1b4d5a6c7"}'})])
    out = tmp_path / "out"
    assert main(["check", str(bad), "-n", str(notice_file), "-o", str(out)]) == 1
    assert (out / "report.html").read_text().startswith("<!DOCTYPE html>")
    data = json.loads((out / "findings.json").read_text())
    assert data["findings"][0]["rule"] == "CP-001"
    assert "CP-001" in (out / "summary.md").read_text()
    assert main(["check", str(bad), "-n", str(notice_file), "--fail-on", "critical"]) == 0


def test_bad_notice_is_a_clean_error(tmp_path, write_session, capsys):
    s = write_session([])
    n = tmp_path / "n.yaml"
    n.write_text("purposes: []\n")
    assert main(["analyze", str(s), "-n", str(n)]) == 2
    assert "error:" in capsys.readouterr().err
