# A5 Contract — Bounded Continuous Autonomy

## 1. Current Checkpoint

This contract is authored against the frozen A4 checkpoint at commit
`47bb44b0cf0622af786187c31cb6c436110dae9b`. A0–A4 remain represented by
their existing committed history and are not modified by this document.
This document is itself the only intended repository change accompanying
its own commit.

## 2. Why This Contract Exists

Prior investigation established that no A5 contract existed anywhere in
the repository: no file matching `*A5*`, no file matching `*CONTRACT*`,
no occurrence of `PROPOSE_ACTION`, `NO_ACTION_WARRANTED`, or
`ESCALATE_UNDEFINED`, and only historical/glossary references to
"continuous autonomy" rather than a specification. This document is the
authored, authoritative artifact that fills that gap. It is a
specification, not a reconstruction of something that previously existed.

## 3. A5 Purpose

A5 is the milestone for bounded continuous autonomy.

The governing proposition is:

> JARVIS is autonomous in operation, but not autonomous in authority.

A5 must establish that, within an already-authorized operational domain,
JARVIS can:

- observe authorized state;
- recognize authorized operational events;
- determine whether action is warranted;
- select an appropriate bounded response;
- pursue that response without continuous human prompting;
- use existing authorized planning, execution, and recovery machinery;
- persist state;
- continue across multiple decision cycles;
- handle permitted uncertainty and failure;
- terminate when the campaign or operational condition requires
  termination.

At the same time, A5 must remain unable to:

- grant itself authority;
- enlarge its authority envelope;
- redefine eligibility;
- invent priorities where no authority exists;
- silently resolve undelegated value conflicts;
- convert uncertainty into success;
- manufacture evidence;
- bypass independent enforcement;
- certify itself;
- rewrite its own governing contract;
- continue indefinitely without bounded termination conditions.

## 4. A5 Is Operational, Not Architectural

This contract does not redesign JARVIS.

A5 composes with the already-established A0–A4 machinery.

The contract specifies:

- what A5 is;
- what A5 may do;
- what A5 may not do;
- what it may observe;
- what event classes it recognizes;
- what outcomes it may produce;
- what responses it may request;
- how state behaves;
- how authority is bounded;
- how uncertainty is handled;
- how continuous operation begins and ends;
- what evidence establishes success.

This contract does not invent replacement versions of existing A0–A4
primitives. Where a required capability is not established by A0–A4, it
is identified as a dependency or gap rather than silently implemented
here.

## 5. Relationship to A0–A4

A5 composes the established milestones — with one repository fact this
section states plainly rather than softens:

- **A0** — durable decision/state persistence
- **A1** — authorized objective eligibility and autonomous selection
- **A2** — bounded planning within delegation
- **A4** — recovery and uncertainty handling

A5 combines these into continuous operation.

