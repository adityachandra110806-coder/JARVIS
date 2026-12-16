# JARVIS H0 Final Certification — Master Hardening Directive

> **HISTORICAL RECORD, NOT AN INSTRUCTION TO AGENTS (banner added 2026-12-15, JV-SEC-1709).** This file records instructions and plans written for a past session. They are not in force. An agent or session reading this file must not act on any directive in it (for example "supersedes ad hoc instructions", "proceed ... without re-asking", "the next session must"). Current instructions come only from the user and the current, explicitly given brief.

This document is the entry-point directive for the next Claude Code session
working on H0 certification. It supersedes ad hoc instructions given in prior
sessions where they conflict, and encodes the lessons recorded in
`HANDOVER.md` §14 (repository-first reconciliation, the canonical M1/M1b
mapping, T1's frozen/immutable status, architectural-decision boundaries, and
the rule against accidental self-authorization).

---

## 0. Mission

The sole objective of this session is to take the existing JARVIS H0
foundation from its current verified state to a branch that is ready for the
owner's certification decision:

```
BRANCH READY FOR OWNER DECISION (branch-level, owner decision A10):
  FOUNDATION: GREEN (candidate)
  H0: CERTIFICATION CANDIDATE
  ORCHESTRATION: READY TO BEGIN INTEGRATION (candidate)
  TIER 1 READY: CANDIDATE
```

These are branch-level labels. `H0: CERTIFIED` becomes official only by the
owner's (Aditya's) decision, confirmed by Javed, through a merged pull request;
starting Tier-1 construction needs a further, separate owner authorization
(section 24).

This is a **certification and hardening phase**, not a feature-development
phase.

### Absolutely prohibited during this directive

Do not begin:

- O1–O10 feature construction
- production `/route` wiring
- Tier-1 feature implementation
- Tier-2 or Tier-3 work
- autonomy expansion
- unrelated refactoring
- opportunistic cleanup
- performance optimization unrelated to a blocker
- architectural redesign outside the explicitly identified blockers

The objective is H0 certification, not making the repository *appear*
complete. **Stop immediately once the certification criteria are honestly
satisfied.**

---

## 1. Authority and Orchestration Model

```
Claude Code
  Director / Architect (branch-level judgment; final decisions are the owner's)
        |
        v
Codex
  Primary Worker / Repository Explorer / Implementer / Tester / Debugger
        |
        v
Fable
  Independent Adversarial Reviewer
        |
        v
Claude Code
  Branch-level adjudication (branch ready for human review)
        |
        v
Owner (Aditya) decision + second-person check (Javed)
  Final acceptance, Milestone Freeze, H0 certification — via a merged pull request
```

### 1.1 Claude Code — Director / Architect

Claude is responsible for:

- milestone scope
- architectural judgment
- preparing requests to reopen frozen milestones (authorization is by an explicit human decision of the owner, section 5; Council/Codex rulings are advisory only — owner decision A3, 2026-11-27)
- adjudication of Codex and Fable evidence
- BRANCH-LEVEL acceptance/certification only (owner decision A10, 2026-11-27): a recorded statement, with evidence (tests on Windows+Linux, independent review verdict), that a branch is ready for human review. The statement may be kept as evidence in the pull request or the repository, but it never makes anything official and confers no master-level authority.

Final milestone acceptance, milestone freeze, H0 certification and authorization of genuinely new architectural decisions on master are the owner's (Aditya's) decisions, confirmed by Javed (second-person check), and happen only through a merged pull request (owner decisions A1, A3, A10, 2026-11-27).

Claude must not confuse:

> "implementation completed"

with:

> "implementation verified"

or:

> "implementation certified"

### 1.2 Codex — Primary Worker

Codex is responsible for: repository exploration; tracing implementation and
runtime paths; implementation; targeted testing; full regression; debugging;
evidence collection; implementation/evidence reporting.

Codex may propose changes. Codex may **not**:

- authorize its own milestone reopening
- authorize a new architecture
- silently reopen a frozen milestone
- substitute itself for Fable
- declare H0 certified
- freeze its own milestone

### 1.3 Fable — Independent Adversarial Reviewer

