# A5 Pipeline Wiring — G0 Design

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
Produced under Council's Decision C (narrower-scope commission, approved
2026-09-01, per `HANDOVER.md` — see that document for the full governance
chain). Independent (G1-equivalent) adversarial review of this document is
required, per `A5_CONTRACT.md` §32 and this repository's own
`campaigns/A5-campaign-identity/G0-design.md` → `G1-review.md` precedent,
before any implementation (G2) may begin.

## 0. Scope, exactly as commissioned

**In scope**: reconciling `core/coordinator.py`'s existing, M7-ratified
A5→A2 sequencing against `A5_CONTRACT.md` §11's AUTHORITY stage; the
PLANNER OUTCOME derivation logic; the `NO_ACTION_WARRANTED` and
`ESCALATE_UNDEFINED` legs of the outcome→response mapping; confirming the
`MissionRunner` handoff shape.

**Explicitly deferred, not resolved here**: the `PROPOSE_ACTION → RECOVER`
leg — stubbed only, pending Decision D (A4 recovery-admission persistence),
which is commissioned but has no G0 yet. Continuous-loop mechanics,
`OBSERVE RESULT`, and restart/recovery internals — deferred pending the
campaign-identity question and this document's own open questions below.

**Never in scope, by design**: any event-class content. This document
specifies only the *shape* `A5_CONTRACT.md` §7 requires each event class to
satisfy (stable identity, observable inputs, eligibility conditions,
permitted responses, termination/escalation behavior) and a closure/
no-overlap checker contract against whatever an operator supplies. No
candidate event class, illustrative or otherwise, appears anywhere below —
per §14's bright-line rule, an agent authoring even an "example" risks it
calcifying into a de facto, never-actually-authorized taxonomy.

## 1. Finding: `core/coordinator.py` already implements part of AUTHORITY

`core/a5_gate.py`'s own docstring states AUTHORITY "does not exist
anywhere in this repository yet." This is stale. `core/coordinator.py`
(ratified as M7, commit `103e777`) already calls `evaluate_cycle()`
(ELIGIBILITY) and, on `PROCEED`, calls `run_planning_cycle()` —
`core/planner.py`'s AUTHORITY-stage function, itself calling
`propose_plan()` then `validate_plan()` — committing a `Plan` to
`DecisionLedger` only on success. This is a real, tested (21/21,
`tests/test_coordinator.py`), ratified composition matching §11's AUTHORITY
definition exactly: *"invoke A2's existing planning/validation machinery,
per §16 -- its result is an input here."*

**`A5_CONTRACT.md` has never referenced `core/coordinator.py`, or the
M5/M6/M6.5/M6.6 campaign that produced it, anywhere in its text** (verified
by direct search across the full document). This document's first job is
closing that gap.

## 2. Decision: does the continuous A5 loop reuse `coordinator.py`, or call A2 directly?

**Recommendation: the continuous loop's AUTHORITY step calls
`core.planner.run_planning_cycle()` directly. It does not go through
`core.coordinator.run_coordinator_cycle()`.**

Reasoning: `core/coordinator.py`'s own docstring frames it as "the bounded,
one-shot runtime component" specifically for the external-handoff-to-`/route`
consumption pattern — it performs an atomic occupancy CAS
(`AVAILABLE → ACTIVE`) and publishes a handoff snapshot for a *separate,
later-invoked* `/route` process to consume, then exits. Its occupancy
semantics exist to answer "is this objective already handed off to a
mission?" — a question that does not arise the same way inside a tight,
same-process continuous loop re-evaluating every cycle. Forcing the
continuous loop through `coordinator.py`'s occupancy CAS on every cycle
would mean every A5 cycle competes for the same occupancy resource
`coordinator.py` uses for a structurally different purpose, and a cycle
that finds the objective already `ACTIVE` (e.g., from a still-unconsumed
prior handoff) would receive `OCCUPIED` — a result with no defined meaning
in the continuous-loop context.

This is a structural/implementation-convenience choice under §14 case 2 —
it decides nothing the authority source left open; it only states which
existing, already-reviewed code the continuous loop's AUTHORITY step
builds on. Both `core.coordinator.run_coordinator_cycle()` and this design's
continuous-loop AUTHORITY step call the identical, unmodified
`run_planning_cycle()` — no duplication of A2's own logic, no second
planning-machinery implementation. `core/coordinator.py` itself is
unmodified by this design and remains available, unchanged, for its own
external-handoff purpose.

