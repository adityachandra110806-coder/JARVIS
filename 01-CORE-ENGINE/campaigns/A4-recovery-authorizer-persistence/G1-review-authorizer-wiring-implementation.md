# G1 Review — RecoveryAuthorizer wiring implementation (commit `917e3c6`)

**Verdict: PASS_WITH_DISCLOSED_GAPS.**

Independent review of the actual, committed implementation (not a
design document) — fresh instance, no recommendation supplied,
commissioned per Council decision `JARVIS-A5-CAMPAIGN-CR-009-DEC-1`'s
explicit requirement of a fresh independent implementation review
before production commitment. The reviewer ran the real test suite
themselves and independently re-verified every commit-message claim
against the real diff and real current files, rather than trusting
them. This is the first review in this design track of real, shipped
code rather than a design proposal.

Reproduced in full below, exactly as returned by the reviewer.

---

# Independent Adversarial Review — RecoveryAuthorizer Wiring Implementation (commit `917e3c6`)

## Verdict: **PASS_WITH_DISCLOSED_GAPS**

The implementation is a faithful, verified-correct realization of the v2+v3 design as authorized by `CR-009-DEC-1`, with both required corrections genuinely applied. Every commit-message claim I checked — test counts, "868 passed, 0 failures," AST-taint results, "no other file modified" — is independently verified true, not merely trusted. However, I found one real, previously-undetected defect inherited unchanged from the design's own pseudocode through three review rounds and a Council decision: `_close_recovery()` can silently drop a pre-empted `record_recovery()` (or `guard.end_attempt()`) secondary failure with **zero trace** — not raised, not logged — in one specific, production-realistic combination. This is not safety-catastrophic (the higher-priority exception still correctly propagates) but it does contradict this exact code's own documented invariant, and no test in either file catches it. That finding, plus two minor observations, is why this is `PASS_WITH_DISCLOSED_GAPS` rather than an unqualified `PASS`.

---

## 1. Test suite — actually run, not trusted

```
python -m pytest -q            → 868 passed, 2 skipped, 5 deselected, 8 warnings, 212s
python -m pytest -q tests/test_mission_runner.py tests/test_route_entrypoint.py -v
                                → 152 passed, 30s
```
Matches the commit message's claim exactly. The 2 skips are pre-existing, unrelated Windows-symlink-privilege skips (`capabilities/tests/test_local_dispatcher.py:158`, `tests/test_h0.py:268`), not new tests silently skipped. The stderr warnings during the run are `PytestUnhandledThreadExceptionWarning` from `tests/test_a5_gate.py`'s pre-existing concurrent-SQLite-lock test — unrelated to this commit, not introduced by it.

`python -m tools.interpreter_trace .` → `CRITICAL: 0, HIGH: 11`. All 11 HIGH findings are in `capabilities/voice.py`, `core/executor.py`, `core/objective_selector.py`, and `tools/interpreter_trace.py` itself — none in `core/mission_runner.py`, `core/route_entrypoint.py`, or `core/persistent_recovery_authorizer.py`. Confirms "no new findings in any file this commit touches."

`git diff 0670594..917e3c6 -- core/campaign_state.py core/recovery_authorization.py core/bootstrap.py infrastructure/guards.py infrastructure/persistent_guards.py` → empty. Confirms genuinely unmodified, only imported from.

## 2. `_close_recovery()` priority ordering — verified correct, hand-traced against all 4 call sites

`core/mission_runner.py:1405-1461`. Diff (`git diff 0670594..917e3c6 -- core/mission_runner.py`) is exactly: one `import sys` (line 116), the rewritten `_close_recovery()`, the new `_log_close_recovery_secondary_failure()`, and one `prior_failure=probe_failure` kwarg added at the single call site that needs it (`:1333-1335`). All four call sites confirmed present and correctly shaped:
- `:1225-1228` — `ledger.claim()` failure handler (`except BaseException: ...; raise`) — active exception, no `prior_failure` needed.
- `:1230-1232` — the pre-existing `ClaimReconciled` call site (no active exception) — unchanged.
- `:1275-1278` — intent/audit-write failure handler — active exception.
- `:1333-1337` — outer dispatch `finally`, the only site with `prior_failure=probe_failure` — correct, since `probe_failure` is captured in its own `except` and no longer visible via `sys.exc_info()`.

