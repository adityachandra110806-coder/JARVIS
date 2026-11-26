# A4 Recovery-Admission Persistence — G0 Design

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
Produced under Council's Decision D commission (approved 2026-09-01, per
`HANDOVER.md` §36.3 — see that entry for the full governance chain). This
gap is named in `A5_CONTRACT.md` §23 as *"an explicit, named, blocking
dependency for A5's unattended continuous-operation claim... not generic
future work."* Independent (G1-equivalent) adversarial review is required
before any implementation, matching `campaigns/A5-campaign-identity/`'s and
`campaigns/A5-pipeline-wiring/`'s own precedent.

## 0. Correction to the contract's framing: this is two distinct sub-problems

`A5_CONTRACT.md` §23 discusses "recovery-admission cumulative state" as one
named dependency. Direct inspection of the actual code shows it is really
two separate classes, owned by two different classes, with two different
implementation costs. This distinction did not exist in the contract's own
text and is this design's first contribution.

### 0.1 `RecoveryGuard` cumulative counters — mostly wiring, not new capability

`infrastructure/guards.py`'s `RecoveryGuard` (a per-service circuit-
breaker/debounce dataclass — `consecutive_unhealthy`,
`consecutive_failed_recoveries`, `breaker`, `breaker_opened_at`) **already
has working, tested serialization**: `to_dict()` (`infrastructure/guards.py:328`)
and `from_dict()` (`:341`). `core/mission_runner.py` **already has a
ready-made extension point** for supplying a persisted guard instead of a
fresh one: `MissionRunner.__init__` accepts
`guard_provider: Optional[Callable[[str], RecoveryGuard]] = None`
(`core/mission_runner.py:613`), consulted in `_guard_for()`
(`core/mission_runner.py:1416-1426`), which falls through to a brand-new
`RecoveryGuard(service=service)` only when no provider is supplied.

Verified directly: `core/route_entrypoint.py:318-323` constructs
`MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver,
health_check=..., actor="route")` — **no `guard_provider` argument is
passed.** This is the entire mechanism of the gap for this half of the
problem: a fully-built, already-tested capability, with an already-built
injection point, that production code simply never uses.

### 0.2 `RecoveryAuthorizer`/`BlastRadius` rolling window — genuinely missing capability

`core/recovery_authorization.py`'s `RecoveryAuthorizer`/`BlastRadius`
(verified: `grep` for `to_dict`/`from_dict` in that file returns nothing)
has **no serialization capability at all** — not unwired, actually absent.
`core/bootstrap.py:55-63` constructs `RecoveryAuthorizer` with only
`pre_authorized` and `radius` — no `db_path`, unlike `KillSwitch` (`:45-48`),
`AutonomyDial` (`:49`), and `AuditLog` (`:54`), which are constructed in the
exact same `Runtime.__init__` and all take one. This confirms §23's claim
precisely, but the fix here is not "wire an existing method" — it requires
designing new serialization for a class in a frozen file
(`core/recovery_authorization.py`), a materially different and larger task
than §0.1.

**This document treats these as two independently sequenceable sub-tracks.**
§0.1 is specified in detail below. §0.2 is scoped but deliberately left
less resolved, per §5.

## 1. §0.1 — RecoveryGuard persistence: design

### 1.1 Persistence mechanism: reuse, not reinvent

Per this repository's own established discipline (`core/eligibility_streak.py`
reusing `CampaignStateStore`; `core/campaign_registration.py` reusing the
same primitive) — **do not design a new storage primitive.** Use
`core.campaign_state.CampaignStateStore` (already reviewed, zero defects
across four independent review rounds per
`campaigns/A5-campaign-identity/FINAL-REPORT.md`), keyed by
`f"recovery-guard-state:{service}"`, storing exactly the dict
`RecoveryGuard.to_dict()` already produces as the row payload.

### 1.2 New module, not a modification to any existing file

A new, narrow consumer module — matching `core/eligibility_streak.py`'s own
pattern precisely — e.g. `core/recovery_guard_persistence.py`, exposing:

- `load_guard(cs: CampaignStateStore, service: str, policy: RecoveryPolicy) -> RecoveryGuard`
  — reads the `CampaignStateStore` row for the service; if present, calls
  `RecoveryGuard.from_dict()` (existing, unmodified); if absent, returns a
  fresh `RecoveryGuard(service=service, policy=policy)` (existing, unmodified
  default-construction path — identical to today's fallback behavior, so a
  first-ever invocation for a service behaves exactly as today).
- `save_guard(cs: CampaignStateStore, guard: RecoveryGuard) -> None` — writes
  `guard.to_dict()` (existing, unmodified) back via `CampaignStateStore`'s
  existing `create()`/`transition()` CAS API.

This module modifies neither `infrastructure/guards.py` nor
`core/campaign_state.py`. It composes their existing, unmodified public
interfaces exactly as `core/eligibility_streak.py` already does.

### 1.3 Wiring points (frozen-file touches — scoped, not designed further here)

Two frozen files would need to be touched to actually wire this in — this
document names exactly what, but does not write the change, and flags both
as requiring their own separate Council authorization before any G2 work
touches them, per this session's established frozen-file discipline:

- `core/route_entrypoint.py:318-323` — the `MissionRunner(...)` call would
  need one new keyword argument: `guard_provider=lambda service:
  load_guard(cs, service, policy)`, plus a save call (see §1.4) after
  `runner.run_step()` returns. This is an *addition* to an existing call
  site, not a rewrite of its logic.