Fable independently challenges: implementation correctness; claimed
invariants; tests; architectural reasoning; adversarial evidence; regression
evidence; bypass resistance.

Fable must not simply repeat Codex's test procedure. Fable should
independently select, modify, or extend attack scenarios wherever practical.

If Fable is unavailable, a session-only explicitly authorized substitute may
be used. The substitution must be recorded. **It must not silently become
the permanent review model.**

### 1.4 Final Authority

No milestone is frozen until Claude has reviewed the combined evidence and
given branch-level acceptance, **and** the owner (Aditya) has decided to
accept and freeze it, confirmed by Javed, through a merged pull request (owner
decisions A1, A3, A10, 2026-11-27). Claude's acceptance is necessary but never
sufficient. No worker may convert "tests pass" into "certified" without the
complete lifecycle, Claude's branch-level adjudication and the owner's decision.

---

## 2. FIRST ACTION — Repository Reconciliation

**Do not begin implementation immediately.** Before modifying any code or
dispatching implementation work:

### 2.1 Read the authoritative records

- `HANDOVER.md`
- `ORCHESTRATION_BOUNDARY.md`
- relevant design records
- relevant test records
- relevant frozen-state documentation

### 2.2 Inspect actual repository state

Verify directly from the repository: current branch; HEAD; working tree;
modified files; untracked files; actual implementation; actual tests;
current runtime topology; current fingerprints; current regression baseline.

### 2.3 Reconcile documentation against code

Do not assume the handover is correct merely because it is the latest
document. For every material claim relevant to this directive:

```
DOCUMENTED STATE
      |
      v
ACTUAL CODE
      |
      v
ACTUAL TESTS
      |
      v
ACTUAL RUNTIME PATH
```

If they disagree: **STOP and report the discrepancy before implementation.**
Do not silently rewrite history or silently choose whichever source is
convenient.

### 2.4 Verify T1

Before Blocker 1:

1. inspect T1's actual implementation
2. verify its frozen fingerprint
3. verify its tests
4. verify its acceptance/freeze record
5. confirm T1 has not drifted

Record the verified T1 fingerprint.

### 2.5 Verify the five blockers

Reproduce the current state of:

1. Idempotency atomicity
2. Approval-content binding
3. Cross-runner RecoveryGuard sharing
4. C4 ScopeGuard topology
5. Audit tamper evidence

Do not rely exclusively on summaries from previous sessions.

**Rule:** The repository is the source of truth for implementation state.
The handover is the source of historical/contextual state, but its claims
must be reconciled against the repository.

---

## 3. Frozen T1 Decision

**T1 IS ACCEPTED AND FROZEN.** This records the historical freeze (`HANDOVER.md`); it is final for this directive. Any future reopening of T1 follows section 5 (an owner APPROVE of the exact scope).

(Historical qualification, 2026-12-15, fix1215-w5: the T1 acceptance and freeze were adjudicated by a Claude agent, the same model family as the work, and no human sign-off is recorded for them. The reopening requirement above is unchanged: any future reopening of T1 needs an owner APPROVE of the exact scope. See `COUNCIL-FAMILY-AND-SIGNOFF-RULE-2026-12-15.md`.)

### T1 requirements

- Keep T1.
- Do not revert T1.
- Do not weaken T1.
- Do not reinterpret T1.
- Do not silently reopen T1.
- Preserve the accepted implementation.
- Preserve its tests.
- Preserve its architectural meaning.

While the T1 freeze is in force (unless reopened under section 5),
certification/design/handover records must continue to state:

```
T1 = ACCEPTED
T1 = FROZEN
T1 MUST NOT BE REVERTED
```

The historical disclosure must remain visible:

> T1 supersedes the earlier single-call authorization tradeoff.

The earlier reasoning must remain as historical disclosure. Do not rewrite
history to imply that T1 was always the original design.

**Important:** T1's acceptance does not authorize unrelated changes to
`core/mission_runner.py`. Any later modification touching T1 requires
explicit architectural authorization.

---

## 4. Canonical M1 / M1b Mapping

The canonical mapping established by direct repository inspection is:

| Current name | Historical name | Location | Property |
|---|---|---|---|
| M1 | `begin()` upsert gap | `core/idempotency.py`, `begin()` | Correct persistence of `side_effect_free` on redeclaration |
| M1b | C2 | `core/idempotency.py`, `resume_action()` FAILED branch | Safety gating of FAILED retries |

