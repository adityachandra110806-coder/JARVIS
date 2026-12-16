# Certification Contract C9-SCHEDULING-1.0

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Capability:** #9 — Scheduling (Tier-1 product list)
**Contract ID:** `C9-SCHEDULING-1.0`
**Status:** DRAFT CONTRACT — not yet evaluated, not yet certified.
**Author/session:** Claude, 2026-08-22 (Wave 2, second contract).

---

## 0. What this contract is actually certifying

**`capabilities.scheduling.{create_one_shot_task, task_exists, delete_task}`**
— a thin wrapper around the real Windows Task Scheduler (`schtasks.exe`),
via `subprocess.run(..., shell=False)`. Real create/query/delete
round-trips against the actual OS scheduler; the scheduled trigger has
never actually fired in any session (root-caused environment blocker, not
assumed — see §2 dimension 2).

Like `C6-RESEARCH-1.0`, **this module is never wired into `LocalDispatcher`
or `MissionRunner`** (confirmed: no reference to `scheduling`/`schtasks`
outside `capabilities/scheduling.py`, `capabilities/scheduling_demo.py`, and
their own tests). Everything in dimension 9/10 below inherits that same
structural gap.

**Precise contract name:** *real OS-scheduler create/query/delete
round-trips for a one-shot task, with no evidence the trigger itself has
ever fired, and no evidence of any safety-gate involvement at any point in
the task's lifecycle.*

## 1. Interface, as implemented

```
create_one_shot_task(task_name, command, start_time_hhmm)  -> None
task_exists(task_name)                                     -> bool
delete_task(task_name)                                      -> None   # no-op if already gone
```

`start_time_hhmm` validated as a real future 24h time **before** calling
`schtasks` (closes a real `schtasks`-native silent-wrong-success: rejecting
a past time only at the OS layer still lets the task get created, per
F-05, `FABLE_ADVERSARIAL_REPORT_2026-08-21.md`). `command` is passed to
`schtasks /tr` inline and unchanged. Only the demo (`scheduling_demo.py`)
writes its trigger action to a real script file, which avoids a real `/tr`
re-quoting corruption bug found the same session; a `command` containing
nested quotes is therefore not protected (F-130, documentation corrected).
`delete_task`
distinguishes "task never existed" (real, matched `schtasks` diagnostic
string → silent no-op, intentional) from any other real failure (raises).

## 2. Dimension-by-dimension evaluation

