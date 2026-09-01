# A5 Continuous-Cycle Driver (§6) — G1 Independent Adversarial Review

**Status: PASS WITH DISCLOSED GAPS — not yet ready for Council acceptance
as written** (Gap A requires an actual fix, not disclosure).

Reviewing: `G0-design.md`, against `core/coordinator.py`,
`core/campaign_state.py`, `core/decision_ledger.py`, `core/a5_gate.py`,
`core/planner.py`, `core/mission_runner.py`, `core/route_entrypoint.py`.
Performed by a fresh, independent model instance with no memory of the
session that authored `G0-design.md`, matching the bar
`campaigns/A5-pipeline-wiring/G1-review.md` and
`campaigns/A4-recovery-authorizer-persistence/G1-review-v2.md` set: a real
scratch attack script built outside the repository, driving the real,
unmodified `core.coordinator`, `core.campaign_state.CampaignStateStore`,
`core.decision_ledger.DecisionLedger`, and `core.planner` modules with
real SQLite-backed state and real threads. Nothing in the tracked
repository tree was modified.

## Attacks executed

| # | Attack | Result | Evidence |
|---|---|---|---|
| 1 | Claim 3(a): loop CAS-acquires occupancy with a non-handoff payload; a separate connection calls real `read_handoff()` | PASS | `MalformedHandoff` raised exactly as predicted |
| 2 | 6-thread race for the same objective's occupancy CAS, 25 trials | PASS | 25/25: exactly one winner, zero double-wins |
| 3 | Continuous-loop-acquire vs. external `run_coordinator_cycle()`, same `objective_id`, 15 trials | PASS | 15/15: CAS exclusivity holds across both code paths |
| 4 | **TOCTOU on the read-only `occupied_externally()` check**: loop already holds occupancy and confirms "own hold"; a caller then calls the real, public `release_occupancy()`, and a real `run_coordinator_cycle()` races into the freed slot during the loop's check-to-AUTHORITY-call gap; 10 trials | **FAIL — real gap** | 10/10: both the loop's own `run_planning_cycle()` (`outcome=valid`) and the external `run_coordinator_cycle()` (`outcome=published`) succeeded for the same `objective_id` under independent `planning_id`s — an exact reproduction of the original pipeline-wiring double-authorization race |
| 5 | Claim 3(b): loop acquires occupancy, connection drops ("crash"), nothing calls `release_occupancy()` | PASS (confirms genuinely unresolved) | Still `ACTIVE`; external cycle correctly blocked (`OCCUPIED`); `read_handoff()` still raises `MalformedHandoff`; only an explicit `release_occupancy()` call unsticks it |
| 6 | Claim 4: novel `a5-planner-outcome:{cycle_id}` prefix through unmodified `propose()`/`commit()`/`lookup_by_key()`/`reconstruct()` | PASS | Committed, round-tripped via both read paths, idempotent re-propose |
| 7 | Claim 1: `StepOutcome` definition + real call site | PASS | Exact match at `core/mission_runner.py:548-560`; real consumer at `core/route_entrypoint.py:324` |
| 8 | Claim 5: line-by-line re-read of §1's pseudocode for undisclosed logic | Mixed — two real gaps found | See findings |

## Findings

**Confirmed exactly as claimed:** claim 1 (`StepOutcome`), claim 3(a)
(`MalformedHandoff`, correctly fail-closed, mislabeled but the design's
own proposed remedy -- an operator runbook entry, not a code change -- is
sound), claim 4 (schema round-trips cleanly, zero `DecisionLedger`
modification). The core CAS-exclusivity guarantee itself holds under
every simultaneous-acquisition shape tested, including the new
loop-hold (non-handoff) payload pattern.

**Gap A -- compound TOCTOU race, safety-relevant.** The design specifies
a *read-only* check followed, as a separate step, by the AUTHORITY call
-- not atomic. When claim 3(b)'s named ambiguity (who may call
`release_occupancy()`, and when) is actually exercised against a
still-running loop's hold, the freed window lets an external `/route`
cycle win the CAS and run AUTHORITY concurrently with the loop's own
in-flight call -- reproducing the exact double-authorization race this
mechanism exists to prevent, 10/10 times. The design treats 3(a) and
3(b) as two independent, low-stakes questions; this attack shows they
compose into a live gap neither risk description names on its own.

**Gap B -- undisclosed stop-condition logic.** `A5_CONTRACT.md` §26's
seven stop conditions are only partially mapped: "safety failure" is
plausibly (not explicitly) covered by `kill_switch_clear()`; "undefined
event" and "campaign completion" are mapped nowhere -- not to any cited
existing signal, and not named in §8's carried-forward list -- yet the
pseudocode's catch-all `stop_condition_reached()` is the only place they
could be detected. Contradicts the document's claim to introduce no new
logic beyond the driver.

**Gap C -- minor, cosmetic.** §5 states `StepOutcome` is consumed
identically by `route_entrypoint.py` *and* `core/coordinator.py`.
`coordinator.py`'s own docstring explicitly disclaims ever constructing a
`MissionRunner` or touching `StepOutcome`. The substantive claim survives
via `route_entrypoint.py` alone; only the `coordinator.py` citation is
wrong.

**Gap D -- minor, self-disclaimed pseudocode imprecision.** `steps[0], 0`
hardcodes single-step dispatch with no index-progression analog to
`route_entrypoint.py`'s real `next_index()` mechanism. As sketched, every
cycle re-dispatches position 0 of whatever plan gets freshly proposed
that cycle -- steps 1..N of any multi-step committed Plan are
structurally never reached. Plausibly intentional (replan-fresh-each-cycle),
but undisclosed as a decision and unnamed in §8.

## Resolution of the two risks §3 named

- **3(a) -- closed, non-blocking.** Confirmed exactly as predicted; the
  document's own proposed disposition (operator runbook entry) is
  sufficient.
- **3(b) -- confirmed genuinely unresolved, and not resolved further by
  this review**: `release_occupancy()`'s "always operator-initiated"
  invariant is a frozen, already-ratified (M7) property of
  `core/coordinator.py` this document correctly does not touch, and
  restart/resume-adjacent questions are explicitly out of this
  document's own scope. But Gap A shows the cost of leaving 3(b) open is
  not merely "operator experience" as the document's phrasing implies --
  it is a live vector back into the exact race §3 exists to close.
  Recommended: either (i) make the occupancy check atomic with the
  AUTHORITY call (a single re-verifying CAS immediately before
  `run_planning_cycle()`, not a prior separate read), or (ii) a hard,
  documented operational invariant that `release_occupancy()` must never
  be called against an objective with a live continuous loop -- before
  treating §3 as closing pipeline-wiring's Gap 1. As specified, §3
  narrows that race's window; it does not eliminate it.

## Overall verdict

**PASS WITH DISCLOSED GAPS.** No frozen file was proposed for
modification, no invented default, no fabricated policy value. Four of
six attack categories passed clean; three of five central claims (1, 3a,
4) are exactly confirmed. **Not yet ready for the next governance step
as written**, because `G0-design.md` §0 places "a disposition for the
coordinator-bypass concurrency race" explicitly in scope for this
document (unlike its predecessor, which was allowed to defer it) --
Gap A needs an actual fix in a revision, not another carried-forward
note, before Council can treat the original pipeline-wiring Gap 1 as
closed. Gap B should be named explicitly in a revision. Gaps C/D are
cosmetic and correctable inline.
