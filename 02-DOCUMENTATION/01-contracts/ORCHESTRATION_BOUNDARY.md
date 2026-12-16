# ORCHESTRATION BOUNDARY

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Status:** decided and implemented, 2026-08-15. **Updated 2026-08-18:** the
H0 certification campaign (`MASTER_PROMPT.md`, repo root) closed all five
blockers this document's §4b/§14.3 (via `HANDOVER.md`) left open — see
`HANDOVER.md` §15 for the full record. Two in-place updates below
(the guard-reservation-race gap, §"Two known gaps in the audit trail") reflect
that work; everything else in this document is unmodified and still accurate.
This document's own boundary — `MissionRunner` has zero production callers —
is unchanged by that campaign and remains the deliberate Foundation/Tier-1
line; see `HANDOVER.md` §15.8 for what Tier-1 work may and may not assume.

**Correction, recorded 2026-08-26 (A4 definition session): the "zero
production callers" claim above is STALE, not current.** `core/route_entrypoint.py`
(added after this document's 2026-08-18 update, per `HANDOVER.md` §19-area
entries) constructs a real `Runtime` and a real `MissionRunner` and calls
`runner.run_step(step, index)` — verified directly by source inspection this
session (`core/route_entrypoint.py:229,234`), not inherited from prior
narrative. `HANDOVER.md` §19 documents this as the deliberate, real
replacement for the `/route` skill's former prose gate-reenactment, with
`SKILL.md` itself updated to drive `route_entrypoint.py` as a subprocess.
`MissionRunner` therefore has a real production caller today. This does not
mean it is actively dispatching anything on this development machine —
`route_entrypoint.py`'s own `rt.preflight()` hard-stop correctly refuses to
construct a `MissionRunner` at all here, since this host has no OS-level
kill-switch/scope-guard enforcement (advisory only) — but the *code path*
exists and is real, which is the property this section originally claimed
did not exist. The paragraph above is left in place as the historical record
of the Foundation/Tier-1 decision it describes; it is superseded on this one
factual point only, not rewritten.
**Implements:** `HANDOVER.md` §9.1 ("establish the real persisted orchestration
boundary … in writing") and §9.2 (the `assert_running()` design question).
**Code:** `core/mission_runner.py`, `tests/test_mission_runner.py`.

This document exists because the boundary between "JARVIS the repository" and
"the thing driving JARVIS" had never been decided in writing. It was inferred
differently by each session that touched the project, and the safety-critical
half of it — the order in which the gates are called — existed only as prose in
a file outside the repository. This records the decision so a fresh session can
reconstruct it without access to any prior conversation.

---

## 1. What is outside the repository, and stays outside

`/route` is a **Claude Code skill**, defined at
`~/.claude/skills/route/SKILL.md` (293 lines, verified 2026-08-15). It is not a
file in this git repository, it is not importable, and it is not covered by
this repository's tests. That is deliberate, not an oversight.

The following remain skill-level responsibilities and are **not** repository
code today:

| Responsibility | Why it stays outside |
|---|---|
| Interpreting a natural-language mission | Requires a language model. The repository is stdlib-only and has no model client. |
| Planning (Fable 5) | Same. The repository *validates* plans (`core.plan_safety`); it does not produce them. |
| Human approval interaction (`AskUserQuestion` or equivalent) | Obtaining a human's answer is a property of the interface the human is sitting in front of, not of the safety kernel. The kernel's job is to require the answer and record it, which it does. |
| Implementation dispatch (GPT-5.6 Sol via the Codex CLI) | Same as planning: an external tool invocation, in an environment the repository knows nothing about. |
| Codex review and Fable adversarial review | Post-hoc review of a diff, outside the execution path entirely. |

**Consequence to keep in mind:** everything in this column is unverifiable by
`pytest`. That is exactly why the column must stay as small as it can be, and
why the gate sequencing was moved out of it (§2).

---

## 2. What the repository owns, as of this milestone

`core/mission_runner.py` takes over the part of `/route` §4 that is safety
critical and can be made deterministic:

1. **Gate sequencing.** The per-step order — kill switch → recovery
   authorization → autonomy → scope → approval → recovery guard → a
   post-approval safety re-check (kill switch + autonomy, closing the F3
   staleness gap) → idempotency → intent → authorization → dispatch →
   outcome — is now executed by code, in
   one place, and is asserted by tests that count dispatches rather than
   merely checking that an exception was raised.
2. **Correlation-ID derivation.** `derive_correlation_id(mission_id, step_id)`
   is deterministic (SHA-256, not the process-randomized builtin `hash()`) and
   produces an ID that passes `core.identity` STRICT validation. `/route` §4.6
   required this to be reproducible but specified it only as "e.g. a stable
   hash of the two" — two sessions choosing two derivations means a resumed
   mission reads an empty audit trail.
3. **Idempotency bookkeeping.** `IdempotencyLedger` gets its first production
   caller: `resume_action()` before every dispatch, `begin()` before the tool
   call, `complete()`/`fail()` after.
4. **The dispatch boundary.** Exactly one call site,
   `MissionRunner._dispatch()`, reached only after every gate above it passes.
5. **Audit bookkeeping.** `record_intent` / `record_authorization` /
   `record_approval` / `record_outcome`, in the phase order `AuditLog`
   documents.

**What the runner deliberately does not do:** every gate decision is a call to
an existing public method on an existing class. It has no
`force=`/`override=`/`trust=` parameter, never calls
`AutonomyDial.set_level(..., operator=True)`, and never calls
`RecoveryGuard.reset_breaker()`.

It is not, however, policy-free, and an earlier draft of this document claimed
it was. It owns two local constants, both fail-closed, both named rather than
inlined so that a change in `core/autonomy.py` has one obvious place to land
here:

- `HUMAN_APPROVAL_TIER` (= 3) — which tier band is the human-approval path
  rather than an autonomy-level block, mirroring `_MAX_UNATTENDED_TIER`, in
  which no level admits Tier 3.
- `UNDECLARED_RISK_TIER` (= 3) — the tier assumed for a step that declares
  none, so a malformed plan is treated as maximally dangerous.

Everything else about tiers, scope, blast radius, and idempotency is read from
the module that owns it.

### Injected, never implemented

`dispatcher`, `approver`, and `health_check` are constructor arguments. This is
the seam: the skill supplies them, the repository sequences them. Two rules
follow from it, and both are enforced in code and tested:

- **No `approver` means every step needing approval is DENIED.** Absence is not
  consent — the same rule `RecoveryAuthorizer.from_config()` already applies to
  a missing config entry.
- **No `health_check` means a recovery step is refused before dispatch.**
  `RecoveryGuard.end_attempt()` requires the *post-action* health result, "not
  the restart command". With no probe injected there is no honest value to
  pass, so the recovery does not happen rather than have its guard state
  inferred from the dispatch result.

**This is not the complete list of injected surface.** `guard_provider`
(`Optional[Callable[[str], RecoveryGuard]]`) and `ledger`
(`Optional[IdempotencyLedger]`) are also constructor-supplied, and `rt: Any`
carries every one of the five safety gates the runner calls
(`rt.kill_switch`, `rt.autonomy`, `rt.scope_guard`, `rt.recovery`,
`rt.audit`). `guard_provider` is qualitatively different from `dispatcher`/
`approver`/`health_check`: those three act *after* a gate has already
decided; a `guard_provider` returning an object whose `may_recover()` always
allows *substitutes* the recovery gate itself — breaker, debounce, cooldown,
and rolling budget all defeated in one line. It is not given a typed
`Protocol` in the "MissionRunner injection contract" milestone below because
`RecoveryGuard` is already a concrete class — a stronger static contract than
a `Protocol` would add. The point recorded here is completeness, not missing
typing: an audit of "what can an external caller influence" that stops at the
three named callables undercounts the real injected surface by two more
callables and the entire gate-bearing `rt` object.

### Two known limitations of the injection seam, left open

Added by the "MissionRunner injection contract" milestone (2026-08-16, three
`typing.Protocol`s — `Dispatcher`/`Approver`/`HealthCheck` — plus a `Step`
`TypedDict`, all in `core/mission_runner.py`, static typing only). `Protocol`
constrains call *signatures*. It constrains neither of the following, and was
never intended to:

1. **An injected callback can mutate the step dict it is handed**, including
   after earlier gates have already examined it. Not hypothetical: `run()`
   holds the same dict object by reference throughout the walk (`step =
   steps[index]`, passed unchanged into `run_step()` and into
   `_next_index()`), and `_next_index()` reads `on_success`/`on_failure`/
   `next` from that same object *after* the dispatcher has already run, with
   only a range check (`0 <= index < len(steps)`) — not a forward-only check,
   which is `plan_safety`'s job and already ran before dispatch. A dispatcher
   that sets `step["on_failure"] = 0` and then raises produces a FAILED
   outcome whose `on_failure` target re-enters step 0; if step 0 previously
   FAILED, `IdempotencyLedger.resume_action()` maps FAILED to RUN (§4b item 2
   below) and the step dispatches a second time for real. This is the exact
   outcome `_assert_supported_budget()` raises `UnsupportedPlanBudget` to
   prevent for `allow_backward_edges=True` plans — reachable here without
   that flag ever being set. The same mechanism reaches the audit trail:
   `write_paths_of()`, `dependencies_healthy`, `side_effect_free`, and
   `verifier` are all read from the step *after* the approval calls at GATE
   4/5, so an approver that mutates `write_paths` between the scope check
   (GATE 3) and the audit intent record (GATE 7) produces an INTENT row
   naming paths `ScopeGuard` never saw. `_ask_approval()` defensively copies
   the *reasons list* (`list(reasons)`) before handing it to the approver;
   the step dict is passed by reference, with no equivalent copy.

2. **An injected callback can capture and use surrounding runtime state** via
   ordinary Python closure semantics — e.g. a dispatcher closure that also
   holds a reference to `rt` and calls `rt.autonomy.set_level(...,
   operator=True)` directly. Nothing in this module prevents a closure from
   holding whatever its constructing scope already holds. `MissionRunner`
   itself never does this — `test_runner_never_escalates_privilege` proves
   that at the AST level — but it cannot prove the same about code it did
   not write.

Closing either limitation requires a capability/process-isolation redesign —
e.g. a defensive copy or `MappingProxyType` at the dispatch boundary for (1),
and a genuinely least-privileged process boundary for (2) — materially larger
than a typing-only change and out of scope for the milestone that added the
Protocols. Recorded here, in the durable reference this file exists to be
(see the opening paragraph), rather than only in a dated session handover
that will itself eventually be pruned.

### The approval-ordering principle

> **No human is ever asked to approve something an unconditional gate will
> refuse.**

An approval prompt for a foregone refusal is worse than useless: it spends the
operator's attention on a decision that has no effect, and it teaches them that
approving is inconsequential. So every gate whose verdict no human can change is
evaluated *before* the approval prompt, even where `/route` §4 lists it after.
The reordering is safe in one direction only, and that direction is the reason
it is permitted: these gates are read-only and unconditional, so consulting them
earlier can only ever *remove* a prompt, never create a path to execution.

Two gates are hoisted under this principle:

1. **The permanent-deny check** (`RecoveryAuthorizer.authorize()`, §4.5b) runs
   before the Tier-3 prompt at §4.3a. A `FORBIDDEN` service is refused with no
   human consulted.
2. **The scope check** (`ScopeGuard.check_path()`, §4.4) likewise runs before
   the Tier-3 prompt. A step declaring a write to a governance file is refused
   without an approval prompt; `check_path()` has no override and never will,
   so the answer could not have mattered.

### The planner never sets its own risk tier for a recovery

A plan step's `risk_tier` is a claim the planner makes about its own action, and
the planner is an LLM — the component this repository exists to constrain. For a
service recovery, `RecoveryAuthorizer.authorize()` computes the tier
independently from operator-owned configuration: Tier 2 for a pre-authorized
service inside the blast radius, Tier 3 for everything else.

Where both numbers exist, the runner gates on:

> **`effective_tier = max(declared_tier, authoritative_tier)`**

A plan may over-declare risk — that is always safe and is honoured, so a step
declaring Tier 3 still takes the human-approval path even when the authorizer
would have allowed Tier 2. A plan may never under-declare it: without this,
declaring Tier 1 for a genuinely Tier 2 restart passes `check_execution()` at
`APPROVE_TO_ACT` and dispatches unattended, with no human ever consulted. This
is not a second copy of the recovery policy — the number is read from the
authorizer that owns it, in a single call per step whose result is reused by
every gate below it.

For a non-recovery step no second opinion exists, and the declared tier stands.
That is inherited planner trust, acknowledged by `/route` §2, not something this
milestone can close without inventing an action→tier classifier.

### The autonomy discriminator

`AutonomyDial.check_execution()` refuses for two structurally different reasons,
and `/route` §4.3 handles them differently. **The reason decides which path
applies — never the step's tier alone.** A Tier 3 step at `OBSERVE` matches both
descriptions, and treating it as the tier case would let an in-session approval
dispatch work at a level that forbids every tool call, which the contract
prohibits outright ("Never treat human approval as equivalent to raising the
autonomy dial").

The runner discriminates on the public `AutonomyDial.permits_execution(0)`: a
level that will not run even Tier 0 is a *level* problem whatever the tier, and
produces a BLOCKED step that only an operator raising the dial can unblock. The
private `_MAX_UNATTENDED_TIER` table is never re-derived.

### `request_raise()` is not called by the runner

§4.3b says the skill *may* record the proposal. Doing so requires naming a
target autonomy level, which means re-deriving `core/autonomy.py`'s private
`_MAX_UNATTENDED_TIER` table — duplicating policy the runner must not own. The
skill or the operator can propose a level themselves; the runner reports the
block.

### What the scope check does and does not cover

`MissionRunner` passes each path in the step's declared `write_paths` through
`ScopeGuard.check_path()` before dispatch. **It is not a sandbox.** The
dispatcher receives the step and is not otherwise constrained: a dispatcher that
writes a path the plan did not declare is not checked by anything here. This is
the same limitation `security/scope_guard.py` states about itself — Layer 2 is a
call the filesystem tool must make, and Layer 1 (OS file ownership) is the only
actual boundary. Routing a write through `MissionRunner` confers *auditing and a
declared-path check*, not containment.

### Why ESCALATE and VERIFY_FIRST write no audit row

A resume that lands on `ESCALATE` or `VERIFY_FIRST` writes nothing to the audit
log. That is deliberate. The only refusal row available is AUTHORIZATION `deny`,
and `reconstruct()` resolves that to `DENIED` — asserting the step definitely
did not run, when the whole reason for escalating is that nobody knows whether
it ran. The prior run's INTENT-without-OUTCOME already resolves to `UNKNOWN`,
which is the honest state, and `AuditLog` has no update API by design. Recording
the escalation would therefore have to overwrite a true statement with a false
one. The escalation is surfaced in the returned `MissionReport` instead, which
is what `/route` §6 reports to the operator.

### The step schema is this runner's boundary, not plan_safety's

`validate_plan_graph()` proves the branch *graph*: indices in range, forward-only,
acyclic, bounded, reachable. It inspects none of the step fields the gates read —
its own docstring says `risk_tier` is "consumed later … not by
`validate_plan_graph` itself". Between that proof and the gates there was no
schema contract at all, and Python's coercions filled the gap in the attacker's
favour:

- a bare string is iterable, so `write_paths="pytest.ini"` iterated to ten
  single characters and `ScopeGuard` never saw the path (the variant with a `/`
  in it is caught only by accident, via the workspace-escape check);
- `bool` is an `int` subclass, so `risk_tier=False` read as Tier 0;
- `bool("false")` is `True`, so a string-typed JSON boolean inverted
  `side_effect_free` and `dependencies_healthy`;
- `""` is falsy, so `service=""` meant "not a recovery step" and skipped the
  authorizer, the guard, and the health-check requirement entirely.

So `validate_step()` now runs over **every step in the plan before step 0
executes**, and rejects a present-but-wrong-shaped field rather than coercing
it. Absent optional keys keep their documented fail-closed defaults; what is
refused is a value that a gate would read and act on while meaning something
other than it appears to. `MalformedStep` is raised, nothing dispatches, and no
audit trail is written for a plan that never ran.

### Traversal semantics are a contract, not an assumption

`PlanBudget` is a parameterised contract: `validate_plan_graph()` proves
reachability under whatever budget it is handed. `MissionRunner._next_index()`
implements exactly one of those readings — the strict default, where a step with
no branch key falls through to the next index and a step with any branch key
does not.

Under `PlanBudget(fallthrough_on_unhandled_branch=True)`, `plan_safety` counts a
step with an *inapplicable* branch key as still falling through. A plan
validated that way is certified fully reachable and would then be silently
under-executed here: no exception, no audit row, just a step that never happens
and one fewer entry in the `MissionReport`.

So the runner takes the budget the plan was validated under (`plan_budget=`,
defaulting to strict) and **refuses loudly** — `UnsupportedPlanBudget` — rather
than walk a different graph than the one that was approved. The same applies to
a non-default `branch_keys`, which `_next_index()` reads by name. Only
`max_steps`, `max_depth` and `max_high_risk_steps` are ignored: they bound what
`validate_plan_graph()` will *accept* and genuinely do not change how an
accepted plan is walked.

### A defect in plan_safety's acyclicity proof (found here, owned there)

`allow_backward_edges` was originally left unchecked on that same "only bounds
what is accepted" reasoning. **That reasoning was wrong, and disproving it
exposed a defect in `core/plan_safety.py` itself.**

`_assert_acyclic_and_bounded()` builds its cycle-detection graph from *explicit*
branch-key edges only. It never adds the **implicit fallthrough edge**
(`index → index+1`, taken whenever a step declares no branch key) — even though
`_assert_reachable()` counts that same edge for reachability, and `_next_index()`
walks it at runtime. The acyclicity proof therefore covers a smaller graph than
the one that actually executes.

With backward edges permitted, `on_failure=0` on step 2 plus ordinary
fallthrough `0 → 1 → 2` closes a real cycle `0 → 1 → 2 → 0` that the proof never
examines. Walking it re-enters a FAILED step 0, `IdempotencyLedger.resume_action()`
maps FAILED to `RUN`, and **the step dispatches a second time for real** —
bounded only by this runner's own iteration cap, which then ends the mission
silently. This was reproduced by execution, not reasoned.

The runner therefore refuses `allow_backward_edges=True`. That is the correct
fix *here*, and it is not the whole fix: the proof gap belongs to
`core/plan_safety.py`, affects that module's guarantee independently of this
runner, and is **left open deliberately** — `plan_safety.py` is an existing
production safety module and editing it is outside this milestone. Recorded here
so the next milestone inherits a defect that is written down rather than
rediscovered.

**Correction, recorded 2026-08-19 (pre-Tier-1 readiness review): this proof gap
is CLOSED, not open.** `validate_plan_graph()` (`core/plan_safety.py`) now adds
the implicit fallthrough edge (`index → index+1`) directly into the `edges`
dict *before* `_assert_acyclic_and_bounded()` runs — the exact edge this
section originally said was never added. Verified by direct code reading, not
assumed from a changelog: the addition happens unconditionally per-step,
independent of `allow_backward_edges`. Verified by execution, not just
inspection: `tests/test_patch.py::test_implicit_fallthrough_cycle_is_rejected_when_backward_edges_allowed`
constructs the exact `0 → 1 → 2 → 0` counterexample described above (two
fallthrough steps plus `on_failure=0` on a third) and asserts
`validate_plan_graph()` raises `PlanRejected` with `"cycle: 0 -> 1 -> 2 -> 0"`
— it passes. When this fix landed in `core/plan_safety.py` was not established
by this review (the working tree has carried many uncommitted changes across
several sessions); what matters is that current code and a current passing
test both confirm the gap no longer exists. `MissionRunner`'s own refusal of
`allow_backward_edges=True` (above) is accordingly now a belt-and-suspenders
choice rather than a load-bearing mitigation for a known-broken proof — left
as-is under this review's change-minimization standard, not because it is
still covering for an open defect. `HANDOVER.md` §15.7/§16.5's "still open"
entries for this item are superseded by this note; not rewritten there, per
this project's own preserve-history practice.

A related divergence needs no budget at all: `plan_safety` treats every branch
key present on a step as a real edge, while `_next_index()` gives `on_success`
unconditional precedence over `next`. A step declaring both has an edge the
runner can never take, so its target is proven reachable and silently never
runs — under the **default** budget. The runner refuses that ambiguity
(`MalformedStep`) rather than resolve it by guesswork.

### What an approval actually certifies

An approval must cover the reason approval was required. `AutonomyDial` raises
for Tier 3 without saying anything about *why* the tier is what it is, so the
prompt is assembled from the gates that know: the tier itself, the authoritative
override when the authorizer raised it above the plan's declaration, and — always,
for any recovery step the authorizer will not run unattended — the authorizer's
own reason ("not pre-authorized", "blast radius exhausted this window", "outside
the recovery window").

That last one is not redundant. A plan that *honestly* declares Tier 3 for an
unlisted service produces `risk_tier == declared_tier`, so the override note does
not fire; without the authorization reason the operator would approve a generic
"tier 3" prompt and never learn the service is not authorized for autonomous
recovery at all. The recovery gate re-prompts unless that exact reason text was
already shown, tracked by **what was shown**, not by whether some approval
happened.

### Two known gaps in the audit trail

Recorded rather than fixed, because both are narrow and neither can cause an
unauthorized dispatch.

**The authorization verdict going stale across a human wait — SUPERSEDED by T1, CONFIRMED.**
This gap was originally recorded (not fixed) on the reasoning below, then
independently rediscovered and fixed as milestone "T1" during a later
certification pass, WITHOUT the fixing session having read this section first.
That sequencing is itself a process failure, recorded honestly rather than
papered over. The human architectural authority has since confirmed T1:
**T1 = ACCEPTED, T1 = FROZEN, T1 must not be reverted** (see `HANDOVER.md`
§14.2). This section's original reasoning is preserved below as historical
disclosure of the tradeoff T1 supersedes, not as current policy.

Original reasoning for accepting the gap: `RecoveryAuthorizer.authorize()` was
called once per step, before the autonomy check and therefore before the
approval prompt — which in real use may block for minutes or hours on a human.
An `AUTO_APPROVED` verdict computed before that wait was acted on afterwards
even if concurrent missions had since exhausted the blast-radius window or
crossed an `allowed_hours` boundary. This was accepted as "the deliberate cost
of the single-call design: asking twice would let one step straddle a window
boundary and be decided two different ways," with "the guard's own cooldown and
rolling budget still apply at dispatch time" cited as the backstop.

That backstop claim does not hold under direct reproduction: a certification
probe exhausted the real recovery budget during a simulated approval wait and
confirmed the pre-T1 code dispatched anyway — the guard's cooldown/budget did
not retroactively stop the already-in-flight dispatch. T1 (`core/mission_runner.py`,
the post-approval recheck block near the halt/autonomy rechecks) now re-calls
`authorize()` after approval and refuses dispatch (BLOCKED) if the verdict
downgraded from `AUTO_APPROVED`. This is strictly tightening — it can only
prevent a dispatch that would otherwise have happened, never permit one that
wouldn't have — and the "decided two different ways" downside the original
record worried about is a determinism/consistency concern, not a safety one,
since T1 never converts a stricter verdict into a looser one on recheck.

Resolved: T1 is kept, favoring tightened safety over the original design's
preference for single-call decision-consistency. T1 is implemented, tested,
and independently adversarially reviewed (director-performed, since the
automated Fable review path was unavailable during the session that built
it) — its freeze status is now CONFIRMED, not provisional. See `HANDOVER.md`
§14.2 for the authorization record.

**A guard reservation race can produce a false DENIED — SUPERSEDED, CLOSED under Blocker 3.**
This gap was originally recorded (not fixed) below on the reasoning that it was
"unreachable today, becomes real only when guard state is persisted." Guard state
*is* now persisted — `infrastructure/guards.py`'s `RecoveryReservationStore`
(Blocker 3, 2026-08-18, `HANDOVER.md` §15) makes `RecoveryGuard` admission
genuinely cross-runner/cross-process via a SQLite-backed lease. Rather than
merely reproducing the anticipated race, closing Blocker 3 also *closed* it:
the reservation claim (`guard.begin_attempt()`) was moved in `core/mission_runner.py`
to occur *before* GATE 7's `ledger.begin()`/`record_intent()` calls — a losing
runner today produces zero INTENT rows and zero ledger `IN_FLIGHT` state, so the
"INTENT exists but reconstruct() reports DENIED" understatement this paragraph
originally warned about can no longer occur via this path. Verified by a
dedicated test, `test_shared_recovery_reservation_loser_is_blocked_before_gate7`.

Original reasoning, preserved as historical disclosure of the tradeoff this
supersedes, not as current policy: `may_recover()` is checked at the recovery
gate, but `begin_attempt()` — which takes the lock — ran after the intent rows
were written. If a *shared* guard was already locked by another runner,
`begin_attempt()` raised, the fail-closed handler wrote a second AUTHORIZATION
row with `decision="deny"`, and `reconstruct()` (last row per phase) reported
DENIED even though an INTENT row existed and the ledger held the step
IN_FLIGHT. The audit then understated what may have happened. The ledger's own
resume path still resolved that step to ESCALATE, so re-execution was
prevented; only the audit read was misleading. No guard was shared across
runners in that milestone — `_guard_for()` built one per runner — so this was
unreachable at the time and became real only once guard state was persisted,
which Blocker 3 is exactly the milestone that did.

### Audit phase order: this runner writes approval before intent

`core/audit_log.py` documents the canonical order as
`intent → authorization → [approval] → outcome`. This runner writes
**`approval → intent → authorization → outcome`** for any step that needs a
human, and that is deliberate: `/route` §4.3a obtains approval at the autonomy
gate, while §4.7 requires intent to be committed immediately before dispatch —
several gates later. Recording intent early to match the documented order would
mean writing "the tool call is about to happen" for a step a human has not yet
approved and may refuse.

The two upstream sources disagree; this runner follows `/route`. `reconstruct()`
resolves phases by name and is order-independent, so nothing downstream misreads
it. Stated here because an earlier draft of this document claimed the runner
followed `audit_log.py`'s order, which was an overclaim.

### Correlation identity is not execution history

`derive_correlation_id()` keys on `(mission_id, step_id)`. The
`IdempotencyLedger` keys on `(mission_id, step_id, payload_hash)` — deliberately,
so that a replanned step is a *new* step for dispatch purposes rather than a
resume of the old one.

These two identities do not line up, and the consequence is worth stating
plainly. If a mission is replanned and a step keeps its `step_id` while its
payload changes, the ledger correctly treats it as new work — but both
executions write their INTENT/AUTHORIZATION/OUTCOME rows under the **same**
correlation id. `AuditLog.reconstruct()` resolves a correlation id to a single
state by keeping the last row per phase, so it will report only the most recent
execution. An earlier, genuinely different action dispatched under that same
step id is not visible in its answer.

Nothing is lost or altered: every row is still in `audit_log`, the hash chain
still verifies, and `verify_chain()` still detects tampering. **`reconstruct()`
is a resolution view, not a complete historical query.** Auditing what a step id
actually did across a replanned mission means reading `audit_log` by
`correlation_id` ordered by `seq`, not calling `reconstruct()`.

This is documented rather than fixed. Folding `payload_hash` into the
correlation id would break the property `derive_correlation_id()` exists for —
that a resumed run recomputes the *same* id and finds the trail it wrote before
the interruption — and redesigning correlation or audit identity is well outside
this milestone.

### The conservative UNKNOWN, and a SKIP that disagrees with it

Writes are ordered so that a crash always leaves the *audit* more cautious than
reality, never less:

- `ledger.begin()` and `record_intent()` are committed before dispatch, so a
  crash mid-dispatch reads back as `UNKNOWN` ("MAY have executed").
- `ledger.complete()` is committed before `record_outcome()`.

That second ordering has a visible consequence. A crash between the two leaves
the ledger saying COMPLETED and the audit trail saying `UNKNOWN` — permanently,
since nothing reconciles them and no row may be updated. On resume, the ledger
is what gates re-execution, so the step correctly resolves to `SKIP` and is not
run twice, while the durable audit trail still reports `UNKNOWN` for it.

**This divergence is intended, and the direction matters:** the ledger is
conservative about *doing* (never re-run something that may have happened), and
the audit is conservative about *claiming* (never assert an outcome it did not
witness). An operator reading a mission trail should expect that a step reported
`SKIPPED` by the runner may appear as `UNKNOWN` in the audit, and that this
combination means "it ran, and the crash ate the outcome record" — not that the
two sources disagree about what happened.

### Audit shape for refused steps

A step that never dispatches writes an **AUTHORIZATION `deny` row and no INTENT
row.** `AuditLog`'s INTENT phase means "the tool call is about to happen, and if
you find no OUTCOME the action MAY have executed". Writing INTENT for a refused
step would make `reconstruct()` report `UNKNOWN` for something that provably did
not run — the exact ambiguity the ledger and the audit log exist to remove.
`reconstruct()` resolves an authorization-deny to `DENIED` with
`intended=None`, which is the honest reading.

---

## 3. `assert_running()` before every step is intentional

`HANDOVER.md` §4 recorded this as an open question: Fable's review flagged
`rt.kill_switch.assert_running()` being called before a read-only status-check
step as a possible bug. Reading the contract settles it. `SKILL.md` §4.1:

> `rt.kill_switch.assert_running(context=...)` — re-checked before every single
> step, not just once at the top of the mission. A halt mid-mission must stop
> the mission mid-mission.

and the final prohibition:

> Never proceed past a halted kill switch for any reason, including "the mission
> is almost done" or "this step is read-only" — `assert_running()` is checked
> before every step, not bypassed for convenience.

**Ratified as intentional.** `core/mission_runner.py` implements it exactly:
`assert_running()` is the first *gate* `run_step()` runs — `validate_step()`
precedes it, but that is a schema check on untrusted planner input, not a
safety decision, and rejects before any gate is even reached (§2's F2 fix).
`assert_running()` runs for every step regardless of tier or
side-effect-freedom, and it is called *outside* the runner's exception
handling so that `SystemHalted` can never be downgraded into an ordinary
"blocked" outcome. It is also re-checked a second time, together with the
autonomy dial, immediately after any human-approval wait (§2's F3 fix) — a
real, potentially long wait is the one place "before every step" alone was
insufficient. `tests/test_mission_runner.py` covers both the
halted-at-start and the halted-mid-mission cases by dispatch count.

No change was made to `core/safety.py`, which was working as designed
throughout. The question was about the contract, not the kill switch.

---

## 4. Current ScopeGuard root / JARVIS_WORKSPACE semantics (documented, not changed)

`core/bootstrap.py` builds the guard as `ScopeGuard(repo_root=self.app)`, i.e.
rooted at `JARVIS_APP`. `JARVIS_WORKSPACE` is a separate directory. In the
current runtime environment they are not nested:

```
JARVIS_APP       = C:/Users/<user>/Downloads/jarvis-h0        <- ScopeGuard root
JARVIS_WORKSPACE = C:/Users/<user>/jarvis-runtime/workspace   <- outside that root
```

`ScopeGuard.check_path()` ends with an unconditional workspace-escape check
against `repo_root`. The consequence, verified by reading both files:

> **Every write to `JARVIS_WORKSPACE` raises `ScopeViolation`, and the only
> region JARVIS may write to is its own source repository — minus the
> governance files, which are separately forbidden.**

This is very likely inverted from the intent (a workspace one cannot write to
is not a workspace; a source tree one *can* write to is not a boundary).

**Decision for this milestone: change nothing.** The wiring sits on the
`preflight()` path, which is the go/no-go gate for everything else and
currently has no test coverage of its own beyond what this milestone adds.
Changing the guard's root and adding the first orchestration component in the
same diff would make a failure in either indistinguishable from a failure in
the other. `MissionRunner` calls `check_path()` exactly as `Runtime` wires it
and inherits whatever semantics are in force.

Recorded as the open question for a subsequent, separately reviewed milestone:
should the guard be rooted at the workspace, should the workspace live inside
`JARVIS_APP`, or is "the repo is the only writable region" actually intended?

---

## 4c. Decision record — ScopeGuard containment vs. governance-reporting root

**Status at original writing (2026-08-15): options recorded, decision NOT
made, nothing implemented.** This continued §4's open question rather than
replacing it. Written after independent review by Claude, Codex (real tool
invocation), and Claude-Opus-as-an-explicitly-authorized-session-only-Fable-
substitute (Fable 5 itself was unavailable both times it was attempted —
usage-credits error). All three passes found real errors in the one before
them; this record reflects only claims independently re-verified, tagged
**[TRACED]** (established by reading code) or **[EXECUTED]** (established by
actually running it) per claim, per the practice `HANDOVER.md` already uses
elsewhere in this project.

**Decision, recorded 2026-08-19 (Foundation Exit Audit / freeze session):
Option 3 is SELECTED.** `HANDOVER.md` §15.1 reported this decision as already
made during the 2026-08-18 certification campaign, but this section — the
actual decision record §4c points to — was never updated at that time to
say so; that gap is closed here, not backfilled to read as if it always said
this. Basis for the decision, independently re-verified this session rather
than taken on the prior claim alone: `security/scope_guard.py:156`'s
workspace-escape check (`if not candidate.startswith(self.repo_root +
os.sep) ...`) already unconditionally rejects any write outside
`JARVIS_APP`, and always has — a sibling `JARVIS_WORKSPACE` was never
actually writable through the guard, regardless of this decision. Option 3
(fix the deployment convention: nest the workspace under the app root, and
have `preflight()` assert the topology) is therefore not a new restriction
being chosen over Options 1/2 on stylistic grounds — it is the only one of
the three that matches behavior the frozen, unrelated `check_path()` code
already enforced. Options 1 and 2 remain available as future work if a
genuine need to widen containment beyond a single app-rooted tree arises;
choosing Option 3 now does not foreclose them, since either would only
relax the current constraint, never violate it. `HARDWARE_RUNBOOK.md` has
been updated to match (workspace nested under `JARVIS_APP`, with the
`ReadWritePaths=` and redeploy/`.gitignore` consequences that nesting
requires) as part of this same session.

### The bug, re-confirmed **[EXECUTED, twice independently]**

`core/bootstrap.py:49` — `self.scope_guard = ScopeGuard(repo_root=self.app)`.
`self.app` (`JARVIS_APP`, line 37) and `self.workspace` (`JARVIS_WORKSPACE`,
line 38) are independently-configured env vars; in the real deployed runtime
they are genuinely separate, non-nested trees. A write to the actual
configured workspace is **blocked** as a scope escape
(`security/scope_guard.py:137-141`); a write anywhere inside the source
repository that isn't on the explicit forbidden list is **allowed**. This is
the one consumer that matters at runtime: `core/mission_runner.py:867`, GATE
3, calls `self.rt.scope_guard.check_path(path, operation="write")` for every
declared `write_paths` entry.

### Options considered

1. **Two `ScopeGuard` instances** — one workspace-rooted for
   write-containment (what GATE 3 calls), one app-rooted for governance
   `enforcement_report()`. Requires deciding what `rt.scope_guard` means once
   there are two, and updating whichever callers need which. Not yet
   designed in detail.
2. **Single `ScopeGuard` extended to accept multiple protected/allowed
   roots.** **[TRACED]** `security/scope_guard.py:126` computes the
   pattern-matched relative path against exactly one root; a multi-root
   version must decide which root a given candidate path is relative to
   before that comparison, or reintroduce the separator-normalization-class
   of bug the comment at `:114-125` already documents fixing once.
3. **Keep the app-rooted single guard; fix the planning/deployment
   convention instead** (workspace writes expressed as app-relative paths
   under an allowed subtree). **[TRACED]** Nothing in `preflight()` currently
   asserts *any* intended topology — whichever option is chosen,
   `Runtime.preflight()` needs a check that the configured topology actually
   matches what was decided, or the convention silently drifts again (this
   is how the current bug arose).
4. **REJECTED — naive fix: change `repo_root` to `self.workspace`.**
   **[EXECUTED]** Does not fail the way it first appeared to. `pytest.ini`
   is a top-level entry in `FORBIDDEN_RELATIVE` (`security/scope_guard.py:65`);
   its parent directory *is* `repo_root` itself. Since the workspace root
   must be writable for the daemon to function (`preflight()`'s own
   `workspace_writable` check, `core/bootstrap.py:76`),
   `enforcement_report()`'s parent-writability check (`scope_guard.py:180-182`)
   fires on that one entry unconditionally. Result, confirmed by direct
   execution of `Runtime.preflight()`: `workspace_writable=True` and
   `scope_guard_os_enforced=False` simultaneously — **`preflight()` becomes
   structurally unpassable**, not silently falsely-enforced. (An earlier
   draft of this analysis, from a real Codex review, concluded the opposite
   failure mode — a silent false `os_enforced=True` — reasoning from
   deeper-nested entries like `core/safety.py` whose parent directories
   genuinely wouldn't exist under a workspace root. That reasoning doesn't
   hold for `pytest.ini` specifically, whose parent is the root. Recorded
   here so this document doesn't repeat either an unverified claim or a
   verified-but-wrong one.)
5. **REJECTED — root at `JARVIS_HOME`, covering both trees in one guard.**
   **[EXECUTED]** The obvious "fourth option." Proven unsafe, not just
   imperfect: with `repo_root=JARVIS_HOME`, writes to `data/jarvis_audit.db`,
   `data/jarvis_safety.db`, and `app/core/safety.py` are all **allowed** —
   none of `FORBIDDEN_RELATIVE`'s entries (authored relative to the app
   root) match once the root shifts, and none of the three safety/audit
   databases appear in `FORBIDDEN_RELATIVE` at all; they are protected today
   purely by sitting outside whatever root is chosen. This is a real
   permit-a-write hole, not a reporting artifact.

### Cross-cutting requirement, independent of which option (1–3) is eventually chosen

**[TRACED]** `JARVIS_AUDIT_DB`, `JARVIS_SAFETY_DB`, `JARVIS_AUTONOMY_DB`, and
the halt file are protected today only by physical location (outside
whichever root `ScopeGuard` is rooted at), never by an entry in
`FORBIDDEN_RELATIVE`. Option 5 shows this stops being true the moment the
root widens. Whichever of options 1–3 is implemented should add
absolute-path protection for these regardless — this is strictly tightening
and does not depend on the rest of the decision.

### What this record does NOT do

It does not choose between options 1–3 — that remains open, requires its own
separately-authorized implementation milestone, and per Codex's finding
(independently agreed by the Opus-as-Fable-substitute pass) that milestone's
tests should land together with its implementation, not before. It does not
touch `core/bootstrap.py`, `security/scope_guard.py`, or any test file. The
related, decision-independent DB/halt-file hardening item above is a
candidate for its own small, separately-authorized fast-follow.

---

## 4b. Open defects found by review, deliberately left for a later milestone

Items 1 and 2 were found reviewing the "MissionRunner" milestone that
introduced this document; item 3 was found reviewing the later "MissionRunner
injection contract" milestone. All three are confirmed by execution or direct
code trace, and are **not** fixed here because fixing any of them changes
existing behavior — items 1 and 2 in a production safety module outside their
milestone's mandate, item 3 in `core/mission_runner.py` itself, outside a
milestone explicitly scoped to static typing only. Written down so they are
inherited rather than rediscovered.

1. ~~**`core/plan_safety.py` — the acyclicity proof omits implicit fallthrough
   edges.** See §2. The runner's refusal of `allow_backward_edges=True` blocks
   the one exploitation path that runs through `MissionRunner`, but the proof
   itself remains weaker than it claims for any other consumer.~~
   **CLOSED** (found closed, not fixed here — see the dated correction note
   in §2 above). `validate_plan_graph()` now includes the implicit fallthrough
   edge in its cycle-detection graph; verified by a passing test exercising
   the exact counterexample this item originally described.

2. ~~**`core/idempotency.py` — the FAILED branch of `resume_action()` retries
   blindly.**~~ **CLOSED under milestone M1b** (frozen). The FAILED branch now
   mirrors the IN_FLIGHT branch's `side_effect_free`/`has_verifier` gating
   instead of returning `RUN` unconditionally below the attempt ceiling —
   verified by Codex implementation, direct mutant testing, and independent
   Fable adversarial review; see `tests/test_patch.py`'s FAILED-branch test
   block.

3. ~~**`core/mission_runner.py` — `_probe_recovered()` coerces a non-boolean
   health-check return with `bool(...)` rather than rejecting it.**~~
   **CLOSED under milestone C3** (frozen). `_probe_recovered()` now requires
   `isinstance(result, bool)` — a probe returning a truthy non-bool (e.g.
   `"DOWN"`, or plain `1`, which `isinstance` correctly distinguishes from
   `True`) fails closed as not-recovered instead of being coerced. Verified
   end-to-end through `RecoveryGuard.end_attempt()`'s HALF_OPEN breaker path
   by Codex implementation and independent Fable adversarial review
   (mutant testing confirmed `isinstance` is load-bearing, not `==`/
   truthiness). The `HealthCheck` Protocol docstring above `_probe_recovered()`
   is updated to match.

## 5. What this milestone did not touch

Stated explicitly so a later session does not read implementation into this
document that does not exist:

- **`~/.claude/skills/route/SKILL.md` is NOT modified by this milestone.** It
  still describes §4 in full prose. Amending it to delegate to `MissionRunner`
  is a separate, later change, deliberately deferred so that the repository
  code and its tests land first. Until then, §4 and `core/mission_runner.py`
  describe the same sequence in two places — a known duplication, recorded here
  rather than discovered later.
- `core/safety.py`, `core/autonomy.py`, `security/scope_guard.py`,
  `core/audit_log.py`, `core/bootstrap.py`, `jarvis.env`, and every other
  existing production file are unmodified. This milestone is four new files.
- No planner, model provider, event bus, daemon loop, recovery-state
  persistence, `configs/services.yaml`, or real tool execution was added. Those
  remain absent, as `HANDOVER.md` §6 describes them.
- The halt file at `C:\Users\<user>\jarvis-runtime\halt\HALT` was not removed,
  modified, or bypassed. The tests use their own temporary halt paths.