| # | Dimension | Requirement | Evidence | Level | Citation | Gap |
|---|---|---|---|---|---|---|
| 1 | Contract | Precise, bounded scope | This document | — | this file | First written this session |
| 2 | Real execution | Real `schtasks.exe` create/query/delete | 11 tests against the live Windows Task Scheduler, all real subprocess calls, `/query /v /fo list` used to independently confirm stored config in the original diagnostic session | E3 for create/query/delete. **E0 for firing** — the trigger has never actually fired in any session; root-caused to `Logon Mode: Interactive only` needing a real interactive logon this automation environment lacks (`scheduling.py:9-29`), not merely unobserved | `test_scheduling.py` (11 tests); module docstring | Firing is the capability's actual product contract ("schedule something to happen later"); create/query/delete alone is infrastructure toward that, not the contract itself |
| 3 | Negative testing | Refuses malformed/unsafe input | `test_create_with_malformed_time_raises_schedulingerror`, `test_create_with_empty_time_raises_schedulingerror`, `test_create_with_past_time_raises_schedulingerror_before_calling_schtasks` (F-05 fix), `test_delete_task_genuine_failure_raises_schedulingerror` (real `schtasks` failure vs. already-gone distinction, Council finding) | E3 | `test_scheduling.py:80,88,112,132` | Solid for the wrapper's own input validation. **No validation at all on `command`'s content** — see F-C9-1 below |
| 4 | Adversarial testing | Independent reviewer attempted to break it | Fable found and confirmed the F-05 past-time silent-accept bug; Council found the `delete_task` silent-failure-swallowing bug (return code never checked at all) | E4 | `FABLE_ADVERSARIAL_REPORT_2026-08-21.md`; `CAMPAIGN_REPORT_SESSION_2026-08-22.md` item 12 | Both fixed, both re-verified |
| 5 | Failure handling | Defined behavior for failure | Real `schtasks` nonzero exit → `SchedulingError` with the actual diagnostic string included (`test_schedulingerror_message_includes_schtasks_diagnostic`) | E3 | `scheduling.py:90-93,118-124` | Uniform, consistent with the other capabilities' error-wrapping pattern |
| 6 | Recovery | Resume/retry/reconcile/compensate/abort | None exist for a task stuck in an unknown creation state (e.g., process crashes between `subprocess.run` returning and the caller recording success) — no idempotency ledger wraps this module (it is never dispatched through `MissionRunner`, §0) | E0 | — | Same root cause as dimension 9/10 — no gate sequence means no recovery infrastructure either |
| 7 | Replay/duplicate semantics | Explicit semantic per operation | **`create_one_shot_task` on an existing `task_name` silently overwrites it** — real, tested, deliberate (`/f` force flag): `test_recreate_same_task_name_overwrites_via_force_flag`. `delete_task` on an already-deleted task is an intentional no-op (dimension 3). Both are real, demonstrated, *documented as intentional* — the strongest replay-semantics evidence of any Wave 2 contract so far | E3 | `test_scheduling.py:158` | — |
| 8 | State | Owner of persisted state | The OS Task Scheduler itself owns all state; this module has no local persistence of its own | E3 | — | Clear, matches doctrine's ownership requirement |
| 9 | Authorization | Step-level tier / approval binding | **WRAPPER CALLS WIRED (F-C9-1 part 2, 2026-08-23): `schedule_task`/`unschedule_task`/`check_task_exists` are real `MissionRunner` steps** (`capabilities/local_dispatcher.py`). **F-C9-6 RESOLVED 2026-08-24: `schedule_task` -> `risk_tier: 3`, `unschedule_task`/`check_task_exists` -> `risk_tier: 1`** (see §4 below for the full history and `local_dispatcher.py`'s `DECISION_RECORD`). **The fire event itself remains permanently unauthorizable regardless of the wrapper's Tier — see dimension 10.** | E3 for wiring/dispatch evidence; E2 for the Tier declaration (self-declared, matches a direct operator decision) | `local_dispatcher.py` schedule/unschedule/check block; `DECISION_RECORD`; `demo_harness.py`'s scheduling demos; `test_schedule_task_step_produces_real_authorization_and_audit_rows` | Wrapper-call WIRING and Tier are both closed; fire-event authorization is not a gap this wiring can close (dimension 10) |
| 10 | Audit | Complete, tamper-evident record | **WRAPPER CALLS RESOLVED (F-C9-1 part 2): real INTENT/AUTHORIZATION/OUTCOME rows confirmed** for `schedule_task` (real `schtasks /create`) and `unschedule_task`, via direct `audit_log` query. **The fire-event gap remains OPEN, unfixed, and — per this contract's own §13 architectural-escalation authority — is being explicitly classified as an ARCHITECTURAL BLOCKER, not attempted:** closing it would require a genuinely new component (a monitor process bridging OS Task Scheduler events back into `AuditLog`/`KillSwitch`), which is a materially larger undertaking than a wiring fix and was correctly not attempted as a "quick fix" that would have been dishonest scaffolding | E3 wrapper / **E0 fire-event, permanently, by construction** | `local_dispatcher.py`; `scheduling.py:36-49` (unchanged) | Two distinct gaps, now at two distinct evidence levels — do not conflate "wrapper wired" with "audit gap closed," which it only half-does, exactly as this contract warned before the fix |
| 11 | Observability | Can actual behavior be established after the fact | `task_exists()` and the original diagnostic session's `/query /v /fo list` give real after-the-fact state; nothing observes the fire event itself (dimension 10) | E2 for create/query/delete, E0 for firing | `scheduling.py:96-101` | — |
| 12 | Resource/boundary | Limits on scope/scale | No limit on how many tasks can be created, no limit on `command` length/content | E0 | — | Not previously documented; see F-C9-1 |
| 13 | Independent verification | External check beyond self-report | The original diagnostic session's `/query /v /fo list` output was read directly as independent confirmation of stored task config, not inferred from this module's own success return | E3 | module docstring §1 | Real for create/query; no independent verification exists for delete beyond the wrapper's own return-code check |
| 14 | Mutation testing | Removing a protection breaks the tests meant to catch it | **Formally performed this session, both real OS-level protections, including a genuine finding and its fix (F-C9-3, CLOSED).** (1) The past-time check mutated to a no-op: `test_create_with_past_time_raises_schedulingerror_before_calling_schtasks` failed as expected — **and a standalone, self-cleaning probe script independently confirmed the real Windows Task Scheduler genuinely accepts a past-time task when unvalidated**, with real cleanup verified. **First run of the pytest test itself against the mutation left a real orphaned task on the OS scheduler** (found via `schtasks /query`, manually deleted, confirmed absent) — the test's own cleanup assertion was unreachable once `pytest.raises` failed first. **Fixed**: wrapped in `try/finally` so `delete_task(name)` always runs. **Re-verified against the same mutation: test still correctly fails, and this time `schtasks /query` confirms zero orphaned tasks** — the fix closes a real gap, not just a cosmetic one. (2) `delete_task`'s return-code check mutated to a no-op (fully mocked test, no real OS calls): `test_delete_task_genuine_failure_raises_schedulingerror` failed as expected. (3) The malformed-time exception catch narrowed from `(ValueError, AttributeError)` to `TypeError` (fully hermetic, no real OS calls): both `test_create_with_malformed_time_raises_schedulingerror` and `test_create_with_empty_time_raises_schedulingerror` correctly failed with the raw `ValueError` leaking, exactly as expected. All mutations reverted; full `test_scheduling.py` re-run clean (11 passed) after each | E4 | `test_scheduling.py:112,132` | Closed. |
| 15 | Evidence provenance | — | §3 below | E2 | this file | — |
| 16 | Certification freshness | — | `capabilities/scheduling.py` untracked, unmodified this session | E2 | `git status` | — |

## 3. Evidence provenance

- **Contract ID/version:** `C9-SCHEDULING-1.0` (first version)
- **Code revision:** `HEAD=cb6261d` + uncommitted working tree (module
  unmodified this session)
- **Environment:** Windows dev host, this session; real Windows Task
  Scheduler, ordinary interactive session (not the hardened Linux host —
  `schtasks.exe` is Windows-only, this capability has no Linux equivalent
  attempted)
- **Test suite:** 11 tests in `capabilities/tests/test_scheduling.py`, all
  passing as of this session's 497-passed hermetic run
- **Timestamp:** 2026-08-22

## 4. Findings

- **F-C9-5 — FIXED this session, found by direct reproduction (a real,
  targeted probe, not mutation testing).** None of `create_one_shot_task`'s
  `task_name`/`command`, `delete_task`'s `task_name`, or `task_exists`'s
  `task_name` validated their argument's type — a non-str value (e.g.
  `None`) let a raw `TypeError` leak from `subprocess.run`'s own argv
  validation ("expected str, bytes or os.PathLike object, not NoneType"),
  instead of the module's own `SchedulingError` contract. Confirmed by
  direct reproduction against all four call sites before fixing. Fixed:
  added `_require_str()`, applied at the top of all three public
  functions; added 4 negative tests; mutation-tested (disabled the check,
  confirmed all 4 tests correctly fail with the raw `TypeError`, reverted,
  confirmed restoration). Full hermetic suite: 518 passed (+4), same 1
  known pre-existing failure, zero regressions. Real-OS-state check:
  `schtasks /query` confirmed zero orphans (these failure paths never
  reach a real `schtasks` call at all, by design).
