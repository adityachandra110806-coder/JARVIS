"""Dispatch-boundary result check: a tool that reports failure must not be recorded as success.

Many tools return `{"ok": False, ...}` instead of raising (`_common.run_cmd`, `batch2._common.safe`).
MissionRunner records any dispatcher return as DISPATCHED / audit ok, so without this check a refused
or failed tool ended the mission `done`. `CheckedDispatcher` wraps the real ToolDispatcher (which is
not modified) and turns an `ok is False` result into an exception, so the kernel records FAILED:

  * `ToolSafetyRefused` (a `ToolRefused`): the tool itself refused (the result says so). Final; the
    Mission Engine never re-plans around it.
  * `ToolFailed`: an ordinary failure (non-zero exit, fetch error, ...). Retriable by revision.

`NON_RETRIABLE_ERRORS` are the exception class names (as MissionRunner writes them into
`StepOutcome.error`: "<ClassName>: <message>") that the Mission Engine treats as final.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ._common import ToolError
from .dispatcher import ToolRefused


class ToolFailed(RuntimeError):
    """The tool ran and reported failure (`ok: False`). Ordinary, retriable failure."""


class ToolSafetyRefused(ToolRefused):
    """The tool reported that it refused the request (`ok: False` with a refusal marker). Final."""


# ToolRefused: dispatcher refusal (unknown action, tier below floor, scopes, malformed step).
# ToolError: a tool's own validation/containment/allowlist refusal.
NON_RETRIABLE_ERRORS = ("ToolRefused", "ToolSafetyRefused", "ToolError")
_REFUSAL_MARKERS = ("refused", "permissionerror", "toolerror", "toolrefused", "not permitted",
                    "not allowed", "not authorized", "not authorised", "denied")
_DETAIL_KEYS = ("error", "detail", "reason", "status", "message")
_CAP = 300


def is_non_retriable(error: Optional[str]) -> bool:
    """True when a StepOutcome.error string names a refusal the engine must not re-plan around."""
    if not isinstance(error, str):
        return False
    name = error.split(":", 1)[0].strip()
    return name in NON_RETRIABLE_ERRORS


def _detail(result: Dict[str, Any]) -> str:
    """Short, bounded description. stdout/stderr are deliberately NOT copied into the audit error."""
    parts: List[str] = []
    for k in _DETAIL_KEYS:
        v = result.get(k)
        if isinstance(v, str) and v:
            parts.append(f"{k}={v}")
    if result.get("timed_out") is True:
        parts.append("timed out")
    rc = result.get("returncode")
    if isinstance(rc, int) and not isinstance(rc, bool):
        parts.append(f"returncode={rc}")
    return ("; ".join(parts) or "tool reported ok=False")[:_CAP]


def check_result(action: Any, result: Any) -> Any:
    """Return `result` unchanged unless it is a dict whose `ok` is exactly False; then raise."""
    if not isinstance(result, dict) or result.get("ok") is not False:
        return result
    detail = _detail(result)
    low = detail.lower()
    refused = result.get("refused") is True or any(m in low for m in _REFUSAL_MARKERS)
    if refused:
        raise ToolSafetyRefused(f"{action}: tool refused: {detail}")
    raise ToolFailed(f"{action}: tool reported failure: {detail}")


class CheckedDispatcher:
    """Wraps a dispatcher: same call contract, but `ok: False` results raise (see module docstring).
    Refusal subclasses unknown to the engine are normalised to a known non-retriable name."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner

    @property
    def actions(self) -> List[str]:
        return list(getattr(self.inner, "actions", []) or [])

    def tier(self, action: str) -> Optional[int]:
        fn = getattr(self.inner, "tier", None)
        return fn(action) if callable(fn) else None

    def __call__(self, step: Any) -> Any:
        try:
            result = self.inner(step)
        except (ToolRefused, ToolError) as exc:
            if type(exc).__name__ in NON_RETRIABLE_ERRORS:
                raise
            raise ToolRefused(f"{type(exc).__name__}: {exc}") from None
        return check_result(step.get("action") if isinstance(step, dict) else None, result)

    def recovery(self, action: str, service: str) -> Any:
        fn = getattr(self.inner, "recovery", None)
        if not callable(fn):
            raise ToolRefused("no recovery dispatch available: refused")
        return check_result(action, fn(action, service))


def tool_catalog(dispatcher: Any) -> Optional[Dict[str, Dict[str, Any]]]:
    """{action: {"tier": int, "description": str}} from a dispatcher exposing `actions` and `tier()`;
    None when the dispatcher has no tool listing (the planner adapter then gets no catalog)."""
    actions = getattr(dispatcher, "actions", None)
    tier = getattr(dispatcher, "tier", None)
    if not isinstance(actions, (list, tuple)) or not callable(tier):
        return None
    inner = dispatcher
    while not hasattr(inner, "_tools") and hasattr(inner, "inner"):
        inner = inner.inner
    specs = getattr(inner, "_tools", {}) or {}
    out: Dict[str, Dict[str, Any]] = {}
    for a in actions:
        t = tier(a)
        if isinstance(t, bool) or not isinstance(t, int):
            t = 3          # a tool with no usable recorded tier is treated as tier 3 (fail closed)
        desc = (specs.get(a) or {}).get("description", "")
        out[a] = {"tier": t, "description": desc if isinstance(desc, str) else ""}
    return out
