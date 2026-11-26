"""A3 -- bounded execution of one fixed sandbox write.

The A2->A3 boundary is explicit: a plan artifact is never treated as
permission to act.  A3 independently re-validates the plan against the
operator-owned authority envelope immediately before any execution intent or
filesystem side effect is created.

This is deliberately not a general executor.  Exactly one hardcoded means is
recognized, producing one fixed deterministic payload in one allow-listed
sandbox slot; plan-supplied strings can never select functions or tools.
Containment has independent pathname and object checks: Layer 1 maps the sole
authorized scope name to a fixed filename, while Layer 2 uses realpath and
component-aware containment (security/path_containment.py, CR-4) to reject
symlink and traversal-style pathname redirection.  Layer
2 remains load-bearing if Layer 1 is defective.  Before any write begins, the
writer rejects a pre-existing final pathname whose inode has multiple links as
an anomaly-detection precondition.  It then exclusively opens a
cryptographically randomized temporary name in the same directory and checks
the inode link count on that already-open descriptor as belt-and-suspenders
defense (O_EXCL makes failure structurally unreachable in practice), writes
and durably flushes the fixed payload, then atomically replaces the authorized
filename.

UNKNOWN is a first-class result distinct from FAILED.  After process death,
an IN_FLIGHT intent plus partial or absent evidence proves neither success nor
failure, so A3 never silently retries it or invents a conclusion.  FAILED is
reserved for an OSError observed from the write in this same process.

KNOWN, DISCLOSED LIMITATION (F-052, Council ruling HANDOVER.md SS193 item 6,
option (a): documentation only -- no reconciliation write, lease bypass, or
broader change is authorized): a crash between the write's atomic
``os.replace()`` and ``ledger.complete()`` leaves the ledger row permanently
IN_FLIGHT even though the execution genuinely and durably succeeded.  A resume
correctly returns SUCCEEDED via independent sandbox-content verification (see
``_verify_sandbox_write()`` below), but that verification is NOT recorded back
into the ledger -- the row stays IN_FLIGHT, and EVERY subsequent resume of the
same intent key repeats the identical verification from scratch rather than
short-circuiting on a prior success.  Anything that reports on IN_FLIGHT rows
directly (e.g. a hypothetical future monitor flagging intents IN_FLIGHT longer
than the expected lease window) would misreport this specific, genuinely
completed execution as stuck indefinitely.  This is an accepted trade-off, not
an oversight: closing it would require either a reconciliation write path this
module does not have, or accepting a lease-token bypass on ``complete()`` that
this repo's own idempotency-ledger design deliberately refuses (see
``core/idempotency.py``'s ``complete()`` docstring).

The ``after_chunk`` hook is test-only observability for deterministic hard-
death tests.  It is never wired to plan, means, scope, or any user content.
This module has zero imports of subprocess, socket, urllib, or http, and uses
no eval or exec capability.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from core.idempotency import IdempotencyLedger, ResumeAction
from security import path_containment
from core.planner import (
    AuthorityEnvelope,
    Plan,
    PlanStep,
    ValidationOutcome,
    validate_plan,
)


#: F-042 (Council ruling, HANDOVER.md SS128(c), 2026-09-14): this module is
#: an isolated A2->A3 boundary demonstrator and MUST remain structurally
#: unreachable -- directly or transitively -- from every production
#: dispatch entrypoint. Enforced by tests/test_a3_isolation_boundary.py,
#: not by any runtime check in this module (a runtime check here would
#: itself be the "H0 retrofit"/"runtime bypass" the ruling declined to
#: authorize). A violation of this invariant is a governance event
#: requiring a fresh Council ruling before it can be relaxed -- it is not
#: an ordinary test failure to be silenced or adjusted away.
FORBIDDEN_PRODUCTION_IMPORTERS = (
    "core.coordinator",
    "core.continuous_cycle",
    "core.mission_runner",
    "core.route_entrypoint",
)


SANDBOX_WRITE_MEANS = "write_sandbox_file"
SANDBOX_RESOURCE_NAME = "bytes_written"
_SCOPE_TARGET_TO_FILENAME = {"sandbox_slot_a": "payload.bin"}
_CHUNK_COUNT = 10
_CHUNK_SIZE = 512
_CHUNKS = tuple(bytes([i % 256]) * _CHUNK_SIZE for i in range(_CHUNK_COUNT))
_EXPECTED_PAYLOAD = b"".join(_CHUNKS)


class ExecutionOutcome(str, Enum):
    REJECTED = "rejected"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ExecutionResult:
    outcome: ExecutionOutcome
    reason: str


class _UnsafeSandboxTargetError(Exception):
    """The opened sandbox object failed an object-level safety check."""


def _resolve_sandbox_target(
    sandbox_root: str,
    scope_target: str,
    *,
    _bypass_layer1_for_test: bool = False,
) -> Optional[str]:
    if _bypass_layer1_for_test:
        filename = scope_target
    else:
        filename = _SCOPE_TARGET_TO_FILENAME.get(scope_target)
        if filename is None:
            return None

    root_real = path_containment.resolve(sandbox_root)
    candidate = path_containment.resolve(filename, root_real)
    if not path_containment.is_within(candidate, root_real):
        return None
    return candidate


def _write_chunks(path: str, chunks, *, after_chunk=None) -> None:
    # This pathname check is solely an anomaly-detection precondition: reject
    # a multiply-linked object already staged at the authorized destination.
    # Although the check and the later os.replace() are necessarily separated,
    # that interval does not create a data-safety TOCTOU gap.  os.replace()
    # never writes through the destination inode; it only repoints the directory
    # entry, so it remains safe regardless of what path names when it runs.  A
    # race can therefore only miss a transient anomaly (false negative) or flag
    # one that has since disappeared (cautious false positive), never overwrite
    # linked external content or report success for an unsafe write.
    try:
        if os.stat(path).st_nlink != 1:
            raise _UnsafeSandboxTargetError(
                "pre-existing sandbox target inode has multiple hardlinks"
            )
    except FileNotFoundError:
        pass

    temp_path = os.path.join(
        os.path.dirname(path),
        f".{os.path.basename(path)}.tmp-{secrets.token_hex(16)}",
    )
    fd = None
    try:
        fd = os.open(temp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)

        # O_EXCL plus the unpredictable per-invocation name should make a
        # pre-staged hardlink structurally impossible.  Keep this cheap
        # descriptor-bound check as belt-and-suspenders defense consistent
        # with the module's layered-defense philosophy.
        if os.fstat(fd).st_nlink != 1:
            raise _UnsafeSandboxTargetError(
                "sandbox target inode has multiple hardlinks"
            )

        for i, chunk in enumerate(chunks, start=1):
            remaining = memoryview(chunk)
            while remaining:
                written = os.write(fd, remaining)
                if written == 0:
                    raise OSError("sandbox write made no progress")
                remaining = remaining[written:]
            os.fsync(fd)
            if after_chunk is not None:
                after_chunk(i)

        os.close(fd)
        fd = None

        # Replacement never writes through the destination inode: it only
        # repoints this sandbox directory entry.  Even if path is a hardlink to
        # external data, that external link retains its old, untouched inode
        # while path atomically begins naming this fresh validated inode.
        os.replace(temp_path, path)
    except BaseException:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise


def _verify_sandbox_write(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return False
    return data == _EXPECTED_PAYLOAD


def execute_plan(
    ledger: IdempotencyLedger,
    execution_id: str,
    objective_id: str,
    envelope: AuthorityEnvelope,
    observed_state,
    plan: Plan,
    sandbox_root: str,
    *,
    after_chunk=None,
    _bypass_layer1_for_test: bool = False,
) -> ExecutionResult:
    if plan.objective_id != objective_id or envelope.objective_id != objective_id:
        return ExecutionResult(ExecutionOutcome.REJECTED, "objective mismatch between execution, plan, and envelope")

    validation = validate_plan(envelope, observed_state, plan)
    if validation.outcome is not ValidationOutcome.VALID:
        return ExecutionResult(
            ExecutionOutcome.REJECTED,
            f"plan validation refused execution: {validation.reason}",
        )

    if len(plan.steps) != 1:
        return ExecutionResult(
            ExecutionOutcome.REJECTED,
            "A3 executes exactly one bounded step per plan",
        )

    step: PlanStep = plan.steps[0]
    if step.means != SANDBOX_WRITE_MEANS:
        return ExecutionResult(ExecutionOutcome.REJECTED, "unrecognized/unauthorized means")

    byte_limit = envelope.resource_limit(SANDBOX_RESOURCE_NAME)
    if byte_limit is not None and not (0 <= len(_EXPECTED_PAYLOAD) <= byte_limit):
        return ExecutionResult(
            ExecutionOutcome.REJECTED,
            "fixed sandbox payload exceeds the bytes_written authority limit",
        )

    target_path = _resolve_sandbox_target(
        sandbox_root,
        step.scope_target,
        _bypass_layer1_for_test=_bypass_layer1_for_test,
    )
    if target_path is None:
        return ExecutionResult(
            ExecutionOutcome.REJECTED,
            "unauthorized or unresolvable scope target",
        )

    if (
        step.resource == SANDBOX_RESOURCE_NAME
        and step.resource_amount != len(_EXPECTED_PAYLOAD)
    ):
        return ExecutionResult(
            ExecutionOutcome.REJECTED,
            "declared bytes_written does not match the fixed sandbox payload size",
        )

    claim = ledger.claim(
        mission_id=execution_id,
        step_id=step.step_id,
        payload={"plan_id": plan.plan_id, "target": step.scope_target},
        side_effect_free=False,
        has_verifier=True,
    )
    if claim.action is ResumeAction.SKIP:
        return ExecutionResult(ExecutionOutcome.SUCCEEDED, "already completed (idempotent skip)")

    if claim.action in (ResumeAction.VERIFY_FIRST, ResumeAction.ESCALATE):
        if _verify_sandbox_write(target_path):
            # The original non-NULL lease token is unavailable on recovery;
            # complete(..., lease_token=None) would be ignored by the frozen
            # ledger.  Verified sandbox evidence independently proves success,
            # though the intent row may therefore remain IN_FLIGHT PERMANENTLY
            # -- see this module's own docstring (F-052, disclosed, accepted
            # limitation): every future resume of this exact intent key
            # re-verifies from scratch rather than short-circuiting on this
            # already-proven success, and anything reading IN_FLIGHT rows
            # directly would misreport this execution as stuck.
            return ExecutionResult(ExecutionOutcome.SUCCEEDED, "verified full sandbox payload after prior execution")
        return ExecutionResult(
            ExecutionOutcome.UNKNOWN,
            "prior execution in flight/failed; sandbox evidence does not conclusively prove completion",
        )

    intent = claim.intent
    if claim.action is not ResumeAction.RUN or intent is None:
        return ExecutionResult(ExecutionOutcome.UNKNOWN, "ledger returned no executable intent")
    try:
        _write_chunks(target_path, _CHUNKS, after_chunk=after_chunk)
    except _UnsafeSandboxTargetError as exc:
        ledger.fail(intent.intent_key, lease_token=intent.lease_token)
        # A hostile pre-existing object is a write-time safety-gate rejection,
        # not a failure encountered after execution of the payload began.
        return ExecutionResult(ExecutionOutcome.REJECTED, str(exc))
    except OSError as exc:
        ledger.fail(intent.intent_key, lease_token=intent.lease_token)
        return ExecutionResult(ExecutionOutcome.FAILED, f"sandbox write raised {exc!r}")

    ledger.complete(
        intent.intent_key,
        result={"target": step.scope_target},
        lease_token=intent.lease_token,
    )
    return ExecutionResult(ExecutionOutcome.SUCCEEDED, "fixed sandbox payload written and verified durably")
