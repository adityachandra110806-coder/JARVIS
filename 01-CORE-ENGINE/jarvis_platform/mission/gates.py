"""Per-gate results for one MissionRunner step outcome, recorded at run time (not guessed later).

MissionRunner returns one StepOutcome (status + reason), not a per-gate trace. The honest
derivation available from that result:
  * DISPATCHED / SKIPPED / FAILED(dispatcher raised): the step passed every gate before dispatch
    (that is how MissionRunner reaches dispatch), so all five gates are `pass`.
  * DENIED / BLOCKED / ESCALATED: exactly one gate refused. It is identified from the stable
    reason PREFIXES MissionRunner itself writes (table below, pinned by a test), NOT from
    free-text keyword search. Gates that run earlier in MissionRunner's sequence are `pass`;
    later ones are `not_reached`. An unrecognised refusal reason is attributed to `audit`
    (the fail-closed admission/bookkeeping chokepoint) and says so in its reason.
The kernel is not modified; if MissionRunner's reason wording changes, the pinned test fails
and this table must be updated (fail-visible).
"""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

GATES = ("killswitch", "autonomy", "scope", "recovery", "audit")  # MissionRunner order (approx.)

# (reason prefix, gate, position in the runner sequence). Longer/more specific prefixes first.
_RULES = (
    ("forbidden service", "recovery", 0.5),           # GATE 1b: recovery authorizer, before autonomy
    ("blocked_by_autonomy", "autonomy", 1),
    ("scope_violation", "scope", 2),
    ("tier ", "autonomy", 3),                           # "tier N approval refused" (GATE 4)
    ("recovery approval refused", "recovery", 4),
    ("no recovery dispatcher", "recovery", 4),
    ("no post-action health check", "recovery", 4),
    ("blocked_by_recovery", "recovery", 5),
    ("blocked_by_approval_binding", "autonomy", 5),
    ("resume ", "audit", 6),                            # idempotency / resume-state escalations
    ("fail-closed", "audit", 6),
)
_POS = {"killswitch": 0, "autonomy": 1, "scope": 2, "recovery": 4, "audit": 6}
REFUSALS = {"denied", "blocked", "escalated"}


def classify(status: str, reason: str) -> Optional[Dict[str, Any]]:
    """(gate, position) of the refusing gate for a refusal outcome, else None."""
    s, r = (status or "").lower(), (reason or "")
    if s not in REFUSALS:
        return None
    for prefix, gate, pos in _RULES:
        if r.startswith(prefix):
            return {"gate": gate, "pos": pos, "attributed": True}
    return {"gate": "audit", "pos": 6, "attributed": False}


# JV-GOV-104 (COUNCIL-fix1215-w3 item 4): ScopeGuard checks only the paths a step declares in
# `write_paths`. A step that declares none (absent or empty) passed the scope gate's position
# without any path being checked, so the record says `not_evaluated`, never `pass`. A step the
# caller does not have (step=None) is treated the same way: nothing shows a path was checked.
NOT_EVALUATED_SCOPE = {"result": "not_evaluated", "reason": "step declared no write_paths"}


def _declares_write_paths(step: Any) -> bool:
    wp = step.get("write_paths") if isinstance(step, dict) else getattr(step, "write_paths", None)
    return bool(wp)


def gates_for(status: str, reason: str, step: Any = None,
              error: Any = None) -> Dict[str, Dict[str, str]]:
    """Per-gate results for one outcome of `step` (the step actually run). Scope denial and
    `not_reached` are unchanged; a scope `pass` becomes `not_evaluated` when the step declared
    no write_paths. `error` is the outcome's error text (a FAILED dispatch carries it there)."""
    hit = classify(status, reason)
    out: Dict[str, Dict[str, str]] = {}
    if hit is None:
        out = {g: {"result": "pass", "reason": ""} for g in GATES}
    else:
        for g in GATES:
            if g == hit["gate"]:
                why = reason or status
                if not hit["attributed"]:
                    why = f"(gate inferred: unrecognised refusal) {why}"
                out[g] = {"result": "deny", "reason": why}
            elif _POS[g] < hit["pos"]:
                out[g] = {"result": "pass", "reason": ""}
            else:
                out[g] = {"result": "not_reached", "reason": ""}
    if out["scope"]["result"] == "pass" and not _declares_write_paths(step):
        out["scope"] = dict(NOT_EVALUATED_SCOPE)
    return _repo_scope(out, step, status, error)


def _repo_scope(out: Dict[str, Dict[str, str]], step: Any, status: str,
                error: Any) -> Dict[str, Dict[str, str]]:
    """JV-ARCH-601 W4-I (COUNCIL-fix1215-w11 item 3; design 3.6), on top of GOV-104: a
    repo_apply_patch step gets `not_evaluated (tool-level ScopeGuard on the task worktree)`, or
    `deny (tool-level)` when its error carries the tool-level ScopeGuard refusal. Refusals by an
    earlier gate and every other step keep their record. If the hook cannot be loaded, the GOV-104
    record stands (it never says `pass` for these steps)."""
    if not isinstance(step, dict) or step.get("action") != "repo_apply_patch":
        return out
    try:
        from jarvis_platform.tools import repo as _repo
    except Exception:   # noqa: BLE001
        return out
    return _repo.apply_scope_record(out, step, status, error)


def halted_gates(reason: str = "halted by kill switch") -> Dict[str, Dict[str, str]]:
    out = {g: {"result": "not_reached", "reason": ""} for g in GATES}
    out["killswitch"] = {"result": "deny", "reason": reason}
    return out


def dumps(g: Dict[str, Any]) -> str:
    return json.dumps(g, sort_keys=True)
