# A4 Recovery-Admission Persistence — G0 Design, v2

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
A narrow revision closing `G1-review.md`'s four named gaps against
`G0-design.md` — not a rewrite. Everything in `G0-design.md` not addressed
below is unchanged and remains in force, including §0.2's scoping of
`RecoveryAuthorizer`/`BlastRadius` as a separate future exercise.
`G0-design.md` is preserved unmodified as the historical record, matching
`campaigns/A5-pipeline-wiring/G0-design-v2.md`'s and
`campaigns/A5-campaign-identity/`'s own precedent for how a design responds
to review findings.

## 1. Gaps 1 + 2 closed — replace whole-object `save_guard()` with per-mutation, generation-safe operations

`G0-design.md` §1.2's `load_guard()`/`save_guard()` shape is withdrawn as
written. `G1-review.md` demonstrated, with real threaded races against a
real scratch implementation, that a whole-object `save_guard(cs, guard)`
call has nowhere to carry the generation observed at load, and that the
"obvious" reading of that spec silently loses updates — including a
safety-relevant HEALTHY reset overwritten by a stale concurrent writer's
snapshot.

**Revised design, adopting `G1-review.md`'s own recommended third option:**
the persistence-consumer module (§1.2 below, superseding `G0-design.md`
§1.2's function-pair shape) does not expose whole-object save/load as its
primary interface. It exposes a small subclass,
`PersistentRecoveryGuard(RecoveryGuard)`, defined entirely within the new
module — `infrastructure/guards.py` remains unmodified. This subclass
overrides exactly two methods:

- `observe(self, outcome)`: calls the real, unmodified
  `RecoveryGuard.observe()` logic via `super().observe(outcome)` against a
  **freshly-read** copy of the persisted state (not the possibly-stale
  in-memory `self`), then persists the result via `CampaignStateStore.transition()`
  with the generation from that fresh read; on a CAS conflict, re-reads
  the now-current persisted state, re-derives it into a fresh guard, and
  **re-applies `observe(outcome)` from scratch** against that newly-read
  state — never retries by re-submitting the original stale snapshot.
  Bounded retry count; on exhaustion, raises rather than silently
  giving up (fail-closed, matching `G1-review.md`'s "correct" variant).
- `end_attempt(self, recovered)`: identical pattern, wrapping
  `RecoveryGuard.end_attempt()`.

`RecoveryGuard`'s actual policy logic (`observe()`'s and `end_attempt()`'s
own bodies) is reused completely unmodified via `super()` — this design
still does not duplicate or reimplement any existing reviewed logic, only
wraps its call sites with persistence.

This closes Gap 1 (conflict behavior is now explicit and fail-closed, not
an unspecified "obvious" default) and Gap 2 (the exposed race window
shrinks from an entire step's duration — `cooldown_seconds`/lease-scale —
to a single read-apply-write cycle, since persistence now happens at each
semantic mutation rather than once, long after, from a possibly-stale
in-memory object).

### 1.2 Module shape (supersedes `G0-design.md` §1.2)

The new module (e.g. `core/recovery_guard_persistence.py`, unchanged
location proposal from `G0-design.md` §1.2) exposes:

- `PersistentRecoveryGuard` — the subclass described above.
- `build_guard_provider(cs: CampaignStateStore) -> Callable[[str], RecoveryGuard]`
  — returns a closure matching `MissionRunner`'s existing, unmodified
  `guard_provider` type contract (`Callable[[str], RecoveryGuard]`,
  `core/mission_runner.py:613`). For a given `service`, the closure reads
  the current `CampaignStateStore` row (if any), constructs a
  `PersistentRecoveryGuard` via `RecoveryGuard.from_dict()`'s existing,
  unmodified logic if a row exists, or a fresh default construction
  otherwise (both read-only operations — no race, per `G1-review.md`'s
  own confirmation that reads alone are safe), and returns it.

`MissionRunner` continues calling `guard.observe(...)`/`guard.end_attempt(...)`
exactly as it already does today (`core/mission_runner.py`, unmodified) —
it has no awareness that persistence now happens automatically inside
those calls. `guard.use_reservation_store(...)` continues to be called
unchanged, for its own original, orthogonal purpose (§2 below).

## 2. Gap 3 closed — corrected framing for `RecoveryReservationStore`

`G0-design.md` §3's concurrency paragraph is amended. The reservation
store provides mutual exclusion for *in-flight recovery attempts* only —
confirmed by `G1-review.md` to be a structurally separate table/schema,
and confirmed to provide **zero** protection for the cumulative-state
persistence race §1 above closes. These are two independent concurrency
concerns requiring two independent mechanisms: the reservation store
(existing, unmodified, unchanged by this design) for "is a recovery
attempt for this service currently in flight," and §1's per-mutation
generation-safe writes for "is this specific counter update durably and
correctly applied." Neither substitutes for the other, and this document
no longer implies otherwise.

## 3. Gap 4 closed — `consecutive_unhealthy` scoped out explicitly

`G0-design.md`'s opening paragraph named `consecutive_unhealthy` among the
fields this design persists. **This is corrected: as of this revision,
`consecutive_unhealthy` persistence is real (the field round-trips
correctly through `PersistentRecoveryGuard`'s inherited `to_dict()`/`from_dict()`),
but it is persistence of a value nothing in this codebase currently
produces.** `grep .observe( core/mission_runner.py` returns zero matches;
no production code path calls `RecoveryGuard.observe()` at all, a
pre-existing gap `tests/test_route_entrypoint.py:405-459` already
documents. This design does not fix that gap and does not attempt to —
wiring an actual health-probe loop that calls `observe()` is a distinct,
separately-scoped future design question, named here as an explicit
dependency rather than silently assumed solved. **What this design
concretely delivers today**, once implemented: durable persistence of
`consecutive_failed_recoveries` and `breaker`/`breaker_opened_at` — both
genuinely mutated within `run_step()` via `begin_attempt()`/`end_attempt()`
today — closing the debounce-across-restarts problem `A5_CONTRACT.md` §23
names for those two fields, but not yet for `consecutive_unhealthy`.

## 4. What this addendum does not do

Does not modify `infrastructure/guards.py`, `core/mission_runner.py`,
`core/route_entrypoint.py`, `core/bootstrap.py`, or
`core/recovery_authorization.py` — verified unchanged. Does not wire an
`observe()` caller into production (§3 above, explicitly named as separate
future work). Does not resolve §0.2 (`RecoveryAuthorizer`/`BlastRadius`),
unchanged from `G0-design.md`. Does not authorize implementation of
anything in either document. The revised §1.2 module shape itself
requires its own independent G1-equivalent review before any G2
implementation, matching this session's established precedent — this
addendum's technical correctness rests on `G1-review.md`'s already-completed
adversarial findings, but the *specific new subclass design* proposed
here to close them has not itself been adversarially tested and should be
before implementation.

## 5. Updated unresolved-questions list

1. ~~`save_guard()`'s conflict behavior~~ — **closed**, §1 above (subject
   to the note in §4 that the new subclass design itself awaits its own
   G1 pass).
2. ~~"Orthogonal reservation store" framing~~ — **closed**, §2 above.
3. `consecutive_unhealthy`'s missing production writer — **named as an
   explicit, separate, unaddressed dependency**, §3 above, not resolved.
4. §0.2 (`RecoveryAuthorizer`/`BlastRadius` persistence) — unchanged,
   remains a distinct future G0 exercise per `G0-design.md` §5.
