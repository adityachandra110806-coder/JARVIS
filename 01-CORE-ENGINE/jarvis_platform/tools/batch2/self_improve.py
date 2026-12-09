"""Self-improvement: propose strategy changes from reflection lessons; apply is tier 3.

Proposals are derived only from ReflectionEngine rules (allowlisted strategy enums, never
free text). Applying uses ReflectionEngine.set_strategies (logged) and is reversible.
"""
from __future__ import annotations

import itertools
from typing import Any, Dict, List, Optional

from ._common import fail, ok, safe, tool

MIN_SAMPLES = 3
MIN_CONFIDENCE = 0.6


class SelfImprover:
    def __init__(self, engine: Any, min_samples: int = MIN_SAMPLES,
                 min_confidence: float = MIN_CONFIDENCE) -> None:
        self.engine, self.min_samples, self.min_conf = engine, min_samples, min_confidence
        self._ids = itertools.count(1)
        self._proposals: Dict[int, Dict[str, Any]] = {}

    def propose(self) -> Optional[Dict[str, Any]]:
        current = self.engine.active_strategies()
        good = sorted(r.strategy for r in self.engine.rules()
                      if r.successes + r.failures >= self.min_samples and r.confidence >= self.min_conf)
        if good == sorted(current):
            return None
        pid = next(self._ids)
        prop = {"id": pid, "before": sorted(current), "after": good, "applied_log_id": None}
        self._proposals[pid] = prop
        return dict(prop)

    def proposals(self) -> List[Dict[str, Any]]:
        return [dict(p) for p in self._proposals.values()]

    def apply(self, pid: int) -> int:
        p = self._proposals[pid]
        if p["applied_log_id"] is not None:
            raise ValueError("already applied")
        p["applied_log_id"] = self.engine.set_strategies(p["after"])
        return p["applied_log_id"]

    def revert(self, pid: int) -> List[str]:
        p = self._proposals[pid]
        if p["applied_log_id"] is None:
            raise ValueError("not applied")
        return self.engine.revert(p["applied_log_id"])


_SI: Optional[SelfImprover] = None


def configure(si: Optional[SelfImprover]) -> None:
    global _SI
    _SI = si


def _si() -> SelfImprover:
    if _SI is None:
        raise RuntimeError("self-improver not configured")
    return _SI


@safe
def _propose(p: dict) -> dict:
    return ok(proposal=_si().propose())


@safe
def _apply(p: dict) -> dict:
    return ok(log_id=_si().apply(int(p["proposal_id"])))


@safe
def _revert(p: dict) -> dict:
    return ok(restored=_si().revert(int(p["proposal_id"])))


TOOLS = [
    tool("self_improve.propose", 0, ["reflection"], _propose, "Propose a strategy change from lessons."),
    tool("self_improve.apply", 3, ["reflection", "self_improve"], _apply,
         "Apply a proposed strategy change (tier 3, logged, reversible)."),
    tool("self_improve.revert", 3, ["reflection", "self_improve"], _revert, "Revert an applied change."),
]
