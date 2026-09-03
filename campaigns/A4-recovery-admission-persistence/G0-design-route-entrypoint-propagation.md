# A4 Recovery-Admission Persistence — G0 Design, route_entrypoint.py Propagation

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**

**Authority for this document**: Council Decision Record
`JARVIS-A5-CAMPAIGN-CR-004-DEC-1`, which authorized "develop and
independently review a design for structured `ClaimReconciled`
propagation through the real CLI path," while explicitly withholding
authorization to modify `core/route_entrypoint.py` itself pending a
future, separate Council decision. This document is design and review
only, addressing gap `G-ROUTEENTRYPOINT-PROPAGATION-1` (open,
Council-required, per `CR-003-DEC-1`/`CR-004-DEC-1`).

Scope, stated precisely: this document addresses only the RecoveryGuard
leg's `ClaimReconciled` propagation gap. It does not address, and is
not authorized to address, wiring the RecoveryAuthorizer/BlastRadius
leg's `PersistentRecoveryAuthorizer` into the real CLI entrypoint --
that is a separate, unrequested piece of scope and is named as an open
item in §5, not designed here.

## 1. What exists today, traced against the real, unmodified source

**The `guard_provider` injection seam already exists on `MissionRunner`
-- no frozen file needs a new parameter added.** `core/mission_runner.py`
`MissionRunner.__init__` (lines 604-629) already accepts an optional
`guard_provider: Optional[Callable[[str], RecoveryGuard]] = None`,
documented in the class docstring: `guard_provider(service) ->
RecoveryGuard`. `_guard_for()` (lines 1416-1426) already calls it when
present, falling back to a bare `RecoveryGuard(service=service)`
otherwise, and already calls `guard.use_reservation_store(...)` on
whatever the provider returns -- unconditionally, regardless of the
guard's concrete type. Because `PersistentRecoveryGuard` subclasses
`RecoveryGuard` and does not override `use_reservation_store()`, this
already works correctly for a `PersistentRecoveryGuard` instance with
zero change to `core/mission_runner.py`.

**`core/route_entrypoint.py`'s `run_one_step()` simply never passes
`guard_provider` when constructing `MissionRunner`** (lines 318-323):

```python
runner = MissionRunner(
    rt, mission_id, dispatcher,
    ledger=ledger, approver=approver,
    health_check=build_health_check(recovery_config),
    actor="route",
)
```

This is the entire reason `PersistentRecoveryGuard` cannot reach the
real CLI today -- not a missing capability anywhere else, just an
absent keyword argument at this one call site.

**`main()`'s exception handling** (lines 344-365) catches exactly two
exception types beyond `json.JSONDecodeError`:

```python
try:
    result = run_one_step(payload)
except SystemHalted as exc:
    print(json.dumps({"error": f"SystemHalted: {exc}", "halted": True}))
    return 4
except InvalidId as exc:
    print(json.dumps({"error": f"invalid mission_id: {exc}"}))
    return 5

print(json.dumps(result, default=str))
return 0 if result.get("dispatched", False) else 2
```

