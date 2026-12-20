# ConsentProof

**Does your app's data flow match its DPDP consent notice?**

Apps embed analytics, attribution and ad SDKs that often send personal data before the
user consents, after they refuse, or after they withdraw. India's Digital Personal Data
Protection Act, 2023 makes the app publisher (the *data fiduciary*) answerable for that.
Its operational obligations become enforceable on 13 May 2027.

Consent platforms record what the user *chose*. ConsentProof checks what the app *actually
sends*. It replays real network traffic against the consent notice and the user's consent
timeline, then reports every mismatch with the SDK, the data field, the moment it happened
and the DPDP section it touches.

```
 capture                         analyse                               report
 ───────                         ───────                               ──────
 Browser journey (Playwright) ┐  consent timeline  ─┐                  HTML report with timeline
 Android/iOS via mitmproxy    ├─ SDK signatures    ─┼─ 8 DPDP rules ─  findings.json
 Manual consent markers       ┘  PII + canary match ┘                  summary.md, CI exit code
```

## What makes it different

- **Consent timeline, not a snapshot.** Every request is judged against the consent state at
  the millisecond it was sent: no decision yet, granted, refused or withdrawn.
- **Finds hashed personal data.** You type a synthetic identity into the app; ConsentProof
  looks for it raw, URL-encoded, base64 and as MD5/SHA-1/SHA-256 hashes, which is how ad SDKs
  send emails and phone numbers.
- **India-first detectors.** Indian mobile numbers in any format, Aadhaar with Verhoeff
  checksum validation, PAN, UPI IDs, plus advertising IDs, device IDs and precise location.
- **Notice as code.** The consent notice is a short YAML file, so the check runs in CI and
  fails the build when a release breaks consent.

## Quick start

Requires Python 3.10+.

```bash
python3 -m venv .venv
```

```bash
. .venv/bin/activate
```

```bash
pip install -e ".[dev,mitm]"
```

```bash
python -m playwright install chromium
```

Skip the last step if a Chromium binary is already available; point `CONSENTPROOF_CHROMIUM`
at it.

Run the bundled demo. It drives a fictional shop, Bazaarly, through signup, checkout and
consent withdrawal in a buggy build and a fixed build, fully offline:

```bash
consentproof demo -o out
```

Open `out/report-buggy.html` (grade F, seven findings) and `out/report-fixed.html` (grade A).

## Using it on your own app

1. **Describe the notice** in YAML: purposes, legal basis, data categories, recipients.
   See [`demo/notice.yaml`](demo/notice.yaml) and the category list below.
2. **Capture a session.**
   - Web app or web build: write a scenario like [`demo/scenario.yaml`](demo/scenario.yaml), then
     `consentproof run scenario.yaml -o out/session.jsonl`.
   - Android or iOS app: record through mitmproxy, see [docs/android.md](docs/android.md).
3. **Analyse it.**

```bash
consentproof analyze out/session.jsonl --notice notice.yaml --identity identity.yaml -o out
```

4. **Gate releases in CI** with `check`, which exits 1 when findings reach `--fail-on`
   (default `high`):

```bash
consentproof check out/session.jsonl --notice notice.yaml --fail-on high -o out
```

## Commands

| Command | What it does |
| --- | --- |
| `consentproof run SCENARIO -o FILE` | Drives a web journey in headless Chromium and records every request plus consent markers |
| `consentproof analyze SESSION -n NOTICE [-i IDENTITY] -o DIR` | Writes `report.html`, `findings.json`, `summary.md` |
| `consentproof check SESSION -n NOTICE --fail-on high` | Same as analyze, exit code 1 on findings, for CI |
| `consentproof mark SESSION consent --grant a --deny b` | Adds a consent, `withdraw` or `note` marker to a live session |
| `consentproof sdks` | Lists the 24 built-in SDK signatures |
| `consentproof demo -o DIR` | Runs the Bazaarly demo, buggy and fixed builds |

Useful flags: `--child-user` treats the tester as a child (DPDP section 9);
`--marker-skew 2` moves hand-added consent markers 2 seconds earlier to absorb the delay
between tapping and typing the command.

## Rules

| Rule | Severity | Finding | DPDP Act |
| --- | --- | --- | --- |
| CP-001 | High | Personal data shared before consent | s.6(1) |
| CP-002 | Critical | Personal data shared after the user refused | s.6(1) |
| CP-003 | High or critical | Recipient not named in the consent notice | s.5(1) |
| CP-004 | High | Data category not declared for this recipient | s.5(1), s.6(1) |
| CP-005 | Critical | Personal data shared after consent was withdrawn | s.6(6) |
| CP-006 | High | Personal data sent to an unknown third party | s.5(1), s.8(2) |
| CP-007 | Critical | Tracking or ad profiling of a child | s.9(3) |
| CP-008 | Low | SDK contacted without consent, no personal data seen | s.6(1) |

Details and fixes: [docs/rules.md](docs/rules.md). The score starts at 100 and loses 25, 15,
7 or 2 points per critical, high, medium or low finding.

## Data categories

`email`, `phone`, `name`, `dob`, `aadhaar`, `pan`, `upi_id`, `precise_location`,
`advertising_id`, `device_id`, `user_id`.

## Project layout

```
consentproof/
  capture/session.py      JSONL capture format, reader and writer
  capture/browser.py      Playwright scenario runner
  capture/mitm_addon.py   mitmproxy addon for mobile apps
  detect/pii.py           personal-data detectors and canary matching
  detect/sdks.py          host to SDK matching
  data/sdk_signatures.yaml
  notice.py               consent notice parser and validation
  analyze.py              consent timeline and rules engine
  report/                 HTML, JSON and Markdown reports
demo/                     Bazaarly app, notice, identity and scenario
docs/                     Android setup, rules, capture format, pitch script
tests/                    unit tests and an end-to-end browser test
```

## Limits

- A clean report covers only the journey that was tested. Screens you did not visit and
  server-to-server sharing are not checked.
- Certificate-pinned SDKs hide their traffic from mitmproxy; see docs/android.md.
- Section references are indicative and are not legal advice.

## Roadmap

- Erasure propagation test: withdraw consent, then verify each processor stops and deletes.
- Static SDK inventory from the APK to compare with the notice before any traffic runs.
- Notice import from the app's in-app consent text with an LLM, reviewed by a person.
