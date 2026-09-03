# G1 Review — `G0-design-route-entrypoint-wiring-v3.md`

**Verdict: PASS_WITH_DISCLOSED_GAPS.**

Independent review, fresh instance, no recommendation supplied,
commissioned per Council decision `JARVIS-A5-CAMPAIGN-CR-008-DEC-1`'s
requirement of a fresh independent review of v3. Reviewed against the
actual current contents of every referenced source file. Disposition
of this review's own findings: Council decision `JARVIS-A5-CAMPAIGN-CR-009-DEC-1`
(`.campaign/decisions/CR-009-DEC-1.md`) — both findings below
dispositioned `REQUIRED_IMPLEMENTATION_TIME_CORRECTION`, implementation
of the reviewed v2+v3 design authorized.

Reproduced in full below, exactly as returned by the reviewer.

---

# Independent Adversarial Review — G0 Design v3 (`G0-design-route-entrypoint-wiring-v3.md`)

## Verdict: **PASS_WITH_DISCLOSED_GAPS**

Council's two `REQUIRED_CLOSURE_IN_V3` items are genuinely closed. Finding 1's fix (`_log_close_recovery_secondary_failure()`, v3 §1) is verified, by direct code reading, incapable of propagating any `BaseException` — the entire body sits inside one `try: ... except BaseException: pass`. Finding 3's fix (`RecoveryAuthorizerUnavailable`, v3 §2) is verified narrowly scoped — it wraps only the `_open_campaign_state_with_retry()` call, and the sibling SQLite call sites (`IdempotencyLedger`, `AuditLog`) are independently confirmed to be structurally separate code, never touched. However, v3 — a document commissioned specifically to correct a prior document's inaccurate control-flow citation — introduces a new, narrower inaccuracy of its own in that same corrected section (§3), and its new testing-plan item 16 suggests a test methodology that is both impractical (multi-minute worst case) and inconsistent with this exact codebase's own already-established, already-used convention for the identical sibling scenario. Neither defect is safety-relevant or undoes the two required closures; both are real, verifiable, and should be fixed before implementation.

---

## Verification method

Read v3, v2, the v2 `G1` review, and Council decision `CR-008-DEC-1` in full. Then read, in full or via targeted `grep`, every file v3 changes or references against its actual current contents: `core/mission_runner.py` (both halves, 1531 lines total), `core/route_entrypoint.py` (441 lines, full), `core/persistent_recovery_authorizer.py` (full), `infrastructure/persistent_guards.py` (full), `core/campaign_state.py` (full), `core/idempotency.py` (targeted), `core/audit_log.py` (targeted), `core/recovery_authorization.py` (targeted), `core/bootstrap.py` (targeted), `tests/test_persistent_recovery_authorizer.py` (full), `tests/test_persistent_recovery_guard.py` (targeted), `tests/test_idempotency.py` (targeted), `tests/test_route_entrypoint.py` (grepped — confirmed zero references to any of v3's new names, consistent with nothing being implemented). Confirmed `core/mission_runner.py`'s `_close_recovery` call sites and definition are at the exact same line numbers the v2 `G1` review cited (`:1226, 1231, 1276, 1332`, definition `:1402`) — the file is unmodified since that review, so v3's control-flow claims against it are checkable against present-day ground truth, not a moved target.

---

## Finding 1 (verified sound — no issue): `_log_close_recovery_secondary_failure()` cannot propagate any `BaseException`

v3 §1's rewrite:
```python
try:
    if guard_exc is not None:
        print(...)
    if record_exc is not None:
        print(...)
except BaseException:  # noqa: BLE001
    pass
```
Every statement in the method body — including the f-string interpolations that read `type(guard_exc).__name__` etc. — is inside the single `try`. The `except BaseException: pass` is unconditional and un-narrowed. There is no code path in this function outside the `try` block. This closes Finding 1 exactly as Council required (`CR-008-DEC-1` FINDING_1: "must be incapable of propagating any BaseException"). **Verified true by direct reading, not by trusting the docstring's claim**, per the task's own instruction.

## Finding 2 (correctness, minor — v3 introduces its own new inaccuracy while correcting v2's)

v3 §3's corrected claim states: *"If `self.ledger.complete(...)`/`self.ledger.fail(...)` raises (call it E) — reachable whenever dispatch succeeded and a service is present, exactly the precondition under which the post-dispatch probe also runs..."*

I re-derived this independently against the real control flow (`core/mission_runner.py:1279-1334`):

- `dispatch_returned` is set `True` only immediately after `result = self._dispatch(step)` returns without exception (`:1286-1287`).
- `dispatch_error` is set only in the `except Exception as exc:` branch when dispatch raises (`:1296-1297`) — i.e., `dispatch_error is None` **iff** `dispatch_returned is True`.
- `self.ledger.complete(...)` runs only `if dispatch_error is None:` (`:1304-1307`) — i.e., only when `dispatch_returned is True`.
- `self.ledger.fail(...)` runs only in the `else:` branch (`:1308-1309`) — i.e., only when `dispatch_returned is False`.
- The probe runs only `if dispatch_returned and guard is not None:` (`:1327-1331`).

So `ledger.complete()` raising and the probe running share the precondition `dispatch_returned=True` — v3's claim holds for `complete()`. But `ledger.fail()` raising requires `dispatch_returned=False` — which is exactly the condition under which the probe's own gate (`:1327`) is `False`, so `probe_failure` (`P`) can never be set in that branch. **`ledger.fail()` raising and the probe raising cannot co-occur** — v3's inclusion of `fail()` in this compound scenario is factually wrong. v2's original `G1` review (`G1-review-route-entrypoint-wiring-v2.md` Finding 2) only ever discussed `ledger.complete()`, never `fail()`; v3 introduces this broadened, incorrect framing on its own, while ostensibly fixing v2's inaccuracy. This does not change the accepted-residual disposition (the reachable `complete()`-vs-`P` scenario is real and correctly described otherwise), but it means v3 has not fully met the precision bar Council set specifically for this correction.

**The core "pre-existing, unmodified" claim, however, is independently verified correct**: the actual masking mechanism is the pre-existing, untouched line `if probe_failure is not None: raise probe_failure` at `core/mission_runner.py:1333-1334`, which fires *after* `_close_recovery()` returns, regardless of whether v2/v3's priority-ordered rewrite is applied. I traced both the pre-fix and post-fix `_close_recovery()` behavior: under the current (unfixed) code, `_close_recovery()` could itself raise from its own internal `finally` and pre-empt line 1333-1334 entirely (a *third*, undiscussed masking path specific to today's unfixed code); under v2/v3's rewrite, `_close_recovery()` never raises when `prior_failure`/`sys.exc_info()` is set, so it *reliably* falls through to the unchanged `raise probe_failure` line — meaning v2/v3 actually make the `P`-wins-over-`E` behavior *more* deterministic, not less, but genuinely do not introduce or resolve it. v3's "unmodified by this design" claim is correct; its "complete()/fail()" scope claim is not.

