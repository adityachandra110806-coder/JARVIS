# A5 Continuous-Cycle Driver (§6) — G0 Design, v2

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
A narrow revision closing `G1-review.md`'s four named gaps against
`G0-design.md` — not a rewrite. `G0-design.md` is preserved unmodified as
the historical record.

## 1. Gap A closed — the occupancy check becomes atomic with the AUTHORITY commitment, not a prior separate read

**This gap is fixed, not disclosed as residual risk** — matching this
session's own established distinction (Decision D's Gap A treatment):
`G1-review.md` reproduced a live double-authorization race under
*routine* misuse of an already-existing, already-public API
(`release_occupancy()`), not merely an operational anomaly.

**Revised mechanism, reusing the existing, unmodified
`core.campaign_state.CampaignStateStore.transition()` primitive — no new
architecture, only a different, correct usage pattern**: the separate
"read occupancy, then separately call AUTHORITY" sequence
`G0-design.md` §1/§3 specified is replaced by a single atomic
self-transition performed immediately before each cycle's AUTHORITY step:

```
won = cs.transition(
    resource_key_for(objective_id),
    expected_generation=my_last_known_generation,
    required_current_state="active",
    new_state="active",
    new_payload=<unchanged loop-hold payload>,
)
if won is None:
    STOP  # occupancy changed since I last confirmed it — do not proceed
my_last_known_generation = won
run_planning_cycle(...)  # AUTHORITY, only ever reached after `won` succeeds
```

`transition()`'s existing, already-reviewed guarantee (25/25 and 15/15
clean under real threaded races, per `G1-review.md` Attacks 2-3, and zero
defects across four independent review rounds per
`campaigns/A5-campaign-identity/FINAL-REPORT.md`) makes "verify I still
uniquely hold occupancy" and "commit to proceeding this cycle" the
**same SQL statement**, not two application-level steps with a gap
between them. There is no longer a window for anything — an external
`release_occupancy()` call, a re-acquired external `/route` cycle, or
anything else — to interleave between the check and the act, because
there is no longer an "and" between them: a single `UPDATE ... WHERE
generation = ? ... RETURNING` either confirms exclusive continuity or it
doesn't, atomically.

