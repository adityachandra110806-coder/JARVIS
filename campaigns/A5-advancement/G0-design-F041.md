# G0 Design — F-041: step-boundary A5 eligibility revocation

**Status: design only. Implementation NOT authorized by this document.** Per the A5 Advancement
Campaign Order §31 and Council's own scoping ruling (2026-09-14, recorded `HANDOVER.md` SS127-
next), this document proposes a concrete technical design for Council's/Fablefy's review; it
does not implement anything.

## 1. Problem, exactly as it exists in the current tree

`core/continuous_cycle.py`'s `_consume_active_handoff()` calls `core.a5_gate.evaluate_cycle()`
exactly once (line 338), immediately before `validate_plan_graph()` (line 357) and before
entering the step-dispatch loop (line 367: `while index is not None:`). Every step of a
multi-step mission is then dispatched via `run_one_step()`/`next_index()` with **no further
eligibility check** until the loop naturally ends or a step fails to dispatch. A revocation
(operator flips `eligible: false` in `configs/objectives.json`) landing after the loop has
started but before it finishes is not observed until the *next* outer call to
`run_one_continuous_cycle()` — the remaining steps of the currently-in-progress mission continue
to dispatch. No existing test exercises this exact case (`FINDINGS.md` F-041).

## 2. Council's ruling (governs this design; not re-derived here)