- **F-C9-4 — FIXED this session, found incidentally (not via mutation
  testing) by a real, reproduced test-suite flake.** Re-running the full
  hermetic suite late in this session (wall-clock ~22:39) caused 4 real
  `test_scheduling.py` failures — not a code regression: the test helper
  `_future_hhmm(minutes_ahead)` computed `now + timedelta(minutes=...)`
  and formatted only the `HH:MM` portion, discarding the date. When the
  addition crossed midnight (e.g., 22:39 + 180min = 01:39 *tomorrow*), the
  resulting string, reinterpreted as "today at 01:39" by
  `create_one_shot_task`, is genuinely in the past — and the module
  correctly, fail-closedly rejected it (this is `create_one_shot_task`
  behaving exactly as designed; the defect was entirely in the test
  helper). Fixed: `_future_hhmm()` now clamps to `23:59` today whenever the
  naive addition would cross into tomorrow, guaranteeing a genuinely
  future same-day time regardless of what wall-clock time the suite runs
  at. Re-verified: all 11 `test_scheduling.py` tests pass at the same late
  wall-clock time that previously produced 4 failures. Real-OS-state
  check: `schtasks /query` confirmed zero orphaned tasks after the failing
  run (the one test whose first of two real `create_one_shot_task` calls
  had already succeeded before its second call raised was still cleaned up
  correctly by its pre-existing `try/finally`).
