# Reorganization assessment

Baseline: HEAD `3433984`. **This is a proposal only.** No directory has been created and no file has been moved or renamed. Every structural change below needs its own authorization, and changes that touch protected paths need a Council ruling.

## A. What is confusing today

1. **The repo root is mostly history.** It holds 40 tracked files, 37 of them Markdown (2.5 MB). Only about 8 are current and normative: `CLAUDE.md`, `HANDOVER.md`, `FINDINGS.md`, `GOVERNANCE_MAP.md`, `HARDWARE_RUNBOOK.md`, `ORCHESTRATION_BOUNDARY.md`, `A5_CONTRACT.md`, `pytest.ini`. The rest are dated reports, handoffs, verification rounds and capability specs (LEGACY-008). A new engineer can't tell which root file matters.
2. **There is no README.** CLAUDE.md is the de facto orientation document, but it's written for an AI assistant.
3. **`HANDOVER.md` is 1.4 MB and about 17,000 lines, and it is append-only.** It is the authoritative state log, but it's effectively unreadable top to bottom. Current state lives in its last few sections, and nothing indexes it except SS numbers.
4. **Four overlapping "current state" documents:** HANDOVER, `REMEDIATION_STATE.md`, `REVIEW_INDEX.md`, `GOVERNANCE_MAP.md`. Two more are superseded: `NOT_DONE_YET.md` and `CAMPAIGN_STATE_2026-08-22.md` (DUP-008).
5. **Three homes for governance records:** `campaigns/` (14 folders), `.campaign/` (hidden, 27 files), and `council-requests/` (untracked). Some live campaign records are **not in git at all** (see `governance-cross-reference.md` GX-001).
6. **Operational artifacts filed as history.** The F-046 polkit rule (`campaigns/H0-recovery-privilege/policy/50-jarvis-recovery.rules`) and its test are deployment material, but they sit inside a campaign folder. The systemd units exist only as text inside `HARDWARE_RUNBOOK.md`.
7. **Package names suggest layering the code doesn't have.** `core`, `security` and `infrastructure` import one another in both directions (B-1). "infrastructure" contains the recovery guards, and "security" contains a registry that imports the production chokepoint (B-2).
8. **`core/` mixes three different things:** the five H0 gates and their orchestration (production), the durable-state helpers, and the whole not-activated A0-A5 pipeline (about 19 modules). Nothing in the layout says which `core/` modules are live.
9. **Giant modules.** `core/mission_runner.py` has 1,825 lines and its test file is 112 KB. `capabilities/local_dispatcher.py` has 1,025.
10. **Capability stubs sit alongside working capabilities.** The six MMI modules with no caller (DEAD-002) look the same as wired capabilities.
11. **The test roots are split without a config.** `tests/` and `capabilities/tests/`, with no `testpaths` in `pytest.ini`, so a bare `pytest` collects scratch directories.
12. **About 45 untracked scratch directories at the root** (`.pytest_tmp_*`, `.director_verify_*`, `.worktrees/`, logs). They are not in git but dominate any directory listing.

## B. What belongs together

- **Gates:** KillSwitch, AutonomyDial, ScopeGuard with path_containment, AuditLog, RecoveryAuthorizer with guards.
- **Orchestration:** `mission_runner`, `route_entrypoint`, `bootstrap`, `plan_safety`, `tool_registry`, `identity`.
- **Persistence:** `idempotency`, `campaign_state`, `persistent_*`, `reconciliation_sweep`, plus the SQLite open helper that doesn't exist yet (DUP-002).
- **Effectors:** `codex_cli_dispatcher`, `recovery_executor`.
- **Pipeline (A0-A5), one unit, governed:** `decision_ledger`, `objective_selector`, `planner`, `executor`, `a5_gate`, `coordinator`, `continuous_cycle`, `eligibility_streak`, `campaign_registration`, `objection`, `event_*`, `evidence`, `observation_sources`, `resource_kind_constraint`.
- **Product:** `capabilities/*`, split into wired and experimental.
- **Ops:** runbook, systemd units, polkit rule, audit harness.
- **Docs:** architecture contracts, capability specs, history.
- **Governance:** FINDINGS, HANDOVER, campaigns, `.campaign`, council requests, review index.

## C. Proposed future structure

### Stage I -- docs and ops only (no Python import changes). Recommended first.

