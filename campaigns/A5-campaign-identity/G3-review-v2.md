# G3-review-v2 — Independent Review of the register()→recover() Fix

Status: **FAIL** (new finding, distinct from the two `G3-review.md` closed)

Reviewing: `core/campaign_registration.py`/`core/campaign_state.py` at
commit `47987ff` (the G2-v2 fix), verified current at `48c6099`.

## Independence

Second, separately-invoked blind Fable review — no memory of the first
`G3-review.md` session, read the repository fresh, per `DECISIONS.md`
D6.

## Items 1–5: PASS — the G0-v2 fix genuinely works

Both of `G3-review.md`'s original findings were directly reproduced
against the current code and **no longer succeed**:
- Sequential and true-concurrent divergent-payload retries: always
  converge to exactly 1 `DecisionLedger` row.
- `register()` against an already-`terminal` campaign: returns
  `"terminal"`, **zero** `DecisionLedger` calls made at all (proven by
  instrumenting `propose()`/`commit()` to raise if called — neither
  fired), not merely a clean end-state.

The reviewer also went beyond the original findings: a **strengthened**
version of Finding 1 — two threads calling `register()` for the same
*brand-new* `campaign_id` with divergent payloads, neither having ever
registered it before (not retry-shaped) — 40 trials, including 20 with
an artificially widened race window, zero corruption, exactly one
winner every time. The register()→recover() delegation itself
introduces no new crash-window defect (verified via a custom subprocess
hard-kill positioned exactly between `register()`'s `create()` call and
its delegation into `recover()`).

Full regression re-verification (register-side and recover-side real
subprocess crash injection, concurrent recovery, the still-active-
register()-vs-recover() race, repeated recovery, the consumer window,
and `campaign_state.py`'s ABA/terminal-dead-end behavior): all PASS,
re-confirmed independently rather than trusted from the first review.

## Item 6: new finding — TOCTOU between `recover()`'s terminal check and its `DecisionLedger` commit

**File**: `core/campaign_registration.py`, `recover()`.

`recover()`'s `state == TERMINAL` check runs once, at function entry,
using a `row` read taken before any `DecisionLedger` call. The
`propose()`/`commit()` calls that follow are not re-gated against a
concurrent transition to `terminal`. Only the final
`cs.transition(..., REGISTERING, REGISTERED, ...)` step is protected by
`campaign_state.py`'s CAS — but by then the `DecisionLedger` commit has
already durably landed and cannot be retracted.

**Reproduction**: raced a real `recover()` call (starting while the row
is still `registering`, a genuinely valid non-terminal state) against a
real, independent `abandon_stuck_registration()` call landing mid-flight.

- Hooked variant (fires abandon() the instant `commit()` lands): the
  campaign ends `terminal`, but `DecisionLedger` still shows **1
  committed row**, and `recover()` returns `"confirmed_lost_race"` —
  whose own docstring claims "the campaign is still correctly
  confirmed." **False** in this case.
- Genuine two-thread race, 30ms artificial delay in `commit()`: **10/10**.
- Genuine two-thread race, **zero** artificial delay, natural timing:
  **30/30**. Not a rare edge case — essentially always reproducible
  once a concurrent abandon lands during an active recovery.
- Reproduced identically through `register()`'s public entry point
  (the delegation carries the same hole, unsurprisingly, since it's
  `recover()`'s own gap).

`is_authorized()` — the sanctioned single consumer gate — stayed
correctly `False` in every trial. This was not caused by the
register()→recover() delegation (`recover()`'s relevant body is
otherwise unchanged); it is a pre-existing gap in `recover()` itself,
newly surfaced because this is the first round of this campaign to
test "a concurrent `abandon_stuck_registration()` racing an *in-flight*
`recover()`/`register()` call" — a boundary condition absent from
`G0-design.md`, `G0-design-v2.md`, and every prior review round.

## Assessment (recorded here, adjudicated in `G0-design-v3.md`)

Two distinct questions, not yet resolved as of this artifact:
1. **Is the `DecisionLedger` commit itself wrong**, or is it a
   legitimate historical fact ("this campaign's registration attempt
   was genuinely in progress, and validly observed as non-terminal, at
   the instant this thread decided to act — that it was also being
   abandoned concurrently doesn't retroactively make the earlier
   decision false")? This campaign has an existing, applicable
   precedent for the latter reading (the original G0/G1 round's Attack
   7 analysis: "an OBSERVED FACT about the past does not change because
   an INFERRED STATE about the present does" — and separately, that a
   campaign reaching `terminal` while its `DecisionLedger` registration
   remains `COMMITTED` was explicitly found "correct, expected
   behavior," not an inconsistency, when the ordering is registration-
   then-termination).
2. **The return value is unambiguously wrong regardless of (1)**:
   `"confirmed_lost_race"` asserts something false about the outcome
   when the row ends up `terminal`. This must be corrected no matter
   how (1) is resolved.

## Verdict

**G3-v2 FAIL**, on item 6 only (items 1-5 all PASS, including a
strengthened version of the original Finding 1). Routed to
`G0-design-v3.md` for adjudication of question (1) above and a
concrete fix for question (2), per this campaign's rule against
patching a design-level finding invisibly.