I hand-traced `test_claim_failure_outranks_record_recovery_failure` (`tests/test_mission_runner.py:1994-2031`) against the real code: `ledger.claim()` raises `RuntimeError("ledger claim failed")` at `:1219-1224`, caught at `:1225`, `_close_recovery` runs with `already_propagating` = that `RuntimeError` (via `sys.exc_info()`), so `record_recovery()`'s `RecordRecoveryRetryExhausted` is pre-empted and only logged; the original `RuntimeError` re-raises via bare `raise` at `:1228`, propagates through `_gated_step`, and is caught by `run_step()`'s `except Exception as exc:` at `:824` — `state["dispatched"]` is `False` (dispatch never reached), so it converts to `BLOCKED` via `_refuse()` (`:848-856`), with `outcome.error` carrying `"RuntimeError: ledger claim failed"`. The test's assertions (`outcome.status is BLOCKED`, `"ledger claim failed" in outcome.error`, `"RecordRecoveryRetryExhausted" not in outcome.error`) exactly match this real trace — this is a genuine, non-trivial test correctly adapted for `run_step()`'s pre-dispatch-conversion behavior, not a rubber-stamp.

I also traced `test_record_recovery_alone_raising_propagates_as_itself` end-to-end: since nothing else fails, `already_propagating` is `None` at the outer `finally`, so `_close_recovery` itself raises `RecordRecoveryRetryExhausted` out of the `finally` block; `state["dispatched"]` is already `True` by then (`:1300-1302`), so `run_step()`'s handler re-raises rather than converts (`:824-829`) — it genuinely reaches `run()`'s caller, matching design item 8's explicit condition.

## 3. `_log_close_recovery_secondary_failure()` — genuinely incapable of raising

`core/mission_runner.py:1463-1494`. Entire body — including both `print()` calls and their f-string interpolations — sits inside one `try: ... except BaseException: pass`. Verified two ways: by direct reading, and by `test_close_recovery_logging_failure_does_not_mask_primary` (`tests/test_mission_runner.py:2129-2154`), which installs a real `_ExplosiveStream` whose `write()` raises `OSError`, and confirms the primary `SystemHalted` still reaches the caller unmodified. This is a real, non-mocked verification of Finding 1's closure, not an assertion taken on faith.

## 4. `RecoveryAuthorizerUnavailable` — genuinely narrow