- **F-C9-3 — FIXED this session, found by real mutation testing.** The
  past-time regression test was not exception-safe against its own
  failure scenario: if the check it verifies ever actually broke, the real
  `schtasks` call would succeed, `pytest.raises` would fail first, and the
  test's own cleanup assertion would never execute — leaving a genuine
  orphaned task on the real OS Task Scheduler. Confirmed by direct
  reproduction (not hypothetical): running the original test against the
  mutated check left exactly that orphan, found and manually deleted.
  Fixed with a `try/finally`; re-verified against the same mutation that
  cleanup now succeeds even when the assertion fails.
- **F-C9-1 (RESOLVED, 2026-08-23, TRUTH-FIRST CERTIFICATION CAMPAIGN, in
  two parts):**
  1. **Content validation:** `create_one_shot_task`'s `command`/`task_name`
     had zero content validation (any length, including empty). Fixed:
     `_require_bounded_nonempty_str()` bounds both (command ≤ 8000 chars,
     task_name ≤ 260 chars, both non-empty), tested by four new negative
     tests in `test_scheduling.py`. This does not and cannot validate that
     `command` is SAFE — only that it is bounded and non-empty, matching
     every other action's resource/boundary discipline this campaign
     applied (research.py's URL cap, local_dispatcher.py's max_file_bytes).
  2. **Gate-sequence wiring:** the wrapper calls (create/query/delete) are
     now real `MissionRunner` steps (`schedule_task`/`unschedule_task`/
     `check_task_exists`), closing the wrapper-call half of dimensions 9/10
     for AUDIT. Declared `risk_tier: 1` as a placeholder to exercise the
     wiring — see F-C9-6, below, for why that specific number is NOT
     asserted as settled.
