"""Dispatch-boundary result check: a tool that reports failure must not be recorded as success.

Many tools return `{"ok": False, ...}` instead of raising (`_common.run_cmd`, `batch2._common.safe`).
MissionRunner records any dispatcher return as DISPATCHED / audit ok, so without this check a refused
or failed tool ended the mission `done`. `CheckedDispatcher` wraps the real ToolDispatcher (which is
not modified) and turns an `ok is False` result into an exception, so the kernel records FAILED:

  * `ToolSafetyRefused` (a `ToolRefused`): the tool itself refused (the result says so). Final; the
    Mission Engine never re-plans around it.
  * `ToolOutcomeUnknown`: the result marks a side effect that MAY have happened (`delivery ==
    "UNCONFIRMED"`, `side_effect_unknown: True` or `final: True`). Final: never re-run or re-planned,
    since a retry could repeat the side effect (e.g. send a WhatsApp message twice).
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


class ToolOutcomeUnknown(RuntimeError):
    """The tool reported failure, but its side effect MAY have happened (e.g. a WhatsApp message
    was submitted and no delivery evidence was seen). Final: re-running or re-planning could do
    the side effect twice (owner decision 5, 2026-12-10). A human must check before any retry."""


# Result keys by which a tool marks "the side effect may have happened" on an ok=False result.
UNKNOWN_DELIVERY = "UNCONFIRMED"


def side_effect_unknown(result: Dict[str, Any]) -> bool:
    """True when an ok=False result says its side effect may have happened (never retry it)."""
    return (result.get("delivery") == UNKNOWN_DELIVERY or result.get("side_effect_unknown") is True
            or result.get("final") is True)


# ToolRefused: dispatcher refusal (unknown action, tier below floor, scopes, malformed step).
# ToolError: a tool's own validation/containment/allowlist refusal.
# ToolOutcomeUnknown: a possibly-completed side effect (not a refusal; final all the same).
NON_RETRIABLE_ERRORS = ("ToolRefused", "ToolSafetyRefused", "ToolError", "ToolOutcomeUnknown")
OUTCOME_UNKNOWN_ERRORS = ("ToolOutcomeUnknown",)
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


def is_outcome_unknown(error: Optional[str]) -> bool:
    """True when a StepOutcome.error string says the step's side effect may have happened."""
    if not isinstance(error, str):
        return False
    return error.split(":", 1)[0].strip() in OUTCOME_UNKNOWN_ERRORS


def _detail(result: Dict[str, Any], cap: Optional[int] = _CAP) -> str:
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
    text = "; ".join(parts) or "tool reported ok=False"
    return text if cap is None else text[:cap]


def _safe_detail(result: Dict[str, Any], detail: str) -> str:
    """WP-07: the detail as it goes into the raised error (and from there into the audit OUTCOME
    row, the mission reason and the objection text): secrets redacted best-effort, redaction run
    BEFORE the cut so a secret is never left half-shown at the cap. If redaction is unavailable the
    unredacted bounded detail is used (the error text must never be lost)."""
    try:
        from jarvis_platform.evidence.redact import redact
        return redact(_detail(result, cap=None))[:_CAP]
    except Exception:
        return detail


def check_result(action: Any, result: Any) -> Any:
    """Return `result` unchanged unless it is a dict whose `ok` is exactly False; then raise."""
    if not isinstance(result, dict) or result.get("ok") is not False:
        return result
    detail = _detail(result)          # classification below reads the RAW text, exactly as before
    shown = _safe_detail(result, detail)
    if side_effect_unknown(result):
        # checked first: "may have happened" must never become a retriable ToolFailed
        raise ToolOutcomeUnknown(f"{action}: outcome unknown, not retried: {shown}")
    low = detail.lower()
    refused = result.get("refused") is True or any(m in low for m in _REFUSAL_MARKERS)
    if refused:
        raise ToolSafetyRefused(f"{action}: tool refused: {shown}")
    raise ToolFailed(f"{action}: tool reported failure: {shown}")


def _note_evidence(step: Any, result: Any) -> None:
    """WP-07 hook: hand the raw tool result to the evidence store (same thread; the Mission Engine
    collects it after the step). Records only: it can never change or block a dispatch result."""
    try:
        from jarvis_platform.evidence.store import note_result
        note_result(step, result)
    except Exception:
        pass


_MAX_REDACT_DEPTH = 32
WITHHELD = "[REDACTION FAILED: result withheld]"


def _redact_value(value: Any, depth: int = 0) -> Any:
    """A copy of `value` with every string VALUE (at any depth of dicts, lists and tuples) passed
    through evidence.redact. Keys, numbers, booleans and None are kept as they are."""
    from jarvis_platform.evidence.redact import redact_count
    if depth > _MAX_REDACT_DEPTH:
        raise ValueError("result nested too deeply to redact")
    if isinstance(value, str):
        return redact_count(value)[0] if value else value
    if isinstance(value, dict):
        return {k: _redact_value(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(v, depth + 1) for v in value]
    if isinstance(value, tuple):
        return tuple(_redact_value(v, depth + 1) for v in value)
    if isinstance(value, (bytes, bytearray)):
        return redact_count(bytes(value).decode("utf-8", "replace"))[0]
    return value


def redacted_result(result: Any) -> Any:
    """JV-SEC-404 (Council fix1215-w1 item 5): what a SUCCESSFUL dispatch returns to the kernel,
    which writes it verbatim into the append-only audit OUTCOME row. A redacted copy; the raw
    result was already handed to the evidence path (`_note_evidence`), which keeps its own
    counts and redaction metadata. A dict result with a string `stdout` / `stderr` also carries
    `stdout_sha256` / `stderr_sha256`: the SHA-256 of the ORIGINAL stream (UTF-8), so the row can
    be matched to the raw output without storing it. Best-effort pattern redaction, not a
    guarantee. Fail closed: if the copy cannot be built, the result is withheld, never passed raw."""
    try:
        clean = _redact_value(result)
        if isinstance(result, dict):
            import hashlib
            for name in ("stdout", "stderr"):
                raw = result.get(name)
                if isinstance(raw, str):
                    clean[f"{name}_sha256"] = hashlib.sha256(
                        raw.encode("utf-8", "replace")).hexdigest()
        return clean
    except Exception as exc:   # noqa: BLE001
        out: Dict[str, Any] = {"redaction_failed": True, "detail": WITHHELD,
                               "error_type": type(exc).__name__}
        if isinstance(result, dict) and isinstance(result.get("ok"), bool):
            out["ok"] = result["ok"]
        return out


class CheckedDispatcher:
    """Wraps a dispatcher: same call contract, but `ok: False` results raise (see module docstring).
    Refusal subclasses unknown to the engine are normalised to a known non-retriable name.
    A successful result is returned as a redacted copy (`redacted_result`, JV-SEC-404)."""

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
        _note_evidence(step, result)   # WP-07: keep returncode/stdout/stderr BEFORE ok=False raises
        # classification reads the ORIGINAL result; only a successful one is returned (redacted)
        return redacted_result(
            check_result(step.get("action") if isinstance(step, dict) else None, result))

    def recovery(self, action: str, service: str) -> Any:
        fn = getattr(self.inner, "recovery", None)
        if not callable(fn):
            raise ToolRefused("no recovery dispatch available: refused")
        result = fn(action, service)
        _note_evidence({"action": action, "service": service}, result)   # WP-07
        return redacted_result(check_result(action, result))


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
