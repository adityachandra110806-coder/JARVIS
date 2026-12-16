"""
Mission runner — the persisted execution boundary for `/route` §4.

Why this module exists
----------------------
Every safety gate in H0 is individually implemented and individually tested.
What has never existed as code is the *order in which they are called*. That
ordering lives today in `~/.claude/skills/route/SKILL.md` §4 — prose that a
language model is trusted to follow, from memory, on every step of every
mission. `core/safety.py` states the principle this violates:

    "A control cannot be enforced by the component it constrains."

A gate sequence enforced only by the model that wants to dispatch is exactly
that. This module makes the sequence executable, so that skipping a gate is a
test failure rather than a wording change.

What this module is NOT
-----------------------
It does not plan, it does not call a model, it does not run a tool, and it does
not loop as a daemon. Every gate decision below is a call to an existing public
method on an existing class; this module decides *what order to ask in* and
*what to do with the answer*. There is no `force=`, `override=`, or `trust=`
parameter anywhere in it, no `operator=True` call, and no `reset_breaker()`
call.

It is not, however, entirely free of policy, and claiming otherwise would be
the kind of overstatement this codebase exists to avoid. It owns exactly two
local constants, both fail-closed and both documented at their definition:

  * `HUMAN_APPROVAL_TIER` (= 3) — which tier band is the human-approval path
    rather than an autonomy-level block. This mirrors `core/autonomy.py`'s
    private `_MAX_UNATTENDED_TIER`, in which no level admits Tier 3.
  * `UNDECLARED_RISK_TIER` (= 3) — the tier assumed for a step that declares
    none, so a malformed plan is treated as maximally dangerous.

Both are named, not inlined, so that a change to `core/autonomy.py`'s tier
policy has one obvious place to be reflected here.

Planning (Fable), human approval interaction, and implementation dispatch
(Sol) stay outside the repository, in the skill. They reach this module as
injected callables: `dispatcher`, `recovery_dispatcher`, `approver`,
`health_check`. See
ORCHESTRATION_BOUNDARY.md.

Exception discipline
--------------------
`SystemHalted` is never caught. It propagates out of `run_step()` and out of
`run()`, aborting the mission where it was raised — a halt mid-mission stops
the mission mid-mission. Accumulated outcomes stay readable on the runner
(`runner.report()`), so a caller that catches it still gets the partial trail
without this module ever having swallowed the halt.

`AutonomyViolation` and `ScopeViolation` are caught at exactly one place each,
solely to record the refusal in the audit trail and end the step. They are
never discarded: the exception text is carried into the audit `reason`, into
`StepOutcome.error`, and into the returned report. A caught violation can only
ever produce a *non*-dispatch.

Any other unexpected exception raised before the dispatch boundary fails
closed: no dispatch, an audit `deny`, and a BLOCKED outcome. An unexpected
exception raised after the dispatch boundary is re-raised rather than
reported as "blocked", because claiming a step never ran when it may have is
the one lie this system's audit trail must never tell.

Audit shape
-----------
A step that never dispatches writes an AUTHORIZATION row with
`decision="deny"` and no INTENT row. That is deliberate. `AuditLog`'s INTENT
phase means "the tool call is about to happen, and if you find no OUTCOME the
action MAY have executed" — writing INTENT for a step that was refused would
make `reconstruct()` report UNKNOWN ("may have executed") for something that
provably did not. `reconstruct()` resolves an authorization-deny to DENIED
with `intended=None`, which is the honest reading.

Step schema
-----------
Consumes the schema `/route` §2 requires the planner to emit, and which
`core.plan_safety.validate_plan_graph()` validates for graph shape only
(acyclicity, depth, step count, reachability — never a step's own fields).
This module DOES re-validate the fields below, via `validate_step()`, on
every step before any of it runs — see `MalformedStep`'s docstring for why
that boundary exists here rather than in `plan_safety`. The `Step` TypedDict
further down formalizes this same shape as a static type; see its own
docstring for why that is documentation, not a second check.

    action              str   — tool/verb name, recorded as the audit `tool`
    risk_tier           int   — consumed by AutonomyDial; missing means 3
    description         str   — human-readable, carried in the audit payload
    on_success/         int   — forward-only branch indices
    on_failure/next
    side_effect_free    bool  — consumed by IdempotencyLedger; missing means False
    service             str   — recovery-type steps only; presence marks the
                                step as a service-recovery action
    write_paths         list  — orchestrator-level: paths the step will write,
                                each passed through ScopeGuard.check_path().
                                Declared paths only — see ORCHESTRATION_BOUNDARY.md
                                §2: this is not a sandbox.
    verifier            str   — orchestrator-level: names a concrete, already
                                existing read-only verification operation. Only
                                consulted for `has_verifier` on resume; this
                                module never executes it and never invents one.
    dependencies_healthy bool — recovery steps only; passed to may_recover();
                                missing means False. Fail closed like every
                                other omittable flag above: this is unverified
                                planner input with no independent backstop
                                anywhere in the gate chain (unlike risk_tier,
                                which RecoveryAuthorizer cross-checks), so an
                                absent value must not read as "healthy".
"""

from __future__ import annotations

from core.f108_errors import UncertainDispatch

import hashlib
import inspect
import json
import os
import re
import sys
from dataclasses import dataclass
from enum import Enum
from typing import (
    Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple, TypedDict, Union,
)

from core.autonomy import AutonomyViolation
from core.idempotency import IdempotencyLedger, LeaseOutcome, ResumeAction
from core.identity import CROCKFORD_ALPHABET, ID_LENGTH, EntityType, IdMode, validate
from core.plan_safety import PlanBudget
from core.recovery_authorization import RecoveryVerdict
from core.safety import SystemHalted
from core.tool_registry import known_risk_tier
from infrastructure.guards import RecoveryGuard, RecoveryInFlight
from security.scope_guard import ScopeViolation

LEDGER_FILENAME = "jarvis_intent.db"
RECOVERY_GUARD_FILENAME = "jarvis_recovery_guard.db"

#: The tier band whose refusal by `AutonomyDial.check_execution()` means "a
#: human must decide", rather than "the dial is set too low". `core/autonomy.py`
#: owns the policy: its `_MAX_UNATTENDED_TIER` has no entry admitting Tier 3 at
#: any level, so a Tier 3 refusal is never a level problem — provided the level
#: permits execution at all. That proviso is checked against the public
#: `AutonomyDial.permits_execution(0)`, never re-derived from the private table.
HUMAN_APPROVAL_TIER = 3

#: The tier assumed for a step that declares none. Fail closed: an undeclared
#: tier is treated as the most dangerous band, not the least.
UNDECLARED_RISK_TIER = 3


# --------------------------------------------------------------------------
# The injection contract: Step, Dispatcher, Approver, HealthCheck
# --------------------------------------------------------------------------
#
# Static typing only. None of the four below is `@runtime_checkable`; nothing
# in this module calls `isinstance()` against them; adding them changes no
# runtime behavior. They formalize, as types, the seam `ORCHESTRATION_BOUNDARY.md`
# §2 already documents in prose: `dispatcher`, `approver`, and `health_check`
# are supplied by the caller (the `/route` skill), and the step schema is the
# shape this module already reads and validates via `validate_step()`.
#
# This repository has no type checker configured anywhere (no mypy/pyright
# config, no `py.typed`) — nothing statically enforces these signatures
# either. `tests/test_mission_runner.py::test_step_protocol_signatures_match_the_real_call_sites`
# is what actually catches drift between a Protocol's declared arity and the
# real `self.dispatcher(...)` / `self.approver(...)` / `self.health_check(...)`
# call sites, by reading both with `inspect`/`ast` rather than trusting either.

class Step(TypedDict, total=False):
    """The plan-step shape this runner reads — formalized as a static type,
    not a second check.

    Every real step arrives as parsed JSON from an LLM planner. `json.load()`
    returns `Any`, and `Any` is assignable to anything, so at the boundary
    that actually matters this type guarantees nothing: `validate_step()` is
    the real boundary. If touching code here tempts you to relax
    `validate_step()` because `Step` already "says" a field has some shape,
    re-read `MalformedStep`'s docstring first — that is precisely the
    reasoning it exists to refuse.

    `total=False` because every field is optional by this module's own
    fail-closed defaults (see the module docstring's "Step schema" section).
    What `validate_step()` actually enforces differs field by field:

      step_id                — checked when present: non-empty str
      action                  — checked when present: str
      risk_tier                — checked when present: non-negative int, not bool
      description               — NOT checked; any JSON-serializable shape flows through
      on_success/on_failure/next — checked when present: int index or omitted
      side_effect_free           — checked when present: real bool, not a string
      service                     — checked when present: non-empty str (explicit None == absent)
      write_paths                  — checked when present: list or tuple of non-empty str
      verifier                      — checked when present: non-empty str
      dependencies_healthy            — checked when present: real bool
      step_id, args                   — used in code, not named in the prose schema above
    """
    step_id: str
    action: str
    risk_tier: int
    description: str
    on_success: Optional[int]
    on_failure: Optional[int]
    next: Optional[int]
    side_effect_free: bool
    service: Optional[str]
    write_paths: Union[List[str], Tuple[str, ...]]
    verifier: str
    dependencies_healthy: bool
    args: Any


class Dispatcher(Protocol):
    """The single dispatch boundary. Matches `_dispatch()`'s only call site:
    `self.dispatcher(step)` — one positional argument, any return.
    """

    def __call__(self, step: Step, /) -> Any: ...


class RecoveryDispatcher(Protocol):
    """The recovery-step dispatch boundary. Matches `_dispatch()`'s only
    service-branch call site: `self.recovery_dispatcher(action, service)` —
    two positional arguments, any return (e.g. `RecoveryExecutor`).

    Routing between this and `Dispatcher` is decided by `MissionRunner`
    itself, unconditionally, from the step's `service` field (CR-3/F-074):
    a `service`-bearing step can never reach `dispatcher`, whatever the
    caller wired in.
    """

    def __call__(self, action: Any, service: str, /) -> Any: ...


class Approver(Protocol):
    """A real human decision. Matches `_ask_approval()`'s only call site:
    `self.approver(step, list(reasons))` — two positional arguments, returns
    `(approved, note, approving_principal)`.

    `reasons` is typed `Sequence[str]` here — the contract an approver
    implementation should accept — even though the runner itself always
    passes a freshly built `list` (a defensive copy of the reasons this
    module computed; see the comment at the call site). That remains a
    runtime choice this Protocol does not require or relax.

    `approving_principal` is the identity asserted by the approval source.
    Callers that cannot provide one must return `None`; the runner records that
    absence explicitly as `UNKNOWN` rather than inventing an operator identity.

    The return type says `Tuple[bool, str, Optional[str]]`. At runtime this is checked far
    more strictly than that: `_ask_approval()` requires the first element to
    be the *literal* `True` or `False` (`bool("deny")` is `True`, and this
    file uses "approve"/"deny" strings everywhere else, which is exactly the
    mistake that check exists to catch) and raises `MalformedApproval`
    otherwise. This Protocol documents the intended shape; it does not
    perform or replace that check, and the check must not be deleted as
    "redundant" on the strength of this type existing.
    """

    def __call__(
        self, step: Step, reasons: Sequence[str], /
    ) -> Tuple[bool, str, Optional[str]]: ...