## Finding 3 (verified sound, with one trivial omission)

`build_recovery_authorizer()`'s try/except (v3 §2) wraps only `cs = _open_campaign_state_with_retry(state_path)`; the `PersistentRecoveryAuthorizer(cs=cs, ...)` construction is outside the `try`. Confirmed this construction cannot itself raise `sqlite3.OperationalError`: `PersistentRecoveryAuthorizer.__init__` (`core/persistent_recovery_authorizer.py:105-108`) does no I/O — `super().__init__(**kwargs)` (the frozen `RecoveryAuthorizer` base) is a pure dataclass-field assignment (`core/recovery_authorization.py:90-96`), and the method just stores `self._cs`/`self._resource_key`.

Confirmed the two other named "unrelated" call sites are genuinely separate: `core/idempotency.py`'s `IdempotencyLedger._open_with_retry()` (its own retry loop, own `except sqlite3.OperationalError`) is never called by `build_recovery_authorizer()`; `core/audit_log.py` has its own independent `sqlite3.OperationalError` handling (`core/audit_log.py:155,169,175,370,426,454`). Neither is touched by, nor reachable from, the new `except sqlite3.OperationalError` clause. **§2.1's "narrow, not broad" claim is verified true.**

Exit code 8 is verified free: `core/route_entrypoint.py`'s current module docstring (`:114-126`) and `main()`'s actual `except` clauses (`:411,414,417`, returning `4,5,6`) use only `0,2,3,4,5,6`. No `return 7` or `return 8` exists anywhere in the file (grepped). Both 7 and 8 are free today; v3's framing ("8 — 7 is `RecordRecoveryRetryExhausted`'s") is correct in the context of the cumulative, still-unimplemented v2+v3 design.

