# G0 Design — Tranche 1 remediation (clusters T1-B, T1-C)

## Scope of this document

Design for T1-B (protected-state inventory + classification + drift detection, F-001/F-004/F-005) and T1-C (KillSwitch fail-closed fix, F-007). T1-D (enforcement-report correction + real OS evidence) and T1-E (documentation) are separate, later clusters per Campaign Order §23 and Council's 2026-09-10 ruling — this document does not cover them.

## Authorization

Council ruling, this session, 2026-09-10 (`codex exec -m gpt-6-astra`, `ROLE_SEPARATION` note: this is a live Codex/Astra call under this repository's established Director→Council consultation pattern, a separate model/provider from Claude — see HANDOVER.md conventions; not a Fablefy adversarial review, which happens after implementation per §20 below). Full ruling text preserved in the session transcript; summarized here:

1. Approved the single-classification-registry + independent-discovery-drift-test + extend-existing-block-pattern approach. **No exemptions authorized** — every listed artifact must be `PROTECTED`. Conditions: discovery must be independent of the registry (not circular); resolve actual configured paths via each owning component's own path rules, not guessed defaults; the registry file itself must be protected; classify (do not wire) the currently-unbound objection/decision-ledger state, marking it `UNRESOLVED` rather than inventing a path; keep classification-coverage reporting separate from OS-enforcement reporting (the latter is T1-D's job).
2. Approved the KillSwitch fix: replace `os.path.exists()` with a direct `os.stat()` call, `FileNotFoundError` → absent, any other `OSError` → `FAIL_CLOSED`, preserving the existing catch-all and all other gate ordering/semantics.
3. Approved committing T1-A → T1-B → T1-C as separate commits, each independently Fablefy-reviewed before being considered final.

## T1-B: Protected-state inventory

### Problem

`security/scope_guard.py`'s `FORBIDDEN_RELATIVE` protects a dead path (`tools/registry.py`) instead of the real registry (`core/tool_registry.py`), and omits the real chokepoint (`core/mission_runner.py`). `core/bootstrap.py`'s `forbidden_absolute=` tuple is a 4-item literal covering only `safety_db, audit_db, autonomy_db, halt_file`, omitting: the audit checkpoint witness + its lock file, the idempotency ledger, the recovery-guard lease store, the recovery-claims store, the persistent recovery-authorizer state. No mechanism prevents a newly-added durable-state module from silently joining this same gap.

### Design

**New module: `security/protected_state_registry.py`.** Single source of truth. Two artifact tables:

- `SOURCE_ARTIFACTS`: relative-path governance/source files, each with `classification` (`PROTECTED` / `EXEMPT` / `UNRESOLVED`) and a `rationale` string. Supersedes ad hoc comments in `scope_guard.FORBIDDEN_RELATIVE` — that tuple is corrected directly (stale path removed, two new entries added, the registry module itself added) and this new module's `SOURCE_ARTIFACTS` table is kept in lockstep by a test, not by re-deriving one from the other (avoids the exact circular-import risk that would come from `scope_guard` importing `mission_runner`-adjacent modules).
- `RUNTIME_ARTIFACTS`: durable state rooted under `Runtime.data` (`JARVIS_DATA`). Each entry imports its filename constant directly from the *owning* module (`LEDGER_FILENAME` from `core.mission_runner`, `RECOVERY_GUARD_FILENAME` from `core.mission_runner`, `RECOVERY_AUTHORIZER_STATE_FILENAME` from `core.persistent_recovery_authorizer`, `RECOVERY_CLAIM_STATE_FILENAME` from `infrastructure.persistent_guards`) rather than retyping the literal — so the registry cannot silently drift from the path each component actually opens. `core/objection.py` (unwired, F-002) and `core/decision_ledger.py`/`core/coordinator.py` (unwired, A0-A5 dormant) are recorded `UNRESOLVED` with rationale explaining why no path is invented, per Council's explicit instruction.

`core/bootstrap.py`'s `Runtime.__init__` builds `forbidden_absolute` by combining its existing four explicit paths with `resolve_runtime_protected_paths(self.data)` from the registry, rather than a static literal — so a new `PROTECTED` runtime artifact added to the registry automatically becomes part of `forbidden_absolute` without a second edit site.

### Drift detection (independent discovery)