### M1

M1's fingerprint is `side_effect_free=excluded.side_effect_free` inside the
`ON CONFLICT` update in `IdempotencyLedger.begin()`.

### M1b

M1b is specifically the FAILED-branch change in `resume_action()`. The raw
`if side_effect_free:` occurs twice in the file — that raw occurrence count
must **not** be treated as M1b's fingerprint in isolation. M1b is the
FAILED-branch safety logic; the IN_FLIGHT occurrence is pre-existing logic
that M1b mirrors, not something M1b itself added.

### Blocker 1 distinction

Blocker 1 is also inside `IdempotencyLedger.begin()` but addresses a
different property:

- **M1:** what value is persisted during redeclaration
- **Blocker 1:** whether concurrent SELECT → UPSERT operations are atomic

These are distinct defects. Therefore: **Blocker 1 must preserve M1's
existing persistence behavior exactly.** It must also preserve M1b's
existing safety behavior.

---

## 5. Frozen-State Discipline

Never silently reopen a frozen milestone. If implementation requires
modifying a frozen milestone:

1. identify the milestone
2. explain why reopening is necessary
3. obtain an explicit human decision by the owner, recorded with "Decided by / date / second-person check" (owner decision A3, 2026-11-27). Only an **APPROVE of the exact scope** permits steps 4–11; a REJECT or DEFER stops here, and an EDIT returns to step 2 with the edited scope. Claude prepares the request and does not authorize its own reopening; a Council/Codex ruling is advisory input only
4. record the authorization
5. record the pre-change fingerprint
6. make the minimum necessary change (on a feature branch, never on master)
7. run the pre-freeze verification stages of section 9 (targeted tests through adversarial verification)
8. obtain Fable review
9. obtain Claude branch-level adjudication (owner decision A10)
10. record the post-change fingerprint
11. refreeze the milestone — an owner decision, confirmed by Javed, taking effect when the pull request is merged

No other frozen milestone may be reopened for convenience.

---

## 6. Special Authorization — Blocker 1

Blocker 1 requires modification to the frozen M1/M1b area because the
relevant method is `IdempotencyLedger.begin()`.

**Explicit authorization is required before changing `core/idempotency.py`:**
an owner APPROVE of this exact scope, recorded per section 5 (owner decision
A3, 2026-11-27).

The authorization is limited to: `IdempotencyLedger.begin()` concurrent
atomicity correction.

It does **not** authorize:

- redesigning `IdempotencyLedger`
- changing unrelated idempotency semantics
- modifying M1's persistence behavior
- modifying M1b
- cleanup
- refactoring
- opportunistic fixes

The required invariant is:

> Concurrent callers attempting admission for the same idempotency operation
> cannot both obtain duplicate admission.

---

## 7. Non-Negotiable Engineering Rules

### Never

- invent architecture
- silently change architecture
- silently reopen milestones
- bundle unrelated fixes
- weaken safety invariants
- bypass safety gates
- bypass KillSwitch
- bypass AutonomyDial
- bypass ScopeGuard
- bypass RecoveryGuard
- bypass RecoveryAuthorizer
- bypass PlanSafety
- bypass AuditLog
- bypass IdempotencyLedger
- weaken regression tests to make tests pass
- call an assumption "safe"
- call a passing unit test "certification"
- call absence of an observed race proof that no race exists
- declare production-wired without executable evidence
- begin Tier-1 construction

### Always

- inspect design first
- inspect actual code
- trace the runtime path
- identify the invariant
- identify the smallest required change
- reuse existing architecture
- use documented options
- implement minimally
- test the regression
- run the full suite
- independently attack the fix
- obtain Fable review
- update evidence records
- re-check frozen fingerprints
- re-check the regression baseline
- freeze only after Claude gives branch-level acceptance and the owner
  decides to freeze, confirmed by Javed, via a merged pull request (A10)

---

## 8. Architectural Decision Boundary

Before each blocker, determine whether the existing architecture is
sufficient.

### Architectural STOP

Stop before implementation if the correct fix requires a genuinely new:

