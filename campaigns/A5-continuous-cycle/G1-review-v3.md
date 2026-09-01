# A5 Continuous-Cycle Driver (§6) — G1 Review, v3

**Reviewing: `G0-design-v3.md` §2's second self-transition (EXECUTE-side gate).**
**Status: FAIL.** The design's stated purpose — closing the double-EXECUTION
race by gating entry to `MissionRunner.run_step()` — is not achieved. Real
double EXECUTION was reproduced at very high rates using the actual,
unmodified execution machinery.

Performed by a fresh, independent model instance with no memory of the
sessions that authored any prior §6 document or review. A real scratch
harness was built outside the repository, driving a real `MissionRunner`
constructed via `core.bootstrap.Runtime()` — the real dispatcher and all
real gates (kill switch, autonomy, scope guard, idempotency ledger, audit
log), not a stand-in — because `run_step()`, unlike `run_planning_cycle()`,
is not pure, and a stand-in would not have tested the actual dispatch
overhead this design's argument depends on. Nothing in the tracked
repository tree was modified.

## Timings measured

| Interval | Median | Range |
|---|---|---|
| AUTHORITY call (`run_planning_cycle()`) | 737µs | — |
| 2nd self-transition success → `run_step()` invocation (the newly-named gap) | 4.7ms | — |
| EXECUTE call itself (`run_step()` full gate sequence + dispatch) | **141.8ms** | 67.7ms – 325ms |

## Attacks executed

| # | Attack | Result | Evidence |
|---|---|---|---|
| A | Competitor fires immediately after the 2nd self-transition succeeds | **FAIL** | 20/20 (100%) double EXECUTION |
| B | Competitor gated to start only after `run_step()` has already begun executing | **FAIL** | 20/20 (100%) double EXECUTION, even though the competitor started strictly after EXECUTE entry |
| C | Natural, untargeted thread scheduling, 25 trials, no deliberate timing | **FAIL** | 24/25 (96%) double EXECUTION |
| -- | Direct `DecisionLedger.reconstruct()` inspection of exploited trials | Confirms real double execution | Two independently committed `a2-plan:*` rows for the same `objective_id`, both independently reaching real `StepStatus.DISPATCHED` |
| -- | Schema check: `record_withheld_due_to_occupancy_conflict()` payload shape | Confirmed as specified | `a5-planner-outcome:{cycle_id}` schema round-trips correctly when a transition does lose |
| -- | `campaign_registration.py` orphaned-commit precedent | Confirmed, with caveat | Precedent holds as an empirical repo-wide-search finding, not a permanently enforced invariant — a future change elsewhere in the repo could silently invalidate the analogy |

## Findings

**The design is not dishonest.** Per §4's explicit instruction, it declined
to characterize the newly-named EXECUTE-side gap as small, safe, or
acceptable prior to measurement. That discipline was followed. This review
supplies the measurement the design itself called for.

**The measurement shows the fix does not work.** `MissionRunner.run_step()`
has zero coupling to occupancy state, exactly as `run_planning_cycle()` did
in the previous round. A self-transition immediately before a call proves
exclusivity only at the instant of the CAS; it provides no protection for
the duration of the call that follows. Attack B proves this directly:
even when the competitor is held back until strictly *after* the loop's own
EXECUTE call has already begun, both calls still complete and both
independently reach `StepStatus.DISPATCHED` — the exact double-EXECUTION
outcome this mechanism exists to prevent, 20/20 times.

**The exploitation rate is materially worse than at the AUTHORITY boundary,
not merely relocated.** The prior round's natural-scheduling rate was 3/40
(7.5%), because AUTHORITY's own duration (737µs) is short relative to
ordinary scheduling jitter. EXECUTE's measured duration (median 141.8ms) is
two to three orders of magnitude larger, so ordinary, non-adversarial
thread scheduling now lands inside the unprotected window on nearly every
trial: 24/25 (96%). Moving the gate to a later, "more real" boundary did
not shrink the exploitable window — it moved the gate behind an operation
whose own duration is far larger than the mechanism guarding it, making the
race easier to trigger by accident, not harder.

## Assessment

Not accurately characterized as negligible — but the document did not claim
it was; it asked for exactly this measurement before any such claim could
be made. The measurement disqualifies the mechanism outright rather than
merely sizing a residual sliver: this is not a narrow edge case requiring
disclosure, it is the design's stated purpose failing under both targeted
and untargeted conditions.

## Overall verdict

**FAIL.** The EXECUTE-side self-transition does not prevent double
EXECUTION. Two consecutive attempts to use `CampaignStateStore.transition()`
as a point-in-time gate immediately before an occupancy-uncoupled call
(first at the AUTHORITY boundary, now at the EXECUTE boundary) have both
been empirically disqualified as execution mutexes. The underlying defect
is structural, not a tuning problem: neither `run_planning_cycle()` nor
`run_step()` reads or is coupled to the occupancy primitive being reused to
guard them, so no placement of a CAS check immediately before either call
can protect that call's own duration.

Two remedies remain, neither designed nor attempted by this review:

(a) A single, combined transition-plus-dispatch operation that couples
    occupancy generation to the dispatch call itself, closing the
    check-then-act gap structurally rather than by relocation.
(b) A hard, **enforced** (not merely disclosed or documented) operational
    invariant that `release_occupancy()` may never be called against an
    objective with a live continuous loop, removing the precondition the
    race depends on rather than trying to out-race it.

This review does not recommend between (a) and (b), or attempt either. It
records, as a fact for the next design round, that "reuse
`CampaignStateStore.transition()` as a point-in-time gate before an
uncoupled call" is now disqualified at two different boundaries under real
adversarial and real natural-scheduling conditions, and should not be
revived under different terminology without addressing the structural
coupling gap directly.
