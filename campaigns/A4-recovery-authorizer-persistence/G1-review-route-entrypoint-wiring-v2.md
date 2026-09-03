# G1 Review — `G0-design-route-entrypoint-wiring-v2.md`

> **STATUS: DECISION PENDING.** These findings are the basis of a
> Council request (`JARVIS-A5-CAMPAIGN-CR-008`) asking for finding
> disposition and implementation authorization. That request could not
> be delivered — Council is currently unreachable (backend `HTTP 404`,
> confirmed not a version or credentials issue). See
> `G0-design-route-entrypoint-wiring-v2.md`'s own status header for the
> full account. No implementation may proceed against this design until
> `CR-008-DEC-1` (or an equivalent decision) actually exists.

**Verdict: PASS_WITH_DISCLOSED_GAPS.**

Independent review, fresh instance, no recommendation supplied,
commissioned per Council decision `JARVIS-A5-CAMPAIGN-CR-007-DEC-1`'s
explicit requirement of one fresh independent review of the v2
revision. Reviewed against the actual current contents of every
referenced source file, and empirically, by executing the design's own
transcribed `_close_recovery()` code against reconstructions of all
four real call sites plus one compound scenario the design does not
consider.

Reproduced in full below, exactly as returned by the reviewer.

---

# Independent Adversarial Review — G0 Design v2 (`G0-design-route-entrypoint-wiring-v2.md`)

## Verdict: **PASS_WITH_DISCLOSED_GAPS**

The core mechanism v1 was FAILed for — priority-ordered `_close_recovery()` protecting an already-propagating exception from being replaced by `RecordRecoveryRetryExhausted` — is genuinely, rigorously correct. I verified it against the real, current `core/mission_runner.py` control flow both by close reading and by empirically executing the design's exact transcribed code against every one of its own four enumerated call sites (Python 3.12.10, this repo's target interpreter version's sibling). It works as claimed. However, the design introduces one new, undisclosed failure mode of its own (in `_log_close_recovery_secondary_failure()`), fails to fully close one already-identified gap (unhandled `sqlite3.OperationalError` after retry exhaustion still violates the "always prints JSON" contract), and its own §1 control-flow enumeration for call site 3 is factually inaccurate (claims mutual exclusivity between two states that can co-occur) — undisclosed, though its practical safety impact today is low given this codebase's narrow exception taxonomy. None of these require re-architecting the approach; all are small, identifiable, fixable-before-implementation gaps, which is why this is PASS_WITH_DISCLOSED_GAPS rather than FAIL.

---

## Verification method

I read the v2 design, v1 design, and v1's FAIL review in full, then read the actual current source of every file in scope (`core/mission_runner.py` in full — 1530 lines; `core/route_entrypoint.py`, `core/bootstrap.py`, `core/recovery_authorization.py`, `core/persistent_recovery_authorizer.py`, `infrastructure/persistent_guards.py`, `core/campaign_state.py`, `tests/test_persistent_recovery_authorizer.py`, `tests/test_route_entrypoint.py`). I then transcribed the design's exact proposed `_close_recovery()` code into a standalone script and ran it against reconstructions of all four real call sites, including a compound scenario the design does not consider, using this machine's real Python 3.12.10 interpreter, to settle several subtle `sys.exc_info()`/`finally` semantics questions empirically rather than from memory.

Confirmed via `grep _close_recovery(` against the real file: exactly four call sites (`core/mission_runner.py:1226, 1231, 1276, 1332`) plus the definition (`:1402`) — matching the design's claim "there are only the four call sites already enumerated" (§2.1).

---

## Finding 1 (safety-relevant, narrow/low-probability) — `_log_close_recovery_secondary_failure()` can itself raise and reintroduce the exact masking bug this design exists to close

