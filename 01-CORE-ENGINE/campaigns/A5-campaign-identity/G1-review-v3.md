# G1-v3 — Adversarial Attack on the G0-design-v2 Correction

Status: **PASS**

Reviewing: `G0-design-v2.md` (commit `79b2526`) — the narrow correction
routing `register()` through `recover()`'s logic and adding an explicit
terminal check to `recover()`.

**Scope**: this does not re-review `core/campaign_state.py` or the CAS
mechanism (unaffected by G0-v2, already independently verified sound
by `G3-review.md`). It attacks specifically whether G0-v2's correction
actually closes `G3-review.md`'s two findings, and whether it
reintroduces any race `G1-review-v2.md` already closed.

## Method

Real code, real on-disk SQLite, real threads. Scratch reimplementation
of the corrected `register()`/`recover()` spec (matching G0-design-v2.md
exactly — `register()` writes INTENT only if absent, then delegates
entirely to `recover()`; `recover()` gains a first-check, explicit
`state == TERMINAL` guard before any `DecisionLedger` call). Run
outside the tracked repository, deleted after use.

## Attacks and Results

**Finding 1 reproduction, sequential**: `register()` called twice for
the same `campaign_id` with divergent payloads (`payload_A` then
`payload_B`). Result: `r1=confirmed_this_call r2=already_confirmed
total=1 committed=1` — the second call's payload is never consulted
(correct, per G0-v2's new invariant); exactly one `DecisionLedger` row.
**No longer reproduces.**

**Finding 1 reproduction, true concurrency**: two threads racing
`register()` for the same `campaign_id` with divergent payloads via a
barrier. Result: `errors=[] total=1 committed=1`. **No longer
reproduces.**

**Finding 2 reproduction, terminal bypass**: create INTENT, abandon to
`terminal`, then `register()` again with a new payload. Result:
`result=terminal total=0 committed=0 authorized=False
final_state=terminal` — **stronger than the minimum bar**: not only is
`is_authorized()` still correctly `False`, but the terminal check now
fires *before* any `DecisionLedger` call is attempted at all, so
`total=0` (G3's reproduction had produced `total=1`, an orphaned
COMMITTED row even though `is_authorized()` stayed correct). **No
longer reproduces, and the fix closes it earlier in the sequence than
the minimum required.**

**Regression check — original-vs-recovery race still safe**: 10 trials,
original `register()` racing 3 concurrent `recover()` callers via a
4-way barrier (the same shape `G1-review-v2.md`'s Ordering F used).
Result: `10 trials, 0 failures`. Delegating `register()` to `recover()`
did not reintroduce any race — expected, since `recover()` was always
designed to be safely callable from arbitrary concurrent contexts, and
`register()` calling it is just one more legitimate caller of an
already-idempotent function.

## Verdict

**PASS.** Both `G3-review.md` findings are closed by the G0-v2
correction, confirmed by direct reproduction of the exact failing
traces against a corrected implementation, not by argument alone. The
existing concurrency/race guarantees are unaffected. Proceeding to
G2-v2 (implement this correction in the real, committed
`core/campaign_registration.py`).
