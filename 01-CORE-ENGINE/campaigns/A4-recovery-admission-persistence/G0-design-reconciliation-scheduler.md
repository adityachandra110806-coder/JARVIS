# A4 Recovery-Admission Persistence — G0 Design, Reconciliation Scheduler

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**

**Authority for this document**: Council Decision Record
`JARVIS-A5-CAMPAIGN-CR-005-DEC-1`, which required "a designed and
independently reviewed production invocation path for
`reconcile_service()`" before `core/route_entrypoint.py` modification
may be authorized, with detailed conditions (finite recovery bound;
preserved fail-closed/per-claim invariants; claimant/reconciler and
concurrent-admission race coverage; retry/failure/observability/restart
behavior; integration sequencing so `PersistentRecoveryGuard` cannot
become reachable from the real CLI before, or independently of, its
reconciliation path). This document addresses exactly that, and only
that -- it does not authorize, and is not authorized to attempt,
implementation, scheduler deployment, or `core/route_entrypoint.py`
modification.

## 1. Why the finding matters, restated precisely

`infrastructure.persistent_guards.reconcile_service()` is not new
logic requiring its own re-review -- it is the SAME function, already
independently reviewed twice (`G1-review-v8.md` design-level,
`G1-review-implementation.md` implementation-level, both real-primitive
tested, both clean). The problem this document solves is narrower and
purely architectural: **nothing in this repository ever calls it.**
`G1-review-route-entrypoint-propagation.md` confirmed this by grep --
only test files reference it.

## 2. Architectural constraint this design must work within -- verified, not assumed

This repository has **no persistent daemon process** in its current
real architecture. `core/route_entrypoint.py`'s own module docstring
states the design principle directly: "one step per process" --
`python -m core.route_entrypoint` runs exactly one mission step and
exits; a fresh `Runtime()` is built per invocation. A naive
"background thread inside the daemon" scheduler has nowhere to live.

**The already-implemented A5 §6 continuous-cycle driver
(`core/continuous_cycle.py`) does NOT provide implicit periodicity for
this problem either** -- checked directly, not assumed: that module's
own docstring states explicitly it "does not engage
`infrastructure/guards.py`'s `RecoveryGuard`" because
`core.coordinator.translate_plan_to_steps()` never sets `service` on
coordinator-originated steps, so they never reach `RecoveryExecutor`
(cited there as "verified, not assumed"). Recovery-type steps only
ever flow through `/route`'s human/orchestrator-triggered,
one-shot-per-process path today. **There is no existing mechanism in
this repository, anywhere, that re-attempts a failed service's
recovery on any bounded schedule.** A "lazy trigger on the next
admission attempt" alone (reconciling only when someone happens to
call `begin_attempt()`/`may_recover()` again) therefore does NOT, by
itself, provide a genuine wall-clock-bounded recovery path -- the next
attempt could be arbitrarily far in the future, or never, if nobody
retries. This rules out Council's "lazy admission trigger" option as a
*sole* mechanism; it does not rule out using one as a *complement* to
a genuinely time-bounded mechanism (§3.2).

## 3. Chosen design — two complementary parts

### 3.1 — A new, standalone periodic sweep entry point

