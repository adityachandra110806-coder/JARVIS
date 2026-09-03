# G0 Design (v2) — Wire `PersistentRecoveryAuthorizer` into `core/route_entrypoint.py`

> **STATUS: DECISION PENDING. Not implementation-authorized.**
> Independent review complete (`G1-review-route-entrypoint-wiring-v2.md`,
> verdict `PASS_WITH_DISCLOSED_GAPS`). A Council request
> (`JARVIS-A5-CAMPAIGN-CR-008`) asking Council to disposition the
> review's five findings and decide whether to authorize implementation
> was drafted and submitted twice (`codex exec -s read-only`), both
> attempts failing identically with a backend `HTTP 404` on
> `chatgpt.com/backend-api/codex/responses` — confirmed not a version
> issue (retried after updating codex-cli 0.147.0 → 0.153.0) and not a
> credentials issue (retried again after a fresh `codex login`), and
> confirmed not specific to this request (an isolated trivial prompt
> failed identically). Council is currently unreachable for reasons
> outside this session's control. This document and its review are
> committed as the historical record of work completed under
> `CR-007-DEC-1`'s authorization; no implementation may proceed against
> it until `CR-008-DEC-1` (or an equivalent decision) actually exists.

Gap: `G-RECOVERYAUTH-WIRING-1`. Revises v1
(`G0-design-route-entrypoint-wiring.md`, FAILED review — see
`G1-review-route-entrypoint-wiring.md`) per Council decision
`JARVIS-A5-CAMPAIGN-CR-007-DEC-1`, which authorized this revision with
`core/mission_runner.py` explicitly in scope, limited to "recovery-
accounting closure control flow necessary to ensure that
`RecordRecoveryRetryExhausted` cannot replace an already-propagating
`SystemHalted`, a captured probe failure, `ClaimReconciled` from
`guard.end_attempt()`, or another pre-existing `BaseException`." This
document does not repeat v1's background (problem statement, why
`route_entrypoint.py` needs its own authorization, why the attribute-
replacement seam is sound) — see v1 §1 and §3, both unchanged and not
re-litigated here. This document covers only what changes: the
`core/mission_runner.py` fix, and the two lesser fixes (bounded
`CampaignStateStore` retry, lazy construction) v1's review also found.

## 1. What v1 got wrong, restated precisely

`core/mission_runner.py`'s `_close_recovery()` calls
`self.rt.recovery.record_recovery(service)` from inside a `finally`
block. Once `rt.recovery` is a `PersistentRecoveryAuthorizer`,
`record_recovery()` can raise `RecordRecoveryRetryExhausted`
(Gap E, already Council-accepted as a residual — `CR-004-DEC-1`). By
ordinary Python semantics, a new exception raised inside a `finally`
replaces whatever was already propagating into it. `_close_recovery()`
is reached from three places in `core/mission_runner.py`, in contexts
where something may already be propagating or already be captured
for a deferred re-raise:

