# Do-not-touch register

**Baseline:** HEAD `3433984`.

These components should not be casually modified, moved or renamed. "Required authority" is the minimum this audit infers from the repo's own governance records. It is not a new rule.

## Required authority for any change to the gates, the chokepoint, the ledgers or protected state

This process applies to every row marked **Standard** below:

1. A Codex/Astra Worker implements the change.
2. The Director verifies it.
3. An Independent Reviewer (gpt-6-astra) reviews it.
4. Council rules on it, and only then is it committed.

This follows the Human Principal's standing instruction ("from now on use the council workflow") and the Council SS210 ruling, which says the SS204/SS209 exceptions grant no standing permission. It also applies to any row in the governance and evidence table.

## Kernel, protected state and runtime

| Path | Reason | Evidence | Governance reference | Required authority | Notes |
|---|---|---|---|---|---|
| `core/safety.py` (KillSwitch) | Safety gate 1. Fail-closed halt; root-owned | CLAUDE.md gate 1 | `FORBIDDEN_RELATIVE`; H0 certification | Standard | No `arm()` API by design |
| `core/autonomy.py` (AutonomyDial) | Gate 2. Asymmetric raise/lower | CLAUDE.md | `FORBIDDEN_RELATIVE`; F-088 (`4fae60e`) | Standard | |
| `security/scope_guard.py`, `security/path_containment.py` | Gate 3, Layer 2. The helper is a protected dependency | CR-4 | `FORBIDDEN_RELATIVE`, `protected_state_registry`; F-075 (`e8b24df`); Council SS202/SS210 | Standard | Any change to the helper changes ScopeGuard |
| `core/audit_log.py` | Gate 4. Tamper-evident hash chain | CLAUDE.md | `FORBIDDEN_RELATIVE` | Standard | Its dead `_tip()` (DEAD-002) goes through the same process |
| `core/recovery_authorization.py`, `infrastructure/guards.py`, `infrastructure/persistent_guards.py`, `core/persistent_recovery_authorizer.py` | Gate 5, BlastRadius and circuit breaker | CLAUDE.md; A4 campaigns | `FORBIDDEN_RELATIVE` (`recovery_authorization`); A4 G0/G1 | Standard | Recovery must stay pre-authorized; JARVIS cannot add itself |
| `core/mission_runner.py` | Production gate-enforcement chokepoint | CLAUDE.md; CR-3 | `FORBIDDEN_RELATIVE` (F-005); F-074 (`4fae60e`) | Standard | The routing invariant lives in `_dispatch()` |
| `core/route_entrypoint.py` | `/route` subprocess entry | ENTRY-003 | A4 reviews | Standard, plus the `/route` skill contract | External skill depends on `-m core.route_entrypoint` |
| `core/bootstrap.py` | Runtime and preflight | ENTRY-004 | `FORBIDDEN_RELATIVE` | Standard | The operator go/no-go gate |
| `core/tool_registry.py`, `security/protected_state_registry.py` | Classification records | F-001 | `FORBIDDEN_RELATIVE`; the lockstep test | Standard | Must change in lockstep with `FORBIDDEN_RELATIVE` |
| `core/decision_ledger.py` (A0) | Durable decision ledger; A0 governed | CLAUDE.md A0-A5 | `campaigns/A*`; SS209 (`commit_exclusive`) | Standard | Existing methods are AST-frozen per round 3 |
| `core/idempotency.py`, `core/campaign_state.py`, `core/reconciliation_sweep.py` | Production durable state | reach = PROD | A4/A5 campaigns | Standard | DUP-001: `payload_hash` digests are persisted keys |
| A0-A5 pipeline modules (`objective_selector`, `planner`, `executor`, `a5_gate`, `coordinator`, `continuous_cycle`, `eligibility_streak`, `campaign_registration`, `objection`, `event_*`, `evidence`, `observation_sources`, `resource_kind_constraint`) | Built, reviewed, **not activated** | `continuous_cycle.py` docstring: "PARTIALLY AUTHORIZED — §6 ONLY" | per-module `campaigns/*/G0-*.md`, `G1-*.md`; HANDOVER §91.5 | Standard, plus its own campaign's G0/G1 | Activation decisions are separate and not yet authorized |
| `configs/objectives.json`, `configs/operational_event_taxonomy.json` | A1 authority source; A5 taxonomy | `FORBIDDEN_RELATIVE` (objectives) | A1 boundary; A5 taxonomy authorship is human-only (memory: A5 quiesced) | Human Principal for taxonomy content; Standard otherwise | |
| `pytest.ini` | "Silencing tests is a governance change" | `FORBIDDEN_RELATIVE` comment | | Standard | Adding `testpaths` is itself a governed edit |
| `tests/_*_worker.py` (9) | Subprocess crash and concurrency harnesses | ENTRY_POINTS | A0-A5 reviews | Worker + Director at minimum | `_a2_plan_worker` hooks `commit`/`commit_exclusive` |
| `tests/test_protected_state_registry.py`, the A2 import-allowlist test in `tests/test_a2_bounded_planning.py` | Structural invariants | boundaries.md | F-001; A2 review | Standard | Guards against governance drift |
| `capabilities/research.py` pinned HTTP(S) handlers | SSRF defenses; methods look dead but are dispatched dynamically | dead-code §3 false positives | F-040 family (T2) | Standard | Do not "clean up" `http_open`/`https_open` |

## Governance and evidence (never delete; history is auditability)

| Path | Reason | Required authority |
|---|---|---|
| `HANDOVER.md` | Authoritative append-only log; cited by line everywhere | Append only. Never edit existing SS sections. Never split it without Council. |
| `FINDINGS.md` | Finding register; hashes backfilled | Status changes only per a Council ruling |
| `CLAUDE.md`, `GOVERNANCE_MAP.md`, `A5_CONTRACT.md`, `ORCHESTRATION_BOUNDARY.md`, `HARDWARE_RUNBOOK.md` | Normative contracts and runbook | Council (the runbook also has DRIFT-003/004 pending) |
| `campaigns/**`, `.campaign/**` | G0/G1 design and review records, evidence | Never delete. Moving them needs an old-to-new index (migration-matrix). |
| `council-requests/**`, `campaigns/F020-F049-authentication/**`, `campaigns/defect-remediation-2026-09-20/**` (untracked) | Live governance records not in git (GX-001) | Human Principal decides whether to track them. **F-020/F-049 disposition is held; Council SS210 explicitly leaves it unchanged.** |
| `campaigns/defect-remediation-2026-09-20/pending-review-SS205/` | Review evidence for commits `4fae60e`/`e8b24df` (patches, briefs, the round 1-3 verdicts) | Preserve (Council SS210 condition) |