`ClaimReconciled` is neither. Traced against the real,
unmodified `core/mission_runner.py`: `end_attempt()` is called from
`_close_recovery()` (lines 1402-1414), itself called from `run_step()`'s
own post-dispatch `finally` block (line 1332, inside the block
documented at lines 1310-1334 as existing specifically so recovery
accounting "cannot be skipped ... by a BaseException unwinding the
stack"). If `_close_recovery()` raises, that exception propagates out
of this `finally`, is caught by `run_step()`'s own outer handler
(`except Exception as exc: if state["dispatched"]: raise`, lines
823-828) -- and since `state["dispatched"]` is set unconditionally
right after dispatch (line 1301), it unconditionally re-raises. This is
`core/mission_runner.py`'s own documented, deliberate discipline
("never claim a step didn't run when it may have," lines 774-781) --
not a defect in that module. The exception reaches `route_entrypoint
.py`'s `main()` uncaught, which means: an unhandled Python traceback,
an implementation-defined non-zero exit code (not one of this script's
own documented codes 0/2/3/4/5), and **no JSON printed to stdout at
all** -- breaking the module's own documented "Output" contract
("Always printed once the process has a `preflight` report").

Independently confirmed by two separate reviews
(`G1-review-v8.md` §3, `G1-review-implementation.md` for the
RecoveryGuard leg -- via direct source reading, not asserted from this
document alone).

## 2. What downstream state looks like when this happens -- already confirmed safe

`G1-review-v8.md` §3 (implementation review) traced the real
consequences with a forced CAS-loss at the exact `_close_recovery()`
call site, using a real `core.bootstrap.Runtime` and real
`MissionRunner`: dispatch genuinely happens (this is unavoidable and
correct -- the exception fires only after real work may have occurred),
`self.rt.recovery.record_recovery(service)` still runs (guaranteed by
`_close_recovery()`'s own `try`/`finally`, unaffected by anything this
document proposes), `IdempotencyLedger` shows the step `COMPLETED` (no
double-dispatch risk on any later resume), and `AuditLog.reconstruct()`
correctly resolves to `UNKNOWN` ("intent recorded, no outcome: the
action MAY have executed") -- never a false `DENIED`/`FAILED` claim.
**This document's job is only to make sure the CALLING PROCESS reports
this honestly, in its own documented JSON contract, instead of dying
with an unhandled traceback and printing nothing** -- the safety-
relevant downstream state is already correct and is not what this gap
is about.

## 3. Proposed fix -- two independent, additive changes to `route_entrypoint.py`

### 3.1 — Pass a `guard_provider` that constructs `PersistentRecoveryGuard`

```python
import os
from infrastructure.persistent_guards import ClaimReconciled, PersistentRecoveryGuard

RECOVERY_CLAIM_STATE_FILENAME = "jarvis_recovery_claims.db"

def build_guard_provider(rt: Any) -> Callable[[str], "RecoveryGuard"]:
    """The only place a PersistentRecoveryGuard is constructed for
    /route. campaign_state_db_path lives in rt.data alongside every
    other JARVIS_DATA-rooted store (RECOVERY_GUARD_FILENAME's own
    reservation db included) -- a new, distinct file from the
    reservation-lease db, matching PersistentRecoveryGuard's own
    two-store design (a claim-identity store and a lease store are
    different concerns, per campaigns/A4-recovery-admission-
    persistence/G0-design-v7.md §2)."""
    claim_state_path = os.path.join(rt.data, RECOVERY_CLAIM_STATE_FILENAME)

    def _provider(service: str) -> PersistentRecoveryGuard:
        return PersistentRecoveryGuard(
            service=service,
            campaign_state_db_path=claim_state_path,
        )
    return _provider
```

...passed into `run_one_step()`'s existing `MissionRunner(...)` call:

```python
runner = MissionRunner(
    rt, mission_id, dispatcher,
    ledger=ledger, approver=approver,
    health_check=build_health_check(recovery_config),
    guard_provider=build_guard_provider(rt),   # new
    actor="route",
)
```

No change to `_guard_for()`'s existing `guard.use_reservation_store(...)`
call is needed -- it already runs unconditionally on whatever the
provider returns, and `PersistentRecoveryGuard` inherits that method
unmodified from `RecoveryGuard`.

### 3.2 — Give `ClaimReconciled` its own handler in `main()`, matching the existing pattern exactly

```python
from infrastructure.persistent_guards import ClaimReconciled

...

try:
    result = run_one_step(payload)
except SystemHalted as exc:
    print(json.dumps({"error": f"SystemHalted: {exc}", "halted": True}))
    return 4
except InvalidId as exc:
    print(json.dumps({"error": f"invalid mission_id: {exc}"}))
    return 5
except ClaimReconciled as exc:
    # The real recovery action may have already dispatched (see §2 --
    # already independently confirmed safe: the ledger, audit log, and
    # blast-radius accounting all resolve honestly regardless). This
    # handler's only job is to report that honestly in this script's
    # own documented JSON contract instead of an unhandled traceback
    # and no output at all.
    print(json.dumps({
        "error": f"recovery admission reconciled during dispatch: {exc}",
        "reconciled": True,
    }))
    return 6

print(json.dumps(result, default=str))
return 0 if result.get("dispatched", False) else 2
```

**Exit code 6** -- new, distinct from every existing code (0/2/3/4/5),
matching this campaign's own established practice of giving each
distinct failure mode its own legible signal rather than merging it
into an existing one (e.g. `RecoveryInFlight`'s own already-specific
audit reasons, `G0-design-v5.md`'s Phase 0 collision diagnostics). The
module docstring's "Exit codes" section would need one new line
documenting it.

**Why a dedicated `reconciled: true` key, not reusing `halted`**: this
is not a kill-switch halt -- the daemon is not stopped, autonomy is
unaffected, and per §2 the real recovery action likely already ran.
Conflating it with `SystemHalted`'s `halted: true` would misdescribe
what happened to whatever orchestration layer reads this JSON.

## 4. What this design does not claim

**This is additive-only against `route_entrypoint.py`'s existing
behavior for every OTHER path.** No existing branch, exit code,
JSON key, or exception handler changes. A step that never touches a
recovery guard (`service` absent) is byte-for-byte unaffected -- the
new `except ClaimReconciled` clause can only ever fire for a
`PersistentRecoveryGuard`-backed recovery step, and
`ClaimReconciled` is never raised by anything else in this codebase.

**This does not claim `MissionRunner`/`core/campaign_state.py` need
any change** -- confirmed in §1, the seam already exists.

**This does not resolve `G-ENDATTEMPT-BOOKKEEPING-LEAK-1`** (unrelated,
already ACCEPTED_RESIDUAL_RISK per `CR-003-DEC-1`, unaffected by this
document).

**This has not been adversarially tested against the real, unmodified
`route_entrypoint.py`.** Per this campaign's own now-many-times-
repeated discipline, this document extends itself no more trust than
that requires: the next review must build this exact change (still
without committing it to a frozen file -- a private copy or an
equivalent test harness, matching how `G1-review-v8.md` §3 already
traced the pre-existing behavior without modifying the real file) and
confirm, under real conditions:

1. The full existing test suite for `route_entrypoint.py`
   (`tests/test_route_entrypoint.py`) still passes unchanged --
   confirming this really is additive-only.
2. A real forced `ClaimReconciled` at the `_close_recovery()` call site
   (matching `G1-review-implementation.md`'s own methodology) produces
   exit code 6 and the documented JSON shape, with real stdout/stderr
   captured, not just a Python-level exception assertion.
3. A `PersistentRecoveryGuard` constructed via the new `guard_provider`
   genuinely persists and reconciles claims through a real
   `route_entrypoint.py`-shaped call, across a real crash-and-resume
   simulation (a second `run_one_step()` call against the same
   `rt.data`, matching the module's own "fresh `Runtime()` per step"
   architecture).
4. Every other existing exit code (0/2/3/4/5) and JSON shape is
   unchanged for every scenario that does not involve `ClaimReconciled`.
5. `RECOVERY_CLAIM_STATE_FILENAME`'s exact value and directory
   placement do not collide with any other `CampaignStateStore` user's
   `resource_key` namespace or db file in this repository (traced, not
   assumed) -- `core/campaign_registration.py` and `core/coordinator.py`
   are the other known callers.

## 5. What this document explicitly leaves open

- **Actual modification of `core/route_entrypoint.py`** -- requires its
  own, separate Council decision per `CR-003-DEC-1`/`CR-004-DEC-1`'s
  explicit conditions, after this design receives its own independent
  review.
- **Wiring `PersistentRecoveryAuthorizer` (the sibling leg) into the
  real CLI entrypoint** -- out of scope for this document, not
  requested by `CR-004-DEC-1`'s authorization, named here only so it is
  not silently forgotten.
- **`RECOVERY_CLAIM_STATE_FILENAME`'s exact value** -- proposed here
  (`"jarvis_recovery_claims.db"`) but not yet cross-checked against
  every other `CampaignStateStore` consumer's own resource-key/file
  conventions (§4, item 5).
- Whether exit code `6` is the right specific value, or whether a
  different scheme (e.g. reusing `2`'s "not dispatched" semantics with
  a distinguishing key) better serves whatever orchestration layer
  (`/route` `SKILL.md`) actually consumes this script's exit code --
  named as a real design choice, not asserted as obviously correct.

## 6. What this revision does not do

Does not modify `core/route_entrypoint.py`, `core/mission_runner.py`,
`core/campaign_state.py`, `core/bootstrap.py`,
`infrastructure/guards.py`, or `infrastructure/persistent_guards.py`.
Does not implement anything. Does not authorize implementation of
anything in this campaign. **Requires its own independent adversarial
review -- against a real, working prototype of this exact change, not
only this document's own reasoning -- before Council may authorize
actual modification of `core/route_entrypoint.py`, per
`CR-004-DEC-1`'s own conditions.**
