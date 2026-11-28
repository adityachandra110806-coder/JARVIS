# DRAFT — proposals only, not decisions (prepared by a Claude agent 2026-11-28)

Complete: all 30 findings checked against code at 87aaf21 (work was paused once and resumed). "Frozen" means the caller's list (core/mission_runner.py, core/bootstrap.py, core/tool_registry.py, security/*, core/safety.py, core/autonomy.py, core/audit_log.py, core/campaign_state.py), which needs owner decision B6/DEC-13 or an explicit unfreeze. The owner unfroze "all work" on 2026-11-28 for this agent pass. I read that as resuming the agents, not as lifting DEC-13 on code; the owner should confirm.

Source: `02-DOCUMENTATION\04-reports-and-reviews\FINDINGS.md` at master 87aaf21 (confirmed with `git rev-parse`). Code paths are relative to `01-CORE-ENGINE\`. Read-only work; nothing in the repo was changed.

## Count

I parsed every `| F-xxx |` table row and every `### F-xxx` heading. **30 findings are classified Medium and still open** (status `OPEN`, `OPEN candidate` or `WAITING_FOR_COUNCIL`):

F-019, F-020, F-021, F-022, F-023, F-024, F-025, F-026, F-027, F-028, F-035, F-038, F-046, F-049, F-050, F-076, F-090, F-094, F-101, F-104, F-106, F-108, F-110, F-111, F-114, F-117, F-120, F-121, F-123, F-124.