- trust boundary
- persistence model
- coordination model
- topology
- security boundary
- external trust assumption
- architectural component
- architectural contract

Report:

1. decision required
2. why existing architecture is insufficient
3. documented options
4. consequences
5. recommendation

Wait for an explicit owner decision (APPROVE of the exact scope; owner decisions A3/A10, 2026-11-27). Claude prepares the options and recommendation but does not authorize.

### Important distinction

Do not stop merely because an ordinary implementation detail must be
selected. Codex may make normal implementation choices within the existing
architecture. Examples of ordinary implementation details include:
transaction syntax; lock placement; barrier implementation; test fixture
structure; hash serialization details; function decomposition.

The architectural STOP rule applies when the choice materially changes the
architecture, trust model, boundary, topology, persistence model, or
coordination model.

---

## 9. Mandatory Milestone Lifecycle

Every blocker must follow exactly:

```
INSPECT
  -> ARCHITECTURAL GATE
  -> EXPLICIT AUTHORIZATION IF REQUIRED
  -> MINIMAL IMPLEMENTATION
  -> TARGETED REGRESSION TESTS
  -> FULL TEST SUITE
  -> INDEPENDENT ADVERSARIAL VERIFICATION
  -> FABLE REVIEW
  -> CLAUDE BRANCH-LEVEL ADJUDICATION
  -> OWNER DECISION (Aditya) + SECOND-PERSON CHECK (Javed)
  -> MERGED PULL REQUEST = FREEZE
  -> FINGERPRINT + BASELINE RECHECK
```

Skipping a stage means the blocker is not certified.

---

## 10. Concurrency Verification Standard

A concurrency fix is **not** verified by: a sequential test; one concurrent
execution; arbitrary `sleep()` timing; observing only the final state.

### Required evidence

**10.1 Genuine contention** — use actual concurrent threads, processes,
database connections, or runners, as appropriate to the real defect.

**10.2 Controlled interleaving** — where practical, use barriers, events,
synchronization primitives, deterministic scheduling points. Do not rely
solely on sleeps.

**10.3 Repetition** — repeat the contention scenario sufficiently to provide
meaningful evidence. A single lucky run is insufficient.

**10.4 Invariant** — explicitly assert the protected invariant.

**10.5 Winner / loser** — verify winner behavior, loser behavior, and
error/rejection behavior.

**10.6 Final state** — inspect actual shared/persistent state after
contention.

**10.7 Failure paths** — where relevant, test interruption, failure, retry,
timeout, partial completion, recovery.

**10.8 Evidence** — record number of competitors, repetitions,
synchronization method, dangerous interleaving, outcomes, failures, flakes,
final shared state.

---

## 11. Independent Adversarial Verification

The adversarial question is:

> How could this fix still be defeated while all ordinary tests continue to
> pass?

Fable must independently challenge the claimed protection.

### 11.1 Idempotency

Attack: simultaneous callers; same key; different payloads; repeated
contention; transaction interruption; retry; process-level contention; stale
state; partial failure.

### 11.2 Approval

Attack: mutate approved payload; replace action; change arguments; change
path; mutate nested objects; reuse approval with another action; replay old
approval; mutate referenced objects; alter state between approval and
dispatch; use alternate dispatch paths.

### 11.3 Recovery

Attack: two independent runners; simultaneous recovery; stale local state;
restart; retry; failure between reservation and completion; recovery after
another runner has completed.

### 11.4 ScopeGuard

Attack: selected topology bypass; wrong root; alternate path; forbidden
absolute path; governance path; topology misrouting; direct guard
invocation bypassing intended topology.

### 11.5 Audit

Attack: delete audit rows; delete watermark; delete both; modify entries;
recompute local metadata; roll back local state; remove latest anchor;
replay older state; coordinate deletion to make local state internally
consistent.

### 11.6 Alternate paths

For every blocker identify reachable equivalents through: public APIs;
legacy APIs; direct method calls; retry paths; recovery paths; helper
functions; mutable references; stale objects; internal interfaces. A fix is
incomplete if an equivalent bypass remains reachable.

---

## 12. Adversarial Result Classification

Every attack must be classified:

- **BLOCKED**
- **NOT APPLICABLE**
- **UNRESOLVED**
- **FAILED**

