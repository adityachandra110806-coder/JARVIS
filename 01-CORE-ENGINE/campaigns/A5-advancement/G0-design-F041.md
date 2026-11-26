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

**Resolved (round 5, Independent Reviewer): this interpretive question is no longer open —
recorded here as settled, not as a live question, since an earlier draft of this section kept
describing it as unresolved after Council had already ruled on it (§7 item 2).** Council ruled:
"cycle" in `A5_CONTRACT.md` §11's "Persists" determination means one outer
`run_one_continuous_cycle()` invocation, not one `evaluate_cycle()` call. The two-call-per-cycle
architecture is *not* an acceleration of the persists threshold: the dispatch-time call
(`continuous_cycle.py:338`) is only reached after the AUTHORITY-time call
(`coordinator.py:280`) already resolved `Eligible`, which resets the streak — so within one
outer cycle, at most the second call contributes a real observation toward the count. Logged as
**F-045** (`FINDINGS.md`), disposition `N/A`.

**Correction (round 5, Independent Reviewer): "twice per outer cycle" is a conditional
baseline, not an unconditional one, and must not be stated as if it always happens.** The
dispatch-time call is reached only when `coordinator_result.outcome` is `PUBLISHED` or
`OCCUPIED`. Several earlier-exiting paths in `run_one_continuous_cycle()` return before ever
reaching it: `preflight()` refusal (`continuous_cycle.py:263-268`, zero `evaluate_cycle()`
calls that cycle), `CoordinatorOutcome.NOT_PROCEED` or `NO_PLAN`
(`continuous_cycle.py:274-290`, one call, not two), and a missing/malformed handoff read
inside `_consume_active_handoff()` itself (`continuous_cycle.py:312-328`, also one call). "Twice
per outer cycle" describes only the `PUBLISHED`/`OCCUPIED` path specifically, not every outer
cycle unconditionally — this document's own prose must reflect that qualifier everywhere it
makes this claim, not just here.

If step-boundary rechecking simply called `evaluate_cycle()` again for every step, a single
multi-step mission would add yet more streak-recording calls beyond today's existing
(conditional) baseline. The proposed `peek_eligibility()` design (below) instead adds **zero**
additional streak-recording calls beyond that baseline, for any mission length, regardless of
which path was taken to reach the step-walk loop at all.

**Proposed resolution (corrected, round 6, Independent Reviewer round 2 — this exact sentence
was still stating the baseline unconditionally after round 5's correction elsewhere in this
section): separate the durable streak-affecting eligibility determination — whatever it
already is on the specific coordinator-outcome path taken this cycle, per §3's conditional
baseline above, unchanged by this proposal — from a new stop-decision-only eligibility check
added on every step-loop iteration, which never touches the streak regardless of mission
length.**

## 4. Proposed design

### 4.1 New function: `core.a5_gate.peek_eligibility()`

A new, narrow, **additive** public function in `core/a5_gate.py` — this is a change to a
governed A5 module and is called out explicitly for Council's sign-off, separate from the
general go-ahead on F-041's G0 design:

