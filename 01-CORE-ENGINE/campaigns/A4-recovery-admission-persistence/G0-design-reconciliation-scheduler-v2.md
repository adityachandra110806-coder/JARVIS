# A4 Recovery-Admission Persistence — G0 Design, Reconciliation Scheduler, v2

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**

Closes `G1-review-reconciliation-scheduler.md`'s FAIL finding against
`G0-design-reconciliation-scheduler.md`. That document's underlying
mechanics (heartbeat CAS, `reconcile_service()` reuse, the sweep loop
structure) are preserved verbatim -- this revision changes only (1)
*where* the heartbeat check is enforced and (2) *how* the sweep
discovers which services to reconcile, plus incorporates the review's
three secondary findings. `G0-design-reconciliation-scheduler.md` is
preserved unmodified as the historical record. Authority and scope
unchanged from that document: Council `CR-005-DEC-1`, design and
review only, no `core/route_entrypoint.py` modification authorized.

## 1. What `G1-review-reconciliation-scheduler.md` found, restated precisely

**Finding (a)**: the v1 heartbeat check lived in
`PersistentRecoveryGuard.may_recover()`. Traced against the real
`core/mission_runner.py:994-1023, 1189-1204`: `may_recover()`'s `DENY`
verdict only contributes a reason string to the approval prompt --
nothing re-checks it before `begin_attempt()` runs. A human approver
can approve past a stale-heartbeat denial. The "structurally
impossible" claim was false whenever an approver is configured, the
normal `/route` operating mode.

**Finding (b)**: the v1 sweep's service list came from
`RecoveryAuthorizer.pre_authorized`. A Tier-3, non-pre-authorized
service that a human approves once still acquires a real, durable
claim -- entirely outside that list. The sweep would silently never
reconcile it.

## 2. Fix (a) — the heartbeat check moves into `begin_attempt()`, enforced by raising, not by an advisory `Decision`

Every other admission invariant `PersistentRecoveryGuard` already
enforces (`_locked`, the reservation-store collision, a reconciled-away
claim) is enforced this same way: `begin_attempt()` raises, and
`core/mission_runner.py`'s existing `except RecoveryInFlight:` handler
(line 1199, unmodified) converts that into a clean `BLOCKED` refusal
*before* GATE 7's admission/ledger claim -- unconditionally, regardless
of whether a human approved the step, because `begin_attempt()` runs
after the approval flow completes, not instead of it. Placing the
heartbeat check here, in the same place and enforced the same way as
every other admission invariant, closes finding (a) by construction
rather than by inventing a new enforcement path.

```python
class ReconciliationSweepStale(RecoveryInFlight):
    """Raised by begin_attempt() when the reconciliation sweep's
    heartbeat is missing or stale. Subclasses RecoveryInFlight
    deliberately -- to core/mission_runner.py's existing exception
    handling at the begin_attempt() call site, this is exactly the
    same class of admission refusal RecoveryInFlight already is; no
    new catch clause is required there, and critically, this refusal
    is enforced AFTER the approval flow, not folded into it -- a human
    approving a step cannot bypass this check, because approval and
    this check are two independent, sequential gates, not one merged
    decision."""


def begin_attempt(self) -> None:
    if self._cs is not None:
        now = self.clock()
        row = self._cs.read(_HEARTBEAT_RESOURCE_KEY)
        if row is None or (now - row.payload["last_swept_at"]) > SWEEP_STALENESS_BOUND_SECONDS:
            raise ReconciliationSweepStale(
                f"recovery admission for {self.service} refused: "
                f"reconciliation sweep heartbeat missing or stale "
                f"(no evidence reconciliation is running)"
            )
    if self._cs is None:
        super().begin_attempt()
        return
    ... # unchanged from infrastructure/persistent_guards.py as shipped
```

**`may_recover()` is unchanged from v1** -- it may still surface a
heartbeat-stale condition as an advisory reason in the approval prompt
(useful context for a human deciding whether to approve), but the
actual admission refusal now happens unconditionally in
`begin_attempt()`, which the approval flow cannot route around. This
is deliberately belt-and-suspenders: an informative signal at approval
time, a hard, unbypassable gate at the one place every recovery attempt
-- approved or auto-approved -- must pass through.

**Why this doesn't reopen `G1-review-implementation.md`'s prior
verdict**: `begin_attempt()`'s existing Phase 0/1/2 sequence
(unchanged, verbatim) is untouched by this addition -- the new check
is a single, self-contained guard clause at the very top of the
method, before Phase 0 ever runs, raising before any of the
already-reviewed per-claim-identity machinery is touched. This is
additive in the same sense `G1-review-route-entrypoint-propagation.md`
confirmed the propagation design's changes were additive: a new,
narrow, early-exit condition, not a modification of the reviewed logic
it precedes.

## 3. Fix (b) — the sweep discovers services from real claim rows, not from a pre-authorization list

```python
def _scan_all_pending_claim_services(campaign_state_db_path: str) -> Set[str]:
    """Complete by construction: every real claim, however the caller
    was admitted (pre-authorized Tier-2, or a one-time Tier-3 human
    approval), gets its own durable row under the recovery_claim:
    prefix (infrastructure/persistent_guards.py, unmodified). Scanning
    that prefix directly -- rather than any registry of WHICH services
    are allowed to have claims -- cannot miss a service that has a
    real, non-terminal claim, regardless of how it was admitted."""
    conn = sqlite3.connect(campaign_state_db_path, isolation_level=None, timeout=30.0)
    try:
        rows = conn.execute(
            "SELECT state_payload FROM resource_state "
            "WHERE resource_key LIKE 'recovery\\_claim:%' ESCAPE '\\' AND state != 'terminal'"
        ).fetchall()
    finally:
        conn.close()
    services = set()
    for (payload_raw,) in rows:
        if payload_raw:
            services.add(json.loads(payload_raw)["service"])
    return services
```

