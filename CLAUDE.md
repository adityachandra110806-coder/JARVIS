# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

JARVIS H0 (Hardening Phase 0) is a **safety kernel** for an autonomous infrastructure-recovery daemon. It is not a standalone application — it is the remediation layer for a Phase 4 build, delivering OS-enforced safety gates that prevent autonomous systems from causing uncontrolled harm.

This repo uses **Python 3.12**. The H0 kernel (`core/`, `security/`, `infrastructure/`) uses the **standard library only** (with pytest for testing); `capabilities/requirements.txt` lists Pillow, opencv-python-headless, numpy, and playwright, scoped to the capabilities layer.

On top of the kernel sits the **platform layer** (`jarvis_platform/`, see "Platform Layer" below): the daemon, local API, planner providers, mission engine and tools. It is the only daemon entry point (`python -m jarvis_platform daemon --api`), it reaches execution only through the kernel gates, and it may use third-party packages (`jarvis_platform/requirements.txt`; 14 of its 16 lines are still `PIN PENDING`). It is built and tested, **not deployed and not certified**.

## Repository Layout (five numbered sections since 2026-11-26, plus `apps/`, `deploy/` and `.github/`)

| Folder | Contents |
|---|---|
| `01-CORE-ENGINE/` | All code and its governance records: `core/`, `security/`, `infrastructure/`, `capabilities/`, `jarvis_platform/` (platform layer), `tests/` (kernel tests, with the platform's under `tests/platform/`), `tools/`, `configs/`, `campaigns/`, `.campaign/`, `deploy/` (byte-exact extracts of the runbook's unit and env blocks, plus `cp0708/`), the governed `pytest.ini`, `audit.sh`. This folder's contents are what gets deployed as `JARVIS_APP` (`/srv/jarvis/app`). |
| `02-DOCUMENTATION/` | The former root `.md` files: `01-contracts/` (A5_CONTRACT, ORCHESTRATION_BOUNDARY), `02-capabilities/` (C*-1.0 specs), `03-governance/` (GOVERNANCE_MAP, HARDWARE_RUNBOOK, MASTER_PROMPT, NOT_DONE_YET, VERIFICATION*), `04-reports-and-reviews/` (FINDINGS, HANDOVER, REVIEW_INDEX, campaign/certification/session reports), `05-council-requests/`, `06-volume-i-specs/` |
| `03-WORKSPACE-AND-SCRATCH/` | Local only (git-ignored except README) |
| `04-AUDIT-AND-VERIFICATION/` | 2026-09-25/26 repository-audit products (historical, pre-layout paths) |
| `05-BACKUP-ARCHIVES/` | Local only (git-ignored except README) |
| `apps/` | Clients of the local API, none of them deployed: `contract/` (`api-contract.json`, checked by `tests/platform/api/test_api_contract_p7.py`), `desktop/` (Tauri app), `phone/` (static page the API serves at `/phone`). On the roadmap freeze list (Owner Decision 42). |
| `deploy/` | Host-side drafts that are **outside** the deployed `JARVIS_APP` tree: `systemd/` (`jarvis-platform.service`, `jarvis-platform-compose.service`), `env/` (`jarvis-platform.env.example`), `wsl/` (WSL2 setup scripts), `nightshift/` (Night Shift host scripts, units and `OWNER-CHECKLIST.md`), `sandbox/` (the sandbox image `Dockerfile` and its README), `check/` (enforcement check), `compose/` (Postgres/Redis/MinIO/monitoring, not used by the daemon), `installer/` (desktop-app installer build script). Nothing here has been run on a real host. |
| `.github/` | CI workflow: the default hermetic `pytest -q` on pull requests and pushes to master |