- `core/bootstrap.py` — would need to construct the `CampaignStateStore`
  instance `route_entrypoint.py`'s wiring depends on, following the exact
  same pattern `self.audit = AuditLog(db_path=audit_db)` already
  establishes at `core/bootstrap.py:54` — one new attribute, one new
  environment-variable-sourced path, no change to any existing line.

### 1.4 The save point — not currently answered by any existing extension point

Unlike loading (`guard_provider`), **nothing in `MissionRunner` currently
calls back out after a step completes with a "please persist this" hook.**
`_close_recovery()` (`core/mission_runner.py:1402-1414`) calls
`guard.end_attempt(recovered)` and `self.rt.recovery.record_recovery(service)`
but nothing serializes the guard afterward. Since
`core/route_entrypoint.py` is a genuinely one-shot, one-step-per-process
entry point (confirmed: it constructs `runner`, calls `run_step()` once,
returns), the natural save point is in `route_entrypoint.py` itself, after
`runner.run_step()` returns, saving whichever guard (if any) was used for
the step's service. This requires `route_entrypoint.py` to be able to reach
the specific `RecoveryGuard` instance `_guard_for()` constructed internally
to `MissionRunner` — which it currently cannot, since `_guards` is a
private, unexposed dict (`core/mission_runner.py`, `self._guards`).

**This is this design's one genuinely open implementation question**: either
(a) `MissionRunner` needs a new, minimal read-only accessor exposing the
guard used by the just-completed step (a small new public method, not a
change to any existing method's behavior), or (b) the save-side wiring
lives inside the `guard_provider` closure itself, which could wrap the
returned guard in a proxy that saves on every `observe()`/`end_attempt()`
call rather than requiring a separate post-step save step. Both are
legitimate; neither is chosen here — flagged for G1.

## 2. What this design explicitly does not do

- Does not modify `infrastructure/guards.py`, `core/mission_runner.py`,
  `core/route_entrypoint.py`, `core/bootstrap.py`, or
  `core/recovery_authorization.py`. All verified unchanged.
- Does not resolve §0.2 (`RecoveryAuthorizer`/`BlastRadius` persistence) —
  see §5.
- Does not claim this closes `A5_CONTRACT.md` §23 in full — only the
  `RecoveryGuard` half, per §0's own distinction.
- Does not authorize touching any frozen file. §1.3's two named touch
  points require their own separate Council authorization, following this
  session's established practice (matching how `core/a5_gate.py`'s own
  docstring correction under Decision 1 required explicit, narrow, one-time
  authorization).

## 3. Failure-mode check

- **First-ever invocation for a service** (no persisted row exists):
  `load_guard()` returns the identical fresh `RecoveryGuard` construction
  the current code already produces — behavior-preserving by construction,
  not merely by intent.
- **Persisted row corrupted or unparseable**: `CampaignStateStore.read()`
  already raises `UnrecoverableCampaignState` rather than silently
  defaulting (`core/campaign_state.py`, verified this session in an earlier
  turn) — `load_guard()` inherits this fail-closed behavior for free by
  calling the existing, unmodified `read()` path; no new error handling is
  designed or needed here.
- **Concurrent processes recovering the same service simultaneously**:
  `RecoveryGuard.use_reservation_store()` (`infrastructure/guards.py:195-200`)
  already provides a separate, existing mutual-exclusion mechanism via
  `RecoveryReservationStore` for this — this design's persistence layer is
  orthogonal to that lease and does not change or duplicate it. A CAS write
  race on the `CampaignStateStore` row itself is handled by that primitive's
  own existing, reviewed guarantees (§1's reuse, not reinvention).

## 4. Rejected alternatives

- **Adding persistence methods directly inside `infrastructure/guards.py`
  or `core/mission_runner.py`** rather than a separate consumer module.
  Rejected: `RecoveryGuard` already has everything a persistence layer
  needs (`to_dict()`/`from_dict()`); adding more to that class would
  duplicate capability it already exposes. `core/mission_runner.py` is
  frozen and already has the needed extension point (`guard_provider`);
  changing its internals is unnecessary given that point already exists.
- **A new bespoke SQLite schema for guard state.** Rejected per this
  repository's consistent "reuse `CampaignStateStore`" precedent —
  inventing a new schema would need its own independent review from
  scratch, when a zero-defect, already-reviewed primitive already fits.

## 5. §0.2 — RecoveryAuthorizer/BlastRadius: scoped, not designed

Left deliberately less resolved than §1, because it requires a materially
different kind of decision: `BlastRadius`'s rolling window is in-memory
state with no existing serialization to reuse (unlike `RecoveryGuard`).
Designing this would mean either adding new `to_dict()`/`from_dict()`-style
methods to a class inside a frozen file (`core/recovery_authorization.py`)
— a first for this specific file — or wrapping `RecoveryAuthorizer` from
outside without modifying it, which may or may not be structurally
possible depending on which of its internals actually need to survive
restart (not yet inventoried here). **Recommendation: treat this as a
separate, second G0 design exercise, not bundled into this document**,
since it is not a wiring problem like §0.1 and deserves its own focused
adversarial review rather than being rushed alongside the more
mechanical RecoveryGuard leg.

## 6. Unresolved questions carried forward

1. §1.4 — the save-point mechanism (accessor method vs. proxy wrapper).
2. §5 — RecoveryAuthorizer/BlastRadius persistence is out of scope for this
   document entirely; recommended as a distinct future G0.
3. Whether `route_entrypoint.py`'s `CampaignStateStore` instance should be
   constructed once per process (matching its one-shot lifecycle) or is
   there a reason to share a longer-lived instance — not resolved here,
   though the one-shot pattern this codebase already uses throughout
   (`route_entrypoint.py`'s entire design) suggests per-process construction
   is the natural default, flagged for G1 confirmation rather than assumed.