The rewritten `_close_recovery()` (v2 §2) does:
```python
if already_propagating is not None:
    if guard_exc is not None or record_exc is not None:
        self._log_close_recovery_secondary_failure(already_propagating, guard_exc, record_exc)
    return
```
`_log_close_recovery_secondary_failure()` (v2 §2, new helper) calls `print(..., file=_sys.stderr)` twice, unguarded by any `try/except`. `print()` to a stream can raise — most concretely `BrokenPipeError`/`OSError` if the consuming process (the `/route` skill driving this as a subprocess per `core/route_entrypoint.py`'s own module docstring, "Drives exactly one step of a mission per process invocation") has closed or timed out on the pipe, or `UnicodeEncodeError` under a non-UTF-8 stderr encoding. If that print raises, the new exception propagates out of `_log_close_recovery_secondary_failure()`, out of the `if already_propagating is not None:` branch of `_close_recovery()` (which has no enclosing `try` of its own), and out of `_close_recovery()` itself — a **new** exception raised from inside a call that is itself invoked from a `finally` or an `except…raise` block at every one of the four call sites. By the identical `finally`-block exception-replacement mechanism v1 was FAILed for, this new exception (e.g. `BrokenPipeError`) would silently replace whatever was already propagating — `SystemHalted`, `ClaimReconciled`, a captured `probe_failure`, or an ordinary claim/audit-write exception.

This directly contradicts the design's own stated reasoning for choosing stderr over an audit-DB write (v2 §2, `_log_close_recovery_secondary_failure` docstring): *"never written to the audit DB from inside this already-unwinding path, since a write that can itself fail would reopen exactly the masking problem this method exists to close."* That reasoning is correct — and it applies equally to `print()` on stderr, which the design does not apply it to. The established discipline elsewhere in this exact codebase (`infrastructure/persistent_guards.py:332-336`, `_terminate_own_claim`'s docstring: *"Failure here must not become this caller's failure"*) is to wrap best-effort logging/cleanup in a construct that cannot itself propagate. `_log_close_recovery_secondary_failure()` does not follow that precedent.

**Fix is trivial** (wrap the body, or each `print()` call, in `try: ... except BaseException: pass`), and this is a real, disclosable gap the design should either fix before implementation or explicitly accept as a documented, bounded residual (in the style of Gap E). It currently does neither — it asserts the masking problem is closed by construction, and that assertion is not quite true for this one new code path.

## Finding 2 (correctness, moderate — pre-existing, not introduced by v2, but mischaracterized/undisclosed) — call site 3's own control-flow enumeration is inaccurate; a probe failure can silently mask a genuinely-propagating ledger/audit exception, independent of `record_recovery()`

v2 §1 (item 3) describes the third call site (`core/mission_runner.py:1332`, inside the outer `finally:` at `:1310`) as being reached in exactly one of three mutually exclusive states: "either an active exception… **or** a captured, deferred exception (`probe_failure`)… **or** nothing at all." This is false — they can co-occur, and the real control flow makes this a reachable path, not a contrived corner case:

- `dispatch_returned=True` and `guard is not None` are exactly the precondition (`core/mission_runner.py:1327`) under which the probe runs.
- Both of those are also exactly the precondition under which `self.ledger.complete(...)` (`:1305`) is the statement that ran just before the `finally`. If `ledger.complete()` raises (call it `E`), that exception is *already actively propagating* into the `finally` block when the probe's own `try/except BaseException as exc: probe_failure = exc` (`:1328-1331`) runs.
- If the probe itself raises (in this codebase's real exception taxonomy, `_probe_recovered()`'s only re-raise path is `SystemHalted`, `core/mission_runner.py:1395-1398`; call this `P`), `probe_failure` is set to `P`.

