"""Learning Manager + Strategy Optimizer.

Proposals come only from ReflectionEngine rules restricted to the core.plan_safety allowlist.
Applying a proposal is tier 3 and goes through ReflectionEngine.set_strategies (its own log);
this module also keeps a before/after change log with a one-call rollback.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from jarvis_platform.tools.batch2._common import fail, ok, safe, tool


class StrategyOptimizer:
    """Pick the active strategy set from outcome statistics (rules-based, no free text)."""

    def __init__(self, min_samples: int = 3, min_confidence: float = 0.6, max_active: int = 5) -> None:
        self.min_samples, self.min_confidence, self.max_active = min_samples, min_confidence, max_active

    def optimise(self, rules: List[Any], allowed: Any) -> List[str]:
        picked = [r for r in rules
                  if r.strategy in allowed and (r.successes + r.failures) >= self.min_samples
                  and r.confidence >= self.min_confidence]
        picked.sort(key=lambda r: (-r.confidence, r.strategy))
        return sorted(r.strategy for r in picked[: self.max_active])


class LearningManager:
    def __init__(self, reflection: Any, optimizer: Optional[StrategyOptimizer] = None,
                 clock=time.time) -> None:
        self.reflection, self.optimizer, self.clock = reflection, optimizer or StrategyOptimizer(), clock
        self._proposals: Dict[int, Dict[str, Any]] = {}
        self._next = 1
        self.changes: List[Dict[str, Any]] = []

    def propose(self) -> Dict[str, Any]:
        """Create a proposal (no effect). Returns {} when nothing would change."""
        current = list(self.reflection.active_strategies())
        target = self.optimizer.optimise(self.reflection.rules(), self.reflection.allowed)
        if sorted(current) == target:
            return {}
        pid = self._next
        self._next += 1
        p = {"id": pid, "before": sorted(current), "after": target, "state": "proposed",
             "evidence": [{"strategy": r.strategy, "confidence": round(r.confidence, 3),
                           "successes": r.successes, "failures": r.failures}
                          for r in self.reflection.rules() if r.strategy in target]}
        self._proposals[pid] = p
        return dict(p)

    def proposals(self) -> List[Dict[str, Any]]:
        return [dict(p) for p in self._proposals.values()]

    def apply(self, proposal_id: int) -> Dict[str, Any]:
        """Tier 3 (enforced by the tool spec). Logs before/after; returns the change entry."""
        p = self._proposals.get(proposal_id)
        if p is None or p["state"] != "proposed":
            raise KeyError("no such open proposal")
        before = list(self.reflection.active_strategies())
        log_id = self.reflection.set_strategies(p["after"])
        p["state"] = "applied"
        entry = {"change_id": len(self.changes) + 1, "proposal": proposal_id, "log_id": log_id,
                 "before": before, "after": list(p["after"]), "at": self.clock(), "rolled_back": False}
        self.changes.append(entry)
        return dict(entry)

    def rollback(self, change_id: Optional[int] = None) -> Dict[str, Any]:
        """One call: undo a change (default the latest not yet rolled back)."""
        open_ = [c for c in self.changes if not c["rolled_back"]]
        if change_id is None:
            if not open_:
                raise KeyError("nothing to roll back")
            entry = open_[-1]
        else:
            matches = [c for c in open_ if c["change_id"] == change_id]
            if not matches:
                raise KeyError("no such open change")
            entry = matches[0]
        restored = self.reflection.revert(entry["log_id"])
        entry["rolled_back"] = True
        self.changes.append({"change_id": len(self.changes) + 1, "rollback_of": entry["change_id"],
                             "before": list(entry["after"]), "after": list(restored),
                             "at": self.clock(), "rolled_back": True})
        return {"restored": list(restored), "change_id": entry["change_id"]}


_M: Optional[LearningManager] = None


def configure(manager: Optional[LearningManager]) -> None:
    global _M
    _M = manager


def _m() -> LearningManager:
    if _M is None:
        raise RuntimeError("learning manager not configured")
    return _M


@safe
def _propose(p: dict) -> dict:
    return ok(proposal=_m().propose())


@safe
def _apply(p: dict) -> dict:
    return ok(change=_m().apply(int(p["proposal_id"])))


@safe
def _rollback(p: dict) -> dict:
    cid = p.get("change_id")
    return ok(**_m().rollback(None if cid is None else int(cid)))


@safe
def _log(p: dict) -> dict:
    return ok(changes=list(_m().changes), proposals=_m().proposals())


TOOLS = [
    tool("learning.propose", 1, ["learning"], _propose, "Propose a strategy change from reflection (no effect)."),
    tool("learning.apply", 3, ["learning.apply"], _apply, "Apply a strategy proposal (tier 3, logged, reversible)."),
    tool("learning.rollback", 3, ["learning.apply"], _rollback, "Roll back a strategy change in one call."),
    tool("learning.log", 0, ["learning"], _log, "Read the strategy change log."),
]