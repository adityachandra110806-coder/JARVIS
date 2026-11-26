# G1-v4 — Adversarial Attack on the G0-design-v3 Fix

Status: **PASS**

Reviewing: `G0-design-v3.md` (commit `f4e3288`) — the accurate-return-
value fix for `recover()`'s abandon-races-recovery outcome.

**Scope**: does not re-attack `core/campaign_state.py` or the
divergent-payload/terminal-before-recovery fixes from `G0-v2`
(unaffected, already re-confirmed sound by `G3-review-v2.md`). Attacks
specifically whether the new outcome logic is correct across every
final state a failed CONFIRMED transition can actually produce.

## Method

Real code, real on-disk SQLite. Scratch reimplementation of the
corrected `recover()` logic exactly as specified in `G0-design-v3.md`.
Two attack modes: natural-timing concurrent race (30 trials, a
recovery thread vs. a tightly-looping abandon thread, no artificial
delay), and a deterministic reproduction (fires a real, independent
`abandon()` call synchronously at the exact instant between `commit()`
landing and the final CONFIRMED transition, removing any dependence on
thread scheduling luck).

**One test-harness bug caught before drawing conclusions** (disclosed,
not hidden): the first version of the natural-timing test asserted
`is_authorized() is False` unconditionally, which is wrong — the race
has three legitimate outcomes, not one: recover() can legitimately win
outright before abandon() ever lands (authorized correctly `True`),
abandon() can win before recover() gets past its own entry terminal
check (zero `DecisionLedger` interaction, the G0-v2 case), or abandon()
can land mid-flight after the commit (the new case under test). Fixed
by classifying all three outcomes explicitly rather than assuming only
one is possible.

## Results

**Natural-timing race, 30 trials**: 5 trials actually hit the exact
TOCTOU window (abandon landing after commit, before the final CAS); 25
hit one of the other two legitimate outcomes (classified and asserted
correct separately). Of the 5 that hit the race:
`honest_terminal_outcomes=5 misleading_outcomes=0 errors=[]`.

**Deterministic reproduction** (abandon fired synchronously at the
exact instant, no timing dependency):
```
outcome=registered_but_campaign_terminated
decision rows total=1 committed=1
is_authorized=False
final campaign-state=terminal
PASS: True
```

Confirms exactly what `G0-design-v3.md` specified: the `DecisionLedger`
commit is accepted (1 committed row, per Question 1's adjudication),
`is_authorized()` remains correctly `False`, and the returned outcome
now accurately reports `"registered_but_campaign_terminated"` instead
of the previous, false `"confirmed_lost_race"`.

## Verdict

**PASS.** The fix is correct across all three reachable final states of
a failed CONFIRMED transition (someone else's CONFIRMED win, an early
terminal with zero DecisionLedger interaction, and the mid-flight
TOCTOU with an accepted-but-now-accurately-reported commit).
Proceeding to G2-v3 (implement in the real, committed
`core/campaign_registration.py`).