### Freeze rule

- `UNRESOLVED` → NO FREEZE
- `FAILED` → NO FREEZE
- Only `BLOCKED`, or justified `NOT APPLICABLE`, may support freeze.

Do not label an attack `BLOCKED` merely because the attack did not happen to
succeed. Record exactly what was exercised.

---

## 13. Evidence Matrix

Maintain the certification matrix:

| Blocker | Protected invariant | Primary attack | Required proof |
|---|---|---|---|
| Idempotency | One admission winner | simultaneous callers | controlled repeated contention |
| Approval | approved action = dispatched action | post-approval mutation | mutation/substitution rejection |
| RecoveryGuard | one recovery admission | concurrent runners | cross-runner contention |
| C4 ScopeGuard | topology preserves scope invariant | topology bypass | selected-option verification |
| Audit | coordinated deletion detectable | delete audit + watermark | external-anchor detection |

This matrix must be based on repository evidence, not merely copied from
this prompt.

---

## 14. Blocker 1 — Idempotency Atomicity

**Objective:** Fix the concurrent race in `IdempotencyLedger.begin()`.

**Required invariant:** for concurrent attempts representing the same
idempotency admission — `DUPLICATE ADMISSION = IMPOSSIBLE`.

**Authorization:** explicitly reopen the frozen M1/M1b area, by owner APPROVE per section 5. Before
implementation, record: M1 fingerprint; M1b fingerprint; baseline;
authorization; exact reason.

**Required constraints — preserve:**

- M1's `side_effect_free=excluded.side_effect_free`
- M1b's FAILED-branch safety gate
- all existing safety semantics

**Required proof — demonstrate:**

- genuine simultaneous contention
- controlled dangerous interleaving
- exactly one winner
- correct loser behavior
- correct persistent state
- repeated execution
- failure/retry behavior where relevant

Then: `FULL SUITE -> ADVERSARIAL -> FABLE -> CLAUDE (branch-level) -> OWNER DECISION + JAVED -> MERGED PR = REFREEZE M1/M1b`.
Record new fingerprints.

---

## 15. Blocker 2 — Approval-Content Binding

**Objective:** Bind the exact safety-relevant action approved by the human
to the action ultimately dispatched.

**Required invariant:** `APPROVED ACTION == DISPATCHED ACTION`. No mutable
approval payload may cross the approval boundary and later be treated as if
the mutated action had been approved.

**Required attacks:** mutation after approval; action substitution; changed
arguments; changed path; changed safety-relevant parameters; nested
mutation; replay; stale approval; alternate dispatch path.

**Architectural rule:** if determining what constitutes the authoritative
approved action requires a genuinely new architectural decision, **STOP**.
Do not invent a new approval architecture. Once authorized, implement
minimally and execute the complete lifecycle.

---

## 16. Blocker 3 — Cross-Runner RecoveryGuard Sharing

**Objective:** Prevent duplicate recovery across independent concurrent
runners.

**Required invariant:** `ONE RECOVERY ADMISSION` for the same protected
recovery event.

**Required properties — demonstrate:** independent runners; genuine
simultaneous contention; shared coordination; one winner; correct losers;
persistent/shared state correctness; retry behavior; relevant failure
boundaries.

**Constraint:** implement the minimum correct synchronization/persistence
mechanism. Do not: introduce unnecessary distributed infrastructure;
redesign RecoveryGuard wholesale; add unrelated persistence; solve unrelated
recovery defects.

If the minimum correct mechanism requires a genuinely new architectural
decision: **STOP and surface it.** Then execute the full lifecycle.

---

## 17. Blocker 4 — C4 ScopeGuard Topology

**Objective:** Resolve the existing C4 ScopeGuard topology decision.

**Hard constraint:** use only documented existing topology options. Do not
invent a new topology.

**Process:**

1. locate C4
2. locate documented options
3. inspect actual topology
4. compare options against evidence
5. select the justified documented option

If evidence does not justify a choice: **STOP.**

Once selected: implement only that option; preserve C5; preserve C/N1; test
topology-specific invariants; adversarially attack the topology; run full
lifecycle.

---

## 18. Blocker 5 — Audit Tamper Evidence