```
jarvis-h0/
  README.md                 NEW  onboarding: what this is, where to look, how to run tests
  CLAUDE.md                 stays (AI-assistant guidance)
  HANDOVER.md               stays (authoritative, append-only; see note below)
  FINDINGS.md               stays
  pytest.ini                stays (+ testpaths = tests capabilities/tests)
  core/ security/ infrastructure/ capabilities/ tools/ tests/   UNCHANGED in Stage I
  ops/
    HARDWARE_RUNBOOK.md     from root
    systemd/                NEW  jarvis.service, jarvis-reconciliation-sweep.{service,timer}
                                 (extracted verbatim from the runbook text)
    polkit/                 from campaigns/H0-recovery-privilege/policy/
    audit.sh                from root
  docs/
    architecture/           ORCHESTRATION_BOUNDARY.md, A5_CONTRACT.md, GOVERNANCE_MAP.md
    specs/capabilities/     C2-CODEEXEC-1.0.md ... C12A-VIDEO-1.0.md (8 files)
    history/                every dated root report, VERIFICATION*.md, MASTER_PROMPT.md,
                            NOT_DONE_YET.md, SESSION_HANDOFF_*, CAMPAIGN_*, CERTIFICATION_*,
                            FABLE_*, COUNCIL_REVIEW_*, CLAUDE_ARCHITECTURAL_JUDGMENT_*,
                            TRANCHE_1_REPORT.md, TRUTH_FIRST_*, P6_*, REVIEW_REMEDIATION_*
  governance/
    campaigns/              from campaigns/ (+ the currently-untracked campaign folders, once tracked)
    evidence/               from .campaign/
    council-requests/       from council-requests/ (once tracked)
    REVIEW_INDEX.md, REMEDIATION_STATE.md
```

A note on `HANDOVER.md`: keep it append-only, in place, because many records cite `HANDOVER.md:<line>`. In future, add a short `docs/STATE.md` or README "current state" pointer to the latest SS section, rather than splitting the file. Splitting would break every existing line citation.

### Stage II -- code (import-changing). Long-term, Council-governed, optional.

```
  jarvis/kernel/gates/          safety, autonomy, scope_guard, path_containment, audit_log,
                                recovery_authorization, guards
  jarvis/kernel/orchestration/  mission_runner, route_entrypoint, bootstrap, plan_safety,
                                tool_registry, identity
  jarvis/kernel/persistence/    idempotency, campaign_state, persistent_*, reconciliation_sweep,
                                (+ one shared sqlite helper, DUP-002)
  jarvis/kernel/effectors/      codex_cli_dispatcher, recovery_executor
  jarvis/kernel/policy/         protected_state_registry (decoupled from mission_runner, B-2)
  jarvis/pipeline/              the A0-A5 modules, unchanged internally
  jarvis/capabilities/          wired capabilities
  jarvis/capabilities/experimental/   the 6 MMI modules with no caller (DEAD-002)
  tests/unit/  tests/integration/  tests/workers/  tests/capabilities/
```

Why Stage II is separate and risky:
- **Protected paths are hard-coded.** Every kernel path appears in `FORBIDDEN_RELATIVE`, `protected_state_registry`, the runbook's root-ownership loop, the systemd `ExecStart` lines (`-m core.reconciliation_sweep`), the CLAUDE.md commands, the `/route` skill (`python -m core.route_entrypoint`), the test worker path constants, and hundreds of `HANDOVER.md:line` and `file:line` citations. Moving a protected file is itself a governance change: Layer 1 root ownership has to be re-established at the new path.
- **Some tests enforce paths.** The A2 dependency test pins what `core/planner.py` may import, and the registry lockstep test pins exact paths.

## D. Migration matrix

See `migration-matrix.md`.

## Future migration plan (record only; do not perform)

1. Clarify ownership. Add a README and a `docs/STATE.md` pointer, and add `testpaths` to `pytest.ini`. Low risk; Worker-implementable after Council approval.
2. Track the untracked governance folders (GX-001). This needs a Human Principal decision.
3. Stage I document moves, in batches (history, then specs, then architecture), each with a link-fix pass.
4. Ops extraction: turn the systemd units into real files and move the polkit rule into `ops/`. Fix DRIFT-003 and DRIFT-004 in the same pass.
5. Close the small code-quality items that don't move files: DRIFT-001, DUP-003, DUP-004 and DEAD-001.
6. Only if Council authorizes: Stage II, one subsystem at a time, starting with the non-protected pipeline and capabilities and ending with the protected kernel. Each step needs full-suite, Independent Review and Council, plus redone OS ownership.
7. Only after a full-reachability re-audit: remove confirmed dead code.

## Optimization rationale (29 objectives)

- **Discoverability, onboarding, and the active-vs-historical split:** the README, `docs/history/`, and a clean root.
- **Runtime vs tooling:** `ops/`, with tools kept separate.
- **Obvious trust boundaries:** `kernel/gates` and `kernel/effectors` in Stage II; the ScopeGuard-protected set becomes a directory, not a scattered list.
- **Minimal duplication:** DUP-001/002/003 as named, separate CRs.
- **Clear entry points:** the systemd files under `ops/systemd/` plus a README "how things start" section, copying ENTRY_POINTS.md.
- **Every recommendation keeps line-citation stability for governance records.** That's why HANDOVER stays put and Stage I moves only documents.
