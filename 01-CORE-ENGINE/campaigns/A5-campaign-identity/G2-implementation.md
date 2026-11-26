# G2 — Implementation

Status: **COMPLETE, pending G3 independent review**

Implements the primitive and recovery protocol specified in
`G0-design.md` and adversarially reviewed in `G1-review.md` /
`G1-review-v2.md`. No design decision was silently changed during
implementation; where implementation forced a concrete choice not
already pinned by the design (see below), it is called out explicitly.

## Independence disclosure (read this before trusting anything below)

Per `DECISIONS.md` D6: this implementation was written by the same
process (Claude) that authored the design and its adversarial review.
**This artifact's own claims of correctness are not independently
verified.** Independent verification is G3's job, performed by a
separate model (Fable) with no access to this reasoning, per D6's
argued justification. Nothing in this document should be read as a
self-certification of safety.

## Exact Implementation Scope

**New files only. No existing file was modified.**

| File | Purpose |
|---|---|
| `core/campaign_state.py` | The generic atomic-mutable-state primitive: `CampaignStateStore.create()/transition()/read()`, `ResourceRecord`, `UnrecoverableCampaignState`. Implements G0-design.md §5-§6 exactly: `resource_state` table, `forbid_resource_state_delete` trigger, generation-CAS with unconditional `state != 'terminal'` guard combined with a required-predecessor guard in one atomic statement. |
| `core/campaign_registration.py` | The INTENT→DecisionLedger→CONFIRMED recovery protocol (G0-design.md §8): `register()`, `recover()`, `is_authorized()`, `abandon_stuck_registration()`. Calls only `DecisionLedger`'s existing public `propose()`/`commit()`/`lookup()`/`lookup_by_key()` — no modification, no new coupling. |
| `tests/_campaign_registration_worker.py` | Killable subprocess worker for real process-crash injection, mirroring `tests/_a1_cycle_worker.py`'s exact methodology (a subclassed `DecisionLedger` calling `os._exit(137)` immediately after a specific durable write, after printing a sync line). Supports both `register`-side and `recover`-side crash points. |
| `tests/test_campaign_state.py` | 9 tests for the generic primitive. |
| `tests/test_campaign_registration.py` | 14 tests for the recovery protocol, including 5 real subprocess hard-kill crash tests. |

## Implementation Decisions Not Fully Pinned by G0 (disclosed, not silent)

1. **`register()`'s return value on losing a race**: G0-design.md
   specifies the protocol's safety properties but not what the
   "original" caller should be told if a concurrent recovery/other
   registration attempt wins first. Implemented as `"registered_by
   _other"` (distinct from `"registered"`) — the campaign IS correctly
   registered either way; only the identity of the winning writer
   differs. This is a caller-ergonomics choice, not a safety property.