1. `_gated_step()`'s `claim()`-failure handler (`except BaseException:
   ...; self._close_recovery(...); raise`) — an active exception.
2. `_gated_step()`'s intent/audit-write handler (same pattern) — an
   active exception.
3. `_gated_step()`'s outer `finally` around dispatch (`self._close_recovery(...)`,
   followed by `if probe_failure is not None: raise probe_failure`) —
   either an active exception (if `_dispatch`/`ledger.complete`/
   `ledger.fail` raised and is still unwinding), a **captured, deferred**
   exception (`probe_failure`, caught earlier in the same `finally` and
   held for re-raise afterward — not visible via `sys.exc_info()` by
   the time `_close_recovery` runs, since its own `except` block has
   already exited), or nothing at all (the ordinary success path).

There is a fourth call site (`if claim_result.action is not
ResumeAction.RUN: ...; self._close_recovery(...)`) where nothing is
propagating — `guard.end_attempt()` raising there (e.g.
`ClaimReconciled`) is pre-existing, already-shipped, already-reviewed
behavior (part of `G-ROUTEENTRYPOINT-PROPAGATION-1`) that this design
must not change.

## 2. Fix — priority-ordered `_close_recovery()`, one new parameter at one call site

`core/mission_runner.py`, `_close_recovery()` rewritten in full:

```python
def _close_recovery(
    self,
    guard: Optional[RecoveryGuard],
    service: Optional[str],
    recovered: bool,
    prior_failure: Optional[BaseException] = None,
) -> None:
    """Runs `guard.end_attempt()` then `self.rt.recovery.record_recovery()`,
    both unconditionally — every attempt still consumes blast radius
    and still releases its reservation, exactly as before. What changes
    (A4, RecoveryAuthorizer-leg wiring, `G-RECOVERYAUTH-WIRING-1`): a
    new failure raised by either of those two calls is never allowed to
    silently replace a failure that was already decided to propagate.
    Priority, highest first: (1) `prior_failure` — an exception the
    caller already captured for a deferred re-raise (the probe-failure
    case: caught in its own `except`, so `sys.exc_info()` no longer
    sees it by the time this runs); (2) whatever is actively propagating
    into this call per `sys.exc_info()` — covers `SystemHalted` from
    `_dispatch`/the probe, and a `ledger.claim()`/`complete()`/`fail()`/
    audit-write failure, all of which call this method from a context
    where `sys.exc_info()` correctly reflects them; (3) `guard.end_attempt()`'s
    own failure (e.g. `ClaimReconciled` — matches this leg's pre-
    existing, already-shipped propagation exactly, when nothing above
    applies); (4) `record_recovery()`'s own failure (`RecordRecoveryRetryExhausted`)
    — lowest priority, surfaced only when nothing above pre-empts it,
    never silently swallowed. A pre-empted secondary failure is not
    silently dropped either — see `_log_close_recovery_secondary_failure()`.
    """
    already_propagating = prior_failure if prior_failure is not None else sys.exc_info()[1]
    guard_exc: Optional[BaseException] = None
    if guard is not None:
        try:
            guard.end_attempt(recovered)
        except BaseException as exc:  # noqa: BLE001 - re-raised or logged below
            guard_exc = exc
    record_exc: Optional[BaseException] = None
    if service:
        try:
            self.rt.recovery.record_recovery(service)
        except BaseException as exc:  # noqa: BLE001 - re-raised or logged below
            record_exc = exc

    if already_propagating is not None:
        if guard_exc is not None or record_exc is not None:
            self._log_close_recovery_secondary_failure(
                already_propagating, guard_exc, record_exc
            )
        return
    if guard_exc is not None:
        raise guard_exc
    if record_exc is not None:
        raise record_exc
```

New private helper, same file:

```python
def _log_close_recovery_secondary_failure(
    self,
    primary: BaseException,
    guard_exc: Optional[BaseException],
    record_exc: Optional[BaseException],
) -> None:
    """A pre-empted `_close_recovery()` failure is real evidence, not
    noise — logged to stderr (never raised, never written to the audit
    DB from inside this already-unwinding path, since a write that can
    itself fail would reopen exactly the masking problem this method
    exists to close). Best-effort observability, per Council
    `CR-007-DEC-1`'s condition; not a new safety mechanism, and not
    claimed to be one."""
    import sys as _sys  # local import matches this method's narrow,
                         # rarely-exercised purpose; avoids a module-level
                         # `sys` import if the reviewer prefers isolating it
    if guard_exc is not None:
        print(
            f"_close_recovery: guard.end_attempt() raised "
            f"{type(guard_exc).__name__}: {guard_exc} -- pre-empted by "
            f"already-propagating {type(primary).__name__}: {primary}",
            file=_sys.stderr,
        )
    if record_exc is not None:
        print(
            f"_close_recovery: record_recovery() raised "
            f"{type(record_exc).__name__}: {record_exc} -- pre-empted by "
            f"already-propagating {type(primary).__name__}: {primary}",
            file=_sys.stderr,
        )
```

(Whether the local `import sys as _sys` or a single module-level
`import sys` at the top of `core/mission_runner.py` — currently absent
— is preferable is left to the reviewer; either is a one-line addition.
This document's own preference is the module-level import, used
directly by `_close_recovery()` too, since a local import inside a
rarely-called helper saves nothing meaningful and a module-level import
is this codebase's existing convention everywhere else in the file.)

One-line change at the single call site that has a *captured, deferred*
exception (`prior_failure`) rather than one `sys.exc_info()` already
sees — the outer `finally` around dispatch:

```python
            self._close_recovery(
                guard, service, recovered=recovered, prior_failure=probe_failure,
            )
