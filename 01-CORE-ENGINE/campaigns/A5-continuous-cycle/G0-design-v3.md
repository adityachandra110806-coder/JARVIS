# A5 Continuous-Cycle Driver (§6) — G0 Design, v3

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
A narrow revision closing `G1-review-v2.md`'s finding that
`G0-design-v2.md` §1's residual gap was materially larger than disclosed.
`G0-design.md` and `G0-design-v2.md` are preserved unmodified as the
historical record.

## 1. Re-diagnosis, stated plainly

`G1-review-v2.md` proved the self-transition only establishes exclusivity
**at one instant** — the moment of the CAS — and provides no protection
for the *duration* of the AUTHORITY call (`run_planning_cycle()`) that
follows, because that function has zero coupling to occupancy. A
competing writer timed to land during AUTHORITY's own execution, not just
in the microsecond gap before it, reliably produces two independently
committed `DecisionLedger` plan rows for the same objective — 100% under
direct targeting, ~7.5% under ordinary uncoordinated scheduling.

**The v2 fix targeted the wrong boundary.** It gated *entry into*
AUTHORITY. The actual irreversible, real-world-affecting step in this
pipeline is not AUTHORITY's `DecisionLedger` commit — it is **EXECUTE**,
the eventual dispatch via `MissionRunner.run_step()`. A second, harmless,
already-accepted-in-this-repository precedent for treating a
`DecisionLedger` commit itself as tolerable, non-binding history is
directly available: `core/campaign_registration.py`'s own reviewed and
accepted disposition for its analogous abandon/recover TOCTOU —
*"the `DecisionLedger` commit itself is accepted as a legitimate
historical fact; only the misleading return value... is a defect
requiring a fix"* (`campaigns/A5-campaign-identity/G0-design-v3.md`,
already independently reviewed to PASS in this repository). This
revision applies the identical discipline here.

## 2. Revised design — gate EXECUTE, not AUTHORITY entry, with the final check

**The self-transition immediately before AUTHORITY (`G0-design-v2.md`
§1) is retained, unchanged** — it still correctly closes the original
release-before-AUTHORITY race shape and remains a real, if now
insufficient-on-its-own, layer.

**A second self-transition is added immediately before EXECUTE** — the
actual dispatch call, not the plan's commitment:

```
won = cs.transition(
    resource_key_for(objective_id),
    expected_generation=my_last_known_generation,  # as of the pre-AUTHORITY check
    required_current_state="active",
    new_state="active",
    new_payload=<unchanged loop-hold payload>,
)
if won is None:
    # Occupancy changed during AUTHORITY's execution. The plan AUTHORITY
    # just committed to DecisionLedger is NOT discarded (it cannot be --
    # DecisionLedger commits are permanent, per this repository's own
    # write-once design) -- it is simply never acted upon. Accepted as a
    # harmless, referenceable historical fact, matching
    # core/campaign_registration.py's own already-reviewed precedent for
    # exactly this class of orphaned-but-honest commit.
    record_withheld_due_to_occupancy_conflict(objective_id, plan.plan_id)
    continue  # to the next cycle -- does NOT STOP the whole loop; this
              # single cycle's proposed action is refused, not the loop's
              # own continued occupancy hold, since the loop's own
              # generation is still current up to this exact check
else:
    my_last_known_generation = won
    step_outcome = MissionRunner.run_step(steps[0], 0)
```

