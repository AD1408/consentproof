"""Replay a captured session against the consent notice and produce findings.

The analyser walks the session in time order, keeps a consent state per
purpose (unset / granted / denied / withdrawn), and judges every request
that leaves the app for a third party.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from typing import Any

from .capture.session import Marker, Request, Session
from .detect.pii import CATEGORIES, DIRECT_IDENTIFIERS, Hit, build_needles, detect
from .detect.sdks import Sdk, SdkDatabase
from .notice import Notice

SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}
SEVERITY_PENALTY = {"critical": 25, "high": 15, "medium": 7, "low": 2, "info": 0}

RULES: dict[str, dict[str, str]] = {
    "CP-001": {
        "title": "Personal data shared before consent",
        "severity": "high",
        "dpdp": "Section 6(1): consent must be given by a clear affirmative action before processing",
        "fix": "Initialise this SDK only after the user grants the matching purpose. Keep SDK "
               "auto-init disabled in the manifest or Info.plist and start it from your consent callback.",
    },
    "CP-002": {
        "title": "Personal data shared after the user refused",
        "severity": "critical",
        "dpdp": "Section 6(1): processing without consent; a refusal must be honoured",
        "fix": "Check the purpose's consent state at every call site, not only at app start. "
               "A refused purpose must never initialise or send.",
    },
    "CP-003": {
        "title": "Recipient not named in the consent notice",
        "severity": "high",
        "dpdp": "Section 5(1): the notice must describe the personal data and the purpose of processing",
        "fix": "Remove the SDK, or add it to the notice with its purpose and data, and ask for consent again.",
    },
    "CP-004": {
        "title": "Data category not declared for this recipient",
        "severity": "high",
        "dpdp": "Sections 5(1) and 6(1): consent is limited to the personal data and purpose in the notice",
        "fix": "Stop sending this field (scrub it in the SDK's before-send hook), or declare it in the "
               "notice and collect fresh consent.",
    },
    "CP-005": {
        "title": "Personal data shared after consent was withdrawn",
        "severity": "critical",
        "dpdp": "Section 6(6): on withdrawal, the fiduciary and its processors must cease processing",
        "fix": "On withdrawal, call each SDK's opt-out or stop API, clear its queued events and "
               "identifiers, and tell server-side processors to stop.",
    },
    "CP-006": {
        "title": "Personal data sent to an unknown third party",
        "severity": "high",
        "dpdp": "Sections 5(1) and 8(2): processors must be engaged under a contract and disclosed",
        "fix": "Identify the owner of this host. If it is a vendor, add it to custom_recipients and the notice.",
    },
    "CP-007": {
        "title": "Tracking or ad profiling of a child",
        "severity": "critical",
        "dpdp": "Section 9(3): no tracking, behavioural monitoring or targeted advertising directed at children",
        "fix": "Disable advertising, attribution and replay SDKs, and drop device and ad identifiers, "
               "for any user who is or may be under 18.",
    },
    "CP-008": {
        "title": "SDK contacted without consent (no personal data seen)",
        "severity": "low",
        "dpdp": "Section 6(1): the network call itself exposes the device IP and SDK fingerprint",
        "fix": "Defer the SDK's network initialisation until consent; check the request body manually.",
    },
}

CHILD_SENSITIVE_CATEGORIES = {"advertising", "attribution", "session_replay"}
TRACKING_DATA = {"advertising_id", "device_id", "precise_location"}

SDK_TIPS: dict[str, str] = {
    "firebase_analytics": "Set firebase_analytics_collection_enabled=false in the manifest, then call "
                          "setAnalyticsCollectionEnabled(true/false) from your consent handler.",
    "appsflyer": "Delay AppsFlyerLib.start() until consent; on withdrawal call stop(true, context).",
    "meta_sdk": "Set AutoInitEnabled and AutoLogAppEventsEnabled to false; enable only after marketing consent.",
    "sentry": "Set sendDefaultPii to false and strip user fields in beforeSend.",
    "clevertap": "Gate initialisation on consent and use the SDK's opt-out on withdrawal.",
    "google_analytics": "Use consent mode defaults of 'denied' and update them from the consent banner.",
}


@dataclass
class Evidence:
    request_index: int
    ts: float
    method: str
    url: str
    data: str
    field: str
    encoding: str
    sample: str
    consent_state: dict[str, str]


@dataclass
class Finding:
    rule: str
    title: str
    severity: str
    recipient_id: str
    recipient_name: str
    recipient_category: str
    data_categories: list[str]
    data_label: str
    count: int
    first_ts: float
    last_ts: float
    dpdp: str
    fix: str
    sdk_tip: str
    evidence: list[Evidence] = field(default_factory=list)
    request_indexes: list[int] = field(default_factory=list)


@dataclass
class RequestVerdict:
    index: int
    ts: float
    method: str
    url: str
    host: str
    recipient_id: str
    recipient_name: str
    party: str                 # first_party | sdk | unknown
    data: list[dict[str, str]]
    status: str                # allowed | violation | no_data | first_party
    worst: str                 # worst severity, or ""
    rules: list[str]


@dataclass
class Phase:
    start: float
    end: float
    label: str
    kind: str                  # none | partial | full | withdrawn


@dataclass
class Report:
    app: str
    fiduciary: str
    session_id: str
    source: str
    started: float
    ended: float
    child_user: bool
    findings: list[Finding]
    requests: list[RequestVerdict]
    markers: list[dict[str, Any]]
    phases: list[Phase]
    coverage: list[dict[str, Any]]
    score: int
    grade: str
    counts: dict[str, int]
    notice_warnings: list[str]
    purposes: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def max_severity(self) -> str:
        if not self.findings:
            return "info"
        return max((f.severity for f in self.findings), key=lambda s: SEVERITY_ORDER[s])


class ConsentState:
    def __init__(self, purposes: list[str]):
        self.state: dict[str, str] = {p: "unset" for p in purposes}
        self.withdrawn_at: dict[str, float] = {}

    def apply(self, m: Marker) -> None:
        if m.event == "consent" and isinstance(m.purposes, dict):
            for pid, granted in m.purposes.items():
                if pid not in self.state:
                    self.state[pid] = "unset"
                if granted:
                    self.state[pid] = "granted"
                    self.withdrawn_at.pop(pid, None)
                elif self.state[pid] == "granted":
                    self.state[pid] = "withdrawn"
                    self.withdrawn_at[pid] = m.ts
                elif self.state[pid] != "withdrawn":
                    self.state[pid] = "denied"
        elif m.event == "withdraw":
            targets = list(self.state) if m.purposes in (None, "all") else list(m.purposes)
            for pid in targets:
                cur = self.state.get(pid, "unset")
                if cur == "granted":
                    self.state[pid] = "withdrawn"
                    self.withdrawn_at[pid] = m.ts
                elif cur == "unset":
                    self.state[pid] = "denied"

    def snapshot(self) -> dict[str, str]:
        return dict(self.state)

    def label(self, consent_purposes: list[str]) -> tuple[str, str]:
        states = [self.state.get(p, "unset") for p in consent_purposes]
        if not states or all(s == "unset" for s in states):
            return "No consent decision yet", "none"
        if any(s == "withdrawn" for s in states) and not any(s == "granted" for s in states):
            return "Consent withdrawn", "withdrawn"
        granted = [p for p in consent_purposes if self.state.get(p) == "granted"]
        if granted and len(granted) == len(consent_purposes):
            return "All purposes granted", "full"
        parts = []
        for p in consent_purposes:
            s = self.state.get(p, "unset")
            mark = {"granted": "yes", "denied": "no", "withdrawn": "withdrawn", "unset": "undecided"}[s]
            parts.append(f"{p}: {mark}")
        return "Consent: " + ", ".join(parts), "partial"


def _score(findings: list[Finding]) -> tuple[int, str]:
    score = 100 - sum(SEVERITY_PENALTY[f.severity] for f in findings)
    score = max(0, score)
    grade = "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D" if score >= 40 else "F"
    return score, grade


_RULE_SENTENCE = {
    "CP-001": "before the user made any consent choice",
    "CP-002": "even though the user refused that purpose",
    "CP-003": "but the consent notice never names this recipient",
    "CP-004": "but the notice does not declare this data for this recipient",
    "CP-005": "after the user withdrew consent",
    "CP-006": "and nobody declared this recipient",
    "CP-007": "while the user is a child",
    "CP-008": "without consent, although no personal data was seen",
}


def explain(v: "RequestVerdict") -> str:
    """One plain sentence describing what a request did and why it matters."""
    if v.party == "first_party":
        return "The app talked to its own servers. First-party traffic is outside this check."
    data = ", ".join(d["label"].lower() for d in v.data)
    if v.status == "violation":
        reasons = [r for r in v.rules if r != "CP-008"]
        why = _RULE_SENTENCE.get(reasons[0], "") if reasons else ""
        return f"{v.recipient_name} received {data or 'a request'} {why}.".replace("  ", " ")
    if v.status == "allowed":
        return f"{v.recipient_name} received {data}, which the user's consent or the notice allows."
    if "CP-008" in v.rules:
        return f"{v.recipient_name} was contacted without consent. No personal data was seen in the request."
    return f"{v.recipient_name} was contacted. No personal data was seen in the request."


class LiveAnalyzer:
    """Judges a session event by event, so results can be streamed while it runs.

    Feed markers and requests in time order with `marker()` and `request()`, then
    call `report()`. `analyze()` does exactly this for a finished session.
    """

    def __init__(self, notice: Notice, identity: dict[str, Any] | None = None, child_user: bool = False,
                 started: float | None = None, session_id: str = "live", source: str = "live",
                 max_evidence: int = 4):
        self.notice = notice
        self.db = SdkDatabase.builtin(notice.custom_recipients)
        self.needles = build_needles(identity)
        self.child = child_user
        self.consent_purposes = [p.id for p in notice.purposes if p.legal_basis == "consent"]
        self.declared = notice.declared_recipients()
        self.state = ConsentState(self.consent_purposes)  # legitimate-use purposes never need consent
        self.grouped: "OrderedDict[tuple[str, str], Finding]" = OrderedDict()
        self.verdicts: list[RequestVerdict] = []
        self.phases: list[Phase] = []
        self.markers: list[Marker] = []
        self.max_evidence = max_evidence
        self.session_id, self.source = session_id, source
        self.started = started
        self.last_ts = started or 0.0
        self._cur_label, self._cur_kind = self.state.label(self.consent_purposes)
        self._phase_start = started
        self._next_index = 0

    # -- state --------------------------------------------------------------

    def consent_state(self) -> dict[str, str]:
        return self.state.snapshot()

    def phase_label(self) -> tuple[str, str]:
        return self._cur_label, self._cur_kind

    def score(self) -> tuple[int, str]:
        return _score(list(self.grouped.values()))

    def _touch(self, ts: float) -> None:
        if self.started is None:
            self.started = ts
            self._phase_start = ts
        self.last_ts = max(self.last_ts, ts)

    # -- events -------------------------------------------------------------

    def marker(self, m: Marker) -> None:
        self._touch(m.ts)
        self.markers.append(m)
        self.state.apply(m)
        label, kind = self.state.label(self.consent_purposes)
        if label != self._cur_label:
            self.phases.append(Phase(self._phase_start, m.ts, self._cur_label, self._cur_kind))
            self._phase_start, self._cur_label, self._cur_kind = m.ts, label, kind

    def _add_finding(self, rule: str, sdk_id: str, sdk: Sdk | None, host: str, cat: str,
                     req: Request, hit: Hit | None, severity: str | None = None) -> tuple[str, Finding]:
        meta = RULES[rule]
        sev = severity or meta["severity"]
        key = (rule, sdk_id)
        f = self.grouped.get(key)
        if f is None:
            f = Finding(
                rule=rule, title=meta["title"], severity=sev, recipient_id=sdk_id,
                recipient_name=sdk.name if sdk else host, recipient_category=sdk.category if sdk else "unknown",
                data_categories=[], data_label="",
                count=0, first_ts=req.ts, last_ts=req.ts, dpdp=meta["dpdp"], fix=meta["fix"],
                sdk_tip=SDK_TIPS.get(sdk_id, ""),
            )
            self.grouped[key] = f
        elif SEVERITY_ORDER[sev] > SEVERITY_ORDER[f.severity]:
            f.severity = sev
        new_cat = cat not in f.data_categories
        if new_cat:
            f.data_categories.append(cat)
            f.data_label = ", ".join(CATEGORIES.get(c, "Network contact only") for c in f.data_categories)
        if req.index not in f.request_indexes:
            f.request_indexes.append(req.index)
            f.count += 1
        f.last_ts = req.ts
        if new_cat or len(f.evidence) < self.max_evidence:
            f.evidence.append(Evidence(
                request_index=req.index, ts=req.ts, method=req.method, url=req.url,
                data=CATEGORIES.get(cat, "Network contact only"), field=hit.field if hit else "",
                encoding=hit.encoding if hit else "", sample=hit.sample if hit else "",
                consent_state=self.state.snapshot(),
            ))
        return sev, f

    def request(self, req: Request) -> tuple[RequestVerdict, list[Finding]]:
        """Judge one request. Returns its verdict and the findings it created or updated."""
        self._touch(req.ts)
        if req.index < self._next_index:
            req.index = self._next_index
        self._next_index = req.index + 1
        notice, state = self.notice, self.state
        host = req.host
        if notice.is_first_party(host):
            v = RequestVerdict(req.index, req.ts, req.method, req.url, host, "first_party",
                               "First party", "first_party", [], "first_party", "", [])
            self.verdicts.append(v)
            return v, []

        sdk = self.db.match(host)
        sdk_id = sdk.id if sdk else f"host:{host}"
        party = "sdk" if sdk else "unknown"
        data_cats: "OrderedDict[str, Hit]" = OrderedDict()
        for h in detect(req, self.needles):
            data_cats.setdefault(h.category, h)

        rules_hit: list[str] = []
        touched: "OrderedDict[tuple[str, str], Finding]" = OrderedDict()
        worst = ""

        def note(rule: str, cat: str, hit: Hit | None, severity: str | None = None) -> None:
            nonlocal worst
            sev, f = self._add_finding(rule, sdk_id, sdk, host, cat, req, hit, severity)
            touched[(f.rule, f.recipient_id)] = f
            rules_hit.append(rule)
            if not worst or SEVERITY_ORDER[sev] > SEVERITY_ORDER[worst]:
                worst = sev

        if self.child and data_cats and (
            (sdk and sdk.category in CHILD_SENSITIVE_CATEGORIES) or (TRACKING_DATA & set(data_cats))
        ):
            for cat, h in data_cats.items():
                note("CP-007", cat, h)

        if not sdk and sdk_id not in self.declared:
            for cat, h in data_cats.items():
                note("CP-006", cat, h)
        elif sdk_id not in self.declared:
            for cat, h in data_cats.items():
                note("CP-003", cat, h, "critical" if cat in DIRECT_IDENTIFIERS else "high")
            if not data_cats:
                note("CP-003", "_contact", None, "medium")
        else:
            purposes = notice.purposes_for(sdk_id)
            for cat, h in data_cats.items():
                cand = [p for p in purposes if cat in p.data]
                if not cand:
                    note("CP-004", cat, h)
                    continue
                if any(p.legal_basis == "legitimate_use" for p in cand):
                    continue
                st = [state.state.get(p.id, "unset") for p in cand]
                if "granted" in st:
                    continue
                in_grace = any(
                    state.state.get(p.id) == "withdrawn"
                    and req.ts - state.withdrawn_at.get(p.id, req.ts) <= notice.withdrawal_grace_seconds
                    for p in cand
                )
                if in_grace:
                    continue
                if "withdrawn" in st:
                    note("CP-005", cat, h)
                elif "denied" in st:
                    note("CP-002", cat, h)
                else:
                    note("CP-001", cat, h)
            if not data_cats:
                consent_ps = [p for p in purposes if p.legal_basis == "consent"]
                if consent_ps and not any(state.state.get(p.id) == "granted" for p in consent_ps) \
                        and not any(p.legal_basis == "legitimate_use" for p in purposes):
                    note("CP-008", "_contact", None)

        if any(r != "CP-008" for r in rules_hit):
            status = "violation"
        elif data_cats:
            status = "allowed"
        else:
            status = "no_data"
        v = RequestVerdict(
            index=req.index, ts=req.ts, method=req.method, url=req.url, host=host,
            recipient_id=sdk_id, recipient_name=sdk.name if sdk else host, party=party,
            data=[{"category": c, "label": CATEGORIES[c], "field": h.field, "encoding": h.encoding,
                   "sample": h.sample} for c, h in data_cats.items()],
            status=status, worst=worst, rules=sorted(set(rules_hit)),
        )
        self.verdicts.append(v)
        return v, list(touched.values())

    # -- result -------------------------------------------------------------

    def report(self, ended: float | None = None, app: str | None = None) -> Report:
        notice = self.notice
        started = self.started if self.started is not None else 0.0
        end = max(ended or 0.0, self.last_ts, started)
        phases = self.phases + [Phase(self._phase_start if self._phase_start is not None else started,
                                      end, self._cur_label, self._cur_kind)]
        findings = sorted(self.grouped.values(), key=lambda f: (-SEVERITY_ORDER[f.severity], f.first_ts))
        score, grade = _score(findings)
        counts = {s: sum(1 for f in findings if f.severity == s) for s in ("critical", "high", "medium", "low")}

        # Coverage: what each recipient actually received vs what the notice declares.
        observed: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
        for v in self.verdicts:
            if v.party == "first_party":
                continue
            row = observed.setdefault(v.recipient_id, {
                "recipient_name": v.recipient_name, "declared": v.recipient_id in self.declared,
                "requests": 0, "observed": set(),
            })
            row["requests"] += 1
            row["observed"].update(d["category"] for d in v.data)
        for rid in sorted(self.declared):
            if rid not in observed:
                sdk = self.db.by_id.get(rid)
                observed[rid] = {"recipient_name": sdk.name if sdk else rid, "declared": True,
                                 "requests": 0, "observed": set()}
        coverage = []
        for rid, row in observed.items():
            allowed = sorted({c for p in notice.purposes_for(rid) for c in p.data})
            obs = sorted(row["observed"])
            coverage.append({
                "recipient_id": rid, "recipient_name": row["recipient_name"], "declared": row["declared"],
                "requests": row["requests"], "observed": obs, "declared_data": allowed,
                "undeclared_data": [c for c in obs if c not in allowed],
                "purposes": [p.id for p in notice.purposes_for(rid)],
            })

        return Report(
            app=app or notice.app, fiduciary=notice.fiduciary, session_id=self.session_id,
            source=self.source, started=started, ended=end, child_user=self.child, findings=findings,
            requests=list(self.verdicts),
            markers=[{"ts": m.ts, "event": m.event, "purposes": m.purposes, "label": m.label}
                     for m in self.markers],
            phases=phases, coverage=coverage, score=score, grade=grade, counts=counts,
            notice_warnings=notice.warnings,
            purposes=[{"id": p.id, "title": p.title, "legal_basis": p.legal_basis, "data": p.data,
                       "recipients": p.recipients} for p in notice.purposes],
        )


def analyze(session: Session, notice: Notice, identity: dict[str, Any] | None = None,
            child_user: bool | None = None, max_evidence: int = 4) -> Report:
    identity = identity if identity is not None else session.meta.get("identity")
    child = bool(session.meta.get("child_user")) if child_user is None else child_user
    live = LiveAnalyzer(notice, identity=identity, child_user=child, started=session.started,
                        session_id=session.id, source=session.source, max_evidence=max_evidence)
    events: list[tuple[float, int, Any]] = [(m.ts, 0, m) for m in session.markers]
    events += [(r.ts, 1, r) for r in session.requests]
    events.sort(key=lambda e: (e[0], e[1]))
    for _, _, item in events:
        if isinstance(item, Marker):
            live.marker(item)
        else:
            live.request(item)
    return live.report(ended=session.ended)
