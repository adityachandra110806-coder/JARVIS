"""
reconciliation_sweep — the standalone, periodically-invoked companion to
`infrastructure.persistent_guards`'s reconciliation mechanism.

Implements `campaigns/A4-recovery-admission-persistence/G0-design-reconciliation-scheduler-v2.md`
exactly, as independently reviewed (`G1-review-reconciliation-scheduler-v2.md`,
PASS_WITH_DISCLOSED_GAPS) and authorized for implementation by Council
Decision `JARVIS-A5-CAMPAIGN-CR-006-DEC-1`. Does not modify
`core/route_entrypoint.py`, `core/mission_runner.py`,
`core/campaign_state.py`, `infrastructure/guards.py`,
`infrastructure/persistent_guards.py`, or `core/recovery_authorization.py`
-- all are used exactly as they already exist. (`core/bootstrap.py` was
later given a role-scoped preflight for this sweep: F-094 / P1.)

Why this exists
----------------
`infrastructure.persistent_guards.reconcile_service()` -- the mechanism
that actively releases a crashed claim's lease and resolves its
disposition -- had zero production callers in this repository before
this module existed (`G1-review-route-entrypoint-propagation.md`). A
`PersistentRecoveryGuard` wired into the real CLI without something
periodically invoking `reconcile_service()` would leave a genuine
process crash's claim durably locked with no automatic remediation --
the exact "indefinite operational lockout" this whole campaign's own
governing Council decision (`CR-001-DEC-1`) already ruled unacceptable.

This script is that "something." It is intended to be invoked
periodically by an operator-configured OS-level scheduler (systemd
timer or cron, per this project's Ubuntu 24.04 LTS deployment target) --
this module does not configure that scheduler itself, only the script
it should invoke, matching `core/route_entrypoint.py`'s and
`core/bootstrap.py`'s own established "one `python -m core.X` script,
deployment wires up when it runs" pattern.

What this script does, each pass
-----------------------------------
1. `rt.preflight(role="reconciliation_sweep")` -- refuses to run at all
   (before any store is opened or heartbeat written) on any preflight
   blocker: HALT / kill switch, safety binding, advisory kill switch or
   scope guard, broken audit chain, root, state paths, executable binding,
   workspace topology, or unwritable data. The sweep role differs from
   the default full profile in exactly one way (F-094 / P1): a read-only
   workspace is reported but not a blocker, matching the Stage 9b unit's
   confinement (only /srv/jarvis/data writable). Autonomy level is
   reported by preflight but, as for every entry point, is not itself a
   preflight blocker.
2. Scans `CampaignStateStore` directly for every service with at least
   one real, non-terminal claim (`_scan_pending_claims()`) -- complete by
   construction, regardless of whether that claim came from a
   pre-authorized (Tier-2) or a one-time-approved (Tier-3) admission. A
   malformed claim row (JV-REL-855) is reported in `malformed_claims`,
   stays blocking, and withholds release for the service(s) it may
   belong to; it does not abort the pass before the heartbeat.
3. Calls the already-independently-reviewed `reconcile_service()` for
   each -- unchanged, untouched, the exact function `G1-review-v8.md`
   and `G1-review-implementation.md` already validated.
4. Writes a durable heartbeat (`write_heartbeat()`) at the end of the
   pass, REGARDLESS of individual per-service outcomes -- this is what
   `PersistentRecoveryGuard.begin_attempt()`'s hard gate checks before
   ever admitting a recovery; see that module's docstring for why a
   missing or stale heartbeat means unconditional refusal.

What this script does not do
--------------------------------
Does not implement any retry/backoff logic beyond what
`reconcile_service()` already has internally -- a service whose
reconciliation attempt raises this pass is simply retried automatically
next pass, `SWEEP_INTERVAL_SECONDS` later. Does not abort the whole
pass on one service's failure -- see `write_heartbeat()`'s own
docstring for why the heartbeat updates regardless (avoiding an
availability cascade where one persistently-misconfigured service
denies admission for every other, healthy one). Does not implement its
own process-restart logic -- inherited entirely from the OS-level
scheduler, which already re-invokes a script on its next scheduled
tick regardless of the previous invocation's outcome.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any, Dict

from core.bootstrap import AuditConfigurationError, Runtime
from core.mission_runner import RECOVERY_GUARD_FILENAME
from infrastructure.guards import RecoveryReservationStore
from infrastructure.persistent_guards import (
    RECOVERY_CLAIM_STATE_FILENAME,
    RECONCILIATION_GRACE_SECONDS,
    _open_campaign_state_with_retry,
    MalformedClaimError,
    _scan_pending_claims,
    reconcile_service,
    write_heartbeat,
)

# Consecutive-failure threshold for the persistent-failure marker in a
# pass's JSON output -- see G0-design-reconciliation-scheduler-v2.md §6.
# Proposed at 3 passes (~15 minutes at the default SWEEP_INTERVAL_SECONDS)
# -- a real, if modest, strengthening of observability beyond a single
# pass's own result, not a full alerting integration (named as a
# remaining open item in that design document).
PERSISTENT_FAILURE_THRESHOLD = 3
_FAILURE_COUNTS_RESOURCE_KEY = "recovery_sweep_failure_counts"


def claim_state_path(rt: Any) -> str:
    return os.path.join(rt.data, RECOVERY_CLAIM_STATE_FILENAME)


def reservation_path(rt: Any) -> str:
    return os.path.join(rt.data, RECOVERY_GUARD_FILENAME)


def _load_failure_counts(cs) -> Dict[str, int]:
    row = cs.read(_FAILURE_COUNTS_RESOURCE_KEY)
    if row is None:
        return {}
    return dict(row.payload.get("counts", {}))


def _save_failure_counts(cs, counts: Dict[str, int]) -> None:
    row = cs.read(_FAILURE_COUNTS_RESOURCE_KEY)
    if row is None:
        cs.create(_FAILURE_COUNTS_RESOURCE_KEY, "active", {"counts": counts})
        return
    cs.transition(_FAILURE_COUNTS_RESOURCE_KEY, row.generation, "active", "active",
                   {"counts": counts})
    # A lost CAS race here is a missed update to a diagnostic-only
    # counter, not a safety-relevant value -- no retry needed, matching
    # write_heartbeat()'s own "read-mostly liveness/diagnostic evidence,
    # not an exactly-once ledger" reasoning.


def run_one_sweep(rt: Any) -> Dict[str, Any]:
    """The testable core, mirroring `core/route_entrypoint.py`'s own
    `run_one_step(payload, rt=None)` convention: `rt` is normally
    constructed fresh in production; tests inject a pre-built `rt`
    pointed at a throwaway environment.

    F-094 / P1: the role literal below is the ONLY place in the repository
    that selects the reconciliation-sweep preflight profile. It is fixed
    here on purpose -- not a parameter of this function, not read from the
    environment, CLI or any stored state -- so no caller input can choose
    the weaker workspace requirement."""
    preflight = rt.preflight(role="reconciliation_sweep")
    if not preflight["go"]:
        return {"preflight": preflight, "swept": False}
    # F-093 R1 (CONTRACT-B6-R1 3.8, WP-C; Council COUNCIL-b6r1-trip-sweeprole-r1
    # Q2): in R1 mode the writer performs the pass. SWEEP_PASS is sent only
    # here, only after the literal-role preflight above returned GO; the
    # report hash is diagnostic. The writer never calls run_one_sweep (it
    # would re-run preflight as jarvis-state, REVIEW-P1 finding 3).
    if _r1_mode(rt):
        from core.state_protocol import StateWriterError
        refused = {"preflight": preflight, "swept": False, "results": {},
                   "persistent_failures": [], "heartbeat_at": None}
        if getattr(rt, "state_client", None) is None:
            return {**refused, "refused": "STATE_WRITER:UNAVAILABLE"}
        try:
            result = rt.state_client.sweep_pass(report_sha256=_report_sha256(preflight))
        except StateWriterError as exc:
            return {**refused, "refused": f"STATE_WRITER:{exc.code}"}
        return {"preflight": preflight, **result}
    return _sweep_pass_body(rt, preflight)


def _r1_mode(rt: Any) -> bool:
    state = getattr(rt, "state", None)
    return isinstance(state, str) and bool(state)


def _report_sha256(preflight: Dict[str, Any]) -> str:
    from core.safety_binding import canonical
    normalized = json.loads(json.dumps(preflight, sort_keys=True, default=str))
    return hashlib.sha256(canonical(normalized)).hexdigest()


def _sweep_pass_body(rt: Any, preflight: Dict[str, Any]) -> Dict[str, Any]:
    """The pass body of ``run_one_sweep`` (legacy mode), with no preflight
    call of its own (REVIEW-P1 finding 3): the caller has already obtained
    the literal-role preflight GO and passes its report through."""
    # cs's connection lifetime is protected from immediately after a
    # successful acquisition through every exit path below -- including a
    # subsequent initialization failure (e.g. RecoveryReservationStore's own
    # constructor raising) -- not just the loop-and-heartbeat body. Mirrors
    # core/coordinator.py's own _main() try/finally: cs.close() pattern for
    # the identical object type (Council ruling, HANDOVER.md SS193 item 6,
    # F-051: the original gap left this connection open on every path).
    cs = _open_campaign_state_with_retry(claim_state_path(rt))
    try:
        reservation_store = RecoveryReservationStore(reservation_path(rt))
        now = time.time()

        # JV-REL-855: malformed claim rows are reported, stay blocking, and
        # withhold release; they no longer abort the pass before its heartbeat.
        pending, withheld, malformed = _scan_pending_claims(claim_state_path(rt))
        services = sorted(pending)
        results: Dict[str, str] = {}
        failure_counts = _load_failure_counts(cs)
        persistent_failures = []

        for service in services:
            try:
                if service in withheld:
                    raise MalformedClaimError(withheld[service])
                reconcile_service(
                    cs, reservation_store,
                    claim_state_path(rt), reservation_path(rt),
                    service, now, RECONCILIATION_GRACE_SECONDS,
                )
                results[service] = "ok"
                failure_counts[service] = 0
            except Exception as exc:  # noqa: BLE001 -- one service's failure
                # must not abort the pass for every other service.
                results[service] = f"error: {exc}"
                failure_counts[service] = failure_counts.get(service, 0) + 1
                if failure_counts[service] >= PERSISTENT_FAILURE_THRESHOLD:
                    persistent_failures.append(service)

        _save_failure_counts(cs, failure_counts)
        # Heartbeat updates on completion of a full pass, regardless of
        # individual per-service outcomes above -- see write_heartbeat()'s
        # own docstring for why this is deliberate.
        write_heartbeat(cs, now)

        return {
            "preflight": preflight,
            "swept": True,
            "results": results,
            "persistent_failures": persistent_failures,
            "malformed_claims": malformed,
        }
    finally:
        cs.close()


def main(argv=None) -> int:
    try:
        rt = Runtime()
    except AuditConfigurationError as exc:
        # F-109: refused before any Runtime resource, preflight, store open
        # or heartbeat write.
        print(json.dumps({"preflight": {"go": False, "code": exc.code,
                                        "blockers": [exc.message]},
                          "swept": False}))
        return 2
    result = run_one_sweep(rt)
    print(json.dumps(result, default=str))
    return 0 if result.get("swept", False) else 2


if __name__ == "__main__":
    raise SystemExit(main())
