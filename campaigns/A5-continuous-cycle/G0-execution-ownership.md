STATUS: DESIGN ONLY
A5: NOT AUTHORIZED
IMPLEMENTATION: STOPPED
M8: NOT STARTED

# A5 Continuous-Cycle Driver (§6) — G0, Architecture Feasibility Determination

Commissioned as Decision C's "§6 Architecture Feasibility Gate": before
designing a fourth mutual-exclusion mechanism, determine whether the
problem is solvable as framed, and if so, find the *smallest* architecture
that actually establishes the required guarantee. `G0-design.md`,
`G0-design-v2.md`, `G0-design-v3.md`, `G1-review.md`, `G1-review-v2.md`,
`G1-review-v3.md` are preserved unmodified as historical evidence and are
a hard constraint on this document (§1 below).

## 1. Historical constraint

Three prior attempts, all empirically disqualified under real adversarial
and real natural-scheduling conditions:

1. Read occupancy, then separately call AUTHORITY — not atomic. 10/10.
2. Atomic self-transition immediately before AUTHORITY — proves
   exclusivity only at the CAS instant, not for AUTHORITY's duration.
   100% targeted, 7.5% natural.
3. A second atomic self-transition immediately before EXECUTE — same
   defect, worse outcome, because EXECUTE's real duration (median
   141.8ms) is ~200x AUTHORITY's (737µs). 100%/100%/96%.

**Disqualified, permanently, by this document**: *a point-in-time
`CampaignStateStore.transition()` check performed immediately before an
occupancy-uncoupled call is not an execution mutex, regardless of which
boundary it is placed before.* This is not revived under any name below.

## 2. Repository-grounded execution model (repository-visible subset)

Traced from source, not memory:

- **`core.coordinator.run_coordinator_cycle()`** (frozen, M7): one-shot.
  Calls `evaluate_cycle()` (A5), then `run_planning_cycle()` (A2/AUTHORITY,
  minting a fresh `mission_id` **before** any occupancy check), then
  performs occupancy acquisition. **Critical, previously under-weighted
  fact**: the occupancy CAS and the handoff publication are the *same*
  `cs.transition(resource_key, expected_generation, AVAILABLE, ACTIVE,
  handoff_payload)` call — the payload written by the winning CAS
  *contains the mission_id itself*. A losing caller's `transition()` fails
  the WHERE clause and returns `None`; it never gets to write its own
  `mission_id` into the shared occupancy row, so its own already-committed,
  already-orphaned `DecisionLedger` plan is never visible to anything that
  reads occupancy. This function is not currently called by any production
  trigger — only by its own test suite and by this campaign's design
  documents (`git grep run_coordinator_cycle`: 9 files, all tests/docs).
- **`core.coordinator.read_handoff()` / `release_occupancy()`** (frozen,
  M7): read-only / single-attempt release. No authorization check. No
  automatic release, by explicit design.
- **`~/.claude/skills/route/SKILL.md` §2A**: `/route`, given an
  `objective_id`, calls `read_handoff()`, then a **fresh**
  `evaluate_cycle()` recheck, then executes the handoff's `mission_id`/
  `steps` through §4's per-step loop — **never regenerates `mission_id`**;
  it takes it verbatim from the handoff.
- **`core.route_entrypoint.run_one_step()`** (frozen): the *only* place
  `/route` constructs a `MissionRunner`. Public function, callable
  in-process, not only as a subprocess. Calls `MissionRunner.run_step()`
  for exactly one step.
- **`core.mission_runner.MissionRunner.run_step()`** (frozen): kill
  switch → autonomy → scope → approval-binding recheck → **GATE 6**
  (`IdempotencyLedger.resume_action()`, read-only preview, allowed to
  race) → GATE 5 (recovery reservation, only if `step["service"]` is set)
  → **GATE 7** (`IdempotencyLedger.claim()`, the real admission decision)
  → dispatch → `complete()`/`fail()` (lease-token-gated). `step_payload()`
  (the thing hashed into the ledger key) is `{step_id, action,
  description, service, write_paths, args}` — deterministic, no
  correlation_id, no caller identity, no timestamp.
- **`core.idempotency.IdempotencyLedger.claim()`** (frozen): a single
  atomic `INSERT ... ON CONFLICT(intent_key) DO NOTHING RETURNING`,
  falling through to a re-read-and-decide routine on conflict — the exact
  same proven SQLite single-writer-serialization pattern already verified
  clean at 25/25 and 15/15 for `CampaignStateStore.transition()`. Two
  concurrent callers racing `claim()` for the identical
  `(mission_id, step_id, payload_hash)`: exactly one gets
  `ResumeAction.RUN`; the other gets `SKIP` (already `COMPLETED`) or
  `ESCALATE`/`VERIFY_FIRST` (still `IN_FLIGHT`) — **never RUN twice**.
  Dispatch happens strictly after `claim()` succeeds, gated on the same
  `lease_token` all the way through `complete()`/`fail()`.
