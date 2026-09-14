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

`core.a5_gate.evaluate_cycle()` does three things in one call: (a) confirms the objective is
still claimed, (b) resolves current eligibility via `load_objectives()`, (c) **durably records**
that resolution into `core.eligibility_streak.py`'s per-objective streak via
`record_eligibility_result()` — the exact mechanism `A5_CONTRACT.md` §11's "Persists" paragraph
and §23's "Verified mechanism" section bind to, with an explicit, non-negotiable requirement:
*"A5 implementation must persist and reconstruct this count exclusively through that module's
existing public interface... used unmodified."*

If step-boundary rechecking simply calls `evaluate_cycle()` again for every step, a single
multi-step mission would record multiple streak observations per **outer** cycle — but
`A5_CONTRACT.md` §11's "Persists" rule ("only on the THIRD consecutive such cycle does the
condition qualify as 'persists'") defines the count in terms of **outer continuous-operation
cycles** (§22's `observe -> evaluate -> decide -> act -> verify -> persist -> observe again`),
not individual steps within one mission's dispatch. Calling `evaluate_cycle()` per-step would
silently redefine what a "cycle" means for the persists threshold — exactly what Council flagged
as needing resolution, and exactly the kind of silent contract redefinition `A5_CONTRACT.md`
§30 point 3 ("No frozen milestone is silently redefined") forbids.

**Proposed resolution: separate the durable streak-affecting eligibility determination (once per
outer cycle, unchanged) from the stop-decision-only eligibility check (once per step, does not
touch the streak).**

## 4. Proposed design

### 4.1 New function: `core.a5_gate.peek_eligibility()`

A new, narrow, **additive** public function in `core/a5_gate.py` — this is a change to a
governed A5 module and is called out explicitly for Council's sign-off, separate from the
general go-ahead on F-041's G0 design:

```python
def peek_eligibility(objective_id: str, objectives_path: str) -> EligibilityResult:
    """Resolve CURRENT eligibility for objective_id from objectives_path, without
    recording into the durable UNKNOWN-streak and without re-checking claim status.

    Read-only. Calls the exact same load_objectives()-based resolution
    evaluate_cycle() uses internally (no reimplementation, no duplicated
    logic -- delegates to the same private resolver evaluate_cycle() already
    calls), but does NOT call record_eligibility_result() and does NOT
    re-verify the A1 claim (claim status is permanent once established,
    per A5_CONTRACT.md Sec15 -- only the FIRST eligibility check in a given
    outer cycle needs to reconfirm it, which evaluate_cycle() already does).

    Returns exactly one of: ELIGIBLE, INELIGIBLE, UNKNOWN. Never STOPPED,
    WITHHELD, or PROCEED -- those are evaluate_cycle()'s own outer-cycle
    vocabulary (A5GateVerdict), deliberately not reused here so a caller
    cannot confuse a per-step peek's result with an outer-cycle verdict.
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
inside the loop would be redundant, not incorrect, but adds no information):

```python
    step_results = []
    total_steps = len(steps_list)
    index: Optional[int] = 0
    while index is not None:
        if index != 0:
            peek = peek_eligibility(objective_id, objectives_path)
            if peek is not EligibilityResult.ELIGIBLE:
                if peek is EligibilityResult.INELIGIBLE:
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
                # streak (that stays exclusively evaluate_cycle()'s job,
                # once per outer cycle -- see Sec3 above).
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
  `step_results` accumulated so far is returned in the `CycleResult`; `snapshot.mission_id` is
  unchanged; nothing here touches `MissionRunner`'s own audit/idempotency machinery, which
  already recorded every dispatched step's outcome independently, per step, as it happened.
- **"UNKNOWN withholds further action without asserting revocation"** — mapped to the existing
  `WITHHELD_AT_EXECUTE_RECHECK` outcome, the same vocabulary the pre-loop check already uses for
  this exact case — no new outcome type invented.
- **"Must resolve the streak-accounting interaction"** — `peek_eligibility()` never calls
  `record_eligibility_result()`; the durable streak is touched exactly once per outer cycle,
  by the existing pre-loop `evaluate_cycle()` call, unchanged from today. The three-consecutive-
  UNKNOWN "Persists" threshold continues to mean three outer cycles, exactly as `A5_CONTRACT.md`
  §11 specifies — not redefined by this design.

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
3. **Streak-isolation test (the one Council explicitly required be resolved):** run a multi-step
   mission where every per-step `peek_eligibility()` call would return `UNKNOWN` if it touched
   the streak — assert `current_streak()` for the objective increases by at most 1 for the
   entire outer cycle (from the one pre-loop `evaluate_cycle()` call), never by the number of
   steps in the mission.
4. Confirm a step already in-flight (i.e., the call to `run_one_step()` that's already
   returned) is never retried/rolled back by this change — a straightforward negative test that
   `run_one_step()` is called exactly once per index visited, same as today.
5. Full regression: existing `tests/test_continuous_cycle.py` suite unchanged in outcome.

## 7. Open question for Council, not resolved by this document

Adding `peek_eligibility()` to `core/a5_gate.py` is an additive, non-breaking change to a
governed A5 module. Per this campaign's standing discipline, this specific code-level design
choice (as opposed to F-041's general revocation-contract ruling, already obtained) is
surfaced explicitly for Council's sign-off before Worker implements it — an alternative
(e.g., a private helper duplicated instead of factored out, or a different function name/
location) may be preferred, and this document does not presume its own proposal is final.
