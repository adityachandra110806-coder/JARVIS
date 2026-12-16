# Volume I spec: Permission model

Status: **Fixed** (canonical document lists "permission model" as Fixed). Draft for owner review; Second-person check: pending (second-person reviewer). Describes the existing H0 gates; adds no new mechanism.

## Stable interface

A step may run only if every gate below allows it. `MissionRunner` (`core/mission_runner.py`) calls them in sequence; any denial ends the step and is audited.

| Gate | Module | Question | Fail mode |
|---|---|---|---|
| KillSwitch | `core/safety.py` | Is the system halted? (halt file, safety DB, process latch, OR-ed) | any read error means halted |
| AutonomyDial | `core/autonomy.py` | Does the current level permit this risk tier unattended? | unparseable level means OBSERVE |
| ScopeGuard | `security/scope_guard.py` | Is the target path inside the allowed scope and outside governance files? | block, no override parameter |
| RecoveryAuthorizer + BlastRadius | `core/recovery_authorization.py`, `infrastructure/guards.py` | For service-bearing steps: pre-authorized service, within width/depth/time/class limits? | deny |
| AuditLog | `core/audit_log.py` | Intent recorded before action, outcome after | no intent row means no action |

Authority data: `AuthorityEnvelope` (`core/planner.py`) holds `allowed_means` and `high_risk_means` as construction-time frozensets; tiers come from `core/tool_registry.py` (a lookup, not a grant).

## Invariants

1. **Deny by default.** A permission exists only if a gate affirmatively allows it. An undeclared tier is not Tier 0 (`known_risk_tier` returns `None`).
2. **Asymmetry.** The daemon may lower autonomy and trip the kill switch. Raising autonomy or arming requires an operator (`operator=True`); there is no `arm()` API.
3. **No self-expansion.** The daemon cannot edit governance files, the recovery service list (`JARVIS_AUTORECOVER_SERVICES`, root-set at bootstrap) or its own envelope after construction.
4. **Permanent deny list** in code: audit, auth, database, vault, JARVIS itself.
5. **Tier 3 never runs unattended**, at any autonomy level (see TRUST-AND-APPROVAL.md).
   - **Known violation (added 2026-12-15, JV-SEC-102, open):** on the `/route` path the Tier-3 approval is self-asserted by the process that runs the step, so "never unattended" rests on the caller there. See TRUST-AND-APPROVAL.md invariant 3. Status qualifier (JV-GOV-1802): this spec's "Fixed" status is qualified, pending reconciliation.
6. **OS is the boundary.** Root-owned files are the enforcement; Python checks are defense in depth. Preflight reports `ENFORCED` vs `ADVISORY` honestly.
7. Changing any gate's semantics is a protected-file change and needs a written owner Decision.

## Known gaps (see FINDINGS.md)

F-006 (OS enforcement not yet proven on the target host), F-093 (writability), F-096 and F-102 (approval path for `/route`), F-144 to F-146 (state and HALT path validation).