Left out because they are not open: F-034 (ACCEPTED RISK), F-052 (ACKNOWLEDGED, DOCUMENTED), F-036/039/041/042/047/048/051/053/055/059/070-075/089 (FIXED), F-045 (N/A). No Medium-Low or Low-Medium row is still open.
**F-134 (CAND-03): DECIDED.** The owner ruled it Medium on 2026-11-28, to be handled together with F-132. It is not on master: like F-131 and F-133..F-137, it is registered only on branch docs/register-candidates (PR #3), so it is not counted above.

---

## Blocks (verified against code at 87aaf21)

### F-019 — AuthorityEnvelope accepts mutable collections
- **Summary:** The planner's "frozen" `AuthorityEnvelope` takes a plain list or set for `allowed_means` / `high_risk_means`, and these can be changed after the envelope is built.
- **Code at 87aaf21:** Still present. `core/planner.py:67` has no `__post_init__`. Fields are annotated `FrozenSet` (`:73`, `:80`), but nothing converts or checks them. The union is now at `:162`. Not stale.
- **Blocked by:** none (planner.py is not on the frozen list). But FINDINGS records "No planner implementation change is authorized (F4)", so the owner would need to authorize it.
- **Options:** Fix: add a `__post_init__` that converts both fields to frozenset (or rejects anything else). Accept risk: the pipeline is not active. Defer until A5 activation. Close: not justified.
- **Recommendation:** Fix. It is a small, self-contained hardening with an easy test. **Effort S.**

### F-020 — Raising autonomy needs only `operator=True`; `permits_planning()` is never called
- **Summary:** Anyone in-process can raise the autonomy level by passing a plain boolean, and OBSERVE and PROPOSE behave the same.
- **Code at 87aaf21:** Still present. `core/autonomy.py:103` takes `operator: bool = False`, and `:116` gates only on it. `permits_planning()` is defined at `:155` and grep finds no caller in core/, capabilities/ or infrastructure/. The citation moved by one line (102 to 103).
- **Blocked by:** frozen `core/autonomy.py` (needs B6/DEC-13 unfreeze). The root cause (an authenticated operator) is also tied to the F-049 design and probably to outside review (B3).
- **Options:** Fix: authenticated raise path plus wiring `permits_planning`, via the F-049 design. Accept risk while autonomy stays operator-local. Defer behind F-049. Close: no.
- **Recommendation:** Defer and handle together with F-049; a fix needs the same unfreeze and design. **Effort L.**

### F-021 — RecoveryAuthorizer config is re-read on every `/route` step
- **Summary:** The recovery allow-list comes from the environment each time a fresh `Runtime()` is built, so its lifetime differs between production and injected runtimes.
- **Code at 87aaf21:** Still accurate. `core/route_entrypoint.py:479` builds `rt = Runtime()` per step, and `core/bootstrap.py:76-82` builds `RecoveryAuthorizer` / `BlastRadius` from env inside `Runtime.__init__`.
- **Blocked by:** frozen `core/bootstrap.py` (B6/DEC-13) if code changes. A documentation-only fix needs nothing.
- **Options:** Fix: build once per daemon lifetime. Accept risk: env is root-controlled and re-reading only tracks root changes. Document: state the per-step lifetime in CLAUDE.md and the runbook. Close as by-design.
- **Recommendation:** Accept risk plus a doc note. Re-reading root-set env adds no authority, and the per-step blast-radius state is in persistent guards. **Effort S.**

### F-022 — Blast-radius TIME axis and window length are not env-wired
- **Summary:** `allowed_hours` (TIME axis) and `window_seconds` cannot be set from `/etc/jarvis/jarvis.env`, so they are unrestricted or fixed at their defaults.
- **Code at 87aaf21:** Still present. `core/recovery_authorization.py:89-90` holds the defaults (3600 s, `None` = any hour), and `core/bootstrap.py:81-82` wires only `JARVIS_BLAST_WIDTH` / `JARVIS_BLAST_TOTAL`. Citations shifted (`:86-87` to `:89-90`; `:78-79` to `:81-82`).
- **Blocked by:** frozen `core/bootstrap.py` (B6/DEC-13). `core/recovery_authorization.py` is also in `FORBIDDEN_RELATIVE`, but no change there is needed.
- **Options:** Fix: add `JARVIS_BLAST_WINDOW` / `JARVIS_BLAST_HOURS` env vars with fail-closed parsing. Accept risk: the defaults are conservative enough. Defer to the next bootstrap unfreeze. Close: no.
- **Recommendation:** Defer and bundle it with the next approved bootstrap.py unfreeze. It is low risk and should not get its own unfreeze. **Effort S** (once unfrozen).

### F-023 — AuditLog does not enforce phase order or completeness
- **Summary:** `AuditLog` accepts INTENT, AUTHORIZATION, APPROVAL and OUTCOME rows in any order; the order is the caller's job.
- **Code at 87aaf21:** Still present. `core/audit_log.py:458-493`: the four `record_*` methods call `_append` with no state check. Reconstruction (`:502` onward) maps a missing outcome to UNKNOWN.
- **Blocked by:** frozen `core/audit_log.py` (B6/DEC-13).
- **Options:** Fix: per-correlation state check in `_append`. Accept risk: MissionRunner is the only production writer and its order is tested; reconstruction already marks a missing outcome UNKNOWN. Defer. Close: no.
- **Recommendation:** Accept risk, recorded with the reason "single writer; ordering is enforced in MissionRunner". A fix in a frozen, performance-sensitive file (see F-123) costs more than it protects. **Effort S** to record.

### F-024 — Identity validation gaps
- **Summary:** STRICT and SEALED share the same check; `audit_ids()` puts table and column names straight into SQL; non-string input raises a raw TypeError; MissionRunner never validates `mission_id` itself.
- **Code at 87aaf21:** Still present. `core/identity.py:106` treats STRICT and SEALED the same, and `:146` runs `f"SELECT {column} FROM {table}"` unvalidated. In `core/mission_runner.py`, `validate(...)` appears only at `:375` (the self-check on the derived correlation id); `mission_id` is not validated there. `route_entrypoint` still catches `InvalidId`.
- **Blocked by:** `core/identity.py` is in `FORBIDDEN_RELATIVE` (protected but not on the caller's DEC-13 list; owner to confirm). The mission_id part touches frozen `core/mission_runner.py` (B6/DEC-13).
- **Options:** Fix: identifier allowlist in `audit_ids`, wrap TypeError as InvalidId, validate mission_id in MissionRunner. Fix part: only the identity.py items. Accept risk: `audit_ids` has no production caller and the route path validates. Close: no.
- **Recommendation:** Partial fix on identity.py (allowlist plus TypeError wrapping) if the owner treats it as unfrozen; accept the MissionRunner mission_id part until its next unfreeze. **Effort S.**

### F-025 — RenderedLesson is not validated; a bad `.confidence` can crash `sanitize_lessons()`
- **Summary:** Lessons are allowlist-only by convention (no checks in the dataclass), and a rule whose `confidence` raises or is not numeric crashes the sanitizer.
- **Code at 87aaf21:** Partly stale. The `high_risk_actions` sub-claim is already resolved (F-061, noted in the row). Still present: `core/plan_safety.py:182-186` (frozen dataclass, no `__post_init__`), and `:209-210,215` call `conf(now)` and `float(conf)` with no try/except. I checked the confidence crash path now (the row said it was "not re-checked"), and it is real.
- **Blocked by:** none (plan_safety.py is not on the frozen list. Note that F-038 says it is not even ScopeGuard-protected).
- **Options:** Fix: `__post_init__` checking that strategy is in `ALLOWED_STRATEGIES` and confidence/observations are finite numbers, plus skip-on-error in `sanitize_lessons`. Accept risk (DoS-shaped, not a bypass). Close the stale sub-claim only.
- **Recommendation:** Fix, and update the row text to drop the resolved sub-claim. Small, testable, no frozen file. **Effort S.**

### F-026 — Campaign folders lack G0/G1 review pairs
- **Summary:** Some governance folders have a design (G0) but no independent review (G1), or the other way round.
- **Code at 87aaf21:** Partly stale, as the row says. `campaigns/B2-tool-registry/` and `campaigns/C4-disagree-loudly/` each hold only `G0-design.md` and `HUMAN-PRINCIPAL-DEC-1.md`, with no G1. `campaigns/A5-event-class-taxonomy/` now has a matched contract pair; only `G1-review-checker-implementation.md` lacks a G0. Not re-checked: the "two dirs with no G0/G1 naming".
- **Blocked by:** outside reviewer (B3) for a real G1 on B-2/C-4 (Council AI reviews are retired as decisions).
- **Options:** Fix: get G1 reviews written. Accept: record HUMAN-PRINCIPAL-DEC-1 as the substitute review evidence. Close the A5 part as partly overtaken. Defer to the B3 reviewer's queue.
- **Recommendation:** Defer to the outside reviewer (B3) and re-scope the row now to B-2/C-4 only. **Effort M.**

### F-027 — Five capability modules bypass H0 gates without saying so
- **Summary:** `deployment`, `voice`, `smart_home`, `cross_device_sync` and `security_assistant` act outside the gate sequence, and their docstrings do not disclose it.
- **Code at 87aaf21:** Still present. Grep for H0/MissionRunner/gate/bypass in those five files finds no disclosure (voice.py's only hit is `-ExecutionPolicy Bypass`; security_assistant's only H0 mention is about reusing interpreter_trace). `scheduling.py:35` does carry the disclosure, for comparison.
- **Blocked by:** none for disclosure. Routing them through gates would be "unauthorized H0 bypass" remediation and needs an owner decision.
- **Options:** Fix (disclose): add a docstring paragraph to each. Fix (route): send them through LocalDispatcher/MissionRunner. Accept risk: capabilities are not deployed. Close: no.
- **Recommendation:** Disclosure-only fix now; routing is a later product decision. **Effort S.**

### F-028 — `scheduling_demo.py` creates a real scheduled task outside all gates
- **Summary:** Running the demo directly registers a real Windows Scheduled Task with no audit or authorization.
- **Code at 87aaf21:** Still present. `capabilities/scheduling_demo.py:41` calls `create_one_shot_task` directly. Cleanup (`:53`) is not in try/finally, so an exception or the `assert` at `:42` can leave the task behind. Windows-only, so it does not affect the Ubuntu target.
- **Blocked by:** none.
- **Options:** Fix: try/finally cleanup plus a docstring warning, or move it to tools/ or examples/ as manual-only. Accept risk (manual demo, Windows dev box only). Close as a demo.
- **Recommendation:** Small fix (try/finally and an explicit "bypasses H0, manual only" warning), then close. **Effort S.**

### F-035 — `product_memory.db` is an unregistered persistent store
- **Summary:** The product-memory database the demo harnesses write is not classified in the protected-state registry.
- **Code at 87aaf21:** Still present. `capabilities/demo_harness.py:102` and `capabilities/memory_documents_integration_harness.py:88` write `rt.data/product_memory.db`; grep finds no `product_memory` in `security/protected_state_registry.py`. The "undisclosed scanner limitation" qualifier is stale, as the row's own correction says.
- **Blocked by:** `security/protected_state_registry.py` (security/*: B6/DEC-13). Council authorized only scoping/classification design.
- **Options:** Fix: classify it (PROTECTED or EXEMPT with rationale) after the authorized write/threat analysis. Accept risk: product layer, not a safety state. Defer.
- **Recommendation:** Do the authorized classification design, and propose EXEMPT-with-rationale unless the analysis shows safety use. **Effort M.**

### F-038 — Three safety modules are not write-protected by ScopeGuard
- **Summary:** `core/objection.py`, `core/plan_safety.py` and `core/decision_ledger.py` are missing from ScopeGuard's protected source list, so JARVIS could in principle write to them.
- **Code at 87aaf21:** Still present. `security/scope_guard.py:66-101` `FORBIDDEN_RELATIVE` does not list them. `security/protected_state_registry.py` mentions them only for their runtime DB files (`:283-287`, UNRESOLVED), not as source artifacts.
- **Blocked by:** frozen security/* (scope_guard.py and protected_state_registry.py must change together, and a lockstep test enforces this).
- **Options:** Fix: add all three to both lists with rationale. Accept risk: Layer 1 (OS ownership of the app dir) is the real boundary. Defer to the next security/* unfreeze. Close: no.
- **Recommendation:** Fix in the next approved security/* change. It is a mechanical addition that F-001 already set the pattern for. **Effort S.**

### F-046 — The recovery executor has no OS privilege grant on the target host
- **Summary:** The confined `jarvis` user cannot actually run `systemctl restart` until the polkit rule is installed and validated on a real host.
- **Code at 87aaf21:** The repository-side remedy is present. `campaigns/H0-recovery-privilege/policy/50-jarvis-recovery.rules` exists, and `HARDWARE_RUNBOOK.md` Stage 10 (line ~456) carries the polkit and demo-unit text. `core/recovery_executor.py` now runs via `ExecutableBinding` (`security/exec_verify.py`, fd-bound `/proc/self/fd` exec, from a20f9a1), and `systemctl_bin` is marked "legacy field; never executed". Not stale; only the host part remains.
- **Blocked by:** needs the Linux target host (B4).
- **Options:** Fix: install and validate on the host per Stage 10. Keep OPEN/environment-limited. Close: not without host evidence.
- **Recommendation:** Keep OPEN, mark "repo work done, B4-gated", and do it in the first host session. **Effort M** (on host).

---

### F-049 — Unauthenticated autonomy raise plus unauthenticated handoff could combine
- **Summary:** An in-process caller could raise the dial with `operator=True` (F-020) and plant a service-bearing Tier-2 step in a handoff (F-050), which might then reach recovery dispatch without an approver.
- **Code at 87aaf21:** Still present (source-level chain). `core/autonomy.py:103/116` is unchanged. `core/coordinator.py:371-377` `read_handoff()` still documents "NO authorization check and NO plan-safety". `core/continuous_cycle.py:317-330` consumes the handoff. Other gates (eligibility recheck, deny list, ScopeGuard, RecoveryAuthorizer, guards, heartbeat, idempotency) are still in place. Status: WAITING_FOR_COUNCIL, design only.
- **Blocked by:** frozen core/autonomy.py (and probably campaign_state for producer binding); outside reviewer (B3) for the operator-trust design. Since A1, the "Council" decision this row waits on is the owner's.
- **Options:** Fix: authenticated raise (operator credential or root-only file) plus producer-bound handoff. Accept risk while A5 is not activated. Defer until A5 activation. Close: no.
- **Recommendation:** Defer as an explicit precondition for A5 activation (pipeline is inactive, so the risk is latent). Record that the owner, not Council, now makes the call. **Effort L.**

### F-050 — Coordinator walks any well-formed ACTIVE handoff regardless of who wrote it
- **Summary:** `_consume_active_handoff()` cannot tell its own earlier handoff from one written by another process with access to the same campaign-state DB, including service-bearing steps.
- **Code at 87aaf21:** Still present. `core/coordinator.py:24,371-377` docstrings say so. `core/continuous_cycle.py:330` onward copies `snapshot.steps` and runs `validate_plan_graph`, with no rejection of a `service` key. The `continuous_cycle.py:73` claim ("translate_plan_to_steps never sets service") covers only the production side.
- **Blocked by:** none for a narrow fix in continuous_cycle.py (reject any consumed step carrying `service`). Producer authentication would touch frozen core/campaign_state.py.
- **Options:** Fix narrow: refuse service-bearing steps on the consume path. Fix full: producer binding/MAC. Accept risk (inactive pipeline; DB is a protected runtime artifact). Defer with F-049.
- **Recommendation:** Narrow fix (reject `service` on consume). It is cheap, matches the documented invariant, and cuts the F-049 chain without a frozen file. **Effort S.**

### F-076 — SQLite cold-open retry logic is duplicated
- **Summary:** The same 6-attempt backoff exists in two places, synced only by convention.
- **Code at 87aaf21:** Still present. `core/idempotency.py:133,141` and `infrastructure/persistent_guards.py:131,139`; the comment says it "matches" the other. campaign_state.py has its own F-054 retry, so the old claim that it lacks one is obsolete (already noted in the row).
- **Blocked by:** none (consolidation was "not authorized, F3", so it needs an owner OK). Touching campaign_state.py too would be frozen.
- **Options:** Fix: shared helper in a new module. Accept risk: maintenance smell, no safety effect. Close as won't-fix with a cross-reference test asserting the constants match.
- **Recommendation:** Accept risk plus a small test that pins both constants equal. Consolidating shared retry code in safety stores is not worth a review cycle. **Effort S.**

### F-090 — Runbook ownership lets the jarvis user replace the app root and protected dirs
- **Summary:** The runbook makes `/srv/jarvis` and `/srv/jarvis/app` jarvis-owned, so protected files can be swapped by renaming their writable parents. Unconfined `sudo -u jarvis` steps run outside systemd hardening. ScopeGuard's report checks only immediate parents.
- **Code at 87aaf21:** Still present. Citations shifted by about 3 lines: `HARDWARE_RUNBOOK.md:76` `chown -R jarvis:jarvis /srv/jarvis`, `:103` app chown, `:175-179,236,703` sudo -u jarvis. `:179` installs `/srv/jarvis/app/requirements.txt`, but no `01-CORE-ENGINE\requirements.txt` exists (only `capabilities/requirements.txt`). `security/scope_guard.py:282-297` still checks only `dirname(target)`. Memory notes a draft PR #1 with runbook fixes; I did not check whether it covers this.
- **Blocked by:** Linux host (B4) for replacement/rename checks; outside reviewer (B3) for security/deployment review; frozen security/scope_guard.py for the ancestor-chain part.
- **Options:** Fix (authorized E1 doc remedy): root-owned app tree, explicit writable dirs, fix the requirements path. Fix code: ancestor-chain check in enforcement_report. Defer to host stage. Close: no.
- **Recommendation:** Do the runbook correction now (already authorized) and validate it on the first Linux host; leave the ScopeGuard code part for a security/* unfreeze. **Effort M.**

### F-094 — Confined sweep fails preflight because the workspace is read-only
- **Summary:** The Stage 9b sweep unit allows writes only to `/srv/jarvis/data`, but shared preflight requires the workspace to be writable, so the sweep never publishes a heartbeat.
- **Code at 87aaf21:** Still present. `HARDWARE_RUNBOOK.md:382-384` (`ReadWritePaths=/srv/jarvis/data`). `core/bootstrap.py:110,142-143` (citations moved from 107/130-131). `core/reconciliation_sweep.py:129-131` returns before sweep/heartbeat when preflight fails.
- **Blocked by:** frozen core/bootstrap.py (if preflight gets a sweep profile); Linux host (B4) to validate; F-090/F-092 ordering (per DEC-09 note).
- **Options:** Fix A: a sweep-specific preflight profile that does not require the workspace (bootstrap change). Fix B: give the sweep a dedicated workspace path (runbook only; Council said no widening). Defer behind F-090. Close: no.
- **Recommendation:** Fix A (preflight profile) in the next bootstrap.py unfreeze, since it preserves confinement; validate on the host. **Effort M.**

### F-101 — A crash can leave the ledger COMPLETE while audit shows UNKNOWN
- **Summary:** MissionRunner marks the idempotency ledger complete before writing the audit OUTCOME, so a crash in between makes the two stores disagree, and nothing reports it.
- **Code at 87aaf21:** Still present. `core/mission_runner.py:1425` `ledger.complete(` comes before `record_outcome` at `:1461`/`:1482` (cited 1417/1474). Grep finds no divergence reporter.
- **Blocked by:** none for the authorized read-only reconciler (CP-10, a new module, reported in preflight). preflight wiring touches frozen core/bootstrap.py; reordering writes touches frozen core/mission_runner.py.
- **Options:** Fix: read-only reconciler that lists ledger-COMPLETE/audit-UNKNOWN pairs. Fix deeper: write ordering or atomicity (frozen). Accept risk: UNKNOWN is the conservative reading. Defer.
- **Recommendation:** Build the read-only CP-10 reconciler as a standalone tool first (no frozen file), and add the preflight wiring at the next bootstrap unfreeze. **Effort M.**

### F-104 — Child processes inherit the daemon environment
- **Summary:** Codex and systemctl children get the full daemon environment (no explicit `env=`), which is a possible secret-leak path (not proven).
- **Code at 87aaf21:** Still present. The citations are stale since a20f9a1: spawning now goes through `security/exec_verify.py` `ExecutableBinding.run()` (`subprocess.run([... /proc/self/fd/N], pass_fds=..., **kwargs)` with no env from callers) and `core/f108_output.py:26` Popen (no `env`). Also `core/f108_launcher.py:140` starts the worker with no `env`, and `f108_worker.py:72-75` adds variables to `os.environ`.
- **Blocked by:** frozen security/exec_verify.py (the natural fix point). f108_*.py are not frozen.
- **Options:** Fix: pass a minimal allowlisted env (PATH, LANG, HOME, plus the needed JARVIS_*) at the spawn boundary. Accept risk: no secrets live in jarvis.env today. Defer (CP-12 packet authorized).
- **Recommendation:** Fix via the authorized CP-12 packet with an allowlisted env, and update the row's citations to the post-a20f9a1 spawn points. **Effort M.**

### F-106 — Halt, autonomy and sweep state changes bypass the audit log
- **Summary:** `trip()`, `set_level()` and the reconciliation sweep change safety state without writing audit rows.
- **Code at 87aaf21:** Still present. `core/safety.py:176` `trip`, `core/autonomy.py:102` `set_level`; grep finds no `audit` reference in safety.py, autonomy.py or reconciliation_sweep.py.
- **Blocked by:** frozen core/safety.py and core/autonomy.py (DEC-13). Halting must not depend on audit availability (Council constraint).
- **Options:** Fix: best-effort, non-blocking audit emission after the state change. Fix lighter: an audit wrapper in callers (route/bootstrap CLI). Accept risk: the state stores themselves record the change. Defer to the CP-31 design.
- **Recommendation:** Defer to the CP-31 design. Any fix touches two frozen files and must be provably non-blocking for halt; it should not be done piecemeal. **Effort M.**

### F-108 — `/route` wall time not bounded by the dispatcher timeout
- **Summary:** In Windows stub evidence, a route call outlived the 3 s dispatcher timeout until killed at about 120 s, and late writes, grandchildren and orphans survived.
- **Code at 87aaf21:** **The row is stale relative to the code.** Commit a20f9a1 (2026-10-09, "CP-13 + F-108 reconciled series v3s2, Council B24-1") added `core/f108_supervision.py` (route-parent deadline protocol, `ROUTE_OVERHEAD_SECONDS`), `f108_launcher.py` (process-group kill via `killpg`, `start_new_session=True`), `f108_worker.py` and `f108_output.py`, and `core/route_entrypoint.py:589` calls `supervise()`. The supervision docstring says requests "expire UNCERTAIN" until the separately supervised launcher service is installed, and the Windows Job-object adapter is still gated (`f108_launcher.py:5,134`). The row still says G0 design only, with no implementation authorized.
- **Blocked by:** Linux host (B4) for real-tool and launcher evidence; B3 for review. Gate-blocked by F-114's test.
- **Options:** Update the row to record a20f9a1 as a partial remedy (POSIX design implemented, launcher not installed). Keep OPEN until host evidence. Close: not yet.
- **Recommendation:** Correct the register now (a record fix, no code change), then close only after Linux host evidence of bounded route time. **Effort S** (record) / **M** (host evidence).

### F-110 — A UTF-8 BOM hides a file from interpreter_trace
- **Summary:** The taint scanner reads files as plain `utf-8`, so a BOM file fails to parse and is reported only as INFO "unparsed".
- **Code at 87aaf21:** Still present. `tools/interpreter_trace.py:499` uses `encoding="utf-8"`, and `:501-502` returns INFO on `SyntaxError`/`UnicodeDecodeError`.
- **Blocked by:** none (tools/ is not frozen); the row says "no scanner fix authorized", so it needs an owner OK.
- **Options:** Fix: read with `utf-8-sig` and raise parse failures to HIGH (fail-closed). Accept risk (scanner evidence only). Close: no.
- **Recommendation:** Fix. It is a one-line encoding change plus making unparsed files a failing finding, so the scanner fails closed. **Effort S.**

### F-111 — ObjectionLog jams after two failed appends
- **Summary:** The checkpoint is fsynced before the SQLite transaction starts; after two such failures, every later objection is refused.
- **Code at 87aaf21:** Still present. `core/objection.py:301` `_append_checkpoint` comes before `:302` `BEGIN IMMEDIATE`, and `:267` raises "multiple uncommitted checkpoints". ObjectionLog still has no production caller (F-002).
- **Blocked by:** none (objection.py is not frozen or protected; see F-038); activation itself is gated by F-002.
- **Options:** Fix: take `BEGIN IMMEDIATE` before writing the checkpoint, or reconcile orphan checkpoints on startup. Accept risk until activation. Defer to C-4 activation work.
- **Recommendation:** Defer to the C-4 activation package, but list it as a required precondition. No live exposure while unwired. **Effort S-M.**

### F-114 — `late_spawn` test reads two different clocks
- **Summary:** The F-108 launcher test sets the admission deadline from the real clock and the launcher's fake clock separately, so a wall-clock step can make it fail falsely. It is gate-blocking.
- **Code at 87aaf21:** Still present. In `tests/test_f108_proposal.py:244`, `admit(..., time.time() + 5)` uses the real clock, `:246` sets `clock = [time.time()]` separately, and `:267-268` advances only the fake clock. The accepted `TEST-LATE-SPAWN.patch` is not applied.
- **Blocked by:** none for code (test-only). It needs the owner's per-commit OK plus Windows/Linux gate runs (B4 for the Linux gate).
- **Options:** Fix: apply the accepted test-only patch (single clock sample). Accept: no (it is a failed gate). Close after the gates pass.
- **Recommendation:** Apply the accepted patch on a branch/PR (test-only, already reviewed), then run both gates. It unblocks T2/T3. **Effort S.**

### F-117 — Service names folded for authorization but not for leases or claims
- **Summary:** `svc`, `SVC` and `svc.service` count as one service for authorization but can hold separate guard leases and claims.
- **Code at 87aaf21:** Still present. `core/recovery_authorization.py:132-136` `_norm` lowercases and strips `.service` (cited `:132`). `infrastructure/guards.py:95-100` keys on raw `service`. `persistent_guards.py:193` builds `recovery_claim:{service}:...` raw. `core/recovery_executor.py:78` regex ends in `$` with `.match()`, which accepts one trailing newline.
- **Blocked by:** Linux host (B4) to confirm systemd alias/case behavior. recovery_authorization.py is ScopeGuard-protected; infrastructure/ is not frozen.
- **Options:** Fix: normalize once at the step boundary (validate_step) and reject non-canonical names, and use `fullmatch`/`\Z`. Accept risk (pre-authorized list is root-set). Defer to host confirmation.
- **Recommendation:** Fix by rejecting non-canonical service names up front (lowercase, no `.service` suffix, `fullmatch`). This also neutralizes F-124 without needing host data. **Effort M.**

### F-120 — Windows trailing-dot/space alias can slip past ScopeGuard
- **Summary:** On Windows, `configs/services.yaml.` or `"services.yaml "` may not be matched against an absent protected name, while Windows resolves them to the same file.
- **Code at 87aaf21:** Still present. `security/scope_guard.py` has no trailing dot/space normalization (grep finds none). `configs/services.yaml` is still listed at `:69`. Not re-probed by me.
- **Blocked by:** frozen security/scope_guard.py. Windows-only; the target is Ubuntu.
- **Options:** Fix: on Windows, strip trailing dots/spaces per path component before comparing, or refuse such names. Accept risk (target is Linux; other boundaries apply). Close as N/A-for-target.
- **Recommendation:** Accept risk / N/A for the Ubuntu target, recorded as Windows-dev-only. Revisit only if Windows deployment is ever planned. **Effort S** (record).

### F-121 — ScopeGuard does not protect `.git/config`
- **Summary:** `.git/hooks/` is blocked, but `.git/config` (which can name hooks paths or fsmonitor commands that Git will execute) is not.
- **Code at 87aaf21:** Still present. `security/scope_guard.py:103-108` patterns include `\.git/hooks/` only; no `.git/config`.
- **Blocked by:** frozen security/scope_guard.py (+ protected_state_registry lockstep).
- **Options:** Fix: add a `\.git/(config|hooks/)` pattern, or block all of `.git/`. Accept risk (no JARVIS write path to .git shown). Defer to the next security/* change.
- **Recommendation:** Fix in the next security/* unfreeze, preferably blocking all of `.git/`. Cheap, and it closes a known code-execution vector class. **Effort S.**

### F-123 — Audit append and verify slow down as the log grows, under a lock
- **Summary:** Each append and each `verify_chain()` reads the whole chain while holding the cross-process lock: about 6.7 s/append at 50k rows, and a writer can hit the 30 s lock timeout.
- **Code at 87aaf21:** Still present. `core/audit_log.py:346` `_checkpoint_lock(timeout=30.0)`, `:394` append holds it, `:569-573` `verify_chain` holds it. `core/bootstrap.py:91` runs verify_chain in every preflight, and the sweep runs preflight. Benchmarks not rerun.
- **Blocked by:** frozen core/audit_log.py (DEC-13 reopening). B4 for production-scale numbers.
- **Options:** Fix: incremental verification from the last verified checkpoint (A7 P1-P3; note that P1 weakens outside-writer detection). Accept risk with log rotation/archival. Defer until a log size threshold is measured on the host.
- **Recommendation:** Defer with a measured threshold. Benchmark on the target host first; if confirmed, reopen audit_log.py for incremental verification together with F-103/F-107 work. **Effort L.**

### F-124 — Case-insensitive LIKE cross-matches `SVC` and `svc` claims
- **Summary:** The sweep's claim scan uses SQLite `LIKE`, which ignores ASCII case, so a sweep for one service can pick up and terminate another service's claim.
- **Code at 87aaf21:** Still present. `infrastructure/persistent_guards.py:200-213` uses `LIKE ? ESCAPE` (escaping handles `%`/`_`, not case), and grep finds no `PRAGMA case_sensitive_like` or `GLOB` in core/ or infrastructure/.
- **Blocked by:** none (infrastructure/ is not frozen).
- **Options:** Fix: add an exact prefix check in Python on returned rows, or use `substr(resource_key,1,n)=?`. Fix indirectly via F-117 canonical names. Accept risk (needs mixed-case pairs).
- **Recommendation:** Fix with an exact-prefix filter on the returned rows. A two-line change in a non-frozen file with an easy regression test. **Effort S.**

---

## Summary table

| ID | Recommendation | Blocked by | Effort |
|---|---|---|---|
| F-019 | Fix (freeze collections in `__post_init__`) | none (needs owner OK; F4 said no change) | S |
| F-020 | Defer with F-049 | frozen autonomy.py; B3 | L |
| F-021 | Accept risk + doc note | frozen bootstrap.py if code | S |
| F-022 | Defer to next bootstrap unfreeze | frozen bootstrap.py | S |
| F-023 | Accept risk (single writer) | frozen audit_log.py | S |
| F-024 | Partial fix (identity.py), accept mission_id part | identity.py protected; frozen mission_runner.py | S |
| F-025 | Fix + trim resolved sub-claim | none | S |
| F-026 | Defer to outside reviewer; re-scope to B-2/C-4 | B3 | M |
| F-027 | Disclosure-only fix | none | S |
| F-028 | Small fix (try/finally + warning), then close | none | S |
| F-035 | Classification design (likely EXEMPT with rationale) | frozen security/* | M |
| F-038 | Fix (add 3 modules to protected lists) | frozen security/* | S |
| F-046 | Keep OPEN; host validation (repo work done) | B4 | M |
| F-049 | Defer as A5-activation precondition | frozen autonomy.py; B3 | L |
| F-050 | Narrow fix: reject `service` on consume path | none (full fix: campaign_state.py frozen) | S |
| F-076 | Accept risk + constants-equal test | none | S |
| F-090 | Runbook correction now; validate on host | B4 + B3; scope_guard.py frozen for code part | M |
| F-094 | Sweep preflight profile at next bootstrap unfreeze | frozen bootstrap.py; B4 | M |
| F-101 | Standalone read-only reconciler first | none (preflight wiring: bootstrap.py frozen) | M |
| F-104 | Fix via CP-12 (allowlisted child env); fix citations | frozen security/exec_verify.py | M |
| F-106 | Defer to CP-31 design | frozen safety.py, autonomy.py | M |
| F-108 | Correct register (a20f9a1 partial remedy); close after host evidence | B4, B3; F-114 | S / M |
| F-110 | Fix (utf-8-sig + fail-closed on unparsed) | none (needs owner OK) | S |
| F-111 | Defer to C-4 activation as precondition | none (activation: F-002) | S-M |
| F-114 | Apply accepted test-only patch; run gates | none (owner per-commit OK; B4 for Linux gate) | S |
| F-117 | Fix: reject non-canonical service names up front | B4 to confirm; recovery_authorization.py protected | M |
| F-120 | Accept / N/A for Ubuntu target (Windows-only) | frozen scope_guard.py | S |
| F-121 | Fix at next security/* unfreeze (block `.git/`) | frozen scope_guard.py | S |
| F-123 | Defer pending host benchmark; then reopen audit_log.py | frozen audit_log.py; B4 | L |
| F-124 | Fix: exact-prefix filter on scan results | none | S |
| F-134 | DECIDED (owner, 2026-11-28: Medium, handled with F-132); only on PR #3, not master | — | — |