**Flagged for G1**: is this reasoning sound, or does it overlook a reason
the continuous loop should go through `coordinator.py` after all?

## 3. PLANNER OUTCOME derivation

### 3.1 Inputs

- `A5GateVerdict` from `core.a5_gate.evaluate_cycle()`: `UNAUTHORIZED`,
  `PROCEED`, `WITHHELD`, `STOPPED`.
- Where `PROCEED`: `ValidationOutcome` from `core.planner.run_planning_cycle()`
  (via `validate_plan()`/`propose_plan()`): `VALID`, `REJECT`, `PARK`,
  `ESCALATE`.

### 3.2 Derivation table

| A5GateVerdict | A2 ValidationOutcome | PLANNER OUTCOME | Reasoning |
|---|---|---|---|
| `UNAUTHORIZED` | (A2 not invoked) | *none — not a planner-outcome case* | No committed A1 claim exists; §11 stage 3 is gated on ELIGIBILITY resolving to Eligible before AUTHORITY is ever reached. This is a structural precondition failure, not a recognized-and-evaluated event. Record via `RECORD` only, outside the closed planner-outcome vocabulary — matching how `core/coordinator.py`'s own `NOT_PROCEED` outcome already short-circuits before touching A2. |
| `STOPPED` | (A2 not invoked) | *none — Section 26 stop condition governs* | Same gating: `STOPPED` (Ineligible, or UNKNOWN persisted to threshold) is not "Eligible." §26's stop/termination handling takes over; no `PLANNER OUTCOME` is derived. |
| `WITHHELD` | (A2 not invoked) | **OPEN QUESTION — see §3.3** | Same gating rule keeps AUTHORITY unreached, but `WITHHELD` is not a stop condition — it's genuine cycle-scoped uncertainty. Does not cleanly fit any of the three closed outcomes. |
| `PROCEED` | `VALID` | `PROPOSE_ACTION` | A2 produced and durably committed a Plan. Direct, unambiguous match to §9's definition. |
| `PROCEED` | `REJECT` | `NO_ACTION_WARRANTED` | A2 built a candidate plan but it violates a bound the envelope *did* declare (§10's own distinction between REJECT and ESCALATE). A specific, evaluated action was considered and found unauthorized — no authorized action is warranted this cycle. |
| `PROCEED` | `PARK` | `NO_ACTION_WARRANTED` | `core/planner.py:326-333`: `PARK` occurs specifically when `propose_plan()` returns no candidate at all — nothing to propose, not a classification failure. This is "no authorized action is warranted," not "condition doesn't fit the closed event model" (which is what `ESCALATE_UNDEFINED` requires) — there is no unrecognized condition here, only an absence of any constructible action. |
| `PROCEED` | `ESCALATE` | `ESCALATE_UNDEFINED`, via A5's own judgment | §10 is explicit that `ValidationOutcome.ESCALATE` is "one more OBSERVED FACT... available to A5's classification," never automatically renamed to `ESCALATE_UNDEFINED`. This design specifies: absent any other A5-level classification faculty (none is being designed here), `ValidationOutcome.ESCALATE` is sufficient basis for A5's own judgment to conclude the condition does not fit its closed event model. The audit record must show this as A5's determination informed by A2's signal — not A2's outcome relabeled — preserving §10's conceptual separation even though today's practical trigger condition and resulting label coincide. |

### 3.3 Open question: `WITHHELD`

Not resolved here — carried forward for G1 and Council, per this
repository's own `G0-design.md`/`G1-review.md` precedent of naming
unresolved questions rather than silently closing them.

Two candidate treatments, presented without a design recommendation between
them:

- **(a) Treat as a fourth, pre-PLANNER-OUTCOME procedural state**, outside
  the closed three-outcome vocabulary — consistent with it also being
  outside the AUTHORITY-gating rule. Record via `RECORD` only. Argument
  for: §9's definitions require either a positive "action warranted"
  determination or a positive "no action warranted" determination —
  `WITHHELD`'s "cannot yet tell, retry next cycle" state is neither.
- **(b) Treat as `NO_ACTION_WARRANTED`** on the reasoning that, for *this*
  cycle specifically, no action is in fact being taken, regardless of why.
  Argument against: §9 defines `NO_ACTION_WARRANTED` as "the event is
  recognized and evaluated" — `UNKNOWN` eligibility is precisely a case
  where evaluation could *not* conclude, which is a different epistemic
  state than a completed evaluation that happens to warrant no action.

## 4. Response-mapping legs (mandatory, already fully specified by §11 — nothing invented here)

- `NO_ACTION_WARRANTED → RECORD` (mandatory). §28 already requires every
  consequential decision, including "no action warranted," to leave
  reconstructible evidence.
- `ESCALATE_UNDEFINED → RECORD + ESCALATE` (both mandatory). §9's own
  definition of the outcome ("cannot safely be resolved... within the
  closed A5 event model") already requires escalation; this is not an
  additional design choice.
- `PROPOSE_ACTION → RECORD + RECOVER` — **STUB ONLY, not resolved here.**
  `RECOVER` binds to A4's existing recovery machinery (§10, §21), and §23
  names the recovery-admission cumulative-state persistence gap as "an
  explicit, named, blocking dependency for A5's unattended continuous-
  operation claim" — not generic future work. Decision D commissioned the
  A4-side fix but no G0 exists for it yet. Specifying this leg fully now
  would require either silently assuming Decision D's unstarted outcome, or
  inventing around the named gap — both forbidden by §14. This leg is
  named here as a seam whose correctness is contingent on Decision D's own
  G0/G2, and is deferred pending that work.

## 5. `EXECUTE VIA MISSIONRUNNER` — confirmation, not design

§17 is explicit: `MissionRunner.run_step()` is consumed as "a single,
opaque, already-governed execution primitive," and its internal gate
ordering "is not this contract's concern." Nothing here redesigns any part
of `MissionRunner`. This document's only job at this stage is confirming
that a `PROPOSE_ACTION` cycle's committed `Plan` can be translated into a
`MissionRunner`-consumable step shape using the *existing, unmodified*
translation this repository already built and tested for exactly this
purpose: `core.coordinator.translate_plan_to_steps()`
(`core/coordinator.py:162-255`), which the M7 campaign already reviewed and
ratified for converting `PlanStep` objects into dispatchable step
dictionaries. **Recommendation: the continuous loop's EXECUTE step reuses
`translate_plan_to_steps()` unmodified, not a second translation function.**
This is the same reuse-over-reinvention pattern §2 above applies to
AUTHORITY.

## 6. `OBSERVE RESULT` / continuous-cycle driver / restart-recovery

Not designed here. These depend on how the campaign-identity architectural
question resolves and on how §3.3's open question is settled — sequencing
either before this is decided risks rework. Named as the next design
increment after this one, not attempted here.

## 7. Rejected alternatives

- **Reimplementing A2's planning/validation logic inside a new A5-owned
  module**, rather than calling `run_planning_cycle()` directly. Rejected:
  this repository's established discipline (`core/eligibility_streak.py`
  reusing `CampaignStateStore`, `core/a5_gate.py` reusing `DecisionLedger`)
  is compose-with, never reimplement, existing reviewed primitives; A2's
  own machinery is already reviewed and ratified.
- **Routing the continuous loop through `core.coordinator.run_coordinator_cycle()`**
  — see §2 for the full reasoning against this.
- **Silently mapping `ValidationOutcome.ESCALATE` directly to
  `ESCALATE_UNDEFINED` without the "A5's own judgment" framing.** Rejected
  outright: §10's text explicitly forbids this exact simplification.

## 8. Unresolved questions carried forward

1. §3.3 — `WITHHELD`'s planner-outcome status (or lack of one).
2. Whether `core.coordinator.py` itself should eventually be extended to
   serve as the continuous loop's AUTHORITY step (rather than the loop
   calling `run_planning_cycle()` independently, per §2's recommendation),
   if a future need to unify the external-handoff and continuous-operation
   code paths emerges. Not resolved here; §2's recommendation is for the
   current, disjoint-purposes state of both components.
3. The `PROPOSE_ACTION → RECOVER` leg (§4) — fully contingent on Decision
   D's own G0.
4. `OBSERVE RESULT` and continuous-cycle mechanics (§6) — next increment.

## 9. What this document does not do

It does not implement anything. It does not modify `core/a5_gate.py`,
`core/coordinator.py`, `core/planner.py`, `A5_CONTRACT.md`, or any other
production file. It does not constitute G1 review, and carries no
authority until an independent, memory-less reviewer has adversarially
tested it against this document's own §3.2 derivation table (every
`A5GateVerdict` × `ValidationOutcome` combination) and directly checked
§2's `coordinator.py`-reconciliation claim against the real code. It does
not authorize G2 implementation even if G1 returns PASS — per §32/§34,
human Council authorization remains separately required.
