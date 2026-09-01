# A4 Recovery-Admission Persistence — G1 Independent Adversarial Review

**Status: PASS WITH DISCLOSED GAPS** (four named gaps — closed or
dispositioned by `G0-design-v2.md`).

Reviewing: `G0-design.md`, against `infrastructure/guards.py`,
`core/mission_runner.py`, `core/route_entrypoint.py`, `core/bootstrap.py`,
`core/campaign_state.py`, `core/recovery_authorization.py`. Performed by a
fresh, independent model instance with no memory of the session that
authored `G0-design.md`, matching this repository's own
`campaigns/A5-campaign-identity/G1-review.md` /
`campaigns/A5-pipeline-wiring/G1-review.md` precedent.

## Method

A real scratch script (`harness.py`, built outside the repository, never
committed) implemented the design's proposed `load_guard()`/`save_guard()`
functions exactly as specified, reusing the real, unmodified
`infrastructure.guards.RecoveryGuard` and `core.campaign_state.CampaignStateStore`.
Real threaded races were run against it. Nothing in the tracked repository
tree was modified by this review.

## Claim verification

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| 1 | `to_dict()`/`from_dict()` exist and round-trip correctly | CONFIRMED, exact line match | `infrastructure/guards.py:328`, `:341` |
| 2 | `guard_provider` param + `_guard_for()` fallback | CONFIRMED, exact line match | `core/mission_runner.py:613`, `:1416-1426` |
| 3 | `route_entrypoint.py` builds `MissionRunner` without `guard_provider` | CONFIRMED, exact line match | `core/route_entrypoint.py:318-323` |
| 4 | `CampaignStateStore.read()` fails closed on bad payload | CONFIRMED, empirically reproduced | `core/campaign_state.py:189-195`; raw SQL corruption of `state_payload` raised `UnrecoverableCampaignState` |
| 5 | First invocation == today's default construction | CONFIRMED | Exact dict/dataclass equality in a live test |
| 6 | `RecoveryReservationStore` orthogonal, no conflict | Literally true, framing incomplete -- see Finding C | Separate schema/table; never touched by the race attacks below, yet the race still occurred |
| §0.2 | `RecoveryAuthorizer`/`BlastRadius` have zero serialization | CONFIRMED | `grep to_dict\|from_dict core/recovery_authorization.py` -- no matches |

## Attacks executed

| Attack | Result | Evidence |
|---|---|---|
| Round-trip fidelity (`observe`x3 + 3x `begin/end_attempt(False)` -> breaker OPEN) | PASS | Before/after dict match, `breaker_open=True` |
| First-invocation behavior preservation | PASS | `loaded.to_dict()==baseline.to_dict()` |
| Corruption -> fail closed | PASS | `raised=True exception_type=UnrecoverableCampaignState` |
| Race, first-ever save, naive `save_guard` (2 threads, barrier-synced) | **FAIL (hazard reproduced)** | `a_survived=False b_survived=True` -- A's `consecutive_unhealthy=3` silently vanished |
| Race, first-ever save, generation-threaded `save_guard` | PASS (hazard closed) | Conflict raised explicitly, not swallowed |
| Race on pre-existing row, naive variant (A does a HEALTHY reset, B records a failed attempt) | **FAIL (hazard reproduced)** | A's safety-relevant reset completely overwritten by B's stale snapshot |
| Race on pre-existing row, generation-threaded variant | PASS (hazard closed) | Conflict raised, final state = A's write, intact |

## Findings

**Confirming the design:** claims 1-5 and §0.2 are exact, with zero
line-citation drift from the document.

**Gap 1 -- `save_guard()`'s conflict-on-write behavior is unspecified, and
the natural reading of the spec is unsafe.** The design's
`save_guard(cs, guard) -> None` signature has nowhere to carry the
generation observed at load time. The "obvious" implementation (CAS-write,
retry by re-reading and blindly overwriting with the caller's stale
snapshot) reproduces a genuine lost-update, demonstrated twice: once on a
first-ever save, once on an existing row where a safety-relevant HEALTHY
reset was silently discarded by a slower concurrent writer.

**Gap 2 -- the load-mutate-save window is large by the design's own
defaults**, not a theoretical nitpick: `RecoveryGuard`'s default
`cooldown_seconds=120.0` and the reservation lease's `DEFAULT_LEASE_SECONDS`
(24h) mean the window this design's API shape creates can span an entire
real recovery attempt.

**Gap 3 -- §3's "orthogonal reservation store" framing overstates
coverage.** `RecoveryReservationStore` is genuinely orthogonal (confirmed:
separate schema, untouched by the race attacks), but provides zero
protection for the persistence race demonstrated above -- the design's
phrasing reads as if it disposes of that failure mode; it does not.

**Gap 4 -- `consecutive_unhealthy` has no production writer anywhere in
this codebase.** `grep .observe( core/mission_runner.py` returns zero
matches; `tests/test_route_entrypoint.py:405-459` already documents this
explicitly as a pre-existing, unauthorized-to-fix gap. `consecutive_failed_recoveries`
and `breaker` *are* mutated within `run_step()` (via `begin_attempt`/
`end_attempt`), so persisting those two is real progress toward §23 -- but
persisting `consecutive_unhealthy` is a no-op for the debounce-across-restarts
problem §23 names, since nothing ever advances that counter in production.
The design's opening paragraph names this field without disclosing that it
is currently unreachable.

## Adjudication on the save-point question

The design's own §1.4 framed this as choosing between (a) a new read-only
accessor + single post-`run_step()` save, or (b) a save-on-every-mutation
proxy wrapper. This framing is incomplete: the vulnerability lives in
`save_guard()`'s unspecified conflict behavior, not in where it's called
from. Option (a) is materially worse regardless (it inherits the full
step-duration window). Option (b) is sound only if each mutation is its
own atomic read-generation -> apply-one-mutation -> CAS-write -> retry
operation reapplying the real semantic mutation against freshly-read
state -- never a stale whole-object snapshot overwrite.

## Overall verdict

**PASS WITH DISCLOSED GAPS.** No hard-stop condition (no frozen-file
modification proposed, no invented default, no silent policy fabrication).
The four gaps above are addressed in `G0-design-v2.md`.
