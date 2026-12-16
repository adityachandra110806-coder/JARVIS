# F-033: scoped audit task for undocumented H0 bypasses (2026-12-03)

**Status:** TASK DEFINITION, not an audit result. Prepared by Claude (Director) under Council
COUNCIL-batchI-low-unclassified-r1, F-033 (EDIT): "Assign **Informational** to the incomplete
audit record. Defer closing the placeholder until a scoped audit task has an owner, acceptance
criteria and a register cross-reference." Javed reviews this task before the F-033 placeholder
closes, and reviews the audit results when available. Second-person check: pending (Javed).

## 1. What F-033 is

F-033 (`FINDINGS.md`, row F-033) records "undocumented H0 bypasses beyond F-027" as a partial,
non-exhaustive sweep. F-027 already names five capability modules that bypass the H0 gate
sequence by construction (`deployment.py`, `voice.py`, `smart_home.py`, `cross_device_sync.py`,
`security_assistant.py`); PR #28 (merge `b42e31e`) added their docstring disclosures. The audit
below must separate already-known bypasses (F-027, F-008, F-131 and the product-scope rulings)
from new ones.

## 2. Pinned tree

All work is pinned to master **`aec1c87`** (superseded by section 9) (re-pinned 2026-12-04 from the original `b42e31e`
after the R-crosscheck-docs-prs-1204-r1b review). Paths are relative to `01-CORE-ENGINE/`. If
master moves before the audit runs, re-pin and re-list the entry points and sinks below first.

> **Scoping correction (2026-12-15, JV-GOV-1752; Council COUNCIL-fix1215-w6c item 45).** Merged into section 9 (Re-scope, COUNCIL-fix1215-w5 item 3), which applies: the old pin `aec1c87` has no `jarvis_platform/`, and the audit is re-pinned to PR #94 at `5eaf45d`. The audit itself remains pending. Second-person check: pending.

Changes between `b42e31e` and `aec1c87` (`git diff --stat b42e31e aec1c87`: 4 files):
- `capabilities/scheduling_demo.py` was rewritten by PR #30 (F-028) into an in-memory
  simulation: it no longer imports `capabilities.scheduling` and no longer creates, polls or
  deletes a real Windows Task Scheduler task or writes marker/trigger files. Its `__main__`
  moved from line 67 to line 24. It stays an entry point; the audit should confirm it now has
  no side-effect sink.
- `infrastructure/persistent_guards.py` (F-124): `_scan_claim_rows()` now drops LIKE matches
  whose key does not start with the exact service prefix (lines 218-220). Not a sink; relevant
  only to the recovery-reservation row in section 6.
- `core/mission_runner.py` is unchanged, so its gate line numbers are the same at both commits.
- The other two changed files are tests.

## 3. Definition

An **H0 bypass** is any production-reachable code path that can cause an external side effect
(process execution, service control, file write outside its own data store, network send,
device or account action) without passing the controls that apply to that effect:
KillSwitch (`core/safety.py`), AutonomyDial (`core/autonomy.py`), ScopeGuard
(`security/scope_guard.py`), AuditLog phases (`core/audit_log.py`), and, for service recovery,
RecoveryAuthorizer + BlastRadius (`core/recovery_authorization.py`, `infrastructure/guards.py`).
The audit must also check the other execution controls in `MissionRunner.run_step()`
(`core/mission_runner.py`, line numbers at `aec1c87`), keeping these separate because they do
different things:
- **Tier-3 human approval** (Gate 4, lines 1032-1068).
- **Recovery policy checks** (Gate 5, lines 1070-1135): `may_recover()` verdict reuse and the
  recovery prerequisites. A policy check, not the admission boundary.
- **Post-approval recheck** (Gate 1b repeat, lines 1137-1221): kill switch, autonomy dial and
  approval binding re-checked after any human wait.
- **Idempotency preview** (Gate 6, lines 1223-1282): read-only `ledger.resume_action()`. It may
  race and is **not** a safety boundary; it only avoids needless work.
- **Recovery reservation** (lines 1284-1318): `guard.begin_attempt()` (1291-1299) and the
  atomic global budget charge `self.rt.recovery.reserve_recovery()` (1301-1318). Separately
  authoritative for service-bearing steps.
