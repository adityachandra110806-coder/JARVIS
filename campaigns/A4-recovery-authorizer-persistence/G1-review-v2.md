# A4 RecoveryAuthorizer/BlastRadius Persistence — G1 Review, v2

**Reviewing: `G0-design-v2.md` §1's `authorize()` fresh-read fix.**
**Status: PASS WITH DISCLOSED GAP** (Gap E, non-blocking — disclosed in
`G0-design-v3.md`).

`G1-review.md` (round 1) found the original `G0-design.md` did not
override `authorize()`, and empirically refuted that decision (Gap A,
safety-relevant). `G0-design-v2.md` §1 fixed it by overriding
`authorize()` to refresh `self._events` from a fresh
`core.campaign_state.CampaignStateStore` read before delegating to the
real, unmodified `RecoveryAuthorizer.authorize()`. That fix was explicitly
flagged as itself not yet adversarially tested. This is that test.

Performed by a fresh, independent model instance with no memory of the
sessions that authored either design document or the round-1 review. A
real scratch implementation was built outside the repository, calling the
real, unmodified `core.recovery_authorization.RecoveryAuthorizer` and
`core.campaign_state.CampaignStateStore`. Nothing in the tracked
repository tree was modified.

## Attacks executed

| # | Attack | Result | Evidence |
|---|---|---|---|
| 1 | `record_recovery()` override (unmodified by the addendum) still round-trips correctly | PASS | Reloaded events matched writes exactly |
| 2 | Re-run of `G1-review.md`'s WIDTH-exhaustion-during-approval-wait scenario, old (un-overridden) vs. new (fixed) `authorize()` | **PASS** | Old: recheck stayed `auto_approved` (bug reproduced). New: recheck correctly returned `requires_approval`, with the real reason string |
| 3 | Same scenario on the TOTAL axis | PASS | Initial `auto_approved` -> recheck correctly `requires_approval` |
| 4 | Torn/inconsistent read under concurrent `record_recovery()` writes | PASS (no torn reads) | 0 bad reads across ~30,000+ `authorize()` calls under heavy multi-thread contention |
| 4b | Side effect: does `authorize()`'s added read traffic change `record_recovery()`'s CAS-retry-exhaustion rate? | **New finding, see Gap E** | Controlled A/B, 6 trials each, identical writer load: writers-only = 0/18 exhausted; writers+readers = 5/18 exhausted |
| 5 | Single-process sequence (`authorize()` then `record_recovery()`) -- double-counting or inconsistency? | PASS | Final in-memory and on-disk state matched exactly, no double count, no loss |
| 6 | Does the fix change `authorize()`'s failure mode (can it now raise where it couldn't before)? | Confirmed new failure mode, handled safely | Corrupted row -> new `authorize()` raises `UnrecoverableCampaignState`; old (store-blind) version structurally could not. Traced into `mission_runner.py`: both call sites (899, 1104) sit inside the existing fail-closed wrapper (lines 815-855), converting to `StepStatus.BLOCKED`, never an uncaught crash, never a silent approve |
| 7 | Addendum's own flagged "optimize away the redundant first read" risk -- real or overstated? | **Real, confirmed** | A scenario where the exhausting write lands after construction but before the first `authorize()` call: skipping that read wrongly returns `auto_approved`; the correctly-specified fix returns `requires_approval` |
| 8 | Does the fix require any change to `record_recovery()`'s already-reviewed logic? | PASS -- no change required | Composes cleanly with zero modification |

## Findings

**Gap A is genuinely closed.** Reproduced on both the WIDTH and TOTAL
axes, at both real `mission_runner.py` call sites, with real threaded
execution against real code -- not merely re-read from the design's own
prose. No torn reads, no double-counting, `record_recovery()` needs no
changes to compose with the fix.

**Gap E (new, non-blocking): `authorize()`/`record_recovery()` contention
coupling.** `authorize()`'s new fresh read shares the same
`CampaignStateStore`/SQLite connection contention domain as
`record_recovery()`'s CAS writes. Under a controlled A/B with identical
writer load, adding concurrent `authorize()` readers measurably increased
`record_recovery()`'s CAS-retry-exhaustion rate (0/18 -> 5/18
writer-runs). This never produces an unsafe result -- `record_recovery()`'s
existing bounded-retry-then-raise is unchanged and still fails closed --
but it raises the probability of hitting that failure path under
contention. Traced through `mission_runner.py`: at the pre-dispatch
`_close_recovery` call sites this resolves safely to `BLOCKED` via the
same fail-closed wrapper as Attack 6; at one post-dispatch call site
(after the recovery action already ran), the module's own existing
"raise rather than swallow" exception discipline could propagate
uncaught -- a pre-existing possible outcome in the original design, made
somewhat more probable by the fix's added read load. Test parameters were
deliberately far more aggressive than realistic production traffic
(default blast radius allows only 4 recoveries/hour).

## Overall verdict

**PASS WITH DISCLOSED GAP.** Gap A -- the safety-relevant finding from
round 1 -- is confirmed closed by real execution, not assumed from the
fix's own prose. Gap E never widens the authorization boundary; it can
only make the system fail closed more often under write contention, the
same class of disposition already applied to Gap B. Recommended: a
generous bounded retry with jitter/backoff for `record_recovery()`,
sized with `authorize()`'s added read frequency in mind, at whatever
future point this is implemented -- not designed further here.

**Readiness**: ready to be treated as the accepted design pending G2
implementation, provided Gap E is carried forward explicitly in the
design record, matching how Gap B already is.
