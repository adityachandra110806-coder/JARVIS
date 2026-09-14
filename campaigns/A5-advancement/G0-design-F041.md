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

**Proposed resolution (corrected, round 4, Council review): separate the durable
streak-affecting eligibility determination — already happening twice per outer cycle today, by
existing design, unchanged by this proposal — from a new stop-decision-only eligibility check
added on every step-loop iteration, which never touches the streak regardless of mission
length.**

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

Inside the `while index is not None:` loop, before dispatching **every** step, including the
first.

**Correction (round 4, Council review): the original design skipped this check for the first
step (`index == 0`), justified as "zero time has elapsed" since the pre-loop `evaluate_cycle()`
call at line 338 had just run. Council found this false** — `steps_list = [dict(step) for step
in snapshot.steps]` (copying) and `validate_plan_graph()` (real validation work, line 357) both
execute between the pre-loop check and the loop's first iteration; non-zero, unbounded-in-the-
general-case time can elapse there. **The design is corrected to call `peek_eligibility()`
unconditionally on every iteration, with no `index == 0` special case.** This also removes the
prior draft's implicit, unstated dependency on `validate_plan_graph()`'s DAG-acyclic guarantee
(Fablefy's round-1 finding) — there is no longer a "skip the first iteration" branch whose
correctness depended on it.

```python
    step_results = []
    total_steps = len(steps_list)
    index: Optional[int] = 0
    while index is not None:
        # Unconditional, every iteration including index 0 -- see correction
        # above. Never touches the durable streak (that stays exclusively
        # evaluate_cycle()'s job -- already called twice per outer cycle
        # today, by existing design; this peek adds zero further streak
        # touches on top of that baseline, for any mission length -- Sec3).
        peek = peek_eligibility(objective_id, objectives_path)
        if peek != ELIGIBLE:
            if peek == INELIGIBLE:
                return CycleResult(
                    CycleOutcome.STOPPED, objective_id, snapshot.mission_id,
                    reason=(
                        f"eligibility revoked before step {index}; "
                        f"{len(step_results)} step(s) already dispatched this cycle "
                        f"(in-process only -- see Sec4.3's preservation correction)"
                    ),
                    coordinator_result=coordinator_result,
                    step_results=tuple(step_results),
                )
            # UNKNOWN: withhold further dispatch this cycle, without
            # asserting revocation.
            return CycleResult(
                CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK, objective_id, snapshot.mission_id,
                reason=(
                    f"eligibility could not be reliably determined before step {index}; "
                    f"{len(step_results)} step(s) already dispatched this cycle "
                    f"(in-process only); occupancy left untouched"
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
  `snapshot.mission_id` is unchanged. **Correction (round 4, Council review, sharpening
  round-1's correction further): "preservation" here must be split into three genuinely
  different claims, not treated as one.**
  1. **In-process `step_results`/`cycles` accumulation is ephemeral, full stop** — both this
     function's own `step_results` list and `run_continuous_cycle()`'s outer `cycles` list
     (`continuous_cycle.py:439`) are plain Python objects, gone on process exit, and (per
     round-1's finding, retained) also don't survive even a same-process outer-loop retry, since
     `WITHHELD_AT_EXECUTE_RECHECK` is non-terminal and the next `run_one_continuous_cycle()` call
     restarts the walk from `index = 0` with no durable resume cursor anywhere in this module.
     Do not describe this as "preserved" in any documentation this design produces.
  2. **`MissionRunner`'s idempotency ledger prevents duplicate *side effects* on retry, but
     does not preserve or return the *original result*.** Confirmed directly
     (`core/mission_runner.py:1208-1219`): a `ResumeAction.SKIP` returns `StepStatus.SKIPPED`
     with only a `result_hash`, and the code's own comment states this plainly: *"`IdempotencyLedger`
     persists a result HASH, never the result... the original result is unavailable."* So a
     resubmitted step is not re-executed (real safety), but a caller cannot recover what the
     original attempt actually produced — only that it happened and hashed to a known value.
  3. **`AuditLog`'s per-step audit rows are the one genuinely durable record of what happened**,
     written independently by `MissionRunner` as each step dispatches, unaffected by anything in
     this design or by an outer-loop retry — this is the real "audit history" preservation the
     ruling refers to, not the in-process lists in (1).

  Practical consequence for the retry scenario: the already-dispatched steps from a withheld
  attempt WILL be resubmitted to `run_one_step()` on the next outer-loop pass; duplicate-dispatch
  *safety* (not result-content continuity) rests entirely on `IdempotencyLedger` recognizing the
  repeat `(mission_id, step_id, payload_hash)` per (2) above — this must be verified by an
  explicit test (§6, test 6) rather than assumed, and this document's own claims about what is
  and isn't preserved must match (1)-(3) above precisely, not a blended "preserved" claim.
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
   (round 4, Council review): an integration-level test alone cannot establish arbitrary-length
   isolation, because the step-walk loop terminates at the FIRST `UNKNOWN` peek by construction
   (§4.2) — it can never observe what happens across many consecutive peeks within one walk.**
   Two-part corrected test plan:
   - **3a (direct/helper-level, not integration):** call `peek_eligibility()` directly, N times
     in a row (N >= 5) against a fixture objective whose eligibility source is unreadable, with
     no other A5 machinery involved — assert `current_streak()` for that objective does not
     change at all across any of the N calls (it only ever changes via
     `record_eligibility_result()`, which `peek_eligibility()` never calls). This is the test
     that actually exercises "arbitrarily many peeks, zero streak touches," which the walk's
     first-`UNKNOWN`-terminates behavior cannot.
   - **3b (integration-level):** run a multi-step mission where the FIRST per-step
     `peek_eligibility()` call returns `UNKNOWN` (necessarily terminating the walk at that
     point, per §4.2) — assert `current_streak()` changes by exactly the same amount observed on
     an equivalent single-step mission under the same condition (i.e., matching today's existing
     baseline from `evaluate_cycle()`'s own two calls, whatever Council confirms "baseline"
     means per §7's cycle-granularity question), never more, confirming the one new peek call in
     this specific scenario contributed nothing extra.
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
2. **"Cycle" granularity for the Persists rule — RULED by Council (2026-09-14).** "Cycle" means
   the logical continuous-operation iteration (one `run_one_continuous_cycle()` invocation), not
   each individual `evaluate_cycle()` call, per `A5_CONTRACT.md` lines 417-442 and 531-544.
   Council further clarified this is **not** "accelerated UNKNOWN stopping": the sequential
   driver's second (`continuous_cycle.py:338`) evaluation is only ever reached after the first
   (`coordinator.py:280`) already resolved `Eligible` — and an `Eligible` result resets the
   streak per `a5_gate.py`'s own logic — so within a single outer cycle, the two calls cannot
   both independently accumulate toward the same "consecutive UNKNOWN" count; at most the second
   call contributes the sole real observation for that outer cycle. Recorded as its own finding,
   **F-045** (`FINDINGS.md`), disposition `N/A` — Council's ruling resolves the question; no code
   change needed, this design's own isolation property (§4.3, corrected above) holds under this
   ruling without modification.
3. **Evidentiary/process note, already partly addressed.** This document originally cited a
   Council ruling recorded at "`HANDOVER.md` SS127-next" before that section had actually been
   committed — Fablefy's review caught this; the ruling text is now backfilled at `HANDOVER.md`
   SS128 (commit `a60ffcf`). Noted here for the record, not because it remains open.
4. **Role independence of this design's own G0 review — RULED by Council (2026-09-14).**
   Campaign Order §23 governs A5 Advancement and **requires `WAITING_FOR_INDEPENDENT_REVIEW`**
   given the disclosed shared model/harness between Fablefy and the Director in this
   environment — the T1/T2 `REVIEW_INDEX.md` precedent (`ROLE_SEPARATION = INDEPENDENT` for the
   identical relationship) does **not** override this campaign's stricter, explicitly-written
   gate. **Fablefy's defect findings themselves remain valid evidence** (the false baseline
   claim, the retry-scenario gap, the invented enum, the DAG-acyclic dependency — all real, all
   independently re-confirmed by Council's own direct source reads) — but a Fablefy PASS/FAIL
   cannot, by itself, discharge this campaign's independence gate. **This design's status is
   `WAITING_FOR_INDEPENDENT_REVIEW`, not closeable on Fablefy review alone.**
5. **What satisfies the independent-review gate, concretely — not yet resolved, requesting
   Council's guidance.** Given Council's own ruling above, what constitutes an acceptable
   "separately invoked, firewalled reviewer" for A5 G0 designs specifically? Candidates this
   document does not presume to choose between: (a) a fresh, separately-invoked
   `codex exec -m gpt-6-astra` session, explicitly framed as an independent reviewer role
   distinct from both Council and Worker, given a firewalled review packet per Campaign Order
   §20 — noting this would share a provider (OpenAI) with both Council and Worker, even though
   distinct in role and prompt-context from each; (b) some other mechanism not yet identified.
   No implementation or further G0 closure should proceed for F-041 (or F-042/F-044) until this
   is answered, since the same gate applies to all A5 Advancement G0 designs, not just this one.
