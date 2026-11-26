# A5 Readiness Review (`A5_CONTRACT.md` §30)

**Status: this review does NOT authorize implementation.** Per the contract's own §31
("A5 implementation is a future, separately authorized campaign. The existence of this
contract does NOT authorize implementation... No implementation occurs as part of this
contract") and §30 itself ("This contract does NOT perform the readiness review. The readiness
review is a separate operation"), this document is that separate operation, performed once,
against the actual repository at the HEAD noted below — not a second contract, not an
implementation plan, and not itself sufficient for Council to authorize any Worker task.

**Performed:** 2026-09-14, as a required prerequisite named in Council's ruling on F-041's G0
design (`HANDOVER.md` SS135), which found this review "never yet performed anywhere in this
repository" despite being required by §30 "before implementation begins."

**Method:** read `A5_CONTRACT.md` in full (all 35 sections); cross-checked each of the 14
required points against the actual current repository state (source files, test results,
governance records) rather than trusting the contract's own prose alone.

## Summary

| # | Requirement | Disposition |
|---|---|---|
| 1 | `A5_CONTRACT.md` exists and is committed | **SATISFIED** |
| 2 | A0–A4 dependencies correctly identified | **SATISFIED** |
| 3 | No frozen milestone silently redefined | **SATISFIED** |
| 4 | Every A5-required primitive has an identifiable dependency or explicit gap | **SATISFIED** |
| 5 | Event classes closed and explicit | **SATISFIED** (content authorship separately reserved, disclosed) |
| 6 | Planner outcomes closed and explicit | **SATISFIED** |
| 7 | Response categories closed and explicit, distinct from outcomes | **SATISFIED** |
| 8 | Authority boundaries explicit | **SATISFIED** |
| 9 | `UNKNOWN` semantics explicit | **SATISFIED** |
| 10 | Persistence/idempotency requirements explicit | **SATISFIED** (with named, disclosed blocking gaps) |
| 11 | Stop/termination conditions explicit | **SATISFIED** |
| 12 | Evidence requirements testable | **SATISFIED, scoped** (testable only for what's actually implemented — §6 driver) |
| 13 | No requirement assumes authority that doesn't exist | **SATISFIED** |
| 14 | No requirement silently depends on an unimplemented capability | **SATISFIED** |

**13 of 14 clean; 1 (point 10) satisfied with named, already-tracked, blocking gaps disclosed
in the contract itself, not newly found here. Zero points found unsatisfied. Zero silent
redefinitions, silent gaps, or silent authority assumptions found anywhere in the contract
text against the actual repository.**

## Detail

### 1. `A5_CONTRACT.md` exists and is committed — SATISFIED

Introduced in commit `4efea25` ("a5: add canonical bounded autonomy contract"), authored
against the frozen A4 checkpoint `47bb44b0` (§1). Present and unmodified in substance at the
current HEAD (only this readiness review and F-041's G0-design work have touched the repo
since; neither edits `A5_CONTRACT.md` itself).

### 2. A0–A4 dependencies correctly identified — SATISFIED

§5 identifies A0 (`core/decision_ledger.py`), A1 (`core/objective_selector.py` +
`core/a5_gate.py`), A2 (`core/planner.py`), A4 (recovery/uncertainty handling) as composed by
A5, and states as "a verified repository fact, not a wording choice" that A3
(`core/executor.py`) is NOT composed by A5 — confirmed independently during this campaign's
Phase 1 investigation (zero imports of `core.executor` anywhere in
`coordinator.py`/`continuous_cycle.py`/`route_entrypoint.py`/`mission_runner.py`). No other
document in this repository contradicts this framing.

### 3. No frozen milestone silently redefined — SATISFIED

Checked the one candidate this session's own work raised: Council's F-045 ruling, clarifying
that "cycle" in §11's Persists rule means one outer `run_one_continuous_cycle()` invocation.
This is not a redefinition — §11's own text (lines 444-466) was genuinely compatible with two
readings before Council's ruling; F-045 closed a real ambiguity via an explicit Council
decision, on the record (`HANDOVER.md` SS130), not a silent implementer choice. F-041's own G0
design (still unimplemented, `WAITING_FOR_INDEPENDENT_REVIEW`→now Council-conditionally-approved
pending prerequisites) proposes an additive function and does not redefine any existing
behavior, milestone, or frozen contract text.

### 4. Every A5-required primitive has an identifiable dependency or explicit gap — SATISFIED

Cross-checked against actual modules: `core/objective_selector.py` (A1 selection),
`core/a5_gate.py` (A1 eligibility gate), `core/campaign_state.py`/`core/eligibility_streak.py`
(durable state), `core/decision_ledger.py` (A0), `core/coordinator.py`/`core/continuous_cycle.py`
(the one authorized A5 driver), `core/planner.py` (A2) all exist and are real, tested code.
Where a primitive the contract discusses has no corresponding implementation yet (planner-
outcome/response-category/event-class *code-level enums*; the recovery-admission persistence
mechanism), the contract itself names the gap explicitly (§23's "explicit, named, blocking
dependency" language for recovery-admission persistence; §31's "implementation is a future,
separately authorized campaign" for the rest) — point 4 requires an identifiable dependency
**or** explicit gap, and every checked primitive has one or the other. No silent omission found.

### 5. Event classes closed and explicit — SATISFIED

§7 defines a fixed, closed set with a mandatory `ESCALATE_UNDEFINED` fallback for anything
outside it, explicit fields required per class (identity, observable inputs, eligibility
conditions, permitted responses, termination/escalation behavior), and an explicit rule for
multiple-class matches (resolves to `PARK`/`ESCALATE_UNDEFINED`, never a silently invented
precedence). Taxonomy *content* authorship is separately, explicitly reserved to the human
principal under §14 ("undelegated value judgment") — not implemented here, and not silently
assumed: `core/event_taxonomy_checker.py` already exists, Council-authorized
(`JARVIS-A5-CAMPAIGN-CR-015-DEC-1`), as a content-neutral shape validator for a future
human-authored submission, explicitly never populating `event_classes` itself. This is a
disclosed, deliberate split between contract-level closure (satisfied now) and content
authorship (reserved, not yet exercised) — not a readiness gap.

### 6. Planner outcomes closed and explicit — SATISFIED

§9: exactly three (`PROPOSE_ACTION`, `NO_ACTION_WARRANTED`, `ESCALATE_UNDEFINED`), each defined,
explicit "no additional planner outcomes may be invented at runtime." `PROPOSE_ACTION`'s own
definition explicitly denies the planner's self-report any authority ("carries no independent
weight... the authoritative determination... is made independently... never by trusting the
planner's self-report") — a strong, explicit anti-self-authorization statement matching §12/§13.
No corresponding code enum exists yet, consistent with no full A5 planner implementation being
authorized (§31) — not a contract-explicitness gap.

### 7. Response categories closed and explicit, distinct from planner outcomes — SATISFIED

§10: exactly four (`RECOVER`, `NOTIFY`, `RECORD`, `ESCALATE`), each defined. §10 goes further
than the bare requirement, explicitly disambiguating three separately-scoped "escalate"-shaped
concepts (the `ESCALATE` response category; the `ESCALATE_UNDEFINED` planner outcome; A2's own
pre-existing `ValidationOutcome.ESCALATE`) with an explicit rule for how they interact without
ever being conflated or silently renamed — this is exactly the kind of clarity point 7 requires,
independently verified against `core/planner.py`'s actual `ValidationOutcome` enum, which the
contract correctly describes as A2's own, pre-existing, not to be modified.

### 8. Authority boundaries explicit — SATISFIED

§6 (central invariant: authority comes from outside the loop, the loop consumes it, never
creates it), §12 (explicit list of nine things A5 must not self-authorize), §13 (explicit list
of nine things A5 must not self-modify, including its own contract). Matches this campaign's own
Phase 1 structural findings: `AuthorityEnvelope` (`core/planner.py`) is a frozen dataclass with
no mutator API anywhere; zero self-authorization/autonomy-escalation code paths found across the
entire A0-A5 pipeline. Still true at current HEAD — nothing in this session's work (F-041's
design, this review) touches `core/planner.py` or any authority-envelope code.

### 9. `UNKNOWN` semantics explicit — SATISFIED

§20: `UNKNOWN` is first-class, must never silently collapse to `SUCCESS` or `FAILURE`, with
exactly one narrowly-scoped, independently-verified exception (RecoveryGuard's internal
admission bookkeeping, which the contract itself proves via a cited existing test rather than
asserting) — and an explicit instruction that this one exception must not be extended by analogy
elsewhere. This is a model instance of how to disclose a narrow exception without weakening the
general rule.

### 10. Persistence/idempotency requirements explicit — SATISFIED, with named blocking gaps

§23/§24 are unusually explicit and thorough, and this is exactly why this point still merits
"satisfied" despite real gaps existing: the gaps are not silent. Two named, explicit, currently-
blocking dependencies for full A5 unattended operation: (a) `RecoveryAuthorizer`'s blast-radius
window has no persistence path at all (in-memory only; a fresh runtime is constructed per
`/route` step invocation) — §23 states this is "recorded here as an explicit, named, blocking
dependency for A5's unattended continuous-operation claim — not generic future work"; (b) the
`core/eligibility_streak.py` mechanism's verified properties explicitly exclude exactly-once
logical-cycle ownership across genuinely concurrent independent loops, and its `objective_id`-
only scoping safety depends on a shared-lifecycle invariant between `DecisionLedger` and
`CampaignStateStore` that is "required... not yet code-enforced." Both gaps are pre-existing,
independently reconfirmed by this campaign's Phase 1 investigation, not newly found here. They
block *full* A5 unattended operation, not the narrow, already-authorized §6 driver F-041's
design targets — F-041 does not touch either gap and does not need to.

### 11. Stop/termination conditions explicit — SATISFIED

§26 lists ten required stop conditions. Cross-checked against `core/continuous_cycle.py`'s
actual `CycleOutcome` enum and control flow: kill-switch activation maps to `PREFLIGHT_REFUSED`
(pre-mission) or an uncaught, deliberately-propagated `core.safety.SystemHalted` exception
(mid-mission, matching `route_entrypoint.run_one_step()`'s own documented behavior exactly, per
`CycleOutcome`'s own docstring); authority revocation and unrecoverable dependency failure
(persistent `UNKNOWN`) map to `STOPPED`, per §11/§15's re-verification mechanism; safety failure,
undefined event, and campaign completion each have corresponding outcomes or defer to
`MissionRunner`'s own gates. §26 explicitly states "continuation is not permitted when a stop
condition is active" — matches the code's actual terminal-outcome handling
(`_TERMINAL_OUTCOMES` in `continuous_cycle.py`).

### 12. Evidence requirements testable — SATISFIED, scoped to what's implemented

§28/§29 specify clear, in-principle-testable requirements (reconstruct what was observed, what
authority applied, what outcome resulted, why the loop continued/stopped/escalated). Today,
this is genuinely testable and tested only for the one authorized, implemented slice — the §6
continuous-cycle driver — which this campaign's Phase 1 investigation confirmed has 131-148
directly relevant tests passing, including real crash/restart and real concurrency evidence.
For the rest of A5 (full planner/event-taxonomy/response-category implementation), evidence
requirements are specified but not yet exercised, because the corresponding implementation does
not exist — an honest scoping, not an overclaim, and consistent with §31's own framing.

### 13. No requirement assumes authority that doesn't exist — SATISFIED

Every authority boundary the contract names (H0's five gates, A1's claim permanence, A2's
planning delegation, A4's recovery envelope) corresponds to real, already-implemented,
already-governed code this campaign's Phase 1 investigation directly verified — the contract
does not invent an authority source that isn't real.

### 14. No requirement silently depends on an unimplemented capability — SATISFIED

Every unimplemented-capability dependency this review found (recovery-admission persistence;
cross-loop streak dedup; the `DecisionLedger`/`CampaignStateStore` shared-lifecycle invariant;
full planner/taxonomy implementation itself) is named explicitly in the contract's own text,
with its own subsection and reasoning — none were found silently assumed or omitted.

## Conclusion

`A5_CONTRACT.md` passes this readiness review: internally coherent, honestly scoped against the
actual repository, with every real gap explicitly disclosed rather than silently assumed away.
**This review does not authorize A5 implementation, F-041's implementation, or any other
Worker task** — per §31, that requires its own, separate Council authorization, which this
document does not constitute and does not presume to substitute for.