- **`core.coordinator.translate_plan_to_steps()`** (frozen): never sets
  `risk_tier`, so every coordinator-originated step is
  `UNDECLARED_RISK_TIER == 3` by `Step`'s own documented fail-closed
  default — Tier-3, human-approval-gated. Never sets `service`, so
  coordinator-originated steps never enter `RecoveryExecutor`/
  `RecoveryGuard`.

## 3. Feasibility determination

**Solvable as framed, with no new primitive.** The three prior failures
were not evidence that the problem is unsolvable — they were evidence
that the wrong pair of identities was being guarded. `run_planning_cycle()`
mints a **new, independent `mission_id`** on every call, before any
occupancy check. Every prior design tried to stop two *already-distinct*
mission identities from both reaching EXECUTE, using a mechanism
(occupancy CAS) that was checked but not *coupled* to which mission
identity would exist. `run_coordinator_cycle()` already solves the actual
problem — *which mission_id, if any, gets to exist as "the" mission for
this objective_id* — by making mission-identity-publication the atomic
CAS write itself, not a separate step gated by it. Continuous A5's
driver never used this function. It reimplemented half of it
(`run_planning_cycle()` direct call) and bolted point-in-time gates onto
the other half.

## 4. Question A — where must exclusivity actually exist

Not at EXECUTE. EXECUTE-level duplicate dispatch of the *same* mission_id
is already prevented, atomically, by `IdempotencyLedger.claim()` — frozen,
already reviewed, already the exact "combined transition-plus-dispatch"
mechanism `G1-review-v3.md` named as unbuilt remedy (a). It was never
unbuilt; it was never reached, because continuous A5's design never
produced a mission_id shared with anything else.

Exclusivity must exist at **AUTHORITY's mission-identity publication**:
the moment a `run_planning_cycle()` result becomes "the" plan for an
objective_id, for anyone. `run_coordinator_cycle()`'s existing
transition-with-payload already places exclusivity exactly there.

## 5. Question B — can the two paths be unified

