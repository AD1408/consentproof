"""Find personal data inside a captured request.

Two complementary methods:

1. Canary matching. The test run uses a known synthetic identity (email,
   phone, name...). We search every request for those exact values in raw,
   URL-encoded, base64 and hashed (MD5/SHA-1/SHA-256) form. This catches
   hashed emails sent to ad networks, which pattern matching cannot see.

2. Pattern and key detectors for data the tester did not plant: Indian
   mobile numbers, Aadhaar (Verhoeff-validated), PAN, UPI IDs, emails,
   advertising IDs, device identifiers and precise location.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import parse_qsl, quote, unquote_plus, urlsplit

from ..capture.session import Request

CATEGORIES: dict[str, str] = {
    "email": "Email address",
    "phone": "Phone number",
    "name": "Name",
    "dob": "Date of birth",
    "aadhaar": "Aadhaar number",
    "pan": "PAN",
    "upi_id": "UPI ID",
    "precise_location": "Precise location",
    "advertising_id": "Advertising ID",
    "device_id": "Device or install identifier",
    "user_id": "Account identifier",
}

# Direct identifiers: someone can be identified from the value alone.
DIRECT_IDENTIFIERS = {"email", "phone", "name", "dob", "aadhaar", "pan", "upi_id"}


@dataclass(frozen=True)
class Hit:
    category: str
    field: str        # where it was found, e.g. "body.user.email" or "query.em"
    encoding: str     # raw | url | base64 | md5 | sha1 | sha256 | pattern | key
    sample: str       # redacted value for the report
    method: str       # canary | pattern | key


# --------------------------------------------------------------------------
# Flattening a request into (field, value) pairs
# --------------------------------------------------------------------------

def _flatten_json(obj: Any, prefix: str, out: list[tuple[str, str]]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            _flatten_json(v, f"{prefix}.{k}" if prefix else str(k), out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _flatten_json(v, f"{prefix}[{i}]", out)
    elif obj is None:
        return
    else:
        out.append((prefix, str(obj)))


def _parse_body(body: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    text = body.strip()
    if not text:
        return out
    if text[0] in "{[":
        try:
            _flatten_json(json.loads(text), "body", out)
            return out
        except ValueError:
            pass
    # Newline-delimited JSON (e.g. Sentry envelopes, batched analytics).
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) > 1 and all(ln.lstrip()[:1] in "{[" for ln in lines):
        ok = True
        tmp: list[tuple[str, str]] = []
        for i, ln in enumerate(lines):
            try:
                _flatten_json(json.loads(ln), f"body[{i}]", tmp)
            except ValueError:
                ok = False
                break
        if ok:
            return tmp
    if "=" in text and "\n" not in text and " " not in text.strip():
        pairs = parse_qsl(text, keep_blank_values=True)
        if pairs:
            for k, v in pairs:
                inner = v.strip()
                if inner[:1] in "{[":
                    try:
                        _flatten_json(json.loads(inner), f"body.{k}", out)
                        continue
                    except ValueError:
                        pass
                out.append((f"body.{k}", v))
            return out
    out.append(("body", text))
    return out


def request_fields(req: Request) -> list[tuple[str, str]]:
    """All (field, value) pairs in a request: query, body, interesting headers."""
    fields: list[tuple[str, str]] = []
    parts = urlsplit(req.url)
    for k, v in parse_qsl(parts.query, keep_blank_values=True):
        inner = v.strip()
        if inner[:1] in "{[":
            try:
                _flatten_json(json.loads(inner), f"query.{k}", fields)
                continue
            except ValueError:
                pass
        fields.append((f"query.{k}", v))
    if parts.path and parts.path != "/":
        fields.append(("path", unquote_plus(parts.path)))
    fields.extend(_parse_body(req.body or ""))
    for k, v in (req.headers or {}).items():
        fields.append((f"header.{k.lower()}", v))
    return fields


# --------------------------------------------------------------------------
# Redaction
# --------------------------------------------------------------------------

def redact(value: str, category: str = "") -> str:
    v = value.strip()
    if re.fullmatch(r"[0-9a-f]{32,64}", v):
        return v[:8] + "…"
    if category == "email" and "@" in v:
        user, _, dom = v.partition("@")
        return f"{user[:1]}***@{dom[:1]}***{dom[dom.rfind('.'):] if '.' in dom else ''}"
    if len(v) <= 4:
        return "*" * len(v)
    if len(v) <= 8:
        return v[:1] + "*" * (len(v) - 2) + v[-1:]
    return v[:2] + "*" * min(len(v) - 4, 12) + v[-2:]


# --------------------------------------------------------------------------
# Canary matching
# --------------------------------------------------------------------------

def _digests(s: str) -> dict[str, str]:
    b = s.encode("utf-8")
    return {
        "md5": hashlib.md5(b).hexdigest(),
        "sha1": hashlib.sha1(b).hexdigest(),
        "sha256": hashlib.sha256(b).hexdigest(),
    }


def _phone_forms(phone: str) -> list[str]:
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) != 10:
        return [phone]
    forms = [digits, "91" + digits, "+91" + digits, "+91 " + digits, "0" + digits]
    return forms + ([phone] if phone not in forms else [])


@dataclass(frozen=True)
class Needle:
    category: str
    text: str
    encoding: str
    case_sensitive: bool


def build_needles(identity: dict[str, Any] | None) -> list[Needle]:
    """Every form a planted identity value could take on the wire."""
    if not identity:
        return []
    needles: list[Needle] = []
    seen: set[tuple[str, str]] = set()

    def add(cat: str, text: str, enc: str, cs: bool = False) -> None:
        if not text or len(text) < 4:
            return
        key = (text if cs else text.lower(), enc)
        if key in seen:
            return
        seen.add(key)
        needles.append(Needle(cat, text if cs else text.lower(), enc, cs))

    mapping = {
        "email": "email", "phone": "phone", "name": "name", "dob": "dob",
        "aadhaar": "aadhaar", "pan": "pan", "upi_id": "upi_id", "user_id": "user_id",
        "advertising_id": "advertising_id", "device_id": "device_id",
    }
    for key, cat in mapping.items():
        val = identity.get(key)
        if not val:
            continue
        val = str(val).strip()
        forms = _phone_forms(val) if cat == "phone" else [val]
        if cat == "name":
            parts = val.split()
            forms = [val] + ([parts[0], parts[-1]] if len(parts) > 1 else [])
        for i, form in enumerate(forms):
            norm = form.lower().strip()
            # Partial names are only matched as hashes (Meta-style fn/ln), not raw,
            # to avoid flagging every page that contains a common first name.
            if not (cat == "name" and i > 0):
                add(cat, form, "raw")
                add(cat, quote(form, safe=""), "url")
                add(cat, base64.b64encode(form.encode()).decode().rstrip("="), "base64", cs=True)
            for algo, digest in _digests(norm).items():
                add(cat, digest, algo)
            if cat == "phone":
                for algo, digest in _digests(re.sub(r"\D", "", form)).items():
                    add(cat, digest, algo)
    return needles


def _canary_hits(fields: list[tuple[str, str]], needles: list[Needle]) -> list[Hit]:
    hits: list[Hit] = []
    found: set[tuple[str, str]] = set()
    # Phone numbers are matched on digits alone, whatever the spacing or prefix.
    phone_digits = {n.text for n in needles if n.category == "phone" and n.encoding == "raw"
                    and n.text.isdigit() and len(n.text) == 10}
    for fname, value in fields:
        low = value.lower()
        if phone_digits and len(value) <= 24:
            only = re.sub(r"\D", "", value)
            if 10 <= len(only) <= 13 and only[-10:] in phone_digits and ("phone", fname) not in found:
                found.add(("phone", fname))
                hits.append(Hit("phone", fname, "raw", redact(value), "canary"))
        for n in needles:
            hay = value if n.case_sensitive else low
            if n.text in hay and (n.category, fname) not in found:
                found.add((n.category, fname))
                hits.append(Hit(n.category, fname, n.encoding,
                                redact(n.text if n.encoding not in ("raw", "url") else value, n.category),
                                "canary"))
    return hits


# --------------------------------------------------------------------------
# Pattern detectors
# --------------------------------------------------------------------------

_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]
_VERHOEFF_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]


def verhoeff_valid(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


def verhoeff_check_digit(number: str) -> str:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[(i + 1) % 8][int(ch)]]
    return str(_VERHOEFF_INV[c])


EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}(?![\w-])")
PHONE_PREFIXED_RE = re.compile(r"(?<!\d)(?:\+91|0091)[\s-]?[6-9]\d{9}(?!\d)")
PHONE_BARE_RE = re.compile(r"(?<!\d)(?:91)?[6-9]\d{9}(?!\d)")
AADHAAR_RE = re.compile(r"(?<!\d)([2-9]\d{3})[\s-]?(\d{4})[\s-]?(\d{4})(?!\d)")
PAN_RE = re.compile(r"(?<![A-Z0-9])[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z](?![A-Z0-9])")
UPI_HANDLES = (
    "okaxis", "okhdfcbank", "okicici", "oksbi", "ybl", "ibl", "axl", "paytm", "ptyes",
    "ptaxis", "pthdfc", "ptsbi", "apl", "yapl", "upi", "fbl", "icici", "hdfcbank", "sbi",
    "axisbank", "kotak", "indus", "freecharge", "jupiteraxis", "slc", "abfspay", "waaxis",
    "wahdfcbank", "waicici", "wasbi", "rapl", "pingpay", "airtel", "jio", "naviaxis",
)
UPI_RE = re.compile(r"(?<![\w.-])[A-Za-z0-9._-]{2,64}@(" + "|".join(UPI_HANDLES) + r")(?![\w.-])", re.I)
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}|\d{2}[/-]\d{2}[/-]\d{4}|\d{8})$")
COORD_RE = re.compile(r"^-?\d{1,3}\.\d{3,}$")

_ADID_KEYS = {"gaid", "adid", "advertising_id", "advertisingid", "google_ad_id", "idfa",
              "aaid", "ad_id", "maid", "rdid", "advertiser_id", "advertiserid"}
_DEVICE_KEYS = {"android_id", "androidid", "device_id", "deviceid", "app_instance_id",
                "appinstanceid", "installation_id", "installationid", "fid", "distinct_id",
                "anonymous_id", "anonymousid", "imei", "udid", "install_id", "af_id",
                "appsflyer_id", "clevertap_id", "uid", "device_token", "push_token"}
_PHONE_KEYS = {"phone", "mobile", "msisdn", "phone_number", "phonenumber", "mobile_number",
               "contact", "ph", "tel", "telephone", "mobileno"}
_DOB_KEYS = {"dob", "date_of_birth", "birthdate", "birthday", "birth_date", "db"}
_NAME_KEYS = {"full_name", "fullname", "first_name", "firstname", "last_name", "lastname",
              "fname", "lname", "customer_name", "user_name_full"}
_LAT_KEYS = {"lat", "latitude"}
_LNG_KEYS = {"lng", "lon", "long", "longitude"}


def _leaf_key(field: str) -> str:
    leaf = field.rsplit(".", 1)[-1]
    leaf = re.sub(r"\[\d+\]$", "", leaf)
    return leaf.lower().replace("-", "_")


def _pattern_hits(fields: list[tuple[str, str]]) -> list[Hit]:
    hits: list[Hit] = []
    for fname, value in fields:
        key = _leaf_key(fname)
        v = value.strip()
        if not v:
            continue
        if fname.startswith("path"):
            # Paths only get the high-precision checks.
            for m in EMAIL_RE.finditer(v):
                hits.append(Hit("email", fname, "pattern", redact(m.group(0), "email"), "pattern"))
            continue
        for m in UPI_RE.finditer(v):
            hits.append(Hit("upi_id", fname, "pattern", redact(m.group(0)), "pattern"))
        upi_spans = [m.span() for m in UPI_RE.finditer(v)]
        for m in EMAIL_RE.finditer(v):
            if any(a <= m.start() < b for a, b in upi_spans):
                continue
            hits.append(Hit("email", fname, "pattern", redact(m.group(0), "email"), "pattern"))
        for m in PHONE_PREFIXED_RE.finditer(v):
            hits.append(Hit("phone", fname, "pattern", redact(m.group(0)), "pattern"))
        if key in _PHONE_KEYS and PHONE_BARE_RE.fullmatch(re.sub(r"[\s-]", "", v)):
            hits.append(Hit("phone", fname, "key", redact(v), "key"))
        for m in AADHAAR_RE.finditer(v):
            digits = "".join(m.groups())
            if verhoeff_valid(digits) and not re.fullmatch(r"(\d)\1{11}", digits):
                hits.append(Hit("aadhaar", fname, "pattern", redact(digits), "pattern"))
        for m in PAN_RE.finditer(v):
            hits.append(Hit("pan", fname, "pattern", redact(m.group(0)), "pattern"))
        if key in _ADID_KEYS and UUID_RE.match(v) and v.strip("0-") != "":
            hits.append(Hit("advertising_id", fname, "key", redact(v), "key"))
        elif key in _DEVICE_KEYS and len(v) >= 8:
            hits.append(Hit("device_id", fname, "key", redact(v), "key"))
        if key in _DOB_KEYS and DATE_RE.match(v):
            hits.append(Hit("dob", fname, "key", redact(v), "key"))
        if key in _NAME_KEYS and re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,80}", v):
            hits.append(Hit("name", fname, "key", redact(v), "key"))
        if key in _LAT_KEYS | _LNG_KEYS and COORD_RE.match(v):
            hits.append(Hit("precise_location", fname, "key", redact(v), "key"))
    return hits


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------

def detect(req: Request, needles: Iterable[Needle] = ()) -> list[Hit]:
    """Personal data found in one request, one hit per (category, field)."""
    fields = request_fields(req)
    hits = _canary_hits(fields, list(needles)) + _pattern_hits(fields)
    out: list[Hit] = []
    seen: set[tuple[str, str]] = set()
    for h in hits:  # canary hits come first and win over pattern hits
        k = (h.category, h.field)
        if k not in seen:
            seen.add(k)
            out.append(h)
    return out
