"""Tool and Agent registry. Tier can never be lower than core/tool_registry.py's record."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

from core.tool_registry import known_risk_tier

KINDS = ("tool", "agent")


class RegistryError(ValueError):
    pass


@dataclass(frozen=True)
class RegistryEntry:
    name: str
    kind: str
    version: str
    risk_tier: int
    capabilities: Tuple[str, ...] = ()
    required_scopes: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise RegistryError(f"kind must be one of {KINDS}")
        if not self.name or not self.version:
            raise RegistryError("name and version required")
        if isinstance(self.risk_tier, bool) or not isinstance(self.risk_tier, int) \
                or not 0 <= self.risk_tier <= 3:
            raise RegistryError("risk_tier must be an int 0-3 (undeclared is not allowed)")
        object.__setattr__(self, "capabilities", tuple(self.capabilities))
        object.__setattr__(self, "required_scopes", tuple(self.required_scopes))
        if self.kind == "tool":
            floor = known_risk_tier(self.name)
            if floor is not None and self.risk_tier < floor:
                raise RegistryError(
                    f"{self.name}: tier {self.risk_tier} below recorded kernel tier {floor}")


@dataclass(frozen=True)
class Snapshot:
    entries: Mapping[Tuple[str, str], RegistryEntry]

    def get(self, kind: str, name: str) -> Optional[RegistryEntry]:
        return self.entries.get((kind, name))

    def tier(self, name: str) -> Optional[int]:
        e = self.entries.get(("tool", name))
        return e.risk_tier if e else None

    def by_capability(self, cap: str):
        return sorted((e for e in self.entries.values() if cap in e.capabilities), key=lambda e: e.name)

    def __len__(self) -> int:
        return len(self.entries)


class Registry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict = {}

    def register(self, entry: RegistryEntry) -> None:
        key = (entry.kind, entry.name)
        with self._lock:
            if key in self._entries:
                raise RegistryError(f"{entry.kind} {entry.name!r} already registered")
            self._entries[key] = entry

    def snapshot(self) -> Snapshot:
        with self._lock:
            return Snapshot(MappingProxyType(dict(self._entries)))