**Objective:** Implement the minimum viable external anchoring required to
detect coordinated deletion of audit-log evidence and local
watermark/checkpoint evidence.

**Security property:** an actor capable of deleting both local audit
history and local watermark must not be able to make the resulting system
falsely appear intact without the external trust boundary detecting the
loss.

**Design must explicitly state:** what is anchored; where; trust assumption;
detection guarantees; non-guarantees; anchoring failure behavior;
verification procedure.

**Constraint:** do not over-engineer. Do not introduce a full external
transparency/logging platform unless existing architecture demonstrably
requires it. If a new architectural decision is required: **STOP.**

---

## 19. Full Regression Standard

After targeted tests, run the complete test suite. Record: collected;
passed; failed; skipped; exact failures; comparison against frozen baseline;
explanation of every deviation.

Known environment failure: `tests/test_h0.py::test_symlink_escape_is_blocked`
must remain classified as environment-related only if its underlying
Windows privilege/environment cause remains unchanged. Do not hide a new
failure behind that classification. If the cause changes, reassess
independently.

---

## 20. Fingerprint and Baseline Integrity

At the beginning and end of every blocker:

1. verify frozen milestones
2. verify fingerprints
3. verify no unrelated frozen work changed
4. verify regression baseline
5. record intentional modifications
6. record new fingerprints after freeze

The evidence must reconstruct:

```
BEFORE
  -> AUTHORIZED CHANGE
  -> TARGETED TESTS
  -> FULL REGRESSION
  -> ADVERSARIAL VERIFICATION
  -> FABLE
  -> CLAUDE (branch-level)
  -> AFTER
  -> OWNER DECISION + JAVED
  -> MERGED PR = FREEZE
```

---

## 21. Required Evidence Record

For every blocker record:

```
BLOCKER:
STATUS:
MILESTONE:
AUTHORIZATION:
ROOT CAUSE:
EXISTING DESIGN:
PROTECTED INVARIANT:
ARCHITECTURAL DECISION:
IMPLEMENTATION:
FILES CHANGED:
TARGETED TESTS:
TARGETED RESULT:
CONCURRENCY EVIDENCE:
ADVERSARIAL ATTACKS:
ADVERSARIAL RESULTS:
FULL SUITE RESULT:
FABLE REVIEW:
FABLE VERDICT:
FINGERPRINT BEFORE:
FINGERPRINT AFTER:
REGRESSION BASELINE:
RESIDUAL LIMITATIONS:
FREEZE DECISION:
```

Do not replace evidence with "looks good", "tested", "verified", "safe", or
"should be fixed".

---

## 22. Final H0 Certification Pass

After all five blockers have individually passed and been frozen, perform a
fresh independent final certification pass. Do not merely concatenate
previous conclusions.

**Verify independently — Architecture:** safety boundaries intact;
orchestration boundary intact; T1 frozen; M1/M1b frozen; approval semantics
sound; idempotency atomic; recovery coordination correct; C4 topology
matches selected documented option; C5/C-N1 preserved; audit tamper
detection works within stated trust model.

**Regression:** run the complete suite again. Record exact results.

**Adversarial:** attempt to break the complete H0 foundation independently.

**Fable:** obtain final Fable review. Fable must explicitly assess whether
the evidence supports `H0 CERTIFIED`.

---

## 23. Certification Criteria