The sweep's main loop (§3.1 of the v1 document, otherwise unchanged)
now iterates `sorted(_scan_all_pending_claim_services(claim_state_path(rt)))`
instead of `sorted(rt.recovery.pre_authorized)`. `RecoveryAuthorizer.pre_authorized`
is no longer consulted by the sweep at all -- it was never the right
source of truth; the claim store itself is.

**A terminal-only service needs no reconciliation this pass** -- the
`state != 'terminal'` filter above means the scan only surfaces
services with at least one `pending`/`admitted` (i.e., potentially
stale) claim, matching `reconcile_service()`'s own existing per-row
`if row.state == "terminal": continue` logic exactly; no behavior
changes in `reconcile_service()` itself, called unchanged for each
service the scan surfaces.

## 4. Fix for the cold-start SQLite finding

The heartbeat write's `CampaignStateStore` construction is wrapped in
the same bounded-retry pattern `core/idempotency.py`'s
`IdempotencyLedger._open_with_retry()` already established in this
exact codebase for this exact problem (`_COLD_OPEN_MAX_ATTEMPTS = 6`,
exponential backoff with jitter) -- not reinvented, reused by pattern:

```python
def _open_campaign_state_with_retry(db_path: str, max_attempts: int = 6) -> CampaignStateStore:
    last_exc = None
    for attempt in range(max_attempts):
        try:
            return CampaignStateStore(db_path)
        except sqlite3.OperationalError as exc:
            last_exc = exc
            time.sleep(0.05 * (2 ** attempt) + random.uniform(0, 0.02))
    raise last_exc
```

Used both by the sweep script's own `CampaignStateStore` construction
and by `write_heartbeat()`'s -- both are exactly the kind of
concurrent first-time-schema-creation scenario `G1-review-implementation.md`
(RecoveryGuard leg) and `G1-review-implementation.md` (RecoveryAuthorizer
leg) both independently rediscovered this session; this revision names
it up front rather than leaving it for a third rediscovery.

## 5. Named, disclosed, not fully resolved: the timing-bound degraded case

`G1-review-reconciliation-scheduler.md` found that a sequential
per-service sweep loop, under contention on enough services
simultaneously, could push cumulative pass duration toward the sweep
interval itself, starving the next scheduled tick and pushing real
staleness past the claimed ~6.5-minute bound. This revision does not
solve this by adding concurrency to the sweep loop (parallel
reconciliation would introduce its own new race surface between
sweep workers, requiring its own review) -- it is named, honestly
bounded, and left for the next review's judgment: **even in this
degraded case, the mechanism remains fail-closed, never fail-open** --
a slower sweep only ever widens the lockout window, it does not risk
wrongly admitting a recovery. This is the same conservative-direction
reasoning this campaign has repeatedly accepted for other bounded
residuals (e.g. `G-CAS-CAPACITY`, `CR-001-DEC-1`). Named as a real,
disclosed limitation of the sequential design, not silently assumed
away.

## 6. Improvement, not full resolution, for the observability finding

The sweep's per-service result tracking (§3.1 of the v1 document,
`results[service] = "ok" | f"error: {exc}"`) is extended with a
lightweight persistent counter, keyed alongside the claim scan itself:
a service whose reconciliation attempt fails on `N` **consecutive**
sweep passes (proposed `N=3`, i.e. ~15 minutes of persistent failure at
the proposed 300s interval) is marked `"persistent_failure": true` in
that pass's JSON output, distinguishing "one transient hiccup" from "
this service's reconciliation has been silently broken for a
meaningful span of wall-clock time" in the same stdout/journal
mechanism already established, without designing a new alerting
integration. This is a real, if modest, strengthening -- not a claim
that the observability question is now fully solved; a dedicated
alerting path remains a named, legitimate open item for whoever
operationalizes this mechanism.

## 7. What this revision does not do

Does not modify `core/route_entrypoint.py`, `core/mission_runner.py`,
`core/campaign_state.py`, `infrastructure/guards.py`,
`core/recovery_authorization.py`, `core/persistent_recovery_authorizer.py`,
`core/bootstrap.py`, or `core/continuous_cycle.py`. Does propose a
change to `infrastructure/persistent_guards.py`
(`begin_attempt()`'s new guard clause, §2, plus the new
`ReconciliationSweepStale` exception class) -- that file is
already-shipped, already-reviewed production code, not one of the
five originally-frozen files, but this document does not implement the
change itself; it is a proposal requiring its own independent review,
exactly like every other change to that module has received.
**Requires its own independent adversarial review -- re-attacking both
root-cause findings directly (a human-approval-bypass attempt against
the new hard gate; a Tier-3-approved, non-pre-authorized service's
claim actually getting swept), plus re-confirming everything
`G1-review-reconciliation-scheduler.md` already found sound (the
heartbeat race, the N-concurrent-reconciler scenario, the cold-start
fix under real load) -- before Council may reconsider authorizing
`core/route_entrypoint.py` modification, per `CR-005-DEC-1`'s explicit
conditions.**