```

(was: `self._close_recovery(guard, service, recovered=recovered)`.)
The other three call sites are unchanged text — `prior_failure`
defaults to `None`, and `sys.exc_info()` already correctly reflects an
active exception at each of them (see §1's enumeration).

### 2.1 Why this is the minimal fix, not a broader rewrite

No change to `_gated_step()`'s own control flow, try/except/finally
structure, or any of its other exception handling. No change to
`_dispatch()`, `_probe_recovered()`, `_guard_for()`, or any other
method. The diff to `core/mission_runner.py` is: one new top-of-file
import (`sys`), one rewritten method (`_close_recovery`, same
signature plus one optional trailing parameter, so every existing
caller not shown above is unaffected — there are only the four call
sites already enumerated), one new private helper method, and one
call site gaining one keyword argument.

### 2.2 What does not change (must be verified by testing, not merely asserted)

- `ClaimReconciled`'s existing, already-shipped propagation
  (`G-ROUTEENTRYPOINT-PROPAGATION-1`) is bit-for-bit unaffected in every
  scenario where `record_recovery()` does *not* raise — which is always
  true today for the base `RecoveryAuthorizer`, and remains true after
  this wiring for any non-recovery step or any recovery step whose
  blast-radius CAS write does not hit `MAX_RETRIES`. `guard_exc` is
  still raised via `raise guard_exc` whenever nothing outranks it —
  same exception object, reaching the same three call sites' `raise`/
  return points, functionally identical to today's direct propagation.
- `SystemHalted` from `_dispatch()` or the probe continues to reach
  `main()` as `SystemHalted` — `_close_recovery()` never raises when
  something is already propagating, so the existing `except SystemHalted:
  raise` at `run_step()`'s outer level (and `probe_failure`'s own
  deferred re-raise) are both unaffected in substance, only now
  correctly protected against being overwritten by a new
  `RecordRecoveryRetryExhausted`.
- The already-existing invariant that `end_attempt()` and
  `record_recovery()` are *both* always attempted, unconditionally,
  regardless of what either raises — unchanged; still exactly two
  `try`/`except` blocks that always both execute, never short-circuited
  by one another.

## 3. Fix — lazy construction, no provider-closure needed

v1's Finding 5 recommended mirroring `build_guard_provider()`'s
laziness. `RecoveryGuard` needs a closure because `MissionRunner`
constructs a fresh guard *per service*, discovered only once dispatch
begins. `RecoveryAuthorizer` has no such need — `route_entrypoint.py`'s
`run_one_step()` already knows the step's `service` field before
`MissionRunner` is even constructed (`step: Step = payload["step"]` is
parsed well before that point). So the minimal fix is a plain
conditional at the existing call site, not a closure:

```python
    step: Step = payload["step"]
    total_steps = int(payload.get("total_steps", index + 1))

    if step.get("service"):
        rt.recovery = build_recovery_authorizer(rt)
```

placed immediately after `step` is available (still before
`MissionRunner` is constructed). For any step without a `service`
field, `rt.recovery` remains the base `RecoveryAuthorizer` `Runtime.__init__`
already built — never consulted (`core/mission_runner.py`'s existing
`if service:`/`if service else None` guards, unchanged), and no
`CampaignStateStore` is ever opened for it. `build_recovery_authorizer()`
itself is unchanged from v1 §4.2, corrected per §4 below.

## 4. Fix — bounded retry around `CampaignStateStore` construction

`build_recovery_authorizer()`, revised:

```python
from infrastructure.persistent_guards import _open_campaign_state_with_retry
```

```python
def build_recovery_authorizer(rt: Any) -> PersistentRecoveryAuthorizer:
    """The only place a `PersistentRecoveryAuthorizer` is constructed
    for `/route`, and only reached for a service-bearing recovery step
    (see the lazy-construction call site in `run_one_step()`). Reuses
    `rt.recovery`'s already-bootstrapped `pre_authorized`/`radius`
    rather than re-parsing the environment (see v1 §4.2's rationale,
    unchanged). `_open_campaign_state_with_retry()` is imported from
    `infrastructure.persistent_guards` rather than duplicated — a
    private (underscore-prefixed) function reused across this
    campaign's two legs deliberately, per this campaign's own
    established aversion to duplicating frozen/shared logic (see
    `G0-design-v6.md` §2's rejected-alternative reasoning) — the
    alternative (copying the retry loop here) risks the two legs'
    retry tuning silently drifting apart, which this campaign has
    already been burned by once for a different piece of duplicated
    logic. Flagged explicitly for the reviewer's judgment: crossing a
    leading-underscore boundary is not this codebase's typical pattern,
    even though Python does not enforce it.
    """
    state_path = os.path.join(rt.data, RECOVERY_AUTHORIZER_STATE_FILENAME)
    cs = _open_campaign_state_with_retry(state_path)
    return PersistentRecoveryAuthorizer(
        cs=cs,
        resource_key=RECOVERY_AUTHORIZER_RESOURCE_KEY,
        pre_authorized=rt.recovery.pre_authorized,
        radius=rt.recovery.radius,
    )