**Why this closes the race rather than relocating it once more**: the
externally-committed competing plan (the one produced by
`run_coordinator_cycle()`, reached via `/route`'s external-handoff
consumption path) is **not** left unguarded on its own side either.
`~/.claude/skills/route/SKILL.md` §2A — the already-ratified M7 external-
handoff protocol, not invented or modified by this document — already
requires, in its own words: *"Mandatory fresh authorization/eligibility
re-check. Before anything else, call `core.a5_gate.evaluate_cycle(...)`
fresh... If the fresh call does not return `PROCEED`: do not dispatch
anything."* This existing, independently-reviewed discipline is exactly
the same class of "re-verify immediately before the irreversible step"
gate this revision adds to the continuous loop's own side — it already
exists for `/route`'s side. **Both paths to `MissionRunner.run_step()`
now have a check immediately guarding dispatch; neither commits to
`DecisionLedger` alone as its final authorization gate.** Two
independently-committed `a2-plan:*` rows for one objective remain
possible (this revision does not, and per §1's frozen-`core/planner.py`
constraint cannot, prevent that) — but at most one of the two paths can
win its own final pre-dispatch check, since both checks read the same,
single, monotonically-advancing occupancy generation.

## 3. Auditability of a withheld cycle

`record_withheld_due_to_occupancy_conflict()` reuses the exact schema
`G0-design.md` §4 already established (`a5-planner-outcome:{cycle_id}`,
via `DecisionLedger`'s existing, unmodified `propose()`/`commit()`),
with `"planner_outcome": "withheld_due_to_occupancy_conflict"` and
`"referenced_a2_plan_key": "a2-plan:{planning_id}"` — pointing at, not
duplicating or hiding, the orphaned-but-honest commit, matching this
same document's own established "reference, don't duplicate" principle.

## 4. What this revision explicitly does not claim

**The pre-EXECUTE check's own residual gap (between this second
self-transition's success and `MissionRunner.run_step()`'s actual
dispatch) is NOT characterized as negligible here.** The previous
revision's mistake was asserting a residual-gap characterization without
measuring it; this revision does not repeat that mistake. This gap is
named, not sized. It should be presumed, until measured, to require the
same empirical treatment `G1-review-v2.md` applied to the AUTHORITY-side
gap — a fresh G1 pass should specifically attempt to reproduce a race
timed to land during `MissionRunner.run_step()`'s own dispatch overhead,
using real threads and real timing, exactly as it did for AUTHORITY.
Until that measurement exists, this design does not claim the remaining
window is small, safe, or acceptable — only that it is structurally
narrower (guarding a single dispatch call rather than an entire planning
cycle) and that it is the correct boundary to guard, per §1's
re-diagnosis.

Option (a) from `G1-review-v2.md`'s recommendation — coupling AUTHORITY's
own `DecisionLedger` commit to the occupancy generation directly — remains
unavailable without modifying frozen `core/planner.py`, and is not
attempted here; named as a possible future, separately-authorized
alternative if the EXECUTE-side gate, once measured, proves insufficient.

## 5. What this addendum does not do

Does not modify `core/coordinator.py`, `core/campaign_state.py`,
`core/decision_ledger.py`, `core/planner.py`, `core/mission_runner.py`,
or any `~/.claude/skills/route/SKILL.md` content — verified unchanged
(the route skill file's §2A is cited, read-only, as existing, already-
ratified precedent, not altered). Does not claim the new EXECUTE-side
gap is negligible (§4). Does not authorize implementation. Requires its
own G1-equivalent adversarial pass — specifically targeting the
newly-named, not-yet-measured EXECUTE-side gap — before any
implementation.

## 6. Updated unresolved-questions list

1. ~~AUTHORITY-side gap materially understated~~ — **re-diagnosed and
   re-fixed**, §1-§2 (the correct boundary — EXECUTE — is now gated;
   AUTHORITY's own commit is accepted as harmless orphaned history,
   matching `campaign_registration.py`'s precedent).
2. **New, named, not yet measured**: the EXECUTE-side gate's own residual
   gap (self-transition success -> `MissionRunner.run_step()` dispatch).
   Requires empirical G1 measurement before any claim about its size.
3. Carried forward unchanged from `G0-design-v2.md` §6: Gap B (two
   unmapped §26 stop conditions), Gap D (single-vs-multi-step dispatch
   model), restart/resume, the explicit-human-stop mechanism, per-cycle
   wall-clock bound, `max_cycles`'s numeric value, `RECOVER`'s full
   specification, campaign identity, the event-class taxonomy.