**Minor omission**: `build_recovery_authorizer()` is placed in `core/route_entrypoint.py` (per v3 §2's own file heading) and its code sample references `sqlite3.OperationalError` — but that file currently has no `import sqlite3` (confirmed absent from its full import list, `:145-167`), and v3 never calls out adding it. Trivial to fix, but a real gap in a document whose whole purpose is precision.

## Finding — testing plan item 16 is impractical and departs from this codebase's own established convention (correctness, minor)

Item 16: *"Force `_open_campaign_state_with_retry()` to exhaust its bounded retries (e.g. holding a real conflicting SQLite lock across all attempts)..."*

`CampaignStateStore.__init__` (`core/campaign_state.py:114`) connects with `sqlite3.connect(db_path, isolation_level=None, timeout=30.0)` — a 30-second internal SQLite busy-timeout. `_open_campaign_state_with_retry` (`infrastructure/persistent_guards.py:136-154`) retries `_COLD_OPEN_MAX_ATTEMPTS=6` times (`:128`). A genuinely held OS-level lock would force *each* of the 6 attempts to block for up to 30 seconds before that attempt's own connection raises `OperationalError` — exhausting all 6 attempts via a real held lock is a multi-minute test in the worst case, not a practical unit-test.

This also directly contradicts this exact codebase's own already-used convention for the identical sibling pattern (`_open_campaign_state_with_retry`'s own docstring, `infrastructure/persistent_guards.py:139-140`, says it "reuses `core/idempotency.py`'s `IdempotencyLedger._open_with_retry()` pattern by name, not reinventing it"). `tests/test_idempotency.py:132-149` (`test_open_with_retry_is_bounded_not_infinite`) tests that exact retry-bound exhaustion by **monkeypatching `sqlite3.connect`** to always raise — not by holding a real lock — and runs near-instantly. `tests/test_persistent_recovery_guard.py:130-143` goes further, explicitly documenting that this project's test suite *deliberately avoids* forcing real concurrent-schema-creation SQLite lock contention because it is slow/flaky and "not a scenario real deployments hit." Item 16 should have specified monkeypatching (e.g., patching `infrastructure.persistent_guards.CampaignStateStore` or `sqlite3.connect`) as the method, matching established precedent, rather than suggesting a real lock as its example technique. This doesn't undermine the underlying Finding-3 fix — a competent implementer would deviate from the letter of item 16 and use the established pattern — but the design's own suggested methodology, as literally written, does not hold up.

Item 17 (unrelated `OperationalError`, e.g. a stubbed `IdempotencyLedger`, must not be caught by the new handler) is straightforwardly implementable via `pytest.raises(sqlite3.OperationalError)` around `run_one_step()`/`main()` with a monkeypatched `IdempotencyLedger` — no issue.

## Items independently verified correct, no issues found

- **Finding 1's fix** — genuinely non-throwing (above).
- **Finding 3's exception translation** — genuinely narrow (above).
- **Exit code 8** — genuinely free (above).
- **The lazy-construction placement** (v2 §3, unchanged) — the proposed insertion point (immediately after `step`/`total_steps` are read, `core/route_entrypoint.py:352-353`) is genuinely before `ledger = IdempotencyLedger(ledger_path(rt))` (`:365`), confirming v3 §2's exit-code-8 handler comment ("nothing has dispatched, no ledger claim exists") is accurate against the real file structure.
- **`rt.recovery.pre_authorized`/`rt.recovery.radius`** — confirmed real, readable dataclass fields on the base `RecoveryAuthorizer` bootstrap builds (`core/bootstrap.py:55-59`, `core/recovery_authorization.py:93-94`); `build_recovery_authorizer()`'s reuse of them is valid.
- **No interaction with v2's priority-ordering mechanism or the shipped `PersistentRecoveryGuard`/`ClaimReconciled` wiring** — `RecoveryAuthorizerUnavailable` and `RecordRecoveryRetryExhausted` are unrelated `RuntimeError` subclasses raised from mutually exclusive code paths (before vs. deep inside `MissionRunner`); exit codes 6 (`ClaimReconciled`), 7, and 8 don't collide; v3 makes no change to `_close_recovery()`'s priority logic itself.
- **v3 correctly avoids re-opening the core mechanism** — confirmed no proposed change to `_close_recovery()`'s priority ordering; only the logging helper's internals change.

---

## Overall assessment

Council's two hard-required closures (Findings 1 and 3) are real, verified, and correctly implemented as designed — not merely asserted. Finding 2's disclosure correctly identifies and correctly attributes the pre-existing, unmodified masking mechanism (independently re-derived and confirmed against the real, unchanged `core/mission_runner.py:1333-1334`), satisfying Council's substantive requirement, but the document's own restated control-flow enumeration contains a new, narrower factual error (the `ledger.fail()` inclusion) that a document commissioned for exactly this kind of precision correction should not have introduced. Testing item 16, as literally written, is impractical and inconsistent with this codebase's own established, already-in-use convention for the identical sibling test. Neither gap is safety-relevant, neither undoes the required closures, and both are cheap to fix (drop "fail()" from §3's compound-scenario framing; specify monkeypatching in item 16; add the missing `import sqlite3` note). Given the cumulative v2+v3 design, I do not consider it defect-free enough for an unqualified PASS, but it is materially sound and implementation-ready subject to these small, disclosed corrections and Council's own separate implementation-authorization decision.

---

## Disposition

Per Council decision `JARVIS-A5-CAMPAIGN-CR-009-DEC-1`: both findings
dispositioned `REQUIRED_IMPLEMENTATION_TIME_CORRECTION`. Implementation
of the reviewed v2+v3 design is authorized, with the corrections
applied directly in the implementation and its tests — no v4 design
document or further design-review cycle required. The completed
implementation requires its own fresh independent review before
production commitment.
