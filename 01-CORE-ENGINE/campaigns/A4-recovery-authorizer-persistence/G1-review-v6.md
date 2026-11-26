# A4 RecoveryAuthorizer/BlastRadius Persistence — G1 Review, v6

**Reviewing: `G0-design-v6.md`'s throwaway-snapshot `authorize()` fix.**
**Status: PASS_WITH_DISCLOSED_GAPS.**

**Provenance note**: this file did not exist until this review. An
earlier record of this session (`HANDOVER.md` §52) narrated a review of
this design in detail, with specific numbers, but no corresponding file
was ever committed to the repository -- confirmed via `git log --all`
and `git ls-files` both returning empty for this path, at the start of
this review and reconfirmed at the end. This document is the first
actual, committed, independently-checkable review of `G0-design-v6.md`.
See `HANDOVER.md` §61 for the full account of that discrepancy.

Built a faithful implementation of `G0-design-v6.md` §3, subclassing
the real, unmodified `RecoveryAuthorizer`/`CampaignStateStore`. All six
frozen files `G0-design-v6.md` §5 names (`core/recovery_authorization.py`,
`core/campaign_state.py`, `core/mission_runner.py`,
`core/route_entrypoint.py`, `core/bootstrap.py`,
`infrastructure/guards.py`) confirmed unmodified via `git diff`/`git
status --porcelain`, both at the start and end of this review.
Confirmed via direct source reading (`core/bootstrap.py:55`,
`core/mission_runner.py:899,1104,1414`) that no production code
constructs a `PersistentRecoveryAuthorizer` today -- the design's own
"not yet implemented" status is accurate.