- **F-C9-6 (RESOLVED, 2026-08-24, direct operator decision authority —
  originally opened HUMAN_DECISION_REQUIRED, 2026-08-23, TRUTH-FIRST /
  ANTI-GREEN INTEGRITY ADDENDUM):** what `risk_tier` should
  `schedule_task`/`unschedule_task`/`check_task_exists` carry? A same-day
  first attempt (2026-08-23) reasoned Tier 3 "by the same reasoning that
  resolved F-C2-3" — that reasoning was then independently reverted (see
  `C2-CODEEXEC-1.0.md` §5) after failing an affirmative-derivability
  review, and this finding's borrowed conclusion was reverted with it,
  `risk_tier` left at `1` pending an actual operator decision.

  **Resolved 2026-08-24**, by the same real, direct, in-session operator
  decision authority that resolved F-C2-3 (see `C2-CODEEXEC-1.0.md` §5
  "RESOLVED AGAIN" and `capabilities/local_dispatcher.py`'s
  `DECISION_RECORD`, recorded per this codebase's own established pattern
  from `core/recovery_authorization.py`) — not re-derived from `CLAUDE.md`
  by analogy a third time, which is what the 2026-08-23 attempt did wrong.
  **`schedule_task` -> `risk_tier: 3`** (creates a real, persistent
  OS-level task that executes unattended at a future time — the same
  "unattended future execution" risk class `run_python`/`delete_file` are
  gated for). **`unschedule_task` -> `risk_tier: 1`**, **`check_task_exists`
  -> `risk_tier: 1`** (removing a task this same session created, and
  read-only lookup, do not carry that risk). Positive evidence both ways:
  `demo_scheduling_dispatches_and_cleans_up` now dispatches
  `schedule_task` through `_demo_approver` (approved Tier 3 works);
  `demo_schedule_task_unattended_is_correctly_refused_at_tier_3` is new,
  isolated evidence an unattended attempt is genuinely refused AND that no
  real OS task gets created (confirmed via `check_task_exists`).
- **F-C9-2 (external dependency, carried forward, not new):** trigger
  firing remains unverified — root-caused to `Logon Mode: Interactive only`
  needing a real interactive Windows logon session. Per
  `SESSION_HANDOFF_2026-08-22.md` §2 item 9, not re-attempted with
  `/ru`/`/rp` — that would be a materially different, password-bearing
  security posture, not a re-probe of the same boundary.

## 5. Proposed classification (PROPOSAL ONLY)

- **Create/query/delete wrapper:** evidence now supports approximately
  **E3–E4** for wiring/execution/audit (real OS calls, real independent
  `/query /v` confirmation, adversarially reviewed twice, content-bounded
  [F-C9-1 part 1], gate-sequence-wired [F-C9-1 part 2]) and now **E2–E3**
  for the Tier declaration attached to that wiring (F-C9-6 RESOLVED
  2026-08-24 — see §4). Not a claim of GREEN on this document's own —
  evaluation determination is not made here (doctrine §1) — but the
  specific F-C9-6 blocker this section previously named is closed.
- **"Scheduling" as a safely authorizable capability (the actual product
  contract — something happens later, safely):** **still essentially no
  evidence, and this is now the honest, final answer, not a temporary
  gap.** The trigger firing has never been observed (F-C9-2, external
  environment, root-caused, unchanged), and — independent of that —
  dimension 10 shows firing is structurally outside every safety gate BY
  CONSTRUCTION, permanently, regardless of how much wrapper-level evidence
  accumulates. Per doctrine §13 (architectural escalation), this is
  explicitly classified an ARCHITECTURAL BLOCKER for the product contract
  as named, not a "not yet" — closing it would require a new monitor
  component bridging OS scheduler events back into `AuditLog`/`KillSwitch`,
  which is out of scope and was correctly not attempted as a workaround.
- **Recommended terminal disposition today:** **BLOCKED** for the product
  contract (firing safely, under gates — external environment dependency
  AND a permanent architectural limit, two independent reasons, either one
  sufficient alone). The wrapper sub-claim is a genuinely separate,
  much-stronger-evidenced claim now — candidate for its own GREEN,
  evaluated separately from the product contract it partially serves.
- **Integration/autonomy status:** wrapper calls now integrate the same
  way C2/C3/C5/C6 do (real dispatch, real gate sequence). The fire-event
  gap is not an integration gap that wiring can close — it is a fact about
  what OS Task Scheduler is, not a fact about this codebase.

## 6. Next steps (not authorized by this document)

1. Write `C4-MESSAGING-1.0.md` to complete Wave 2.
2. F-C9-1 and F-C6-1 both point at the same underlying architectural gap
   ("no capability has a production consumer, so no capability has ever
   been evidenced running under H0's gates") — worth the operator seeing
   them together rather than as unrelated per-capability footnotes; noted
   in `CAMPAIGN_STATE_2026-08-22.md`.
