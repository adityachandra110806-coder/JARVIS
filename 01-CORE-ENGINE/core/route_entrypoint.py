"""
route_entrypoint — the real, code-enforced replacement for the `/route` skill's
former prose gate-reenactment. Drives exactly one step of a mission per
process invocation: `python -m core.route_entrypoint` with one JSON payload
on stdin, one JSON result on stdout. `~/.claude/skills/route/SKILL.md` is the
orchestration that drives this, step by step, across a validated plan.

Why one step per process, not the whole plan
-----------------------------------------------
`MissionRunner.run()` walks an entire validated plan in one call, but its
single injected `approver` has no way to pause mid-run and obtain a *fresh*
human decision for a Tier-3 step it wasn't expecting — that requires
`AskUserQuestion`, which exists only in the interactive session invoking this
script, not inside a spawned Python subprocess. So this entry point calls
`MissionRunner.run_step()` for exactly one step, with any Tier-3 approval
decision *pre-obtained* by the caller (`/route`, via a real `AskUserQuestion`
call) before this process starts, passed in as `payload["approval"]`. Branch
traversal (`on_success`/`on_failure`/`next`) is therefore the orchestrator's
job too — `core.mission_runner.next_index()` is the same branch-selection
logic `run()` uses internally, exposed publicly so the orchestrator follows
it exactly rather than a hand-rolled copy.

What this script owns vs. what MissionRunner owns
-----------------------------------------------------
Every safety-relevant decision — halt, autonomy, scope, per-step approval
binding, recovery, idempotency, audit — is made by the real `MissionRunner`/
`Runtime` code, exactly as it exists, with no override parameter added
here. This script owns exactly four things beyond that:

  1. The preflight hard-stop (`rt.preflight()`), checked here in code before
     anything else is constructed — not left to prose that a future caller
     could forget. If `go` is `False`, this process refuses to construct a
     ledger, a dispatcher, or a `MissionRunner` at all.
  2. Constructing a `CodexCliDispatcher` from fixed, operator-supplied
     configuration (the top-level `dispatcher` payload key) — never from the
     step itself. See `build_dispatcher()`.
  3. Binding a pre-obtained Tier-3 approval to the specific step it was
     obtained for (`FixedApprover`) — the one thing `_approval_binding()`
     inside `MissionRunner` cannot do, because it recheck­s step *content*
     within a single call, not correspondence between what a human saw in a
     separate `AskUserQuestion` call and what this process was told to
     dispatch. See `FixedApprover`'s docstring — this exists because an
     earlier version of this file got it wrong (adversarial review,
     2026-08-20).
  4. JSON in/out, so `/route` can drive this as a subprocess and parse the
     result.

Recovery-type steps (a `service` field present) — A4, 2026-08-26
------------------------------------------------------------------
Per the Tier-1 milestone-1 scope decision, recovery-bearing steps were
originally refused before dispatch by `MissionRunner`'s own existing
behavior when `health_check=None` — this script unconditionally passed
`health_check=None`. That decision is superseded by A4 (see
`ORCHESTRATION_BOUNDARY.md` and `HANDOVER.md`'s A4 sections): this script
now always passes a real `SystemctlHealthCheck`, and routes any
`service`-bearing step to `RecoveryExecutor` instead of
`CodexCliDispatcher`. Since CR-3/F-074 that routing is enforced by
`MissionRunner._dispatch()` itself (this script passes `CodexCliDispatcher`
as `dispatcher` and `RecoveryExecutor` as `recovery_dispatcher`), formerly by
a `RecoveryAwareDispatcher` wrapper local to this script. The routing is
total and unconditional on `service` alone (never on the step's `action`
value), so a recovery-type step can never reach `CodexCliDispatcher`. `RecoveryExecutor` itself is the
sole enforcer of the closed `{start, stop, restart}` action vocabulary
(`core/recovery_executor.py`); every other safety-relevant decision for a
recovery step — authorization, blast radius, approval, concurrency,
idempotency, audit — is still made entirely by the pre-existing
`MissionRunner`/`Runtime` gate chain, unmodified by A4.

F-132 structural hold (JV-GOV-2262, Council fix1215-w1 item 11, 2026-12-15):
the paragraph above describes the A4 design, which is NOT wired today.
`run_one_step()` passes `recovery_dispatcher=None`, so MissionRunner's CR-3
refusal denies every service-bearing `/route` step and `RecoveryExecutor` is
never constructed for it.

Payload (stdin, one JSON object)
-----------------------------------
    {
      "mission_id": str,
      "index": int,
      "total_steps": int,             # for next_index()'s bounds check
      "step": {...},                  # the Step dict, exactly as validated
      "approval": {
        "approved": bool, "note": str, "principal": str | null,
        "content_digest": str,       # approval_digest(mission_id, index, reviewed_step)
        "step_id": str                # REQUIRED — the canonical
                                       #   step_id_for() value of the step
                                       #   this approval was actually
                                       #   obtained for. Mismatched or
                                       #   missing => refused, fail-closed.
                                       #   See FixedApprover's docstring.
      } | null,
      "dispatcher": {
        # codex_bin forbidden: executable comes from Runtime
        "sandbox_mode": str,          # default "workspace-write"
        "model": str | null,
        "timeout_seconds": number     # default 600
      } | null,
      "recovery": {
        # systemctl_bin forbidden: executable comes from Runtime
        "timeout_seconds": number,          # default 30 (RecoveryExecutor)
        "health_check_timeout_seconds": number  # default 10 (SystemctlHealthCheck)
        # JV-REL-851: both finite and > 0, and their sum + 10 s < 90 s
        # (RECONCILIATION_GRACE_SECONDS); otherwise exit 3, nothing dispatched
      } | null
    }

Output (stdout, one JSON object)
-------------------------------------
Always printed once the process has a `preflight` report, whether or not the
step dispatched:

    {
      "preflight": {...},             # rt.preflight()'s full report
      "dispatched": bool,             # False means: refused before MissionRunner
                                       #   was even constructed (preflight only)
      "index": int, "step_id": str, "correlation_id": str,
      "status": str, "reason": str, "risk_tier": int,
      "result": <json-safe>, "error": str | null,
      "next_index": int | null
    }

`dispatched: False` payloads omit every key past `preflight` — there is
nothing else to report, because nothing else was constructed. One exception
(Owner Decision 49): when `JARVIS_CODEX_BIN=disabled` (Codex-disabled mode,
selected only by `core/bootstrap.py`), a step without a `service` field is
refused after preflight, the F-105 payload check and `mission_id` validation, with
`{"preflight": {...}, "dispatched": false, "refused": "CODEX_DISABLED"}`;
no ledger, audit row, dispatcher or `MissionRunner` is created for it.
Service-bearing steps still go only to `RecoveryExecutor`.

Exit codes
--------------
    0  — ran to completion (regardless of step status; FAILED/DENIED/BLOCKED
         are legitimate step outcomes, not process failures)
    2  — preflight refused (go=False)
    3  — malformed payload (bad JSON, missing a required field)
    4  — SystemHalted raised (kill switch tripped mid-call)
    5  — mission_id failed core.identity validation
    6  — ClaimReconciled raised (a recovery step's admission claim was
         independently resolved by the reconciliation sweep,
         `core/reconciliation_sweep.py`, possibly after the real
         action already dispatched -- see A4's section below)
    7  — RecordRecoveryRetryExhausted raised (blast-radius accounting's
         bounded CAS retry exhausted after a real recovery attempt --
         the action may already have dispatched; only its durable
         accounting is uncertain -- see the RecoveryAuthorizer section
         below)
    8  — RecoveryAuthorizerUnavailable raised (the recovery-authorizer
         state store could not be opened after bounded cold-open
         retry -- always pre-dispatch, nothing has run yet -- see the
         RecoveryAuthorizer section below)

Recovery-admission persistence (A4, `core/reconciliation_sweep.py`) --
2026-09-03
------------------------------------------------------------------------
Recovery-type steps now use `PersistentRecoveryGuard`
(`infrastructure/persistent_guards.py`) via `build_guard_provider()`,
not the base `RecoveryGuard` -- durable, crash-recoverable per-claim
admission tracking. `PersistentRecoveryGuard.begin_attempt()` hard-
gates on a reconciliation-sweep heartbeat: a recovery step cannot
dispatch through this entry point unless
`python -m core.reconciliation_sweep` (a separate, periodically-
invoked, operator-scheduled script -- systemd timer or cron, not
started by this process) has run recently. `ClaimReconciled` (a
`RecoveryInFlight` subclass) can be raised from `begin_attempt()`
(pre-dispatch -- already handled by the existing `RecoveryInFlight`
refusal path, no change needed there) or from `end_attempt()`
(post-dispatch -- handled by the new exit-code-6 case above).

Recovery-authorizer blast-radius persistence (G-RECOVERYAUTH-WIRING-1,
Council CR-009-DEC-1) -- 2026-09-03
------------------------------------------------------------------------
Recovery-type steps now use `PersistentRecoveryAuthorizer`
(`core/persistent_recovery_authorizer.py`) via `build_recovery_authorizer()`,
not the base `RecoveryAuthorizer` -- durable, crash-recoverable
blast-radius (WIDTH/TOTAL) event tracking, lazily constructed only for
steps that declare a `service` (see `run_one_step()`). Without this,
blast-radius accounting was silently reset every single-step process,
since `Runtime.__init__` builds a fresh in-memory `RecoveryAuthorizer`
every time. `RecordRecoveryRetryExhausted` (exit code 7) and
`RecoveryAuthorizerUnavailable` (exit code 8) are this leg's two new
failure modes, structurally independent of `ClaimReconciled` and of
each other -- see `core/persistent_recovery_authorizer.py`'s module
docstring and `core/mission_runner.py`'s `_close_recovery()` docstring
for the full exception-priority argument.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from typing import Any, Callable, Dict, Optional

from core.bootstrap import Runtime
from core.codex_cli_dispatcher import CodexCliDispatcher
from core.identity import IdMode, InvalidId, validate
from core.idempotency import IdempotencyLedger
from core.mission_runner import (
    MissionRunner, Step, StepOutcome, ledger_path, next_index, step_id_for,
)
from core.persistent_recovery_authorizer import (
    RECOVERY_AUTHORIZER_RESOURCE_KEY,
    RECOVERY_AUTHORIZER_STATE_FILENAME,
    PersistentRecoveryAuthorizer,
    RecordRecoveryRetryExhausted,
    RecoveryAuthorizerUnavailable,
)
from core.recovery_executor import (
    RecoveryExecutor, SystemctlHealthCheck, is_finite_positive_timeout,
)
from core.safety import SystemHalted
from infrastructure.guards import RecoveryGuard
from infrastructure.persistent_guards import (
    RECONCILIATION_GRACE_SECONDS,
    RECOVERY_CLAIM_STATE_FILENAME,
    ClaimReconciled,
    PersistentRecoveryGuard,
    # Reused from the sibling RecoveryGuard leg rather than duplicated --
    # see G0-design-route-entrypoint-wiring-v2.md §4 for the rationale.
    _open_campaign_state_with_retry,
)


def approval_digest(mission_id: str, index: int, step: Step) -> str:
    """Compute before asking the human; carry this digest with their answer.

    This binds the reviewed JSON content and mission, not just a reusable ID.
    It is not a signature: the caller remains responsible for real consent.
    """
    import hashlib
    content = json.dumps(
        {"mission_id": mission_id, "index": index, "step": step},
        sort_keys=True, separators=(",", ":"), allow_nan=False,
    )
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


#: JV-SEC-102 (Council fix1215-w1 item 3a): actor prefix for a refused payload approval.
SELF_ASSERTED_PREFIX = "UNVERIFIED-SELF-ASSERTED:"
SELF_ASSERTED_REFUSAL = "self-asserted /route approval: no broker decision"
_CLAIMANT_LABEL_MAX = 64
_TIER_REASON = re.compile(r"^tier (-?\d+) requires explicit human approval")
_PAYLOAD_APPROVABLE_MAX_TIER = 2


def self_asserted_actor(claimed: Any) -> str:
    """`UNVERIFIED-SELF-ASSERTED:<label>`: the audit actor for a payload approval that was not
    honoured. `<label>` is the caller's own claim, JSON-escaped to ASCII (no control or
    non-ASCII character survives raw) and cut to 64 characters; a missing or non-string claim
    reads `UNKNOWN`. It names a claim, never an identity."""
    text = claimed.strip() if isinstance(claimed, str) else ""
    label = json.dumps(text, ensure_ascii=True)[1:-1][:_CLAIMANT_LABEL_MAX] if text else "UNKNOWN"
    return SELF_ASSERTED_PREFIX + (label.rstrip("\\") or "UNKNOWN")


def _payload_approval_may_apply(step: Any, reasons: Any) -> bool:
    """True only for the one ask a payload approval may still answer: MissionRunner's recovery
    ask (GATE 5) for a service-bearing step whose effective tier is 2 or lower. MissionRunner
    asks an approver in exactly two places: GATE 4, only for an effective tier >= 3 (its first
    reason is "tier N requires explicit human approval ..."), and GATE 5. Anything not positively
    recognised as the tier <= 2 recovery ask is treated as tier >= 3 (fail closed)."""
    if not isinstance(step, dict) or not step.get("service"):
        return False
    declared = step.get("risk_tier")
    if isinstance(declared, bool) or not isinstance(declared, int) \
            or declared > _PAYLOAD_APPROVABLE_MAX_TIER:
        return False
    try:
        texts = list(reasons)
    except TypeError:
        return False
    return not any(isinstance(r, str) and _TIER_REASON.match(r) for r in texts)


class FixedApprover:
    """An `Approver` backed by a single, pre-obtained human decision, bound
    to the specific step it was obtained for.

    The decision must already be real — obtained by `/route` calling
    `AskUserQuestion` (or an equivalent explicit pause) *before* invoking
    this process. A spawned Python subprocess has no way to pause and ask a
    human anything itself, so this class performs no interaction; it only
    carries the answer across the process boundary.

    Adversarial review (2026-08-20) found the first version of this class
    ignored `step` entirely, returning its pre-baked decision unconditionally
    regardless of which step it was handed. Nothing then prevented an
    approval obtained for one step from being attached — by an orchestrator
    bug, or a confused/adversarially-steered session following stale or
    manipulated mission context — to the payload for a DIFFERENT, more
    consequential step. `_approval_binding()`'s recheck in
    `core/mission_runner.py` cannot catch this by itself: it detects a step
    mutated *during* one `run_step()` call (approval-time and dispatch-time
    are effectively simultaneous in this one-step-per-process design), not a
    mismatch between what a human actually saw in `AskUserQuestion` and what
    this process was told to dispatch.

    Fixed by requiring the approval to carry the canonical `step_id_for()`
    value it was obtained for, and refusing — fail-closed, not raising —
    whenever the step actually handed to `__call__` doesn't match. This
    reuses the same identity `IdempotencyLedger` and `AuditLog` already key
    on; it is not a new id scheme. The check happens inside `__call__`
    itself (not only where this class is constructed) so it stays correct
    even if a future caller wires this class up differently.

    `approving_principal` is carried unchanged into the `Approver` result so
    `MissionRunner` can normalize it, record it as the approval actor, and bind
    it into the approval digest. `None` is intentional and becomes the explicit
    `UNKNOWN` marker; this adapter never fabricates a human identity.

    The caller must also compute `approval_digest(mission_id, index, step)`
    BEFORE asking the human, and carry that value as `content_digest`.
    Legacy ID-only approvals are refused: IDs do not identify action content.

    JV-SEC-102 (Council fix1215-w1 item 3a, 2026-12-15): a payload approval NEVER authorizes a
    step whose effective tier is 3 or higher. The digest is a public hash, the principal is
    free text and nothing is single-use, so the session that drives `/route` could approve its
    own Tier-3 step. Every such ask is denied here, whatever the payload says, and the denial
    is recorded under the actor `UNVERIFIED-SELF-ASSERTED:<bounded, escaped claimant label>`.
    Tier 2 and below is unchanged (see `_payload_approval_may_apply`). Tier-3 approval needs
    the verified approval broker (item 12), which is not wired.
    """

    def __init__(
        self,
        approved: bool,
        note: str,
        bound_step_id: Optional[str],
        index: int,
        approving_principal: Optional[str],
        *,
        mission_id: str = "",
        content_digest: Optional[str] = None,
    ) -> None:
        self._approved = approved is True
        self._note = str(note)
        self._bound_step_id = bound_step_id
        self._index = index
        self._approving_principal = approving_principal
        self._mission_id = mission_id
        self._content_digest = content_digest

    def __call__(self, step: Step, reasons):
        if not _payload_approval_may_apply(step, reasons):
            return False, SELF_ASSERTED_REFUSAL, self_asserted_actor(self._approving_principal)
        actual_step_id = step_id_for(step, self._index)
        if not self._bound_step_id or actual_step_id != self._bound_step_id:
            return False, (
                f"approval step_id mismatch: this approval was obtained for "
                f"step_id={self._bound_step_id!r}, but the step being "
                f"dispatched resolves to step_id={actual_step_id!r}. "
                f"Refusing rather than trusting the caller."
            ), self._approving_principal
        if (not self._mission_id or not self._content_digest
                or self._content_digest != approval_digest(self._mission_id, self._index, step)):
            return False, "approval content digest missing or mismatched", self._approving_principal
        return self._approved, self._note, self._approving_principal


class PayloadExecutableConfigError(ValueError):
    def __init__(self, code: str, fields: list[str]) -> None:
        self.code = code
        self.fields = fields
        super().__init__(code)


def _validate_executable_payload(payload: Dict[str, Any]) -> None:
    malformed = [name for name in ("dispatcher", "recovery")
                 if payload.get(name) is not None and not isinstance(payload[name], dict)]
    if malformed:
        raise PayloadExecutableConfigError("INVALID_EXECUTABLE_CONFIG_CONTAINER", malformed)
    forbidden = [f"{name}.{key}" for name, key in
                 (("dispatcher", "codex_bin"), ("recovery", "systemctl_bin"))
                 if isinstance(payload.get(name), dict) and key in payload[name]]
    if forbidden:
        raise PayloadExecutableConfigError("EXECUTABLE_OVERRIDE_FORBIDDEN", forbidden)
    _recovery_timeouts(payload.get("recovery"))


#: JV-REL-851 (COUNCIL-fix1215-w3 item 13): the recovery action timeout plus
#: the post-action probe timeout plus this margin must be STRICTLY inside the
#: reconciliation sweep's claim grace (RECONCILIATION_GRACE_SECONDS, 90 s), so
#: the sweep never releases a claim whose holder is still inside a bounded
#: action/probe. Bounded timeouts alone do not prove that the holder exited
#: (claim renewal is deferred, COUNCIL-fix1215-w0 item 13).
RECOVERY_TIMEOUT_MARGIN_SECONDS = 10.0
_RECOVERY_TIMEOUT_DEFAULTS = (("timeout_seconds", 30.0), ("health_check_timeout_seconds", 10.0))


def _recovery_timeouts(config: Optional[Dict[str, Any]]) -> tuple:
    """(action_timeout, probe_timeout) from the top-level `recovery` payload
    key, or PayloadExecutableConfigError("INVALID_RECOVERY_TIMEOUT") -- exit 3
    at `/route`, before any runner is constructed or anything is dispatched.
    Each value must be a finite, positive number (no NaN, infinity, bool or
    string), and their sum plus the margin must be < the 90 s grace."""
    config = config or {}
    values, bad = [], []
    for key, default in _RECOVERY_TIMEOUT_DEFAULTS:
        value = config.get(key, default)
        if not is_finite_positive_timeout(value):
            bad.append(f"recovery.{key}")
        values.append(value)
    if not bad and not (sum(values) + RECOVERY_TIMEOUT_MARGIN_SECONDS
                        < RECONCILIATION_GRACE_SECONDS):
        bad = [f"recovery.{key}" for key, _ in _RECOVERY_TIMEOUT_DEFAULTS]
    if bad:
        raise PayloadExecutableConfigError("INVALID_RECOVERY_TIMEOUT", bad)
    return float(values[0]), float(values[1])


class CodexDisabled(ValueError):
    """Owner Decision 49: Codex dispatch is disabled on this host
    (`JARVIS_CODEX_BIN=disabled`, read only by `core/bootstrap.py`)."""


#: Value of the `refused` key when `run_one_step()` refuses a non-service step
#: because Codex dispatch is disabled (Owner Decision 49).
CODEX_DISABLED_REFUSAL = "CODEX_DISABLED"


def codex_disabled(rt: Any) -> bool:
    """True only when the Runtime itself selected the disabled executable.
    Never read from the payload, the step or the live environment."""
    return bool(getattr(getattr(rt, "codex_executable", None), "disabled", False))


#: Value of the `refused` key when `run_one_step()` refuses a service-bearing
#: step in R1 mode (F-093 R1, CONTRACT-B6-R1 WP-C): the state writer has no
#: recovery verbs, so no recovery store may be opened by a jarvis process.
RECOVERY_NOT_AVAILABLE_IN_R1 = "RECOVERY_NOT_AVAILABLE_IN_R1"


def r1_mode(rt: Any) -> bool:
    """True when the Runtime was built in R1 mode (``rt.state`` set)."""
    state = getattr(rt, "state", None)
    return isinstance(state, str) and bool(state)


def _state_dir(rt: Any) -> str:
    return rt.state if r1_mode(rt) else rt.data


def _is_service_step(step: Any) -> bool:
    # Same test run_one_step() uses for the recovery path; anything else
    # (including a non-dict step) counts as a Codex step and is refused.
    return isinstance(step, dict) and bool(step.get("service"))


def build_dispatcher(rt: Any, config: Optional[Dict[str, Any]], *,
                     service_step: bool = False) -> CodexCliDispatcher:
    """The only place a `CodexCliDispatcher` is constructed for `/route`.

    Codex-disabled mode (Owner Decision 49, CONTRACT-B6-R1 r2.1): raises
    `CodexDisabled` unless `service_step` is True. Only `run_one_step()`
    passes `service_step=True`, for a service-bearing step; the dispatcher it
    then gets is bound to the `DisabledExecutable` (which refuses if ever
    called), and MissionRunner never calls it for a service step (CR-3).

    `workdir`/`app_root` come from `rt.workspace`/`rt.app` — the same
    operator-controlled environment variables `Runtime` itself is built from
    (`core/bootstrap.py`) — never from the step or any per-step data. Only
    `codex_bin`/`sandbox_mode`/`model`/`timeout_seconds` are
    caller-configurable, and only via the top-level `dispatcher` payload
    key, never per-step.
    """
    if codex_disabled(rt) and service_step is not True:
        raise CodexDisabled(
            "CODEX_DISABLED: Codex dispatch is disabled on this host (Decision 49)")
    config = config or {}
    return CodexCliDispatcher(
        executable=rt.codex_executable,
        workdir=rt.workspace,
        app_root=rt.app,
        sandbox_mode=config.get("sandbox_mode", "workspace-write"),
        model=config.get("model"),
        timeout_seconds=float(config.get("timeout_seconds", 600.0)),
    )


def build_recovery_executor(rt: Any, config: Optional[Dict[str, Any]]) -> RecoveryExecutor:
    """The only place a `RecoveryExecutor` is constructed for `/route`.

    `systemctl_bin`/`timeout_seconds` are caller-configurable only via the
    top-level `recovery` payload key, mirroring `build_dispatcher()`'s own
    contract for `dispatcher` — never from the step or any per-step data.
    """
    action_timeout, _probe_timeout = _recovery_timeouts(config)   # JV-REL-851
    return RecoveryExecutor(
        executable=rt.systemctl_executable,
        timeout_seconds=action_timeout,
    )


def build_guard_provider(rt: Any) -> Callable[[str], RecoveryGuard]:
    """The only place a `PersistentRecoveryGuard` is constructed for
    `/route`. `campaign_state_db_path` lives in `rt.data`, alongside
    every other `JARVIS_DATA`-rooted store -- a distinct file from
    `RecoveryGuard`'s own reservation-lease db (`_guard_for()` already
    calls `use_reservation_store()` unconditionally on whatever this
    provider returns, so that wiring needs no change here). Per
    Council Decision `JARVIS-A5-CAMPAIGN-CR-006-DEC-1`'s explicit
    scheduler-first sequencing: `PersistentRecoveryGuard`'s
    `begin_attempt()` hard-gates on a reconciliation-sweep heartbeat
    (`infrastructure/persistent_guards.py`, `core/reconciliation_sweep.py`)
    -- a recovery step now genuinely cannot dispatch through this
    entry point unless `python -m core.reconciliation_sweep` has run
    recently, structurally, not merely by deployment discipline.
    """
    claim_state_path = os.path.join(_state_dir(rt), RECOVERY_CLAIM_STATE_FILENAME)

    def _provider(service: str) -> PersistentRecoveryGuard:
        return PersistentRecoveryGuard(
            service=service,
            campaign_state_db_path=claim_state_path,
        )
    return _provider


def build_recovery_authorizer(rt: Any) -> PersistentRecoveryAuthorizer:
    """The only place a `PersistentRecoveryAuthorizer` is constructed
    for `/route`, and only reached for a service-bearing recovery step
    (see the lazy-construction call site in `run_one_step()`) — unlike
    `build_guard_provider()`'s returned closure, this is called directly
    and unconditionally-once-reached, since `BlastRadius` state is
    deployment-wide, not per-service, so there is no per-service
    laziness to preserve the way `_guard_for()`'s per-claim caching
    does. Reuses `rt.recovery`'s already-bootstrapped `pre_authorized`/
    `radius` (parsed once, correctly, by `core/bootstrap.py` from
    `JARVIS_AUTORECOVER_SERVICES`/`JARVIS_BLAST_WIDTH`/`JARVIS_BLAST_TOTAL`)
    rather than re-parsing the environment here — avoids a second,
    potentially-drifting copy of that parsing logic in a file this
    campaign has no reason to duplicate it into.

    Raises `RecoveryAuthorizerUnavailable` — not `sqlite3.OperationalError`
    directly — if cold-open retry is exhausted; see
    G0-design-route-entrypoint-wiring-v3.md, Finding 3. Deliberately
    narrow: only the one `_open_campaign_state_with_retry()` call below
    is wrapped, so an unrelated `sqlite3.OperationalError` from
    anywhere else in this process (the idempotency ledger, the audit
    log) is never caught or misclassified here.
    """
    state_path = os.path.join(_state_dir(rt), RECOVERY_AUTHORIZER_STATE_FILENAME)
    try:
        cs = _open_campaign_state_with_retry(state_path)
    except sqlite3.OperationalError as exc:
        raise RecoveryAuthorizerUnavailable(
            f"could not open recovery-authorizer state store for "
            f"{rt.data!r} after bounded cold-open retry: {exc}"
        ) from exc
    return PersistentRecoveryAuthorizer(
        cs=cs,
        resource_key=RECOVERY_AUTHORIZER_RESOURCE_KEY,
        pre_authorized=rt.recovery.pre_authorized,
        radius=rt.recovery.radius,
    )


def build_health_check(rt: Any, config: Optional[Dict[str, Any]]) -> SystemctlHealthCheck:
    """The only place a `SystemctlHealthCheck` is constructed for `/route`.

    Shares the top-level `recovery` payload key's `systemctl_bin` with
    `build_recovery_executor()` (same underlying binary), with its own
    `health_check_timeout_seconds` — the POST-action probe is expected to be
    fast and is deliberately not tied to the action's own timeout.
    """
    _action_timeout, probe_timeout = _recovery_timeouts(config)   # JV-REL-851
    return SystemctlHealthCheck(
        executable=rt.systemctl_executable,
        timeout_seconds=probe_timeout,
    )


def _close_step_resources_after_failure(
    runner: Any, ledger: IdempotencyLedger, primary: BaseException,
) -> None:
    """Best-effort cleanup of both `runner` and `ledger` while a real
    exception (`primary`) is already propagating -- MUST NOT raise, and
    MUST NOT let a secondary close() failure replace `primary`. Every
    resource still gets its own close attempt regardless of whether an
    earlier one failed, mirroring `core/mission_runner.py`'s own
    `_close_recovery()`/`MissionRunner.close()` "attempt everything, log
    secondary failures" discipline."""
    runner_exc: Optional[BaseException] = None
    if runner is not None:
        try:
            runner.close()
        except BaseException as exc:  # noqa: BLE001 - logged, never re-raised here
            runner_exc = exc
    ledger_exc: Optional[BaseException] = None
    try:
        ledger.close()
    except BaseException as exc:  # noqa: BLE001 - logged, never re-raised here
        ledger_exc = exc
    if runner_exc is None and ledger_exc is None:
        return
    try:
        if runner_exc is not None:
            print(
                f"run_one_step: runner.close() raised "
                f"{type(runner_exc).__name__}: {runner_exc} -- pre-empted by "
                f"already-propagating {type(primary).__name__}: {primary}",
                file=sys.stderr,
            )
        if ledger_exc is not None:
            print(
                f"run_one_step: ledger.close() raised "
                f"{type(ledger_exc).__name__}: {ledger_exc} -- pre-empted by "
                f"already-propagating {type(primary).__name__}: {primary}",
                file=sys.stderr,
            )
    except BaseException:  # noqa: BLE001 - logging must never mask `primary`
        pass


