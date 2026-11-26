# Documentation drift register

Baseline: HEAD `3433984`. No documentation was edited. Each "recommended future correction" is advisory only.

## DRIFT-001 -- Test comments still describe `RecoveryAwareDispatcher` (LOW)

| Field | Detail |
|---|---|
| Documentation | Comments and docstrings in 4 test files (see LEGACY-006) |
| Claim | Recovery steps route "via `RecoveryAwareDispatcher`" |
| Observed implementation | Since `4fae60e`, routing happens in `MissionRunner._dispatch()` via `recovery_dispatcher` |
| Difference | Stale class name |
| Evidence | grep; the class is absent from the code |
| Recommended future correction | Prose-only Worker edit |

## DRIFT-002 -- CLAUDE.md "standard library only" versus `capabilities/requirements.txt` (MEDIUM)

| Field | Detail |
|---|---|
| Documentation | `CLAUDE.md`: "This repo uses Python 3.12 and the standard library only (no pip dependencies beyond pytest)." |
| Observed implementation | `capabilities/requirements.txt` pins `Pillow==12.3.0`, `opencv-python-headless`, `numpy` and `playwright`. The file's own header explains these are scoped to `capabilities/` only and that the kernel stays stdlib-only. |
| Difference | CLAUDE.md overstates it: the kernel is stdlib-only, the repo is not |
| Evidence | The file contents |
| Recommended future correction | Change CLAUDE.md to "the H0 kernel (`core/`, `security/`, `infrastructure/`) is stdlib-only; `capabilities/` has its own `requirements.txt`" |

## DRIFT-003 -- Runbook `jarvis.service` runs `python -m main`, a module this repo does not contain (MEDIUM)

| Field | Detail |
|---|---|
| Documentation | `HARDWARE_RUNBOOK.md:294` |
| Claim | The main daemon starts via `ExecStart=/srv/jarvis/venv/bin/python -m main` |
| Observed implementation | No `main` module is tracked |
| Difference | The runbook assumes the Phase 4 application tree. That is consistent with CLAUDE.md's "not yet integrated", but the runbook does not say so at that step. |
| Recommended future correction | Add an explicit note at stage 9 that `main` is provided by the Phase 4 build, not by this repo |

## DRIFT-004 -- Runbook root-ownership steps omit 4 protected governance files (MEDIUM, security-relevant)

| Field | Detail |
|---|---|
| Documentation | `HARDWARE_RUNBOOK.md:136-150` (Layer 1 "lock the governance files to root") |
| Claim | The governance files listed there are root-owned; CLAUDE.md calls Layer 1 "OS file ownership — governance files owned by root" |
| Observed implementation | `security/scope_guard.py` `FORBIDDEN_RELATIVE` protects 22 entries. The runbook loops never name 4 existing ones: `core/mission_runner.py`, `core/tool_registry.py`, `security/protected_state_registry.py` and `configs/objectives.json`. The runbook does chown the parent directories (`core security configs agents tools`) to root at line 150, which stops files being replaced but does not change the ownership of existing files. |
| Difference | ScopeGuard (Layer 2) blocks these 4 paths, but the documented OS enforcement (Layer 1) does not cover them. `python -m core.bootstrap preflight` reports ENFORCED vs ADVISORY per artifact from `protected_state_registry`, so a real deployment should surface this, but the runbook would not prevent it. |
| Evidence | The comparison script output in this audit; the runbook text |
| Severity | MEDIUM. This is an observation, not a security finding. Per the brief it is recorded here and not escalated. |
| Recommended future correction | Council: consider generating the runbook's chown list from `FORBIDDEN_RELATIVE` / `protected_state_registry`, so the two cannot drift. Also drop the stale `tools/registry.py` (LEGACY-005). |

## DRIFT-005 -- CLAUDE.md does not mention this session's new kernel surfaces (LOW)

| Field | Detail |
|---|---|
| Documentation | CLAUDE.md "Architecture" section |
| Missing | `security/path_containment.py` (a new protected dependency of ScopeGuard Layer 2), `MissionRunner`'s `recovery_dispatcher` routing (CR-3), `DecisionLedger.commit_exclusive()` and A2's plan_safety enforcement (CR-2) |
| Evidence | grep counts of 0 in CLAUDE.md |
| Recommended future correction | A short addendum under ScopeGuard, MissionRunner and A0/A2 |

## DRIFT-006 -- SS205/SS209 "fingerprint changes only when the cap truncates" (RESOLVED in records)

The wording was imprecise. SS210 corrects it, and commit `3433984` fixed the code comment. It is recorded here only so readers of SS205 or SS209 know to read SS210.

## DRIFT-007 -- HANDOVER references `.campaign/evidence/concurrency-recovery-evidence.json` (LOW)

The actual file is `.campaign/evidence/concurrency-recovery-evidence.jsonl`, so the extension is wrong.

## DRIFT-008 -- `REMEDIATION_STATE.md` lines 180-181 stale (LOW; carried forward, not re-verified here)

Memory (P6 campaign) records these two lines as stale and unfixed. This audit did not re-derive the claim. Its confidence is MEDIUM, and the item is listed in `uncertainty.md`.

## DRIFT-009 -- CLAUDE.md claims re-verified as ACCURATE (no drift)

- `JARVIS_PLANNER_PROVIDER` is read nowhere. A grep of `core`, `security`, `capabilities`, `infrastructure` and `tools` found 0 readers.
- `RecoveryAuthorizer.from_config()` has no production caller (0 call sites).
- The listed commands `python -m core.bootstrap preflight|status` and `python -m tools.interpreter_trace .` resolve to main-guarded modules.
- The A0-A5 pipeline is reachable only from tests and its own CLIs, which is consistent with "not activated" (`reach.json`).
