# A5 Continuous-Cycle Driver (§6) — G0 Design

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
The deferred §6 increment named in
`campaigns/A5-pipeline-wiring/G0-design.md` and carried forward,
un-designed, through `G0-design-v2.md`'s unresolved-questions list, which
states §6 "now carries two named blocking dependencies" (the concurrency
race from Gap 1, the ESCALATE audit-record schema from Gap 2). Both are
addressed below. Independent G1-equivalent adversarial review is required
before any implementation, matching every prior increment this session —
not yet performed as of this document.

## 0. Scope

**In scope**: the overall bounded continuous-loop structure (`A5_CONTRACT.md`
§22); OBSERVE RESULT; PERSIST STATE; the CONTINUE/STOP/ESCALATE decision
tied to §26's stop conditions; the ESCALATE audit-record schema
`G0-design-v2.md` §3 deferred; a disposition for the coordinator-bypass
concurrency race `G0-design-v2.md` §2 deferred.

**Explicitly out of scope, named as further, later increments**: restart/
resume behavior across process death (distinct from any single-process
loop's internal bounds); the campaign-identity architectural question
(unresolved per `HANDOVER.md` §32.4/Decision 4's own record); the
`RECOVER` leg (still stubbed, pending Decision D's actual G2
implementation, not yet done — Decision D is design-complete, not
implemented, per `HANDOVER.md` §44); the event-class taxonomy (per
`A5_CONTRACT.md` §14, never drafted by an agent — unchanged from
`campaigns/A5-pipeline-wiring/G0-design.md` §0's own restriction).

## 1. Loop structure — reusing every already-reviewed piece as a black box

One bounded cycle, matching `A5_CONTRACT.md` §22's `observe → evaluate →
decide → act or refrain → verify → persist → observe again`, mapped onto
§11's nine stages exactly as §11's own table already specifies. Every
stage below reuses existing, unmodified, already-designed-or-reviewed
code — this document introduces no new AUTHORITY, PLANNER OUTCOME, or
EXECUTE logic, only the driver that sequences them and the two pieces
`G0-design-v2.md` deferred.

```
for cycle in range(max_cycles):                          # §27 bound, named below
    if not kill_switch_clear(): STOP                     # §2 below
    a5_result = evaluate_cycle(...)                       # core.a5_gate, unmodified
    if a5_result.verdict in (UNAUTHORIZED, STOPPED): STOP # §26
    if a5_result.verdict is WITHHELD: RECORD; continue    # G0-design-v2.md §1, adopted
    if occupied_externally(objective_id): RECORD; continue  # §3 below — the Gap 1 disposition
    plan_result = run_planning_cycle(...)                  # core.planner, unmodified
    outcome = derive_planner_outcome(a5_result, plan_result)  # campaigns/A5-pipeline-wiring, unmodified
    response = map_outcome_to_response(outcome)            # unmodified
    if outcome is ESCALATE_UNDEFINED: record_escalation(...)  # §4 below — the Gap 2 schema
    if response includes RECOVER: STUB — not implemented (Decision D pending)
    if outcome is PROPOSE_ACTION:
        steps = translate_plan_to_steps(plan_result.plan)   # core.coordinator, unmodified
        step_outcome = MissionRunner.run_step(steps[0], 0)  # unmodified — this IS OBSERVE RESULT, §5 below
    persist_cycle_record(...)                               # §6 below
    if stop_condition_reached(): STOP
```

This is illustrative pseudocode for review purposes only — not an
implementation-ready specification of loop internals, variable names, or
control flow beyond what's needed to show how the pieces compose. No code
is written to any file.

## 2. Kill-switch and stop-condition checks

Reuses `core.safety.KillSwitch.assert_running()`/`.status()` unmodified —
confirmed present and already the established pattern every other H0
gate checks against (`core/bootstrap.py`'s own `preflight()`). No new
mechanism designed. `A5_CONTRACT.md` §26's other named stop conditions
(authority expiration/revocation, safety failure, undefined event,
unrecoverable dependency failure, campaign completion, resource/time
budget exhaustion, explicit human stop) map onto already-existing signals:
authority revocation/UNKNOWN-persists is `a5_gate.evaluate_cycle()`'s
`STOPPED` verdict (unmodified, already reviewed); resource/time budget is
`max_cycles` (§7 below); explicit human stop is an externally-set flag
this design does not invent a mechanism for (named as an open question,
§8).

## 3. Gap 1 disposition — the coordinator-bypass concurrency race

`campaigns/A5-pipeline-wiring/G1-review.md` reproduced a real race: a
continuous loop calling `run_planning_cycle()` directly, bypassing
`core.coordinator`'s occupancy CAS, has no synchronization with a
concurrent external `/route`-triggered `run_coordinator_cycle()` call on
the same `objective_id`.

**Disposition: the continuous loop acquires the same occupancy CAS
`core.coordinator` already uses (`resource_key_for(objective_id)`,
`core.campaign_state.CampaignStateStore`, unmodified), at loop start, and
holds it for the loop's lifetime — reused as a mutual-exclusion signal,
not for its original external-handoff-publication purpose.** Before each
cycle's AUTHORITY step, the loop also performs a read-only check: if
occupancy is `ACTIVE` for a reason **other than its own hold** (i.e., an
external `/route` coordinator cycle already claimed it first), the loop
treats this cycle as it treats `WITHHELD` — `RECORD`, no AUTHORITY
invocation, continue to the next cycle — rather than racing it.

**This is the document's single most novel proposal and the one most in
need of adversarial scrutiny**, flagged explicitly rather than presented
as settled, given this session's own repeated experience that "reuse an
existing primitive for a new purpose" claims have turned out to hide real
bugs every time they were actually tested (`G1-review.md` twice, for both
`RecoveryGuard` and `RecoveryAuthorizer`). Two specific risks named for
G1 to attack directly, not resolved here:

- **Occupancy-without-handoff semantics.** `core.coordinator.read_handoff()`
  expects an `ACTIVE` occupancy row to carry a valid handoff payload,
  raising `MalformedHandoff` otherwise (`core/coordinator.py`, unmodified,
  per its own existing fail-closed design). A continuous loop holding
  occupancy *without* publishing a handoff would cause any concurrent
  `/route` read to raise `MalformedHandoff` — which is the *correct*
  outcome (an external consumer should not proceed) but reports a
  misleading reason ("malformed," when the true reason is "this objective
  is under continuous-loop management"). Whether this existing, unmodified
  error path is an acceptable operator experience, or whether it requires
  its own follow-up (e.g. a documented operator runbook entry, not a code
  change), is not resolved here.
- **Release semantics under loop termination.** `core.coordinator.release_occupancy()`
  is, by its own existing docstring, "always operator-initiated" —
  matching `A5_CONTRACT.md` §11's "no automatic release" requirement
  already established for the one-shot coordinator use case. Whether a
  continuous loop's own termination (STOP, per §2 above) should
  auto-release its own held occupancy, or whether that too must remain
  operator-only (leaving a stopped loop's objective marked `ACTIVE`
  until an operator explicitly releases it), is not resolved here —
  presented as an open question, §8.

## 4. Gap 2 closed — ESCALATE audit-record schema

`G0-design-v2.md` §3 established the *principle* (a new record, citing
A2's existing audit entry, never modifying `core/planner.py`'s frozen
payload) but deferred the concrete schema to this increment.

**Schema**: a new `DecisionLedger` entry (reusing the existing, unmodified
`propose()`/`commit()` public API — no `DecisionLedger` modification, same
discipline `core/a5_gate.py` already established for its own claim
verification) under a new, distinct prefix:
`a5-planner-outcome:{cycle_id}`, payload:

```
{
  "objective_id": ...,
  "cycle_id": ...,
  "planner_outcome": "escalate_undefined",
  "basis": "a2_validation_outcome=escalate",
  "referenced_a2_audit_key": "a2-audit:{planning_id}",
}
```

This satisfies `A5_CONTRACT.md` §10's requirement because the record's
existence and its `"basis"` field make explicit that this is A5's own
determination, informed by but distinct from A2's own unmodified,
untouched `a2-audit:*` row it references rather than duplicates or
overwrites. The same prefix/schema shape covers `NO_ACTION_WARRANTED`
(`"planner_outcome": "no_action_warranted"`, `"basis"` naming the
underlying `REJECT`/`PARK` cause) and the `WITHHELD` procedural-state
record, satisfying §28's auditability requirement for all three cases with
one uniform mechanism rather than three bespoke ones.

## 5. OBSERVE RESULT — already exists, not newly designed

`core.mission_runner.MissionRunner.run_step()`'s existing, unmodified
return type, `StepOutcome` (`core/mission_runner.py:548-560`, verified
this turn), already carries `status`, `reason`, `result`, `error`,
`risk_tier`, `correlation_id` — exactly the observation record §11's
OBSERVE RESULT stage requires. **This stage requires no new mechanism.**
The continuous loop's job here is only to read the `StepOutcome`
`route_entrypoint.py` and `core/coordinator.py` already consume
identically, feeding it into PERSIST STATE (§6 below) unmodified.

## 6. PERSIST STATE

One `DecisionLedger` entry per cycle (same prefix family as §4), recording
the cycle's full disposition: `a5_gate` verdict, planner outcome (or
procedural state), response taken, and — when a step was dispatched — the
`StepOutcome`'s `correlation_id` as a pointer into `MissionRunner`'s own
existing audit trail (via `AuditLog`, unmodified, already the
system-of-record for step-level execution detail per `CLAUDE.md`'s own
description of Gate 4). This design does not duplicate `AuditLog`'s
content — it only cross-references it, matching §4's "reference, don't
duplicate" principle applied consistently.

## 7. Resource/time bounds (§27)

`max_cycles` (an explicit, required parameter — no default is designed or
assumed here, per §14's bright-line rule: a numeric default is itself a
policy value this document does not invent) bounds the loop directly.
Per-cycle wall-clock bounds, if needed beyond what `MissionRunner.run_step()`'s
own existing timeout handling already provides, are not designed here —
named as an open question, §8, since nothing in the reviewed pipeline so
far establishes what additional bound (if any) is needed beyond the
per-step bound `MissionRunner` already enforces.

## 8. Unresolved questions carried forward

1. **§3's occupancy-without-handoff and release-semantics questions** —
   the document's central proposal, requiring dedicated G1 adversarial
   attack, not merely confirmation.
2. **Explicit-human-stop mechanism** — not designed; no existing signal
   this document found composes cleanly for it.
3. **Per-cycle wall-clock bound beyond `MissionRunner`'s own** — not
   designed; may not be needed, not confirmed either way.
4. **`max_cycles`'s actual numeric value** — explicitly not chosen here
   (§7); an authorized-source policy input, not an implementation detail.
5. Carried forward unchanged: restart/resume across process death;
   campaign identity; `RECOVER`'s full specification (pending Decision D's
   G2); the event-class taxonomy.

## 9. What this design explicitly does not do

Does not modify `core/a5_gate.py`, `core/coordinator.py`, `core/planner.py`,
`core/mission_runner.py`, `core/decision_ledger.py`, `core/campaign_state.py`,
`core/safety.py`, `core/audit_log.py`, or `A5_CONTRACT.md` — all
unmodified, all reused only via their existing, unmodified public
interfaces. Does not implement the loop, the occupancy-reuse mechanism, or
the audit-record writer. Does not resolve campaign identity, restart
behavior, or the event-class taxonomy. Does not authorize G2
implementation of anything in this document or any document it builds on.