Yes, and this is the whole answer. Continuous A5 should not call
`run_planning_cycle()` directly and should not construct its own
occupancy dance. Continuous A5 becomes a **repeated caller of the
existing `run_coordinator_cycle()`** — the same producer `/route`'s
external-handoff branch already consumes from. There is then exactly one
function in the entire repository that ever mints a mission_id destined
for occupancy, and exactly one atomic write that ever decides which
mission_id, if any, is real for an objective_id — regardless of how many
callers (continuous A5's own loop, any future external trigger) race to
invoke it concurrently.

For EXECUTE, continuous A5 should consume its own published handoff the
same way `/route` does: `read_handoff()` → fresh `evaluate_cycle()`
recheck (per SKILL.md §2A, already mandatory) → `run_one_step()`
(`core.route_entrypoint`, the one existing MissionRunner-construction
call site) → `next_index()`. If a human-driven `/route` session and
continuous A5's own consumption both target the same published handoff
concurrently, both compute the identical `mission_id` (from the one
handoff) and identical `step_payload()` (deterministic, no caller
identity) for the same step — so they collide at the identical
`IdempotencyLedger` key, and `claim()` already arbitrates that atomically.
No new mechanism is required at either boundary.

## 6. Question C — smallest sufficient coordination mechanism

None. Not "the smallest new one" — none. §5's unification makes the
question moot: the two existing, frozen, already-independently-reviewed
primitives (`CampaignStateStore.transition()`, used the way
`run_coordinator_cycle()` already uses it — coupled to the payload it
guards, not a bare permission check; and `IdempotencyLedger.claim()`)
already jointly cover both boundaries once the identity split that caused
the problem is closed.

## 7. Model 1 vs. Model 2

This is Model 2 (detectable collision / single dispatch) at the AUTHORITY
boundary — multiple concurrent `run_coordinator_cycle()` calls may each
run AUTHORITY and each commit an orphaned `DecisionLedger` plan (accepted
per the `campaign_registration.py` precedent, independently re-confirmed
in `G1-review-v3.md`); only one ever becomes the published mission. It
becomes Model 1 (strict single dispatch) at the EXECUTE boundary as a
*consequence* of Model 2 upstream: because only one mission_id ever
exists per occupied objective_id, "two independent mission_ids racing to
execute" is eliminated by construction, not by a second gate — the only
residual EXECUTE-level question (two *consumers* of the *same* mission_id)
is already strict-single-winner via `claim()`.

## 8. Chosen architecture

**Unify continuous A5 onto `core.coordinator.run_coordinator_cycle()` as
its AUTHORITY-and-publication step, and onto
`core.route_entrypoint.run_one_step()` as its EXECUTE step.** No new
class, no new table, no new CAS resource. The "driver" is a loop whose
own novel content is: call `run_coordinator_cycle()`; on `PUBLISHED`,
walk the handoff via `read_handoff()` + fresh `evaluate_cycle()` +
`run_one_step()` + `next_index()`, exactly as `/route` §4 does; on
`OCCUPIED`, do not treat it as an error — it means either this driver's
own prior cycle or a concurrent producer already holds occupancy; on
`NOT_PROCEED`/`NO_PLAN`, stop per §26's existing stop conditions. Release
remains operator-only, unchanged (`release_occupancy()`, per
`core.coordinator`'s own docstring — this document does not touch that).

## 9. Smallest mechanism required

None beyond composing two already-frozen, already-atomic functions in the
order they already support. This is the answer to §0/§13's own question:
the smallest architecture is not a new lock — it is not constructing a
second, parallel, uncoupled AUTHORITY/EXECUTE path in the first place.

## 10. Exact execution boundary protected

`IdempotencyLedger.claim()`'s `INSERT ... ON CONFLICT DO NOTHING`
(`core/idempotency.py`), gating entry to `MissionRunner._dispatch()`
(`core/mission_runner.py`, "THE DISPATCH BOUNDARY" comment) — already
the actual, irreversible, external-side-effect boundary, protected by
existing frozen code, reached only after `CampaignStateStore.transition()`
has already resolved, upstream, which single mission_id is eligible to
reach it at all.

## 11. Crash / restart / recovery consequences

Derived from the chosen architecture, not enumerated freehand:

- **Before AUTHORITY's CAS**: a crash mid-`run_planning_cycle()`, or
  between AUTHORITY and the CAS, leaves at most an orphaned, harmless
  `DecisionLedger` commit (accepted precedent) and no occupancy row
  change. A restarted driver simply calls `run_coordinator_cycle()`
  again; nothing false is recorded as exclusive.
- **While occupancy is ACTIVE, before EXECUTE begins**: the handoff is
  durable (SQLite-backed `CampaignStateStore`). A restarted driver for the
  same objective_id observes `OCCUPIED`/reads the same handoff and simply
  resumes consuming it from step 0 via `next_index()` — this is exactly
  `/route`'s own already-reviewed resume story, not a new one.
- **During EXECUTE**: `claim()` has already written `IN_FLIGHT` before
  dispatch. A crash here leaves the ledger row `IN_FLIGHT`. On resume
  (this driver or a human-driven `/route`), `resume_action()`/`claim()`
  returns `ESCALATE` (no verifier) or `VERIFY_FIRST` (verifier present)
  for the non-`side_effect_free` default — never silent re-run. This is
  "knowledge of ownership" (`IN_FLIGHT`) correctly kept distinct from
  "knowledge the side effect occurred" (unknown, hence escalate), exactly
  per `core/idempotency.py`'s own module docstring purpose.
- **After EXECUTE, before `complete()`/`fail()`**: identical to the
  previous case — the row is still `IN_FLIGHT` until the lease-gated
  write lands, so the same fail-closed `ESCALATE` applies. A crash can
  never be read as proof no side effect happened.

No new recovery authority is created. `infrastructure/guards.py`'s
`RecoveryGuard`/A4 machinery is **not engaged** by this architecture:
`translate_plan_to_steps()` never sets `service`, so coordinator/A5-
originated steps never reach `RecoveryExecutor` or the recovery
admission/blast-radius subsystem Decision D reviewed. If a future
decision extends A5 to recovery-class objectives, that interaction would
need its own, separately authorized design — named here, not solved.

## 12. M7 boundary impact

**No modification to `core/coordinator.py` (or any other frozen file) is
proposed.** `run_coordinator_cycle()`'s docstring already describes a
one-shot function meant to be invoked "Trigger → … → EXIT" — repeated
invocation by a new caller is consistent with, not a change to, its
ratified contract. What changes is *who calls it*: M7's ratification
named no specific production trigger for `run_coordinator_cycle()` (it is
currently called only by tests and by this campaign's own design
documents — no production caller exists today). Authorizing continuous A5
to become that trigger is a governance decision this document identifies
but does not make: it does not modify M7-ratified code, but it does
newly exercise it continuously in a way M7's own campaign did not
evaluate. Council should treat "continuous A5 is an authorized production
caller of `run_coordinator_cycle()`" as its own explicit ratification
step before any implementation, separate from re-litigating M7 itself.

## 13. Decision D dependency

Addressed in §11: no interaction surface exists today, because
coordinator-originated steps are structurally routed away from
`RecoveryExecutor`/`RecoveryGuard`. This is a verified absence, not an
assumed one (confirmed against `translate_plan_to_steps()` and
`RecoveryAwareDispatcher.__call__()`'s `service`-presence branch in
`core/route_entrypoint.py`).

## 14. Named, not solved — the Tier-3 default

`translate_plan_to_steps()` never populates `risk_tier`, so every
coordinator-originated step is Tier-3 (human-approval-gated) by `Step`'s
own fail-closed default. Under the architecture chosen here, that means
an unattended continuous driver reaching `run_one_step()` for its own
published handoff will be `BLOCKED` at the approval gate for every step,
today, as frozen code already behaves — not a gap this document opens,
but a real, structural obstacle to "continuous... without continuous
human prompting" that this document does not resolve or work around.
Consistent with `A5_CONTRACT.md`'s own "A5 must not bypass existing
enforcement merely because it operates continuously": this is named as a
separate, pre-existing, unresolved dependency (a risk-tier-assignment
mechanism for coordinator-originated steps does not exist and is not
designed here), not folded into this document's scope.

## 15. Minimum safety properties

- **Single dispatch**: established — §5/§7/§10, by construction (one
  mission_id per occupied objective_id upstream; one `claim()` winner
  downstream).
- **No stale authority**: established — `CampaignStateStore.transition()`
  and `IdempotencyLedger.claim()` both reject a stale/losing caller by
  generation/lease-key comparison; neither can invalidate a newer valid
  claim, only fail against it.
- **Crash fails closed**: established — §11; `IN_FLIGHT` without a
  completing write always resolves to `ESCALATE`/`VERIFY_FIRST`, never a
  silent re-run.

No weaker property is claimed and none is needed; this document does not
identify a stronger property either.

## 16. Unresolved questions, named explicitly

1. **Governance**: authorizing continuous A5 as `run_coordinator_cycle()`'s
   production trigger (§12) — a Council decision, not made here.
2. **Tier-3 default** (§14) — a real, pre-existing obstacle to unattended
   EXECUTE, not invented by this document, not resolved by it.
3. **Multi-step dispatch model** — resolved in direction, not in full
   spec: unification naturally implies "walk one committed plan across
   cycles via `next_index()`," matching `/route`'s own model, rather than
   replanning fresh every cycle (closing `G0-design-v2.md` §6's Gap D in
   direction only).
4. Carried forward, unchanged: the event-class taxonomy, campaign
   identity, `A5_CONTRACT.md` §26's "undefined event"/"campaign
   completion" stop conditions, `max_cycles`'s numeric value —
   all pre-existing, all out of this document's scope, all still open.

## 17. G1 readiness — attack plan

A fresh G1 must attempt, using real repository mechanisms (real
`CampaignStateStore`, real `DecisionLedger`, real `IdempotencyLedger`,
real `MissionRunner` via `core.bootstrap.Runtime()`, real threads):

1. **Simultaneous competing `run_coordinator_cycle()` calls**, same
   `objective_id`, many trials — confirm exactly one `PUBLISHED`, the
   rest `OCCUPIED`, and that the loser's `DecisionLedger` commit never
   appears in any `read_handoff()` result.
2. **Release/reacquisition collision**: an operator `release_occupancy()`
   call racing a driver's next `run_coordinator_cycle()` — confirm no
   window in which two `PUBLISHED` handoffs coexist for one objective_id.
3. **Concurrent EXECUTE of the same handoff**: continuous A5's own
   `run_one_step()` call racing a human-driven `/route` session's
   `run_one_step()` call against the identical `mission_id`/`step_id` —
   confirm exactly one `DISPATCHED`, the other `SKIPPED`/`ESCALATED`,
   never two real dispatcher invocations.
4. **Crash during the protected interval**: kill the process between
   `claim()` succeeding and `complete()`/`fail()` recording — confirm the
   next `claim()` call for the same key returns `ESCALATE`/`VERIFY_FIRST`,
   never `RUN`.
5. **Natural, untargeted concurrent scheduling**: many trials of #1 and
   #3 with no deliberate timing at all, to establish whether ordinary
   scheduling variance reproduces anything the targeted attacks did not
   already show — matching this campaign's own now-standard bar.

This document makes an empirical claim (§15) that a real G1 pass can
falsify. It does not ask a reviewer to trust the reasoning in §3–§10
without attempting exactly that.