**Failure disposition, explicit**: a failed self-transition means
occupancy changed since this loop's own last confirmed cycle — via
`release_occupancy()`, external re-acquisition, or any other cause. The
loop **stops** (does not skip-and-retry). Retrying without understanding
why occupancy changed risks masking a deliberate external intervention
(an operator releasing the loop's hold on purpose) or looping forever
against a permanently-lost resource — matching this document's own §2
STOP-condition discipline rather than inventing a new retry policy.

**Consequence for the §3(b) operational-invariant question**:
`G1-review.md` recommended either this atomic fix or a hard operational
invariant forbidding `release_occupancy()` against a live loop. This
revision adopts the atomic fix, which provides real protection **even if
that convention is violated** — a defense-in-depth property, not a
requirement that operators additionally follow a hard rule. The
operator-facing documentation recommendation from claim 3(a)'s resolution
(a runbook note) is extended to also state plainly that releasing a live
loop's occupancy will cause that loop to stop on its next cycle boundary
— an observable, safe consequence, not a silent hazard.

**What remains genuinely unresolved, named rather than hidden**: the
gap between the self-transition's success and the `run_planning_cycle()`
call immediately following it is not literally zero — it is the smallest
gap this design can achieve using only existing primitives, not a
mathematically proven zero-width window. Closing that residual sliver
further would require either a single combined
transition-plus-planning-commit operation (new architecture, out of
scope for a narrow addendum) or accepting it as a disclosed,
vanishingly-narrow residual risk. Named here explicitly rather than
implied to be fully eliminated.

## 2. Gap B named, not resolved — two §26 stop conditions remain unmapped

`A5_CONTRACT.md` §26's "undefined event" and "campaign completion" stop
conditions are not mapped to any existing signal this campaign has
designed or reviewed, and this revision does not invent mappings for
either — per §14's bright-line rule, inventing detection logic for a
named-but-undesigned condition would be exactly the kind of silent policy
manufacture this contract prohibits.

- **"Undefined event"** plausibly relates to the event-class taxonomy
  (`A5_CONTRACT.md` §7), itself explicitly out of scope for any agent to
  draft (`campaigns/A5-pipeline-wiring/G0-design.md` §0, unchanged
  throughout this campaign) — named as contingent on that undesigned
  taxonomy, not resolved here.
- **"Campaign completion"** plausibly relates to the still-unresolved
  campaign-identity architectural question (`HANDOVER.md` §32.4,
  Decision 4's own extensive record) — named as contingent on that
  unresolved architecture, not resolved here.

`stop_condition_reached()` in `G0-design.md` §1's pseudocode is corrected
to explicitly enumerate only the stop conditions this campaign has
actually designed a signal for (kill switch, `a5_gate` `STOPPED` verdict,
`max_cycles` exhaustion, the new self-transition failure from §1 above) —
"undefined event" and "campaign completion" are removed from any implicit
catch-all and listed as explicit, named, undesigned gaps instead.

## 3. Gap C corrected — citation fix

`G0-design.md` §5's claim that `StepOutcome` is consumed identically by
`route_entrypoint.py` *and* `core/coordinator.py` is corrected:
`core/coordinator.py` never constructs a `MissionRunner` or touches
`StepOutcome` at all, by its own explicit design (unchanged, M7-ratified).
The substantive claim — that this design's OBSERVE RESULT stage requires
no new mechanism — stands on `route_entrypoint.py`'s existing consumption
pattern alone; the erroneous second citation is simply removed.

## 4. Gap D named, not resolved — single-step dispatch is an explicit, undecided design point

`G0-design.md` §1's illustrative pseudocode (`steps[0], 0`) is confirmed,
per `G1-review.md`, to imply a replan-fresh-every-cycle model in which a
committed multi-step `Plan`'s steps 1..N beyond the first are never
structurally reached by this loop shape. This revision does **not**
decide whether that is the intended model or a gap — that is a real
architectural choice (replan-every-cycle vs. walk-a-committed-plan-across-cycles)
with implications for `A5_CONTRACT.md` §16's planning-authority scope this
addendum should not resolve unilaterally. Named explicitly in the
unresolved-questions list (§6 below) rather than silently decided either
way.

## 5. What this addendum does not do

Does not modify `core/coordinator.py`, `core/campaign_state.py`,
`core/decision_ledger.py`, `core/a5_gate.py`, `core/planner.py`,
`core/mission_runner.py`, or `A5_CONTRACT.md` — verified unchanged. Does
not design the event-class taxonomy or resolve campaign identity (Gap B).
Does not decide the multi-step-dispatch question (Gap D). Does not
authorize implementation of anything in this campaign. The revised §1
self-transition mechanism is new since `G1-review.md`'s own pass and has
not itself been adversarially tested — disclosed explicitly, matching
this session's now-consistent practice for every fix produced this way —
and requires its own G1-equivalent review before any implementation.

## 6. Updated unresolved-questions list

1. ~~Gap A (TOCTOU race)~~ — **fixed**, §1 (subject to its own new logic
   requiring a fresh G1 pass, per §5).
2. ~~Gap C (citation)~~ — **corrected**, §3.
3. Gap B — "undefined event" and "campaign completion" stop conditions —
   **named, not resolved**, §2, contingent on the event-class taxonomy
   and campaign-identity questions respectively.
4. Gap D — single-step vs. multi-step-across-cycles dispatch model —
   **named, not resolved**, §4.
5. Carried forward unchanged from `G0-design.md` §8: restart/resume
   across process death; the explicit-human-stop mechanism; per-cycle
   wall-clock bound beyond `MissionRunner`'s own; `max_cycles`'s actual
   numeric value; `RECOVER`'s full specification (pending Decision D's
   still-unimplemented G2); campaign identity generally; the event-class
   taxonomy generally.
