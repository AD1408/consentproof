"""Map a request host to the SDK or vendor that receives it."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
from typing import Any, Iterable

import yaml


@dataclass(frozen=True)
class Sdk:
    id: str
    name: str
    vendor: str
    category: str
    domains: tuple[str, ...] = field(default_factory=tuple)


def _from_dict(d: dict[str, Any]) -> Sdk:
    return Sdk(
        id=str(d["id"]),
        name=str(d.get("name", d["id"])),
        vendor=str(d.get("vendor", d.get("name", d["id"]))),
        category=str(d.get("category", "other")),
        domains=tuple(str(x).lower().lstrip(".") for x in d.get("domains", [])),
    )


def load_builtin() -> list[Sdk]:
    text = resources.files("consentproof.data").joinpath("sdk_signatures.yaml").read_text("utf-8")
    return [_from_dict(d) for d in yaml.safe_load(text)["sdks"]]


class SdkDatabase:
    def __init__(self, sdks: Iterable[Sdk]):
        self.sdks = list(sdks)
        self.by_id = {s.id: s for s in self.sdks}

    @classmethod
    def builtin(cls, extra: Iterable[dict[str, Any]] = ()) -> "SdkDatabase":
        sdks = load_builtin()
        extras = [_from_dict(d) for d in extra]
        ids = {e.id for e in extras}
        # Custom entries override built-ins with the same id.
        return cls([s for s in sdks if s.id not in ids] + extras)

    def match(self, host: str) -> Sdk | None:
        host = host.lower().rstrip(".")
        best: tuple[int, Sdk] | None = None
        for s in self.sdks:
            for d in s.domains:
                if host == d or host.endswith("." + d):
                    if best is None or len(d) > best[0]:
                        best = (len(d), s)
        return best[1] if best else None