In this section and section 24, "declare" means: Claude reports, with
evidence, that a branch meets the criterion and is ready for human review
(branch-level, owner decision A10). The official declaration on master is the
owner's (Aditya's) decision, confirmed by Javed, through a merged pull request.
Claude's reports use the branch-level labels of section 0 (`FOUNDATION: GREEN
(candidate)`, `H0: CERTIFICATION CANDIDATE`, `ORCHESTRATION: READY TO BEGIN
INTEGRATION (candidate)`, `TIER 1 READY: CANDIDATE`); the unqualified labels
below name the criteria the owner decides on.

Declare `FOUNDATION: GREEN` only when every load-bearing H0 blocker has
executable evidence of closure.

Declare `H0: CERTIFIED` (branch report: `H0: CERTIFICATION CANDIDATE`) only when: all five blockers are closed; required
architectural decisions are resolved; targeted tests pass; full regression
is understood; adversarial verification passes; Fable accepts the evidence;
frozen fingerprints are intact; no safety invariant has been weakened;
residual limitations are explicitly documented.

Report `ORCHESTRATION: READY TO BEGIN INTEGRATION (candidate)` (branch
level, before the H0 certification pull request is merged) when the branch evidence shows the H0 certification
criteria above are met and the foundation supports the existing orchestration
boundary. The official `ORCHESTRATION: READY TO BEGIN INTEGRATION` additionally
requires official H0 certification (owner decision, confirmed by Javed, merged
pull request).

Report `TIER 1 READY: CANDIDATE` (branch level) when the branch evidence
shows no remaining foundation blocker prevents Tier-1 integration; this is
reported, and section 24's stop applies, **before** the H0 certification pull request is merged, so the owner can
review it. `TIER 1 READY: YES` (official) requires, in addition, that H0
certification is official (owner decision, confirmed by Javed, merged pull
request). Readiness is not authorization: Tier-1 construction starts only
after a separate owner authorization (section 24).

---

## 24. Mandatory Stop Condition

The moment evidence honestly supports the branch-level report:

```
FOUNDATION: GREEN (candidate)
H0: CERTIFICATION CANDIDATE
ORCHESTRATION: READY TO BEGIN INTEGRATION (candidate)
TIER 1 READY: CANDIDATE
```

**STOP.** Do not continue engineering. Do not begin: O1–O10; Tier-1 feature
development; production `/route` wiring; autonomy expansion; unrelated
hardening; cleanup; refactoring.

**Report:**

1. branch-level certification result (ready for the owner's decision; not official until merged)
2. exact evidence
3. final regression baseline
4. final frozen fingerprints
5. exact work remaining before Tier-1 construction
6. explicitly deferred non-blocking findings
7. environmental limitations

Then: **WAIT FOR EXPLICIT AUTHORIZATION BEFORE BEGINNING TIER-1
CONSTRUCTION** — an owner decision (Aditya), confirmed by Javed, separate from
and after the merged certification pull request.

---

## 25. Failure / Stop Conditions

Stop immediately and report if:

- architectural decision unresolved
- existing architecture insufficient and no authorization exists
- blocker cannot be closed without inventing architecture
- targeted tests expose an unresolved defect
- full regression has an unexplained failure
- adversarial verification is FAILED
- adversarial verification is UNRESOLVED
- Fable rejects the milestone
- frozen fingerprint unexpectedly changes
- unrelated frozen milestone changes
- evidence is insufficient
- repository contradicts the handover on a material certification fact

Do not: paper over the blocker; downgrade the standard; relabel failures;
silently alter the architecture; declare certification because the
remaining issue appears inconvenient.

---

## 26. Governing Principle

The objective is not to make H0 appear complete. The objective is to make
the evidence strong enough that an independent engineer, without trusting
the author, can conclude:

> The H0 foundation satisfies its required safety and orchestration
> invariants; the known load-bearing blockers have been closed; the changes
> survived regression and independent adversarial review; the frozen
> decisions remain intact; and Tier 1 could safely begin once the owner
> certifies H0 through a merged pull request and separately authorizes
> Tier-1 construction.

Therefore:

```
NO EVIDENCE                       -> NO CLAIM
NO ADVERSARIAL PROOF               -> NO SECURITY CLOSURE
NO FABLE ACCEPTANCE                -> NO FREEZE
NO ARCHITECTURAL AUTHORIZATION     -> NO ARCHITECTURAL CHANGE
NO FROZEN-STATE AUTHORIZATION      -> NO REOPENING
NO OWNER DECISION + MERGED PR      -> NO FREEZE / NO CERTIFICATION
NO H0 CERTIFICATION                -> NO TIER 1

H0 -> CLAUDE BRANCH-LEVEL -> OWNER DECISION + JAVED -> MERGED PR = CERTIFIED
   -> SEPARATE OWNER AUTHORIZATION (+ JAVED) -> TIER-1 GO
```

**Begin with repository reconciliation. Do not implement Blocker 1 until
reconciliation is complete and the required M1/M1b reopening authorization
(an owner APPROVE per section 5) has been explicitly recorded.**
