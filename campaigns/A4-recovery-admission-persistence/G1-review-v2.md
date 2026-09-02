# A4 Recovery-Admission Persistence — G1 Review, v2

**Reviewing: `G0-design-v2.md`'s `PersistentRecoveryGuard` mechanism —
the first independent review this design has ever received.**
**Status: FAIL.**

Performed by a fresh, independent model instance with no memory of any
authoring session. Built a real, faithful implementation of
`PersistentRecoveryGuard`/`build_guard_provider()` exactly as
`G0-design-v2.md` §1 specifies, subclassing the real, unmodified
`infrastructure.guards.RecoveryGuard`, persisting via the real,
unmodified `core.campaign_state.CampaignStateStore`, in a scratch
location entirely outside the repository. Nothing in the tracked
repository tree was modified.

## Claim verification

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| 1 | `G1-review.md`'s first-ever-save race is closed | CONFIRMED | 50/50 trials, both mutations serially applied, zero lost updates |
| 2 | `G1-review.md`'s pre-existing-row race (HEALTHY reset vs. concurrent failed attempt) is closed | CONFIRMED | 50/50 trials, both mutations always reflected, zero lost updates |
| 3 | The re-apply-from-scratch pattern works for `observe()`, not just `end_attempt()` | CONFIRMED | 50/50 trials, two concurrent `observe(UNHEALTHY)` calls, `consecutive_unhealthy` always ends at 2 |
| 4 | Retry is genuinely bounded and exhaustion raises rather than swallowing/hanging | CONFIRMED | `MAX_RETRIES=8`, 40-thread forced contention: 39 succeeded via retry, exactly 1 raised `RetryExhausted`, final generation exactly consistent with 39 successful writes |
| 5 | `build_guard_provider()`'s first-ever-service fallback matches `_guard_for()`'s real default | CONFIRMED, functionally | Identical `to_dict()` output; a class-identity `__eq__` nitpick confirmed to have no production impact (`grep isinstance(guard\|type(guard)` on `mission_runner.py`: no matches) |
| 6 | `use_reservation_store()` still functional on a `PersistentRecoveryGuard` | Technically true, misleading | Inherited method works, but the override's internal fresh-derived guard loses all connection to it -- see Finding 1 |

## Findings — new, severe, previously undisclosed

**Finding 1 (severe, safety-relevant): the reservation lease
`begin_attempt()` claims is never released.** `end_attempt()`'s override
builds its "fresh" working copy via `RecoveryGuard.from_dict()`/
`RecoveryGuard()` -- neither populates `reservation_db_path`/
`_reservation_store`/`_reservation_token`, since none are part of
`to_dict()`'s serialized schema. When `super().end_attempt()`'s real
logic runs against that fresh copy, its `token = self._reservation_token`
is `None`, so the release is unconditionally skipped. Verified against a
real `RecoveryReservationStore`: lease `active()` was `True` before
`end_attempt()` and **still `True` after `end_attempt()` completed and
successfully persisted.** With `DEFAULT_LEASE_SECONDS = 86400` (24h),
every real recovery attempt through this design leaks a 24-hour
"in-flight" lock -- demonstrated directly: the next `may_recover()` call
for the same service returned `allowed=False, reason='recovery already
in flight'`.

**Finding 2 (severe, safety-relevant): `last_attempt_at` (cooldown) and
`_attempts` (rolling budget window) are never persisted at all, by
design.** Both are mutated only by `begin_attempt()`, which is not one
of the two overridden methods. Because every override derives its
working copy purely from what's already durably persisted, these fields
are structurally invisible to persistence regardless of implementation
care. Verified directly: after `begin_attempt()` set a real timestamp
and a one-element attempt window, the persisted row after `end_attempt()`
showed `last_attempt_at: 0.0, attempts: []`, as if `begin_attempt()`
never ran. This is exactly the cooldown/flapping-restart protection
`A5_CONTRACT.md` §23 cares about surviving a restart, not delivered.

**Finding 3 (real, unresolved ambiguity with safety impact): same-
process, multi-step guard reuse can see stale breaker state.**
`_guard_for()`'s memoization (`self._guards[service]`) is exercised by
the general `MissionRunner.run()` API, not just `route_entrypoint.py`'s
one-shot usage. Under the design's literal wording ("not... self"), a
guard's own attributes never resync after a successful persisted
mutation. Demonstrated: after 3 consecutive `end_attempt(False)` calls
opened the breaker in the persisted store, `self.breaker` stayed
`CLOSED` on the original object, and a subsequent `guard.may_recover()`
call -- exactly what a second `run_step()` in the same process would
invoke -- returned `allowed=True` while the actual persisted breaker was
`open`.

**Finding 4 (documentation precision, causal to Finding 3): "via
`super().observe(outcome)`... against a freshly-read copy... not self"
is not literally executable.** `super().X()` in Python always binds to
`self`; it cannot be invoked against a separate object. Any real
implementation must resolve this by either (a) constructing a genuinely
separate object and calling the unbound base method on it (what was
implemented here, producing Findings 1-3), or (b) temporarily
overwriting `self`'s serialized fields with the fresh read, then calling
`super()` on `self`. The design never names this fork exists, despite it
being safety-determining.

## Adjudication

The design's stated goal -- closing `G1-review.md`'s two lost-update
races -- is genuinely achieved: both re-run with real threads (50
trials each), zero lost updates, for both `observe()` and `end_attempt()`.
That part is sound and should be credited.

The specific new mechanism this document adds -- which its own §4 says
"has not itself been adversarially tested" -- introduces two undisclosed
safety-relevant regressions never present in the naive whole-object
design `G1-review.md` reviewed (a 24-hour self-inflicted recovery
lockout, and silent non-persistence of the cooldown/rolling-budget
fields), plus an unresolved same-process staleness hazard. Findings 1
and 2 share one root cause: the override's fresh-read step discards
everything about `self` not captured by `to_dict()`/`from_dict()`, but
`begin_attempt()` -- never overridden, never even named as a candidate
for overriding -- mutates both persisted-schema fields (silently
dropped, Finding 2) and non-serialized reservation state (silently
orphaned, Finding 1).

## Overall verdict

**FAIL.** Not "PASS WITH DISCLOSED GAPS" -- these are new defects this
review discovered, not gaps the design already named and scoped
(contrast with `consecutive_unhealthy`, correctly disclosed as an
explicit, named, out-of-scope gap). Finding 1 alone is disqualifying: a
mechanism whose entire purpose is enabling recovery bounds to survive a
restart, that instead makes every service it touches unrecoverable for
up to 24 hours after its first use, is worse than not persisting at all.

**Recommendation**: (a) `begin_attempt()` needs an explicit answer --
override it too, or explicitly scope `last_attempt_at`/`_attempts` as
not covered and disclose that; (b) the fresh-read/re-derive step must
preserve or explicitly re-establish the reservation-store binding across
the internal re-derivation; (c) the self-sync question for memoized,
multi-step-per-process guard reuse needs an explicit, tested answer, not
silence.
