# A4 Recovery-Admission Persistence — G1 Review, Implementation

**Reviewing: `infrastructure/persistent_guards.py` (commit `b7bd3b9`), the
first production-code implementation of `G0-design-v8.md`, authorized by
Council Decision `JARVIS-A5-CAMPAIGN-CR-003-DEC-1`.**
**Status: PASS_WITH_DISCLOSED_GAPS.**

Independent, fresh Fable-5 instance, no recommendation supplied. Fidelity
check against the design document, frozen-file confirmation via `git
diff` across the full commit range, fresh real-thread/real-SQLite attack
(not a re-run of the design-level review's own harness), test-suite
quality review, and full-suite/repeated-run confirmation.

## Fidelity check — one real, new finding

**`end_attempt()`'s release+cleanup block was missing the `try`/`finally`
`G0-design-v8.md` §2's literal code specifies** (the same section that
explicitly justifies it by citing `infrastructure/guards.py`'s own
`RecoveryGuard.end_attempt()` convention, unmodified). Confirmed
empirically: forcing `release()` to raise left `_reservation_token`/
`_claim_id`/`_claim_resource_key` uncleared after the exception
propagated. The module's own docstring named only "if the bookkeeping
mutation itself raises" as the trigger for the already-Council-accepted
`G-ENDATTEMPT-BOOKKEEPING-LEAK-1` residual — it did not name that the
same instance-state-uncleared consequence also occurred if `release()`
itself raised, which the missing `try`/`finally` additionally permitted.
Bounded severity (no double-admission, no counter divergence; the
underlying claim row is already durably `"terminal"` by this point
either way) but a real, confirmed divergence from the reviewed design's
literal code, not merely a documentation gap.

All other elements — `begin_attempt()`'s Phase 0/1/2 sequence and `won
is None` gating, `_terminate_own_claim()`'s bounded retry loop,
`end_attempt()`'s `won is not None`-gates-everything discipline (the
v7→v8 fix), the `ClaimReconciled(RecoveryInFlight)` hierarchy and its
propagation claims, `reconcile_service()`'s ownership-conditional
logic — matched the design exactly.

## Frozen files

`git diff b7bd3b9~1 HEAD -- infrastructure/guards.py
core/campaign_state.py core/mission_runner.py core/route_entrypoint.py
core/bootstrap.py` returns 0 lines across the full range from before
the implementation commit through the review's own HEAD — genuinely
unmodified throughout, not merely checked at one point in time.

## Real attack results (fresh, independent harness)

- N-way simultaneous `begin_attempt()`: 300 trials (200 pairwise + 80
  six-way + 20 twelve-way) — 0 clobbers, exactly one winner every trial.
- Four named crash boundaries: 400 trials (100 each) — 0 failures.
- `end_attempt()` vs. `reconcile_service()` real-thread race
  (regression for `G-ENDATTEMPT-BOOKKEEPING-DIVERGENCE-1`): 400 trials,
  11 genuine races, 0 divergence reproductions.
- Sustained mixed load: 5s wall-clock, 6 workers + concurrent
  reconciler, 1045 claim rows produced, 0 non-terminal at quiescence,
  0 duplicate claim IDs.

## Test suite quality

Genuine coverage — assertions check real DB row states/payloads/
outcomes, not merely absence-of-exception. The claimed schema-
pre-warming deadlock fix (found and fixed during this suite's own
development, see `HANDOVER.md` §58.2) confirmed real and sound: stores
constructed once in the main thread before workers start, with
`barrier.abort()` on setup failure and bounded `wait()`/`join()`
timeouts. **Coverage gap found** (since closed, see below): the
committed suite tested the after-Phase-2 crash boundary but not the
Phase-1-to-Phase-2 boundary (lease claimed, row still `"pending"`) as a
distinct case — functionally low-risk (`reconcile_service()` treats
both non-terminal states identically once `lease_owner == claim_id`,
confirmed via the reviewer's own 100-trial run of that exact scenario)
but a real completeness gap.

## The two disclosed gaps — independently confirmed, not docstring-trusted

- `G-ENDATTEMPT-BOOKKEEPING-LEAK-1`: present exactly as documented for
  its named trigger (narrowed further by the fix below).
- `G-ROUTEENTRYPOINT-PROPAGATION-1`: independently confirmed by direct
  source reading of `core/route_entrypoint.py` (no `guard_provider`
  kwarg anywhere, `main()` catches only `JSONDecodeError`/
  `SystemHalted`/`InvalidId`) and `core/mission_runner.py`'s
  `_close_recovery()`/`run_step()` (an exception there propagates via
  the unconditional `if state["dispatched"]: raise`, exactly as
  documented). Genuinely dormant; would only become live once a future,
  separate integration wires a `guard_provider` in.

## Full suite and repeated runs

`python -m pytest -q` (pre-fix code): 825 passed, 2 skipped, 0
failures (196s) — matches `HANDOVER.md`'s claimed count exactly. Two
`PytestUnhandledThreadExceptionWarning`s traced to `tests/test_a5_gate.py`'s
own pre-existing, already-disclosed flakiness (unrelated track) — not
new failures. `tests/test_persistent_recovery_guard.py` run 15 times
back-to-back: 11/11 passed every run, 0 flakiness.

## Disposition of the new finding

Fixed directly (commit `11ef4b3`): wrapped `end_attempt()`'s
release+cleanup in `try`/`finally`, exactly restoring `G0-design-v8.md`
§2's literal code (the design was never wrong; the implementation had
diverged from it). Docstring corrected to describe the narrower actual
trigger (bookkeeping-raises only, not release()-raises-too). Added the
Phase-1-to-Phase-2 crash-boundary test and a direct regression test for
this fix. Verified via 12/12 repeated runs of the full test file and a
full-suite re-run (827 passed, 0 failures, 144s).

**This specific fix was not independently re-reviewed as a fresh
cycle** — disclosed, not hidden. Rationale: it is a mechanical
restoration of code that was already part of the independently-reviewed
`G0-design-v8.md` (`G1-review-v8.md`, PASS_WITH_DISCLOSED_GAPS) rather
than a new design decision, and was verified extensively via automated
real-primitive tests (the new regression test forces exactly the
failure mode found, both before the fix — confirmed failing — and after
— confirmed passing) rather than asserted safe by inspection alone. Left
for whoever next audits this leg to independently confirm if desired.

## Overall verdict

**PASS_WITH_DISCLOSED_GAPS.** The implementation is a faithful,
high-fidelity realization of the already-reviewed design, with one real
fidelity divergence found and fixed during this review cycle. Every
core safety claim from the design-level review — no-clobber admission,
all crash boundaries, the end_attempt()-vs-reconciler race fix —
independently reconfirmed under fresh real-thread/real-SQLite attack at
trial counts matching or exceeding this campaign's own established bar.
Disclosed gaps: `G-ENDATTEMPT-BOOKKEEPING-LEAK-1` (narrower now, per
above), `G-ROUTEENTRYPOINT-PROPAGATION-1` (dormant, unchanged,
Council-required-OPEN).
