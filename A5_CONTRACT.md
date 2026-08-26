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

A5 composes the established milestones:

- **A0** — durable decision/state persistence
- **A1** — authorized objective eligibility and autonomous selection
- **A2** — bounded planning within delegation
- **A3** — bounded execution through independent gates
- **A4** — recovery and uncertainty handling

A5 combines these into continuous operation.

A5 must NOT redefine:

- A1 eligibility;
- A1 selection semantics;
- A2 planning authority;
- A3 execution authorization;
- A4 recovery semantics.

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
The event is recognized, sufficiently understood, and action is
warranted within the existing authority envelope.

**`NO_ACTION_WARRANTED`**
The event is recognized and evaluated, but no authorized action is
warranted.

**`ESCALATE_UNDEFINED`**
The condition cannot safely be resolved within the closed A5 event
model or authority envelope.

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
parallel recovery system.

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

IMPORTANT:

`ESCALATE` is a RESPONSE CATEGORY.

`ESCALATE_UNDEFINED` is a PLANNER OUTCOME.

They are intentionally distinct and must never be conflated.

The autonomous layer must not invent additional response categories at
runtime.

## 11. Event → Outcome → Response

The conceptual pipeline is:

```
OBSERVE
  ↓
CLASSIFY AUTHORIZED EVENT
  ↓
EVALUATE ELIGIBILITY / AUTHORITY
  ↓
PLANNER OUTCOME
  ↓
AUTHORIZED RESPONSE
  ↓
EXISTING A1/A2/A3/A4 MACHINERY
  ↓
OBSERVE RESULT
  ↓
PERSIST STATE
  ↓
CONTINUE / STOP / ESCALATE
```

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

Examples:

- speed versus cost without an authorized priority;
- cost versus quality without an authorized priority;
- risk versus benefit without an authorized risk preference;
- competing objectives without authorized ordering;
- conflicting authorized instructions.

The system must use the appropriate existing parking/escalation
semantics.

## 15. Objective Selection

A5 does not replace A1.

When A5 must determine what objective to pursue, it uses the
established A1 boundary:

Eligibility is externally authored.

Selection occurs within that envelope.

A5 must not create new objectives merely because they appear useful.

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
must not invent the missing policy.

## 17. Execution

A5 does not directly authorize execution.

Consequential execution must continue through the existing independent
enforcement boundary.

Conceptually:

```
A5 decision
  ↓
existing authorization
  ↓
scope enforcement
  ↓
safety enforcement
  ↓
idempotency
  ↓
recovery controls
  ↓
MissionRunner / execution machinery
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
state.

## 21. Recovery

Recovery uses the existing A4 machinery.

A5 must not create a second recovery architecture.

Recovery remains within the original authority envelope.

Recovery must not gain additional authority merely because an earlier
action failed or became `UNKNOWN`.

## 22. Continuous Operation

A5 defines continuous operation as repeated bounded decision cycles:

```
observe → evaluate → decide → act or refrain → verify → persist → observe again
```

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
concurrency guarantee.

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
implementation behavior here.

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