`record_recovery()`'s CAS-loss path has no exact retry code specified
in `G0-design-v6.md` (only "a bounded loop with a maximum attempt
count, matching the CAS-retry discipline already used throughout this
campaign"). The reviewer chose `MAX_RETRIES = 8`, mirroring
`infrastructure/persistent_guards.py`'s exact convention -- disclosed
as an implementation choice, not part of the design's own claims, and
specifically stress-tested because that choice turned out to matter
(see the new finding below).

## The two attacks that broke v4/v5 — both closed for `authorize()`

**WIDTH/TOTAL bypass** via `clock=lambda: time.time()+7200` (forward)
and `-7200` (backward) against a genuinely exhausted window: 2/2
single-case + 200/200 bulk trials (alternating skew direction/
magnitude) correctly returned `REQUIRES_APPROVAL`, 0 wrongful
`AUTO_APPROVED`.

**`allowed_hours` bypass** with a window excluding the real hour but
including the skewed hour: ground truth `REQUIRES_APPROVAL`; the
skewed-clock attacker also correctly returned `REQUIRES_APPROVAL`. The
mechanism works exactly as claimed: `authorize()`'s override never
reads `self.clock` at all -- `trusted_now` is always `time.time()`
regardless of what the instance's `clock` field was constructed with,
so a skewed `clock` field is simply inert for this call.

## Full `record_recovery()` regression (unchanged from v5, reconfirmed)

Original +7200s jump: 0/50 succeeded. 109-hop ratchet: max persisted-
timestamp deviation 0.039s. Routine gaps (1/3/5/15/30/59 min): 0
exceptions, correct verdicts throughout. Backward skew (3 magnitudes):
0/60 succeeded. Real 24-thread × 40-call contention against one
`CampaignStateStore`: see the new finding below -- this is where it
surfaced.

## The three open questions `G0-design-v6.md` §4 named — answered with evidence

**Snapshot construction overhead**: mean 8.2µs / p99 17.1µs per
`authorize()` call.

**Does it raise `record_recovery()`'s CAS-exhaustion rate (Gap-E-shaped)?**
Yes, confirmed -- not merely "no new effect," as a casual reading of
the design's own framing might suggest. Controlled A/B, 12 writer
threads × 30 calls, 3 trials each: without concurrent `authorize()`
calls, 0-1/360 CAS exhaustions; with 12 concurrent `authorize()` calls
added, consistently 14/360 (~3.9%) across all three trials. A read-only
override is not contention-free against the same store's writers.

**`_events` shared by reference**: confirmed literal (same object
identity through constructor kwarg -> snapshot field -> post-call
`self._events`), not a defensive copy. The snapshot's own redundant
internal `_trim()` call is a genuine no-op against the already-
consistent cutoff, verified by direct before/after state comparison --
no exploitable interaction in the current single-call code path.

**Bounded retry's own failure mode at its bound**: forced/hooked
CAS-loss (`transition()` monkeypatched to always return `None`) hits
exactly the configured attempt count then raises a clean
`RecordRecoveryRetryExhausted`, with no partial write -- same crash
class `G1-review-v5.md` already characterized for Gap E, no new hazard
type introduced.

## New finding: `MAX_RETRIES=8` is measurably insufficient and silently loses recoveries under realistic contention

Under 24-thread contention on one `resource_key` (pure writer
contention, no `authorize()` hammering), `MAX_RETRIES=8` produced
9/960 lost events in a clean run (up to 108/960 in an earlier, noisier
run). Raising the bound to 16 dropped this to 4/960; 32 eliminated
loss entirely (0/960) in tested trials. Because an unhandled
`RecordRecoveryRetryExhausted` aborts the *rest* of the caller's own
loop (not just the one call that exhausted), a single exhaustion can
cascade into losing many subsequent recoveries for that caller. **This
gives Gap E's "concrete retry/backoff bound" question -- open since
`G0-design-v3.md`, never quantified until now -- real numbers for the
first time.** This is a consequence of the reviewer's own implementation
choice interacting with real contention, not a flaw in v6's
`time.time()`/snapshot mechanism itself -- but it means a real
implementation must not casually copy `MAX_RETRIES=8` from the sibling
`persistent_guards.py` module without re-deriving the bound for this
call site's own concurrency profile. `pure exponential backoff with
jitter` (not a bare tight retry loop) plus a bound with real headroom
above the tested 32 is recommended for the actual implementation, not
asserted safe by this review alone.

## Secondary, smaller, disclosed finding (not v6-attributable)

`CampaignStateStore.__init__`'s `PRAGMA journal_mode=WAL` occasionally
raised an uncaught `sqlite3.OperationalError: database is locked` when
many `CampaignStateStore` instances were constructed against the same
`db_path` in rapid concurrent succession (observed twice across ~10
heavy-concurrency runs, not reproduced in the final clean runs). A
pre-existing characteristic of the frozen `core/campaign_state.py`, not
introduced by `G0-design-v6.md` -- the same class of first-time-schema-
creation contention already found and worked around in the RecoveryGuard
leg's own implementation testing (`HANDOVER.md` §58.2). Observed on
Windows (this dev machine), not the project's Ubuntu 24.04 LTS
deployment target; flagged for a future reviewer's attention, not
treated as a v6 defect.

## Overall verdict

**PASS_WITH_DISCLOSED_GAPS.** The specific flaw `G1-review-v5.md` found
-- `authorize()` delegating to `super()` and silently reintroducing
`self.clock()` -- is genuinely closed: the throwaway-snapshot
construction works exactly as claimed, on both attack axes, at volume.
`record_recovery()` remains clean against its full accumulated attack
history. The design's own honest §4 disclosure that untested questions
remained was correct to insist on testing them: the snapshot
construction does have a measurable, real contention cost on
`record_recovery()`'s CAS retries, and the retry bound left
unspecified by the design matters enough that a naive choice loses
real data under real load. Recommend: **Gap B's `authorize()` leg is
CLOSED** (the mechanism's correctness claims all hold); the retry-bound/
backoff sizing question is not a blocker but must be resolved with real
headroom (informed by this review's numbers, not guessed) when this
design is actually implemented.

## Test harness

All files outside the repository, nothing committed:
`persistent_recovery_authorizer.py` (implementation) and
`attack_v6.py`, `attack_v6_followup.py`, `attack_v6_followup2.py`
(attacks), under the session scratchpad directory.
