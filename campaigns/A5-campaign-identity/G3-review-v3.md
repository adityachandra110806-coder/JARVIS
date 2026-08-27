# G3-review-v3 — Third Independent Review

Status: **FAIL** (two disclosed, non-safety-critical findings; per this
campaign's own rule, any defect found means the gate is not PASS,
regardless of the reviewing model's own summary judgment)

Reviewing: `core/campaign_registration.py`/`core/campaign_state.py` at
commit `f35494c`, verified current at `1e404f6`.

## Independence

Third, separately-invoked blind Fable review, no memory of rounds 1-2,
per `DECISIONS.md` D6.

**Note on the reviewer's own verdict language**: the review itself
concluded "PASS, with one real (non-blocking) finding." This campaign's
own governing rule ("If G3 finds a defect: G3 FAIL. Do not declare
PASS.") is stricter than that summary judgment, and this artifact
applies the campaign's rule, not the reviewer's own characterization —
consistent with "never turn BLOCKED into PASS through wording" and
"do not reinterpret the requirement to make the gate pass." Both
findings below are real; neither is safety-relevant, both are
disclosed and routed properly rather than argued away.

## Items 1, 2, 3, 5 — PASS, cumulative confidence now very high

- **Item 1** (TOCTOU fix itself): reproduced under BOTH deterministic
  hooking AND 40-trial natural-timing races (zero hooks), through both
  `recover()` and `register()`'s delegation. 80/80 trials: honest
  `"registered_but_campaign_terminated"`, zero misreports.
- **Item 2** (`RuntimeError` fallback correctness): stress-tested in
  both directions — 0/120 false alarms on legitimate concurrent
  traffic, correctly raised on a manufactured illegitimate third state,
  correctly no-ops when abandon races in after a legitimate win,
  correctly serializes when 5 abandons race each other. The reviewer's
  own test harness hit a false positive first (`BrokenBarrierError` is
  a `RuntimeError` subclass, initially miscounted) — caught and fixed
  before drawing conclusions, disclosed rather than silently corrected.
- **Item 3** (downstream consumers misled by the accepted orphaned
  commit): confirmed, by repository-wide search, that nothing outside
  this module's own tests references it yet, and the two other real
  `DecisionLedger` consumers (A1's `objective_selector.py`, A2's
  `planner.py`) use entirely disjoint `decision_id` namespaces. No
  live exposure.
- **Item 5** (regression re-verification): fresh 3x run, 28/28/28,
  stable; real subprocess crash injection, concurrent recovery, the
  original-vs-recovery race, ABA/terminal-dead-end all independently
  re-confirmed.

## Item 4 — finding: the "existing precedent" justification in `G0-design-v3.md` does not hold up

The reviewer gave a specific, evidenced independent judgment, not a
vague objection: `G0-design.md` §1 itself scopes this module as
excluding "A5's full contract-level campaign lifecycle vocabulary,"
meaning the Attack-7 precedent `G0-design-v3.md` cited (registration
remaining COMMITTED after a campaign reaches a contract-level TERMINAL
lifecycle state) is about a *different, unbuilt* system, not this
module's own `registering`/`registered`/`terminal` machine. Within
this module, a `REGISTERED` row can never become `terminal` at all
(`abandon_stuck_registration()` unconditionally no-ops once
`state != REGISTERING`, confirmed empirically) — so the literal
sequential scenario the cited precedent describes cannot even occur
here. The TOCTOU case is structurally different: `is_authorized()` is
`False` for the entire lifetime of the affected campaign, never
briefly `True` the way the cited precedent's scenario implies.

**This does not change the decision** (accept the orphaned commit, fix
only the return value) — the reviewer explicitly found it "still
independently defensible on its own safety merits" given
`is_authorized()` never leaked across every trial in every round. It
changes only the *stated justification* for that decision.

## Item 6 — finding: return-value vocabulary is under-documented and under-tested

`recover()` has 8 distinct string outcomes plus a `RuntimeError` path,
not the 7 the design implied. Specifically:
- `recover()`'s own docstring omits `"already_confirmed_by_someone_else"`
  from its "Returns one of" list, even though it is genuinely
  reachable (reviewer constructed a race proving this) and even though
  `register()`'s docstring *does* mention it — an inconsistency within
  the same file.
- Of 8 outcomes, only 4 are asserted by exact value anywhere in the
  shipped test suite. `confirmed_lost_race` — the exact legitimate
  counterpart this whole round's fix depends on correctly
  distinguishing from the new `registered_but_campaign_terminated` —
  is never exercised through `recover()`'s actual branch logic by any
  shipped test (the nearest test bypasses `recover()` and calls
  `cs.transition()` directly).

**Severity**: real, but explicitly not safety-relevant —
`is_authorized()` was independently re-verified correct in every
constructed state across roughly 250 cumulative trials in this review
alone. This is a documentation-accuracy and test-coverage gap, not an
authorization or atomicity defect.

## Classification

Both findings are **implementation/documentation-level, not
architectural** — neither changes any decision already made; both are
closable without a new design gate:
- Item 6: correct `recover()`'s docstring, add tests exercising
  `confirmed_lost_race` and `already_confirmed_by_someone_else` by
  exact value through the real function (not a bypassed CAS call).
- Item 4: does not require touching code. Requires a short, honest
  correction to the campaign record — not a rewrite of
  `G0-design-v3.md` (history is preserved, never overwritten), but a
  new, small addendum restating the decision on its actual,
  independently-sufficient basis.

## Verdict

**G3-v3 FAIL** (both findings disclosed, neither safety-relevant, both
routed to closure rather than argued away or silently patched).
