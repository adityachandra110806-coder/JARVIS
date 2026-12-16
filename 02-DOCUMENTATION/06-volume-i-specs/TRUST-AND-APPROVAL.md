# Volume I spec: Trust and approval tiers 0-3

Status: **Fixed** (canonical document: "Trust Engine API" is Fixed; section 5.6 defines the tiers). Draft for owner review; Second-person check: pending (second-person reviewer).

## Tiers (canonical section 5.6)

| Tier | Meaning | Examples | Approval |
|---|---|---|---|
| 0 | Read-only | search, read files, query APIs | always auto-approved |
| 1 | Reversible, scoped | write to project folder, run tests, draft (unsent) messages | auto-approved once the trust threshold is met |
| 2 | Reversible, broad | install packages, sandboxed config changes, run scripts | auto-approved with logging and periodic review |
| 3 | Irreversible or external | send a message, spend money, deploy, delete data | always explicit confirmation, regardless of trust history |

## Mapping onto existing code

- **Autonomy levels** (`core/autonomy.py`, `AutonomyLevel`): OBSERVE 0, PROPOSE 1, APPROVE_TO_ACT 2, ACT_AND_REPORT 3. `_MAX_UNATTENDED_TIER`: OBSERVE and PROPOSE `-1` (no tool execution), APPROVE_TO_ACT `1`, ACT_AND_REPORT `2`. **Tier 3 is in no row**: no level unlocks it. `permits_execution(tier)` / `check_execution(tier, action)` (raises `AutonomyViolation`) are the gate.
- **Tier source** (`core/tool_registry.py`): frozen `TOOL_REGISTRY` of `ToolEntry(risk_tier: Optional[int])`. Today only `run_python` and `schedule_task` (3) and `unschedule_task`, `check_task_exists` (1) are declared; others are `None`. `None` means undeclared, never "safe". `MissionRunner.validate_step()` rejects a step whose claimed tier conflicts with a recorded one. A2's high-risk cap counts only recorded tier >= 3.
- **Trust threshold (Tier 1)**: not implemented as a numeric engine; today it is the operator-set autonomy level. A Trust Engine API remains a design item.
- **Tier 3 confirmation** is the F-102 broker: a decision store (SQLite, 900 s decision TTL, 600 s pending, caps 8 pending / 64 total), a local socket server and client (Linux only; Windows always denies), a human decision via FIDO2 plus password. Owner answers recorded 2026-12-07 (hold ruling accepted; TTL 15 min). The broker is new modules only; `mission_runner`/`/route` wiring waits for the verification stage.

## Invariants

1. Tier 3 is never auto-approved and never inherits a past approval; each approval names one action instance (`apr_` ID, `correlation_id`).
2. An approval expires (TTL) and is single-use. Expiry, cap overflow, transport error and a missing broker all mean DENIED.
   - **Known violation (added 2026-12-15, JV-GOV-106, open):** in `jarvis_platform/approval/store.py`, a consume refused under HALT leaves the challenge `approved`, so it can still be spent after HALT clears, within the TTL. "Single-use" does not hold on that path. On the `/route` path nothing is single-use either (JV-SEC-102).
3. The daemon cannot approve its own request; the approver is a separate, human-held credential path.
   - **Known violation (added 2026-12-15, JV-SEC-102, open):** on the `/route` path (`core/route_entrypoint.py`) a Tier-3 approval is a self-asserted JSON value in the payload of the process that runs the step. The reviewed F-102 broker is not wired in at `5eaf45d`. This invariant does not hold on that path.
4. Every decision is written to the audit log (APPROVAL phase) before the action runs; see AUDIT-APPROVAL-LOG-SCHEMA.md.
5. Lowering a tier requirement is a protected change needing an owner Decision. Raising a tier is always allowed.
6. Tier numbers are the interface; names and UI wording are Disposable.

## Status qualifier (added 2026-12-15, JV-GOV-1802)

Invariants 2 and 3 carry known-violation entries above. This spec's "Fixed" status is **qualified, pending reconciliation**: do not sign it as "Fixed" until JV-SEC-102 and JV-GOV-106 are closed or the invariants are changed by an owner Decision. This note records the gap only; it lowers no requirement.
