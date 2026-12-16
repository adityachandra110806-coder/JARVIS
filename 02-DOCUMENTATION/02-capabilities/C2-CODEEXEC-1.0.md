# Certification Contract C2-CODEEXEC-1.0

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Capability:** #2 — Code writing / execution / debugging (Tier-1 product list)
**Contract ID:** `C2-CODEEXEC-1.0`
**Status of this document:** DRAFT CONTRACT — not yet evaluated, not yet
certified. Written to be scored against, not a certification claim itself.
**Author/session:** Claude, 2026-08-22, capability-certification-campaign
session (doctrine per operator's "JARVIS — CAPABILITY CERTIFICATION
CAMPAIGN" directive, this date).
**Scope of this document:** contract text only. No evidence collection, no
code changes, and no disposition decision were performed as part of writing
this file — those are separate, later steps per the campaign state machine.

This is the first formally written capability contract in this repository.
No certification/evidence ledger of any kind previously existed
(`*ledger*`/`*contract*`/`*certif*` glob over the repo returns nothing as of
this session). This contract does not itself constitute certification
infrastructure — it is one scored document.

---

## 0. What this contract is actually certifying

**This contract covers exactly one mechanism: `LocalDispatcher.__call__`'s
`run_python` action**, at `capabilities/local_dispatcher.py:415-446`, as
invoked through the real, unmodified `core.mission_runner.MissionRunner`
gate sequence.

It does **not** cover:
- The Codex/WSL dispatch path (`core/codex_cli_dispatcher.py`) — separate
  mechanism, separately and already classified BLOCKED-ENVIRONMENT
  (structural, root-caused; not reopened by this contract).
- Any notion of JARVIS *writing* code autonomously. Every `code` argument
  observed anywhere in this repository is hand-authored by a human or a
  test/demo author (`capabilities/demo_harness.py`). No planner exists
  anywhere in the repo (`CLAUDE.md`'s own stated gap), so "code writing" as
  a generative capability has **zero implementation** and is out of this
  contract's scope entirely — it is not attempted, not partially done, not
  evaluated below.
- "Debugging" as an autonomous diagnostic capability. What exists is a human
  (or demo script) capturing a real traceback and manually authoring a fix —
  demonstrated once in `demo_harness.demo_code_exec_with_real_bug_then_fix`.
  There is no automated fault-localization or fix-generation anywhere in the
  repo.

**Precise contract name, to avoid the doctrine's forbidden capability-name
inflation:** *bounded execution of trusted, hand-authored Python source as a
real child OS process, through the real MissionRunner safety-gate sequence.*
Not "code writing." Not "debugging." Not "autonomous."

## 1. Trusted vs. untrusted execution (doctrine §6 boundary)

Per the doctrine's mandatory separation:

- **(A) Trusted developer-authored execution** — this is the *only* thing
  `run_python` has ever been exercised against. Every call site in the
  repository (`capabilities/demo_harness.py:128,143,171`,
  `capabilities/tests/test_local_dispatcher.py`) supplies `code` as a
  literal Python string authored by the test/demo author at write time.
- **(B) Generated/untrusted autonomous-code execution** — **zero
  implementation, zero call sites, zero evidence.** No planner exists to
  generate code for this action to run. This contract makes **no claim**
  about (B) and explicitly reasserts the standing repository boundary
  (`capabilities/local_dispatcher.py:65-85`, DEFERRED by operator addendum
  2026-08-22): *"Arbitrary/generated Python must not be exposed through
  autonomous MissionRunner/Dispatcher execution until an appropriate Python
  sandbox has been separately implemented, tested, adversarially reviewed,
  and accepted."* This contract cannot certify (B) because (B) does not
  exist to certify.

**This contract's certifiable claim is bounded to (A) only.**

## 2. Interface, as implemented (not as aspired)

```
action: "run_python"
args:   {"code": str}        # non-empty, else LocalDispatchError
return: {"stdout": str, "returncode": int}   # stdout excerpted to 4096 chars
raises: LocalDispatchError                    # on non-empty-str violation,
                                               # or subprocess exit != 0
                                               # (stderr excerpted, included)
```

Real execution mechanics (`local_dispatcher.py:415-446`):
- `code` is written to a real temp `.py` file inside the dispatcher's fixed
  `workdir` (never a path from the step).
- Executed via `subprocess.run([sys.executable, script_path], cwd=workdir,
  capture_output=True, text=True, timeout=self.timeout_seconds,
  shell=False, check=False)` — a real, separate OS process, not `exec()`
  in-process.
- Temp script is removed in a `finally` block (best-effort; swallows
  `OSError` on cleanup failure — cleanup failure is not surfaced to the
  caller).
- `timeout_seconds` is required positive at `LocalDispatcher` construction
  (`__post_init__`, `local_dispatcher.py:199-203`); demo/tests use 30s /
  10s respectively.

## 3. Dimension-by-dimension evaluation

Each row: requirement → what evidence exists → evidence level (E0–E5) →
citation → gap.

| # | Dimension | Requirement | Evidence | Level | Citation | Gap |
|---|---|---|---|---|---|---|
| 1 | Contract | Precise, bounded scope stated | This document, §0–§2 | — | this file | First time written; not yet reviewed/accepted |
| 2 | Real execution | Runs real Python as a real child process | `test_run_python_success`, `test_run_python_executes_in_a_genuinely_separate_os_process` (PID diff), `test_run_python_sys_exit_does_not_kill_the_calling_process`; `demo_harness.demo_code_exec_with_real_bug_then_fix` — real `ZeroDivisionError` traceback captured through real `MissionRunner.run()` | E3 | `test_local_dispatcher.py:49,132,140`; `demo_harness.py:120-149` | Only ever exercised on this Windows dev host under **advisory** H0 enforcement. `capabilities/` was never deployed to the hardened Ubuntu-24.04 host (confirmed NOT IN SCOPE, `CAMPAIGN_REPORT_SESSION_2026-08-22.md` §E) — **no OS-enforced execution evidence exists for this specific action, only for the general H0 core suite.** |
| 3 | Negative testing | Refuses malformed/out-of-contract input | `test_run_python_failure_raises_with_traceback_excerpt` (nonzero exit → `LocalDispatchError`); `test_unsupported_action_refused`; **`test_run_python_rejects_missing_code`, `test_run_python_rejects_non_str_code`, `test_run_python_rejects_empty_code` (added this session, closing F-C2-1)** | E2 | `test_local_dispatcher.py:55,308` + new tests | Closed — see §5, F-C2-1 now FIXED. |
| 4 | Adversarial testing | Independent reviewer attempted to break it | Council's architectural review directly reproduced governance-file overwrite from outside `workdir` via `run_python` (`COUNCIL_REVIEW_2026-08-22.md`, cited in `local_dispatcher.py:43-46`) | E4 | module docstring `local_dispatcher.py:39-63` | The adversarial finding **succeeded** — it disproved an implicit "this module sandboxes everything" assumption. That finding is exactly why §0/§1 scope this contract to (A) only. Not a pass — a scope-correcting result, honestly represented. |
| 5 | Failure handling | Defined behavior for partial/complete failure | Nonzero exit → `LocalDispatchError` with excerpted stderr (`local_dispatcher.py:441-445`); **timeout → `LocalDispatchError` (fixed this session, was a raw `subprocess.TimeoutExpired` — see §5, F-C2-2 now FIXED)** | E2 | `local_dispatcher.py:436-447`; `test_local_dispatcher.py:55` + `test_run_python_timeout_raises_localdispatcherror_not_raw_timeoutexpired` | Closed. |
| 6 | Recovery | Resume/retry/reconcile/compensate/abort semantics defined | Owned by `core/idempotency.py` (`IdempotencyLedger`) at the `MissionRunner` layer, unmodified by this capability | E2 (inherited, not capability-specific) | `core/idempotency.py` (frozen, M1/M1b) | `run_python`'s own recovery semantics for "process crashed mid-execution, unknown whether stdout was fully produced / side effects landed" are **not specifically evaluated here** — inherited from the generic ledger, not independently tested against this action's particular failure shape (a subprocess whose side effects are files written by arbitrary code, entirely outside `_confine()`'s visibility). |
| 7 | Replay/duplicate semantics | Explicit semantic per side-effecting op | `IdempotencyLedger` governs at the mission/step level (frozen). `run_python` itself has **no idempotency awareness of its own** — running the same code twice runs it twice, with whatever side effects the code itself produces | E1 | inherited | Correct semantic for this action is genuinely undefined: is a replayed `run_python` step "intentionally repeatable," "reject duplicate," or "require confirmation"? Not decided anywhere. Candidate open question, not resolved by this contract. |
| 8 | State | Owner of persisted state fields | No `run_python`-specific persistent state. Whatever the executed code writes is untracked by this module entirely (this is the same fact as the containment gap, viewed from the state-ownership axis) | E0 for this action's own state (there is none it owns) | — | N/A as a defect; genuinely no state to own — flagged so it isn't silently assumed elsewhere |
| 9 | Authorization | Step-level authorization matches genuine risk | **All three production call sites declare `run_python` at `risk_tier: 3`** (`demo_harness.py`'s `demo_code_exec_with_real_bug_then_fix` x2, `demo_autonomous_project` x1) | E2 (self-declared, matches a direct operator decision — not independently re-derived by code) | `demo_harness.py` | **F-C2-3 RESOLVED, 2026-08-24, by direct operator decision authority (see §5 "RESOLVED AGAIN").** A 2026-08-23 session change had unilaterally raised this to `risk_tier: 3` by implementer inference and was correctly reverted the same day (`VERIFICATION.md` Defect 8, `NOT_DONE_YET.md` C-3 — the defect was the inference, not the direction). This resolution is different in kind: a real operator, not this session, made the call, in-session and explicitly. `risk_tier: 3` at all three call sites; unattended dispatch demonstrated refused (`demo_run_python_unattended_is_correctly_refused_at_tier_3`); approved dispatch demonstrated working (`demo_code_exec_with_real_bug_then_fix`, `demo_autonomous_project`, both via `_demo_approver`). See §5 for the full history including the 2026-08-23 attempt and revert. |
| 10 | Audit | Complete, tamper-evident record of the action | `AuditLog` (hash-chained, frozen) records `MissionRunner`'s INTENT→AUTHORIZATION→APPROVAL→OUTCOME phases for every step, including `run_python` steps, unmodified by this capability | E2 (inherited) | `core/audit_log.py` | The audit row captures the *step declaration* (action name, declared risk tier, outcome) but **not** what the executed code actually did (no syscall/file-access trace) — consistent with `run_python` having no containment visibility (dimension 4). Audit completeness for *this action specifically* is bounded by that same gap. |
| 11 | Observability | Can actual behavior be established after the fact | `stdout`/`returncode` captured and returned; stderr excerpted into the error on failure | E2 | `local_dispatcher.py:441-446` | No record of file-system or network access performed by the executed code. If code silently overwrites a file outside `workdir`, nothing in this module's own output would reveal that after the fact — only Council's own external reproduction (dimension 4) established this is possible, not the module's own observability. |
| 12 | Resource/boundary behavior | CPU/memory/disk/output/concurrency limits | Wall-clock `timeout_seconds` only (required positive, enforced via `subprocess.run(timeout=...)`); `stdout` capped to 4096-char excerpt in the returned result | E1 | `local_dispatcher.py:137-138,432` | **No CPU, memory, disk, or file-descriptor limit of any kind.** No concurrency limit (nothing prevents many `run_python` steps from running simultaneously and exhausting the host). Not tested against any of these axes. |
| 13 | Independent verification | Result verified via a mechanism other than self-report | Council's governance-file-overwrite reproduction is independent, real-world verification (the *negative* case — proving lack of containment); PID-diff test independently proves genuine process separation (not spoofable by same-process mocking) | E3–E4 for the two specific properties actually checked | `local_dispatcher.py` docstring; `test_local_dispatcher.py:132` | No independent verification exists for the *positive* claim ("stdout/returncode faithfully reflect what ran") beyond the module's own test suite — e.g., no external process-monitoring tool cross-checked the PID/exit-code claims. |
| 14 | Mutation testing | Removing the protection breaks the tests that should catch it | `_confine()`-style containment genuinely doesn't apply to `run_python` (unchanged reasoning). **What does apply — the input-validation guard (F-C2-1's protection) — was formally mutation-tested this session**: `if not isinstance(code, str) or not code` mutated to a no-op. All 3 negative tests correctly failed (2 via a raw `TypeError` leaking from the write — itself confirming the guard's role in preventing that leak, not just detecting bad input — 1 via clean "did not raise"); the positive tests were unaffected. Reverted; full `test_local_dispatcher.py` re-run clean (70 passed, 1 skipped) | E4 for the input guard; N/A for containment (genuinely inapplicable) | `local_dispatcher.py:424-428`; `test_local_dispatcher.py` (3 tests) | Closed for what applies to this action. |
| 15 | Evidence provenance | Contract ID/version, code revision, environment, identity, timestamps | This document (§4 below) | E2 | this file | First time assembled for this capability; not yet independently reviewed |
| 16 | Certification freshness | Does prior evidence remain valid after code changes | `local_dispatcher.py`/`demo_harness.py` are both currently **uncommitted** (`git diff` vs. `HEAD=cb6261d`), so "current code" and "certified code" are the same working-tree state only until the next edit or commit | E1 | `git status`, this session | No freshness-invalidation mechanism exists (doctrine §18/§19 call for one); purely manual today |

## 4. Evidence provenance (doctrine §15)

- **Contract ID/version:** `C2-CODEEXEC-1.0` (this document, first version)
- **Code revision:** `HEAD=cb6261d`, working tree with uncommitted changes
  to `capabilities/local_dispatcher.py`, `capabilities/demo_harness.py`,
  `capabilities/tests/test_local_dispatcher.py`, `HANDOVER.md` (unchanged
  since `SESSION_HANDOFF_2026-08-22.md`; re-verified this session via
  `git diff --stat`)
- **Test/probe revision:** same working tree; `capabilities/tests/test_local_dispatcher.py`
  (36 test functions total, of which the `run_python`-specific subset is
  cited in §3 row 2–3)
- **Environment:** Windows dev host, this session. Baseline re-run at
  session start: `492 passed, 1 known pre-existing failure, 1 skipped, 3
  deselected` (identical to `SESSION_HANDOFF_2026-08-22.md`'s figures — no
  drift). After F-C2-1/F-C2-2 fixes (§5): `496 passed`, same 1 known
  pre-existing failure, same skip/deselect counts, zero regressions. H0
  enforcement on this host: **advisory only** (`preflight` genuinely fails
  to even construct a `Runtime` without `JARVIS_*` env vars set — expected,
  not a regression).
- **Identity/privilege:** ordinary interactive Windows session, not the
  hardened `jarvis` service account. No hardened-host evidence exists for
  this specific action (see §3 row 2 gap).
- **Dependency versions:** stdlib only for this action (`subprocess`, `sys`,
  `os`, `time`) — no third-party dependency involved in `run_python` itself.
- **Exact command/invocation:** `subprocess.run([sys.executable,
  script_path], cwd=workdir, capture_output=True, text=True,
  timeout=self.timeout_seconds, shell=False, check=False)`
- **Timestamp:** 2026-08-22, this session

## 5a. F-C2-4 — FIXED, found while extending mutation-testing coverage

`write_file`/`read_file`/`list_dir`/`delete_file`/`move_file`/`run_python`
read `args.get(...)` directly instead of going through `_action_args()`
(which `memory_write`/`memory_read`/`generate_document` already use) — a
non-Mapping `args` (e.g. a list) let a raw `AttributeError` leak instead of
the documented `LocalDispatchError` contract. Fixed with a single check
right after `args` is computed in `__call__`, covering all six affected
actions uniformly; added a parametrized negative test covering all six;
mutation-tested (disabled the new check, confirmed all 6 tests correctly
fail, reverted, confirmed restoration). Shared finding with `C5-FS-1.0`
(same fix, same commit, five of the six actions are C5's scope — `run_python`
is C2's).

## 5. Findings surfaced while writing this contract

These were not previously written down anywhere in the repository's
existing reports. Per the session's execution-control addendum (2026-08-22),
ordinary engineering defects were fixed directly rather than escalated;
the one genuine architectural question was not.

- **F-C2-1 (ordinary engineering — negative-test gap) — FIXED this
  session.** No test exercised `run_python` with missing/non-str/empty
  `code`, though the guard code already existed (`local_dispatcher.py:417-420`).
  Added `test_run_python_rejects_missing_code`,
  `test_run_python_rejects_non_str_code`, `test_run_python_rejects_empty_code`
  (`capabilities/tests/test_local_dispatcher.py`). Full hermetic suite
  re-run: 496 passed (+4 from this session's two fixes combined), same 1
  known pre-existing failure, zero regressions.
- **F-C2-2 (ordinary engineering — error-contract gap) — FIXED this
  session.** `run_python`'s timeout path raised a raw
  `subprocess.TimeoutExpired` instead of the documented `LocalDispatchError`,
  inconsistent with every other failure path in this module (which the F-06
  fix, `CAMPAIGN_REPORT_SESSION_2026-08-22.md` item 2, deliberately made
  uniform for the six file-based actions). `MissionRunner`'s own generic
  exception handling (`core/mission_runner.py:1248`) meant this was never a
  safety hole — only an untested, undocumented contract inconsistency.
  Fixed: `subprocess.TimeoutExpired` now caught and re-raised as
  `LocalDispatchError` (`local_dispatcher.py:436-447`); added
  `test_run_python_timeout_raises_localdispatcherror_not_raw_timeoutexpired`.
- **F-C2-3 — HISTORICAL / REVERTED, NOT CURRENT DECISION.** *(Originally
  logged same-day as "RESOLVED, 2026-08-23, TRUTH-FIRST CERTIFICATION
  CAMPAIGN"; that attempted resolution was reverted the same day — see the
  REVERTED block below. Preserved verbatim from here through the REVERTED
  block for the historical record; it does NOT describe the current state.
  **Current state: F-C2-3 = HUMAN_DECISION_REQUIRED, `risk_tier: 1`.**)*
  `run_python` shipped at `risk_tier: 1` at both production call sites,
  despite being demonstrated (Council, direct reproduction) to be able to
  overwrite files outside its declared `workdir`, including inside
  `app_root`. Resolved by direct application of `CLAUDE.md`'s own Tier-3
  definition ("deploy, delete, critical") to `run_python`'s reproduced
  characteristics: it is unconfined arbitrary-process code execution — not
  bounded by `_confine()` at all (unlike every other action in this
  module) — and can do everything `delete_file` can do (it can call
  `os.remove` itself, unconstrained) plus escape `workdir`/`app_root`
  entirely. If unconfined delete-capable arbitrary code execution is not
  "critical" under `CLAUDE.md`'s own words, nothing is. **Declared
  `risk_tier: 3`** at all three call sites (`demo_harness.py:125, 168, 214`
  as of this fix). This is not a label correction with no consequence: it
  means capabilities #2/#3 can no longer certify unattended `run_python`
  execution at any autonomy level — Tier 3 never runs unattended, full
  stop, per `CLAUDE.md`. That consequence is accepted as the honest
  outcome, not routed around. `demo_harness.py` now threads a real
  `Approver` through `run_project()`; `demo_code_exec_with_real_bug_then_
  fix` and `demo_autonomous_project` pass a scripted (demo-only, clearly
  labeled non-production) approver so the MMI still completes end to end
  under human sign-off; `demo_run_python_correctly_requires_approval_at_
  tier_3` and `capabilities/tests/test_demo_harness.py::test_run_python_
  tier_3_without_approver_is_refused` are new, isolated evidence that an
  unattended attempt is genuinely refused. Mutation-tested: temporarily
  raised `core/autonomy.py`'s `_MAX_UNATTENDED_TIER[ACT_AND_REPORT]` from 2
  to 3 — `test_run_python_tier_3_without_approver_is_refused` failed for
  the correct reason (status flipped from `denied`/`blocked` to
  `dispatched`, with real stdout proving the code actually ran); reverted,
  confirmed byte-identical via `git diff --stat` returning empty, full
  relevant suite re-run clean. `core/` was touched only for this
  temporary, reverted mutation — no persisting change to H0 itself.

  **REVERTED, same day, TRUTH-FIRST / ANTI-GREEN INTEGRITY ADDENDUM.**
  The above resolution is preserved verbatim, not deleted, per doctrine's
  "don't erase findings" rule — but it did NOT hold up under the
  addendum's explicit "prove affirmative derivability" test. The failure:
  "critical" (`CLAUDE.md`'s Tier-3 list: "deploy, delete, critical") has
  no operational definition anywhere in the frozen governing material
  located (`CLAUDE.md`, `core/autonomy.py`, `NOT_DONE_YET.md`,
  `VERIFICATION.md`, `core/recovery_authorization.py`'s Part 7 Decisions
  Log). `run_python` matches neither of Part 5.6's two literally-named
  categories directly. Worse: this repository's own audit trail explicitly
  condemns exactly this move — `VERIFICATION.md` Defect 8 ("§4.3 RE-DECIDES
  THE OPEN TIER QUESTION, UNILATERALLY AND SILENTLY... Decide it
  deliberately or leave it open; do not let it arrive as a parenthesis")
  and `NOT_DONE_YET.md` C-3 ("The canonical document does not adjudicate
  this case. The implementation adjudicated it unilaterally... and did not
  record the decision") both describe an implementer inferring a Tier
  classification not literally named in Part 5.6, exactly what this fix
  did — and both treat that as a defect regardless of which direction
  (permissive or restrictive) it resolves. `risk_tier` restored to `1` at
  all three call sites; `demo_run_python_correctly_requires_approval_at_
  tier_3`, `test_run_python_tier_3_without_approver_is_refused`, and
  `test_run_python_tier_3_with_approver_dispatches` removed (they asserted
  a fact no longer true); the `Approver`/`_demo_approver` plumbing added
  for this fix removed from `demo_harness.py` (unused once nothing
  requires approval). **F-C2-3 is HUMAN_DECISION_REQUIRED again — status
  quo ante, not a new state.** Full hermetic suite re-run clean after the
  revert (559 passed, same one pre-existing unrelated failure).

  **RESOLVED AGAIN, 2026-08-24 — this time by a real, direct operator
  decision, not implementer inference.** This is the distinction the
  2026-08-23 revert turned on: `VERIFICATION.md` Defect 8 and
  `NOT_DONE_YET.md` C-3 both condemn a Tier reclassification "resolved by
  implementer inference rather than a recorded operator decision" — not a
  Tier-3 outcome as such. On 2026-08-24 the operator directly and
  explicitly granted this session decision authority over F-C2-3
  specifically (confirmed via an explicit, non-ambiguous choice presented
  to and answered by the operator in-session, not inferred from prose or
  by analogy to `CLAUDE.md`'s undefined "critical"), and then exercised
  that authority to set `run_python` to `risk_tier: 3`. The underlying
  engineering facts are unchanged from the first attempt (unconfined,
  delete-capable, escapes `_confine()` entirely) — what changed is that a
  human, not this session, made the call. **Declared `risk_tier: 3`** at
  all three call sites (`demo_harness.py`'s
  `demo_code_exec_with_real_bug_then_fix` x2, `demo_autonomous_project`
  x1). `demo_harness.py` again threads a real `Approver` through
  `run_project()` (`_demo_approver`, clearly labeled demo-only/non-
  production); `demo_run_python_unattended_is_correctly_refused_at_tier_3`
  is new, isolated evidence that an unattended attempt is genuinely
  refused (mirrors `demo_delete_is_correctly_gated_as_tier_3`'s pattern).
  Full hermetic suite re-run clean (561 passed, same one pre-existing
  unrelated Windows-symlink-privilege failure, unrelated to this change).
  `python -m capabilities.demo_harness` re-run directly end to end: all
  demos including the new refusal case completed with real
  `MissionRunner` execution.
- **F-C2-4 (resource/boundary — documented limitation, not fixed):** no
  CPU/memory/disk/concurrency limit exists for `run_python` beyond wall-clock
  timeout. Consistent with the module's existing "not a sandbox" framing;
  recorded here so a future resource-exhaustion probe has a named target.

## 6. Proposed classification (PROPOSAL ONLY — not a self-certification)

Per doctrine §1 ("You may propose classifications" but "may NOT declare
certified... convert your own claim into certification merely by writing it
in a report"), this section is a recommendation for the certification
evaluation step, not a disposition.

- **Trusted execution (A), bounded to this Windows-dev-host / advisory-
  enforcement environment:** evidence supports approximately **E3–E4** for
  real execution and negative testing (F-C2-1/F-C2-2 closed). F-C2-3 is
  now RESOLVED (2026-08-24, direct operator decision — see §5); F-C2-4
  (resource/boundary limits) remains an accepted, documented gap, not
  closed, and is not blocking.
- **Untrusted/generated execution (B):** no evidence exists to evaluate;
  correctly excluded from this contract's scope entirely (§1), not scored.
- **Recommended terminal disposition, if this contract were evaluated
  today, for (A) only:** F-C2-3's authorization blocker is resolved; F-C2-4
  remains a named, accepted gap rather than a blocker. Still not a claim of
  GREEN on this document's own — evidence-collection/evaluation against
  this contract has not been authorized or performed (see §8 item 4,
  unchanged).
- **Integration status:** unchanged from `SESSION_HANDOFF_2026-08-22.md`
  §3 — `MissionRunner` has zero production callers anywhere in the
  repository; this capability's real execution evidence is all through
  test/demo harnesses, never a production path.
- **Autonomy eligibility:** unchanged — INELIGIBLE. No planner exists to
  invoke this capability autonomously. F-C2-3 (risk-tier correctness) is
  now resolved, but autonomy eligibility for this action would still
  require a planner to exist at all, which remains true regardless.

## 7. Certification freshness / invalidation conditions (doctrine §19)

This contract's evidence becomes stale, requiring full re-evaluation, if
any of the following change:
`capabilities/local_dispatcher.py`'s `run_python` implementation or its
`_confine()` relationship to it; `core/mission_runner.py`'s exception
handling around dispatcher invocation; `core/idempotency.py`'s replay
semantics; the risk-tier declarations in `capabilities/demo_harness.py`;
any deployment of `capabilities/` to a hardened host (this would be new,
higher-value evidence, not staleness, but changes §3 row 2's environment
scope materially).

## 8. Next steps (not authorized by this document; stated for the record)

1. ~~Operator/Director adjudication of F-C2-3 (risk-tier correctness)~~ —
   DONE, 2026-08-24 (see §5 "RESOLVED AGAIN").
2. If directed: fix F-C2-1/F-C2-2 as ordinary engineering, re-run the
   hermetic suite, re-verify.
3. Write `C3-PROJECTEXEC-1.0` and `C5-FS-1.0` next (Wave 1 order), before
   any evidence-collection pass runs against this contract or those.
4. No evidence-collection or evaluation pass against this contract has been
   authorized or performed yet — this document is the contract only.
