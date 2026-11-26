# A4 RecoveryAuthorizer/BlastRadius Persistence — G1 Review, v5

**Reviewing: `G0-design-v5.md`'s replacement Gap B mechanism (never call
`self.clock()` for windowing; call `time.time()` directly in the
overridden `authorize()`/`record_recovery()`).**
**Status: FAIL — headline finding: the `authorize()` override delegates
to `super().authorize()`, which reintroduces exactly the injectable
`self.clock()` trust dependency the design claims to have removed.**

Performed by a fresh, independent model instance with no memory of any
authoring session. Built a real, faithful implementation of
`G0-design-v5.md` §2's `PersistentRecoveryAuthorizer` exactly as
specified — subclassing the real, unmodified `core.recovery_authorization
.RecoveryAuthorizer`, persisting via the real, unmodified `core
.campaign_state.CampaignStateStore`, `time.time()` called directly,
never `self.clock()`, in the override bodies — in a scratch location
entirely outside the repository. Nothing in the tracked repository tree
was modified.

## Claim verification

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| 1 | Closes the original +7200s single-jump Gap B attack via `record_recovery()` | CONFIRMED | 50/50 trials, 0 wrongful `AUTO_APPROVED` |
| 2 | Closes the ratchet/decomposition attack (109 small hops) | CONFIRMED | Persisted timestamps deviated 0.000s from real time despite 10,900s of attempted skew |
| 3 | Closes the routine-operation false-positive | CONFIRMED | Gaps of 1/3/5/15/30/59 minutes, zero skew: 0/6 wrongly rejected |
| 4 | Closes backward skew | CONFIRMED for `record_recovery()` | 60/60 correct across 3 skew magnitudes |
| 5 | Reuses Gap A's single-CAS-write pattern, no new TOCTOU | CONFIRMED | 400/400 concurrent writes survived with zero loss; 35,829 combined calls under sustained contention, 0 errors, invariant held |
| 6 | No new exception type/propagation path beyond Gap E's already-accepted failure mode | CONFIRMED, same crash class as before | Forced CAS exhaustion raised a clean `RetryExhausted` 33/39 times; traced to `mission_runner.py:1310-1334`'s unprotected `finally` block, uncaught at `route_entrypoint.py`'s `main()` — identical to Gap E's already-disclosed path, no new hazard |
| 7 | Genuine host-level OS clock skew not closed, named explicitly out of scope | CONFIRMED accurate | A real separate process with its own skewed `time.time()` reproduced the full original attack at full severity, 10/10 — matching the document's own characterization exactly |
| 8 | `authorize()`'s `allowed_hours` check "inherits the same trust property... without any additional change" via `super().authorize()` | **REFUTED — headline finding** | See below |

## Attacks executed

