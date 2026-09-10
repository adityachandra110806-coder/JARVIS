# G1 Review — T1-B (protected-state inventory, F-001/F-003/F-004/F-005)

- **Cluster:** T1-B
- **Commit reviewed:** `8a49167`
- **Implementing agent:** Claude (Director) — directly, not via Codex/Worker (see REVIEW_INDEX.md note; corrected for subsequent work per Human Principal instruction, 2026-09-10).
- **Implementation model/provider:** Claude Sonnet 5 (Anthropic)
- **Reviewer:** Fablefy
- **Reviewer model/provider:** Fable 5.1 (Anthropic), fresh subagent, no inherited context
- **Date:** 2026-09-10
- **Independence status:** `ROLE_SEPARATION = INDEPENDENT` (reviewer's own statement, with an honest caveat: ambient session context included this repo's own memory/CLAUDE.md/G0-design.md, which pre-disclose some limitations — reviewer treated those as claims to verify, not facts, and found several incomplete)

## Verdict: PASS (with findings that require rework before F-001/F-004 can be called FIXED)

The three headline claims — F-001's stale-path correction, F-004's four-runtime-artifact coverage, F-005's `mission_runner.py` protection — are real and independently verified, including empirically confirming `ScopeGuard.check_path()` actually raises on all eight newly-protected paths and that this doesn't self-block `MissionRunner`'s own writes. The "drift detection is independent and genuinely catches omissions" claim is **partially true but oversold**.

## Findings (most severe first)

1. **HIGH.** The drift scanner cannot see two of `core/objection.py`'s four real persistent files: `objections.sqlite3` (the actual row store) and `objection_state.sqlite3` — neither is in `KNOWN_FILENAMES`, and the scanner's regex structurally cannot match either (`.sqlite3` isn't `.db`, doesn't end in `.checkpoint`/`.lock`). Confirmed empirically against the live regex. This is inside the exact module the registry's own `objection_log_checkpoint` rationale discusses — the rationale only names "the checkpoint," not the other two files. The green `test_no_undeclared_persistent_state_literals_in_repo` result is not coverage evidence here; the scanner never looked.
2. **MEDIUM.** `SOURCE_ARTIFACTS` gives confident, unqualified rationale for `security/trust_engine.py` and `security/permissions.py` — **neither file exists in the repository**. Same defect class as the original F-001 bug (protecting a nonexistent path protects nothing), but unlike `agents/registry.py` (which got an explicit "does not currently exist... retained rather than silently dropped" disclosure), these two are described as if real, audited implementations. Not a live exposure, but undercuts the registry's "single source of truth, accurate rationale" premise.
3. **MEDIUM.** The `.db` branch of the drift regex silently requires a `jarvis_` prefix — undisclosed, distinct from the two limitations the design doc does disclose (text-based, directory-scoped). Concretely: `capabilities/demo_harness.py` / `capabilities/memory_documents_integration_harness.py`'s `product_memory.db` is a real, currently-writable, unregistered, unprotected persistent store that would evade the scanner even if `capabilities/` were added to scope, purely on naming grounds — and it is not covered by F-027 or any other existing finding (F-027 is about H0-gate bypass, not undeclared persistent state). New gap, not previously tracked.
4. **LOW-MEDIUM.** `decision_ledger`'s `UNRESOLVED` rationale says `core.coordinator` is "the only production-shaped consumer of DecisionLedger" — `core/continuous_cycle.py:109` also imports and takes `DecisionLedger` as a parameter. The UNRESOLVED conclusion still holds (nothing outside tests calls `run_continuous_cycle`/`run_one_continuous_cycle`), but the stated justification doesn't name the actual shape of the dormant wiring.
5. **LOW.** `audit_checkpoint_paths()` assumes `AuditLog`'s default `f"{db_path}.checkpoint"` derivation; `AuditLog.__init__` accepts an optional `checkpoint_path` override that `bootstrap.py` never uses today. Latent, not exploitable now — would silently diverge if a future change threads a custom checkpoint path through.

## Verified clean (positively checked, not just unchallenged)

- All eight newly-protected paths (`jarvis_intent.db`, `jarvis_recovery_guard.db`, `jarvis_recovery_authorizer.db`, `jarvis_recovery_claims.db`, `jarvis_audit.db.checkpoint` + `.lock`, `core/mission_runner.py`, `core/tool_registry.py`) genuinely raise `ScopeViolation` via a live `Runtime()`/`ScopeGuard` probe script.
- No over-broad breakage: `MissionRunner`'s GATE 3 only calls `check_path()` on a plan step's declared write targets, never on its own ledger writes — protecting `mission_runner.py`/the idempotency ledger doesn't self-block the runner.
- No circular import, confirmed by static trace and a live `Runtime()` construction.
- `core/mission_runner.py` is genuinely the production chokepoint (F-005's premise holds).
- `core/coordinator.py`'s CLI admin path (`campaign_state_cli_admin_db`) is real and the `UNRESOLVED` classification is honest.
- `ObjectionLog(` has zero production callers, repo-wide — `UNRESOLVED` wiring-status classification justified (separate from Finding #1's file-coverage gap).
- Test counts match exactly: 104 passed / 1 skipped (targeted), 1223 passed / 5 failed / 2 skipped (full suite) — the 5 failures are the same pre-existing, unrelated F-013 reflection-mistier failures; nothing in this commit's diff touches those modules.

## Disposition

F-005: `FIXED` (clean). F-003: `FIXED`, Finding #5 recorded separately as a new low-priority hardening item (F-037), not blocking. F-001 and F-004: return to `OPEN` — the core path corrections and four-artifact coverage are real, but the "complete inventory + drift detection" objective (Campaign Order §9) is not yet met given Findings #1-#3. Rework required before either can be called `FIXED`. New findings F-035 (unregistered `product_memory.db`), F-036 (`trust_engine.py`/`permissions.py` undisclosed staleness), F-037 (`audit_checkpoint_paths` override fragility) added to `FINDINGS.md`.

## Next step

Per the Human Principal's 2026-09-10 instruction, this rework is routed to Codex (Worker) via `/route`, not implemented directly by Claude — see the corresponding `/route` invocation and its own evidence trail for the fix.
