# A5 Continuous-Cycle Driver (§6) — G1 Review, v2

**Reviewing: `G0-design-v2.md` §1's atomic self-transition fix.**
**Status: PASS WITH DISCLOSED GAP(S) — gap materially larger than the
document's own characterization; not yet ready to be treated as closing
the original race** (addressed in `G0-design-v3.md`).

`G1-review.md` (round 1) found the original design's read-then-act
occupancy check was not atomic and reproduced a double-authorization race
10/10 trials. `G0-design-v2.md` §1 fixed the check-then-act sequence with
a single atomic self-transition (`CampaignStateStore.transition()`),
explicitly disclosing one residual limitation: the gap between the
self-transition's success and the following `run_planning_cycle()` call,
characterized as "not literally zero... vanishingly-narrow." This is a
fresh, independent adversarial pass on that specific claim.

Performed by a fresh, independent model instance with no memory of the
sessions that authored either fix or the round-1 review. A real scratch
harness was built outside the repository, driving the real, unmodified
`core.campaign_state.CampaignStateStore`, `core.coordinator`, and
`core.planner.run_planning_cycle()` — the real function, not a stand-in,
since it is pure and deterministic, allowing literal `DecisionLedger`
inspection as proof. Nothing in the tracked repository tree was modified.

## Attacks executed

| # | Attack | Result | Evidence |
|---|---|---|---|
| 4 | Happy path: 25 consecutive `active->active` self-transitions | PASS | 25/25 succeeded, generation strictly monotonic 1->26 |
| 5 | STOP-on-failure: external `release_occupancy()` invalidates the loop's stale generation before its self-transition attempt | PASS | Self-transition correctly returned `None`; zero subsequent AUTHORITY calls |
| 6 | `MalformedHandoff` still fires for external `read_handoff()` throughout the loop's lifetime | PASS | 6/6 probes raised `MalformedHandoff` correctly |
| 7 | Two independent objectives self-transitioning concurrently, 30 cycles each | PASS | Zero cross-interference, both ended at generation 31 |
| 2 | Re-run of round 1's exact race under natural (untargeted) thread scheduling, 40 trials | **FAIL (partial)** | 3/40 (7.5%) double-authorization -- down from 10/10, not eliminated |
| 3 | Direct attack on the disclosed "residual sliver": competitor's release+reacquire timed to fire immediately after the loop's self-transition returns | **FAIL** | 25/25 (100%) double-authorization |
| 3b | Stricter variant: competitor gated to start only after the loop's own AUTHORITY call had already begun executing | **FAIL** | 15/15 (100%) double-authorization, even though the competitor started strictly after AUTHORITY entry |
| -- | Direct `DecisionLedger.reconstruct()` inspection of one exploited trial | Confirms real double authorization | Two independently COMMITTED `a2-plan:*` rows for the same `objective_id`, under two different `planning_id`s -- not two labels for the same commit |

## Findings

**Confirmed exactly as claimed:** the fix genuinely closes the original
Gap A shape -- a release that lands *before* the loop's self-transition
attempt now correctly fails the CAS and STOPs the loop before any
AUTHORITY call. Happy path, STOP discipline, `MalformedHandoff` behavior,
and cross-objective independence are all exactly as designed.

**The disclosed residual sliver is not accurately characterized.**
`G0-design-v2.md` §1 scoped the residual gap as "the gap between the
self-transition's success and the `run_planning_cycle()` call
immediately following it" and called it vanishingly narrow. This names
the wrong window. `run_planning_cycle()` performs no occupancy check of
any kind -- it is a pure function with zero coupling to occupancy state.
The self-transition proves exclusivity at one instant only; it provides
no protection for the *duration* of the AUTHORITY call that follows.
Attack 3b proves this directly: even when the competitor is held back
until strictly *after* the loop's AUTHORITY call has already begun, both
calls still complete and both commit independently to `DecisionLedger`
-- the exact double-authorization outcome the whole mechanism exists to
prevent, 15/15 times. Attack 2's 3/40 rate under pure natural scheduling,
with no deliberate targeting at all, shows this is not a contrived
lab-only condition.

## Assessment of the disclosed residual sliver

Not accurately characterized as negligible. The design correctly named
the *remedy* ("a single combined transition-plus-planning-commit
operation") but declined to design it, then disclosed a risk sized far
smaller than what this attack found: 100% reproducible under direct
targeting (at two different timing points), and hit by ordinary,
non-adversarial scheduling variance at a non-trivial rate.

## Overall verdict

**PASS WITH DISCLOSED GAP(S), gap materially larger than disclosed --
requires revision before Council treats this as closing the original
race.** The original Gap A shape (release before self-transition) is
genuinely fixed. A closely related gap remains: a release timed during
or immediately after the self-transition -- specifically during the
AUTHORITY call's own execution -- reproduces the identical outcome. Not a
new, unrelated bug; the same underlying hazard, with a narrower but still
very real and 100%-attackable window. Per this campaign's own established
bar ("reuse an existing primitive for a new purpose" claims have hidden
real bugs every time they were actually tested this session), a
100%-reproducible double-authorization exploit does not meet the bar for
disclose-and-accept -- it meets the bar the original Gap A was held to.
Addressed in `G0-design-v3.md`.
