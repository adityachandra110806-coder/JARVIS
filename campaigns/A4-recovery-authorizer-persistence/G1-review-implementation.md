# A4 RecoveryAuthorizer/BlastRadius Persistence — G1 Review, Implementation

**Reviewing: `core/persistent_recovery_authorizer.py` (commit `6a1a87c`), the
first production-code implementation of `G0-design-v6.md`, authorized by
Council Decision `JARVIS-A5-CAMPAIGN-CR-004-DEC-1`.**
**Status: PASS.**

Independent, fresh Fable-5 instance, no recommendation supplied. Fidelity
check against the design document, frozen-file confirmation via `git
diff` across the full commit range, fresh real-thread/real-SQLite attack
at scales matching and exceeding `G1-review-v6.md`'s own trial shape,
test-suite quality review, and full-suite/repeated-run confirmation.

## Fidelity check — no defect, one safety-positive improvement found

`__init__` and `authorize()` match `G0-design-v6.md` §3's throwaway-
snapshot construction byte-for-byte: the snapshot is a local variable,
never assigned to `self`, never returned, never shared beyond the one
call -- confirmed both by code inspection and behaviorally (500+500
calls against an exploding `clock=` callable, 0 triggers).
`record_recovery()` matches the design's payload-construction logic
exactly; the only structural difference is stylistic (a single inline
bounded `for` loop instead of a named recursive retry helper) and is
the correct closure of the design's own explicit requirement to replace
literal unbounded recursion with a bounded loop.

**`_refresh()`'s handling of a lost `create()` race is a genuine
improvement over `G0-design-v5.md`'s literal sketch, independently
verified correct.** v5's pseudocode calls `self._cs.create(...)`
unconditionally and returns its result with no check that `create()`
can return `None` when it loses a race to a concurrent first-writer
(per `campaign_state.py`'s own documented contract). The implementation
explicitly guards this -- on `generation is None`, it re-reads the row
rather than assuming generation 0 -- applying this campaign's own
established "`read()` is never authoritative by itself, only a CAS
return value is" discipline to `create()` as well. Verified under real
stress: 40 trials x 20 threads racing to create the same
never-before-seen `resource_key` simultaneously -- 0 lost events, 0
crashes across all 40 trials.

Minor, harmless divergence noted: `.get("events", [])` (defensive)
versus v5's `["events"]` (would `KeyError` on a malformed payload) --
no observable behavior difference given this module always writes the
`events` key.

## Frozen files

`git diff 6a1a87c~1 HEAD -- core/recovery_authorization.py
core/campaign_state.py` returns 0 lines -- both files byte-identical
since before the implementation commit through the review's own HEAD.

## Real attacks (fresh, independent harness, well over 5,000 trials total)

- **Clock-never-invoked** (exploding `clock=` callable): 500
  `authorize()` + 500 `record_recovery()` calls, 0 triggers.
- **Clock skew, WIDTH/TOTAL axis**: 1000 trials (fresh exhausted window
  each trial, random skew magnitude/direction) -- 0/1000 wrongful
  `AUTO_APPROVED`.
- **Clock skew, `allowed_hours` axis**: 500 trials -- 0/500 wrongful
  `AUTO_APPROVED`.
- **`record_recovery()` CAS contention**, scaled beyond the shipped
  suite and matching/exceeding `G1-review-v6.md`'s own reported scale:
  24x10, 48x10, 24x40=960 (exact match to that review's 24-thread x
  40-call shape, where `MAX_RETRIES=8` had lost 9-108/960 and `32` was
  the first value to eliminate loss), 64x15 -- all four: 0 exhausted,
  0 silent loss, `persisted == recorded` exactly.
- **Mixed `authorize()`+`record_recovery()` load**, scaled beyond the
  shipped suite's 8/12: 16 readers/24 writers x20, 24 readers/32
  writers x15 -- 0 errors from `authorize()`, 0 exhaustion, 0 silent
  loss.
- **`create()`-race under load**: 40 trials x 20 threads, 0 lost
  events (see fidelity section above).

## Test suite quality

`tests/test_persistent_recovery_authorizer.py`'s 8 tests confirmed
genuine, not vacuous -- each directly targets a named historical
failure mode with real assertions (`persisted == recorded`, exact
`MAX_RETRIES` attempt counts, no-partial-write checks), not merely
absence-of-exception. The schema-pre-warming fix confirmed present in
both concurrency tests, not just one. The shipped concurrency test
against the default `authz:svc` key was noted to already implicitly
exercise the `create()`-race path on every run (the resource row isn't
pre-created, only the schema) -- the reviewer's own separate, higher-
trial-count test adds explicit confirmation beyond that.

## `MAX_RETRIES=48` and backoff strategy

Confirmed real headroom: zero exhaustions across every contention
scale tested, including scales matching and exceeding
`G1-review-v6.md`'s own reported shape. The backoff (0.01s base,
doubling, capped at 0.25s, +/-50% jitter) is a real jittered
exponential backoff, not a bare tight loop, bounding worst-case
sequential wait to single-digit seconds before raising.

## Full suite and repeated runs

`python -m pytest -q`: 835 passed, 2 skipped, 0 failed -- matches the
implementation commit's own claim. `tests/test_persistent_recovery_authorizer.py`
run 15 times in a row: 15/15 clean, 8/8 passed each time, no flakiness.

## Overall verdict

**PASS.** No findings requiring correction. The implementation is a
faithful, and in one respect improved, realization of `G0-design-v6.md`.
The `MAX_RETRIES=48`/jittered-backoff choice, left unspecified by the
design and sized per Council `CR-004-DEC-1`'s explicit condition, holds
real headroom under attack at and beyond the scale that motivated it.