- **Authoritative idempotency claim** (Gate 7, lines 1320-1370): atomic `ledger.claim()`
  (1331-1341); a non-RUN result releases any recovery reservation and returns (1343-1370).
- **Intent/audit** (lines 1372-1391): `record_intent()` then `record_authorization(allow)`,
  written only after a successful claim, before the dispatch boundary (line 1398).
The production chokepoint is `MissionRunner.run_step()` (`core/mission_runner.py`), reached from
`/route` via `core/route_entrypoint.py`. A bypass is **documented** when the module docstring or
a governance record states it and the product-scope ruling allows it
(`02-DOCUMENTATION/03-governance/PRODUCT-SCOPE-AND-LIFECYCLE-2026-11-28.md`).

## 4. Named entry points (starting census, refreshed at aec1c87)

Executable entry points (`if __name__ == "__main__"`, non-test, in `core/`, `security/`,
`infrastructure/`, `capabilities/`, `tools/`), with the `__main__` line at `aec1c87`:
`core/route_entrypoint.py:663`, `core/bootstrap.py:207`, `core/coordinator.py:461`,
`core/event_taxonomy_checker.py:533`, `core/f108_launcher.py:211`, `core/f108_worker.py:125`,
`core/reconciliation_sweep.py:189`, `capabilities/cross_device_sync_server.py:7`,
`capabilities/demo_harness.py:589`, `capabilities/memory_documents_integration_harness.py:187`,
`capabilities/scheduling_demo.py:24` (simulation since PR #30), `tools/interpreter_trace.py:616`.
Same twelve as at `b42e31e`; no new entry point found.

**Starting census only.** The audit must look beyond these APIs, because the definition
above also covers library-mediated side effects, for example the browser probe in
`capabilities/messaging_whatsapp.py:81-113` and the image export in
`capabilities/image_understanding.py:48-56`; classify their reachability too.
Library callers that can reach a side-effect sink (`subprocess`, `os.system`, sockets,
`http.server`, `urllib.request`, `os.replace`, `shutil.rmtree/move`), non-test, with the
first sink import or call line at `aec1c87` (a text grep, not a full list of call sites):
`core/codex_cli_dispatcher.py:99`, `core/executor.py:201`, `core/f108_launcher.py:13`,
`core/f108_output.py:26`, `core/observation_sources.py:29`, `core/recovery_executor.py:61`,
`security/exec_verify.py:105`, `capabilities/cross_device_sync.py:32`,
`capabilities/demo_harness.py:584`, `capabilities/deployment.py:24`,
`capabilities/local_dispatcher.py:104`, `capabilities/memory_documents_integration_harness.py:184`,
`capabilities/reflection.py:117`, `capabilities/research.py:44`, `capabilities/scheduling.py:55`,
`capabilities/security_assistant.py:88`, `capabilities/smart_home.py:48`,
`capabilities/voice.py:28`, `tools/interpreter_trace.py:122` (sink names as scanner patterns).
`core/planner.py` and `core/route_entrypoint.py` were in the `b42e31e` list but match only in
docstrings at both commits (`planner.py:49` states it imports none of these;
`route_entrypoint.py:14,45,229`): keep them as call-path rows (the route entrypoint reaches
the dispatcher sinks through `MissionRunner`), not as direct sinks. Also `core/continuous_cycle.py`
(drives the coordinator; A5 is inactive under B9). No new sink module found;
`capabilities/scheduling_demo.py` no longer reaches `capabilities/scheduling.py`.

## 5. Method

1. For each entry point and sink above, trace every call path to the sink (use
   `python -m tools.interpreter_trace .` as a starting census, then read the code).
2. For each path, record which of the controls in section 3 it passes (the five gates, Tier-3
   approval, the idempotency preview, the authoritative claim, intent/audit, and the recovery
   checks and recovery reservation where relevant), with file:line.
3. Classify: (a) passes all applicable gates; (b) known and documented bypass (cite F-027,
   F-008, F-131, product-scope class); (c) **undocumented bypass** (new); (d) not
   production-reachable (test/demo only, with the evidence).
4. Reproduce every (c) item with a hermetic test or a written read-only trace before reporting.

## 6. Acceptance criteria

- Every entry point and sink in section 4 has a row (no silent omissions); any new entry
  point found is added with its evidence.
- Each row cites file:line for every gate check or its absence.
- Each row records these as **separate** columns, never merged into one "idempotency" cell:
  (1) Gate 6 idempotency **preview** (read-only, may race; passing it proves nothing on its
  own); (2) Gate 7 **authoritative atomic claim** (`ledger.claim()`); (3) **intent/audit**
  written after the claim and before dispatch; (4) for service-bearing steps, the **recovery
  reservation** (`guard.begin_attempt()` plus `reserve_recovery()`), which is authoritative
  separately from the claim. A path that passes only the preview, or reaches a sink without
  the claim, the intent/audit rows or (for recovery) the reservation, does not count as
  passing that control. Cite the section 3 line ranges, or the path's own equivalents.
- Every (c) item is reproduced or traced, with severity proposed separately from F-033's
  Informational rating (a confirmed bypass may warrant higher severity, per the ruling's dissent).
- The result is pinned to one commit and lists what was not covered.
- An independent reviewer (not the auditor) checks a sample of rows plus every (c) item.

## 7. Register route

- Each confirmed (c) item is registered as a new OPEN candidate row in `FINDINGS.md`, with
  a cross-reference "found by the F-033 audit", and goes to Council for a disposition.
- The F-033 register row points back to this task file (pointer added on the register
  branch `docs/findings-register-2026-12-03`); the audit result and any new rows link to it.
- F-033 itself closes (Informational) only after Javed accepts the audit result and every
  (c) item has its own row; its close note cites this task file and the result file.

## 8. Owner

- **Accountable owner of the audit:** the Director (the Claude session that directs this
  repository's work for Aditya). The Director may dispatch a Codex worker (gpt-6.2-sol) for
  parts of it but stays accountable for the result.
- **Reviewer of this task and of the results:** Javed (second-person check).
- **Not authorized by this file:** any code change, any remedy, or closing F-033.

## 9. Re-scope (2026-12-15)

Added under Council ruling COUNCIL-fix1215-w5 item 3 (finding JV-GOV-1752). Sections 1 to 8 are kept as history; where they disagree with this section, this section applies. This is still a task definition: it records no audit result and closes nothing.

- **New pin.** The audit is re-pinned to **`5eaf45d`** (the PR #94 head, branch `b6r1/integration-final`). The `aec1c87` tree has no `jarvis_platform/`, which is now the main production path (`jarvis_platform/__main__.py:172-175` builds the mission engine and `MissionRunner`). If the PR #94 head moves before the audit runs, re-pin again and refresh both censuses first.
- **Scope added.** Everything under `jarvis_platform/` is in scope, including the platform tools that are registered for every task (cross-reference findings JV-GOV-1704 and JV-GOV-101), and the registered tools in `core/tool_registry.py`.
- **Censuses are the auditor's job.** The auditor re-runs the entry-point census and the sink census at `5eaf45d`. The lists in sections 2 and 4 are the `aec1c87` starting point only. This re-scope did not run either census.
- **Census candidates.** A search for `__name__ == "__main__"` at `5eaf45d` finds six paths that section 4 does not list. The auditor classifies each one:

  | Path (relative to `01-CORE-ENGINE/`) | Line | Candidate class |
  |---|---|---|
  | `core/state_writer.py` | 1381 | entry-point candidate |
  | `jarvis_platform/__main__.py` | 370 | entry-point candidate |
  | `jarvis_platform/tools/_containment_boot.py` | 1065 | entry-point candidate |
  | `jarvis_platform/tools/app_builder.py` | 53 | entry-point candidate |
  | `jarvis_platform/workspace/approved_repos.py` | 538 | entry-point candidate |
  | `jarvis_platform/sim/scenarios.py` | 430 | simulation reference: the match is inside fixture text (a string that the scenario writes out as a small test server), not a `__main__` guard of the module itself |

- **Owner and reviewer** are as in section 8: the directing Claude session stays accountable, and the second-person reviewer reviews the task and its results.