I verified empirically that `sys.exc_info()` correctly reflects `E` throughout — including *after* the probe's own nested `except` block exits, confirming Python's exception-state stack is correctly restored across nested try/except (this is the mechanic v2's whole design leans on, and it does work correctly). But the design's rewritten `_close_recovery()` is called as `self._close_recovery(guard, service, recovered=recovered, prior_failure=probe_failure)` (`:1332`), and its own priority rule — `already_propagating = prior_failure if prior_failure is not None else sys.exc_info()[1]` — means `prior_failure` (`P`) **always** wins over `sys.exc_info()` (`E`) whenever both are set. Then the pre-existing, **unmodified** line `core/mission_runner.py:1333-1334` (`if probe_failure is not None: raise probe_failure`) raises `P` inside the still-unwinding `finally` for `E`, which by ordinary Python semantics replaces `E` — `E` becomes `P.__context__`, never reaches `main()`, never gets logged by anything (this is a different code path from `_close_recovery`'s own new logging helper, which never sees this pair at all).

Empirical confirmation (transcribed exactly, using the design's own `_close_recovery` code):
```
=== Scenario D (COMPOUND): ledger.complete()/fail() raises E (actively propagating into finally) AND probe ALSO raises P; record_recovery raises R too ===
  at top of outer finally, sys.exc_info(): <class '__main__.LedgerBoom'>
  after probe's own except exits, sys.exc_info(): <class '__main__.LedgerBoom'>
  FINAL exception that reached the caller: SystemHalted probe ALSO says halted
  __context__ (what got silently demoted): ledger.complete() blew up
```
This is **not introduced by v2** — it is reachable in today's shipped, unmodified `core/mission_runner.py` too (`record_recovery()` never raising today doesn't change this, since `R` is irrelevant to the `P`-vs-`E` pairing). And in this codebase's actual exception taxonomy, `P` is realistically always `SystemHalted` (the one thing `_probe_recovered()` re-raises), so `P` winning over `E` happens to agree with this whole codebase's stated philosophy that a kill-switch trip is the highest-priority signal (`core/mission_runner.py:47-51`) — so I do not believe this is currently exploitable to produce an *unsafe* outcome. But: (a) the design's own §1 prose is factually wrong about mutual exclusivity, which matters because a design that rewrites exactly this function for exactly this class of bug should have noticed and disclosed this; (b) Council's own established discipline in this campaign (Gap A, Gap B, Gap E, all in `core/persistent_recovery_authorizer.py`'s and `infrastructure/persistent_guards.py`'s module docstrings) is to explicitly name and accept every residual masking risk it finds, and this one goes unnamed in v2's §7 ("What this revision does not do"), which lists everything else it deliberately leaves untouched but not this. This should be added to that section, or fixed, before implementation.

## Finding 3 (correctness, moderate — partial, undisclosed miss of v1's own Finding 3) — bounded retry narrows but does not eliminate the "unhandled exception, zero JSON output" failure mode

`v2 §3`'s own transcribed snippet places the lazy-construction check immediately after `step`/`total_steps` are read, before `ledger = IdempotencyLedger(ledger_path(rt))` (`core/route_entrypoint.py:365`) and the surrounding `try:`/`finally: ledger.close()` (`:366-380`). `build_recovery_authorizer()` (v2 §4) calls `_open_campaign_state_with_retry(state_path)` (imported from `infrastructure/persistent_guards.py:136-154`), which bounds retries at `_COLD_OPEN_MAX_ATTEMPTS=6` (`infrastructure/persistent_guards.py:128`) but, on exhaustion, does `raise last_exc` (`:154`) — a real `sqlite3.OperationalError`. `core/route_entrypoint.py`'s `main()` (`:409-433`) has exactly three `except` clauses — `SystemHalted`, `InvalidId`, `ClaimReconciled` — none of which catch `sqlite3.OperationalError`. Under sustained lock contention (the exact, three-times-independently-rediscovered failure mode `_open_campaign_state_with_retry`'s own docstring names, `infrastructure/persistent_guards.py:142-146`), this would still produce an unhandled Python traceback and zero JSON output on stdout — precisely the "always prints JSON" contract violation v1's review Finding 3 identified as needing to be closed. v2 substantially *reduces* the probability of this (bounded retry with backoff vs. a bare, unretried call) but does not eliminate the unhandled-exception path, and — unlike Gap E, which is explicitly disclosed as a bounded, accepted residual — this residual goes unmentioned in v2's document. A `main()` handler analogous to the exit-code-7 handler (or reuse of it) would close this properly; at minimum it should be disclosed as an accepted residual.

## Finding 4 (correctness, minor) — the design's testing plan (§6, items 7–13) does not exercise Findings 1 or 2

None of the design's own thirteen testing items force a stderr write failure inside `_log_close_recovery_secondary_failure()` (Finding 1), nor do any force the compound `sys.exc_info()`-active-and-`prior_failure`-set scenario at call site 3 (Finding 2). Item 13 tests only that the helper "writes something identifiable" on the ordinary pre-empted-failure path and "writes nothing" on the ordinary success path — it does not test the helper's own failure mode. A real test author implementing this design would not be prompted to catch either gap from the plan alone.

## Finding 5 (minor) — crossing the leading-underscore boundary is a real but low-risk coupling choice

`_open_campaign_state_with_retry` (`infrastructure/persistent_guards.py:136`) is a pure, side-effect-free-except-for-the-store module-level function. Confirmed no circular-import risk: `infrastructure/guards.py` imports only stdlib/dataclasses/typing, and `infrastructure/persistent_guards.py` imports only `core.campaign_state`/`infrastructure.guards` — nothing in that chain imports back from `core.persistent_recovery_authorizer` or `core.recovery_authorization`. The import is mechanically safe. The design (v2 §4) already flags this exact concern for reviewer judgment; agreed it's real but acceptable — the risk is that a future maintainer, seeing the leading underscore, changes this function's contract without realizing `core/persistent_recovery_authorizer.py` also depends on it. Worth a one-line comment at the import site noting the cross-module reuse, not a blocker.

## Items verified and found correct (no issues)

- **Priority ordering at all four named call sites, in isolation** — confirmed both by code reading and by executing the design's exact `_close_recovery()` transcription against reconstructions of sites 1 (`:1224-1227`, claim failure), 2 (`:1274-1277`, audit-write failure — structurally identical to site 1, not separately re-tested), 3 (`:1332`, probe/`prior_failure`), and 4 (`:1229-1231`, no active exception, `guard_exc`/`ClaimReconciled`). All four produced exactly the outcome the design claims — the higher-priority exception propagates, the lower-priority one is suppressed (not swallowed silently — logged when a masking would otherwise occur), and both `guard.end_attempt()`/`record_recovery()` are unconditionally attempted (verified via `guard_called`/`record_called` flags in the harness).
- **`sys.exc_info()` reliability inside a bare `finally` during unwind, including across nested function calls and nested try/except that itself catches-and-discards an exception** — confirmed empirically not to leak or reset incorrectly.
- **Why `prior_failure` is needed only at call site 3** — confirmed: once a caught exception's own `except…as exc:` block exits (as `probe_failure`'s capture at `:1330-1331` does, before `_close_recovery` is even called), `sys.exc_info()` no longer reports it — exactly the design's stated reason, and exactly why sites 1/2/4 correctly need no such threading.
- **`ClaimReconciled`'s pre-existing propagation (`G-ROUTEENTRYPOINT-PROPAGATION-1`)** — confirmed bit-for-bit preserved for the ordinary case (no `record_recovery()` failure): `guard_exc` reaches `raise guard_exc` unchanged, same object, same three call sites.
- **Lazy-construction placement and `pre_authorized`/`radius` reuse** — correctly gated on `step.get("service")`, correctly placed before `MissionRunner` construction, correctly reads `rt.recovery`'s base-class fields before overwriting the attribute.
- **Exit code 7 / JSON shape** — still free, and the import-source correction (`RecordRecoveryRetryExhausted` from `core.persistent_recovery_authorizer`, confirmed defined there, not in `core.recovery_authorization`) is accurate.
- **No modification to the five other named files** — confirmed: `core/recovery_authorization.py`, `core/campaign_state.py`, `infrastructure/guards.py`, `infrastructure/persistent_guards.py` all read exactly as the design describes them, unmodified by anything proposed.

---

## Reviewer's recommendation (not a disposition — Council's, per this campaign's established practice)

Before implementation: (1) wrap `_log_close_recovery_secondary_failure()`'s body so it cannot itself raise (Finding 1); (2) either add a `main()` handler for the post-retry-exhaustion `sqlite3.OperationalError` or explicitly disclose it as an accepted residual, matching Gap E's treatment (Finding 3); (3) correct §1's mutual-exclusivity claim and add a one-line disclosure of the pre-existing `probe_failure`-vs-ledger-exception masking to §7 (Finding 2) — no code change required for this one; (4) add two test cases (helper-raises-on-stderr-write; compound `sys.exc_info()`-active-plus-`prior_failure`-set) to the plan. None of these require rethinking the approach — the core priority-ordering fix is sound and demonstrably closes v1's Findings 1 and 2 as claimed.