```

`core/route_entrypoint.py` gains one new import
(`from infrastructure.persistent_guards import _open_campaign_state_with_retry`
inside `core/persistent_recovery_authorizer.py`, not `route_entrypoint.py`
itself — `route_entrypoint.py` only imports `build_recovery_authorizer`
and the two new constants from `core.persistent_recovery_authorizer`,
unchanged from v1's import shape). `infrastructure/persistent_guards.py`
itself is not modified — only imported from, an already-established
pattern (`route_entrypoint.py` already imports `ClaimReconciled` and
`PersistentRecoveryGuard` from it today).

## 5. Exit-code-7 handler in `main()` — unchanged from v1

v1 §4.4's proposed handler is unchanged in substance (exit code 7,
`{"error": ..., "blast_radius_uncertain": True}`), with one correction
already noted in v1 itself: the import of `RecordRecoveryRetryExhausted`
must come from `core.persistent_recovery_authorizer`, not
`core.recovery_authorization`.

## 6. Testing plan

All of v1 §6's items, unchanged, plus:

7. Force `guard.end_attempt()` to raise `ClaimReconciled` and
   `record_recovery()` to raise `RecordRecoveryRetryExhausted` in the
   same `_close_recovery()` call (via stubs/monkeypatching against the
   real `MissionRunner`) — assert `ClaimReconciled` propagates,
   `RecordRecoveryRetryExhausted` does not, and both calls (`end_attempt`,
   `record_recovery`) still actually executed (state-visible side
   effects from both, not just the propagation behavior).
8. Force `record_recovery()` alone to raise while dispatch, the probe,
   and `guard.end_attempt()` all succeed — assert
   `RecordRecoveryRetryExhausted` *does* propagate all the way to
   `main()`'s new handler (the "no prior exception exists" case,
   Council's explicit condition) with exit code 7 and correct JSON.
9. Force a `SystemHalted` from `_dispatch()` (or from the probe) *and*
   `record_recovery()` raising — assert exit code 4 with `{"halted": True}`,
   never exit code 7 — the headline regression this whole revision
   exists to close.
10. Force a `probe_failure` (any exception, not necessarily
    `SystemHalted`) *and* `record_recovery()` raising — assert the
    probe failure propagates, not `RecordRecoveryRetryExhausted` —
    covers the `prior_failure`-specific path distinct from the
    `sys.exc_info()` path tests 7-9 exercise.
11. Force a `claim()` failure (line ~1224's `except BaseException:`
    site) with `record_recovery()` also raising — assert the original
    claim() exception propagates.
12. Existing `tests/test_route_entrypoint.py` and
    `tests/test_reconciliation_scheduler.py` suites, run unmodified
    against the revised `_close_recovery()`, must remain fully green —
    the concrete evidence that `ClaimReconciled`'s pre-existing
    propagation is genuinely unaffected in the common case, not merely
    argued to be.
13. `stderr` capture test confirming
    `_log_close_recovery_secondary_failure()` actually writes something
    identifiable when a secondary failure is pre-empted, and writes
    nothing when there is no secondary failure (does not fire
    spuriously on the ordinary success path).

## 7. What this revision does not do

Does not modify `core/route_entrypoint.py`'s existing exit codes 0-6,
`core/bootstrap.py`, `core/recovery_authorization.py`,
`core/campaign_state.py`, `infrastructure/guards.py`, or
`infrastructure/persistent_guards.py` (only imports one already-private
function from the last of these). Does not change `RecoveryAuthorizer`'s
or `PersistentRecoveryAuthorizer`'s own decision logic — `authorize()`
and `record_recovery()`'s bodies are byte-for-byte unchanged from the
already-reviewed `core/persistent_recovery_authorizer.py`. Does not
resolve Gap E itself (still Council-accepted residual) — only ensures
its already-disclosed failure mode can never outrank a higher-priority
signal, and is never silently dropped even when pre-empted. Does not
authorize implementation — requires its own fresh independent review
first, per `CR-007-DEC-1`.