def run_one_step(payload: Dict[str, Any], rt: Optional[Any] = None) -> Dict[str, Any]:
    """The testable core. `rt` is normally `None` in production — a fresh
    `Runtime()` is built from the environment; tests inject a pre-built `rt`
    pointed at a throwaway environment instead of monkeypatching globals.
    """
    if rt is None:
        rt = Runtime()

    preflight = rt.preflight()
    if not preflight["go"]:
        return {"preflight": preflight, "dispatched": False}

    _validate_executable_payload(payload)

    mission_id = payload["mission_id"]
    # Fail closed on a malformed/arbitrary mission_id rather than accepting
    # any string: a colliding or malformed id would still fail closed at the
    # ledger (no double-execution), but could muddy audit correlation ids
    # across unrelated missions (adversarial review, 2026-08-20). SKILL.md
    # §0.2 already instructs generating this via core.identity's own public
    # API — this enforces that in code rather than trusting the prose.
    validate(mission_id, IdMode.STRICT, field="mission_id")

    # Owner Decision 49: in Codex-disabled mode a non-service step has no
    # dispatcher to go to. Fixed order (CONTRACT-B6-R1 r2 N-6): preflight ->
    # F-105 payload check -> validate(mission_id) -> this refusal. It returns
    # before any recovery authorizer, ledger, dispatcher or MissionRunner is
    # built, so no ledger row and no audit row exist for it.
    # F-093 R1 (CONTRACT-B6-R1 5.2 order): a service-bearing step in R1 mode
    # is refused here, before any recovery authorizer, guard, claim store,
    # ledger, dispatcher or MissionRunner exists.
    if r1_mode(rt) and _is_service_step(payload.get("step")):
        return {"preflight": preflight, "dispatched": False,
                "refused": RECOVERY_NOT_AVAILABLE_IN_R1}

    disabled = codex_disabled(rt)
    if disabled and not _is_service_step(payload.get("step")):
        return {"preflight": preflight, "dispatched": False,
                "refused": CODEX_DISABLED_REFUSAL}

    index = int(payload.get("index", 0))
    step: Step = payload["step"]
    total_steps = int(payload.get("total_steps", index + 1))

    if step.get("service"):
        # Lazy, service-gated — see build_recovery_authorizer()'s own
        # docstring. A non-recovery step never touches this and rt.recovery
        # stays the base RecoveryAuthorizer Runtime.__init__ already built.
        previous_recovery = rt.recovery
        rt.recovery = build_recovery_authorizer(rt)
        # Close the just-replaced authorizer's own durable connection
        # rather than relying on garbage collection: rt (and therefore
        # rt.recovery) can outlive a single call here when a long-lived
        # driver reuses the same Runtime across many steps
        # (core/continuous_cycle.py's loop passes the identical `rt` to
        # every run_one_step() call). The base RecoveryAuthorizer
        # Runtime.__init__() built has no close() of its own, so this is a
        # no-op on the very first service-bearing step.
        if hasattr(previous_recovery, "close"):
            previous_recovery.close()

    approval = payload.get("approval")
    approver = (
        FixedApprover(
            approval["approved"], approval.get("note", ""),
            approval.get("step_id"), index, approval.get("principal"),
            mission_id=mission_id, content_digest=approval.get("content_digest"),
        )
        if approval else None
    )

    recovery_config = payload.get("recovery")
    factory = getattr(rt, "ledger_factory", None)
    if callable(factory):
        ledger = factory()
    else:
        # REVIEW-C2 L-2: an R1 runtime (state directory set) never opens a
        # local ledger; same refusal as jarvis_platform.__main__.runner_ledger.
        if r1_mode(rt):
            from core.state_protocol import StateWriterRefused
            raise StateWriterRefused(
                "R1_LEDGER_FACTORY_MISSING",
                "R1 runtime without a ledger_factory: refusing to open a local ledger")
        ledger = IdempotencyLedger(ledger_path(rt))
    runner = None
    try:
        # Disabled mode reaches here only for a service-bearing step, which
        # MissionRunner routes only to `recovery_dispatcher` (CR-3); its
        # ordinary dispatcher is bound to the DisabledExecutable and refuses
        # if ever called (r2.1 F-6).
        # The enabled-mode call is unchanged from before Decision 49.
        dispatcher = (build_dispatcher(rt, payload.get("dispatcher"), service_step=True)
                      if disabled and _is_service_step(step)
                      else build_dispatcher(rt, payload.get("dispatcher")))
        runner = MissionRunner(
            rt, mission_id, dispatcher,
            ledger=ledger, approver=approver,
            health_check=build_health_check(rt, recovery_config),
            # JV-GOV-2262 / F-132 (Council fix1215-w1 item 11): `/route`
            # injects NO recovery dispatcher. MissionRunner's existing CR-3
            # refusal ("no recovery dispatcher injected") then denies every
            # service-bearing step before dispatch, so the bound `systemctl`
            # is structurally unreachable from here rather than held off by
            # configuration alone. `build_recovery_executor()` stays defined
            # but unwired; wiring it again needs its own Council ruling
            # (preconditions: GOV-1400, GOV-850, REL-851 and the verified
            # approval broker).
            recovery_dispatcher=None,
            guard_provider=build_guard_provider(rt),
            actor="route",
        )
        outcome: StepOutcome = runner.run_step(step, index)
    except BaseException as primary:
        # A cleanup failure here must never REPLACE a real exception
        # already propagating from run_step() (SystemHalted,
        # ClaimReconciled, etc.) -- main()'s own handlers dispatch on the
        # specific exception type, so masking one behind an unrelated
        # guard-close/ledger-close failure would route a real halt/
        # reconciliation signal into the wrong (or no) handler. Attempt
        # every cleanup step regardless, but always re-raise `primary`.
        # Mirrors core/mission_runner.py's own `_close_recovery()`
        # "preserve the primary failure, log secondary failures" discipline
        # (independent adversarial review, 2026-09-24, flagged the earlier
        # plain nested try/finally here for not preserving that priority).
        _close_step_resources_after_failure(runner, ledger, primary)
        raise
    else:
        # No primary failure to protect -- a close() exception here is the
        # only failure and should propagate normally, same as before.
        try:
            if runner is not None:
                runner.close()
        finally:
            ledger.close()

    nxt = next_index(step, index, outcome, total_steps)
    return {
        "preflight": preflight,
        "dispatched": True,
        "index": outcome.index,
        "step_id": outcome.step_id,
        "correlation_id": outcome.correlation_id,
        "status": outcome.status.value,
        "reason": outcome.reason,
        "risk_tier": outcome.risk_tier,
        "result": outcome.result,
        "error": outcome.error,
        "next_index": nxt,
    }