`core/route_entrypoint.py:353-389`. The `try/except sqlite3.OperationalError` (`:377-383`) wraps only `_open_campaign_state_with_retry(state_path)`; the `PersistentRecoveryAuthorizer(...)` construction (`:384-389`) is outside the `try` and cannot itself raise `sqlite3.OperationalError` (it does no I/O — confirmed by reading `core/persistent_recovery_authorizer.py:127-130`'s `__init__`, pure field assignment). Verified by `test_unrelated_operational_error_is_not_caught_by_the_new_exit_code_8_handler` (`tests/test_route_entrypoint.py:649-665`), which stubs `run_one_step` to raise a raw, unrelated `sqlite3.OperationalError` and confirms `main()` does **not** catch it (no bare `except sqlite3.OperationalError` clause exists in `main()` — confirmed by reading `:491-546`).

## 5. Exit codes 7/8 — free and correctly wired

`core/route_entrypoint.py:516-546`. Both new `except` clauses present with distinct structured JSON (`blast_radius_uncertain`/`recovery_authorizer_unavailable`), verified via `test_main_returns_exit_7_...`/`test_main_returns_exit_8_...` (`:668-709`), which stub the exception directly (isolating `main()`'s handler contract from needing a real CAS/cold-open failure) and check the real exit code and JSON.

## 6. Lazy-construction gate — correctly placed

`core/route_entrypoint.py:428-435`: after `step`/`total_steps` parsed, **before** `ledger = IdempotencyLedger(...)` (`:447`) and `MissionRunner(...)` construction (`:453-459`). Confirmed by `test_recovery_step_gets_persistent_authorizer_non_recovery_step_does_not` (`:711-724`) — a non-recovery step leaves `rt.recovery` as the base `RecoveryAuthorizer` (`type(rt.recovery) is RecoveryAuthorizer`), never touching `CampaignStateStore`.

## 7. Import-site comment — present

`core/route_entrypoint.py:201-203`:
```python
    # Reused from the sibling RecoveryGuard leg rather than duplicated --
    # see G0-design-route-entrypoint-wiring-v2.md §4 for the rationale.
    _open_campaign_state_with_retry,
```
Matches CR-009-DEC-1's condition. `sqlite3` import (the v3-flagged missing import) is present at `:175`.

## 8. `CR-009-DEC-1`'s two required corrections — both applied

- `ledger.fail()` dropped from the compound-scenario framing: `test_ledger_complete_failure_and_probe_failure_compound_scenario` (`tests/test_mission_runner.py:2156-2190`) monkeypatches only `ledger.complete`, and its docstring explicitly states why `ledger.fail()` is excluded — matches the required correction precisely.
- Retry-exhaustion tests use monkeypatched `sqlite3.connect`, not a real lock: `test_build_recovery_authorizer_raises_narrow_exception_on_cold_open_retry_exhaustion` (`tests/test_route_entrypoint.py:608-635`) monkeypatches `sqlite3.connect` globally to always fail, asserts `attempts["count"] > 1` (genuinely retried) and `excinfo.value.__cause__` is the original `sqlite3.OperationalError` (preserved via `raise ... from exc`).

## 9. `test_blast_radius_state_persists_across_separate_run_one_step_calls` — genuinely proves cross-process persistence, not a false positive

I checked whether this test could pass even with broken persistence. It cannot: `rt1` and `rt2` are two independently-constructed `Runtime()` objects sharing the same `JARVIS_DATA` directory (the `env` fixture's `monkeypatch.setenv` persists across both constructions within the test). `rt2`'s authorization check goes through `build_recovery_authorizer(rt2)` directly — a brand-new `CampaignStateStore`/SQLite connection, with no in-memory link to `rt1`'s authorizer object. I traced `BlastRadius` semantics (`core/recovery_authorization.py:176`: `if len(self._events) >= self.radius.max_total_recoveries_per_window: deny`) — with `JARVIS_BLAST_TOTAL=1`, after `rt1`'s one real recovery is recorded, a fresh read by `rt2` sees `len(_events)=1 >= 1` and correctly denies unattended re-authorization. If persistence were broken (e.g., `record_recovery()` didn't write to disk, or a fresh `_refresh()` didn't reload it), `rt2`'s authorizer would see zero prior events and the test's `assert not authorization.may_act_unattended` would fail. This is a real, falsifiable persistence proof, not a tautology.

## 10. New finding (safety-relevant, narrow/low-probability, not previously disclosed) — a pre-empted secondary failure can be silently dropped with zero trace when nothing was already propagating

`core/mission_runner.py:1452-1461`:
```python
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
When `already_propagating is None` (no `prior_failure`, nothing active per `sys.exc_info()`) **and both** `guard_exc` and `record_exc` are set, `guard_exc` is raised and `record_exc` is discarded — `_log_close_recovery_secondary_failure()` is never called in this branch. I verified this empirically with a standalone reproduction (transcribing the exact logic): `guard_exc` propagates, `record_exc` produces **zero** stderr output.

This is exactly the code path `test_guard_and_record_recovery_both_raise_guard_wins` (`tests/test_mission_runner.py:2034-2065`) exercises — `ClaimReconciled` from `guard.end_attempt()` plus `RecordRecoveryRetryExhausted` from `record_recovery()`, with nothing else propagating — but that test asserts only that `ClaimReconciled` propagates and that `record_recovery()` was *called* (via `rt.recovery.state()`); it never checks `capsys`, so it does not catch that the secondary failure goes completely unlogged.

This contradicts two explicit documented invariants: `_close_recovery()`'s own docstring ("A pre-empted secondary failure is not silently dropped either — see `_log_close_recovery_secondary_failure()`", `:1432-1433`) and `RecordRecoveryRetryExhausted`'s own docstring ("Raised, never silently swallowed... this must surface, not vanish", `core/persistent_recovery_authorizer.py:100-105`). It genuinely does vanish in this one combination. The scenario is not contrived: `ClaimReconciled` (an already-shipped, expected reconciliation-sweep outcome) co-occurring with CAS-retry exhaustion under concurrent load (Gap E's own disclosed, Council-accepted residual, measured at up to ~3.9% under stress) is a plausible real-deployment combination, not a corner case.

This defect is **not introduced by this implementation** — it is inherited unchanged from v2 §2's and v3's own transcribed pseudocode, which has exactly this same gap. It slipped past the v2 `G1` review, the v3 `G1` review, and `CR-009-DEC-1`'s conditions, none of which examined the `already_propagating is None` + both-fail case. It does not undermine the leg's headline guarantee (a higher-priority exception is never silently *replaced* — that mechanism is sound and well-tested), but it is a real, verifiable regression against this code's own stated observability contract, and should be fixed (wrap the `raise guard_exc` branch to also log `record_exc`, symmetrically) or explicitly disclosed as a residual before production commitment.

## 11. Minor observations (not blocking)

- `build_recovery_authorizer()`'s `CampaignStateStore` (and its SQLite connection) is never explicitly closed in `run_one_step()` — relies on process exit. This exactly mirrors the sibling `PersistentRecoveryGuard`/`build_guard_provider()` leg's already-accepted pattern (also never closed), so it is not a regression, just worth noting it wasn't newly hardened either.
- Unrelated to this commit's scope: `PersistentRecoveryGuard`'s own cold-open retry exhaustion (inside `_guard_for()` at GATE 5, pre-dating this commit) still raises a raw `sqlite3.OperationalError`, which `run_step()`'s pre-existing fail-closed handler (`:824-856`) silently converts to a `BLOCKED` `StepOutcome` rather than propagating to `main()` at all — meaning the guard leg never needed (and doesn't have) an exit-code-8-style handler the way this leg does. Purely informational; not touched by, and not a defect in, this commit.

## Overall assessment

Every claim in the commit message checks out under independent verification: test counts, pass/fail results, AST-taint results, unmodified-file scope, and both `CR-009-DEC-1` corrections. The core priority-ordering mechanism is sound, well-tested, and correctly wired end-to-end, including a genuinely non-trivial cross-process persistence proof. The one new finding — silent loss of a pre-empted secondary failure's log trace in the no-active-exception, both-fail case — is real, reproducible, and undisclosed by three prior review rounds, but it is narrow, does not cause any exception misclassification or unsafe action, and is cheap to fix. Recommend: fix or explicitly disclose finding #10 before production commitment; otherwise this implementation is sound.

---

## Disposition

Finding #10 was fixed directly, same day, in commit `093c8c9` — the
`guard_exc` branch now symmetrically logs a pre-empted `record_exc`
before raising, matching the `already_propagating` branch's existing
behavior. `test_guard_and_record_recovery_both_raise_guard_wins` was
extended to assert the log line now appears (`capsys` check added).
Full suite re-verified green: 868 passed, 2 skipped, 0 failures,
unchanged from `917e3c6`. Per `CR-009-DEC-1`'s explicit condition
("Any safety-relevant masking path... returns to Council before
production commitment"), this finding and its fix are being routed to
Council (`JARVIS-A5-CAMPAIGN-CR-010`) for disposition and a production-
commitment decision, rather than self-authorized.