A registry that only checks itself against itself cannot catch omissions (Council's explicit condition). `tests/test_protected_state_registry.py` adds an **independent scanner** (`_scan_for_persistent_state_literals`) that walks `core/`, `infrastructure/`, `security/` source text with a regex for `jarvis_[a-z_]+\.db` / `\.checkpoint` / `\.lock` string literals and `_FILENAME\s*=\s*"..."` assignments — discovered by pattern over source text, not by consulting the registry — and asserts every discovered literal is referenced by some `RUNTIME_ARTIFACTS` entry (`PROTECTED` or explicitly `UNRESOLVED`, never silently absent). A second test seeds a temporary fixture file containing an unregistered `"jarvis_test_unregistered.db"`-style constant and asserts the scanner flags it, demonstrating the mechanism actually fails on drift rather than only passing today.

**Documented discovery limits** (Council required these be stated, not hidden): the scanner is regex/text-based, not AST-based — it can miss a filename built entirely via runtime string concatenation or an f-string with no literal `jarvis_`/`.db`/`.checkpoint`/`.lock` fragment, and it is scoped to `core/`, `infrastructure/`, `security/` only (not `capabilities/`, which has its own, separately-tracked H0-bypass findings — F-027 — out of Tranche 1). It also does not discover new *source-file* governance modules by content analysis; `SOURCE_ARTIFACTS` coverage for new source files remains a manual-addition responsibility, flagged here rather than silently assumed solved.

## T1-C: KillSwitch fix

`core/safety.py:118-124` wraps `os.path.exists(self.halt_file)` in `try/except Exception`. CPython's `os.path.exists()` internally catches `(OSError, ValueError)` and returns `False` — it never raises — so a `PermissionError` on stat can never reach that `except` clause. Fix: call `os.stat(self.halt_file)` directly; `FileNotFoundError` → halt file absent (not this halt source); any other `OSError` → `HaltSource.FAIL_CLOSED` (existing behavior preserved for that branch); keep the outer catch-all `except Exception` for genuinely unexpected failures. Regression test patches `os.stat` narrowly (only for the halt-file path, delegating all other calls to the real `os.stat`) to inject a `PermissionError`, with a healthy DB and unlatched process, and asserts `halted=True` with `FAIL_CLOSED` present — proven to fail against the current implementation and pass after the fix.

## T1-D: enforcement-report correction (F-006)

Authorized by Council, 2026-09-10 (consulted directly, since `/route` cannot run on this dev machine — its own `preflight` check hard-fails on genuinely unenforced kill_switch/scope_guard, and the skill has no "continue anyway" path). Council also ruled on the evidence boundary: the narrow code-correctness sub-claims below may reach `FIXED` with real regression tests and Fablefy PASS, but the overarching "OS enforcement is genuinely demonstrated" claim must stay `evidence=INCOMPLETE-AUDIT` / `disposition=OPEN` on this Windows machine — production target is Ubuntu 24.04 (CLAUDE.md) and Linux root-ownership/permission-denial evidence cannot be produced here. F-006 itself does not close to `FIXED` from T1-D alone; only its named sub-defects do.

Scope:
1. `core/safety.py`'s `KillSwitch.enforcement_report()` and `security/scope_guard.py`'s `ScopeGuard.enforcement_report()` both use the same `os.path.exists()`-swallows-`PermissionError` pattern T1-C already fixed in `KillSwitch.status()` (found by the T1-C Fablefy review as a contributing F-006 mechanism). Apply the same `os.stat()`-based fix.
2. `ScopeGuard.enforcement_report()` only ever iterates `self._forbidden_real` (the `SOURCE_ARTIFACTS`/`FORBIDDEN_RELATIVE` set) — never `self._forbidden_absolute_real` (the `RUNTIME_ARTIFACTS` set T1-B now correctly populates). Fix it to check both, so `os_enforced: True` cannot be reported while T1-B-protected runtime state remains genuinely writable.
3. `core/bootstrap.py`'s `preflight()` prints "Controls are OS-enforced." unconditionally whenever there are no blockers. Correct the message/computation to honestly reflect the now-more-complete picture without overclaiming what this specific machine can prove.

Same Director/Codex(Worker)/Fablefy(Reviewer) loop as T1-B/T1-C, including correction rounds if Fablefy FAILs.

## T1-E: documentation reconciliation

CLAUDE.md still states "no Tool/Agent Registry (still appears genuinely absent)" and a "disagree loudly" mechanism "searched for, not found" — both false; `core/tool_registry.py` and `core/objection.py` were merged before CLAUDE.md's last edit (SS101 finding #10, HANDOVER.md). CLAUDE.md also never names `core/mission_runner.py`/`core/route_entrypoint.py` as the real production gate-enforcement chokepoint (SS101 finding #11). Correct both, directly tied to findings already remediated in this tranche — no broader CLAUDE.md rewrite.

## Review

Per Campaign Order §20-22: each cluster gets an independent Fablefy adversarial review before being considered mergeable-final. Recorded in `campaigns/T1-remediation/G1-review-*.md` and indexed in `REVIEW_INDEX.md`.
