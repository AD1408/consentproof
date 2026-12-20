"""The consent notice: what the app tells users it collects, why, and for whom.

Written in YAML by the app team (or transcribed from the in-app notice), e.g.

    fiduciary: Example Pvt Ltd
    app: Example
    first_party_domains: [example.in, api.example.in]
    withdrawal_grace_seconds: 0
    purposes:
      - id: analytics
        title: Product analytics
        legal_basis: consent          # consent | legitimate_use
        data: [device_id]
        recipients: [firebase_analytics]
    custom_recipients:
      - id: our_cdp
        name: In-house CDP
        category: analytics
        domains: [events.example-cdp.com]
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .detect.pii import CATEGORIES

LEGAL_BASES = {"consent", "legitimate_use"}


class NoticeError(ValueError):
    pass


@dataclass
class Purpose:
    id: str
    title: str
    legal_basis: str
    data: list[str]
    recipients: list[str]
    description: str = ""


@dataclass
class Notice:
    fiduciary: str
    app: str
    first_party_domains: list[str]
    purposes: list[Purpose]
    withdrawal_grace_seconds: float = 0.0
    custom_recipients: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def purpose_ids(self) -> list[str]:
        return [p.id for p in self.purposes]

    def purposes_for(self, recipient: str) -> list[Purpose]:
        return [p for p in self.purposes if recipient in p.recipients]

    def declared_recipients(self) -> set[str]:
        return {r for p in self.purposes for r in p.recipients}

    def is_first_party(self, host: str) -> bool:
        host = host.lower()
        return any(host == d or host.endswith("." + d) for d in self.first_party_domains)


def parse_notice(data: dict[str, Any], known_sdk_ids: set[str] | None = None) -> Notice:
    if not isinstance(data, dict):
        raise NoticeError("notice must be a YAML mapping")
    warnings: list[str] = []
    purposes: list[Purpose] = []
    raw_purposes = data.get("purposes")
    if not raw_purposes:
        raise NoticeError("notice has no `purposes`")
    seen: set[str] = set()
    for i, p in enumerate(raw_purposes):
        if "id" not in p:
            raise NoticeError(f"purposes[{i}] has no `id`")
        pid = str(p["id"])
        if pid in seen:
            raise NoticeError(f"purpose `{pid}` is declared twice")
        seen.add(pid)
        basis = str(p.get("legal_basis", "consent"))
        if basis not in LEGAL_BASES:
            raise NoticeError(f"purpose `{pid}`: legal_basis must be one of {sorted(LEGAL_BASES)}")
        cats = [str(c) for c in p.get("data", [])]
        for c in cats:
            if c not in CATEGORIES:
                warnings.append(f"purpose `{pid}`: unknown data category `{c}` "
                                f"(known: {', '.join(CATEGORIES)})")
        recips = [str(r) for r in p.get("recipients", [])]
        purposes.append(Purpose(
            id=pid, title=str(p.get("title", pid)), legal_basis=basis, data=cats,
            recipients=recips, description=str(p.get("description", "")),
        ))
    custom = list(data.get("custom_recipients", []) or [])
    for c in custom:
        if "id" not in c or not c.get("domains"):
            raise NoticeError("each custom_recipients entry needs `id` and `domains`")
    if known_sdk_ids is not None:
        known = known_sdk_ids | {str(c["id"]) for c in custom}
        for p in purposes:
            for r in p.recipients:
                if r not in known:
                    warnings.append(f"purpose `{p.id}`: recipient `{r}` is not a known SDK id; "
                                    "add it under custom_recipients with its domains")
    return Notice(
        fiduciary=str(data.get("fiduciary", "Unknown data fiduciary")),
        app=str(data.get("app", data.get("fiduciary", "App"))),
        first_party_domains=[str(d).lower() for d in data.get("first_party_domains", [])],
        purposes=purposes,
        withdrawal_grace_seconds=float(data.get("withdrawal_grace_seconds", 0) or 0),
        custom_recipients=custom,
        warnings=warnings,
    )


def load_notice(path: str | Path, known_sdk_ids: set[str] | None = None) -> Notice:
    with open(path, encoding="utf-8") as fh:
        return parse_notice(yaml.safe_load(fh), known_sdk_ids)
