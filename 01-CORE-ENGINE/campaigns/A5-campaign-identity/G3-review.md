# G3 — Adversarial Implementation Review

Status: **FAIL**

Reviewing: `core/campaign_state.py` and `core/campaign_registration.py`
at commit `6d9a23d` (verified current at `c409564` at review start).

## Independence

This review was performed by a separate model (Fable), invoked fresh
via the `Agent` tool with no access to this session's design or
implementation reasoning — given only the repository and an
adversarial mandate, per `DECISIONS.md` D6. It read the real,
committed code from disk (not `G2-implementation.md`'s self-report),
ran the shipped test suite itself, and wrote and executed its own
scratch attack scripts (outside the repository, deleted after use;
`git status`/`git diff --stat` confirm zero repository changes from
this review).

## Method

Confirmed `core/decision_ledger.py`'s last commit (`138f757`) predates
every A5-campaign commit and is untouched. Ran
`tests/test_campaign_state.py`/`tests/test_campaign_registration.py`
directly (23 passed, matches G2's claim). Then went beyond the shipped
suite: 6 scratch scripts importing the real modules directly, run
against real on-disk SQLite databases, real threads, real subprocess
crash injection (reusing the shipped worker), and hand-constructed
intermediate states.

## Result Summary

All 15 mandatory attacks plus 4 supplementary checks: **11 PASS
outright, 1 PASS-with-caveat (attack 8), 2 findings that constitute a
real, reproducible defect (surfaced through attacks 8/12/15).**

The `recover()`/`is_authorized()` path — the part every prior G0/G1/
G1-v2 round scrutinized most heavily — held up completely: ABA
prevention (real `DELETE` attempts, single-row and bulk, always
rejected), the terminal dead-end (40 escape attempts across every
predecessor/generation/target combination, zero successes), malformed-
payload fail-closed behavior (named exception, no side-effect write),
the consumer window (every intermediate state independently
reconstructed from scratch, never a false positive), concurrent
recovery and the original-vs-in-progress-recovery race (both re-run
independently with real threads, verified directly against
`DecisionLedger.reconstruct()`), and the one-atomic-statement claim for
the CAS predicate (confirmed by direct code inspection — no separate
pre-check exists anywhere).

## Findings (verbatim from the independent review, not paraphrased down)

### Finding 1 — `register()` does not enforce payload fidelity; can produce two independently-COMMITTED `DecisionLedger` rows for one campaign

**File**: `core/campaign_registration.py`, `register()`, lines 74-92 (as
committed at `6d9a23d`).

`recover()` is correctly bound to replay `decision_payload` exactly as
stored in the durable INTENT row. `register()` has no equivalent
guard — it calls `ledger.propose(decision_id, decision_payload)` using
whatever payload the **current caller** passes, without checking it
against the payload already stored in an existing `resource_state`
row, or checking that row's state at all.

Reproduced two ways against the real, unmodified module:
- **Sequential**: `register(..., "DIVERGE-1", payload_A)` →
  `"registered"`, 1 COMMITTED row. `register(..., "DIVERGE-1",
  payload_B)` (different `objective_scope`/`authorized_by`) →
  `"registered_by_other"`. `DecisionLedger.reconstruct()`: **2 rows,
  both COMMITTED**, same `decision_id`, different `decision_key`.
- **True concurrency**: two threads call `register()` for the same
  `campaign_id` with divergent payloads via a `threading.Barrier`. Same
  result: 2 COMMITTED rows.

This is the exact hazard `G1-review.md`/`DECISIONS.md` D3 spent an
entire round demonstrating and closing — but the closure was applied to
`recover()` only, not to `register()`, the module's *other* public
entry point and the one most exposed to ordinary retry behavior (the
shape `DecisionLedger.propose()`'s own docstring explicitly
anticipates as a caller pattern).

**Severity**: real, not cosmetic. Breaks the module's own documented
"non-negotiable invariant" (`DecisionLedger COMMITTED` as the sole
authoritative fact — there are now two). Does **not** cause
`is_authorized()` to return a false positive in any state Fable could
construct — the sanctioned single consumer gate holds — but any future
code trusting `DecisionLedger` directly, as the module's own docstring
explicitly anticipates, would see an ambiguous, duplicated fact.

### Finding 2 — `register()` doesn't check for an already-`terminal` (abandoned) resource before touching `DecisionLedger`

**File**: same, same lines.

Reproduced: create INTENT, `abandon_stuck_registration()` →
`terminal`, `is_authorized()` correctly `False`. Then
`register(..., "ABANDONED-1", new_payload)`: `existing = cs.read(...)`
is not `None` so `create()` is (correctly) skipped, but `register()`
proceeds unconditionally to `propose()`+`commit()` — **a new COMMITTED
`DecisionLedger` row is created for an abandoned campaign**, no check
of `row.state` anywhere. The final `cs.transition(...)` call correctly
fails (state is `terminal`), so `resource_state`/`is_authorized()`
stay correct — but `register()` returns `"registered_by_other"`,
**falsely asserting success** per its own docstring's stated
contract.

**Severity**: same class as Finding 1 — `is_authorized()` doesn't
leak, but the return-value contract is broken and a second orphaned
COMMITTED fact now exists for a campaign an operator explicitly
terminated.

## Classification

**Design-level, not implementation-only.** `G0-design.md` §8
specified the mandatory payload-fidelity and state-checking discipline
explicitly for the recovery path but never specified equivalent
behavior for `register()`'s own retry/re-invocation case — the
implementation faithfully built what was specified for one entry point
and left the other under-specified, exactly as written. Per this
campaign's own rule ("never patch a design-level defect invisibly
inside G2/G3"), this returns to a design revision (`G0-design-v2.md`),
not a silent G2 patch.

## Verdict

**G3 FAIL.** Routing to G0 revision, then a fresh G1 pass on the
revision, then a G2 fix, then a fresh G3. `G1-review.md`/
`G1-review-v2.md` are unaffected and remain valid for the properties
they verified (all of which independently re-confirmed by this
review); only the `register()` entry point's specification needs
correction.