class HealthCheck(Protocol):
    """The POST-action probe for recovery steps — "not the restart command",
    per `RecoveryGuard.end_attempt()`'s own docstring. Matches
    `_probe_recovered()`'s only call site: `self.health_check(service)` — one
    positional argument, returns `bool`.

    Like `Approver`, the actual call site now strictly enforces this:
    `_probe_recovered()` requires the literal `True`/`False` this Protocol
    promises via `isinstance(result, bool)` — a probe returning a truthy
    non-bool (e.g. the string `"DOWN"`) fails closed as not-recovered rather
    than being coerced. Formerly a real, separately-tracked defect (see
    ORCHESTRATION_BOUNDARY.md §4b item 3); closed under milestone C3.
    """

    def __call__(self, service: str, /) -> bool: ...


class MalformedApproval(ValueError):
    """The injected approver returned something that is not an explicit boolean.

    Raised before any approval row is written, and handled by the caller's
    fail-closed path, so an approver whose contract is broken produces a BLOCKED
    step rather than a dispatch.
    """


class MalformedStep(ValueError):
    """A plan step's shape cannot be trusted by the gates that read it.

    Every field below is read by a gate and then acted on. Python's coercions
    are hostile here in a way that is easy to miss and was missed repeatedly:

      * a bare string is iterable, so `write_paths="pytest.ini"` iterates to ten
        single characters and ScopeGuard never sees the real path
      * `bool` is a subclass of `int`, so `risk_tier=False` is Tier 0
      * `bool("false")` is True, so a string-typed JSON boolean inverts
      * `""` is falsy, so `service=""` silently means "not a recovery step" and
        skips the authorizer, the guard, and the health-check requirement

    None of these are exotic. They are the shapes an LLM planner emits when it
    is slightly wrong, and `validate_plan_graph()` inspects none of them — it
    validates the branch graph, not the step schema (its own docstring is
    explicit that `risk_tier` is "consumed later ... not by validate_plan_graph
    itself"). So the schema boundary lives here, and it fails closed: a step
    whose shape is not exactly right does not run.
    """


class UnsupportedPlanBudget(ValueError):
    """The plan was validated under traversal semantics this runner does not implement.

    `PlanBudget` is a public, parameterised contract: `validate_plan_graph()`
    proves reachability under whatever budget it is handed. `_next_index()`
    implements exactly one of those readings — the strict default. Under
    `fallthrough_on_unhandled_branch=True`, `core/plan_safety.py` accepts a plan
    on the understanding that a step with an inapplicable branch key still falls
    through to the next index; this runner stops instead. The plan would be
    validated as fully reachable and then silently under-executed: no exception,
    no audit row, just a step that never happens.

    Refused loudly rather than tolerated, because the failure mode is silence.
    """


class DuplicateStepId(ValueError):
    """Two steps in one plan resolve to the same step id.

    Rejected before any step runs. `IdempotencyLedger` keys on
    `(mission_id, step_id, payload_hash)` and `derive_correlation_id()` keys on
    `(mission_id, step_id)`, so duplicates would silently merge two steps'
    audit trails under one correlation id — `AuditLog.reconstruct()` keeps only
    the last row per phase, so the merged trail reports neither step honestly.

    Never resolved by renaming: a planner-supplied id is the planner's claim
    about identity, and quietly rewriting it would make the audit trail
    disagree with the plan it came from.
    """


# --------------------------------------------------------------------------
# Correlation ids
# --------------------------------------------------------------------------

def derive_correlation_id(mission_id: str, step_id: str) -> str:
    """Deterministic, canonical correlation id for (mission, step).

    `/route` §4.6 requires this to be reproducible so that a resumed run calls
    `AuditLog.reconstruct()` with the *same* id it wrote under before the
    interruption. Left in prose ("e.g. a stable hash of the two"), two sessions
    pick two different derivations and a resumed mission silently reads an
    empty trail. So it is code, and it is tested across processes.

    Uses SHA-256, not `hash()`: the builtin is randomized per process by
    PYTHONHASHSEED, which is precisely the failure this must not have. The
    digest is rendered in the Crockford alphabet so the result satisfies
    `core.identity` STRICT validation rather than being a second, parallel id
    format.
    """
    digest = hashlib.sha256(
        f"{mission_id}\x00{step_id}".encode("utf-8")
    ).digest()
    value = int.from_bytes(digest, "big")
    body: List[str] = []
    for _ in range(ID_LENGTH):
        value, remainder = divmod(value, len(CROCKFORD_ALPHABET))
        body.append(CROCKFORD_ALPHABET[remainder])
    correlation_id = f"{EntityType.CORRELATION.value}_{''.join(reversed(body))}"
    # Self-check against the real validator rather than trusting this function's
    # own arithmetic. If the id scheme ever tightens, this raises here — at the
    # point of derivation — instead of at some later write path.
    return validate(correlation_id, IdMode.STRICT, field="correlation_id")


def _authorization_reason(authorization: Any) -> str:
    """One canonical rendering, so 'was this shown to the human?' is a string match."""
    return f"recovery authorization: {authorization.reason}"


UNKNOWN_APPROVING_PRINCIPAL = "UNKNOWN"

# F-102 S2, owner Decision 16 (2026-12-10): an approval from a context
# approver (`accepts_context is True`) must carry a decision id and a principal
# that are exact `str` objects (not subclasses) matching these patterns EXACTLY
# (no stripping), the principal not being the reserved "UNKNOWN" marker, or
# the reply is malformed:
# BLOCKED, zero dispatch, no approval row. Only values that passed these checks
# are ever written into the approval audit reason, so a reply cannot forge
# `;`-separated provenance keys, ` | ` separators or line breaks there.
# Explicit ASCII classes (not \w) so Unicode look-alikes are refused too.
_DECISION_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
_BROKER_PRINCIPAL_RE = re.compile(r"[A-Za-z0-9_.@-]{1,64}")
# Review B F2 (fix1215 C2): a context approver's refusal note is recorded only
# as a bounded JSON string literal with `;`, `=` and `|` escaped, so it can
# never read as an `approval-decision-id=` (or any other) provenance field.
_REFUSAL_NOTE_MAX_CHARS = 512
_MISSING = object()


def _refusal_note_text(note: Any) -> str:
    text = note if type(note) is str else "<non-string refusal note>"
    if len(text) > _REFUSAL_NOTE_MAX_CHARS:
        text = text[:_REFUSAL_NOTE_MAX_CHARS] + "...<truncated>"
    escaped = (json.dumps(text, ensure_ascii=True).replace("\x7f", "\\u007f")
               .replace(";", "\\u003b").replace("=", "\\u003d").replace("|", "\\u007c"))
    return f"approval-refusal-json:{escaped}"


def _approver_takes_context(approver: Any) -> bool:
    """Review B F4 (fix1215 C2): is this a context (broker) approver?

    Looked up statically (`inspect.getattr_static`): no property, descriptor
    or `__getattr__` runs. No `accepts_context` at all, or a plain value
    that is not the literal True, is a legacy approver (False). A context
    approver must declare the plain CLASS attribute `accepts_context = True`
    and take `context` as a required keyword-only argument (True). Anything
    else (a property or other descriptor, an instance-level True, a call
    signature without a required keyword-only `context`) raises
    MalformedApproval, so the context and Decision 16 are never silently
    skipped."""
    flag = inspect.getattr_static(approver, "accepts_context", _MISSING)
    if flag is _MISSING:
        return False
    if hasattr(type(flag), "__get__"):
        raise MalformedApproval(
            "approver declares accepts_context as a property or descriptor; a context "
            "approver must use the plain class attribute accepts_context = True"
        )
    if flag is not True:
        return False
    try:
        instance_dict = object.__getattribute__(approver, "__dict__")
    except AttributeError:  # no instance dict (__slots__): nothing can shadow
        instance_dict = {}
    except Exception:  # noqa: BLE001 - unreadable: treat as instance-level
        instance_dict = None
    if not isinstance(instance_dict, dict) or "accepts_context" in instance_dict:
        raise MalformedApproval(
            "approver sets accepts_context = True on the instance; a context approver "
            "must use the plain class attribute accepts_context = True"
        )
    try:
        param = inspect.signature(approver).parameters.get("context")
    except (TypeError, ValueError) as exc:
        raise MalformedApproval("context approver has no inspectable call signature") from exc
    if (param is None or param.kind is not inspect.Parameter.KEYWORD_ONLY
            or param.default is not inspect.Parameter.empty):
        raise MalformedApproval(
            "context approver must take context as a required keyword-only argument"
        )
    return True


def _approval_content(step: Step, risk_tier: int) -> str:
    """Return a frozen canonical representation of approval-relevant content."""
    payload = {
        "action": step.get("action"),
        "service": step.get("service"),
        "write_paths": list(write_paths_of(step)),
        "args": step.get("args"),
        "effective_risk_tier": risk_tier,
        "side_effect_free": bool(step.get("side_effect_free", False)),
        "verifier": step.get("verifier"),
        "dependencies_healthy": bool(step.get("dependencies_healthy", False)),
    }
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    )


