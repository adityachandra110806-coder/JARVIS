# A4 Recovery-Admission Persistence — G1 Review, v4

**Reviewing: `G0-design-v4.md`'s G-STRUCT-1 reconciliation mechanism.**
**Status: FAIL.**

Commissioned per Council Decision `JARVIS-A5-CAMPAIGN-CR-001-DEC-1`'s
explicit condition: test crashes at each inter-store boundary and
re-run the previously-passing scenarios. Performed by a fresh,
independent model instance with no memory of any authoring session.
Built a faithful implementation of v4's full mechanism (Phase 0/1/2 of
`begin_attempt()`, `_reconcile_if_needed()`, and the marker-identity
check inside Phase 2's retry loop) subclassing the real, unmodified
`infrastructure.guards.RecoveryGuard`, persisting through the real,
unmodified `core.campaign_state.CampaignStateStore` and
`RecoveryReservationStore`, entirely outside the repository. Repository
confirmed unmodified (`git status --porcelain` / `git diff --stat`,
tracked files, both empty).

## What genuinely works

**Council's own named condition — crashes at each inter-store boundary
— is closed, 3/3.** Crash between Phase 0/Phase 1: marker cleared, no
bogus failure recorded, decision unaffected. Crash between Phase 1/
Phase 2: marker cleared, failure correctly recorded, decision correctly
denies (disclosed lease-not-actively-released limitation confirmed
accurate). Crash mid-Phase-2: identical, correct outcome. Every
previously-passing scenario from v3's own review still passes: the
lease-release-on-exhaustion fallback (unchanged, still correct, and the
marker it leaves behind is correctly cleared by later reconciliation
with no double-count); the original two lost-update races (30/30, zero
lost updates); same-process staleness; 40-thread real contention on
`observe()` (40/40 succeeded via retry, marker untouched as expected).
The reconciler-vs-reconciler collision case the design's §4.3 argues
for is correct: 20/20 trials, exactly one increment, never two.

## The disqualifying finding

**G-RECONCILE-COLLISION-1 (severe, new, previously undisclosed).** When
reconciliation races a genuinely alive (not crashed) Phase 2 and wins,
Phase 2's own marker-identity check causes it to `return` silently --
no exception, no state sync (the `self.__dict__.update(...)` sync only
runs on the successful-CAS-write branch). Consequence, traced through
the real code, not asserted:

1. `begin_attempt()` returns normally to its caller, as if admission
   succeeded.
2. `core/mission_runner.py` (verified directly, lines 1196-1324) treats
   a non-raising `begin_attempt()` as a green light and proceeds through
   GATE 6/7 to actually dispatch the real recovery command.
3. `self._reservation_token` was never synced onto the caller -- it is
   `None` -- so `end_attempt()`'s finally-block release logic silently
   no-ops. The real, still-held reservation lease is permanently leaked
   for the full `lease_seconds` (24h default) from a run that was alive
   and completed successfully -- a new failure mode with no analog in
   v3, and worse in kind than the original G-STRUCT-1: it can now orphan
   a lease belonging to a run that never crashed at all.
4. `end_attempt(recovered=True)`'s own success path resets
   `consecutive_failed_recoveries` to 0, silently overwriting
   reconciliation's already-recorded FAILED verdict for the same
   logical attempt with an apparent SUCCESS -- directly contradicting
   the design's own "never assumes success" claim, for this one
   attempt, end to end.

Reproduced 19/20 trials (95%), real threads, real
`CampaignStateStore`/`RecoveryReservationStore`, a real competing-writer
thread forcing genuine CAS contention. Downstream consequence (lease
leak + overwritten verdict) independently reproduced 3/3 runs.
**Practical likelihood under the document's own illustrative 30-second
grace value was not observed to occur naturally** in this review's own
benign/adversarial-but-local Attack 4 measurements (worst-case Phase-2
resolution: 721.4ms, ~42x headroom) -- the defect is real and
unconditional in the code regardless of that margin, and the review
separately found the margin calculation itself incomplete (see below).

## Secondary finding, corrected in-review

**G-PHASE0-COLLISION-1 (moderate, new, disclosed).** Two concurrent
`begin_attempt()` calls for the same service now race on Phase 0's
single-shot, non-retried write; the loser gets `RetryExhausted` instead
of the previously-specific `RecoveryInFlight`. Initially traced as an
uncaught-exception risk; a fuller read of `core/mission_runner.py`
corrected this: `run_step()`'s outer generic `except Exception` handler
(lines 815-855) catches it before dispatch and converts it to a clean
`BLOCKED`, exactly as `G-CAS-CAPACITY` already relies on. **The safety
property holds; what is lost is diagnostic precision** -- a routine,
expected concurrency event now produces a generic "unexpected error"
reason instead of the purpose-built "recovery already in flight"
reason, with different audit/alerting implications.

## Independent finding: grace-period sizing analysis is incomplete

`G0-design-v4.md` §5 reasons only about Phase 2's own bounded-retry
resolution time. Both `CampaignStateStore` and `RecoveryReservationStore`
open connections with `timeout=30.0` -- a per-operation SQLite
busy-wait ceiling under real lock contention
(`infrastructure/guards.py:92`, `core/campaign_state.py:114`). The
document's illustrative `RECONCILIATION_GRACE_SECONDS=30` is the same
order of magnitude as that ceiling. Under genuine I/O contention (not
modeled by this review's in-process thread tests), a single Phase-2
iteration could legitimately approach that ceiling, and `MAX_RETRIES=8`
iterations could stack higher still -- exactly under the stressed
conditions reconciliation exists to handle. The design never analyzes
this interaction.

## Overall verdict

**FAIL.** G-STRUCT-1's originally-scoped crash window is genuinely and
correctly closed. But the mechanism built to close it introduces a new,
severe, undisclosed defect of its own -- worse in kind than the
original, since it can now happen to a run that never crashed. Not
ready to close G-STRUCT-1. A fix must ensure `begin_attempt()` never
returns normally when its own claim has already been resolved by a
reconciler -- the caller must abort (raise), not silently proceed, so
it cannot reach dispatch or `end_attempt()` for an attempt reconciliation
has already dispositioned.
