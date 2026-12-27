"""Tier-3 operations: learning, communication, infrastructure, Personal CTO.

Every state-changing action is a tool spec (tier 3 where it applies) that only runs when a
mission step is dispatched by MissionRunner through ToolDispatcher. `ops_specs()` returns the
specs for the production dispatcher.
"""
from __future__ import annotations

from typing import List


def ops_specs() -> List[dict]:
    from . import communication, cto, infrastructure, learning
    out: List[dict] = []
    for m in (learning, communication, infrastructure, cto):
        out.extend(m.TOOLS)
    return out


__all__ = ["ops_specs"]