def _approval_binding_from_content(content: str, approving_principal: str) -> str:
    """Bind frozen action content and its approving principal in one digest."""
    encoded = json.dumps(
        {
            "approval_content": json.loads(content),
            "approving_principal": approving_principal,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _approval_binding(step: Step, risk_tier: int, approving_principal: str) -> str:
    """Bind safety-relevant action fields and the approving principal.

    Deliberately excludes `step_id` and `description`: `step_id_for()` is
    captured into an immutable local before this is ever computed (GATE 4),
    and everything ledger/audit/correlation-relevant already keys off that
    local, not off `step["step_id"]` — a post-approval mutation of the dict's
    own `step_id` key changes nothing downstream, so binding it would gate on
    a field with no reachable effect (and `test_presentation_only_mutation_
    does_not_invalidate_approval` pins exactly this as intended, deliberate
    behavior). `description` is explicitly documented, in `Step`'s own
    docstring, as unchecked free-form prose with no gate consuming it.
    Also excludes `on_success`/`on_failure`/`next`: those only steer the
    OUTER loop's next-step selection after this step returns, never this
    step's own dispatch.

    Includes `side_effect_free`/`verifier` (both read at GATE 6, after the
    post-approval recheck below recomputes and compares this binding — a
    mutation is caught before either value reaches the idempotency ledger)
    and `dependencies_healthy` (read at GATE 5, between this binding's
    capture and its recheck — a mutation there cannot suppress the recheck
    below, so it still blocks dispatch even though GATE 5 itself may act on
    the stale value first).
    """
    return _approval_binding_from_content(
        _approval_content(step, risk_tier), approving_principal
    )


def _approval_content_sha256(step: Step, risk_tier: int) -> str:
    """Full SHA-256 hex of `_approval_content(step, risk_tier)`."""
    return hashlib.sha256(_approval_content(step, risk_tier).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------
# F-102 S2: the single source for the effective tier and the Gate 4 reasons
# --------------------------------------------------------------------------
#
# Extracted from `_gated_step()` (GATE 1b max rule and GATE 4 reason list) so
# that the runner and the Phase 1 proposer (`core/approval_propose.py`, F-102
# S5) compute the same tier and the same ordered reasons from ONE copy of the
# logic. `_gated_step()` calls these functions; its output is unchanged.

def effective_risk_tier(step: Step, authorization: Any) -> int:
    """The tier every gate decides on: the declared tier, raised (never
    lowered) to the recovery authorizer's tier when there is one.

    Wraps `MissionRunner._risk_tier()` (undeclared or unusable -> Tier 3) and
    the max-with-authorizer rule. `authorization` is the first
    `RecoveryAuthorizer.authorize()` result for the step's service, or `None`
    for a step without a service.
    """
    declared_tier = MissionRunner._risk_tier(step)
    if authorization is None:
        return declared_tier
    return max(declared_tier, authorization.risk_tier)


def gate4_reasons(step: Step, effective_tier: int, authorization: Any) -> List[str]:
    """The complete, ordered reason list GATE 4 shows the approver.

    Pure: it reads the step, the effective tier and the authorization only.
    The last reason binds the first 16 hex of the approval-content digest.
    """
    declared_tier = MissionRunner._risk_tier(step)
    content_binding = _approval_content_sha256(step, effective_tier)
    reasons = [f"tier {effective_tier} requires explicit human approval at any autonomy level"]
    if authorization is not None and effective_tier > declared_tier:
        # Tell the human WHY the tier is what it is, not what the plan
        # claimed. An operator approving a restart should see that the
        # authorizer, not the planner, set the risk band.
        reasons.append(
            f"authoritative recovery tier {authorization.risk_tier} overrides the "
            f"plan's declared tier {declared_tier}: {authorization.reason}"
        )
    if authorization is not None and not authorization.may_act_unattended:
        # Always shown, even when the tier was NOT raised. A plan that
        # honestly declares Tier 3 for an unlisted service produces
        # risk_tier == declared_tier, so the override note above does not
        # fire — and without this line the operator would approve a
        # generic "tier 3" prompt while never being told the service is
        # not pre-authorized, or that the blast radius is exhausted, or
        # that it is outside the permitted recovery window. An approval
        # must cover the actual reason approval is required.
        reasons.append(_authorization_reason(authorization))
    reasons.append(f"approval-content binding sha256={content_binding[:16]}")
    return reasons


@dataclass(frozen=True)
class ApprovalContext:
    """What the runner knows about one approval request (F-102 S2).

    Passed as the keyword argument `context=` ONLY to an approver whose
    `accepts_context` attribute is the literal `True`. Every other approver is
    called exactly as before, `approver(step, reasons)`. The context lets an
    approver (the F-102 `BrokerApprover`) bind its answer to the live gate,
    tier and content, but it confers nothing: the runner's shape checks, the
    approval-binding recheck and every post-approval recheck still apply.

    `gate` is "G4" (human approval for the Tier 3 band) or "G5" (recovery
    approval). `approval_content_sha256` is the full digest of
    `_approval_content(step, effective_risk_tier)`.
    """

    mission_id: str
    index: int
    step_id: str
    correlation_id: str
    gate: str
    effective_risk_tier: int
    approval_content_sha256: str


def _is_int(value: Any) -> bool:
    """A real integer. `bool` is an `int` subclass and is not one for our purposes."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


# JV-SEC-1050: the only characters an explicit step_id may contain. ASCII only
# (no re.ASCII needed: the class names no \w / \d shorthand).
_STEP_ID_PATTERN = re.compile(r"[A-Za-z0-9._:-]{1,64}")


def validate_step(step: Any, index: int) -> None:
    """Raise MalformedStep unless every field a gate will read has the right shape.

    Absent optional keys are fine — the runner has documented fail-closed
    defaults for those. What is rejected is a key that is PRESENT and the wrong
    shape, because that is the case where a gate reads it and acts on a value
    that does not mean what it appears to mean.

    Also rejects a declared action/tier conflict with core/tool_registry.py's
    independently recorded tier; missing fields and undeclared tiers add no check.
    """
    where = f"step {index}"
    if not isinstance(step, dict):
        raise MalformedStep(f"{where}: expected a dict, got {type(step).__name__}")

    if "step_id" in step and not _is_nonempty_str(step["step_id"]):
        raise MalformedStep(
            f"{where}: step_id must be a non-empty string, got {step['step_id']!r}. "
            f"A falsy value would silently fall back to the positional default and "
            f"could collide with another step's id."
        )
    if "step_id" in step and _STEP_ID_PATTERN.fullmatch(step["step_id"]) is None:
        # JV-SEC-1050: a step_id is model-authored and is shown to the human at
        # the approval point; a newline, control or escape character in it could
        # forge the lines the human reads. `fullmatch`, not `match`: `$` would
        # accept a trailing newline.
        raise MalformedStep(
            f"{where}: step_id must match [A-Za-z0-9._:-]{{1,64}}, got "
            f"{step['step_id']!r}."
        )

    if "action" in step and not isinstance(step["action"], str):
        raise MalformedStep(f"{where}: action must be a string, got {step['action']!r}")

    if "risk_tier" in step and not _is_int(step["risk_tier"]):
        raise MalformedStep(
            f"{where}: risk_tier must be a plain integer, got {step['risk_tier']!r}. "
            f"bool is an int subclass (True would read as Tier 1) and floats truncate."
        )
    if "risk_tier" in step and step["risk_tier"] < 0:
        raise MalformedStep(
            f"{where}: risk_tier must not be negative, got {step['risk_tier']!r}. "
            f"A negative tier compares as less dangerous than Tier 0."
        )

    if (
        "action" in step
        and "risk_tier" in step
        and (registry_tier := known_risk_tier(step["action"])) is not None
        and step["risk_tier"] != registry_tier
    ):
        if step["action"] in ("delete_file", "move_file"):
            source = "Council ruling COUNCIL-fix1215-w6a item 38 (JV-GOV-1059)"
        else:
            decision = "F-C2-3" if step["action"] == "run_python" else "F-C9-6"
            source = f"capabilities/local_dispatcher.py DECISION_RECORD ({decision})"
        raise MalformedStep(
            f"{where}: action {step['action']!r} self-declared risk_tier="
            f"{step['risk_tier']} conflicts with independently-recorded risk_tier="
            f"{registry_tier} in the tool registry, established by "
            f"{source}. "
            f"A step's own claim must not contradict the recorded action tier "
            f"that the safety gates rely on."
        )

    # `service` marks a step as a recovery action by PRESENCE, per this module's
    # own docstring. An explicit null is treated as omission (that is what a
    # planner emitting JSON null means); anything else present must be a real
    # service name, because a falsy one would skip the authorizer entirely.
    if step.get("service", None) is not None and not _is_nonempty_str(step["service"]):
        raise MalformedStep(
            f"{where}: service must be a non-empty string when present, got "
            f"{step['service']!r}. A falsy service silently bypasses the recovery "
            f"authorizer, the guard, and the health-check requirement."
        )

    if "write_paths" in step:
        paths = step["write_paths"]
        if isinstance(paths, str) or not isinstance(paths, (list, tuple)):
            raise MalformedStep(
                f"{where}: write_paths must be a list of strings, got "
                f"{type(paths).__name__}. A bare string iterates character by "
                f"character and defeats the scope check entirely."
            )
        for path in paths:
            if not _is_nonempty_str(path):
                raise MalformedStep(
                    f"{where}: every write_paths entry must be a non-empty string, "
                    f"got {path!r}"
                )

    for flag in ("side_effect_free", "dependencies_healthy"):
        if flag in step and not isinstance(step[flag], bool):
            raise MalformedStep(
                f"{where}: {flag} must be a real boolean, got {step[flag]!r}. "
                f"bool('false') is True — a string here inverts the meaning."
            )

    if "verifier" in step and not _is_nonempty_str(step["verifier"]):
        raise MalformedStep(
            f"{where}: verifier must be a non-empty string naming a real, "
            f"already-existing verification operation, got {step['verifier']!r}"
        )

    for key in PlanBudget().branch_keys:
        if key in step and step[key] is not None and not _is_int(step[key]):
            raise MalformedStep(f"{where}: {key} must be an integer index, got {step[key]!r}")

    # A step declaring both `on_success` and `next` is ambiguous: plan_safety
    # counts BOTH as real edges when proving reachability, while `_next_index()`
    # gives `on_success` unconditional precedence and can never take `next`. The
    # plan would be certified reachable and then silently under-executed, so the
    # ambiguity is refused rather than resolved by guesswork.
    if step.get("on_success") is not None and step.get("next") is not None:
        raise MalformedStep(
            f"{where}: declares both on_success={step['on_success']} and "
            f"next={step['next']}. plan_safety treats both as edges when proving "
            f"reachability, but this runner always takes on_success, so the `next` "
            f"target would be proven reachable and never execute. Declare one."
        )


def step_id_for(step: Step, index: int) -> str:
    """Stable step identity. An explicit `step_id` wins; otherwise position.

    Assumes `validate_step()` has already rejected a falsy-but-present step_id.
    """
    given = step.get("step_id")
    return str(given) if given else f"step-{index}"


def step_payload(step: Step, step_id: str) -> Dict[str, Any]:
    """The exact payload hashed by the ledger and recorded as audit intent.

    Public because `IdempotencyLedger` keys on `(mission_id, step_id,
    payload_hash)`: anything reconstructing or inspecting a mission's ledger
    rows needs to be able to build the identical payload. A replan that changes
    any field here produces a different key, which is the intended behavior —
    a changed step is a new step, not a resume of the old one.
    """
    return {
        "step_id": step_id,
        "action": step.get("action"),
        "description": step.get("description"),
        "service": step.get("service"),
        "write_paths": list(write_paths_of(step)),
        "args": step.get("args"),
    }


def write_paths_of(step: Step) -> Sequence[str]:
    """Paths this step declares it will write.

    One key, `write_paths`. A step that writes somewhere it did not declare is
    not checked by `ScopeGuard` here — see ORCHESTRATION_BOUNDARY.md §2.
    """
    return [str(p) for p in step.get("write_paths") or ()]


# --------------------------------------------------------------------------
# Outcomes
# --------------------------------------------------------------------------

class StepStatus(str, Enum):
    DISPATCHED = "dispatched"  # the dispatcher ran and returned
    FAILED = "failed"          # the dispatcher ran and raised
    SKIPPED = "skipped"        # ledger says this already completed
    DENIED = "denied"          # a gate refused it
    BLOCKED = "blocked"        # autonomy level too low, or fail-closed error
    ESCALATED = "escalated"    # resume state needs a human; never guessed


@dataclass(frozen=True)
class StepOutcome:
    index: int
    step_id: str
    correlation_id: str
    status: StepStatus
    reason: str
    risk_tier: int = 3
    result: Any = None
    error: Optional[str] = None

    @property
    def dispatched(self) -> bool:
        return self.status in (StepStatus.DISPATCHED, StepStatus.FAILED)


@dataclass(frozen=True)
class MissionReport:
    mission_id: str
    outcomes: Tuple[StepOutcome, ...] = ()

    def statuses(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for outcome in self.outcomes:
            counts[outcome.status.value] = counts.get(outcome.status.value, 0) + 1
        return counts


# --------------------------------------------------------------------------
# The runner
# --------------------------------------------------------------------------

class MissionRunner:
    """Runs an already-validated plan through the `/route` §4 gate sequence.

    Everything that can act on the world is injected (see the module docstring
    for why the boundary falls here):

      dispatcher(step) -> result
          The dispatch boundary for ordinary (`service`-absent) steps, called
          only from `_dispatch()`. Never receives a `service`-bearing step.
      recovery_dispatcher(action, service) -> result
          The dispatch boundary for recovery (`service`-bearing) steps, called
          only from `_dispatch()`. The routing split is enforced here, not by
          the caller (CR-3/F-074). Absent, every recovery step is refused
          before dispatch.
      approver(step, reasons) -> (approved: bool, note: str)
          A real human decision, obtained by the caller. `None` means no
          approver is configured and every step needing approval is DENIED.
      health_check(service) -> bool
          The POST-action probe for recovery steps, per `end_attempt`'s own
          docstring ("not the restart command"). Absent, a recovery step is
          refused before dispatch; raising, it counts as not recovered.
      guard_provider(service) -> RecoveryGuard
          Optional. Defaults to one `RecoveryGuard` per service using the
          class's own default `GuardPolicy()` — no invented thresholds.

    `Dispatcher`/`Approver`/`HealthCheck` above give the exact static call
    signatures for the first three. They are `typing.Protocol`s, not runtime
    checks — see the comment above their definitions for what does and does
    not enforce them.
    """

    def __init__(
        self,
        rt: Any,
        mission_id: str,
        dispatcher: Dispatcher,
        *,
        ledger: Optional[IdempotencyLedger] = None,
        approver: Optional[Approver] = None,
        health_check: Optional[HealthCheck] = None,
        recovery_dispatcher: Optional[RecoveryDispatcher] = None,
        guard_provider: Optional[Callable[[str], RecoveryGuard]] = None,
        plan_budget: Optional[PlanBudget] = None,
        actor: str = "mission_runner",
    ) -> None:
        self.rt = rt
        self.mission_id = mission_id
        self.dispatcher = dispatcher
        # The budget the plan was VALIDATED under. Declared here so the runner
        # can refuse semantics it does not implement, instead of quietly
        # executing a different graph than the one plan_safety approved.
        self.plan_budget = plan_budget if plan_budget is not None else PlanBudget()
        if ledger is None:
            # F-093 R1 (WP-C): the runtime's ledger factory (R1: the state
            # writer's ledger verbs; legacy: IdempotencyLedger at ledger_path).
            # (no getattr() in this module: test_there_is_exactly_one_dispatch_boundary)
            try:
                factory = rt.ledger_factory
            except AttributeError:
                factory = None
            if callable(factory):
                ledger = factory()
            else:
                # REVIEW-C2 L-2: an R1 runtime (state directory set) never
                # opens a local ledger; same refusal as
                # jarvis_platform.__main__.runner_ledger.
                try:
                    state = rt.state
                except AttributeError:
                    state = None
                if isinstance(state, str) and state:
                    from core.state_protocol import StateWriterRefused
                    raise StateWriterRefused(
                        "R1_LEDGER_FACTORY_MISSING",
                        "R1 runtime without a ledger_factory: refusing to open a local ledger")
                ledger = IdempotencyLedger(ledger_path(rt))
        self.ledger = ledger
        self.approver = approver
        self.health_check = health_check
        self.recovery_dispatcher = recovery_dispatcher
        self.actor = actor
        self._guard_provider = guard_provider
        self._guards: Dict[str, RecoveryGuard] = {}
        self.outcomes: List[StepOutcome] = []

    # ------------------------------------------------------------- the walk

    def run(self, steps: Sequence[Step]) -> MissionReport:
        """Walk a validated plan in graph order and return what happened.

        Branch semantics match `PlanBudget`'s strict defaults, so that what
        runs here is what `validate_plan_graph()` proved reachable: a step with
        no branch key falls through to the next index; a step with any branch
        key does not fall through.

        `SystemHalted` is not caught here. On a halt the accumulated outcomes
        remain available via `report()`.

        Raises `UnsupportedPlanBudget`, `MalformedStep`, or `DuplicateStepId`
        before executing anything if the plan's validated semantics, any step's
        shape, or its step ids are incompatible with what this runner
        implements. All three are checked across the WHOLE plan first, so a
        malformed step five steps in cannot be discovered after four steps have
        already dispatched.
        """
        self._assert_supported_budget()
        for index, step in enumerate(steps):
            validate_step(step, index)
        self._assert_unique_step_ids(steps)
        self.outcomes = []
        index = 0
        for _ in range(len(steps) + 1):
            if not (0 <= index < len(steps)):
                break
            step = steps[index]
            outcome = self.run_step(step, index)
            self.outcomes.append(outcome)
            nxt = self._next_index(step, index, outcome, len(steps))
            if nxt is None:
                break
            index = nxt
        return self.report()

    def report(self) -> MissionReport:
        return MissionReport(self.mission_id, tuple(self.outcomes))

    def _assert_supported_budget(self) -> None:
        """Refuse a plan validated under traversal semantics `_next_index` doesn't implement.

        Three fields are checked. `max_steps`, `max_depth` and
        `max_high_risk_steps` only bound what `validate_plan_graph()` will
        accept and genuinely do not change how an accepted plan is walked.

        `allow_backward_edges` was originally left unchecked on that same
        reasoning. That reasoning was wrong, and the counterexample is worth
        recording because at the time it was a defect in the PROOF this runner
        relies on, not merely in the runner: `plan_safety._assert_acyclic_and_
        bounded()` built its cycle-detection graph from explicit branch-key
        edges ONLY and never added the implicit fallthrough edge (index ->
        index+1) that `_assert_reachable()` and `_next_index()` both honour. So
        with backward edges permitted, `on_failure=0` on step 2 plus ordinary
        fallthrough 0->1->2 formed a real cycle 0->1->2->0 that the acyclicity
        proof never examined. Walking it re-entered a FAILED step, which
        `IdempotencyLedger.resume_action()` maps to RUN, and the step would
        dispatch a second time for real — bounded only by this runner's own
        iteration cap.

        Pre-Tier-1 readiness review (2026-08-19) found that gap CLOSED, not
        open: `validate_plan_graph()` now adds the implicit fallthrough edge to
        its own graph before proving acyclicity — verified by reading the
        current code and by `tests/test_patch.py::
        test_implicit_fallthrough_cycle_is_rejected_when_backward_edges_allowed`,
        which exercises this exact counterexample and passes. This refusal is
        therefore kept as a belt-and-suspenders choice under this project's
        change-minimization standard, not because it still covers for a known-
        broken proof. See ORCHESTRATION_BOUNDARY.md's "A defect in
        plan_safety's acyclicity proof" section for the full history and the
        dated correction.
        """
        default = PlanBudget()
        budget = self.plan_budget
        if budget.fallthrough_on_unhandled_branch != default.fallthrough_on_unhandled_branch:
            raise UnsupportedPlanBudget(
                "this plan was validated with fallthrough_on_unhandled_branch=True, under "
                "which plan_safety counts a step with an inapplicable branch key as falling "
                "through to the next index. MissionRunner._next_index() stops instead, so a "
                "step proven reachable would silently never run. Re-validate with the strict "
                "default budget, or implement permissive traversal deliberately."
            )
        if budget.allow_backward_edges != default.allow_backward_edges:
            raise UnsupportedPlanBudget(
                "this plan was validated with allow_backward_edges=True. "
                "plan_safety's acyclicity proof excludes implicit fallthrough edges, "
                "so a backward branch target can close a cycle it never checked; "
                "walking it re-dispatches a step that already ran. Re-validate with "
                "the strict default budget."
            )
        if tuple(budget.branch_keys) != tuple(default.branch_keys):
            raise UnsupportedPlanBudget(
                f"this plan was validated with branch_keys={tuple(budget.branch_keys)!r}; "
                f"MissionRunner._next_index() reads {tuple(default.branch_keys)!r} by name and "
                f"would ignore the rest, executing a different graph than the one validated."
            )

    @staticmethod
    def _assert_unique_step_ids(steps: Sequence[Step]) -> None:
        """Reject colliding step ids before any step runs, without renaming them.

        Checked here rather than per-step because a collision is a property of
        the plan, not of a step, and because the whole point is to refuse before
        the first dispatch — not after the first of the two colliding steps has
        already written its trail. `validate_plan_graph()` does not inspect step
        ids, so this cannot be delegated to it.
        """
        seen: Dict[str, int] = {}
        for index, step in enumerate(steps):
            step_id = step_id_for(step, index)
            if step_id in seen:
                raise DuplicateStepId(
                    f"steps {seen[step_id]} and {index} both resolve to step id "
                    f"{step_id!r}; their ledger keys and correlation ids would "
                    f"collide. Fix the plan; ids are not renamed here."
                )
            seen[step_id] = index

    @staticmethod
    def _next_index(
        step: Step, index: int, outcome: StepOutcome, total: int
    ) -> Optional[int]:
        # A refused step takes its dependents with it: stop this path rather
        # than run steps that assumed it happened.
        if outcome.status in (StepStatus.DENIED, StepStatus.BLOCKED, StepStatus.ESCALATED):
            return None
        if outcome.status is StepStatus.FAILED:
            return step.get("on_failure")  # None => stop; an unhandled failure is a stop
        if step.get("on_success") is not None:
            return step["on_success"]
        if step.get("next") is not None:
            return step["next"]
        if step.get("on_failure") is not None:
            return None  # branch key present but inapplicable: no fallthrough
        return index + 1 if index + 1 < total else None

    # -------------------------------------------------------------- one step

    def run_step(self, step: Step, index: int = 0) -> StepOutcome:
        """Execute one step's gate sequence, returning a StepOutcome for
        ordinary refusals and dispatch results. Propagates uncaught for
        anything the audit trail must not silently convert to an outcome:
        `SystemHalted` (a halt), `MalformedStep` (schema rejection, no gate
        reached), `AutonomyViolation`/`ScopeViolation` reaching here (a hole
        in the gate sequence — they're handled inside `_gated_step()`), and
        any exception raised after the dispatch boundary (never claim a step
        didn't run when it may have). See the module docstring's "Exception
        discipline" section for the full picture.

        One exception IS converted rather than propagated: an error inside
        GATE 7's post-`ledger.begin()` audit writes, before dispatch. The
        ledger already holds an IN_FLIGHT admission at that point, so this
        resolves to `ESCALATED` (matching `ResumeAction.ESCALATE`'s own "ask a
        human, never guess" contract) rather than the ordinary `BLOCKED`/
        `_refuse()` path, whose AUTHORIZATION-deny audit row would otherwise
        falsely claim "no tool call is about to happen" while the ledger says
        otherwise.

        `validate_step()` runs first, unconditionally, before this step's own
        `step_id` is even derived. `run()` already validates every step up
        front, before its loop starts, so this call is redundant-but-harmless
        there — but `run_step()` is itself a public method, callable directly
        without going through `run()`, and a hostile-shaped step (e.g. a bare
        string `write_paths`) must not reach any gate here regardless of which
        entry point was used. `MalformedStep` propagates uncaught, exactly as
        it does from `run()`: no audit trail for a step that never ran.
        """
        validate_step(step, index)
        step_id = step_id_for(step, index)
        correlation_id = derive_correlation_id(self.mission_id, step_id)

        # GATE 1 — kill switch, before every single step including read-only
        # ones. Required by `/route` §4.1 and by the contract's final
        # prohibition, which rules out skipping it "for convenience". Outside
        # the try/except below so that SystemHalted can never be converted into
        # a mere blocked outcome.
        self.rt.kill_switch.assert_running(
            context=f"mission {self.mission_id} step {step_id}"
        )

        state = {"dispatched": False, "intent_recorded": False}
        try:
            return self._gated_step(step, index, step_id, correlation_id, state)
        except SystemHalted:
            raise
        except (AutonomyViolation, ScopeViolation):
            # Handled inside _gated_step. Reaching here means the sequence has a
            # hole; surface it loudly rather than convert it into an outcome.
            raise
        except Exception as exc:  # noqa: BLE001 - fail closed
            if state["dispatched"]:
                # Bookkeeping blew up after the dispatcher already ran. Reporting
                # this as "blocked" would claim nothing happened when something
                # may have. Never do that.
                raise
            if state["intent_recorded"]:
                # ledger.begin() already committed an IN_FLIGHT admission before
                # this exception hit (e.g. an audit write failed right after it,
                # inside GATE 7). _refuse()'s own docstring says its AUTHORIZATION
                # deny row means "no tool call is about to happen" — that is false
                # here, so calling it would write a DENIED-implying row the ledger
                # directly contradicts. Match the existing ResumeAction.ESCALATE
                # precedent instead: write no audit row (the prior INTENT-without-
                # OUTCOME already resolves to UNKNOWN on the next reconstruct()),
                # and hand this back to a human rather than guess.
                return StepOutcome(
                    index, step_id, correlation_id, StepStatus.ESCALATED,
                    f"resume state unknown: an admission was recorded before "
                    f"bookkeeping failed ({type(exc).__name__}: {exc}); a human "
                    f"must decide, never silently re-run",
                    risk_tier=self._risk_tier(step),
                    error=f"{type(exc).__name__}: {exc}",
                )
            return self._refuse(
                index, step_id, correlation_id, StepStatus.BLOCKED,
                f"fail-closed: unexpected error before dispatch: "
                f"{type(exc).__name__}: {exc}",
                # The effective tier may not have been computed yet, so report
                # the declared one rather than guess.
                risk_tier=self._risk_tier(step),
                error=f"{type(exc).__name__}: {exc}",
            )

    def _gated_step(
        self,
        step: Step,
        index: int,
        step_id: str,
        correlation_id: str,
        state: Dict[str, bool],
    ) -> StepOutcome:
        declared_tier = self._risk_tier(step)
        action = str(step.get("action") or "")
        service = step.get("service")

        # GATE 1b — the recovery authorizer. This first call's result is reused
        # for every decision below that depends on it up to and including the
        # approval wait; it is deliberately re-consulted post-approval (see the
        # recheck below, alongside the halt/autonomy rechecks) since a service's
        # blast-radius/time-window state can change while a human is thinking.
        #
        # Two things come out of this first call, and both must happen before
        # the autonomy check:
        #
        # 1. PERMANENT DENY, before any human is consulted. `/route` §4.5b puts
        #    this check after the Tier 3 prompt at §4.3a — which would offer an
        #    operator an approval choice for a service the code refuses no
        #    matter what they answer.
        #
        # 2. THE AUTHORITATIVE RISK TIER. `risk_tier` in a plan step is a claim
        #    made by the planner — an LLM, in the design this repo exists to
        #    constrain — about how dangerous its own action is. For a service
        #    recovery, `RecoveryAuthorizer` computes that tier independently
        #    from operator-owned configuration (`core/recovery_authorization.py`:
        #    Tier 2 only for a pre-authorized service inside the blast radius,
        #    Tier 3 for everything else). Gating autonomy on the planner's
        #    number while a better one sits unused in the same function lets a
        #    plan under-declare its way past the dial: declared Tier 1 for a
        #    genuinely Tier 2 restart passes `check_execution` at
        #    APPROVE_TO_ACT and dispatches unattended.
        #
        # So the effective tier is the MAXIMUM of the two. A plan may
        # over-declare risk — that is always safe, and is honoured. A plan may
        # never under-declare it. This is not a second copy of the recovery
        # policy: the number is read from the authorizer that owns it.
        authorization = self.rt.recovery.authorize(service) if service else None
        risk_tier = declared_tier
        if authorization is not None:
            if authorization.verdict is RecoveryVerdict.FORBIDDEN:
                return self._refuse(
                    index, step_id, correlation_id, StepStatus.DENIED,
                    f"forbidden service, not approvable by anyone: {authorization.reason}",
                    risk_tier=effective_risk_tier(step, authorization),
                )
            risk_tier = effective_risk_tier(step, authorization)

        # GATE 2 — autonomy, on the EFFECTIVE tier.
        needs_human_approval = False
        try:
            self.rt.autonomy.check_execution(risk_tier, action=action)
        except AutonomyViolation as exc:
            # `check_execution()` refuses for two structurally different reasons
            # (/route §4.3), and the *reason* decides which path this is — not
            # the step's tier alone. A Tier 3 step at OBSERVE satisfies both
            # descriptions, and treating it as the tier case would let an
            # in-session approval dispatch work at a level that forbids every
            # tool call: precisely the substitution the contract prohibits.
            #
            # `permits_execution(0)` is the public discriminator: a level that
            # will not run even Tier 0 is a level problem, whatever the tier.
            # It fails closed on its own (a broken dial reads OBSERVE).
            if risk_tier >= HUMAN_APPROVAL_TIER and self.rt.autonomy.permits_execution(0):
                # §4.3a — the dial permits execution; this tier needs a human.
                needs_human_approval = True
            else:
                # §4.3b — the dial itself is too low. No in-session human answer
                # substitutes for an operator raising the level, so this step
                # stops here. `request_raise()` is deliberately not called from
                # this module: choosing a target level means re-deriving
                # autonomy's private tier->level table, which would duplicate
                # policy this module must not own.
                return self._refuse(
                    index, step_id, correlation_id, StepStatus.BLOCKED,
                    f"blocked_by_autonomy: {exc}", risk_tier=risk_tier, error=str(exc),
                )

        # GATE 3 — scope, unconditionally, and BEFORE any human is consulted.
        # `check_path()` is read-only, pure, and unconditional: no answer any
        # operator can give changes its verdict. Asking first can only ever
        # remove an approval prompt, never create a path to execution. Same
        # principle as the permanent-deny hoist above — see
        # ORCHESTRATION_BOUNDARY.md §2: no human is asked to approve something
        # an unconditional gate will refuse.
        for path in write_paths_of(step):
            try:
                self.rt.scope_guard.check_path(path, operation="write")
            except ScopeViolation as exc:
                return self._refuse(
                    index, step_id, correlation_id, StepStatus.DENIED,
                    f"scope_violation on {path}: {exc}", risk_tier=risk_tier,
                    error=str(exc),
                )

        # GATE 4 — human approval for the Tier 3 band, after every
        # unconditional gate has already had its say.
        reasons_shown: List[str] = []
        approval_bindings: List[Tuple[str, str]] = []
        if needs_human_approval:
            # The reason list is built by `gate4_reasons()` (single source,
            # shared with the F-102 proposer); see that function for the
            # meaning of each line.
            reasons = gate4_reasons(step, risk_tier, authorization)
            reasons_shown = list(reasons)
            approved, why, principal, approval_binding = self._ask_approval(
                step, correlation_id, reasons, risk_tier,
                index=index, step_id=step_id, gate="G4",
            )
            if not approved:
                return self._refuse(
                    index, step_id, correlation_id, StepStatus.DENIED,
                    f"tier {risk_tier} approval refused: {why}", risk_tier=risk_tier,
                )
            approval_bindings.append((principal, approval_binding))

        # GATE 5 — recovery gates. The authorizer's verdict is the one already
        # obtained at GATE 1b; asking twice could straddle a blast-radius window
        # boundary and decide two different things about one step.
        guard: Optional[RecoveryGuard] = None
        if service:
            guard = self._guard_for(service)
            # Fail closed like every other silently-omitted planner flag in this
            # function (side_effect_free -> False, risk_tier -> UNDECLARED_RISK_TIER).
            # `dependencies_healthy` is unverified planner input with no independent
            # backstop anywhere in the gate chain (unlike risk_tier, which the
            # authorizer cross-checks) — an omitted field must not read as "healthy".
            decision = guard.may_recover(
                dependencies_healthy=bool(step.get("dependencies_healthy", False))
            )

            approval_reasons: List[str] = []
            if not decision.allowed:
                approval_reasons.append(f"recovery guard denied: {decision.reason}")
            authorization_reason = _authorization_reason(authorization)
            if not authorization.may_act_unattended and authorization_reason not in reasons_shown:
                # Skipped only when this EXACT reason text was already put in
                # front of a human at GATE 4 — tracked by what was shown, not by
                # whether some approval happened. The guard's denial above is an
                # independent fact and always asks.
                approval_reasons.append(authorization_reason)

            if approval_reasons:
                approval_content = _approval_content(step, risk_tier)
                content_binding = hashlib.sha256(approval_content.encode("utf-8")).hexdigest()
                approval_reasons.append(
                    f"approval-content binding sha256={content_binding[:16]}"
                )
                approved, why, principal, approval_binding = self._ask_approval(
                    step, correlation_id, approval_reasons, risk_tier,
                    index=index, step_id=step_id, gate="G5",
                )
                if not approved:
                    return self._refuse(
                        index, step_id, correlation_id, StepStatus.DENIED,
                        f"recovery approval refused: {why}", risk_tier=risk_tier,
                    )
                approval_bindings.append((principal, approval_binding))

            if self.recovery_dispatcher is None:
                # CR-3/F-074: a recovery step may only ever reach the closed
                # recovery vocabulary, never the ordinary `dispatcher`. With no
                # recovery dispatcher injected there is nowhere safe to route
                # it, so refuse before dispatch rather than fall back.
                return self._refuse(
                    index, step_id, correlation_id, StepStatus.DENIED,
                    "no recovery dispatcher injected: a service-bearing step is "
                    "never routed to the ordinary dispatcher, so the recovery "
                    "is refused",
                    risk_tier=risk_tier,
                )

            if self.health_check is None:
                # `end_attempt()` must be given the post-action health check.
                # With no probe injected there is no honest value to pass, and
                # inferring "recovered" from the dispatch result is exactly what
                # the guard's docstring forbids. Refuse before dispatch.
                return self._refuse(
                    index, step_id, correlation_id, StepStatus.DENIED,
                    "no post-action health check injected: a recovery outcome "
                    "cannot be reported honestly, so the recovery is refused",
                    risk_tier=risk_tier,
                )

        # GATE 1b (repeat) — the kill switch and autonomy dial were only
        # checked once, at the very top of run_step(), before GATE 4/5's
        # `_ask_approval()` calls. Those calls are a real, potentially long
        # (minutes-to-hours) wait on an actual human, and the contract this
        # module implements requires a halt mid-mission to stop the mission
        # mid-mission — "before every single step", not "before every step
        # that doesn't itself contain a wait". An operator tripping the halt
        # file, or lowering autonomy, WHILE a human is being asked to approve
        # this exact step must be observed here, before any ledger/audit/
        # dispatch action, not just at the next step.
        #
        # This narrows, but does not claim to eliminate, the window between
        # "last verified safe" and "actually dispatched": GATE 6/7 below still
        # do real (fast, local, synchronous) ledger and audit I/O before the
        # dispatch call. That residual window is the same kind that has always
        # existed between GATE 1's own single check and dispatch, for every
        # step, since this module's first line — re-checking here closes the
        # one qualitatively different risk this finding is about (an
        # *indefinite* wait on an external human), not every possible
        # instruction-level race in a synchronous checker. See
        # ORCHESTRATION_BOUNDARY.md's "two known gaps" section for the
        # project's existing precedent of documenting a narrow, bounded gap
        # rather than claiming a synchronous check can be made atomic with
        # the action it guards.
        #
        # Re-checking is cheap and safe on the fast path too (no approval was
        # needed): `assert_running()` calls `status()`, which can set the
        # process-wide latch in `core/safety.py` (`_LATCH_REASON`, first
        # reason wins, never cleared) — but only on the already-halted path
        # that is about to raise anyway, so repeated calls are safe even
        # though not *purely* read-only. `permits_execution()` is a plain
        # read. Calling both twice is harmless, exactly like calling
        # `validate_step()` twice already is.
        self.rt.kill_switch.assert_running(
            context=f"mission {self.mission_id} step {step_id} (post-approval)"
        )
        # Tier-aware, not a blanket permits_execution(0): GATE 5 can trigger a
        # real approval wait for a Tier-2 pre-authorized recovery (guard
        # denial — breaker/debounce/cooldown/budget — is independent of tier
        # and never touches GATE 4), and permits_execution(0) cannot detect a
        # PARTIAL autonomy drop that still permits *some* execution but no
        # longer this step's tier (e.g. ACT_AND_REPORT -> APPROVE_TO_ACT drops
        # the unattended ceiling from Tier 2 to Tier 1; permits_execution(0)
        # is still True there, silently admitting a Tier-2 step). For Tier 3
        # this reduces to permits_execution(0) exactly as before — re-running
        # full check_execution(3) here would always raise regardless of
        # whether anything actually changed, since no level ever admits Tier
        # 3 unattended, which would wrongly crash every approved Tier-3 step.
        recheck_tier = 0 if risk_tier >= HUMAN_APPROVAL_TIER else risk_tier
        if not self.rt.autonomy.permits_execution(recheck_tier):
            # The dial itself no longer admits this step's tier. Per GATE 2's
            # own discriminator, this is a level problem, not a tier problem,
            # and no approval already obtained can substitute for an operator
            # raising the level back up.
            return self._refuse(
                index, step_id, correlation_id, StepStatus.BLOCKED,
                "blocked_by_autonomy: autonomy level no longer admits this "
                "step's tier unattended; it changed while this step waited "
                "on human approval",
                risk_tier=risk_tier,
            )

        if service:
            fresh_authorization = self.rt.recovery.authorize(service)
            if (
                authorization.verdict is RecoveryVerdict.AUTO_APPROVED
                and fresh_authorization.verdict is not RecoveryVerdict.AUTO_APPROVED
            ):
                return self._refuse(
                    index, step_id, correlation_id, StepStatus.BLOCKED,
                    "blocked_by_recovery_authorization: recovery authorization no "
                    "longer permits unattended recovery; it changed while this step "
                    f"waited on human approval: {fresh_authorization.reason}",
                    risk_tier=max(risk_tier, fresh_authorization.risk_tier),
                )

        for approving_principal, approval_binding in approval_bindings:
            current_binding = _approval_binding(step, risk_tier, approving_principal)
            if current_binding != approval_binding:
                return self._refuse(
                    index, step_id, correlation_id, StepStatus.BLOCKED,
                    "blocked_by_approval_binding: safety-relevant action content "
                    "changed after human approval "
                    f"(approved={approval_binding[:16]}, current={current_binding[:16]})",
                    risk_tier=risk_tier,
                )

        # GATE 6 — idempotency preview, before intent and before dispatch.
        # Read-only, unchanged in mechanism from before the Blocker 1 fix:
        # decides whether this call even attempts GATE 5's guard and GATE
        # 7's real claim. It is NOT the safety boundary and is allowed to
        # race — GATE 7's claim() below re-decides authoritatively and
        # atomically against whatever the row's state actually is at that
        # moment, regardless of what this preview saw. This preview exists
        # purely so a step already known to be heading toward
        # SKIP/ESCALATE/VERIFY_FIRST never unnecessarily touches GATE 5's
        # recovery guard — preserving the pre-fix property that a guard
        # reservation is attempted only when a dispatch is actually likely.
        payload = step_payload(step, step_id)
        side_effect_free = bool(step.get("side_effect_free", False))
        verifier = step.get("verifier")
        existing = self.ledger.lookup(self.mission_id, step_id, payload)
        preview_side_effect_free = (
            existing.side_effect_free if existing is not None else side_effect_free
        )
        preview = self.ledger.resume_action(
            self.mission_id, step_id, payload,
            side_effect_free=preview_side_effect_free,
            has_verifier=bool(verifier),
        )
        if preview is ResumeAction.SKIP:
            # Say only what is known. `IdempotencyLedger` persists a result
            # HASH, never the result, so nothing is "reused" here: the step is
            # not re-run, and its original return value is gone. A caller
            # reading `outcome.result` on a SKIP gets None because None is all
            # that can honestly be offered.
            result_hash = existing.result_hash if existing is not None else None
            return StepOutcome(
                index, step_id, correlation_id, StepStatus.SKIPPED,
                f"completed in an earlier run and not re-run; the ledger retains "
                f"only a result hash ({result_hash}), so the original result is "
                f"unavailable",
                risk_tier=risk_tier,
            )
        if preview is ResumeAction.ESCALATE:
            # No audit row is written here, deliberately. The only refusal row
            # available is AUTHORIZATION deny, and `reconstruct()` would then
            # report DENIED — asserting the step definitely did not run, when
            # the entire reason for escalating is that nobody knows. The prior
            # run's INTENT-without-OUTCOME already resolves to UNKNOWN, which is
            # the honest state. See ORCHESTRATION_BOUNDARY.md §2.
            return StepOutcome(
                index, step_id, correlation_id, StepStatus.ESCALATED,
                "resume state unknown for a side-effecting step with no verifier: "
                "a human must decide; never silently re-run",
                risk_tier=risk_tier,
            )
        if preview is ResumeAction.VERIFY_FIRST:
            # The plan named a verifier, but running it is a dispatch, and this
            # module does not invent one or fold it into the step it is meant to
            # check. Hand it back rather than guess.
            return StepOutcome(
                index, step_id, correlation_id, StepStatus.ESCALATED,
                f"resume requires running the plan's verifier first ({verifier!r}); "
                f"the runner does not execute verifiers on its own initiative",
                risk_tier=risk_tier,
            )

        # Recovery reservation — the authoritative admission boundary. GATE 5's
        # `may_recover()` remains a policy check because its reason participates
        # in the approval flow. The atomic cross-runner claim belongs after all
        # approval/recheck gates, but before GATE 7 writes any in-progress state.
        # Unchanged position/behavior from before the Blocker 1 fix: no ledger
        # claim exists yet at this point (GATE 6 above is read-only), so a
        # guard refusal here still leaves zero ledger trace, exactly as before.
        if guard is not None:
            try:
                guard.begin_attempt()
            except RecoveryInFlight as exc:
                return self._refuse(
                    index, step_id, correlation_id, StepStatus.BLOCKED,
                    f"blocked_by_recovery_reservation: {exc}",
                    risk_tier=risk_tier,
                )

        # Charge the global budget atomically before any dispatch. Per-service
        # reservations alone cannot stop different services racing for one slot.
        budget_reserved = False
        if service:
            require_auto = authorization.verdict is RecoveryVerdict.AUTO_APPROVED
            try:
                admission = self.rt.recovery.reserve_recovery(service, require_auto=require_auto)
            except BaseException:
                self._close_recovery(guard, service, recovered=False, budget_reserved=True)
                raise
            if (admission.verdict is RecoveryVerdict.FORBIDDEN
                    or (require_auto and admission.verdict is not RecoveryVerdict.AUTO_APPROVED)):
                self._close_recovery(guard, service, recovered=False, budget_reserved=True)
                return self._refuse(
                    index, step_id, correlation_id, StepStatus.BLOCKED,
                    f"blocked_by_recovery_budget: {admission.reason}", risk_tier=risk_tier,
                )
            budget_reserved = True

        # GATE 7 — the real, atomic admission decision + claim (Blocker 1
        # fix), then intent/audit, per `/route` §4.7. `claim()` replaces the
        # former `begin()` here: GATE 6's preview above can race (two
        # concurrent callers can both see RUN there), but this call is
        # authoritative and atomic — see core/idempotency.py's
        # IdempotencyLedger.claim() docstring. If the preview was stale (a
        # concurrent caller changed the row between GATE 6 and here), this
        # can still resolve to SKIP/ESCALATE/VERIFY_FIRST; any recovery
        # reservation just acquired above is released before returning,
        # exactly as this GATE's own except-handler below already does for
        # a bookkeeping failure.
        try:
            claim_result = self.ledger.claim(
                self.mission_id, step_id, payload,
                side_effect_free=side_effect_free,
                has_verifier=bool(verifier),
                correlation_id=correlation_id,
            )
        except BaseException:
            if guard is not None:
                self._close_recovery(guard, service, recovered=False, budget_reserved=budget_reserved)
            raise

        if claim_result.action is not ResumeAction.RUN:
            if guard is not None:
                self._close_recovery(guard, service, recovered=False, budget_reserved=budget_reserved)
            if claim_result.action is ResumeAction.SKIP:
                record = claim_result.record
                result_hash = record.result_hash if record is not None else None
                return StepOutcome(
                    index, step_id, correlation_id, StepStatus.SKIPPED,
                    f"completed in an earlier run and not re-run; the ledger "
                    f"retains only a result hash ({result_hash}), so the "
                    f"original result is unavailable",
                    risk_tier=risk_tier,
                )
            if claim_result.action is ResumeAction.ESCALATE:
                return StepOutcome(
                    index, step_id, correlation_id, StepStatus.ESCALATED,
                    "resume state unknown for a side-effecting step with no "
                    "verifier: a human must decide; never silently re-run"
                    + claim_result.note,
                    risk_tier=risk_tier,
                )
            return StepOutcome(
                index, step_id, correlation_id, StepStatus.ESCALATED,
                f"resume requires running the plan's verifier first "
                f"({verifier!r}); the runner does not execute verifiers on "
                f"its own initiative" + claim_result.note,
                risk_tier=risk_tier,
            )

        intent = claim_result.intent
        try:
            # From here on, an IN_FLIGHT admission exists whether or not the
            # audit writes below succeed — run_step()'s fail-closed handler
            # needs to know that to avoid writing a DENIED-implying audit row
            # for a step the ledger says may still be about to run.
            state["intent_recorded"] = True
            self.rt.audit.record_intent(
                correlation_id, actor=self.actor, tool=action, payload=payload
            )
            self.rt.audit.record_authorization(
                correlation_id, decision="allow",
                reason="kill switch armed; autonomy permits; scope clear"
                       + ("; recovery gates cleared" if service else ""),
                risk_tier=risk_tier, actor=self.actor,
            )
        except BaseException:
            if guard is not None:
                self._close_recovery(guard, service, recovered=False, budget_reserved=budget_reserved)
            raise

        result: Any = None
        dispatch_error: Optional[str] = None
        dispatch_returned = False
        completion_outcome: Optional[LeaseOutcome] = None
        try:
            # ------------------------ THE DISPATCH BOUNDARY ------------------------
            try:
                if os.environ.get("JARVIS_F108_WORKER") == "1":
                    from core.f108_supervision import assert_release
                    assert_release()
                result = self._dispatch(step, service)
                dispatch_returned = True
            except SystemHalted:
                # A halt raised BY the dispatcher is a halt, not a tool failure.
                # `SystemHalted` subclasses RuntimeError, so without this it would
                # be caught below and reported as an ordinary FAILED outcome —
                # and a caller doing `try: run(...) except SystemHalted:` would
                # never see it. The `finally` blocks still close the ledger and
                # the recovery accounting on the way out.
                raise
            except UncertainDispatch:
                # Preserve IN_FLIGHT and INTENT. The action may have run.
                raise
            except Exception as exc:  # noqa: BLE001 - a failing tool is an outcome
                dispatch_error = f"{type(exc).__name__}: {exc}"
            finally:
                # Set even if the dispatcher raised a BaseException: past this
                # point nothing may report that the step did not run.
                state["dispatched"] = True
            # -----------------------------------------------------------------------

            if dispatch_error is None:
                completion_outcome = self.ledger.complete(
                    intent.intent_key, result, lease_token=intent.lease_token
                )
            else:
                completion_outcome = self.ledger.fail(intent.intent_key, intent.lease_token)
        finally:
            # The budget was already charged before dispatch. Close the
            # per-service reservation on EVERY attempted recovery, in a
            # finally so it cannot be skipped by a raising probe, a failing
            # ledger write, or a BaseException unwinding the stack. Skipping
            # budget charge would hand the next restart storm a free
            # attempt, and leaving `begin_attempt()`'s lock set would wedge the
            # guard for this service permanently.
            #
            # The probe is called inside its own catch-everything so that even a
            # BaseException (or a SystemHalted the probe raises) closes the
            # accounting FIRST and is re-raised afterwards. Previously this was
            # a bare call, so a BaseException escaped the finally mid-expression
            # and left the guard locked with the attempt uncounted — the exact
            # failure this block claims to make impossible.
            if service:
                recovered = False
                probe_failure: Optional[BaseException] = None
                if dispatch_returned and guard is not None:
                    try:
                        recovered = self._probe_recovered(service)
                    except BaseException as exc:  # noqa: BLE001 - re-raised below
                        probe_failure = exc
                self._close_recovery(
                    guard, service, recovered=recovered, prior_failure=probe_failure,
                    budget_reserved=budget_reserved,
                )
                if probe_failure is not None:
                    raise probe_failure

        if dispatch_error is not None:
            self.rt.audit.record_outcome(correlation_id, result=None, error=dispatch_error)
            if completion_outcome is LeaseOutcome.STALE_LEASE_IGNORED:
                # Defense-in-depth, not an expected path (see claim()/
                # complete()/fail()'s docstrings): side_effect_free=True
                # never gates on the token, and nothing else re-claims an
                # IN_FLIGHT row out from under its holder for
                # side_effect_free=False. Reaching here means the ledger's
                # bookkeeping for this attempt is no longer trustworthy —
                # surfaced loudly rather than silently reported as FAILED.
                return StepOutcome(
                    index, step_id, correlation_id, StepStatus.ESCALATED,
                    "dispatch raised, and the ledger no longer recognized this "
                    "attempt's claim when recording the failure (stale lease) — "
                    "ledger bookkeeping for this step is no longer trustworthy; "
                    "a human must inspect it directly",
                    risk_tier=risk_tier, error=dispatch_error,
                )
            return StepOutcome(
                index, step_id, correlation_id, StepStatus.FAILED,
                "dispatch raised", risk_tier=risk_tier, error=dispatch_error,
            )
        self.rt.audit.record_outcome(correlation_id, result=result, error=None)
        if completion_outcome is LeaseOutcome.STALE_LEASE_IGNORED:
            return StepOutcome(
                index, step_id, correlation_id, StepStatus.ESCALATED,
                "dispatch succeeded, and the ledger no longer recognized this "
                "attempt's claim when recording completion (stale lease) — ledger "
                "bookkeeping for this step is no longer trustworthy; a human must "
                "inspect it directly",
                risk_tier=risk_tier, result=result,
            )
        return StepOutcome(
            index, step_id, correlation_id, StepStatus.DISPATCHED,
            "dispatched", risk_tier=risk_tier, result=result,
        )

    def _dispatch(self, step: Step, service: Optional[str]) -> Any:
        """The one and only place this module calls an injected dispatcher.

        Routing is unconditional on `service` presence (CR-3/F-074): a
        `service`-bearing step goes to `recovery_dispatcher` regardless of its
        `action`, and never to `dispatcher`. `service` is the value the gate
        chain read and enforced, not a fresh read of `step`, so a step mutated
        after gating (e.g. by an approver holding a reference to it) cannot be
        routed differently from how it was gated. GATE 5 has already refused
        the step if no recovery dispatcher is injected; the check is repeated
        here so this invariant does not depend on that earlier gate.
        """
        if service is not None:
            if self.recovery_dispatcher is None:
                raise RuntimeError(
                    "MissionRunner: service-bearing step reached _dispatch() "
                    "with no recovery dispatcher; refusing to route it to the "
                    "ordinary dispatcher"
                )
            return self.recovery_dispatcher(step.get("action"), service)
        return self.dispatcher(step)

    # ------------------------------------------------------------- helpers

    def _probe_recovered(self, service: str) -> bool:
        """Run the injected POST-action probe. A raising probe is not evidence.

        `classify_probe()` in `infrastructure/guards.py` makes the same call for
        the same reason: a broken probe tells you nothing about the service. The
        conservative reading is "not recovered", which can only tighten the
        guard (it counts a failed recovery and moves the breaker toward OPEN),
        never loosen it.
        """
        if self.health_check is None:
            return False
        try:
            result = self.health_check(service)
            # Only an actual boolean is admissible recovery evidence. In
            # particular, plain 0/1 integers and truthy strings are malformed.
            return result if isinstance(result, bool) else False
        except SystemHalted:
            # A probe that reports a halt is reporting a halt, not an unhealthy
            # service. The caller closes the recovery accounting and re-raises.
            raise
        except Exception:  # noqa: BLE001 - a broken probe is not a healthy service
            return False

    def _close_recovery(
        self,
        guard: Optional[RecoveryGuard],
        service: Optional[str],
        recovered: bool,
        prior_failure: Optional[BaseException] = None,
        budget_reserved: bool = False,
    ) -> None:
        """Close the service reservation and preserve exception priority.

        With `budget_reserved=True`, accounting was charged before dispatch
        (or admission failed and there is no attempt to charge); never charge
        twice. The default retains legacy standalone cleanup accounting.
        Every dispatched attempt consumes blast radius and releases its guard.
        Historical exception-priority contract:
        changes (A4, RecoveryAuthorizer-leg wiring, `G-RECOVERYAUTH-WIRING-1`):
        a new failure raised by either of those two calls is never
        allowed to silently replace a failure that was already decided
        to propagate. Priority, highest first: (1) `prior_failure` — an
        exception the caller already captured for a deferred re-raise
        (the probe-failure case: caught in its own `except`, so
        `sys.exc_info()` no longer sees it by the time this runs); (2)
        whatever is actively propagating into this call per
        `sys.exc_info()` — covers `SystemHalted` from `_dispatch`/the
        probe, and a `ledger.claim()`/`complete()`/`fail()`/audit-write
        failure, all of which call this method from a context where
        `sys.exc_info()` correctly reflects them; (3) `guard.end_attempt()`'s
        own failure (e.g. `ClaimReconciled` — matches this leg's
        pre-existing, already-shipped propagation exactly, when nothing
        above applies); (4) `record_recovery()`'s own failure
        (`RecordRecoveryRetryExhausted`) — lowest priority, surfaced
        only when nothing above pre-empts it, never silently swallowed.
        A pre-empted secondary failure is not silently dropped either —
        see `_log_close_recovery_secondary_failure()`.
        """
        already_propagating = prior_failure if prior_failure is not None else sys.exc_info()[1]
        guard_exc: Optional[BaseException] = None
        if guard is not None:
            try:
                guard.end_attempt(recovered)
            except BaseException as exc:  # noqa: BLE001 - re-raised or logged below
                guard_exc = exc
        record_exc: Optional[BaseException] = None
        if service and not budget_reserved:
            # Every attempt consumes blast radius, including failed ones —
            # `record_recovery`'s own docstring is explicit about this.
            # Unconditional, regardless of what end_attempt() above did.
            try:
                self.rt.recovery.record_recovery(service)
            except BaseException as exc:  # noqa: BLE001 - re-raised or logged below
                record_exc = exc

        if already_propagating is not None:
            if guard_exc is not None or record_exc is not None:
                self._log_close_recovery_secondary_failure(
                    already_propagating, guard_exc, record_exc
                )
            return
        if guard_exc is not None:
            if record_exc is not None:
                # guard_exc outranks record_exc even when nothing else was
                # propagating -- but a pre-empted record_exc here is real
                # evidence too, not noise. Fixed post-implementation-review
                # (independent review of commit 917e3c6): the prior version
                # of this branch raised guard_exc directly, silently
                # dropping record_exc with no log trace at all in this one
                # combination -- the exact "not silently dropped" invariant
                # this method's own docstring already claimed, but did not
                # yet uphold here.
                self._log_close_recovery_secondary_failure(guard_exc, None, record_exc)
            raise guard_exc
        if record_exc is not None:
            raise record_exc

    def _log_close_recovery_secondary_failure(
        self,
        primary: BaseException,
        guard_exc: Optional[BaseException],
        record_exc: Optional[BaseException],
    ) -> None:
        """Best-effort only. MUST NOT raise — see
        G0-design-route-entrypoint-wiring-v3.md, Finding 1. A failure
        here (e.g. a closed stderr pipe) is silently absorbed rather
        than propagated, because propagating it would replace `primary`
        in exactly the way this whole mechanism exists to prevent — the
        same class of bug this revision was commissioned to close,
        self-inflicted through the fix's own logging path. Silence on a
        logging failure is an acceptable cost; a masked `SystemHalted`
        or `ClaimReconciled` is not."""
        try:
            if guard_exc is not None:
                print(
                    f"_close_recovery: guard.end_attempt() raised "
                    f"{type(guard_exc).__name__}: {guard_exc} -- pre-empted by "
                    f"already-propagating {type(primary).__name__}: {primary}",
                    file=sys.stderr,
                )
            if record_exc is not None:
                print(
                    f"_close_recovery: record_recovery() raised "
                    f"{type(record_exc).__name__}: {record_exc} -- pre-empted by "
                    f"already-propagating {type(primary).__name__}: {primary}",
                    file=sys.stderr,
                )
        except BaseException:  # noqa: BLE001 - deliberately blanket; see docstring
            pass

    def _guard_for(self, service: str) -> RecoveryGuard:
        if service not in self._guards:
            guard = (
                self._guard_provider(service) if self._guard_provider
                else RecoveryGuard(service=service)  # class default policy only
            )
            guard.use_reservation_store(
                os.path.join(_state_dir(self.rt), RECOVERY_GUARD_FILENAME)
            )
            self._guards[service] = guard
        return self._guards[service]

    def close(self) -> None:
        """Close every guard `_guard_for()` constructed and cached for this
        runner's lifetime (e.g. a `PersistentRecoveryGuard`'s durable
        campaign-state connection). A caller that constructs a fresh
        `MissionRunner` per step-dispatch (`core/route_entrypoint.py`'s
        `run_one_step()`) must call this once the runner is done being
        used, the same way it already closes its `IdempotencyLedger` --
        otherwise this connection is only reclaimed by garbage collection.
        Guards with no `close()` of their own (the base `RecoveryGuard`)
        are left alone. Idempotent for guards whose own `close()` is.

        Every cached guard gets its own close() attempt regardless of
        whether an earlier guard's close() raised -- mirrors
        `_close_recovery()`'s own "every owned resource gets cleaned up,
        not just the first" discipline just above. If more than one
        guard's close() raises, the first exception is what propagates
        (callers already handle a single exception from this method);
        any later one is logged, best-effort, not silently dropped."""
        first_exc: Optional[BaseException] = None
        for guard in self._guards.values():
            if not hasattr(guard, "close"):
                continue
            try:
                guard.close()
            except BaseException as exc:  # noqa: BLE001 - every guard must still get its own close attempt
                if first_exc is None:
                    first_exc = exc
                else:
                    try:
                        print(
                            f"MissionRunner.close(): a guard's close() raised "
                            f"{type(exc).__name__}: {exc} -- pre-empted by an "
                            f"earlier guard's {type(first_exc).__name__}: {first_exc}",
                            file=sys.stderr,
                        )
                    except BaseException:  # noqa: BLE001 - logging must never mask the real failure
                        pass
        if first_exc is not None:
            raise first_exc

    def _ask_approval(
        self,
        step: Step,
        correlation_id: str,
        reasons: List[str],
        risk_tier: int,
        *,
        index: Optional[int] = None,
        step_id: Optional[str] = None,
        gate: Optional[str] = None,
    ) -> Tuple[bool, str, str, str]:
        """Consult the injected human approver and record what they said.

        F-102 S2: an approver whose `accepts_context` attribute is the literal
        `True` also receives `context=ApprovalContext(...)`; every other
        approver is called exactly as before. For such a context approver, an
        approving answer's note is its decision id, and the decision id and
        the approving (broker) principal are appended to the approval audit
        reason's provenance. Shape checks are identical for both kinds; in
        addition (owner Decision 16, 2026-12-10), a context approver's
        approval must carry a decision id matching `_DECISION_ID_RE` and a
        principal matching `_BROKER_PRINCIPAL_RE`, or it raises
        `MalformedApproval` (BLOCKED, zero dispatch, no approval row).
        """
        approval_content = _approval_content(step, risk_tier)
        if self.approver is None:
            reason = (
                "no approver configured; absence is not consent: "
                + "; ".join(reasons)
            )
            self.rt.audit.record_approval(
                correlation_id, decision="deny", reason=reason, actor=self.actor
            )
            binding = _approval_binding_from_content(
                approval_content, UNKNOWN_APPROVING_PRINCIPAL
            )
            return False, reason, UNKNOWN_APPROVING_PRINCIPAL, binding

        # One shape: (approved: bool, note: str, approving_principal: Optional[str]).
        # A malformed approver raises
        # here, before any approval row is written, and the caller's fail-closed
        # handler turns that into a BLOCKED step rather than a dispatch.
        #
        # `is True`, never bool(). This file uses the words "approve"/"deny" for
        # audit decisions everywhere else, so an approver returning
        # ("deny", "operator said no") is a natural mistake — and bool("deny")
        # is True, which would turn an explicit refusal into a dispatch. Only
        # the literal True approves; every other shape fails closed.
        #
        # The `Approver` Protocol declares `-> Tuple[bool, str, Optional[str]]`, but this repo
        # has no type checker configured anywhere, so nothing verifies a real
        # approver actually returns that at runtime — the check below is what
        # does. Do not delete it as "redundant" because the Protocol says so.
        #
        # F-102 S2: `context=` goes only to an approver that opts in with the
        # literal `accepts_context = True` (`is True`, for the same reason as
        # the flag check below). Read statically with inspect.getattr_static,
        # never the getattr() builtin (see test_there_is_exactly_one_dispatch_boundary).
        # A missing attribute means a legacy approver; a malformed declaration
        # raises and the caller's fail-closed handler turns it into a BLOCKED step.
        # Review B F4 (fix1215 C2): static lookup and shape check; see
        # _approver_takes_context. Raises MalformedApproval -> BLOCKED.
        accepts_context = _approver_takes_context(self.approver)
        approver_kwargs: Dict[str, ApprovalContext] = {}
        if accepts_context:
            if index is None or step_id is None or gate is None:
                raise ValueError(
                    "approval context incomplete: index, step_id and gate are required "
                    "to consult a context-accepting approver"
                )
            approver_kwargs["context"] = ApprovalContext(
                mission_id=self.mission_id,
                index=index,
                step_id=step_id,
                correlation_id=correlation_id,
                gate=gate,
                effective_risk_tier=risk_tier,
                approval_content_sha256=hashlib.sha256(
                    approval_content.encode("utf-8")
                ).hexdigest(),
            )
        response = self.approver(step, list(reasons), **approver_kwargs)
        if not isinstance(response, tuple) or len(response) != 3:
            raise MalformedApproval(
                "approver must return exactly "
                "(approved: bool, note: str, approving_principal: Optional[str])"
            )
        approved_raw, note, principal_raw = response
        if approved_raw is not True and approved_raw is not False:
            raise MalformedApproval(
                f"approver returned {approved_raw!r} for the approved flag; it must be "
                f"exactly True or False. Refusing to guess what a non-boolean means."
            )
        if principal_raw is not None and not isinstance(principal_raw, str):
            raise MalformedApproval(
                "approver returned a non-string approving principal; it must be a "
                "string or None when identity is unavailable"
            )
        if accepts_context and approved_raw is True:
            # Owner Decision 16 (2026-12-10): an opted-in approver's approval
            # without a valid decision id, or without a valid principal, is
            # refused (fail closed -> BLOCKED). The message is constant text:
            # the rejected values are never echoed into the audit trail.
            # Review B F1: EXACT `str` only (`type(x) is str`), never
            # `isinstance`. A str subclass passes `fullmatch` on its real
            # buffer but can override __str__, strip, __format__, __eq__ ...
            # so the text later recorded would not be the text validated.
            if type(note) is not str or _DECISION_ID_RE.fullmatch(note) is None:
                raise MalformedApproval(
                    "context approver approved without a valid decision id "
                    "(required: 1-64 characters from A-Z a-z 0-9 _ -); "
                    "an approval that cannot be reconciled is not consent"
                )
            # Review B F3: "UNKNOWN" is the runner's identity-unavailable
            # marker; a context approver may not claim it as a principal.
            if (
                type(principal_raw) is not str
                or _BROKER_PRINCIPAL_RE.fullmatch(principal_raw) is None
                or principal_raw == UNKNOWN_APPROVING_PRINCIPAL
            ):
                raise MalformedApproval(
                    "context approver approved without a valid principal "
                    "(required: 1-64 characters from A-Z a-z 0-9 _ . @ -, "
                    "and not the reserved identity-unavailable marker)"
                )
            # Record exactly the validated exact-str objects: no str(), no
            # .strip() (the patterns admit no whitespace, so nothing to strip).
            approving_principal = principal_raw
        elif accepts_context:
            # Review B F2 (fix1215 C2): a context approver's REFUSAL. Its
            # identity is validated like an approval's; anything else is
            # recorded as the identity-unavailable marker. The refusal text
            # goes only into the escaped approval-refusal-json field, never
            # into a decision-id field (approval_id stays null).
            approving_principal = (
                principal_raw
                if type(principal_raw) is str
                and _BROKER_PRINCIPAL_RE.fullmatch(principal_raw) is not None
                else UNKNOWN_APPROVING_PRINCIPAL
            )
            note = _refusal_note_text(note)
        else:
            approving_principal = (
                principal_raw.strip()
                if isinstance(principal_raw, str) and principal_raw.strip()
                else UNKNOWN_APPROVING_PRINCIPAL
            )
            note = str(note)
        approved = approved_raw is True
        approval_binding = _approval_binding_from_content(
            approval_content, approving_principal
        )
        provenance = (
            f"approval-principal={approving_principal}; "
            f"approval-binding sha256={approval_binding}"
        )
        if accepts_context and approved:
            # F-102 S2: a context approver's approving note is its decision id
            # (the broker's `decision_id`), validated above (Decision 16), so
            # it is always present here. Recorded with the principal it
            # returned so the row can be reconciled against the broker's own
            # decision log. Audit text only: no gate reads it.
            provenance += (
                f"; approval-decision-id={note}; "
                f"approval-broker-principal={approving_principal}"
            )
        reason = f"{'; '.join(reasons)}; {provenance}{(' | ' + note) if note else ''}"
        # JV-GOV-1800 (fix1215 C2): the structured payload carries the binding
        # and, only for an approving context (broker) answer, the exact
        # decision id the approver consumed; every refusal records null.
        self.rt.audit.record_approval(
            correlation_id,
            decision="approve" if approved else "deny",
            reason=reason,
            actor=approving_principal,
            approval_binding=approval_binding,
            approval_id=note if (accepts_context and approved) else None,
        )
        return approved, reason, approving_principal, approval_binding

    def _refuse(
        self,
        index: int,
        step_id: str,
        correlation_id: str,
        status: StepStatus,
        reason: str,
        risk_tier: int,
        error: Optional[str] = None,
    ) -> StepOutcome:
        """Record a refusal and end the step. Never touches the ledger.

        Only an AUTHORIZATION deny is written: no INTENT, because no tool call
        is about to happen. `reconstruct()` reads this back as DENIED.

        `risk_tier` is passed in rather than re-derived from the step, so the
        audit row and the outcome both record the EFFECTIVE tier the gates
        actually decided on — not the tier the plan claimed for itself.
        """
        self.rt.audit.record_authorization(
            correlation_id, decision="deny", reason=reason,
            risk_tier=risk_tier, actor=self.actor,
        )
        return StepOutcome(
            index, step_id, correlation_id, status, reason,
            risk_tier=risk_tier, error=error,
        )

    @staticmethod
    def _risk_tier(step: Step) -> int:
        """A step with no usable declared tier is treated as UNDECLARED_RISK_TIER."""
        try:
            return int(step.get("risk_tier", UNDECLARED_RISK_TIER))
        except (TypeError, ValueError):
            return UNDECLARED_RISK_TIER


def next_index(step: Step, index: int, outcome: StepOutcome, total: int) -> Optional[int]:
    """Public wrapper for `MissionRunner._next_index()` — the identical
    branch-selection logic `run()` uses internally, exposed so an external
    per-step orchestrator (e.g. `core/route_entrypoint.py`, which must drive
    steps one at a time to interleave real human approval between them, and
    so cannot simply call `run()`) follows the exact same semantics rather
    than a hand-rolled copy that could silently diverge from `run()`'s own.
    Delegates entirely; adds no logic of its own.
    """
    return MissionRunner._next_index(step, index, outcome, total)


def ledger_path(rt: Any) -> str:
    """Ratified location for the execution-intent ledger: JARVIS_DATA/jarvis_intent.db.

    `Runtime` does not build an `IdempotencyLedger` (confirmed: `core/bootstrap.py`
    imports neither `core.idempotency` nor `infrastructure.guards`), and this
    milestone does not change `Runtime`. The path lives here instead of being
    re-chosen by each caller.
    """
    return os.path.join(_state_dir(rt), LEDGER_FILENAME)


def _state_dir(rt: Any) -> str:
    """F-093 R1 (CONTRACT-B6-R1 WP-C): protected runtime stores live under
    ``rt.state`` (JARVIS_STATE) when it is set, else under ``rt.data``."""
    try:
        state = rt.state
    except AttributeError:
        state = None
    return state if isinstance(state, str) and state else rt.data