```python
def peek_eligibility(objectives_path: str, objective_id: str) -> str:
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
        # evaluate_cycle()'s job). NOTE (round 6, Independent Reviewer round
        # 2): by the time this loop is reached at all, both of today's
        # existing evaluate_cycle() calls for THIS specific cycle have
        # already happened (coordinator.py's AUTHORITY-time call resolved
        # PROCEED, and continuous_cycle.py's dispatch-time call resolved
        # PROCEED again, immediately above this loop) -- so within this
        # reached loop specifically, the baseline is the two-call figure;
        # this is a locally-true statement about a cycle that got this far,
        # not the unconditional, every-cycle claim Sec3 explicitly warns
        # against. This peek adds zero further streak touches on top of
        # whichever baseline applied, for any mission length.
        peek = peek_eligibility(objectives_path, objective_id)  # matches
        # _resolve_eligibility()'s own parameter order (objectives_path
        # first) -- an earlier draft of this signature had them reversed,
        # a foot-gun this correction removes rather than merely documents.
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
  every loop iteration, including the first. **Correction (round 5, Independent Reviewer): an
  earlier draft of this bullet said "every loop iteration after the first," directly
  contradicting §4.2's own corrected code (round 4), which removed the `index == 0` exception
  entirely. Fixed to match §4.2.**
- **"On revocation, stop the remaining walk, terminate STOPPED"** — `INELIGIBLE` → immediate
  `CycleOutcome.STOPPED` return, loop does not continue.
- **"An already-dispatched synchronous step may finish under existing controls, no forced
  interruption"** — the check only happens *before* the next `run_one_step()` call, never during
  one; `run_one_step()` is synchronous and is never interrupted mid-call by this design.
- **"Preserve completed-step results, mission identity, audit history, idempotency state"** —
  `snapshot.mission_id` is unchanged. **Correction (round 4, Council review, sharpening
  round-1's correction further): "preservation" here must be split into three genuinely
  different claims, not treated as one.**
  1. **In-process `step_results`/`cycles` accumulation is retained within one process, but
     never automatically reused.** **Correction (round 5, Independent Reviewer): an earlier
     draft of this point claimed step results "don't survive even a same-process outer-loop
     retry" — independently checked and found false.** `run_continuous_cycle()`'s outer `cycles`
     list (`continuous_cycle.py:364-367,428-444`) appends every `CycleResult` across all its
     iterations within one process and returns the full history in `ContinuousCycleReport` — so
     an earlier attempt's `CycleResult` (including its own `step_results`) genuinely IS still
     available in that process, in that report. The corrected, three-part claim: (i) this
     in-process report history is retained, within one process, across outer-loop iterations;
     (ii) nothing automatically reuses or resumes from it — the step-walk loop still restarts
     from `index = 0` on the next call and does not consult prior `CycleResult`s to skip
     already-dispatched steps; (iii) none of it survives real process death — a genuinely new
     process has no access to any prior `cycles`/`step_results` list at all. Do not conflate
     (i)/(ii)/(iii) as a single "preserved" or "not preserved" claim.
  2. **`MissionRunner`'s idempotency ledger prevents duplicate *side effects* on retry, but
     does not preserve or return the *original result*.** Confirmed directly
     (`core/mission_runner.py:1208-1221`, `core/idempotency.py:271-275,383-384`): a
     `ResumeAction.SKIP` produces `StepStatus.SKIPPED` with `result=None`; the result hash is
     not a dedicated `StepOutcome` field but is embedded in the outcome's `reason` text (**
     correction, round 5, Independent Reviewer: an earlier draft said this "returns... with only
     a result_hash," implying a dedicated field; `StepOutcome` has no such field**). The code's
     own comment states this plainly: *"`IdempotencyLedger` persists a result HASH, never the
     result... the original result is unavailable."* A resubmitted step is not re-executed (real
     safety), but a caller cannot recover what the original attempt actually produced — only
     that it happened and hashed to a known value, and only for entries the ledger recorded as
     genuinely `COMPLETED` (failed or still-in-flight prior entries are not silently skipped the
     same way — see the corrected Test 6 in §6).
  3. **`AuditLog`'s per-step audit rows are `MissionRunner`'s durable record of dispatched
     steps' outcomes, written independently of anything in this design or an outer-loop
     retry** — with two disclosed limits, not one. **Correction (round 5, Independent Reviewer):
     this must not be read as claiming the new eligibility STOP decision itself is durably
     audited.** The stop/withhold reason this design produces exists only in the in-process
     `CycleResult` returned to the caller (per (1) above) — `A5_CONTRACT.md` §23/§28 already,
     separately, discloses that eligibility-observation auditability is an unimplemented,
     not-yet-authorized concern, and this design does not change that. **Correction (round 6,
     Independent Reviewer round 2): the claim that `AuditLog` durably records "what dispatched
     steps did" is itself too broad.** Dispatch happens before outcome recording in
     `MissionRunner`, so a real process-death window exists between "a step was dispatched" and
     "its outcome was durably audited," during which the audit row for that specific step does
     not yet exist. `AuditLog` durably records a dispatched step's outcome once `MissionRunner`
     reaches that recording point, not unconditionally "what dispatched steps did"; it does not
     durably record why the walk stopped dispatching more of them at all.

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
  `record_eligibility_result()`, so it adds **zero** streak-recording calls beyond whatever the
  existing `evaluate_cycle()` call sites already produce (§3's corrected, conditional baseline),
  for any mission length. **Correction (round 5, Independent Reviewer): earlier drafts of this
  bullet repeatedly re-litigated the "cycle" granularity question as if still open, after
  Council had already ruled on it (§7 item 2, F-045).** Council's ruling: "cycle" means one
  outer `run_one_continuous_cycle()` invocation; the existing double-call architecture is not an
  acceleration of the three-consecutive-UNKNOWN Persists threshold, because the dispatch-time
  call is only reached after the AUTHORITY-time call already resolved `Eligible` (which resets
  the streak). This design's isolation property does not depend on that ruling to be safe — it
  adds zero touches regardless — but this bullet now states the resolved interpretation
  directly rather than presenting it as an open question.

## 5. What this design does NOT do (explicit non-goals, matching Campaign Order §19)

- Does not modify `core.eligibility_streak.py` at all.
- Does not modify `evaluate_cycle()`'s existing behavior, signature, or return type.
- Does not re-verify the A1 claim per step (claim permanence is `A5_CONTRACT.md` §15's own
  settled semantics — nothing here reopens it).
- Does not attempt to interrupt, cancel, or roll back a step already dispatched to
  `run_one_step()`/`MissionRunner`.
- Does not change `MissionRunner`'s own gate sequence, audit behavior, or idempotency ledger in
  any way.

**In scope, not a non-goal (new, round 6, Independent Reviewer round 2): existing
`continuous_cycle.py` docstrings that this design's behavior will make inaccurate must be
updated as part of implementation, not left stale.** Specifically: `WITHHELD_AT_EXECUTE_RECHECK`'s
own existing documentation currently states "nothing is dispatched" — this design intentionally
makes that outcome reachable *after* some steps have already dispatched (a mid-walk `UNKNOWN`
peek), so that claim becomes false for the new case and must be corrected to describe both the
pre-existing (nothing dispatched yet) and new (partial dispatch) cases it can now mean.
Similarly, `CycleResult.step_results`'s own existing documentation limits populated results to
`CONSUMED` or mid-mission `PREFLIGHT_REFUSED` — this design adds `STOPPED` and
`WITHHELD_AT_EXECUTE_RECHECK` to the set of outcomes that can carry a non-empty `step_results`,
which the existing docstring does not disclose. **A third docstring, found by Independent
Reviewer round 3 (round 7 correction): `CycleOutcome.STOPPED`'s own existing documentation
currently says it means "either `run_coordinator_cycle()`'s own A5 check, or the mandatory
fresh pre-dispatch recheck, returned `A5GateVerdict.STOPPED`."** Under this design, a per-step
`peek_eligibility()` returning `INELIGIBLE` mid-walk also produces `CycleOutcome.STOPPED`, even
though *neither* of those two existing evaluations returned `A5GateVerdict.STOPPED` for that
cycle (both returned `PROCEED`) — the existing docstring's causal claim becomes incomplete.
Worker must update all three docstrings (`WITHHELD_AT_EXECUTE_RECHECK`, `step_results`,
`STOPPED`) to match the new behavior as part of this implementation, not as a separate, later
cleanup. `STOPPED`'s terminal-for-the-loop behavior itself is unchanged — only the causal
documentation needs to name the new path.

## 6. Required test coverage (Worker, once implementation is authorized)

1. A real multi-step mission (>=3 steps) where `configs/objectives.json`'s eligibility is
   flipped to `false` between step dispatches (test harness, not production file) — assert the
   walk stops before the next step, returns `CycleOutcome.STOPPED`, and `step_results` contains
   exactly the steps dispatched before the flip, each with its real, unmodified outcome.
2. Same shape, but the eligibility source becomes unreadable (`UNKNOWN`) between steps instead
   of `False` — assert `CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK`, not `STOPPED`.
2a. **New (round 5, Independent Reviewer): first-step coverage, both resolutions.** Tests 1/2
    above both flip eligibility *between* steps, never *before the first one dispatches* — but
    §4.2's corrected design checks the first iteration too, and real time (`steps_list` copying,
    `validate_plan_graph()`) elapses between the pre-loop `evaluate_cycle()` call and that first
    check. Add: (i) eligibility flipped to `false` specifically during/immediately after
    `validate_plan_graph()`, before the loop's first `peek_eligibility()` call — assert zero
    steps dispatched, `CycleOutcome.STOPPED`, `step_results == ()`; (ii) same but the source
    becomes unreadable instead — assert zero steps dispatched, `CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK`.
3. **Streak-isolation test (the one Council explicitly required be resolved).** **Corrected
   (round 5, Independent Reviewer, sharpening round 4's correction further): the round-4 test
   plan's own assertions did not actually establish "zero durable touches"** — 3a only checked
   the `current_streak()` integer (an `ELIGIBLE`/`INELIGIBLE` recording that happens to leave a
   zero streak at zero, or write a value identical to the current one, would pass undetected),
   and 3b only asserted equality between two equally-instrumented runs (an implementation that
   adds exactly one extra recording call to *every* path, single-step or multi-step alike,
   would satisfy that equality without actually being isolated). Corrected three-part plan:
   - **3a (direct/helper-level).** Call `peek_eligibility()` directly, N times in a row (N >= 5),
     covering all three resolutions across the run (some calls `ELIGIBLE`, some `INELIGIBLE`,
     some `UNKNOWN`), starting from a fixture objective with a **pre-existing non-zero streak**
     (not just zero) so a wrongly-reset or wrongly-incremented streak would be visible either
     direction. Assert, for every one of the N calls: (i) `record_eligibility_result()` is never
     invoked — mock/spy it and assert zero calls, not just an unchanged return value from
     `current_streak()`; (ii) the underlying `CampaignStateStore` row's `generation` value for
     this objective's streak key is byte-identical before and after all N calls (`generation`
     changes on every write, even a no-op-content transition, so this catches a "wrote the same
     value back" bug that an unchanged `current_streak()` integer alone would miss).
   - **3b (integration-level).** Run a multi-step mission where the FIRST per-step
     `peek_eligibility()` call returns `UNKNOWN` (terminating the walk at that point, per §4.2).
     Assert the *exact* sequence of `record_eligibility_result()` calls made during the whole
     outer cycle matches what the conditional baseline (§3's correction) predicts for this
     specific coordinator-outcome path — not an equality comparison against a second
     equally-instrumented run, which cannot distinguish "correct" from "off by the same amount
     in both runs."
4. **Corrected label (round 5, Independent Reviewer; sharpened round 6): this is NOT an
   in-flight-*interruption* test, but a real boundary-timing test can still be constructed.**
   `run_one_step()` is synchronous, so nothing in this design can interrupt a call already in
   progress. **Correction (round 6, Independent Reviewer round 2): round 5's claim that "no
   synchronous design can test" the related scenario was itself an overclaim** — a test
   dispatcher can change eligibility *during* a step's synchronous `run_one_step()` call (e.g.
   from within a fake dispatcher invoked by it), let that call finish normally, and then observe
   whether the *next* boundary check (before the following step) correctly picks up the change.
   Corrected test, two parts: (a) the original call-count assertion — for a given walk,
   `run_one_step()` is called at most once per `index` value visited, no accidental double-call
   introduced by adding `peek_eligibility()`; (b) a real boundary-timing test — flip eligibility
   from inside a fake dispatcher during step N's dispatch, assert step N still completes and is
   recorded normally (this design never interrupts a call in progress), and assert the peek
   before step N+1 correctly observes the change and stops/withholds — proving the check fires
   at the *next* boundary, not during the call that changed it.
5. Full regression: existing `tests/test_continuous_cycle.py` suite unchanged in outcome.
6. **Outer-retry duplicate-dispatch test. Corrected (round 5, Independent Reviewer): the
   original success criteria ("`CONSUMED` + correct total step count") were underspecified.**
   `CONSUMED` only means the walk ended — it does not by itself mean every step succeeded
   (`route_entrypoint.run_one_step()` can return `dispatched: True` even for a `DENIED`/
   `BLOCKED`/`ESCALATED` `MissionRunner` outcome, and the walk still advances/terminates on
   those). And `IdempotencyLedger` only silently skips entries it recorded as genuinely
   `COMPLETED` — a failed or still-in-flight prior attempt is not silently skippable the same
   way; it requires verification/escalation, not a blanket skip. Corrected test, two parts:
   - **6a (happy path):** the initial (pre-withhold) steps must have genuinely, successfully
     `COMPLETED` in the idempotency ledger before the withhold. After eligibility is restored
     and `run_one_continuous_cycle()` is called again: assert identical `(mission_id, step_id,
     payload_hash)` identity for each re-visited index; assert each resolves to
     `StepStatus.SKIPPED` (not re-executed); assert the original `AuditLog` rows for those steps
     are unchanged (not duplicated, not overwritten); assert the remaining, not-yet-dispatched
     steps execute exactly once each; assert the mission reaches `CycleOutcome.CONSUMED` with
     every step accounted for.
   - **6b (non-happy path, new):** same shape, but the last step dispatched before the withhold
     left a `FAILED` or still-`IN_FLIGHT` idempotency-ledger entry rather than `COMPLETED`.
     **Precondition (round 6, Independent Reviewer round 2): the fixture step must explicitly
     set `side_effect_free=False`** — a side-effect-free non-`COMPLETED` entry can legitimately
     return `RUN` rather than requiring verification/escalation, which would make this test
     accidentally exercise the wrong path. Coordinator-translated steps already default to
     `side_effect_free=False` (`core/coordinator.py:207-210`), so this matches production
     shape, not an artificial fixture choice. With that precondition: assert the retry does NOT
     silently skip the entry (that would be the "blanket skip" this design must not assume), and
     instead surfaces whatever `MissionRunner`'s own existing verification/escalation path
     (`VERIFY_FIRST`/`ESCALATE`) already does for that case, unmodified by this design.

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
5. **What satisfies the independent-review gate, concretely — RULED by Council (2026-09-14).**
   **Correction (round 6, Independent Reviewer round 2): this item still said "not yet
   resolved" after §8 already recorded Council's ruling on it — a real internal contradiction,
   fixed here.** Council ruled: a fresh, separately-invoked `codex exec -m gpt-6-astra` session,
   explicitly framed as an "Independent Reviewer" role distinct from both Council and Worker,
   given a firewalled review packet per Campaign Order §20, satisfies this gate — sharing a
   provider (OpenAI) with Council and Worker does not itself disqualify it, since §23's
   shared-stack concern is about Director-vs-reviewer specifically. Conditions: the reviewer
   must be a fresh session with no inherited Director/Council/Worker context; must receive the
   complete §20 packet without a preferred verdict; must produce its own findings without
   implementing changes or exercising Council's approval authority. **This ruling qualified the
   mechanism only — it did not itself complete or approve any review.** The two genuinely
   remaining gates for F-041 specifically are: (a) a clean Independent Reviewer pass (in
   progress — see §8; round 1 found real defects, corrected in round 5; round 2 found further
   real defects, corrected in round 6, this revision; a fresh pass on round 6 is next); (b)
   Council's own separate G0-approval/implementation-authorization ruling, not yet requested.

## 8. Independent Reviewer round 1 (2026-09-14): NEEDS-CORRECTION; round 5 applied

Per Council's ruling on §7 item 5 (a fresh, firewalled `codex exec -m gpt-6-astra` session in
an explicit "Independent Reviewer" role, distinct from Council and Worker, satisfies Campaign
Order §23 for A5 G0 designs), the round-4 document was submitted for review with no inherited
context and no preferred verdict included. **Verdict: NEEDS-CORRECTION.** Found real defects,
all applied in round 5 (this revision):

1. Round-4's streak-isolation tests (3a/3b) did not actually establish "zero durable touches" —
   concrete counterexamples given (an implementation recording `ELIGIBLE`/`INELIGIBLE` while
   avoiding `UNKNOWN` would pass 3a; an implementation adding one extra recording call to every
   path would pass 3b's equality check). Rewritten to assert zero `record_eligibility_result()`
   calls directly (not just an unchanged streak integer) and unchanged `CampaignStateStore`
   `generation` value, starting from a pre-existing non-zero streak; integration test now
   asserts an exact expected call sequence rather than cross-run equality.
2. §4.2 and §4.3 still contradicted each other on whether the first step is checked ("every
   iteration" vs. "every iteration after the first") — fixed; also added explicit first-step
   test coverage (test 2a) that round 4 lacked.
3. The "doesn't survive even a same-process retry" claim was independently found false —
   `run_continuous_cycle()`'s outer `cycles` list does retain every `CycleResult` across
   iterations within one process; corrected to a precise three-part claim (retained in-process,
   never auto-resumed, doesn't survive real process death).
4. §3 and §4.3's last bullet kept re-presenting the "cycle" granularity question as open after
   Council had already ruled on it (F-045) — fixed to state the resolved interpretation
   directly; the "twice per outer cycle" baseline was also corrected from unconditional to
   conditional (several earlier-exiting paths never reach the second call at all).
5. Test 6's success criteria were underspecified (`CONSUMED` doesn't imply success; the
   idempotency ledger only skips genuinely `COMPLETED` entries, not failed/in-flight ones) —
   split into a corrected happy-path test (6a) and a new non-happy-path test (6b).
6. Minor precision fixes: `peek_eligibility()`'s parameter order corrected to match
   `_resolve_eligibility()`'s actual order (was reversed); `StepOutcome` has no `result_hash`
   field (the hash is embedded in the `reason` text, `result=None`) — wording corrected
   throughout; test 4 relabeled to stop claiming it tests "in-flight" interruption, which no
   synchronous design can test; §4.3's `AuditLog`-durability point clarified to not imply the
   new stop *decision* itself is durably audited (only dispatched steps' own outcomes are).

The reviewer's own assessment: no contradiction found between the narrow proposed mechanism and
`A5_CONTRACT.md` (§§5, 11, 15, 23), and the core helper-and-loop approach does not need
replacement — these are correctness/precision defects in the document, not a rejection of the
underlying design. **Correction (Council review of round 7): this closing sentence was stale**
— it said "ready for a fresh Independent Reviewer pass on round 5" after §9 and §10 (rounds 2
and 3 of review, covering rounds 6 and 7 of the document) had already happened. See §10 for the
actual, current status.

## 9. Independent Reviewer round 2 (2026-09-14): NEEDS-CORRECTION; round 6 applied

Fresh Independent Reviewer session (no inherited context from round 1), reviewing round 5,
instructed specifically not to trust round 5's own self-report. **Verdict: NEEDS-CORRECTION.**
Confirmed five of round 5's six corrections hold up on independent re-verification (streak
isolation, first-step checking, same-process retention, retry/COMPLETED-vs-FAILED distinction,
parameter order/result-hash precision) — each re-checked directly against source
(`core/campaign_state.py`'s `generation` field confirmed to increment on every successful
transition including same-value writes; `core/a5_gate.py`'s actual parameter order confirmed;
`run_continuous_cycle()`'s `cycles` accumulation confirmed; `core/idempotency.py`'s
COMPLETED/FAILED/IN_FLIGHT distinction confirmed real). Found further defects, all corrected in
round 6 (this revision):

1. The "twice per outer cycle" baseline was still stated unconditionally in two places (§3's
   "Proposed resolution" sentence; the loop's inline code comment) despite round 5's correction
   elsewhere in the same section — fixed both; the loop-comment instance is now explicitly
   scoped to "given this cycle already reached the loop," not a general claim.
2. Test 6b needs an explicit `side_effect_free=False` precondition — a side-effect-free
   non-`COMPLETED` entry can legitimately return `RUN` rather than requiring verification/
   escalation, which would silently test the wrong path. Added, matching production's actual
   default for coordinator-translated steps.
3. Round 5's claim that "no synchronous design can test" in-flight boundary timing was itself
   an overclaim — a fake dispatcher can change eligibility during a step's synchronous call and
   let the next boundary check observe it. Test 4 extended with this real boundary-timing case.
4. The `AuditLog`-durability compliance point was still too broad ("durably records what
   dispatched steps did") — narrowed to acknowledge the real process-death window between
   dispatch and outcome-recording.
5. §7 item 5 still said "not yet resolved" after §8 had already recorded Council's ruling on
   the same question — direct internal contradiction, fixed to state the ruling and narrow to
   the two genuinely remaining gates (a clean review pass; Council's separate approval ruling).
6. **New finding, not a correction of a prior round:** this design's behavior makes two
   existing `continuous_cycle.py` docstrings inaccurate (`WITHHELD_AT_EXECUTE_RECHECK`'s "nothing
   is dispatched" claim; `CycleResult.step_results`'s outcome-scope list) — added as explicit,
   in-scope implementation work in §5, not left as an undisclosed side effect.

Reviewer's closing assessment: the narrow helper-and-loop mechanism itself remains supported;
defects found are in the document's precision, not the underlying approach. Ready for a further
Independent Reviewer pass on round 6.

## 10. Independent Reviewer round 3 (2026-09-14): NEEDS-CORRECTION (one low-severity finding); round 7 applied

Fresh Independent Reviewer session (no inherited context), reviewing round 6. **All six of
round 6's corrections confirmed accurate against source** — the conditional two-call baseline
and its loop-comment scoping; the `side_effect_free=False` precondition for Test 6b (confirmed
necessary, with the added precision that the *persisted entry itself*, not just the retry's
step field, must carry `False`, since both the atomic claim and `MissionRunner`'s preview read
the existing entry's own declaration); the boundary-timing injection for Test 4 (confirmed
constructible via monkeypatching `route_entrypoint.build_dispatcher`, with the added precision
that the fixture must use dispatchable, non-Tier-3 steps); the dispatch-to-audit process-death
window (confirmed real, `mission_runner.py` dispatches before recording the outcome row); §7/§8
consistency (confirmed, no remaining contradiction); and both docstring corrections (confirmed
accurate against the actual current docstring text, quoted verbatim by the reviewer).

**One new, low-severity finding**, applied above (§5): a *third* existing docstring,
`CycleOutcome.STOPPED`'s own text ("either `run_coordinator_cycle()`'s own A5 check, or the
mandatory fresh pre-dispatch recheck, returned `A5GateVerdict.STOPPED`"), also becomes
incomplete under this design — a per-step `INELIGIBLE` peek mid-walk now produces `STOPPED`
without either existing evaluation itself having returned that verdict. `STOPPED`'s
terminal-for-the-loop behavior is unchanged; only its causal documentation needed a third
addition alongside the two round-6 already found.

Reviewer's closing assessment: "the fresh review otherwise supports the narrow design... The
disclosed audit and persistence limitations remain limitations, not newly solved guarantees."
No rebuttal of any round-6 correction. **This is the first round to find only a single small
documentation-completeness gap, with the core mechanism, tests, and prior corrections all
independently confirmed rather than newly challenged** — a real narrowing across three
Independent Reviewer rounds (round 1: 6 defects incl. a false core-safety-claim baseline;
round 2: 6 defects incl. two more false claims; round 3: 1 low-severity documentation gap, zero
false claims found). **Update (Council review, same day): submitted for the actual G0-approval/
implementation-authorization ruling. Result: `APPROVED WITH CONDITIONS`** — no substantive
mechanism defect found on Council's own independent source check, but implementation itself
remains unauthorized pending three prerequisites: (1) formal closure of the Independent
Reviewer round-3 `NEEDS-CORRECTION` verdict via a fresh confirming pass on round 7 (Council's
own source check does not substitute for the reviewer's own closure under the correction loop);
(2) `A5_CONTRACT.md` §30's fourteen-point Readiness Review, never yet performed anywhere in
this repository; (3) a fresh full hermetic-suite reproduction plus explicit accounting of the
outstanding Layer 5-6 (adversarial/end-to-end) obligations `HANDOVER.md` SS128 already flagged
as owed. See `HANDOVER.md`'s next section for the full ruling and the work now in progress
against these three prerequisites.

## 11. Independent Reviewer round 4 (2026-09-14): PASS -- prerequisite 1 (review closure) satisfied

A fourth, narrowly-scoped Independent Reviewer pass (fresh session) confirmed round 7's fix to
the `CycleOutcome.STOPPED` docstring correction fully and correctly resolves round 3's one
finding, with no new issues on this specific point. **Verdict: PASS.** Council's prerequisite 1
(formal independent-review closure, distinct from Council's own source check) is satisfied.
Prerequisites 2 (§30 Readiness Review) and 3 (fresh full-suite baseline + Layer 5-6 accounting)
remain outstanding as of this section.