def main(argv=None) -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(json.dumps({"error": f"malformed JSON payload: {exc}"}))
        return 3
    if not isinstance(payload, dict) or "mission_id" not in payload or "step" not in payload:
        print(json.dumps({"error": "payload must be an object including 'mission_id' and 'step'"}))
        return 3

    from core.f108_supervision import supervise
    try:
        result = supervise(payload)
    except PayloadExecutableConfigError as exc:
        print(json.dumps({"error": {"code": exc.code, "fields": exc.fields},
                          "dispatched": False}, separators=(",", ":")))
        return 3
    except SystemHalted as exc:
        print(json.dumps({"error": f"SystemHalted: {exc}", "halted": True}))
        return 4
    except InvalidId as exc:
        print(json.dumps({"error": f"invalid mission_id: {exc}"}))
        return 5
    except ClaimReconciled as exc:
        # The real recovery action may have already dispatched --
        # end_attempt() can raise this after dispatch, when a
        # background reconciliation sweep independently resolved this
        # claim as crashed. mission_runner.py's own ledger/audit/blast-
        # radius accounting all resolve honestly regardless (see
        # infrastructure/persistent_guards.py's module docstring); this
        # handler's only job is to report that honestly in this
        # script's own documented JSON contract instead of an unhandled
        # traceback and no output at all. Not a SystemHalted (the kill
        # switch is unaffected, autonomy is unaffected) -- a distinct
        # signal, not folded into `halted`.
        print(json.dumps({
            "error": f"recovery admission reconciled during dispatch: {exc}",
            "reconciled": True,
        }))
        return 6
    except RecordRecoveryRetryExhausted as exc:
        # Mirrors ClaimReconciled's precedent exactly: the real recovery
        # action may already have dispatched (record_recovery runs in a
        # finally, after the attempt, via _close_recovery()) -- this is
        # an honest report of blast-radius accounting uncertainty for
        # this one attempt, not a SystemHalted (kill switch unaffected,
        # autonomy unaffected) and not a security-relevant denial
        # (authorize()'s own decisions, made before dispatch, are
        # entirely unaffected -- see Gap E's disclosure,
        # core/persistent_recovery_authorizer.py). _close_recovery()'s
        # own priority ordering guarantees this is only ever what
        # reaches here when nothing higher-priority (SystemHalted, a
        # captured probe failure, ClaimReconciled, another active
        # exception) was already propagating.
        print(json.dumps({
            "error": f"blast-radius accounting retry exhausted: {exc}",
            "blast_radius_uncertain": True,
        }))
        return 7
    except RecoveryAuthorizerUnavailable as exc:
        # Unlike RecordRecoveryRetryExhausted, this can only be raised
        # before MissionRunner is even constructed (see the lazy-
        # construction call site in run_one_step()) -- nothing has
        # dispatched, no ledger claim exists, no audit intent was
        # recorded. A clean pre-dispatch refusal, not a mid-action
        # uncertainty.
        print(json.dumps({
            "error": str(exc),
            "recovery_authorizer_unavailable": True,
        }))
        return 8

    if result.get("cli_exit") == 3 and isinstance(result.get("error"), dict):
        print(json.dumps({"error": result["error"], "dispatched": False},
                         separators=(",", ":")))
        return 3
    print(json.dumps(result, default=str))
    if result.get("status") == "legacy_exception":
        return result["cli_exit"]
    if result.get("status") == "uncertain":
        return 9
    return 0 if result.get("dispatched", False) else 2


if __name__ == "__main__":
    raise SystemExit(main())
