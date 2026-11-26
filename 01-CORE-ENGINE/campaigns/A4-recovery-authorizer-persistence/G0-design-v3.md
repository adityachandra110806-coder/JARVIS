# A4 RecoveryAuthorizer/BlastRadius Persistence — G0 Design, v3

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
A narrow revision disclosing `G1-review-v2.md`'s one finding (Gap E)
against `G0-design-v2.md` §1's `authorize()` fix — not a rewrite.
Everything in `G0-design.md` and `G0-design-v2.md` not addressed below is
unchanged. Both are preserved unmodified as the historical record.

## 1. Gap E disclosed — `authorize()`/`record_recovery()` contention coupling

`G1-review-v2.md` independently re-tested `G0-design-v2.md` §1's
`authorize()` fresh-read fix and confirmed it genuinely closes Gap A (the
safety-relevant defeat of `mission_runner.py:1104`'s recheck), with no
torn reads and no double-counting. It also found one new, non-blocking
property this design record did not previously disclose:

**`authorize()`'s added read traffic shares the same
`CampaignStateStore`/SQLite contention domain as `record_recovery()`'s
CAS writes.** Under write contention, this measurably increases the rate
at which `record_recovery()`'s bounded-retry-then-raise path is reached
(a controlled test: 0/18 writer-runs exhausted retries with writers alone,
5/18 with concurrent `authorize()` readers added, identical writer load).

**Disposition: disclosed, not fixed, matching Gap B's precedent** — for
the same class of reason. `record_recovery()`'s existing fail-closed
behavior (bounded retry, then raise, per `G0-design.md` §2.2, unchanged)
is not altered by this finding; the finding only concerns the
*probability* of reaching that already-safe failure path under
contention, never the safety of the path itself. Traced through
`core/mission_runner.py`'s real exception handling (`G1-review-v2.md`
Attack 6/Gap E): at the pre-dispatch call sites this resolves to
`StepStatus.BLOCKED` via the existing fail-closed wrapper — conservative-
direction, matching this session's established standard for
disclose-rather-than-fix dispositions (F4, Gap B). At one post-dispatch
call site, an already-existing "raise rather than swallow" exception
discipline in `mission_runner.py` (pre-dating this design entirely) could
propagate — a pre-existing possible outcome of the original,
already-reviewed module, not something this design introduces, only
something this design's added read load makes somewhat more probable
under contention. Test parameters used to surface this were deliberately
far more aggressive than realistic production traffic (the default blast
radius permits only 4 recoveries/hour).

**Guidance for whenever this is implemented (not designed further here)**:
`record_recovery()`'s retry bound should be chosen generously, with
jitter/backoff, sized with `authorize()`'s added read frequency in mind —
neither this document nor `G0-design.md`/`G0-design-v2.md` specifies a
concrete retry count or backoff policy anywhere; this is named as a
requirement for whichever future increment actually implements the CAS
retry loop, not resolved by disclosure alone.

## 2. What this addendum does not do

Does not modify `core/recovery_authorization.py`, `core/bootstrap.py`,
`core/mission_runner.py`, or `core/campaign_state.py`. Does not change
`G0-design-v2.md` §1's `authorize()` fix, which `G1-review-v2.md`
confirmed correct and sufficient for the property it was built to close.
Does not specify a retry/backoff policy — named as an implementation-time
requirement, not designed here. Does not authorize implementation of
anything in any of the four documents this campaign now comprises.

## 3. Updated unresolved-questions list

1. ~~Gap E (contention coupling)~~ — **disclosed**, §1 above, matching
   Gap B's disposition; not fixed.
2. Carried forward from `G0-design.md` §7 / `G0-design-v2.md` §6: the
   shared-`CampaignStateStore`-instance coordination question with the
   `RecoveryGuard` leg's own wiring — unchanged, still open.
3. New, named here for the first time: the concrete retry-bound/backoff
   policy for `record_recovery()`'s CAS loop — required at implementation
   time per §1's guidance, not yet specified anywhere in this campaign.
