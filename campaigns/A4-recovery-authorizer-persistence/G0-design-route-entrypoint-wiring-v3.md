# G0 Design (v3) — Wire `PersistentRecoveryAuthorizer` into `core/route_entrypoint.py`

> **STATUS: Implementation authorized** by Council decision
> `JARVIS-A5-CAMPAIGN-CR-009-DEC-1`
> (`.campaign/decisions/CR-009-DEC-1.md`), committed as-is per that
> decision's own instruction — immutable historical artifact, not
> further revised. Its independent review
> (`G1-review-route-entrypoint-wiring-v3.md`) found `PASS_WITH_DISCLOSED_GAPS`:
> both of `CR-008-DEC-1`'s required closures (Findings 1, 3) verified
> genuinely sound, plus two new minor findings in this document itself
> — §3's compound-scenario disclosure incorrectly includes
> `ledger.fail()` (only `ledger.complete()` can actually co-occur with
> a probe failure) and omits noting the new `import sqlite3` this
> design's own code requires; and testing item 16's suggested
> methodology (a real held SQLite lock) is impractical and inconsistent
> with this codebase's own established convention
> (`tests/test_idempotency.py`'s monkeypatch-based pattern). Council
> dispositioned both as `REQUIRED_IMPLEMENTATION_TIME_CORRECTION` — to
> be fixed directly in the implementation and its tests, not via a
> further design revision. The implementation itself, once complete,
> requires its own fresh independent review before production
> commitment.

Gap: `G-RECOVERYAUTH-WIRING-1`. Revises v2
(`G0-design-route-entrypoint-wiring-v2.md`, `PASS_WITH_DISCLOSED_GAPS`
— see `G1-review-route-entrypoint-wiring-v2.md`) per Council decision
`JARVIS-A5-CAMPAIGN-CR-008-DEC-1`
(`.campaign/decisions/CR-008-DEC-1.md`), which required Findings 1 and
3 closed (`REQUIRED_CLOSURE_IN_V3`), Finding 2 corrected and disclosed
in prose (`ACCEPTED_RESIDUAL_RISK`, no code change), and Findings 4/5
folded in. This document does not repeat v2's unchanged content — the
priority-ordered `_close_recovery()` rewrite (v2 §1-§2, including
`sys.exc_info()`/`prior_failure` mechanics), the lazy per-step
construction (v2 §3), or the exit-code-7 handler (v2 §5) are all
unchanged and not re-litigated here; both are independently verified
sound (`G1-review-route-entrypoint-wiring-v2.md`, empirically
confirmed against the real call sites). v2's own §1-§8 remain the
reference for anything not called out below.

## 1. Finding 1 — `_log_close_recovery_secondary_failure()` must be incapable of propagating any `BaseException`

v2's version let `print(..., file=sys.stderr)` raise unguarded — a
`BrokenPipeError`/`OSError`/`UnicodeEncodeError` there would itself
mask whatever `_close_recovery()` was protecting. Fixed by wrapping the
entire body:

```python
def _log_close_recovery_secondary_failure(
    self,
    primary: BaseException,
    guard_exc: Optional[BaseException],
    record_exc: Optional[BaseException],
) -> None:
    """Best-effort only. MUST NOT raise -- see G0-design-v3 (route-
    entrypoint-wiring) Finding 1. A failure here (e.g. a closed stderr
    pipe) is silently absorbed rather than propagated, because
    propagating it would replace `primary` in exactly the way this
    whole mechanism exists to prevent -- the same class of bug this
    revision was commissioned to close, self-inflicted through the
    fix's own logging path. Silence on a logging failure is an
    acceptable cost; a masked SystemHalted or ClaimReconciled is not.
    """
    try:
        if guard_exc is not None:
            print(
                f"_close_recovery: guard.end_attempt() raised "
                f"{type(guard_exc).__name__}: {guard_exc} -- pre-empted by "
                f"already-propagating {type(primary).__name__}: {primary}",
                file=sys.stderr,
            )
        if record_exc is not None:
            print(
                f"_close_recovery: record_recovery() raised "
                f"{type(record_exc).__name__}: {record_exc} -- pre-empted by "
                f"already-propagating {type(primary).__name__}: {primary}",
                file=sys.stderr,
            )
    except BaseException:  # noqa: BLE001 - deliberately blanket; see docstring
        pass
```

This resolves v2's own open question about local vs. module-level
`import sys` in favor of a module-level `import sys` at the top of
`core/mission_runner.py` (used by both `_close_recovery()`'s
`sys.exc_info()` call and this helper) — one import, not two, and
consistent with this file's existing import style.

The `except BaseException: pass` is deliberately unconditional and
undiscriminating — any exception from the logging attempt, not a
curated subset, is absorbed. A narrower catch (e.g. `except OSError:`)
would still leave a gap for whatever exception type wasn't
anticipated; the whole point of this helper is that its own failure
mode must never matter to the caller.

## 2. Finding 3 — a narrow, structured path for cold-open retry exhaustion, not a broad `sqlite3.OperationalError` catch

v2's `build_recovery_authorizer()` let `_open_campaign_state_with_retry()`'s
`sqlite3.OperationalError` propagate raw. Catching that type broadly in
`main()` would risk misclassifying an unrelated `OperationalError` from
elsewhere in the same process (e.g. `IdempotencyLedger`'s own SQLite
usage, or `AuditLog`'s) as if it were this leg's cold-open failure
specifically. Fixed by translating the failure into a new, narrow,
purpose-specific exception at the source, so `main()` never needs to
inspect `sqlite3.OperationalError` at all:

`core/persistent_recovery_authorizer.py`, new exception:

```python
class RecoveryAuthorizerUnavailable(RuntimeError):
    """Raised only by `build_recovery_authorizer()`
    (`core/route_entrypoint.py`) when `CampaignStateStore` cold-open
    retry (`_open_campaign_state_with_retry()`,
    `infrastructure/persistent_guards.py`) is exhausted. Deliberately a
    distinct type from `sqlite3.OperationalError` itself -- so a
    handler for this exception can never be reached by an unrelated
    `OperationalError` raised anywhere else in the same process (the
    idempotency ledger, the audit log, or anything else that also uses
    SQLite), and an unrelated `OperationalError` is never misreported
    as a recovery-authorizer availability problem."""
```

`core/route_entrypoint.py`, `build_recovery_authorizer()` revised:

```python
# Reused from the sibling RecoveryGuard leg rather than duplicated --
# see G0-design-route-entrypoint-wiring-v2.md §4 for the rationale.
from infrastructure.persistent_guards import _open_campaign_state_with_retry


def build_recovery_authorizer(rt: Any) -> PersistentRecoveryAuthorizer:
    """... (docstring unchanged from v2 §4, plus:) Raises
    `RecoveryAuthorizerUnavailable` -- not `sqlite3.OperationalError`
    directly -- if cold-open retry is exhausted; see Finding 3,
    G0-design-v3."""
    state_path = os.path.join(rt.data, RECOVERY_AUTHORIZER_STATE_FILENAME)
    try:
        cs = _open_campaign_state_with_retry(state_path)
    except sqlite3.OperationalError as exc:
        raise RecoveryAuthorizerUnavailable(
            f"could not open recovery-authorizer state store for "
            f"{rt.data!r} after bounded cold-open retry: {exc}"
        ) from exc
    return PersistentRecoveryAuthorizer(
        cs=cs,
        resource_key=RECOVERY_AUTHORIZER_RESOURCE_KEY,
        pre_authorized=rt.recovery.pre_authorized,
        radius=rt.recovery.radius,
    )
```

`core/route_entrypoint.py`, `main()` gains one new, narrow handler
(exit code 8 — 7 is `RecordRecoveryRetryExhausted`'s):

```python
    except RecoveryAuthorizerUnavailable as exc:
        # Unlike RecordRecoveryRetryExhausted (a post-dispatch bookkeeping
        # failure -- the real action may already have happened) this can
        # only be raised before MissionRunner is even constructed (see
        # the lazy-construction call site, v2 §3) -- nothing has
        # dispatched, no ledger claim exists, no audit intent was
        # recorded. A clean pre-dispatch refusal, not a mid-action
        # uncertainty.
        print(json.dumps({
            "error": str(exc),
            "recovery_authorizer_unavailable": True,
        }))
        return 8
```

`RecoveryAuthorizerUnavailable` must be imported into
`core/route_entrypoint.py` alongside the other names already imported
from `core.persistent_recovery_authorizer`.

### 2.1 Why this is narrow, not a broad reclassification

No other `sqlite3.OperationalError` call site in this codebase is
touched. `core/idempotency.py`'s own `_open_with_retry()` (the pattern
`_open_campaign_state_with_retry()` was explicitly modeled on, per
`infrastructure/persistent_guards.py`'s own docstring) is completely
unaffected — an `OperationalError` from `IdempotencyLedger`
construction still propagates exactly as it does today, uncaught by
anything this design adds, and would still produce today's existing
(unrelated, pre-existing, out of this design's scope) failure mode
for that call site. This design closes exactly one gap: the one this
leg's own new `CampaignStateStore` construction introduces.

## 3. Finding 2 — correcting and disclosing the pre-existing probe-versus-ledger masking (documentation only, no code change)

v2 §1 incorrectly claimed call site 3 (`core/mission_runner.py`'s outer
dispatch `finally`) is reached in one of three *mutually exclusive*
states. It is not. Corrected statement, replacing v2 §1 item 3 in
full:

> If `self.ledger.complete(...)`/`self.ledger.fail(...)` raises (call
> it `E`) — reachable whenever dispatch succeeded and a service is
> present, exactly the precondition under which the post-dispatch probe
> also runs — `E` is *actively propagating* via `sys.exc_info()` when
> the probe's own `try/except BaseException as exc: probe_failure = exc`
> runs. If the probe *also* raises (in this codebase's real exception
> taxonomy, `_probe_recovered()`'s only re-raise path is `SystemHalted`;
> call it `P`), both `E` (active) and `P` (captured as `probe_failure`)
> are simultaneously present by the time `_close_recovery()` is called.
> `_close_recovery()`'s priority rule (`prior_failure` always outranks
> `sys.exc_info()`) means `P` wins — `E` becomes `P.__context__` and
> never reaches `main()`.
>
> **This is pre-existing behavior, unmodified by this design** — `_close_recovery()`
> never sees `record_recovery()`'s failure mode as a factor in this
> particular pairing; `P`-versus-`E` priority is governed entirely by
> the pre-existing `if probe_failure is not None: raise probe_failure`
> line at the outer call site, untouched by v2 or v3. **Accepted as a
> residual risk per Council `CR-008-DEC-1`**, on the grounds that: (a)
> it existed before this leg's wiring work and is not introduced by it;
> (b) in this codebase's actual, closed exception taxonomy, `P` is
> always `SystemHalted` — the highest-priority signal this codebase
> already treats as inviolable — so `P` winning over `E` happens to
> agree with, not contradict, the system's own stated kill-switch-first
> philosophy; (c) resolving it properly would require a broader
> `MissionRunner` exception-policy redesign beyond this leg's narrow
> wiring scope. Not resolved by this design. Named explicitly here, not
> merely implied, per Council's condition.

v2 §7 ("What this revision does not do") gains one line: *"Does not
resolve the pre-existing probe-versus-ledger masking at the outer
dispatch `finally` (Finding 2, `G1-review-route-entrypoint-wiring-v2.md`)
— accepted as a residual per `CR-008-DEC-1`, disclosed in full in this
document's §3."*

## 4. Finding 4 — two new testing-plan items

In addition to v2 §6's items 1-13, unchanged:

14. Force `_log_close_recovery_secondary_failure()`'s underlying
    `print()` call to raise (e.g. a fake `sys.stderr`-like object whose
    `write()` raises) while a primary exception (e.g. `SystemHalted`)
    is actively propagating and both `guard_exc`/`record_exc` are set —
    assert the primary exception still reaches the caller completely
    unmodified (same type, same message), and assert `_close_recovery()`
    itself does not raise anything from the logging attempt.
15. Force the compound scenario disclosed in §3 above — `ledger.complete()`/
    `fail()` raising `E` and the probe also raising `P` — through the
    real `MissionRunner`/entrypoint path, and assert `P` (not `E`)
    reaches `main()`, matching the documented, Council-accepted
    disclosure exactly (not merely asserting *some* exception
    propagates, but the *specific* one this design's own documentation
    says will).

Also new, direct tests for Findings 1 and 3's fixes themselves:

16. Force `_open_campaign_state_with_retry()` to exhaust its bounded
    retries (e.g. holding a real conflicting SQLite lock across all
    attempts) — assert `route_entrypoint.py`'s `main()` returns exit
    code 8 with `{"recovery_authorizer_unavailable": true}` and valid
    JSON on stdout, never an unhandled traceback.
17. Confirm an `OperationalError` raised from an unrelated SQLite call
    site (e.g. a stubbed `IdempotencyLedger` failure) is *not* caught
    by the new exit-code-8 handler — it must propagate exactly as it
    does today, unaffected by this design (directly verifies §2.1's
    "narrow, not broad" claim, not merely asserting it in prose).

## 5. Finding 5 — import-site documentation

Already included in §2's code sample above: the one-line comment
immediately preceding the `from infrastructure.persistent_guards import
_open_campaign_state_with_retry` import. No further code change;
matches Council's condition that "V3 and the eventual implementation
must retain a one-line import-site comment documenting the intentional
private cross-module dependency."

## 6. What remains unchanged from v2

The `_close_recovery()` priority-ordering rewrite itself (`sys.exc_info()`,
`prior_failure`, the guard_exc/record_exc priority order) — unchanged,
already independently verified sound. The lazy `if step.get("service"):`
construction gate — unchanged. Reuse of `rt.recovery.pre_authorized`/
`radius` — unchanged. The exit-code-7 handler for
`RecordRecoveryRetryExhausted` — unchanged, now joined by exit code 8
for the new, narrower `RecoveryAuthorizerUnavailable`. No change to
`core/bootstrap.py`, `core/recovery_authorization.py`,
`core/campaign_state.py`, `infrastructure/guards.py`, or
`infrastructure/persistent_guards.py` (still only imported from, not
modified).

## 7. What this revision does not do

Does not authorize implementation — per `CR-008-DEC-1`'s explicit
terms, a passing review of this v3 document still requires its own,
separate, later Council implementation-authorization decision. Does
not resolve Finding 2 (see §3 — disclosed and accepted as residual,
not fixed). Does not change `RecoveryAuthorizer`'s or
`PersistentRecoveryAuthorizer`'s own decision logic (`authorize()`/
`record_recovery()` bodies unchanged from the already-reviewed
`core/persistent_recovery_authorizer.py`). Requires its own fresh
independent review before any further step.