2. **`abandon_stuck_registration()`**: G0-design.md §9.5 specifies that
   `registering → terminal` must be an explicit, operator-only FSM edge
   for abandoning a permanently-stuck registration, but does not name
   an exact function signature. Implemented as a narrow, single-purpose
   function that only succeeds against a row currently in `registering`
   — it cannot be used to terminate an already-`registered` campaign
   (that would be a different, not-yet-specified lifecycle operation
   outside this campaign's scope per G0-design.md §1).

## Tests Executed — Raw Results

```
$ python -m pytest tests/test_campaign_state.py tests/test_campaign_registration.py -v
============================= test session starts =============================
collected 23 items

tests/test_campaign_state.py::test_create_is_idempotent PASSED
tests/test_campaign_state.py::test_same_generation_concurrent_race_exactly_one_winner PASSED
tests/test_campaign_state.py::test_stale_generation_replay_rejected PASSED
tests/test_campaign_state.py::test_terminal_is_unconditionally_a_dead_end PASSED
tests/test_campaign_state.py::test_illegal_predecessor_jump_rejected PASSED
tests/test_campaign_state.py::test_delete_is_rejected_at_the_database_level PASSED
tests/test_campaign_state.py::test_aba_hazard_closed_end_to_end PASSED
tests/test_campaign_state.py::test_malformed_payload_fails_closed PASSED
tests/test_campaign_state.py::test_read_is_a_plain_snapshot_not_a_lock PASSED
tests/test_campaign_registration.py::test_normal_registration_end_to_end PASSED
tests/test_campaign_registration.py::test_real_process_crash_during_register_then_recover[crash_after_intent] PASSED
tests/test_campaign_registration.py::test_real_process_crash_during_register_then_recover[crash_after_propose] PASSED
tests/test_campaign_registration.py::test_real_process_crash_during_register_then_recover[crash_after_commit] PASSED
tests/test_campaign_registration.py::test_real_process_crash_during_recovery_itself[crash_after_recover_propose] PASSED
tests/test_campaign_registration.py::test_real_process_crash_during_recovery_itself[crash_after_recover_commit] PASSED
tests/test_campaign_registration.py::test_consumer_never_sees_premature_authorization PASSED
tests/test_campaign_registration.py::test_malformed_intent_never_authorizes PASSED
tests/test_campaign_registration.py::test_recovery_replays_exact_intent_payload_not_a_recomputed_one PASSED
tests/test_campaign_registration.py::test_recomputed_payload_would_create_duplicate_registration PASSED
tests/test_campaign_registration.py::test_concurrent_recovery_converges_to_one_registration PASSED
tests/test_campaign_registration.py::test_original_vs_recovery_simultaneous_confirm_race PASSED
tests/test_campaign_registration.py::test_full_unpaused_race_original_vs_three_recovery_workers PASSED
tests/test_campaign_registration.py::test_permanently_registering_never_authorizes_and_can_be_abandoned PASSED

23 passed in 4.21s
```

**Repeated 3 times for stability** (concurrency tests can be flaky):
`23 passed` all three runs (`4.24s`, `3.97s`, `3.73s`), zero
variance in outcome.

## Coverage Against the Required Test List

| Required property | Test(s) | Evidence type |
|---|---|---|
| Normal lifecycle | `test_normal_registration_end_to_end` | Real |
| Legal/illegal FSM transitions | `test_illegal_predecessor_jump_rejected`, `test_terminal_is_unconditionally_a_dead_end` | Real |
| Generation CAS | `test_same_generation_concurrent_race_exactly_one_winner`, `test_stale_generation_replay_rejected` | Real, 8-thread concurrency |
| ABA prevention | `test_aba_hazard_closed_end_to_end` | Real |
| Delete/reuse prevention | `test_delete_is_rejected_at_the_database_level` | Real |
| INTENT persistence | Implicit in every crash test — recovery reads INTENT back from a fresh `CampaignStateStore` connection | Real |
| Exact payload replay | `test_recovery_replays_exact_intent_payload_not_a_recomputed_one`, `test_recomputed_payload_would_create_duplicate_registration` (demonstrates the hazard of NOT doing this) | Real |
| Malformed payload | `test_malformed_payload_fails_closed`, `test_malformed_intent_never_authorizes` | Real |
| Crash recovery | `test_real_process_crash_during_register_then_recover` ×3 | **Real subprocess, hard-killed (`os._exit(137)`), returncode verified** |
| Process termination at crash boundaries | Same ×3, plus `test_real_process_crash_during_recovery_itself` ×2 | **Real subprocess** |
| Repeated recovery | Assertion embedded in `test_real_process_crash_during_register_then_recover` (calls `recover()` twice, asserts idempotence) | Real |
| Concurrent recovery | `test_concurrent_recovery_converges_to_one_registration` (3 threads) | Real |
| Original-vs-recovery race | `test_original_vs_recovery_simultaneous_confirm_race`, `test_full_unpaused_race_original_vs_three_recovery_workers` | Real |
| Outside-consumer behavior | `test_consumer_never_sees_premature_authorization` | Real, includes both INTENT+ABSENT and COMMITTED-not-yet-CONFIRMED states |
| DecisionLedger integration | Every test using `_decision_ledger_truth()` reads the real, unmodified `DecisionLedger.reconstruct()`/state directly | Real |
| No premature authorization | `test_consumer_never_sees_premature_authorization`, `test_malformed_intent_never_authorizes` | Real |
| No duplicate logical registration | Every crash/race/concurrent test asserts `total_rows == 1`; `test_recomputed_payload_would_create_duplicate_registration` proves the negative case is real and detectable | Real |

## Failures Encountered During Implementation

None in the final committed test run. One issue was caught and fixed
**before** committing (test-harness-only, disclosed per this
campaign's own classification requirement): the worker script's
initial `crash_after_propose` mode attempted to call `ledger.propose()`
a second time unconditionally inside the crash-injection subclass even
when the row was found already-proposed by a concurrent actor,
producing an unreachable-code path; corrected to check `existing is
None` first. Caught by manually invoking the worker standalone before
writing the full test suite around it (see terminal transcript: direct
worker invocations for `crash_after_commit` and `recover` actions,
both producing correct single-row, committed, confirmed final state,
before any pytest test was written against them).

## Remaining Limitations (disclosed, not hidden)

1. **No bootstrap wiring.** `core/bootstrap.py`'s `Runtime` does not
   construct a `CampaignStateStore` — matching G0-design.md §14.3's
   explicit deferral. Nothing in production code calls
   `core/campaign_registration.py` yet; this implementation is a
   standalone, tested library, not yet wired into any entry point.
   This is intentional and matches the campaign's non-goals (§2): no
   A5 contract-level lifecycle vocabulary, no RecoveryGuard wiring.
2. **Canonicalization of `resource_key`/authorization-request identity
   remains unspecified**, per G0-design.md §14.1 — unchanged, out of
   this campaign's scope.
3. **No authenticated-identity check anywhere in `transition()`** —
   per G0-design.md §10 and D4: anyone able to `read()` a resource's
   current generation can also win a `transition()` call. This is a
   disclosed, unclosed gap, not a regression introduced here.
4. **The multi-worker/race tests use real threads with real, separate
   SQLite connections against a shared file — not separate OS
   processes** (except for the crash-injection tests, which do use
   real separate processes). This is the same methodology
   `tests/test_a1_objective_selection.py` already uses for equivalent
   claims about `DecisionLedger`, and rests on SQLite's WAL-mode
   guarantee operating below the process boundary — not re-derived
   from first principles here, inherited by using the identical
   connection configuration.

## Commit

`6d9a23d` — 8 files changed (5 new source/test files, `G2-implementation.md`
itself, and updates to `DECISIONS.md`/`CAMPAIGN-STATUS.md`), 1315
insertions. `core/decision_ledger.py`, `A5_CONTRACT.md`,
`core/objective_selector.py` unchanged (verified via `git diff --stat`
before commit).
