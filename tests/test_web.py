"""The website's HTTP API: static files, the sample analysis and a live simulation over SSE."""

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from consentproof.web.server import Handler


@pytest.fixture(scope="module")
def base_url():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def get(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()


def post(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def test_static_and_info(base_url):
    status, ctype, body = get(base_url + "/")
    assert status == 200 and "text/html" in ctype and b"ConsentProof" in body
    _, ctype, _ = get(base_url + "/app.js")
    assert "javascript" in ctype
    info = json.loads(get(base_url + "/api/info")[2])
    assert {b["id"] for b in info["builds"]} == {"buggy", "fixed"}
    assert "CP-002" in info["rules"]


def test_analyze_sample(base_url):
    sample = json.loads(get(base_url + "/api/sample")[2])
    report = post(base_url + "/api/analyze", sample)["report"]
    assert report["grade"] == "F"
    rules = {f["rule"] for f in report["findings"]}
    assert {"CP-002", "CP-003", "CP-005"} <= rules
    assert all("explanation" in r for r in report["requests"])


def test_analyze_rejects_bad_input(base_url):
    req = urllib.request.Request(base_url + "/api/analyze", data=b'{"session": "not json"}', method="POST")
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(req, timeout=30)
    assert err.value.code == 400


@pytest.mark.parametrize("build,grade", [("buggy", "F"), ("fixed", "A")])
def test_simulation_streams_steps_and_report(base_url, build, grade):
    sim = post(base_url + "/api/simulations", {"build": build, "pace": "fast"})
    kinds, report = [], None
    with urllib.request.urlopen(f"{base_url}/api/simulations/{sim['id']}/events", timeout=180) as r:
        for raw in r:
            line = raw.decode().rstrip("\n")
            if line == "event: end":
                break
            if line.startswith("data: "):
                data = json.loads(line[6:])
                kinds.append(data.get("type"))
                if data.get("type") == "report":
                    report = data["report"]
                elif data.get("type") == "error":
                    pytest.fail(data.get("message", "simulation error"))
    for k in ("run_started", "step_started", "screenshot", "verdict", "marker", "report"):
        assert k in kinds, k
    assert report["grade"] == grade