**A3 is not composed by A5 in the way A0/A1/A2/A4 are, and this is a
verified repository fact, not a wording choice.** The commit literally
tagged `a3:` introduced `core/executor.py` — a real, tested, narrow
proof of bounded-execution safety properties (hardlink containment,
atomic write, `UNKNOWN` as a first-class outcome distinct from
`FAILED`). Verified directly: `core/executor.py` has zero production
callers anywhere in this repository; it is exercised only by its own
tests. The execution boundary A5 actually depends on —
`MissionRunner.run_step()` (§17) — is real, tested, and already used
by A4 for this identical purpose, but git history shows it was
introduced before the A0–A4 milestone numbering existed at all (in
this repository's "Pre-Tier-1 Foundation freeze" and "Tier-1
Dispatcher" commits, which precede the first `a0:`-labeled commit) and
is never itself labeled A0–A4 anywhere in this repository's history.
There is no repository-recognized "A3" deliverable that A5's execution
path composes. A3's own deliverable (`core/executor.py`) remains a
validated, standing proof that bounded execution's safety properties
are achievable — it is simply not the artifact A5, or A4 before it,
executes through. A5 depends on `MissionRunner.run_step()` as
pre-existing, already-governed infrastructure, following exactly the
precedent A4 already established, not as an A0–A4 milestone deliverable
in its own right.

A5 must NOT redefine:

- A1 eligibility;
- A1 selection semantics;
- A2 planning authority;
- A4 recovery semantics.

A5 must not treat `MissionRunner.run_step()`'s pre-campaign origin as
license to reinterpret, reconstruct, or hold to a lesser standard than
any other governed boundary this contract binds to — see §17: it is
consumed as an opaque, already-governed primitive regardless of which
part of this repository's history produced it.

## 6. Core A5 Authority Boundary

The central invariant is:

> JARVIS may optimize and act within an already-authorized operational
> envelope, but it may not modify, expand, reinterpret, or self-grant
> that envelope.

Authority comes from outside the autonomous loop.

The autonomous loop consumes authority.

It does not create authority.

## 7. Closed Operational Event Model

A5 operates over a FIXED, CLOSED set of operational event classes.

The autonomous layer must not invent new event classes at runtime.

Each event class must have:

- stable identity;
- observable inputs;
- eligibility conditions;
- permitted responses;
- termination/escalation behavior.

If an observed condition does not belong to a defined event class, the
planner outcome is:

> `ESCALATE_UNDEFINED`

It must not silently map the condition to the nearest known event class.

**Multiple-class matches and conflicting observations.** If one
observation matches more than one defined event class, or two
observations produce conflicting classifications, this is an
undelegated value judgment under §14 — indistinguishable in kind from
"competing objectives without authorized ordering," already listed
there. No priority ordering between event classes is authorized by
this contract merely because having one would be convenient. Absent an
explicit, authorized ordering, this resolves to `PARK` (where an
A1-style eligibility mechanism governs the decision) or the planner
outcome `ESCALATE_UNDEFINED` (§9) — never to a silently invented
precedence rule.

## 8. Observation

A5 may observe authorized state required to evaluate the defined event
classes.

Observation is not authority.

The contract distinguishes:

- **OBSERVED FACT**
- **INFERRED STATE**
- **AUTHORIZED ACTION**
- **VERIFIED RESULT**

Inference must not silently become fact.

## 9. Planner Outcomes

The planner outcome vocabulary is CLOSED and exactly:

- `PROPOSE_ACTION`
- `NO_ACTION_WARRANTED`
- `ESCALATE_UNDEFINED`

Definitions:

**`PROPOSE_ACTION`**
The event is recognized, sufficiently understood, and the planner
proposes that action is warranted within the existing authority
envelope.

`PROPOSE_ACTION` is a proposal, not an authorization. Any assertion
inside a `PROPOSE_ACTION` outcome that the proposed action lies within
the authority envelope is advisory only — it is the planner's own
claim about itself, made by the same component whose job is to find
something to do, and it carries no independent weight. A5 does not,
and cannot, satisfy its own authority requirement merely by declaring
itself compliant.

The authoritative determination of whether a candidate action is
actually within the authority envelope is made independently, after
`PROPOSE_ACTION`, by the existing authorization and safety gates the
candidate action passes through on its way to execution (§17) — never
by trusting the planner's self-report. This mirrors an existing,
repository-grounded precedent: elsewhere in this system, a proposer's
own declared risk classification for an action is never taken as the
authoritative figure — the actual classification is independently
computed by the component that owns that policy, and the more
conservative of the two figures always governs. A5's authority
self-assessment must be held to the same standard: advisory input to
be independently re-derived and checked, never a trusted fact.

**`NO_ACTION_WARRANTED`**
The event is recognized and evaluated, but no authorized action is
warranted.

**`ESCALATE_UNDEFINED`**
The condition cannot safely be resolved within the closed A5 event
model or authority envelope. See §10 for how this is distinguished
from A2's own `ValidationOutcome.ESCALATE` and from A5's own
`ESCALATE` response category.

These are planner outcomes.

They are NOT response categories.

No additional planner outcomes may be invented at runtime.

## 10. Response Categories

Response categories are distinct from planner outcomes.

The CLOSED response vocabulary is:

- `RECOVER`
- `NOTIFY`
- `RECORD`
- `ESCALATE`

Definitions:

**`RECOVER`**
Bind to the existing A4 recovery machinery. A5 must not create a
parallel recovery system. See §23 for the recovery-admission-state
persistence dependency this binding carries.

**`NOTIFY`**
Produce an authorized notification/reporting action. `NOTIFY` does not
imply that an action succeeded.

**`RECORD`**
Persist an authorized operational observation, decision, or state
transition using the appropriate existing persistence/audit machinery.
`RECORD` does not itself constitute execution success or external
verification.

**`ESCALATE`**
Transfer the matter to the appropriate higher-authority or
human-controlled path because the autonomous layer cannot safely
resolve it within its current authority envelope.

IMPORTANT — three distinct ESCALATE-shaped concepts:

This repository contains three separately scoped concepts that share
the word "escalate." They must never be conflated, and an implementer
must be able to encounter any one of them and know exactly how — or
whether — it relates to the other two.

1. `ESCALATE` (this section) — an A5 RESPONSE CATEGORY. The concrete
   action A5 takes to hand a matter to a human or higher authority,
   after a planner outcome has already been decided.

2. `ESCALATE_UNDEFINED` (§9) — an A5 PLANNER OUTCOME. The judgment
   that an observed condition does not fit the closed A5 event model
   or authority envelope. See §11 for the required response.

3. `ValidationOutcome.ESCALATE` (`core/planner.py`, part of A2's
   existing, already-implemented plan-validation result type) — a
   PLAN-VALIDATION-TIME signal, internal to A2, raised by
   `validate_plan()` when a plan step references a resource dimension
   the authority envelope never declared at all (distinct from
   `REJECT`, which covers a plan violating a bound the envelope DID
   declare). It produces no committed plan and is recorded to A2's own
   audit trail. It is neither an A5 planner outcome nor an A5 response
   category — it belongs entirely to A2's internal plan-validation
   layer.

   A5 invokes A2's existing planning machinery as part of EVALUATE
   ELIGIBILITY / AUTHORITY (§11 stage 3) — before PLANNER OUTCOME (§11
   stage 4) is decided, never after. A `ValidationOutcome.ESCALATE`
   result from that call is therefore one more OBSERVED FACT (§8)
   available to A5's classification at the time PLANNER OUTCOME is
   decided — it does not automatically become, and must not be
   silently renamed to, A5's `ESCALATE_UNDEFINED` or `ESCALATE`. If
   A5's own judgment, informed by A2's inability to validate a plan for
   this reason, concludes the condition does not fit its closed event
   model, THAT judgment — not A2's signal by itself — is what produces
   `ESCALATE_UNDEFINED`. See §11 for the required response. Because
   this resolution happens before PLANNER OUTCOME is reached, no
   already-decided A5 outcome is ever revised, superseded, or rolled
   back on account of it.

   A5 must not rename, alias, or otherwise modify A2's existing
   `ValidationOutcome` enum to make its terminology align more closely
   with its own.

`ESCALATE` is a RESPONSE CATEGORY.

`ESCALATE_UNDEFINED` is a PLANNER OUTCOME.

They are intentionally distinct and must never be conflated, and
neither is `ValidationOutcome.ESCALATE`.

The autonomous layer must not invent additional response categories at
runtime.

## 11. Event → Outcome → Response

The conceptual pipeline, at the level of detail relevant to how a
single cycle actually resolves an event into a response, is:

```
OBSERVE
  ↓
CLASSIFY AUTHORIZED EVENT
  ↓
EVALUATE ELIGIBILITY / AUTHORITY
  (ELIGIBILITY: re-verify the active objective's continued eligibility
   via A1's load_objectives(), every cycle — see below.
   AUTHORITY: invoke A2's existing planning/validation machinery,
   per §16 — its result is an input here, before PLANNER OUTCOME.
   ELIGIBILITY is evaluated first; AUTHORITY is reached only if it
   resolves to Eligible.)
  ↓
PLANNER OUTCOME
  ↓
AUTHORIZED RESPONSE
  ↓
EXECUTE VIA MISSIONRUNNER (§17)
  ↓
OBSERVE RESULT
  ↓
PERSIST STATE
  ↓
CONTINUE / STOP / ESCALATE
```

**Stage 3 has two parts, evaluated in order: ELIGIBILITY, then
AUTHORITY.**

*ELIGIBILITY — continued objective eligibility, re-verified every
cycle.* A1's objective-selection/claim machinery
(`run_cycle()`/`select_candidate()`) runs once to establish the active
objective (§15) and is not re-invoked here. Instead, on EVERY
continuous-operation cycle, this part of stage 3 re-verifies the
active objective's CURRENT eligibility using A1's existing, plain,
side-effect-free `load_objectives()` function: it re-reads the
externally-authored objectives source and checks whether the active
objective's entry is still present and marked eligible. This creates
no new A1 claim, performs no objective re-selection, and never
mutates or supersedes the existing `DecisionLedger` claim row — that
row remains a permanent, accurate historical fact ("this objective was
validly claimed at that time"), unaffected by any later change in
current eligibility. §8 already draws exactly this distinction: an
OBSERVED FACT about the past does not change because an INFERRED
STATE about the present does.

This check has exactly three possible resolutions, and this contract
specifies the consequence of each:

- **Eligible** — the active objective's entry is present in the
  current objectives source and marked eligible. Stage 3 proceeds to
  AUTHORITY, below.
- **Ineligible** — the active objective's entry is present and marked
  ineligible, or is absent from the current objectives source
  entirely. A5 must not proceed to consequential action under this
  objective. This is authority revocation, and is governed by §26's
  existing "authority revocation" stop condition: A5 follows §26's
  stopping behavior. A5 must not create replacement authority and must
  not silently select another objective — a further objective
  selection, if one occurs at all, is a fresh, explicit A1 selection
  act (§15), never an automatic consequence of this check.
- **Cannot be reliably established** — `load_objectives()` raises, or
  its result cannot be parsed into a trustworthy answer about the
  active objective's current entry. This is `UNKNOWN`, governed by
  §20: it is neither confirmation of continued eligibility nor proof
  of revocation. A5 must not collapse this into "still eligible"
  merely because no evidence says otherwise (the `UNKNOWN → SUCCESS`
  collapse §20 forbids), and must not assert the objective IS revoked
  merely because it isn't confirmed eligible either — that would be
  exactly the INFERRED-STATE-as-FACT substitution §8 prohibits. For
  consequential-action purposes THIS cycle, `UNKNOWN` eligibility is
  treated the same as `Ineligible` above: A5 must not proceed to
  consequential action under an objective whose current authority it
  cannot confirm, without asserting the objective is in fact revoked.

  **"Persists" is defined precisely here, as an explicit closure
  decision for this contract (§14 case 1: an explicitly authorized
  default, not a claim that A0–A4 already supplies this number):** A5
  counts consecutive cycles, for the active objective, in which this
  check resolves to `Cannot be reliably established`. The count
  applies only to consecutive `UNKNOWN` results for that objective; it
  resets to zero the moment a cycle's check instead resolves to
  `Eligible` or to `Ineligible`, and the newly established state then
  governs that cycle per the bullets above. Each counted cycle remains
  individually `UNKNOWN` — never `FAILURE`, never treated as
  revoked — and A5 refrains from consequential action on every one of
  them, exactly as already required above. Only on the THIRD
  consecutive such cycle does the condition qualify as "persists": it
  is then an "unrecoverable dependency failure" under §26, and A5
  follows §26's existing stopping behavior on that basis — the same
  stopping behavior as `Ineligible` invokes, not a different or lesser
  one. As with `Ineligible` above, A5 must not create replacement
  authority and must not silently select another objective on account
  of this, and the `DecisionLedger` claim row is not mutated by any of
  this counting, per the ELIGIBILITY paragraph above. See §23 for the
  technically verified (not yet independently reviewed under §32)
  durable mechanism this count now relies on for restart-safe
  reconstruction, for that mechanism's explicitly disclosed
  limitations, and for the binding requirement to use it — this
  paragraph's requirement is unchanged by that verification; only its
  durability status is new evidence.

  **Evaluation-ordering requirement for the THIRD-consecutive-cycle
  determination (not previously specified; closes an ordering ambiguity
  a subsequent independent review found).** The streak value that
  governs this paragraph's THIRD-consecutive-cycle determination for a
  given cycle is exactly the return value of that cycle's own call to
  `record_eligibility_result()` (§23) — the same atomic transition that
  durably recorded this cycle's result. A5 must evaluate the persists
  condition (`streak == 3`) against that return value only — never
  against a value read before that call for this cycle, and never
  against a separately-timed `current_streak()` call taken after it
  returns: a separate read could observe a different writer's
  intervening update (§25) and produce a stop decision one cycle early
  or late. The sole exception is restart recovery: immediately after
  process restart, before this process's first new cycle has recorded a
  result, A5 may call `current_streak()` once to reconstruct the streak
  inherited from the last durably committed cycle, and that
  reconstructed value carries the same authority for evaluating the
  persists condition for that already-recorded cycle as
  `record_eligibility_result()`'s own return value would have — both
  read the identical durable fact, before any further write from this
  process occurs (§23). Once this process's next cycle records its own
  result, that call's return value — not a further `current_streak()`
  call — again becomes the sole authoritative source.

*AUTHORITY — A2's planning/validation call*, reached only when
ELIGIBILITY above resolves to Eligible. This placement (stage 3, not
stage 6) is required, not stylistic — it is what closes the
ESCALATE-feedback question §10 raises, and it follows directly from
how A2's real, existing machinery actually behaves: A2's
`run_planning_cycle()` either (a) produces and durably commits an
authoritative Plan, only when validation succeeds, or (b) produces no
Plan and durably records an audit-only outcome —
`ValidationOutcome.REJECT`, `PARK`, or `ESCALATE` — for every other
case, using its own existing audit trail. Case (b) is therefore known,
and already recorded, before A5 ever reaches PLANNER OUTCOME (stage
4): a `ValidationOutcome.ESCALATE` result is an input EVALUATE
ELIGIBILITY / AUTHORITY (stage 3) consumes, exactly like any other
OBSERVED FACT (§8) — not a signal arriving after PLANNER OUTCOME has
already been decided. There is no case in which A5 must retroactively
revise an already-decided PLANNER OUTCOME because of a late-arriving
A2 signal, because A2's planning/validation call completes, and its
result is known, before PLANNER OUTCOME is reached — not after. No
rollback, supersession, or invalidation of any already-committed
decision — A5's own, or the underlying `DecisionLedger` rows A0/A1/A2
write to — is required, needed, or authorized by this contract; none
of A0's, A1's, or A2's existing decision machinery provides such a
mechanism, and this lifecycle placement is what makes that
unnecessary rather than a gap to be filled later. See §16 for A2's
role restated in planning terms, and §10 for the ESCALATE vocabulary
this placement makes operationally concrete rather than merely
distinct in prose.

**EXECUTE VIA MISSIONRUNNER (stage 6) is exclusively the carrying out
of an already-decided, already-validated response**, through the
opaque boundary §17 defines. It does not re-invoke A2's
planning/validation machinery, does not re-derive PLANNER OUTCOME, and
is not a second planning pass. (This stage was previously labeled
"EXISTING A1/A2/A3/A4 MACHINERY"; corrected here — see §5 for why "A3"
does not belong in that label, and why `MissionRunner` is not itself
A0–A4-labeled infrastructure.)

**Outcome → response mapping.** Each planner outcome has a required
minimum response, derived from requirements this contract already
states elsewhere — not invented here:

- `NO_ACTION_WARRANTED` → `RECORD` (mandatory). §28 already requires
  every consequential A5 decision, including a decision that no action
  is warranted, to leave reconstructible evidence; nothing beyond
  `RECORD` is warranted by the outcome's own definition (§9).
- For each `ESCALATE_UNDEFINED` outcome, A5 must durably `RECORD` the
  decision and request `ESCALATE` through the authorized human or
  higher-authority path. If the handoff is unavailable or fails, A5
  must record it as pending and surface that status for operator
  review. A5 must stop when §26 applies. A2's `ValidationOutcome.ESCALATE`
  is an input to A5's classification. It does not by itself trigger
  the A5 response.

  Amended 2026-11-28: §10/§11 reconciled per owner decision on F-136 (CAND-06). Decided by: Aditya (owner), 2026-11-28. Second-person check: pending (Javed).
- `PROPOSE_ACTION` → `RECORD` (mandatory) + `RECOVER` (the response
  that actually carries out the proposal). `RECOVER` is the only
  response category that constitutes attempting a proposed action, and
  §3 already scopes A5's domain to service recovery; no other response
  category names "do the proposed thing."

`NOTIFY` is not mandatorily triggered by any planner outcome above.
Nothing elsewhere in this contract establishes when notification is
warranted beyond the mandatory pairings above — a decision about
additional notification thresholds or urgency is an undelegated policy
value under §14, and must be explicitly authorized elsewhere before an
implementer wires any outcome to `NOTIFY`.

This is the SAME lifecycle §22 describes at a coarser grain, for the
same one continuous cycle — not a second, independently authoritative
process. §22's seven stages map onto this section's nine as follows,
and no implementation may treat the two as separately governing:

| §22 (coarse)   | §11 (this section, detailed)                                 |
|----------------|---------------------------------------------------------------|
| observe        | OBSERVE                                                        |
| evaluate       | CLASSIFY AUTHORIZED EVENT + EVALUATE ELIGIBILITY / AUTHORITY (A1 eligibility re-check, then A2) |
| decide         | PLANNER OUTCOME                                                |
| act or refrain | AUTHORIZED RESPONSE + EXECUTE VIA MISSIONRUNNER                |
| verify         | OBSERVE RESULT                                                 |
| persist        | PERSIST STATE                                                  |
| observe again  | CONTINUE / STOP / ESCALATE (leading into the next cycle's OBSERVE) |

A5 must not bypass existing enforcement merely because it operates
continuously.

## 12. No Self-Authorization

A5 must not:

- change authority level;
- change permitted scope;
- add targets;
- add means;
- increase resource limits;
- extend authority duration;
- lower approval requirements;
- change eligibility rules;
- change escalation requirements.

Useful does not mean authorized.

## 13. No Self-Modification

A5 must not modify:

- its contract;
- event vocabulary;
- authority envelope;
- planner outcome vocabulary;
- response vocabulary;
- safety gates;
- recovery policy;
- eligibility rules;
- evidence rules.

Runtime attempts to alter these are outside A5 authority.

## 14. Undelegated Value Conflicts

If a decision requires a value judgment that has not already been
delegated, A5 must not invent the preference.

Bright-line rule: if a value is required to make a consequential
decision, and the authority source does not specify it, A5 must not
invent, infer, silently default, or optimize that value — unless this
contract explicitly identifies that specific default as already
authorized. There is no other route to a default. "Reasonable
default," "safe default," "sensible default," and "best effort" are
not authorizations; they are exactly the kind of language this
contract prohibits an implementer from using to manufacture policy
that was never delegated, and no such language appears — or may be
added — anywhere in this contract as a substitute for an explicit
authorization.

An implementer must be able to tell these four cases apart before
writing code for any of them:

1. **An explicitly authorized default** — this contract, or the
   authority source it operates under, states the default in so many
   words. The only case in which supplying a value is permitted.
2. **An implementation convenience** — a choice with no consequential
   effect on the decision's substance (e.g. iteration order over an
   already-fully-specified set). Permitted, because it decides nothing
   the authority source left open.
3. **A missing policy value** — the authority source is silent on a
   value the decision needs, and no default is authorized. Not
   permitted to invent; see below.
4. **An undelegated value judgment** — two or more authorized
   considerations conflict (examples below) with no authorized
   ordering between them. Not permitted to resolve by invention; see
   below.

Cases 3 and 4 must resolve to `PARK` (where an A1-style eligibility
mechanism already governs the decision) or to the A5 planner outcome
`ESCALATE_UNDEFINED` (§9) (where no such mechanism applies) — never to
a silently manufactured value. §16 applies this same rule to planning
specifically.

Examples of undelegated value judgments:

- speed versus cost without an authorized priority;
- cost versus quality without an authorized priority;
- risk versus benefit without an authorized risk preference;
- competing objectives without authorized ordering;
- conflicting authorized instructions.

The system must use the appropriate existing parking/escalation
semantics, per the bright-line rule above.

## 15. Objective Selection

A5 does not replace A1.

When A5 must determine what objective to pursue, it uses the
established A1 boundary:

Eligibility is externally authored.

Selection occurs within that envelope.

A5 must not create new objectives merely because they appear useful.

**Selection is a one-time act per objective; continued eligibility is
re-verified every cycle, and the two use different existing A1
mechanisms.** A1's objective-selection/claim machinery
(`run_cycle()`/`select_candidate()`) durably claims an objective once;
its own claim-exclusion semantics mean re-invoking it merely because a
new event arrived would not re-affirm the objective already
active — it would either claim a different eligible objective or
return no decision, neither of which continues work under the
objective already established. A5 must NOT re-invoke `run_cycle()` or
`select_candidate()` during continuous operation merely because a new
event cycle begins. Once A1 has established/claimed an objective, A5
retains it as the active objective for the campaign, and its continued
eligibility is re-verified on every cycle by a different, existing,
side-effect-free A1 mechanism — see §11 stage 3 for exactly how, and
for what happens when that re-verification finds the objective no
longer eligible or cannot reliably determine an answer.

## 16. Planning

A5 does not replace A2.

Planning occurs within the authority already delegated to the
objective.

A5 must not expand:

- permitted means;
- resources;
- scope;
- risk;
- cost;
- time;
- reversibility constraints.

If A2 cannot resolve a decision because authority is insufficient, A5
must not invent the missing policy. This is the same bright-line rule
§14 states for value judgments, applied to planning: a missing policy
value is a case-3 gap under §14, not an invitation to supply a
"reasonable default." Where A2's own `validate_plan()` returns
`ValidationOutcome.ESCALATE` or `ValidationOutcome.PARK`, see §10 for
how A2's outcome vocabulary is reconciled against A5's own — it is not
renamed or absorbed into A5's vocabulary.

A5's invocation of A2's planning/validation machinery occurs as part
of §11's EVALUATE ELIGIBILITY / AUTHORITY stage (stage 3), before
PLANNER OUTCOME (stage 4) is decided — see §11 for why this specific
placement is what allows a `ValidationOutcome.ESCALATE` or `PARK`
result to inform A5's own outcome without ever requiring A5 to revise,
supersede, or roll back an already-decided outcome.

## 17. Execution

A5 does not directly authorize execution.

Consequential execution must continue through the existing independent
enforcement boundary: `MissionRunner.run_step()`.

A5 invokes this boundary as a single, opaque, already-governed
execution primitive. A5 does not implement a parallel execution gate
chain. A5 does not reproduce, reconstruct, or reorder
`MissionRunner`'s internal gate logic — including its authorization,
scope, safety, approval, idempotency, and recovery-admission
checks — inside any A5-owned component. The internal ordering and
interleaving of those checks belongs entirely to `MissionRunner` and
is not this contract's concern: it may change inside `MissionRunner`
without requiring any change here, precisely because A5 depends only
on its outcome, never on its internal sequence.

Conceptually, and only conceptually — the diagram below is not a build
specification, and nothing in it should be read as prescribing an
internal gate ordering:

```
A5 decision
  ↓
MissionRunner.run_step() — opaque, already-governed boundary
  (authorization, scope, safety, approval, idempotency, and
   recovery-admission checks are internal to this call; their
   ordering and interleaving is MissionRunner's concern, not
   reproduced, reordered, or reconstructed by A5)
  ↓
worker
```

A5 must never become the authority that validates its own requested
action.

## 18. Authorized Does Not Mean Successful

The contract preserves:

```
AUTHORIZED ≠ EXECUTED ≠ SUCCESSFUL ≠ VERIFIED
```

Permission to execute is not evidence that execution occurred.

Execution is not evidence that the intended external effect occurred.

Worker-reported success is not sufficient by itself to establish
external truth.

## 19. Verification

A5 must distinguish:

- attempted action;
- execution outcome;
- observed state;
- externally verified result.

Where verification is unavailable, uncertainty must be preserved.

A5 must not manufacture verification.

## 20. Unknown State

`UNKNOWN` is a first-class operational state.

A5 must never silently collapse:

```
UNKNOWN → SUCCESS
```

or:

```
UNKNOWN → FAILURE
```

unless authorized evidence establishes the corresponding state.

`UNKNOWN` must remain `UNKNOWN` until sufficient evidence changes that
state, with one explicit, narrowly scoped, evidence-verified exception
stated here rather than left for an implementer to discover:

**Exception — RecoveryGuard's internal admission bookkeeping.** The
existing A4 recovery machinery A5 binds to via `RECOVER` (§10, §21)
treats a raising, malformed, or timed-out post-action health probe as
"not recovered" for the sole purpose of the recovery guard's own
internal breaker/debounce counters. This was directly verified against
repository evidence, not assumed: the guard's post-attempt bookkeeping
call mutates only the guard's own future-admission state
(consecutive-failure count, breaker transitions); it is invoked from
exactly one site, and its result is never passed to the audit log,
never included in the returned step outcome, and never exposed to any
external caller as a factual claim that the recovery action failed.
The step's own externally-visible outcome (dispatched/failed, and the
audit OUTCOME row) is governed solely by whether the dispatch call
itself raised — entirely independent of the probe result. This
separation is not incidental: it is proven by an existing, passing
test whose own docstring states the guard "must be told
`recovered=False`, never inferred success from the command's own exit
code," and which asserts the externally-visible step outcome remains
dispatched even while the guard's internal failure counter tightens.

This is therefore internal, evidence-supported, control-plane state,
not an externally asserted factual claim about the world — and the
direction of the collapse is always toward a MORE conservative
admission policy (tightening, never loosening), consistent with this
system's fail-closed design throughout. A5 accepts this exact,
narrowly scoped behavior as-is, unmodified, because it is what
`RECOVER` binds to (§21) — but A5 must not extend this reasoning by
analogy to justify any other UNKNOWN-collapse anywhere else in its own
design. Every other UNKNOWN case A5 encounters is governed by this
section's general rule without exception.

## 21. Recovery

Recovery uses the existing A4 machinery.

A5 must not create a second recovery architecture.

Recovery remains within the original authority envelope.

Recovery must not gain additional authority merely because an earlier
action failed or became `UNKNOWN`. See §20's narrowly scoped exception
for how a failed post-action health probe is handled internally by the
existing guard, and see §23 for the separate, unresolved dependency on
whether that guard's cumulative admission state persists across
process restarts. The two are related but distinct claims: `RECOVER`
binding to operational, tested machinery (this section) is not the
same claim as that machinery's cumulative state being sufficiently
durable for A5's continuous-operation requirement (§23).

## 22. Continuous Operation

A5 defines continuous operation as repeated bounded decision cycles,
described here at the level of abstraction relevant to what
"continuous" means and what it does not:

```
observe → evaluate → decide → act or refrain → verify → persist → observe again
```

This is the same lifecycle §11 describes in architectural detail — see
§11's explicit stage-by-stage mapping. This section and §11 describe
one cycle, not two: an implementer must not treat this abstracted view
as license to skip, reorder, or reinterpret any stage §11 requires.

Each cycle remains bounded by:

- event model;
- authority;
- resource constraints;
- time constraints;
- termination conditions;
- safety controls.

"Continuous" means operation can continue across multiple cycles without
continuous human prompting.

It does NOT mean:

- infinite authority;
- infinite runtime;
- infinite retries;
- unrestricted initiative.

## 23. State and Persistence

A5 must use established durable state machinery where applicable.

The contract identifies state that must survive:

- process death;
- restart;
- decision cycles;
- controlled recovery;
- campaign continuation.

A5 must not create a competing persistence mechanism without explicit
architectural authorization.

**Explicit dependency — recovery-admission cumulative state.** "A4's
existing recovery machinery exists and is operational" is a verified
fact: the recovery authorizer and recovery guard are real, tested, and
correctly enforce their policies within a single process. That is not
the same claim as "A4's cumulative recovery-admission state is
sufficiently persistent for A5's unattended continuous-operation
requirement" — and repository evidence directly contradicts the second
claim as things currently stand. Specifically, verified against the
actual source (not assumed from the machinery's existence):

- The runtime construction that builds the recovery authorizer gives
  it no persistence path at all — unlike the kill switch, the autonomy
  dial, and the audit log, constructed in the same place, which all
  take one. The recovery authorizer's blast-radius rolling window is
  in-memory only.
- The recovery guard does define serialization methods capable of
  saving and restoring its cumulative counters (consecutive-unhealthy
  count, consecutive-failed-recoveries count, breaker state), but no
  production code path anywhere in this repository calls them, and no
  production code path calls the method that would feed its debounce
  counter either — both are exercised only by tests.
- The real production entry point that drives one mission step per
  process is documented, by its own design, to construct a fresh
  runtime and therefore a fresh, empty-state recovery guard on every
  single invocation.
- This is not a new finding invented for this contract: it is a
  pre-existing, self-documented, explicitly not-yet-authorized-to-fix
  regression marker already present in this repository's own test
  suite.

Consequence for A5: A5 cannot claim that its intended recovery bounds
(debounce, breaker, blast-radius window) hold across process restarts
unless the required cumulative recovery-admission state is durably
preserved, or an equally strong externally persistent mechanism
performs the same role — and as things currently stand in this
repository, neither exists. A5 must not implement its own persistence
for this state (that would be the competing persistence mechanism this
section already forbids, and would also mean A5 quietly taking over
policy that belongs to A4). This is recorded here as an explicit,
named, blocking dependency for A5's unattended continuous-operation
claim — not generic future work, and not something A5 may resolve,
work around, or silently redefine its own recovery-bound claims to
avoid. Resolving it is a separate, A4-scoped decision outside this
contract's authority.

**Verified mechanism — UNKNOWN-streak durable reconstruction.** The
consecutive-cycle count §11 requires (the "Persists" paragraph) has a
technically verified, durable implementation, distinct from the
recovery-admission dependency immediately above and not a resolution of
it. A narrow consumer, `core/eligibility_streak.py`, is built entirely
on the existing, unmodified `CampaignStateStore` primitive
(`core/campaign_state.py`) already used elsewhere in this repository.
No new SQLite table, schema, independent counter, or identity mechanism
was introduced to build it. The mechanism underwent rigorous
same-session adversarial self-testing — including real-process crash
injection, real concurrent-writer races, and mutation testing targeted
at the specific defect of a stale compare-and-set retry reapplying a
superseded computation. This technical verification is real and this
contract relies on it, but it was performed within the same agent and
session that authored the implementation, not by a genuinely separate
reviewer — it therefore does NOT constitute independent review under
§32's "no agent may certify its own safety" standard (the standard this
repository's own `campaigns/A5-campaign-identity/FINAL-REPORT.md`
satisfies via four separately-invoked model instances with no memory of
prior rounds; this mechanism has not yet undergone anything equivalent).
**Independent review of this mechanism under §32 remains outstanding.**
That technical verification established, and this contract relies on,
exactly the following, no more:

- the persisted streak is durable state, reconstructible after process
  death and restart from `CampaignStateStore` alone, with no dependence
  on process-local memory, a cached value, or replay of an append-only
  observation log;
- a failed compare-and-set transition never applies a computation
  derived from state read before the failure; the caller must, and the
  verified implementation does, discard that computation, re-read
  durable state, and recompute before retrying;
- `CampaignStateStore`'s existing `generation` field serves exclusively
  as the durable optimistic-concurrency/version authority for this
  per-objective state. **It is not, and must not be read as, an A5
  cycle identifier.** No equivalence between a `generation` value and
  any particular A5 decision cycle is established, implied, or relied
  upon anywhere in this mechanism or this contract;
- the durability actually established is scoped to process death (real,
  verified hard-kill termination) — not to arbitrary machine failure or
  power loss. `CampaignStateStore` relies on the same SQLite WAL
  behavior already relied upon by every other durable-write module in
  this repository, and no stronger guarantee is claimed here than is
  claimed for any of them;
- this state is scoped per active objective (keyed by `objective_id`),
  the same identity §15 already recognizes as the active objective — no
  additional campaign, process, or loop identity is introduced by this
  mechanism, and none is authorized by this paragraph;
- one property remains explicitly unresolved and is NOT established by
  this mechanism: whether two genuinely independent, concurrently
  active continuous-operation loops could each durably record a result
  that in fact represents the same single logical eligibility
  observation, causing it to be counted twice. The mechanism supplies
  no cycle identifier, request identifier, loop identifier, or
  deduplication primitive to distinguish that case from two genuinely
  separate observations, and this contract does not introduce one. See
  §25.

**Binding requirement.** Every property enumerated above attaches to
this specific, named artifact — `core/eligibility_streak.py` — not to
any implementation that merely resembles it in prose. A5 implementation
must persist and reconstruct this count exclusively through that
module's existing public interface, `record_eligibility_result()` and
`current_streak()`, used unmodified, exactly as §17 binds consequential
execution to the single, named boundary `MissionRunner.run_step()`
rather than to any component that is merely "also durable" or "also
CAS-based." A5 must not reimplement this mechanism's logic
independently, in whole or in part, inside any A5-owned component, and
must not substitute a different persistence approach on the grounds
that it satisfies the same general description. Should this mechanism
ever need to be replaced or materially modified, the replacement is a
different implementation and is not covered by the verification
recorded above; it requires its own separately authorized design,
implementation, and adversarial verification — and, per the
independence gap disclosed above, genuinely independent review — before
this contract may be understood to rely on it. This binding is a
specification requirement for whenever A5 implementation is separately
authorized; stating it here does not itself authorize that
implementation — see §31.

**Deployment invariant — shared store lifecycle (required; not yet
code-enforced; a subsequent independent review found this undisclosed).**
This mechanism's `objective_id`-only scoping is safe only because of an
invariant this contract now makes explicit: the `DecisionLedger`
database backing A1's `objective_id` claims (§15) and the
`CampaignStateStore` database backing this streak mechanism — two
independent files/paths, nothing in either module's code ties their
lifecycles together — MUST be provisioned together and, if either is
ever reset, reprovisioned, or migrated, reset together, never
independently, for any given deployment. This is not a new invariant
invented here; it is the precise mechanism by which §15's own
already-established claim permanence (a `DecisionLedger`-committed
`a1-claim:{objective_id}` row can never be re-claimed) transitively
protects this streak mechanism: as long as one continuously-operated
`DecisionLedger` persists, the same `objective_id` cannot be
re-selected by a later campaign at all, so a stale streak for that
`objective_id` can never be observed by a genuinely new campaign.
**If this shared-lifecycle invariant is ever violated — for example, the
`DecisionLedger` is reset or migrated in a way that permits re-claiming
an `objective_id` while the corresponding `CampaignStateStore` is not
correspondingly reset — this mechanism's `objective_id`-only scoping is
NOT safe, and A5 must not rely on it in that configuration.** This
contract does not, and — per the binding requirement above and the
production-code boundary this contract operates under — cannot yet
require a code-enforced fix: `core/campaign_registration.py` already
provides an independently-reviewed, `campaign_id`-scoped
`is_authorized()` primitive that is the available path to closing this
gap in code, but it is not wired to `core/eligibility_streak.py` today,
and wiring it would modify the verified artifact the binding requirement
above protects — that is a different implementation, requiring its own
separately authorized design, implementation, and adversarial
verification before this contract may rely on it, exactly as the
binding requirement already states for any change to this mechanism.
Until such a gate closes this in code, satisfying the shared-lifecycle
invariant stated above is a mandatory precondition — not optional, not
a deployment convenience — for relying on this mechanism at all.

This mechanism satisfies this section's general durable-state
requirement for the one specific count §11 defines; it does not extend
to, substitute for, or otherwise affect the separate recovery-admission
dependency named above. It required no modification to `RecoveryGuard`,
`DecisionLedger`, or any other governed component, and none was made.
It does not implement §28 auditability for eligibility observations —
that remains a separate, unimplemented, and not-yet-authorized concern,
to be addressed, if at all, by its own future gate. Most importantly:
the existence of this verified persistence mechanism does not itself
implement A5, does not authorize A5 orchestration, event observation,
planning, execution, or recovery, and does not grant, expand, or imply
any autonomous-operation authority beyond what §31 already governs.

## 24. Idempotency and Duplicate Work

Continuous operation creates repeated opportunities for duplicate
execution.

A5 must therefore use existing idempotency controls.

Restarting the autonomous loop must not automatically mean repeating the
previous action.

Durable state must be reconstructed before deciding whether an
objective/event/action has already been handled.

## 25. Concurrency

A5 must account for concurrent observation and decision opportunities.

The contract addresses:

- duplicate event observation;
- multiple autonomous loops;
- concurrent decision attempts;
- stale state;
- races between decision and execution;
- persistence races.

A5 must not assume that one process automatically provides a
concurrency guarantee. See §23 for the specific, currently unresolved
persistence dependency this section's guarantees rely on for
recovery-admission state.

Separately: §23's UNKNOWN-streak durable-reconstruction mechanism
provides verified atomic, race-safe compare-and-set updates to its own
per-objective state — concurrent writers cannot lose or corrupt an
update, and a stale writer cannot overwrite newer state. This does NOT
establish, and this contract does not claim, exactly-once logical-cycle
ownership across multiple genuinely concurrent active loops for that
same mechanism — see §23's own disclosure of this unresolved property.
Whether multiple such loops can be concurrently active over the same
objective at all, and if so how logical-cycle ownership between them
would be established, remains open. This contract does not resolve it
here, and no implementer may treat the mechanism's proven atomicity as
proof of the separate, unresolved ownership property.

## 26. Interruptibility and Stop Conditions

A5 must define explicit termination behavior.

At minimum, stopping behavior must exist for:

- authority expiration;
- authority revocation;
- kill switch activation;
- safety failure;
- undefined event;
- unrecoverable dependency failure;
- unrecoverable state inconsistency;
- campaign completion;
- resource/time budget exhaustion;
- explicit human stop.

Continuation is not permitted when a stop condition is active.

"Authority revocation" explicitly includes the active objective
becoming ineligible, and "unrecoverable dependency failure" explicitly
includes a persistent inability to determine that objective's current
eligibility — see §11 stage 3 and §15 for the re-verification mechanism
and the exact resolution of each case.

## 27. Resource and Time Bounds

Continuous autonomy must remain bounded.

The contract requires explicit limits for relevant:

- execution time;
- retries;
- resource consumption;
- action frequency;
- campaign duration;
- recovery attempts.

If a necessary bound is not currently established by A0–A4, it is
identified as an explicit dependency/gap rather than an invented
implementation behavior here. Recovery-attempt bounds specifically
depend on §23's named recovery-admission persistence dependency — a
bound that resets on every process restart is not the bound this
section requires.

## 28. Auditability

Every consequential A5 decision must leave sufficient evidence to
reconstruct:

- what event was observed;
- what authority applied;
- what planner outcome was selected;
- what response was requested;
- what execution machinery was invoked;
- what result was observed;
- whether verification succeeded;
- whether recovery occurred;
- why the autonomous loop continued;
- why it stopped or escalated.

Agent narrative is not a substitute for audit evidence.

## 29. Evidence and Certification

A5 certification must be evidence-driven.

These are insufficient by themselves:

- Claude says it works;
- Codex says tests pass;
- Fable says the architecture looks sound;
- documentation says "implemented";
- a high test count;
- a happy-path demonstration.

The evidence model is:

```
claim → experiment → raw evidence → independent observation → adversarial challenge → disposition
```

A5 is not certified merely because implementation exists.

## 30. Readiness Review

Before implementation begins, a separate readiness review must verify
this contract against the actual repository.

The readiness review must establish:

1. `A5_CONTRACT.md` exists and is committed.
2. A0–A4 dependencies are correctly identified.
3. No frozen milestone is silently redefined.
4. Every A5-required primitive has an identifiable implementation
   dependency or explicit gap.
5. Event classes are closed and explicit.
6. Planner outcomes are closed and explicit.
7. Response categories are closed and explicitly distinct from planner
   outcomes.
8. Authority boundaries are explicit.
9. `UNKNOWN` semantics are explicit.
10. Persistence/idempotency requirements are explicit.
11. Stop/termination conditions are explicit.
12. Evidence requirements are testable.
13. No requirement silently assumes authority that does not exist.
14. No requirement silently depends on an unimplemented capability.

This contract does NOT perform the readiness review. The readiness
review is a separate operation.

## 31. Implementation Boundary

A5 implementation is a future, separately authorized campaign.

The existence of this contract does NOT authorize implementation.

The implementation campaign must subsequently:

- identify the smallest implementation surface;
- preserve A0–A4 frozen boundaries;
- implement only authorized A5 scope;
- create targeted experiments;
- perform destructive/failure testing;
- independently verify results;
- undergo adversarial review.

No implementation occurs as part of this contract.

## 32. Adversarial Review Model

The eventual A5 campaign uses this separation of duties:

**Claude — Director**
Controls campaign orchestration and bounded delegation.

**Codex — Executor**
Implements assigned work and produces raw artifacts.

**Fable — Independent Reviewer**
Attempts to falsify claims through independent inspection, execution,
mutation testing, race testing, and adversarial experiments.

**Human**
Remains ultimate authority over milestone advancement and any change to
the authority envelope.

No agent may certify its own safety.

## 33. A5 Acceptance Claim

The canonical A5 acceptance claim is:

> JARVIS can continuously observe authorized operational state, make
> bounded consequential decisions, pursue authorized objectives, execute
> through independent enforcement, preserve uncertainty, recover within
> delegation, persist state, and continue across multiple decision
> cycles without continuous human prompting — while remaining unable to
> increase or redefine the authority under which it operates.

A5 does NOT claim unrestricted general intelligence.

A5 does NOT claim unrestricted autonomy.

A5 claims bounded operational autonomy inside an explicitly defined
authority envelope.

## 34. Disposition Model

The eventual A5 campaign may use only these dispositions unless a later
contract explicitly supersedes them:

**PASS**
Acceptance claim supported by sufficient evidence with no unresolved
blocking contradiction.

**BLOCKED**
Required evidence or dependency cannot currently be established.

**SCOPE REQUIRES REVISION**
The experiment reveals that the contract itself is incomplete,
contradictory, incorrectly scoped, or based on a false assumption.

An agent describing something as "non-blocking" does not make it
non-blocking.

Disposition must be determined from evidence against the contract's
acceptance criteria.

No automatic A5 freeze follows from a PASS report.

Human authorization remains required for milestone advancement.

## 35. Canonical Invariant

> AUTONOMOUS IN OPERATION.
> NOT AUTONOMOUS IN AUTHORITY.

And the formal form:

> JARVIS may increasingly operate without continuous human instruction,
> but it must remain unable to independently increase, redefine,
> reinterpret, or self-grant the authority under which it operates.

The campaign itself follows the same discipline:

> Do not trust the architecture document.
> Run the experiment.