**All code paths in this file (`core/...`, `security/...`, `tests/...`, `configs/...`, `campaigns/...`) are relative to `01-CORE-ENGINE/`.** A bare document name (`HANDOVER.md`, `FINDINGS.md`, `HARDWARE_RUNBOOK.md`, ...) in this file or in code comments means that document's file in `02-DOCUMENTATION/`; citations were not rewritten when the files moved. `CLAUDE.md`, `README.md`, `CONTRIBUTING.md` and a root `pytest.ini` stay at the repository root. Do not confuse the two deploy folders: `01-CORE-ENGINE/deploy/` mirrors the runbook (`tests/test_deploy_runbook_sync.py` fails on a one-byte difference; change the runbook block and the mirror together), while root `deploy/` holds the platform's own drafts (one of them, `deploy/systemd/jarvis-platform.service`, is the daemon unit of record, and the runbook's Stage 9 block must equal it byte for byte; same test).

## Commands

```bash
# Run hermetic tests (default — excludes live/network tests). From the repo
# root, plain `pytest -q` works (root pytest.ini sets pythonpath). From inside
# 01-CORE-ENGINE/ use `python -m pytest -q` (the governed pytest.ini sets no
# pythonpath, same as before the layout change). To run specific test files,
# do it from 01-CORE-ENGINE/ (`python -m pytest -q tests/test_h0.py`): naming
# 01-CORE-ENGINE/... paths from the root makes pytest pick the governed ini.
pytest -q

# Run live tests only (requires external services)
pytest -q -m live

# Run full suite (overrides addopts)
pytest -m ""

# The python -m commands below run from 01-CORE-ENGINE/
cd 01-CORE-ENGINE

# Run with coverage (needs: pip install pytest-cov)
python -m pytest --cov=core

# Preflight check (go/no-go gate before daemon start). The CLI knows two words:
# `status` and `preflight`. Any other word (a typo included) is NOT a usage
# error today: it runs preflight (audit item D12; kernel file, not changed).
python -m core.bootstrap preflight

# Check halt + autonomy state
python -m core.bootstrap status

# Platform daemon (the only daemon entry point). Needs JARVIS_PLANNER_PROVIDER
# = claude | ollama | fake. Exit codes: 0 ok, 1 failed, 2 strict preflight
# refused, 3 halted, 64 usage, 78 configuration error. There is no bypass flag.
python -m jarvis_platform daemon --api   # loop + local API on 127.0.0.1:8765
python -m jarvis_platform status         # last state snapshot, incl. preflight_blockers
python -m jarvis_platform once           # start, one tick, stop
python -m jarvis_platform api            # standalone API (same halt check + preflight)

# Night Shift task intake (see "Night Shift" below). These work on the queue DB
# in JARVIS_DATA; they start nothing and contact no daemon.
python -m jarvis_platform submit "<goal>" --repo <path> [--max-minutes N] [--max-cost X] [--max-steps N]
python -m jarvis_platform list           # id, state, actor, repo, goal (tab-separated)
python -m jarvis_platform cancel <id>    # only a task that has not started; a RUNNING task needs the halt
python -m jarvis_platform report <id>    # the Morning Report (Markdown) for one task
python -m jarvis_platform.report <id> --verify   # re-derive the saved report from the records;
                                         # exit 0 all lines match, 1 MISMATCH, 2 no record, 64 usage

# Scan for shell injection paths (AST taint trace)
# exit 0 clean, 1 CRITICAL (wins even if incomplete), 2 usage/invalid root,
# 3 incomplete scan without CRITICAL; any non-zero exit is a stop (HARDWARE_RUNBOOK.md Stage 7)
python -m tools.interpreter_trace .
```

## Architecture

### The Five Safety Gates

The H0 modules implement five cooperating subsystems. All are **fail-closed**: any read error, missing file, or permission failure causes the gate to report HALT/DENIED, never to continue.

1. **KillSwitch** (`core/safety.py`, `core/safety_binding.py`; B6 / CP-07/08) — Halt sources OR-ed together: the protected halt file, the safety DB, the **witness** (a second durable record in the safety store, compared with the DB by epoch), the process latch, and a `FAIL_CLOSED` source for anything that cannot be verified (binding unavailable, enrollment pending, DB or witness unreadable, epochs differ, HALT unverifiable). No `arm()` API — only `trip()`.
   - `trip()` latches the process first, then writes both durable sinks (witness and DB). It returns a `TripResult` only when both are confirmed; otherwise it raises `TripPersistenceError` (`NO_DURABLE_HALT_CONFIRMED` or `HALT_PERSIST_DEGRADED`) with the process **still latched**.
   - The switch is bound to a root-owned manifest at the fixed anchor `/etc/jarvis` (`safety-manifest.json`: installation id, DB, witness, halt path, daemon uid, store gid, mount policy). The store lives in `/srv/jarvis/safety`. Enrollment is `HARDWARE_RUNBOOK.md` Stage 5b, done by root.
   - Without that provisioning the binding cannot be verified, so the switch reads **halted** from construction. This is the case on every Windows host and on any Linux host that has not done Stage 5b (Owner Decision 33: no production bypass). Tests and the simulation use the TEST-ONLY emulation in `tests/platform/_b6_test_binding.py`.
   - Real OS enforcement needs the root-owned `/etc/jarvis/HALT` on the host; see F-006 for the limits of the enforcement report.

2. **AutonomyDial** (`core/autonomy.py`) — Four levels: `OBSERVE → PROPOSE → APPROVE_TO_ACT → ACT_AND_REPORT`. Daemon can **lower** autonomy freely; raising requires `operator=True`. Tier 3 actions (deploy, delete, critical) never run unattended regardless of level.

3. **ScopeGuard** (`security/scope_guard.py`) — Three-layer write protection:
   - Layer 1 (real): OS file ownership — governance files owned by root
   - Layer 2 (strong): `realpath()` validation catches symlink escape and traversal via the shared, protected `security/path_containment.py` primitive (component-aware and extended-length-prefix aware); each call site retains its own containment-vs-exclusion policy.
   - Layer 3 (advisory): command-line pattern scanning
   - `check_path()` has no override parameter — blocks are unconditional.

4. **AuditLog** (`core/audit_log.py`) — SHA-256 hash-chained rows with a watermark table that detects row deletion. Four phases per action: `INTENT → AUTHORIZATION → APPROVAL → OUTCOME`. Statuses: `NOT_ATTEMPTED`, `UNKNOWN` (intent without outcome, indicates crash mid-action), `SUCCEEDED`, `FAILED`, `DENIED`.

5. **RecoveryAuthorizer + BlastRadius** (`core/recovery_authorization.py`, `infrastructure/guards.py`) — Services pre-authorized via the `JARVIS_AUTORECOVER_SERVICES` environment variable, read once at bootstrap (root-controlled, since only root sets the daemon's environment). `RecoveryAuthorizer.from_config()` supports loading from a `configs/services.yaml`-style dict but has no production caller today — no such file exists in this repo; do not assume one does. Permanent deny list in code (audit, auth, database, vault, JARVIS itself). Four blast-radius axes: WIDTH, DEPTH, TIME, CLASS. Circuit-breaker transitions: `CLOSED → OPEN → HALF_OPEN`.

`core/mission_runner.py`'s `MissionRunner` is the real production gate-enforcement chokepoint: it calls the five safety gates in sequence for each dispatched step. `core/route_entrypoint.py` is the production subprocess entrypoint used by `/route`; it constructs `MissionRunner` and invokes `run_step()`, enforcing dispatch through the existing gate implementations. Every `service`-bearing step is routed unconditionally to an injected `recovery_dispatcher(action, service)`, never to the ordinary `dispatcher`; recovery steps are refused if none is injected (CR-3, commit `4fae60e`).

### Supporting Modules

- **Identity** (`core/identity.py`): Crockford base32 IDs (0–9, A–Z minus I/L/O/U, uppercase). Three validation modes: `STRICT` (write path), `LEGACY` (read path during migration), `SEALED` (post-migration). Use `audit_ids()` to census legacy IDs without modifying them.

- **PlanSafety** (`core/plan_safety.py`): Validates LLM-generated plans before execution. Proves DAG acyclicity, bounded depth (max 15), max 25 steps, max 3 high-risk steps. Lessons injected from an allowlisted strategy enum — never free text — to prevent prompt injection via learned observations.

- **Bootstrap** (`core/bootstrap.py`): Initializes all five gates from environment variables. Reports enforcement status as `ENFORCED` (OS enforced) vs. `ADVISORY` (Python-only, bypassed by a sophisticated attacker).

- **InterpreterTrace** (`tools/interpreter_trace.py`): AST-based taint tracing — detects if model-chosen values can reach `subprocess`, `eval`, `exec`, SQL, filesystem, or deserialization. Reports `CRITICAL` and `HIGH` findings.

### A0–A5 Mission-Authorization Pipeline (built and reviewed, not activated)

Beyond the five H0 gates, this repository also contains a separately-governed mission-authorization pipeline (`core/decision_ledger.py` [A0] → `core/objective_selector.py` [A1] → `core/a5_gate.py` [A5 eligibility] → `core/planner.py` [A2] → `core/executor.py` [A3] → `core/coordinator.py` [sequencing]), plus supporting durable-state modules (`core/campaign_state.py`, `core/campaign_registration.py`, `core/reconciliation_sweep.py`, `core/eligibility_streak.py`, `core/persistent_recovery_authorizer.py`). Each was implemented and independently adversarially reviewed under a distinct governance record in `campaigns/` (design docs as `G0-design*.md`, independent reviews as `G1-review*.md`, e.g. `campaigns/A5-continuous-cycle/`).

A2 (`core/planner.py`) enforces `core.plan_safety` caps through one shared check; the high-risk cap counts only policy-classified means (recorded tier >= 3 in `core/tool_registry.py`, a set the envelope may widen but not narrow), and undeclared tiers are not thereby classified safe or authorized. A2 uses `DecisionLedger.commit_exclusive()` for at most one authoritative plan per `planning_id`; exclusivity binds only cooperating `commit_exclusive()` callers, not the ledger's ordinary `commit()`.

**This pipeline exists as reviewed, tested, merged code — it is not an active autonomous system.** `core/continuous_cycle.py`'s own docstring states this explicitly: *"A5 §6 Continuous-Cycle Driver: IMPLEMENTATION AUTHORIZED. A5 overall: PARTIALLY AUTHORIZED — §6 ONLY."* Full A5 activation, AUTHORITY-stage redesign, planner-outcome mapping, and the event-class taxonomy's connection to this pipeline all remain separately, not-yet-authorized decisions — implementation existence is not operational authorization. See `HANDOVER.md` and the relevant `campaigns/*/` subdirectory for the full governance record of any specific module before modifying it.

### Product Capabilities Layer (`capabilities/`)

A separate "Product Tier-1" campaign (dated 2026-08-21) added ~16 numbered capability modules under `capabilities/` (documents, image/video understanding, voice, scheduling, smart-home, security-assistant, messaging, cross-device sync, deployment, reflection, research, product memory, and a `LocalDispatcher`/`demo_harness` pair reaching real execution through the H0 gate sequence without depending on the Codex CLI dispatcher). Each module follows the same honest-disclosure convention as the rest of this repository: unavailable hardware/credentials (no microphone, no vision-model API key, no smart-home hub, no authenticated WhatsApp session, etc.) are recorded as real, named gaps rather than simulated or assumed away.

### Platform Layer (`jarvis_platform/`)

The platform is the runnable body around the kernel. It never executes a tool itself: every step goes Mission Engine → `core.mission_runner.MissionRunner` (the five gates) → `ToolDispatcher`.

- **Entry point** (`jarvis_platform/__main__.py`): `daemon [--api] | status | once | api`. `build_daemon()` takes no preflight or strictness argument; an unknown flag is exit 64. The daemon's strict preflight is `core.bootstrap.Runtime.preflight()`: any blocker refuses the start (exit 2), a halt refuses it (exit 3). When a start is refused or halted, the state snapshot and `/api/state` list the real preflight blockers.
- **Preflight replacement is test/sim only.** `JarvisDaemon(preflight=...)` / `daemon._preflight` is in-process dependency injection with no CLI flag or environment variable. When it is used, the lifecycle audit row says `PREFLIGHT WAIVER (test/sim only)` and names the replacement instead of "strict preflight passed".
- **Local API** (`jarvis_platform/api/server.py`): `http.server` + SSE on `127.0.0.1:8765`, token in `JARVIS_DATA/api_token`. No un-halt route and no autonomy raise. LAN binding is refused until HTTPS exists (`JARVIS_API_BIND_LAN`). `POST /api/halt` answers 200 with `durable: false` and a warning when the durable halt could not be confirmed (the process is still latched); `/api/autonomy` answers 503 `autonomy store unavailable` when the dial is missing. The contract is `apps/contract/api-contract.json`.
- **Planner** (`jarvis_platform/planner/`): `JARVIS_PLANNER_PROVIDER` selects `claude`, `ollama` or `fake` (`planner/factory.py`); any other value is exit 78. `fake` calls no model and returns a fixed plan unrelated to the goal. Plans are checked by `core.plan_safety` and against the real tool catalog. The live providers have not been exercised against a real model.
- **Tier 3 stays denied**: no approver is wired (F-102), so tier-3 steps end "no approver configured; absence is not consent". The approval broker (`jarvis_platform/approval/`) is built, not wired.
- **Objection log**: the platform daemon builds a real `core.objection.ObjectionLog`, ON by default (`JARVIS_OBJECTION_LOG=0` turns it off, visibly). The kernel `Runtime` still builds none (F-002).
- **Present but not production-wired or not validated on real services**: Redis bus (`bus/redis_bus.py`; the daemon uses the in-process `InMemoryBus`), Postgres memory store (`memory/pg_store.py`; the daemon uses SQLite), `infra/` (Postgres/Redis/MinIO config), the World Model (`world/`; fed only by missions, the scheduler and daemon health), ambient presence, voice, smart home, messaging and sync tools. The in-process tool containment is **app-level, best-effort, not a boundary**. A container sandbox runner exists (`jarvis_platform/sandbox/`, see "Night Shift") but has never run against a real engine.
- **Simulation** (`jarvis_platform/sim/`): every scenario is SIMULATED on a developer host with the host-OS preflight blockers waived in-process; it is evidence for wiring, not for enforcement.
- **Runtime host: WSL2.** On the owner's laptop the daemon and the kernel run inside a dedicated WSL2 Ubuntu 24.04 distro (`jarvis-kernel`), where B6 is verifiable; Windows apps talk to it over `127.0.0.1:8765` with the token (Owner Decisions 33, 34 and 40; the sandbox will target Docker Engine or Podman inside WSL2). The scripts are in `deploy/wsl/` and **have not been run**: virtualization is not yet enabled on that laptop. Natively on Windows the daemon always refuses to start (halted, see KillSwitch).

### Night Shift (roadmap M1; built and unit-tested on Windows, **not run on a host**)

Night Shift is one bounded job: the owner queues a goal against one repository, the daemon works on it unattended inside limits the model cannot change, and the owner reads a report in the morning that can be re-checked against the records. Owner Decisions 39 to 45 (second-person check pending). Nothing below has run on Linux, against a real container engine, or under systemd; the acceptance criteria AC1 to AC8 are **not met** until `deploy/nightshift/run-acceptance.sh` passes on the real host.

- **Commands** (`jarvis_platform/daemon/intake.py`; see "Commands"): `submit`, `list`, `cancel`, `report`. Exit codes are the platform's (0 ok, 1 failed, 2 refused, 3 halted, 64 usage, 78 configuration). `submit` prints the task id on its last stdout line, is refused while JARVIS is halted (exit 3), and changes nothing when the audit row cannot be written. `cancel` removes only a task that has not started; running work is stopped with the halt. The same operations exist on the local API, token-protected and audited with the actor: `POST /api/tasks`, `GET /api/tasks`, `GET /api/tasks/<id>`, `POST /api/tasks/<id>/cancel`.
- **Morning Report** (`jarvis_platform/report/morning.py`): `python -m jarvis_platform.report <id> [--out FILE] [--verify] [--report FILE] [--data-dir DIR]`. It reads the mission, queue and audit databases read-only. Every factual line is tagged `VERIFIED` (a rendering of a stored value) or `NOT RECORDED` (no record holds it; never guessed); text the model wrote is confined to a `MODEL-EXPLAINED` block and is never tagged VERIFIED. `--verify` re-derives the whole report and prints one `MISMATCH:` line per difference (exit 1); a missing saved report is itself a mismatch. Secrets are pattern-redacted at write time and again at render time; redaction is pattern-based, so it is best-effort.
- **Approved repositories.** A task names its repository with `--repo`. Give JARVIS its own clone (the checklist uses `/srv/jarvis/data/repos/<name>`), never the only copy and never JARVIS's own trees (`JARVIS_APP`, `JARVIS_HOME`, `JARVIS_DATA`). <!-- LEAD: adjust after m1/safety-hardening merges --> At the commit this section was written against (`c488431`) intake accepted **any existing directory**; the approved-repository registry / deny list is a Phase 4 safety-hardening change. Until it is merged and you have read its rules, the approval is the owner's discipline, not an enforced control. The nightly script reads its one approved repository from the root-owned `/etc/jarvis/nightshift.conf`.
- **Repository isolation** (`jarvis_platform/workspace/isolation.py`): the task works in a linked git worktree under `JARVIS_DATA/task_worktrees/` on a new branch `jarvis/night/<task id>`. Objects and that branch are written into the clone's `.git`; its HEAD, index, working files, config and hooks must stay unchanged (checked by `original_fingerprint`, AC3). Inside a task, git is limited to status/log/diff/add/commit; `push` is refused at every tier.
- **Budgets** (`jarvis_platform/budget/guard.py`): durable (SQLite in `JARVIS_DATA`), enforced outside the model, which never sees the limits. Five limits: wall-clock minutes, retries, steps, tokens, cost in USD. Built-in defaults 45 min / 2 retries / 50 steps / 100,000 tokens / $2.00, from `JARVIS_BUDGET_{MINUTES,RETRIES,STEPS,TOKENS,COST_USD}`; each is clamped to a ceiling from `JARVIS_BUDGET_MAX_*` (built-in 480 min / 10 / 200 / 2,000,000 / $20.00). `submit --max-minutes/--max-cost/--max-steps` set a task's own limits within those ceilings. A limit hit ends the task FAILED with `BUDGET_EXCEEDED:<limit>`; a guard error also ends it FAILED (fail closed). Skipped steps count toward the step budget. Token and cost figures come from what the provider reports; set a spend cap on the API key as well, because that cap holds even if JARVIS is wrong.
- **Sandbox** (`jarvis_platform/sandbox/`, image in `deploy/sandbox/`): code and test runs in a registered task workspace go into a container with no network, a read-only root, all capabilities dropped, `no-new-privileges`, pid/memory/cpu limits, one read-write mount (the task worktree) and `.git` mounted read-only. No engine, a stopped engine or a missing image is a **refusal**, never a fall-back to the host. Requirements: Docker Engine or Podman **inside** the WSL2 distro (not Docker Desktop), **rootless** and run as the daemon account, the `jarvis-sandbox:py312` image built from a digest-pinned base (`python:3.12-slim` pinned to its image index digest and sandbox pytest and its dependencies hash-locked on 2026-12-11 on `m1/pin-sandbox-base` and `m1/host-pins`. Review of the revised branch is pending. The host build is unverified.), and `python -m pytest -q -m requires_docker tests/test_sandbox_validation_docker.py` passing, not skipping, on that host. Settings: `JARVIS_SANDBOX_ENGINE`, `JARVIS_SANDBOX_IMAGE`, `JARVIS_SANDBOX_MEMORY`, `JARVIS_SANDBOX_CPUS`, `JARVIS_SANDBOX_PIDS`; no variable opens the network or relaxes a flag. The image holds Python and pytest only, so a repository whose tests need other packages fails inside it (known gap).
- **Sandboxed test-run class** (Decision 41; `jarvis_platform/permissions/sandboxed_test_run.py`): a step whose argv starts with exactly `python -m pytest`, `pytest`, `npm test`, `npm run test`, `go test` or `cargo test`, that runs through the container runner with the network off, in the bound task worktree, is pre-authorized at `APPROVE_TO_ACT` and above. The same argv with no sandbox runner is DENIED. Every other tier-3 step is unchanged: no approver is wired, so it is denied.
- **Rootful engine = ADVISORY.** The container confines model-written code, not the daemon. If the daemon account can reach a rootful engine (the `docker` group, or a rootful socket) it is root-equivalent on that host and could remove the root-owned HALT, so the kill switch and ScopeGuard are ADVISORY there whatever the ownership checks say. `jarvis_platform.sandbox.engine_enforcement_report()` returns `ROOTLESS`, `ADVISORY`, `UNVERIFIED` (an engine that cannot be verified rootless, treated as rootful) or `NO_ENGINE`. It is a report, not a control. <!-- LEAD: adjust after m1/safety-hardening merges --> At `c488431` the daemon logs it at start but `core.bootstrap` preflight did not yet call it, so the `ENFORCED` labels were not downgraded automatically.
- **Unit hardening vs rootless engine (UNVERIFIED, needs a Gate-B VM test).** The unit of record sets `NoNewPrivileges`, `RestrictNamespaces`, `ProtectHome` and `PrivateDevices`. A rootless engine needs user namespaces, setuid `newuidmap`/`newgidmap` and storage under a home directory, so an engine started by the daemon will very likely fail under that unit. The drafted answer is a separate engine service (`deploy/nightshift/jarvis-rootless-docker.service`, socket `/run/jarvis-docker/docker.sock`); whether the daemon can use that socket from inside its unit is untested, and the Podman path is probably blocked. The unit is not to be loosened to make an engine work.
- **Halt** (`jarvis_platform/daemon/procs.py`): a halt watcher reads the kill switch at most 1 s apart and, on a halt, kills every tracked process tree (Windows Job Object; POSIX process group) and the task's containers, then writes one audit row. It only reads the switch and fails closed; if it cannot start, the daemon refuses to run. Label: best-effort, not a boundary (a POSIX child that leaves its process group survives; if the daemon itself is killed on POSIX the trees live until systemd kills the control group or the next start reaps them). The POSIX paths are written, not run.
- **Wiring status.** <!-- LEAD: adjust after m1/wiring merges --> At `c488431` the parts above were merged but not all connected: nothing registered a task workspace with the sandbox router or bound a task for the sandboxed test run (so that tool refused every run, the intended fail-closed state), sandboxed runs were not registered with the process registry, and the mission-end diff was not stored. Connecting them is the Phase 4 wiring change; read its record before assuming an end-to-end night works.
- **Task key.** <!-- LEAD: adjust after m1/wiring merges --> The owner-facing key is the queue task id that `submit` prints; `list`, `cancel`, `report` and the worktree branch use it. Every per-task record (worktree, budget rows, process and container registration with the label `jarvis.task=<task id>`, step evidence, the report) is meant to hang off one unified task key. Before the Phase 4 wiring change three internal keys were in use (the workspace scope's task id with a `-rN` retry suffix, the process registry's mission id, and the budget guard's task id); that change defines the single key and its exact form. When reading older records, expect both a task id and a mission id.
- **Honest labels.** Use exactly these and no stronger: the in-process guard is "best-effort, NOT a security sandbox"; the container is "sandbox-enforced (tested config)", and only after the `requires_docker` validation passes on that host; never "OS-enforced" for either. Host scripts and units are "UNVERIFIED-ON-HOST" until run. A skipped test is not a passed test. Report lines are VERIFIED / NOT RECORDED / MODEL-EXPLAINED as above.
- **Enforcement level per claim** (audit item D14; older `BUILD-NOTES.md` / `VERIFY-FIXES-P7.md` files under `jarvis_platform/` predate these labels, so read "isolation: done" there as app-level only):

  | Control | Level | Evidence today |
  |---|---|---|
  | Kernel gates (halt, autonomy, scope, audit, recovery) | OS-enforced only on a provisioned Linux host with root-owned files and B6 enrollment; elsewhere ADVISORY | hermetic tests; one Gate-B VM pass; no production host |
  | In-process tool containment (`tools/_containment_boot.py`) | app-level, best-effort, not a boundary | unit tests on Windows; a focus run on a Linux clone |
  | Container sandbox | sandbox-enforced (tested config) once validated on the host; not OS-enforced | flag set unit-tested; 26 `requires_docker` tests have only ever skipped |
  | Budgets, repository isolation, report verification | app-level controls inside the daemon process | unit tests on Windows |
  | Root-owned HALT with a rootful engine reachable | ADVISORY | by design; reported by `engine_enforcement_report()` |

- **Where to start on the host:** `deploy/nightshift/OWNER-CHECKLIST.md` (11 ordered owner steps, each UNVERIFIED-ON-HOST). Two blockers no script removes: B6 enrollment (runbook Stage 5b) and F-093/F-094. No script there removes HALT, raises autonomy or enables the daemon.

### Key Design Principles

- **Asymmetric permissions**: Daemon can only lower autonomy and trip the kill switch. Raising autonomy or arming requires an operator.
- **OS-enforced, not Python-enforced**: Governance files are root-owned; Python checks are defense-in-depth, not the primary boundary.
- **Staged autonomy**: Capability growth (which tools are available) is separate from autonomy growth (how autonomous the daemon is).
- **Pre-authorized, write-protected service list**: JARVIS cannot add itself to the recovery list.

## Environment

Runtime configuration via `/etc/jarvis/jarvis.env` (set by root):

```
JARVIS_HOME, JARVIS_APP, JARVIS_WORKSPACE, JARVIS_DATA
JARVIS_HALT_FILE, JARVIS_SAFETY_DB, JARVIS_AUTONOMY_DB, JARVIS_AUDIT_DB
JARVIS_AUTORECOVER_SERVICES, JARVIS_BLAST_WIDTH, JARVIS_BLAST_TOTAL
JARVIS_PLANNER_PROVIDER
JARVIS_CODEX_BIN, JARVIS_SYSTEMCTL_BIN
```

- **`JARVIS_PLANNER_PROVIDER` is read** by the platform (`jarvis_platform/planner/factory.py`, `jarvis_platform/__main__.py`): `claude`, `ollama` or `fake`; unset or anything else is a configuration error (exit 78). The kernel itself does not read it. The runbook's Stage 5 sets `fake`.
- **`JARVIS_CODEX_BIN` and `JARVIS_SYSTEMCTL_BIN` are required by preflight.** `core.bootstrap.Runtime` binds both through `security/exec_verify.py`: each must be an absolute path to a regular file that is root-owned and not group/world-writable, reached through root-owned, non-writable directories, on POSIX. If either is unset or fails, preflight reports the blocker `executable configuration: <code>` and the daemon refuses to start. **No runbook stage, env template or unit sets them today** (known gap, 2026-12-10 audit H19), so a host built from the runbook as written still fails preflight.
- `JARVIS_WORKSPACE` is `/srv/jarvis/app/workspace` in the runbook and the units; `core.bootstrap`'s own default (`$JARVIS_HOME/workspace`) differs and applies only when the variable is unset.
- Platform variables, read only by `jarvis_platform/`: `JARVIS_API_PORT`, `JARVIS_API_BIND_LAN` (refused), `JARVIS_APPROVAL_SOCKET`, `JARVIS_APPROVAL_OPERATOR_SOCKET`, `JARVIS_OBJECTION_LOG`, `JARVIS_CLAUDE_MODEL`, `JARVIS_OLLAMA_MODEL`, `JARVIS_OLLAMA_URL`, `ANTHROPIC_API_KEY`. The platform unit also loads the optional `/etc/jarvis/jarvis-platform.env` after `jarvis.env`.
- Night Shift variables (platform only, set by root, never taken from a step or the model): `JARVIS_BUDGET_{MINUTES,RETRIES,STEPS,TOKENS,COST_USD}` and their ceilings `JARVIS_BUDGET_MAX_*`; `JARVIS_SANDBOX_ENGINE` (`auto`, `docker`, `podman`, `none`), `JARVIS_SANDBOX_IMAGE`, `JARVIS_SANDBOX_MEMORY`, `JARVIS_SANDBOX_CPUS`, `JARVIS_SANDBOX_PIDS`. The host scripts add `/etc/jarvis/jarvis-sandbox.env`, `/etc/jarvis/jarvis-sandbox-image.env` and a root-only `/etc/jarvis/jarvis-secrets.env` through the drop-in `deploy/nightshift/20-nightshift.conf` (optional `EnvironmentFile=` lines only), and the nightly script reads the root-owned `/etc/jarvis/nightshift.conf`.

Databases are SQLite3. The audit and autonomy DBs are at `/srv/jarvis/data/jarvis_*.db`; under B6 the safety DB and its witness are in `/srv/jarvis/safety/` (the runbook's Stage 5 value; `core.bootstrap`'s default when the variable is unset is still the data directory). The platform keeps its own SQLite files (`platform_*.db`) in `JARVIS_DATA`.

Target OS is Ubuntu 24.04 LTS; the daemon runs as an unprivileged systemd service. On the owner's laptop that Ubuntu is a WSL2 distro (Owner Decisions 33/34/40, see "Platform Layer").

## Testing

- `tests/test_h0.py` — unit tests for `KillSwitch`/`AutonomyDial`/`ScopeGuard`/`AuditLog`; the
  fifth gate (`RecoveryAuthorizer`/`BlastRadius`) is tested elsewhere (`tests/test_a4_recovery_integration.py`,
  `tests/test_mission_runner.py`, `tests/test_persistent_recovery_authorizer.py`, and others)
- `tests/test_patch.py` — integration tests
- `tests/platform/**` — platform-layer tests (API, daemon, planner, tools, sim, deploy files); collected by the root `pytest -q`. Some need the packages in `jarvis_platform/requirements.txt`
- `requirements-dev.txt` (in `01-CORE-ENGINE/`) — exact pins for the test suite (`pytest==9.2.0`, the same pin as CI and runbook Stage 4; `tests/test_dev_requirements_parity.py` keeps the three in step). Its hashes and the re-freeze against 9.2.0 are PENDING, so CI does not install it yet. Pillow, OpenCV, NumPy and Playwright are optional for collection: without them the suite collects with zero errors and the tests that need them skip with a reason (`tests/test_optional_deps_lazy_import.py`)
- `@pytest.mark.requires_docker` — needs a usable Docker/Podman engine and the sandbox image; skips cleanly without one. `tests/test_sandbox_validation_docker.py` (26 tests) has only ever skipped: a skip is not a pass
- Contained-pytest tests (`needs_isolated_pytest` in `tests/platform/conftest.py`) start `python -I -m pytest` children. Isolated mode ignores `PYTHONPATH` and the user site, so they run only when pytest is in the interpreter's own site-packages (a venv or the system packages) and skip otherwise. On a Linux clone run without a venv, 14 of them skipped; they are unproven on Linux until a venv run shows them passing
- `tests/deploy_nightshift/` — dry runs, refusals and static rules of the Night Shift host scripts; none of it runs a script for real
- `tests/test_deploy_runbook_sync.py` — the runbook's unit/env blocks and `01-CORE-ENGINE/deploy/` must match byte for byte, and every unit must run a module that exists
- Tests marked `@pytest.mark.live` require network/external services and are excluded from the default run
- The hermetic baseline **must** pass before the daemon starts. Run it yourself (`pytest -q`); `python -m core.bootstrap preflight` is a separate go/no-go check of the safety gates and environment and does **not** run the test suite

## Status and Known Gaps

The kernel modules are delivered; the platform layer that runs them is built but **not deployed, not certified, and not run on a provisioned host**. The 2026-12-08 reconciliation below predates the platform code, so where a bullet says "no" or "absent", read the bracketed 2026-12-10 note. `NOT_DONE_YET.md` is a 30-item audit dated 2026-08-13, written without repository access and citing a canonical document that is not in this repo. It has been reconciled twice against code: 2026-09-08 (9 items, commit `d1088ba`) and 2026-12-08 (the remaining 21 items, against `aec1c87`; off-repo governance record W-notdoneyet-reconciliation-1208-r1, Council-reviewed). Council ruling G4 (2026-11-28, `PRODUCT-SCOPE-AND-LIFECYCLE-2026-11-28.md`; ruled under the G-3 delegation, Aditya may overrule, second-person check pending) formally deferred several items with reopen triggers.

- **Resolved by code inspection (5):**
  - C-1 kill switch (`core/safety.py`; real OS enforcement needs a root-owned HALT on the host; see F-006)
  - C-2 autonomy dial (`core/autonomy.py`)
  - C-3 recovery vs Tier 3 (root-controlled pre-authorized environment list, permanent deny list, blast radius; designed, not activated)
  - B-3 audit immutability (SHA-256 hash chain plus watermark; tamper-*evident*, not tamper-*proof*; see F-107)
  - C-5 self-scope expansion, largely: `ScopeGuard` governance-file write/symlink/hardlink blocking, frozen `core/tool_registry.py`, construction-time `frozenset` snapshots in `core/planner.py`'s `AuthorityEnvelope`. `core/plan_safety.py`'s `ALLOWED_STRATEGIES` is still a mutable set, and there is no rule-priority-ceiling test.
- **Revised, not fully resolved (4):**
  - H-1: one additional, product-layer memory type (`capabilities/product_memory.py`); still short of all six [2026-12-10: `jarvis_platform/memory/` labels six types over one SQLite store with lexical search; not validated as six distinct memory systems]
  - I-1: no multi-provider scoring harness; `capabilities/reflection.py` is an adjacent self-improvement loop
  - B-1: no Event Bus in the kernel; superseded in practice by the Dispatcher/Coordinator/DecisionLedger design; the spec is deferred by G4 [2026-12-10: the platform daemon uses an in-process `InMemoryBus`; `jarvis_platform/bus/redis_bus.py` exists and is not wired]
  - B-2: `core/tool_registry.py` is a shared, frozen action-to-risk-tier lookup (undeclared tiers left explicit; `validate_step()` rejects conflicts), with no per-tool permission scopes and no agent registry [2026-12-10: the platform tool registry declares scopes, and `jarvis_platform/agents/` exists; the scopes are not an enforced boundary]
- **Resolved or superseded since (5):** D-1 (counts now come from real runs), D-2 (full-suite results are reported per pin; the latest recorded `aec1c87` Linux full run had 4 timing-sensitive failures, so a green master baseline must be re-established), E-3 (`live` marker and `addopts` in both `pytest.ini` files), D-3 and D-4 (moot).
- **Partially resolved (8):**
  - A-1: H0 naming in use and the collision disclosed, but no recorded phase mapping
  - A-5: retrospective evidence record merged; the original decisions, approvers and rationales remain unknown
  - B-4: identity modes exist, but no "IDs never change" test
  - C-4: `core/objection.py` is built and reviewed; not wired into the kernel `Runtime` (F-002; activation decision B10 pending) [2026-12-10: the platform daemon constructs it, ON by default, Owner Decision 6; the F-002 register row does not yet say so]
  - D-5: coverage measured, but no enforced floor
  - E-1: patch defects 1-6 addressed; defect 7, `PlannerBreaker`, has no production caller
  - E-2: `tools/interpreter_trace.py` exists; its 10 HIGH sinks were triaged off-repo (2026-10-20, and independently 2026-12-07): two are real by design but gated (Tier 3, human approval, opt-in), the rest constrained or false positives, none on the production `/route` path; the tracer itself has known false negatives (F-011)
  - G-1: SQLite recorded as the current single-host variance by G4 (original rationale unknown); no migration path, only a reopen trigger
- **Still open (8):**
  - Deferred by G4 (5): A-2, A-3, A-4 (Volume I specifications and Part 9 decisions), B-5 (permission-model spec), G-2 (monitoring build vs reuse)
  - Not deferred (3): B-6 (World Model; absent from the kernel, no deferral recorded) [2026-12-10: `jarvis_platform/world/` exists and the daemon steps it, fed only by missions, the scheduler and daemon health], F-1 (Phase 0 infrastructure and backups; the runtime host is now decided as WSL2 on the owner's laptop, Decisions 33/34/40, not yet provisioned), F-2 (local inference) [2026-12-10: `JARVIS_PLANNER_PROVIDER` is read and `OllamaProvider` exists in `jarvis_platform/planner/providers.py`; never run against a live local model]

**The daemon entry point is `python -m jarvis_platform daemon --api`.** The daemon unit of record is root `deploy/systemd/jarvis-platform.service` (Owner Decision 44, 2026-12-10, second-person check pending). `HARDWARE_RUNBOOK.md` Stage 9 installs it and carries its text byte for byte (`tests/test_deploy_runbook_sync.py`; change the file and the runbook block together). `jarvis.service` is the legacy unit name: its runbook block and its mirror `deploy/systemd/jarvis.service` are retired (before 2026-12-10 that unit named `python -m main`, a module that never existed). The unit does not restart after exit 2, 3, 64 or 78; whether that also covers the `ExecStartPre` HALT refusal is unverified (needs a Gate-B VM check). The runbook still forbids substituting any other module (such as `core.route_entrypoint`, a per-step subprocess, not a daemon). `core.bootstrap.Runtime` builds the five gates and its CLI (`python -m core.bootstrap`) runs `preflight`/`status` only. `core/continuous_cycle.py` is imported by nothing outside tests.

**What still stops a real start** (none of this is closed):

- Deployment is blocked by findings F-093/F-094 (see the runbook banner and `FINDINGS.md`); no unit may be installed, enabled or started.
- No host is provisioned. WSL2 is the decided runtime host and is not yet enabled; the B6 enrollment (Stage 5b) has never been done on a real host.
- Preflight needs `JARVIS_CODEX_BIN` and `JARVIS_SYSTEMCTL_BIN`, which nothing sets (see Environment).
- The runbook's Stage 4 does not install `jarvis_platform/requirements.txt`. That file pins only 2 of its 16 packages (the rest are `PIN PENDING`: not installed on the build host, no network), has no hashes, and does not list Pillow or NumPy, which `jarvis_platform/sim/services.py` and the voice tool import (audit item D13, open).
- No unit has been run under systemd; `deploy/systemd/jarvis-platform-compose.service` points at a path the runbook never deploys.
- No approver (F-102), no sandbox that has run on a real engine (the runner is built; see "Night Shift"), and no live model run: with `fake` the daemon can only exercise the gates.
- The rootless container engine has never been installed, and the unit's hardening may block it (UNVERIFIED, needs a Gate-B VM test; see "Night Shift"). A rootful engine would make the host's enforcement ADVISORY.
- `jarvis_platform/sim/LAST-RUN-REPORT.md` is dated 2026-12-09: it predates the 2026-12-10 fixes (its F17 row was a false pass, fixed since) and all of the Night Shift code. Do not cite it as current; regenerate it at the merged commit (audit item D9, not done).

**Where the current record is.** `HANDOVER.md` stops at its 2026-10-04 entry (plus a 2026-11-28 continuity pointer); rulings and owner decisions since 2026-10-18 are kept outside this repository (the owner's governance records). `FINDINGS.md` is the register of record, and its statuses are changed only by an owner decision; it can lag the code. Known lag (audit item D8, 2026-12-11; no status was changed): F-109, F-144, F-145 and F-146 are still `OPEN` although `core/bootstrap.py` and `core/safety.py` now carry the fixes; F-098 is addressed by B6 enrollment and the witness; F-002 does not yet say that the platform daemon builds the objection log. The 2026-12-10 and 2026-12-11 audit candidates (AUD-1211 ids), the `core/f108_clock.py` two-step latch race (fail-closed availability issue, no production caller) and the `/usr` read root of the Linux tool containment are not registered. Each needs an owner decision.

See `HARDWARE_RUNBOOK.md` for the deployment sequence (Stage 0 through Stage 15, plus the inserted
Stage 5b — B6 Safety Enrollment and Stage 9b — Reconciliation Sweep Timer, 18 sections total) and `NOT_DONE_YET.md` for the original
30-item audit finding list (treat its individual verdicts as superseded wherever this section says
otherwise).