| Attack | Result | Evidence |
|---|---|---|
| Original Gap B scenario vs. `record_recovery()` | PASS | 50/50 |
| 109-hop ratchet vs. `record_recovery()` | PASS, nothing to decompose | 0.000s deviation |
| Routine multi-minute gaps | PASS | 0/6 false rejections |
| Real threaded CAS contention | PASS | 400/400 no lost writes; 35,829 combined calls, 0 errors |
| Backward skew (`record_recovery`) | PASS | 60/60 |
| Exception propagation | Confirmed same crash class as Gap E, no new hazard | 33/39 clean `RetryExhausted` |
| Genuine multi-process OS-clock skew | Design's disclosure holds, fully | 10/10 wrongful `AUTO_APPROVED`, full severity |
| **`super().authorize()` re-triggering `self.clock()`** | **FAIL — confirmed** | See below, two independent reproductions |
| Literal-pseudocode unbounded recursion (`record_recovery`'s retry) | No failure observed at 480 calls/24 threads, but flagged as a latent, non-conceptual engineering gap | 0/480; same shape as v4's already-fixable F3 |

## The headline finding

`G0-design-v5.md` §2's code:

```python
def authorize(self, service: str) -> Authorization:
    self._refresh()
    trusted_now = time.time()
    self._trim(trusted_now)
    return super().authorize(service)
```

Direct reading of the real, unmodified `core/recovery_authorization
.py:127-128`:

```python
def authorize(self, service: str) -> Authorization:
    now = self.clock()
    self._trim(now)
    ...
    if self.radius.allowed_hours is not None:
        hour = time.localtime(now).tm_hour
```

`super().authorize(service)` takes only `service` — there is no way to
pass `trusted_now` into it. The base method computes its own `now` via
`self.clock()`, independent of whatever the override already computed.
`self.clock` is an ordinary dataclass field, reachable as a normal
constructor kwarg; `PersistentRecoveryAuthorizer.__init__(self, cs,
resource_key, **kwargs)` forwards `**kwargs` straight through, so
`PersistentRecoveryAuthorizer(cs, key, clock=<anything>)` is exactly as
reachable as the original Gap B attack's own clock injection.

**Two independent empirical reproductions**:

1. **WIDTH/TOTAL bypass**: two real-time writers exhaust `WIDTH=2`;
   ground truth confirmed (`authorize('svc-y')` on a real-time instance
   correctly returns `requires_approval`). An instance constructed with
   `clock=lambda: time.time()+7200` calling `authorize('svc-y')` (a pure
   read, not `record_recovery`) received `auto_approved`.
2. **`allowed_hours` bypass**: an `allowed_hours` window excluding the
   real current hour but including real-hour+5. Real-time instance:
   correctly `requires_approval`. `clock=+5h`-skewed instance:
   `auto_approved`. This directly falsifies the design's specific
   written claim that this check "inherits the same trust property...
   without any additional change" — it does not use `trusted_now` at
   all; it uses whatever `self.clock()` returns.

**Scope, stated precisely**: `authorize()` never writes, so this does
not corrupt the shared, persisted store the way the original Gap B did
— it is a per-instance decision-integrity failure, not a shared-state-
poisoning one. `record_recovery()` is genuinely unaffected (it never
calls `super().record_recovery()` and never reads `self.clock`
anywhere) — every attack re-run against it closed exactly as claimed.
Nothing in the current wiring plan (`bootstrap.py:55-63`) constructs a
`RecoveryAuthorizer`/`PersistentRecoveryAuthorizer` with a non-default
`clock=` today, but the flaw is reachable through an ordinary,
unrestricted constructor argument, and it falsifies a specific,
load-bearing written claim, not merely an edge case the document was
silent on.

## Other findings

- `CampaignStateStore` cold-start race (already disclosed, out of this
  campaign's scope) reproduced again incidentally during this review's
  own concurrency tests — not new, not v5-introduced, still live.
- The literal-pseudocode unbounded self-recursion in `record_recovery()`'s
  CAS-retry (`self.record_recovery(service)`) did not fail at 480
  calls/24 threads but is a latent engineering gap any real
  implementation must bound, the same shape as v4's already-identified
  F3.

## Overall verdict

**FAIL — not PASS WITH DISCLOSED GAPS.** The design's core claim holds
fully for `record_recovery()` (reconfirmed against every attack that
broke v4, at equal or greater trial volume) but does not hold for
`authorize()`, because its override delegates to `super().authorize()`,
and the base class's own, unmodified `authorize()` computes its own
`now = self.clock()` independent of the override's `trusted_now`. This
is exactly the kind of design-breaking self-consistency failure that
must be verified by reading the code a design delegates to, not assumed
from the design's own prose — reading it here shows the claim is false,
reproduced on two structurally different axes with concrete before/after
verdicts.

The design's honest disclosure of what it does not close (genuine
host-level OS clock skew, multi-host) is accurate — neither overstated
nor understated — reproduced via a genuinely separate process at exactly
the severity the original Gap B attack had.

**Recommendation**: keep `record_recovery()`'s approach unchanged.
`authorize()`'s override needs to either not delegate to
`super().authorize()` at all, or otherwise ensure the base class's own
`self.clock()` call cannot influence the decision — simply asserting
inheritance of a trust property without reading the six lines of base-
class source it depends on is exactly the kind of unverified claim this
campaign's own discipline requires be checked, not assumed.