A new file, `core/reconciliation_sweep.py` -- **not a modification of
any existing frozen file**, following exactly the same
`python -m core.X` standalone-script pattern
`core/route_entrypoint.py` and `core/bootstrap.py preflight`/`status`
already establish (`CLAUDE.md`'s own documented `Commands` section).
Intended to be invoked periodically by an operator-configured OS-level
scheduler (systemd timer or cron, per this project's own stated Ubuntu
24.04 LTS deployment target, `HARDWARE_RUNBOOK.md`) -- this document
does not design the systemd unit itself, only the script it invokes.

```python
def main(argv=None) -> int:
    rt = Runtime()  # same construction as route_entrypoint.py
    preflight = rt.preflight()
    if not preflight["go"]:
        print(json.dumps({"preflight": preflight, "swept": False}))
        return 2  # matches route_entrypoint.py's own preflight-refused code

    services = sorted(rt.recovery.pre_authorized)  # the SAME
        # pre-authorized service list RecoveryAuthorizer already
        # enforces (core/recovery_authorization.py) -- reusing an
        # existing, operator-controlled, already-reviewed registry
        # rather than inventing a new one. A service that is not
        # pre-authorized can never have a real admission claim in the
        # first place (RecoveryAuthorizer.authorize() denies it before
        # any guard is ever consulted), so sweeping exactly this list
        # is complete by construction, not merely a convenient subset.

    cs = CampaignStateStore(claim_state_path(rt))
    reservation_store = RecoveryReservationStore(reservation_path(rt))
    now = time.time()
    results = {}
    for service in services:
        try:
            reconcile_service(
                cs, reservation_store,
                claim_state_path(rt), reservation_path(rt),
                service, now, RECONCILIATION_GRACE_SECONDS,
            )
            results[service] = "ok"
        except Exception as exc:  # noqa: BLE001 -- one service's failure
            # must not abort the pass for every other service (see §4's
            # observability/failure discussion)
            results[service] = f"error: {exc}"

    # The heartbeat updates on completion of a full PASS, regardless of
    # individual per-service outcomes above -- see §3.2 for why this is
    # deliberate, not an oversight.
    write_heartbeat(cs, now)
    print(json.dumps({"preflight": preflight, "swept": True, "results": results}))
    return 0
```

**Bound this provides**: run every `SWEEP_INTERVAL_SECONDS` (proposed:
300s / 5 minutes -- frequent enough to bound lockout duration
meaningfully for an infrastructure-recovery use case, infrequent enough
not to be a meaningful load generator against the SQLite stores;
`RECONCILIATION_GRACE_SECONDS` proposed at 90s, three times the
`timeout=30.0` SQLite busy-wait ceiling both stores already use --
matching this leg's own established "real headroom above the minimum
that avoids false positives" philosophy, per `G1-review-v4.md`'s and
`G1-review-v5.md`'s repeated finding that grace sizing must account for
that ceiling, not just Phase-2 resolution time), the worst-case time a
genuinely crashed claim's lease remains unreconciled, under normal
sweep operation, is bounded by `SWEEP_INTERVAL_SECONDS +
RECONCILIATION_GRACE_SECONDS` (~6.5 minutes at the proposed values) --
a real, finite, deployment-configurable wall-clock bound, independent
of whether any caller ever retries. This is a substantial improvement
over every prior fallback this leg's history has relied on (the 24h
`lease_seconds` natural-expiry backstop, or an unbounded "whenever
someone next tries" lazy trigger alone).

### 3.2 — A durable sweep-liveness heartbeat, enforced by `PersistentRecoveryGuard` itself, fail-closed

This is the piece that satisfies Council's integration-sequencing
condition **in code, not only in deployment discipline** -- it is not
enough that the sweep script *could* run; `PersistentRecoveryGuard`
must refuse to admit anything if it cannot prove the sweep is actually
alive.

```python
_HEARTBEAT_RESOURCE_KEY = "recovery_sweep_heartbeat"
SWEEP_STALENESS_BOUND_SECONDS = 3 * SWEEP_INTERVAL_SECONDS  # 900s -- tolerates
    # one missed tick without an immediate fail-closed cascade, still
    # bounds "sweep is truly dead" detection to 15 minutes


def write_heartbeat(cs: CampaignStateStore, now: float) -> None:
    """Called by the sweep script at the end of every completed pass,
    REGARDLESS of individual per-service reconciliation outcomes above
    -- deliberate, not an oversight. If heartbeat freshness were instead
    gated on every service succeeding, one persistently-failing service
    (a stuck SQLite lock, a misconfigured path) would make the
    heartbeat go stale forever and DENY admission for every OTHER,
    healthy service too -- an availability cascade this design
    explicitly avoids. The heartbeat proves 'the sweep process itself
    is alive and completing full passes on schedule', which is exactly
    and only what PersistentRecoveryGuard needs to know to decide
    whether it may trust that reconciliation is happening at all;
    per-service reconciliation failures are the sweep's own concern
    (§4), not the guard's."""
    row = cs.read(_HEARTBEAT_RESOURCE_KEY)
    if row is None:
        cs.create(_HEARTBEAT_RESOURCE_KEY, "active", {"last_swept_at": now})
        return
    cs.transition(_HEARTBEAT_RESOURCE_KEY, row.generation, "active", "active",
                  {"last_swept_at": now})
    # A lost CAS race here (another sweep process's own concurrent run)
    # is harmless and requires no retry -- either write proves the
    # sweep is alive at approximately `now`, which is all this exists
    # to prove; this is read-mostly liveness evidence, not an
    # exactly-once ledger.
```

`PersistentRecoveryGuard.may_recover()` (an ADDITIVE override on
already-shipped, already-reviewed code -- see §5 for why this is a
small, isolated change, not a re-opening of that leg's prior review)
would check this heartbeat before delegating to the base class's own
policy checks:

```python
def may_recover(self, dependencies_healthy: bool = True) -> Decision:
    if self._cs is not None:
        now = self.clock()
        row = self._cs.read(_HEARTBEAT_RESOURCE_KEY)
        if row is None or (now - row.payload["last_swept_at"]) > SWEEP_STALENESS_BOUND_SECONDS:
            # No evidence the reconciliation sweep has EVER run, or it
            # has gone stale -- fail closed. This is what makes it
            # STRUCTURALLY IMPOSSIBLE to wire PersistentRecoveryGuard
            # into the real CLI and have it ever admit a recovery
            # without the sweep already alive: on first deployment,
            # before the sweep has run even once, there is no
            # heartbeat row at all, and this denies unconditionally
            # until one exists.
            return Decision(
                Verdict.DENY,
                "reconciliation sweep heartbeat missing or stale; "
                "refusing admission fail-closed until reconciliation "
                "is confirmed live",
                self.breaker,
            )
    return super().may_recover(dependencies_healthy)
```

## 4. Retry, failure, observability, and restart behavior

**Retry (per-service, within one sweep pass)**: none needed beyond
what `reconcile_service()` already does internally (its own bounded
CAS transitions, already reviewed). A service whose reconciliation
attempt raises this pass is simply retried automatically next pass
(`SWEEP_INTERVAL_SECONDS` later) -- no separate retry loop invented
here.

**Failure (the sweep process itself)**: caught per-service (§3.1's
`try`/`except`), never aborting the whole pass. A total, unhandled
crash of the sweep script's own process (e.g. `rt.preflight()` itself
raising) is not specially handled here -- it surfaces as a non-zero
exit code and a missing heartbeat update, which §3.2's fail-closed
check already treats correctly (staleness grows, admission denies once
the bound is crossed). No special-case handling is invented for this;
the fail-closed heartbeat check already covers it by construction.

**Observability**: each pass prints one JSON line to stdout (matching
`route_entrypoint.py`'s own established JSON-on-stdout convention) --
`{"preflight": ..., "swept": bool, "results": {service: "ok"|"error: ..."}}`
-- intended for systemd journal capture, the same mechanism this
project's deployment target already relies on for every other
`core.X` script. This document does not design a richer observability
path (e.g. a dedicated audit-log integration); named as a real, open
question for the next review, not silently assumed sufficient.

**Restart**: inherited entirely from the OS-level scheduler (systemd
timer / cron), which already re-invokes a script on its next scheduled
tick regardless of the previous invocation's outcome -- no in-process
restart logic is designed or needed here.

## 5. Why this is a small, additive change to already-shipped code, not a re-opening of its prior review

`PersistentRecoveryGuard.may_recover()` currently has no override at
all (`infrastructure/persistent_guards.py`, as shipped, only overrides
`begin_attempt()`/`end_attempt()`). Adding a `may_recover()` override
that runs a single, read-only heartbeat check BEFORE delegating
unconditionally to `super().may_recover()` cannot change any behavior
`G1-review-implementation.md` already independently verified for
`begin_attempt()`/`end_attempt()` -- those methods are untouched by
this proposal. The only new behavior is: an admission decision that
would otherwise reach the base class's policy checks may now instead
be denied earlier, for a new, specific, disclosed reason. This is
strictly narrowing (never grants an admission the base class wouldn't
have), which matches this leg's own established "conservative
direction" acceptability bar used throughout its residual-risk
dispositions.

## 6. Claimant/reconciler and concurrent-admission races — addressed by inheritance, not re-derived

**`reconcile_service()` itself introduces no new race surface**: the
sweep script is simply another caller of the exact same function
`G1-review-v8.md` and `G1-review-implementation.md` already attacked
under real multi-caller concurrency (a live claimant racing a
reconciler was the central scenario both reviews tested, hundreds of
real-threaded trials each, zero regressions). A periodic sweep process
calling `reconcile_service()` concurrently with a real
`route_entrypoint.py`-driven `begin_attempt()`/`end_attempt()` pair is
architecturally identical to "a reconciler races a live claimant,"
which is already covered evidence, not a new scenario this document
must re-derive safety for.

**The heartbeat read/write introduces no new race surface**: the read
in `may_recover()` is a plain `CampaignStateStore.read()` (already this
store's own reviewed, single-row-read primitive); the write in
`write_heartbeat()` is a single CAS transition on one dedicated,
never-shared resource key (`recovery_sweep_heartbeat`), with a lost CAS
explicitly designed to be harmless (§3.2's own comment) rather than
requiring a retry loop. Two concurrent sweep processes (e.g. an
operator's manual invocation racing the scheduled one) can only ever
both succeed at proving liveness at approximately the same instant --
there is no scenario where a concurrent sweep write corrupts or
conflicts with a `may_recover()` reader's decision.

**Not yet independently verified**: the reasoning above, however
carefully argued, has not been adversarially attacked with real
primitives -- exactly the discipline this campaign holds itself to
before treating a safety argument as evidence rather than assertion.
Named explicitly for the next review, per §8.

## 7. What this design does not claim

**Does not resolve `RECONCILIATION_GRACE_SECONDS`'s "official" value**
-- proposes 90s with stated rationale, but this remains, as it has
since `G0-design-v3.md`, a value the next review should independently
stress-test under real contention before being treated as final, not
merely accepted because a rationale is stated here.

**Does not design the systemd timer / cron unit itself** -- that is a
deployment-configuration artifact, not code in this repository, and is
named as the operator's responsibility per this project's own
established boundary (matching `configs/services.yaml`'s own
operator-owned, JARVIS-cannot-write convention).

**Does not address the RecoveryAuthorizer/BlastRadius leg** -- out of
scope, unaffected, unrequested by `CR-005-DEC-1`.

**Does not claim the pre-authorized-service-list-derived sweep scope
(§3.1) is complete against every possible future extension** -- if a
future change ever allows a non-pre-authorized service to acquire a
real admission claim by some path this document has not traced, the
sweep would not cover it. Named as an assumption this design rests on,
not verified against every future code path, only against the current,
real `core/recovery_authorization.py`.

## 8. What this revision does not do

Does not modify `core/route_entrypoint.py`, `core/mission_runner.py`,
`core/campaign_state.py`, `infrastructure/guards.py`,
`infrastructure/persistent_guards.py`, `core/recovery_authorization.py`,
`core/persistent_recovery_authorizer.py`, or `core/bootstrap.py`. Does
not implement anything, including `core/reconciliation_sweep.py`
itself. Does not authorize implementation of anything in this
campaign, deployment of any scheduler, or modification of
`core/route_entrypoint.py`. **Requires its own independent adversarial
review -- attacking the heartbeat mechanism's races directly with real
concurrency, real crash-and-resume of the sweep script itself, the
`RECONCILIATION_GRACE_SECONDS`/`SWEEP_INTERVAL_SECONDS`/
`SWEEP_STALENESS_BOUND_SECONDS` sizing choices under real timing, and
the fail-closed-on-missing-heartbeat bootstrap behavior specifically --
before Council may authorize `core/route_entrypoint.py` modification,
per `CR-005-DEC-1`'s explicit conditions.**
