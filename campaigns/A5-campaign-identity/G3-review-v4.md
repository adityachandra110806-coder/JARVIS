# G3-review-v4 — Fourth Independent Review

Status: **PASS** (one trivial docstring nit found and fixed inline;
not routed through a new gate cycle — see rationale below)

Reviewing: `core/campaign_registration.py`/`core/campaign_state.py` at
commit `ed3ff96`, verified current at `a2a1ec1`.

## Independence

Fourth, separately-invoked blind Fable review, no memory of rounds
1-3, per `DECISIONS.md` D6.

## Items 1-3 — PASS

- **Item 1** (do the two round-3 regression tests genuinely test what
  they claim?): traced both against `recover()`'s real control flow,
  confirmed each hook fires in the exact window its outcome's docstring
  claims. Went further than reading: copied the repo to a scratch
  location and mutated `recover()`'s final branches three ways
  (swapped, merged, and one branch removed) — each mutation was caught
  by the tests (the swap and merge caught by the round-2 TOCTOU tests
  too; the removal caught only by the new
  `already_confirmed_by_someone_else` test). This is real mutation
  testing, not just code-reading, and it confirms the tests are not
  accidentally weak.
- **Item 2** (docstring accuracy): all 8 outcomes plus the
  `RuntimeError` fallback traced against the actual code — each
  genuinely reachable, each description accurate. Confirmed by grep
  that the retracted Attack-7 precedent citation no longer appears
  anywhere in the module.
- **Item 3** (regression): 30/30, three stable runs. ABA, terminal
  dead-end, and the original TOCTOU fix each independently
  re-verified directly. `core/decision_ledger.py` confirmed unmodified
  by git history (only its original `138f757` commit).

## Item 4 — fresh angle: `abandon_stuck_registration()`'s own TOCTOU exposure

Chosen as the highest-value untried angle: does `abandon_stuck
_registration()` have a bug analogous to what round 2 found in
`recover()`? Traced the code: single `read()` then a single atomic CAS
`transition()` — the same pattern as everywhere else in this module.
Any concurrent change makes the CAS fail cleanly (returns `None`),
never a false success; unlike `recover()`'s original bug, this
function's contract (`Optional[int]`, no ambiguous-success vocabulary)
has no "which honest string do I report" surface to get wrong in the
first place.

Backed by a real stress test: 150 trials of true-thread concurrent
`register()` vs. `abandon_stuck_registration()` with randomized timing
offsets — 0 violations, 0 errors, checking generation sanity,
`is_authorized()` never `True` on a `TERMINAL` row, and at most one
committed `DecisionLedger` row throughout.

**Minor finding**: `abandon_stuck_registration()`'s docstring's example
list ("already registered, already terminal, or generation stale")
omitted the case where the campaign was never registered at all (no
row exists). Confirmed empirically reachable and handled correctly;
purely a documentation omission, not a correctness gap.

## Disposition of the item 4 finding

**Fixed inline, not routed through a new G0/G1/G2 cycle.** This is a
one-line addition to an informal example parenthetical (not an
enumerated formal contract the way `recover()`'s "Returns one of" list
is) — the underlying behavior was already correct and already
empirically verified by the reviewer before flagging it. The reviewer's
own framing: "optional polish, not a gate-blocking defect... I'd leave
it to the team's judgment." Judgment applied: fixed directly
(`core/campaign_registration.py`), re-ran the full 30-test suite
(`30 passed`), no new design or behavior change, no independent
re-review warranted for a documentation-only, zero-risk edit — routing
this through a full adversarial cycle the way rounds 1-3's genuine
defects were would not be proportionate. This is recorded here
transparently rather than silently folded in, so the record shows
exactly what was found and exactly why it didn't need the full
process.

## Overall Verdict

**PASS.** Four independent review rounds, cumulative: two genuine
safety-relevant defects found and closed (`G3-review.md`,
`G3-review-v2.md`), two non-safety documentation/coverage gaps found
and closed (`G3-review-v3.md`, this round), zero defects found in
`core/campaign_state.py` across any round. This round's own fresh
angle (`abandon_stuck_registration()`'s TOCTOU exposure) found nothing
beyond a trivial docstring nit, now fixed. No further findings
outstanding.