Recorded `HANDOVER.md` SS127-next, verbatim summary: verify eligibility before each next step;
on revocation, stop the remaining walk and terminate `STOPPED`; an already-dispatched
synchronous step may finish under existing controls (no forced interruption/rollback); preserve
completed-step results, mission identity, audit history, idempotency state; `UNKNOWN` withholds
further action without asserting revocation. **Must resolve the streak-accounting interaction
(`A5_CONTRACT.md` §11's "Persists"/three-consecutive-UNKNOWN counting) so the added checks don't
redefine it.**

## 3. The streak-accounting problem this design must solve

`core.a5_gate.evaluate_cycle()` does up to three things in one call, not unconditionally three
every time (**correction, Fablefy review round 1**: if `is_objective_claimed()` is `False`, it
returns `UNAUTHORIZED` immediately, without reaching eligibility resolution or streak recording
at all): (a) confirms the objective is still claimed, (b) resolves current eligibility via
`load_objectives()`, (c) **durably records**
that resolution into `core.eligibility_streak.py`'s per-objective streak via
`record_eligibility_result()` — the exact mechanism `A5_CONTRACT.md` §11's "Persists" paragraph
and §23's "Verified mechanism" section bind to, with an explicit, non-negotiable requirement:
*"A5 implementation must persist and reconstruct this count exclusively through that module's
existing public interface... used unmodified."*

**Correction (Fablefy review round 1, this session):** this section's original draft claimed
"the durable streak is touched exactly once per outer cycle... today." That baseline claim was
independently checked and found false: `core/coordinator.py:280` (`run_coordinator_cycle()`)
already calls `evaluate_cycle()` unconditionally at AUTHORITY/publish time, and
`core/continuous_cycle.py:338` calls it *again* at dispatch time — confirmed deliberate,
documented architecture (`coordinator.py`'s own docstring, lines 24-30: "arbitrary time may pass
between publication and consumption... the `/route` consumer MUST call
`core.a5_gate.evaluate_cycle()` fresh, again, immediately before dispatch"), not an oversight.
**So the streak is already touched twice per outer cycle today, on the common `PUBLISHED`/
`OCCUPIED` path — not once.** This is a real, previously-unrecorded fact about the already-
authorized §6 driver, independent of this design; it is not introduced or worsened by anything
proposed here, but this document's own earlier claim about the baseline was wrong and is
corrected here rather than silently fixed.

This raises a genuine, previously-unnoticed interpretive question this design does **not**
resolve on its own, and flags explicitly for Council rather than assuming an answer:
`A5_CONTRACT.md` §11 lines 444-466 defines the "Persists"/three-consecutive determination in
terms of "that cycle's own call to `record_eligibility_result()`" — phrasing that is compatible
with *either* "cycle" meaning one outer `run_one_continuous_cycle()` invocation (in which case
today's double-call is arguably already an unintended acceleration of the persists threshold,
worth its own finding) *or* "cycle" meaning one `evaluate_cycle()` call itself (in which case
today's double-call is simply two "cycles" in the contract's own sense, not a discrepancy at
all). **This document does not choose between these readings — flagged in §7 below as a
question for Council, not decided here.**

If step-boundary rechecking simply called `evaluate_cycle()` again for every step, a single
multi-step mission would add yet more streak-recording calls beyond today's already-existing
two-per-outer-cycle baseline, compounding whichever of the two readings above is correct.
Regardless of which reading Council confirms, the proposed `peek_eligibility()` design (below)
adds **zero** additional streak-recording calls beyond today's existing baseline, for any
mission length — it does not depend on resolving the interpretive question above to be safe,
though the question should still be answered for its own sake.

**Proposed resolution: separate the durable streak-affecting eligibility determination (once per
outer cycle, unchanged) from the stop-decision-only eligibility check (once per step, does not
touch the streak).**

## 4. Proposed design

### 4.1 New function: `core.a5_gate.peek_eligibility()`

A new, narrow, **additive** public function in `core/a5_gate.py` — this is a change to a
governed A5 module and is called out explicitly for Council's sign-off, separate from the
general go-ahead on F-041's G0 design:

```python
def peek_eligibility(objective_id: str, objectives_path: str) -> str:
    """Resolve CURRENT eligibility for objective_id from objectives_path, without
    recording into the durable UNKNOWN-streak and without re-checking claim status.

    Read-only. Calls the exact same load_objectives()-based resolution
    evaluate_cycle() uses internally via its existing private helper,
    _resolve_eligibility() (no reimplementation, no duplicated logic --
    the two functions share this one call), but does NOT call
    record_eligibility_result() and does NOT re-verify the A1 claim (claim
    status is permanent once established, per A5_CONTRACT.md Sec15 -- only
    the FIRST eligibility check in a given outer cycle needs to reconfirm
    it, which evaluate_cycle() already does).

    Returns exactly one of the existing plain string constants already
    defined in core/eligibility_streak.py: ELIGIBLE, INELIGIBLE, UNKNOWN.
    **Correction (Fablefy review round 1):** the first draft of this
    design invented a fictional EligibilityResult enum type that does not
    exist anywhere in this codebase. _resolve_eligibility() already
    returns one of these three plain strings directly; peek_eligibility()
    returns that value unchanged -- no new type is introduced.

    Never returns STOPPED, WITHHELD, or PROCEED -- those are
    evaluate_cycle()'s own outer-cycle vocabulary (A5GateVerdict),
    deliberately not reused here so a caller cannot confuse a per-step
    peek's result with an outer-cycle verdict.
    """
```

Implementation sketch (for Worker, once authorized): factor the existing private
`_resolve_eligibility()` body (currently only called from inside `evaluate_cycle()`) so both
functions call the same helper — `peek_eligibility()` calls it and returns the raw
Eligible/Ineligible/Unknown result directly; `evaluate_cycle()` calls it exactly as today and
additionally does its existing claim-check and streak-recording. No duplication of the
`load_objectives()`-reading logic; no behavior change to `evaluate_cycle()` itself.

### 4.2 `_consume_active_handoff()` change

Inside the `while index is not None:` loop, before dispatching any step **after the first**
(the first step's eligibility was just confirmed, with full streak accounting, by the existing
pre-loop `evaluate_cycle()` call at line 338 — zero time has elapsed, re-checking it again
inside the loop would be redundant, not incorrect, but adds no information).

**Correction (Fablefy review round 1): the "skip on the first step" logic below relies on an
implicit invariant that must be stated, not assumed.** `index != 0` only correctly identifies
"not yet checked this iteration" because (a) the loop always seeds `index = 0` and (b)
`validate_plan_graph()` (called just above, line 357) already proves the step DAG acyclic before
the loop begins, so node `0` structurally cannot recur later in the same walk. This dependency on
a different function's guarantee is made explicit here rather than left as an unstated
coincidence a future reader could break by changing either function independently.

```python
    step_results = []
    total_steps = len(steps_list)
    index: Optional[int] = 0
    while index is not None:
        if index != 0:  # see the DAG-acyclic dependency noted above
            peek = peek_eligibility(objective_id, objectives_path)
            if peek != ELIGIBLE:
                if peek == INELIGIBLE:
                    return CycleResult(
                        CycleOutcome.STOPPED, objective_id, snapshot.mission_id,
                        reason=(
                            f"eligibility revoked before step {index}; "
                            f"{len(step_results)} step(s) already dispatched preserved"
                        ),
                        coordinator_result=coordinator_result,
                        step_results=tuple(step_results),
                    )
                # UNKNOWN: withhold further dispatch this cycle, without
                # asserting revocation and without touching the durable
                # streak (that stays exclusively evaluate_cycle()'s job --
                # already called twice per outer cycle today, by existing
                # design; this peek adds zero further streak touches on
                # top of that baseline, for any mission length -- see
                # Sec3 above).
                return CycleResult(
                    CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK, objective_id, snapshot.mission_id,
                    reason=(
                        f"eligibility could not be reliably determined before step {index}; "
                        f"{len(step_results)} step(s) already dispatched preserved; "
                        f"occupancy left untouched"
                    ),
                    coordinator_result=coordinator_result,
                    step_results=tuple(step_results),
                )
        step = steps_list[index]
        # ... unchanged: build payload, run_one_step(), append, check dispatched, advance index
```

### 4.3 Why this satisfies each part of Council's ruling

- **"Verify eligibility before each next step"** — `peek_eligibility()` called at the top of
  every loop iteration after the first.
- **"On revocation, stop the remaining walk, terminate STOPPED"** — `INELIGIBLE` → immediate
  `CycleOutcome.STOPPED` return, loop does not continue.
- **"An already-dispatched synchronous step may finish under existing controls, no forced
  interruption"** — the check only happens *before* the next `run_one_step()` call, never during
  one; `run_one_step()` is synchronous and is never interrupted mid-call by this design.
- **"Preserve completed-step results, mission identity, audit history, idempotency state"** —
  `snapshot.mission_id` is unchanged; nothing here touches `MissionRunner`'s own audit/
  idempotency machinery, which already recorded every dispatched step's outcome independently,
  per step, as it happened — that durable record is the actual preservation mechanism, not this
  function's in-memory `step_results` list. **Correction (Fablefy review round 1): this
  document's first draft overstated what the in-memory `step_results` return value itself
  preserves.** `WITHHELD_AT_EXECUTE_RECHECK` is non-terminal (`continuous_cycle.py`'s
  `_TERMINAL_OUTCOMES`), so `run_continuous_cycle()` (the repeating outer driver) will call
  `run_one_continuous_cycle()` again immediately, which re-reads the *same still-active* handoff
  (occupancy is deliberately left untouched by design) and restarts `_consume_active_handoff()`'s
  step walk from `index = 0` — there is no durable resume cursor anywhere in this module. This
  means the already-dispatched steps from the withheld attempt WILL be resubmitted to
  `run_one_step()` a second time on the next outer-loop pass; the in-memory `step_results` list
  from the withheld attempt does not survive and is rebuilt from scratch. Real duplicate-dispatch
  *safety* (not evidence continuity) rests entirely on `core/idempotency.py`'s `IdempotencyLedger`
  correctly recognizing the repeat `(mission_id, step_id, payload_hash)` and short-circuiting it —
  which is the pre-existing, already-governed mechanism this exact scenario is supposed to rely
  on, not something this design adds. This must be verified by an explicit test (§6, test 6,
  added below) rather than assumed.
- **"UNKNOWN withholds further action without asserting revocation"** — mapped to the existing
  `WITHHELD_AT_EXECUTE_RECHECK` outcome, the same vocabulary the pre-loop check already uses for
  this exact case — no new outcome type invented.
- **"Must resolve the streak-accounting interaction"** — `peek_eligibility()` never calls
  `record_eligibility_result()`. **Correction (Fablefy review round 1; this exact bullet was
  the "compliance argument" instance of the false baseline claim that survived round 2's first
  editing pass uncorrected — caught only when Council's own independent read found it repeated
  here):** the durable streak is NOT touched "exactly once per outer cycle... unchanged from
  today" — it is already touched twice per outer cycle today, deliberately
  (`coordinator.py:280` at AUTHORITY time, `continuous_cycle.py:338` at dispatch time), per §3's
  correction above. What this design actually adds is **zero further streak-recording calls
  beyond that existing two-per-outer-cycle baseline, for any mission length** — the per-step
  `peek_eligibility()` calls this design introduces never call `record_eligibility_result()` at
  all, regardless of how many steps a mission has. Whether "the three-consecutive-UNKNOWN
  Persists threshold means three outer cycles" or "three `evaluate_cycle()` calls" is exactly
  §7 open question 2's unresolved interpretive question — this design does not need that
  question answered to be safe (it adds no new streak touches under either reading), but this
  bullet must not assert one reading as settled fact the way this instance previously did.

## 5. What this design does NOT do (explicit non-goals, matching Campaign Order §19)

- Does not modify `core.eligibility_streak.py` at all.
- Does not modify `evaluate_cycle()`'s existing behavior, signature, or return type.
- Does not re-verify the A1 claim per step (claim permanence is `A5_CONTRACT.md` §15's own
  settled semantics — nothing here reopens it).
- Does not attempt to interrupt, cancel, or roll back a step already dispatched to
  `run_one_step()`/`MissionRunner`.
- Does not change `MissionRunner`'s own gate sequence, audit behavior, or idempotency ledger in
  any way.

## 6. Required test coverage (Worker, once implementation is authorized)

1. A real multi-step mission (>=3 steps) where `configs/objectives.json`'s eligibility is
   flipped to `false` between step dispatches (test harness, not production file) — assert the
   walk stops before the next step, returns `CycleOutcome.STOPPED`, and `step_results` contains
   exactly the steps dispatched before the flip, each with its real, unmodified outcome.
2. Same shape, but the eligibility source becomes unreadable (`UNKNOWN`) between steps instead
   of `False` — assert `CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK`, not `STOPPED`.
3. **Streak-isolation test (the one Council explicitly required be resolved).** **Corrected
   (Fablefy review round 1) — the baseline this test must assert against is not "increases by
   at most 1," since `evaluate_cycle()` is already, deliberately, called twice per outer cycle
   on the `PUBLISHED`/`OCCUPIED` path (see §3's correction above).** The corrected assertion:
   run a multi-step mission where every per-step `peek_eligibility()` call would return
   `UNKNOWN` if it touched the streak — assert `current_streak()` for the objective increases by
   *exactly the same amount observed on an equivalent single-step mission* (i.e., today's
   existing two-call baseline, whatever Council confirms that means per §7 below), never scaling
   with the number of steps in the mission.
4. Confirm a step already in-flight (i.e., the call to `run_one_step()` that's already
   returned) is never retried/rolled back by this change — a straightforward negative test that
   `run_one_step()` is called exactly once per index visited, same as today.
5. Full regression: existing `tests/test_continuous_cycle.py` suite unchanged in outcome.
6. **New (Fablefy review round 1): outer-retry duplicate-dispatch test.** After a
   `WITHHELD_AT_EXECUTE_RECHECK` mid-walk (test 2's scenario), simulate `run_continuous_cycle()`
   calling `run_one_continuous_cycle()` again with eligibility now restored to `Eligible` —
   assert the already-dispatched steps from the first attempt are recognized by
   `IdempotencyLedger` and not re-executed with new side effects (real duplicate-write check, not
   just a call-count assertion), and that the mission still reaches `CONSUMED` with the correct
   total step count once the walk completes.

## 7. Open questions for Council, not resolved by this document

1. **Governed-module change sign-off.** Adding `peek_eligibility()` to `core/a5_gate.py` is an
   additive, non-breaking change to a governed A5 module. This specific code-level design choice
   (as opposed to F-041's general revocation-contract ruling, already obtained) is surfaced
   explicitly for Council's sign-off before Worker implements it — an alternative (e.g., a
   private helper duplicated instead of factored out, or a different function name/location)
   may be preferred, and this document does not presume its own proposal is final.
2. **"Cycle" granularity for the Persists rule (new, found during Fablefy review round 1).**
   `A5_CONTRACT.md` §11's "Persists" determination is defined in terms of "that cycle's own call
   to `record_eligibility_result()`" — compatible with reading "cycle" as either one outer
   `run_one_continuous_cycle()` invocation, or one `evaluate_cycle()` call itself. Today,
   `evaluate_cycle()` is already called twice per outer cycle on the common path
   (`coordinator.py`'s AUTHORITY-time call, `continuous_cycle.py`'s dispatch-time call) — under
   the first reading this may be an unintended acceleration of the three-consecutive-UNKNOWN
   threshold (reaching "persists" in fewer outer cycles than the contract's prose suggests);
   under the second reading it is simply two "cycles" in the contract's own terms, not a
   discrepancy. This design does not need this resolved to be safe (§4.3), but the question
   itself is real and is surfaced here rather than silently assumed either way — possibly
   warranting its own finding ID independent of F-041.
3. **Evidentiary/process note, already partly addressed.** This document originally cited a
   Council ruling recorded at "`HANDOVER.md` SS127-next" before that section had actually been
   committed — Fablefy's review caught this; the ruling text is now backfilled at `HANDOVER.md`
   SS128 (commit `a60ffcf`). Noted here for the record, not because it remains open.
4. **Role independence of this design's own G0 review (Campaign Order §23).** The Fablefy
   instance that reviewed this design self-assessed `ROLE_SEPARATION = SIMULATED /
   NON-INDEPENDENT` for this specific review, reasoning that it and the Director both run on
   Anthropic Claude-family models inside the same harness, distinct from Council's actual
   cross-provider routing through `codex exec -m gpt-6-astra`. This differs from this
   repository's own established precedent (`REVIEW_INDEX.md`, all T1/T2 rows labeled
   `ROLE_SEPARATION = INDEPENDENT` for the identical Fable-reviews-Claude/Codex relationship).
   Surfaced for Council's ruling: does the established precedent stand for A5 Advancement work
   too, or does this specific campaign's heightened independence language (§23) require a
   different arrangement (e.g., `WAITING_FOR_INDEPENDENT_REVIEW` pending a genuinely
   cross-provider reviewer) before a Fablefy PASS/FAIL on any A5 G0 design can gate Council's own
   ruling the way it has throughout T1/T2?
