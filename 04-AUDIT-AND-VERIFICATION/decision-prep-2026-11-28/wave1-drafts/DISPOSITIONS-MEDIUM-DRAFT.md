# DRAFT rev2. Proposals only, not decisions. Corrected by Codex (gpt-6.2-sol) after independent review R-xcheck-medium-r1, 2026-11-28.

All 30 open Medium findings were checked at `87aaf21`. Files that need explicit authorization to change: the DEC-13 frozen modules `core/safety.py`, `core/autonomy.py` and `core/audit_log.py`; `core/campaign_state.py` (frozen by A4 G1-review-v6); and the protected files `core/mission_runner.py`, `core/bootstrap.py`, `core/tool_registry.py` and `security/*`. (Claude correction, 2026-11-28.) The November 28 instruction to resume work is treated here as permission to resume the review. A change to a frozen file still needs explicit authorization.

Source: `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md` at `87aaf21`. Code paths are relative to `01-CORE-ENGINE/`. PR evidence is from the local refs and review records. The Council and PR-body citations refer to the audit followups.

## Count

I parsed every `| F-xxx |` table row and every `### F-xxx` heading. **30 findings are classified Medium and still open** (status `OPEN`, `OPEN candidate` or `WAITING_FOR_COUNCIL`):

F-019, F-020, F-021, F-022, F-023, F-024, F-025, F-026, F-027, F-028, F-035, F-038, F-046, F-049, F-050, F-076, F-090, F-094, F-101, F-104, F-106, F-108, F-110, F-111, F-114, F-117, F-120, F-121, F-123, F-124.

Medium rows excluded by status: F-034 (ACCEPTED RISK), F-052 (ACKNOWLEDGED, DOCUMENTED), F-036/039/041/042/047/048/051/053/055/059/070-073/075/089 (FIXED), and F-045 (N/A). F-074 is Medium-Low and FIXED (`FINDINGS.md:257`). No Medium-Low or Low-Medium row is still open.
**F-134 (CAND-03)** is outside the 30 at `87aaf21`. Approved PR #3 (`c9c8c42`, `FINDINGS.md:317`) carries the candidate row. PR #12 is stacked on #3 and records Aditya's November 28 ruling of Medium severity and handling with F-132 (`90ef598`, `FINDINGS.md:317,351`). The row remains `OPEN candidate` and `REPRODUCED`.

**Owner decisions recorded on 2026-11-28 (all pending Javed's check)**

- PRs #3–#10 APPROVE. For PR #7, F-008 option (b) is default off with explicit operator opt-in.
- PR #11 APPROVE, merge after #1. PR #1 DEFER until a real Linux Gate B PASS.
- F-015 sub-claim 2 DEFER to the ObjectionLog wiring work. Resolve it before wiring ObjectionLog into production, alongside F-111.
- F-016 verify-only. Test PR #13 (`ffeabb9`) records reproduction. F-017 is a Linux-host task in the same Gate B window.
- CAND-03 is F-134, rated Medium and handled with F-132. PR #12 records the ruling on top of PR #3.

The supplied owner record matches the local decision pack (`0290719`, `JARVIS-DECISION-PACKS-2026-11-27.md:8,13`).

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
- **Blocked by:** The selected controller design is held for external human security review (B3). Wiring in `core/autonomy.py` needs a DEC-13 reopening. See `REMEDIATION_STATE.md:173-176` and `HANDOVER.md:19385`.
- **Options:** Defer with F-049. After review and authorization, use the selected isolated trusted controller with polkit inside it for dial raises, and address `permits_planning()` wiring.
- **Recommendation:** Defer with F-049 until the external review and the required code authorization. **Effort L.**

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
- **Code at 87aaf21:** `f29ae15` made `high_risk_actions` required at both cycle entry points (`core/continuous_cycle.py:252,482`; `:504` passes it through). This resolves the empty-default claim in `FINDINGS.md:136`. The diff changed the signatures, and registry wiring remains unverified. `RenderedLesson` has no validation (`core/plan_safety.py:182-186`). The confidence call and numeric conversion can raise uncaught exceptions (`:201-215`).
- **Blocked by:** none (plan_safety.py is not on the frozen list. Note that F-038 says it is not even ScopeGuard-protected).
- **Options:** Fix: validate the lesson's field shape and numeric values, and skip malformed rules in `sanitize_lessons()`. Keep strategy membership checks against the caller's `allowed` set there, with `ALLOWED_STRATEGIES` as the default (`core/plan_safety.py:170-215`). Defer the sanitizer change if needed.
- **Recommendation:** Fix the sanitizer and keep the `allowed=` override working. Update the row to mark the empty-default sub-claim resolved and retain the remaining gaps. **Effort S.**

### F-026 — Campaign folders lack G0/G1 review pairs
- **Summary:** Some governance folders have a design (G0) but no independent review (G1), or the other way round.
- **Code at 87aaf21:** `campaigns/B2-tool-registry/` and `campaigns/C4-disagree-loudly/` each have `G0-design.md` and no G1 file. `campaigns/A5-event-class-taxonomy/` has a matched contract pair and an unpaired `G1-review-checker-implementation.md:1` (`FINDINGS.md:137`). The two directories named in `HANDOVER.md:10446`, `campaigns/A5-decision4-evidence-closure/` and `campaigns/historical-decisions-retrospective/`, still use neither naming convention.
- **Blocked by:** Outside reviewer (B3) for independent review artifacts. Open point: confirm whether the G0/G1 pairing requirement applies to the evidence-closure and retrospective folders.
- **Options:** Get independent G1 artifacts for B-2 and C-4 and locate or document the missing A5 implementation G0. Ask the owner whether existing records satisfy any of the gaps. Defer to the B3 reviewer's queue.
- **Recommendation:** Defer to the outside reviewer (B3). Retain the B-2 and C-4 gaps, the unpaired A5 implementation G1, and the two naming cases pending a scope check. **Effort M.**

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
- **Options:** Add `try/finally` and a manual-use warning to improve cleanup and disclosure. To address direct task creation outside the gates, route it through the gates, replace it with a simulation, or ask the owner to accept the remaining behavior (`capabilities/scheduling_demo.py:1-6,35-54`; `FINDINGS.md:139`).
- **Recommendation:** Add cleanup and a warning if the real demo is retained. Keep the finding open until direct task creation outside the gates is addressed or the owner explicitly accepts it. **Effort S** for cleanup and disclosure.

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
- **Summary:** The accepted repository remedy provides a polkit grant for `jarvis-recovery-demo.service`. Installation and live validation still need a Linux target host.
- **Code at 87aaf21:** The opening claim in `FINDINGS.md:179` is stale. The same row records acceptance of the repository remedy. `HARDWARE_RUNBOOK.md:456-535,560-564` contains the Stage 10 practice unit and exact policy. The recovery action uses `ExecutableBinding` (`core/recovery_executor.py:140-166`).
- **Blocked by:** Linux target host (B4). Host installation, live validation, production activation and finding closure each have separate authorization gates (`HANDOVER.md:12251-12257`). F-093 and F-094 also block end-to-end recovery validation (PR #1 at `370f8c5`, `HARDWARE_RUNBOOK.md:850-860`).
- **Options:** Keep OPEN as environment-limited. After installation and validation are authorized, verify the practice-unit grant. Run the end-to-end check once F-093 and F-094 are cleared.
- **Recommendation:** Record the repository remedy as complete and keep the finding OPEN. Seek separate approval for each host step and for activation and closure. **Effort M** on the host.

---

### F-049 — Unauthenticated autonomy raise plus unauthenticated handoff could combine
- **Summary:** An in-process caller could raise the dial with `operator=True` (F-020) and plant a service-bearing Tier-2 step in a handoff (F-050), which might then reach recovery dispatch without an approver.
- **Code at 87aaf21:** The source-level chain remains. `core/autonomy.py:103,116` uses the boolean raise gate. `core/coordinator.py:371-378` reads the handoff without checking producer authority or plan safety, and `core/continuous_cycle.py:330,372-374` reads it, copies the steps and validates the plan graph. Other recovery gates still apply. The register's `WAITING_FOR_COUNCIL` label predates the owner's current decision role.
- **Blocked by:** The isolated trusted controller design is held for external human security review (B3). Changes to frozen files require authorization (`REMEDIATION_STATE.md:173-176`; `HANDOVER.md:19385`).
- **Options:** Defer with F-020 and F-050. After review and authorization, pursue the selected controller design: polkit inside the controller for dial raises, and the controller for handoff-producer trust.
- **Recommendation:** Keep the selected design on hold for external review and carry the finding as an A5 activation precondition for the owner. **Effort L.**

### F-050 — Coordinator walks any well-formed ACTIVE handoff regardless of who wrote it
- **Summary:** `_consume_active_handoff()` cannot tell its own earlier handoff from one written by another process with access to the same campaign-state DB, including service-bearing steps.
- **Code at 87aaf21:** `core/coordinator.py:371-378` describes a read with no authorization or plan-safety check. `core/continuous_cycle.py:330` reads the handoff and `:372-374` copies and graph-validates the recorded steps without rejecting a `service` key. The `:73` claim about translation covers the production side.
- **Blocked by:** The F-020/F-049 external security review hold explicitly includes F-050 (`HANDOVER.md:15233-15236,19385`). Changes to frozen files such as `core/campaign_state.py` would also need authorization.
- **Options:** Defer with the controller design. After review, consider rejecting service-bearing steps on the consume path as a narrow safeguard. Producer trust still needs the selected controller.
- **Recommendation:** Keep the narrow safeguard within the existing hold and take F-050 through external review with F-020 and F-049. **Effort S** for the narrow safeguard.

### F-076 — SQLite cold-open retry logic is duplicated
- **Summary:** The same 6-attempt backoff exists in two places, synced only by convention.
- **Code at 87aaf21:** Still present. `core/idempotency.py:133,141` and `infrastructure/persistent_guards.py:131,139`; the comment says it "matches" the other. campaign_state.py has its own F-054 retry, so the old claim that it lacks one is obsolete (already noted in the row).
- **Blocked by:** none (consolidation was "not authorized, F3", so it needs an owner OK). Touching campaign_state.py too would be frozen.
- **Options:** Fix: shared helper in a new module. Accept risk: maintenance smell, no safety effect. Close as won't-fix with a cross-reference test asserting the constants match.
- **Recommendation:** Accept risk plus a small test that pins both constants equal. Consolidating shared retry code in safety stores is not worth a review cycle. **Effort S.**

### F-090 — Runbook ownership lets the jarvis user replace the app root and protected dirs
- **Summary:** The runbook makes `/srv/jarvis` and `/srv/jarvis/app` jarvis-owned, so protected files can be swapped by renaming their writable parents. Unconfined `sudo -u jarvis` steps run outside systemd hardening. ScopeGuard's report checks only immediate parents.
- **Code at 87aaf21:** `HARDWARE_RUNBOOK.md:76,103,175-179,236,703` still shows broad ownership, unconfined `sudo -u jarvis` steps and a reference to the missing root `requirements.txt`. `security/scope_guard.py:282-297` checks only immediate parents. PR #1 at `370f8c5` already documents the root-owned app and ancestors, explicit writable paths and corrected dependency path (`HARDWARE_RUNBOOK.md:68-83,321-341`).
- **Blocked by:** Aditya deferred PR #1 until a real Linux Gate B PASS. Javed's check is pending. The F-090 sequence also requires independent security/deployment review and Linux ownership, rename and runtime-write evidence (`FINDINGS.md:273`). Any ancestor-chain preflight change needs separate authorization for frozen `security/scope_guard.py`.
- **Options:** Use the existing PR #1 runbook remedy after its hold clears. Consider an ancestor-chain preflight change as a separate protected-code proposal.
- **Recommendation:** Keep F-090 OPEN and use PR #1 for the runbook correction. Review the full command sequence and retain the Linux checks before disposition. **Effort M.**

### F-094 — Confined sweep fails preflight because the workspace is read-only
- **Summary:** The Stage 9b sweep unit allows writes only to `/srv/jarvis/data`, but shared preflight requires the workspace to be writable, so the sweep never publishes a heartbeat.
- **Code at 87aaf21:** Still present. `HARDWARE_RUNBOOK.md:382-384` (`ReadWritePaths=/srv/jarvis/data`). `core/bootstrap.py:110,142-143` (citations moved from 107/130-131). `core/reconciliation_sweep.py:129-131` returns before sweep/heartbeat when preflight fails.
- **Blocked by:** The approved P1 design is held behind the F-090 review and commit sequence and F-092's real Linux Gate B PASS, independent security review and separate disposition (`FINDINGS.md:277`). PR #1 explicitly leaves F-094 unresolved (`370f8c5`, `HARDWARE_RUNBOOK.md:592-596`). Follow the approved P1 scope and preserve frozen modules.
- **Options:** Wait for the F-090/F-092 sequence, then take the approved P1 design through its implementation and review gates. Preserve the sweep's confinement, existing write paths and preflight.
- **Recommendation:** Keep F-094 OPEN as a deployment blocker. Follow the approved P1 path once the hold clears and validate the confined sweep and heartbeat on Linux. **Effort M.**

### F-101 — A crash can leave the ledger COMPLETE while audit shows UNKNOWN
- **Summary:** MissionRunner marks the idempotency ledger complete before writing the audit OUTCOME, so a crash in between makes the two stores disagree, and nothing reports it.
- **Code at 87aaf21:** `core/mission_runner.py:1425-1430` writes the ledger before the audit outcome at `:1461,1482`. `FINDINGS.md:284` records the source-traced gap. CP-10 v5 already has a reviewed three-path reconciler proposal and Linux evidence (`COUNCIL-B56/RESULT.md:26-30`).
- **Blocked by:** B56-4 requires a separate implementation decision on CP-10 v5's exact candidate and actual parent, followed by the required review and checks.
- **Options:** Present the existing CP-10 v5 read-only preflight reporting proposal for that decision, or defer it. Reconciliation writes and retry authority remain outside its scope.
- **Recommendation:** Use the existing CP-10 v5 proposal for the implementation decision. Keep F-101 OPEN pending that process. **Effort M.**

### F-104 — Child processes inherit the daemon environment
- **Summary:** Recovery, health-probe and Codex child processes inherit their launching process's environment. This can expose credentials, but actual disclosure is unproved.
- **Code at 87aaf21:** Recovery actions and probes omit `env` (`core/recovery_executor.py:159-166,217-224`), as does ordinary Codex dispatch (`core/codex_cli_dispatcher.py:239-255`). `ExecutableBinding.run()` already forwards keyword arguments (`security/exec_verify.py:101-106`). Managed Codex has its own `Popen` (`core/f108_output.py:23-28`). The separately managed launcher starts the worker with its inherited environment (`core/f108_launcher.py:139-143`), and the worker adds F-108 keys (`core/f108_worker.py:72-75`).
- **Blocked by:** CP-12 r3 is an accepted six-path proposal and needs a separate implementation decision. Its scope excludes `security/exec_verify.py`. Target-host proof is outstanding for the service account's HOME and credentials, minimal-environment Codex operation, and practice-unit action, probe and polkit behavior (`COUNCIL-B55/RESULT.md:11-17`; `COUNCIL-B58/RESULT.md:25`).
- **Options:** Use the reviewed target-host proof plan, then bring the exact CP-12 packet back for an implementation decision. Use an explicit minimal environment at the covered spawn sites and review needed keys individually. Track launcher-to-worker inheritance in its own scope.
- **Recommendation:** Keep F-104 OPEN. Gather the host evidence and use the existing CP-12 packet for the separate implementation decision. **Effort M.**

### F-106 — Halt, autonomy and sweep state changes bypass the audit log
- **Summary:** `trip()`, `set_level()` and the reconciliation sweep change safety state without writing audit rows.
- **Code at 87aaf21:** Still present. `core/safety.py:176` `trip`, `core/autonomy.py:102` `set_level`; grep finds no `audit` reference in safety.py, autonomy.py or reconciliation_sweep.py.
- **Blocked by:** frozen core/safety.py and core/autonomy.py (DEC-13). Halting must not depend on audit availability (Council constraint).
- **Options:** Fix: best-effort, non-blocking audit emission after the state change. Fix lighter: an audit wrapper in callers (route/bootstrap CLI). Accept risk: the state stores themselves record the change. Defer to the CP-31 design.
- **Recommendation:** Defer to the CP-31 design. Any fix touches two frozen files and must be provably non-blocking for halt; it should not be done piecemeal. **Effort M.**

### F-108 — `/route` wall time not bounded by the dispatcher timeout
- **Summary:** In Windows stub evidence, a route call outlived the 3 s dispatcher timeout until killed at about 120 s, and late writes, grandchildren and orphans survived.
- **Code at 87aaf21:** `FINDINGS.md:291` is stale. `a20f9a1` added parent supervision and the separate launcher, worker and output modules. `core/route_entrypoint.py:589` imports `supervise()` and `:591` calls it. The parent deadline and separate launcher are in `core/f108_supervision.py:1-4,186-226`. The launcher refuses Windows (`core/f108_launcher.py:133-138`), and its production containment verifier always returns `False` (`:177-194`).
- **Blocked by:** A reviewed production containment verifier tied to the target host's process lifecycle, a real Linux/systemd host (B4), independent review (B3) and separate operational and closure dispositions (`COUNCIL-B24/RULING.md:10-13,24-31`). F-114 remains a separate gate item addressed by PR #5.
- **Options:** Correct the register to show the partial remedy. Seek review of the target-host verifier and collect real-tool evidence of bounded route time and descendant cleanup on timeout and refusal.
- **Recommendation:** Keep F-108 OPEN. Record the partial remedy and require the reviewed verifier, target-host cleanup and timing evidence, and a separate disposition before closure. **Effort S** for the record and **M** for host evidence. Verifier work needs its own estimate.

### F-110 — A UTF-8 BOM hides a file from interpreter_trace
- **Summary:** The taint scanner reads files as plain `utf-8`, so a BOM file fails to parse and is reported only as INFO "unparsed".
- **Code at 87aaf21:** `tools/interpreter_trace.py:497-502` reads plain UTF-8 and reports syntax, decoding and I/O failures as INFO. The CLI exits 1 only for CRITICAL findings (`:588-613`). PR #10 at `776866f` adds a strict expected-failure BOM test (`tests/test_fable_periph_interpreter_trace.py:480-487`).
- **Blocked by:** Owner authorization for a production scanner fix. PR #10's test coverage is approved and awaits Javed's check.
- **Options:** Read source with `utf-8-sig`. Decide whether unreadable or unparseable inputs must fail the gate. If so, use an explicit nonzero exit rule for those scan failures. Update PR #10's BOM test expectation when the behavior is fixed.
- **Recommendation:** Propose BOM support and an explicit nonzero exit for scan failures, with tests for the CLI contract. Reuse the coverage in PR #10. **Effort S.**

### F-111 — ObjectionLog jams after two failed appends
- **Summary:** Two consecutive failures after the checkpoint write can cause later objection recordings to be refused. The evidence used injected failures at transaction start.
- **Code at 87aaf21:** `core/objection.py:289-319` writes the checkpoint before `BEGIN IMMEDIATE` and the commit. `:255-268` refuses multiple uncommitted checkpoints. ObjectionLog has no production caller (F-002; `FINDINGS.md:294`). Approved PR #6 covers F-015 sub-claims 1 and 3. Aditya deferred sub-claim 2 to ObjectionLog wiring and requires it before production wiring.
- **Blocked by:** F-002's separate activation decision. Before wiring, F-111 and F-015 sub-claim 2 need evidence and review of refusal and recovery authority, including whether the F-107 admission hold applies (`FINDINGS.md:294`).
- **Options:** Starting the transaction before the checkpoint removes the transaction-start failure window. A crash or other failure before commit can still leave an orphan checkpoint. Review a durability and recovery design that handles that gap and preserves rollback detection.
- **Recommendation:** Carry both preconditions into the C-4 wiring proposal. Demonstrate the single-orphan behavior after a process is killed following the checkpoint write, and the behavior after two consecutive post-checkpoint failures. Review refusal and recovery authority before wiring. **Effort S-M.**

### F-114 — `late_spawn` test reads two different clocks
- **Summary:** The F-108 launcher test sets the admission deadline from the real clock and the launcher's fake clock separately, so a wall-clock step can make it fail falsely. It is gate-blocking.
- **Code at 87aaf21:** Admission and the launcher sample separate wall clocks (`tests/test_f108_proposal.py:244-248,267-268`). Approved PR #5 at `4d976b7` uses one test-owned clock (`:244-249`). Its PR record reports 28 passed and 1 skipped on the focused Windows run, and 1,661 passed and 19 skipped on the full WSL Linux run (`PR-BODY-f114.md:6-9`). The historical T2 failure remains recorded and its cause unproven (`FINDINGS.md:297`).
- **Blocked by:** PR #5 awaits Javed's check. T2/T3 remain held pending their exact-tree gate evidence, independent review and separate disposition (`FINDINGS.md:297`).
- **Options:** Use the existing test-only PR #5. Review and record its test results separately from the historical failed gate and any T2/T3 disposition.
- **Recommendation:** Use PR #5 for the fix and keep the separate gate and disposition requirements. **Effort S.**

### F-117 — Service names folded for authorization but not for leases or claims
- **Summary:** `svc`, `SVC` and `svc.service` count as one service for authorization but can hold separate guard leases and claims.
- **Code at 87aaf21:** Authorization lowercases, trims and strips `.service` (`core/recovery_authorization.py:132-137`). Leases and claims key on the raw service (`infrastructure/guards.py:95-102`; `infrastructure/persistent_guards.py:192-193`). The service validator uses `.match()` with a `$` anchor, which can accept a trailing newline (`core/recovery_executor.py:78,112`).
- **Blocked by:** Linux host (B4) to verify systemd alias and case behavior. The `validate_step()` route touches frozen `core/mission_runner.py:455,507-515`. `core/recovery_authorization.py` is ScopeGuard-protected if a change there is needed.
- **Options:** After confirming target-host name semantics, require canonical names for new steps at admission and use whole-string validation. Review how to handle existing durable claims, which F-124's exact-prefix scan also needs to cover. Defer until host confirmation and code authorization.
- **Recommendation:** Confirm host behavior, then seek authorization for admission validation. Keep F-124's scan fix separate so existing claims are covered. **Effort M.**

### F-120 — Windows trailing-dot/space alias can slip past ScopeGuard
- **Summary:** On Windows, `configs/services.yaml.` or `"services.yaml "` may not be matched against an absent protected name, while Windows resolves them to the same file.
- **Code at 87aaf21:** ScopeGuard still lists `configs/services.yaml` at `security/scope_guard.py:69` and lacks trailing dot/space normalization. PR #10 at `776866f` adds Windows coverage, including strict expected failures for the absent-file aliases (`tests/test_fable_periph_scope_guard.py:97-110`). The approved PR changes tests only.
- **Blocked by:** frozen security/scope_guard.py. Windows-only; the target is Ubuntu.
- **Options:** Propose Windows path normalization or refusal of aliased names, using the PR #10 tests. Alternatively, propose accepting the Windows development risk for the Ubuntu deployment target.
- **Recommendation:** Propose accepting the Windows development risk for the Ubuntu deployment target. Leave the finding open pending the owner's disposition. **Effort S** to record.

### F-121 — ScopeGuard does not protect `.git/config`
- **Summary:** `.git/hooks/` is blocked, but `.git/config` (which can name hooks paths or fsmonitor commands that Git will execute) is not.
- **Code at 87aaf21:** `security/scope_guard.py:66-108` shows the exact paths and the `.git/hooks/` pattern with no `.git/config` coverage. PR #10 at `776866f` adds a strict expected-failure test (`tests/test_fable_periph_scope_guard.py:203-211`) and leaves the guard unchanged.
- **Blocked by:** Frozen `security/scope_guard.py`. The registry lockstep test compares exact source paths with `FORBIDDEN_RELATIVE` (`tests/test_protected_state_registry.py:39-43`). A pattern-only edit needs no registry sync under that test.
- **Options:** Add a `FORBIDDEN_PATTERNS` rule covering `.git/config` or propose a broader `.git/` rule. Update PR #10's expected failure when the behavior is fixed. Defer to the next authorized `security/*` change.
- **Recommendation:** Propose protecting `.git/config` in the next authorized `security/*` change and reuse PR #10's test. **Effort S.**

### F-123 — Audit append and verify slow down as the log grows, under a lock
- **Summary:** Each append and each `verify_chain()` reads the whole chain while holding the cross-process lock: about 6.7 s/append at 50k rows, and a writer can hit the 30 s lock timeout.
- **Code at 87aaf21:** Still present. `core/audit_log.py:346` `_checkpoint_lock(timeout=30.0)`, `:394` append holds it, `:569-573` `verify_chain` holds it. `core/bootstrap.py:91` runs verify_chain in every preflight, and the sweep runs preflight. Benchmarks not rerun.
- **Blocked by:** frozen core/audit_log.py (DEC-13 reopening). B4 for production-scale numbers.
- **Options:** Fix: incremental verification from the last verified checkpoint (A7 P1-P3; note that P1 weakens outside-writer detection). Accept risk with log rotation/archival. Defer until a log size threshold is measured on the host.
- **Recommendation:** Defer with a measured threshold. Benchmark on the target host first; if confirmed, reopen audit_log.py for incremental verification together with F-103/F-107 work. **Effort L.**

### F-124 — Case-insensitive LIKE cross-matches `SVC` and `svc` claims
- **Summary:** The sweep's claim scan uses SQLite `LIKE`, which ignores ASCII case, so a sweep for one service can pick up and terminate another service's claim.
- **Code at 87aaf21:** The sweep finds services in stored claim payloads (`infrastructure/persistent_guards.py:507-529`) and scans each service's raw claim keys with case-insensitive `LIKE` (`:192-219,548-557`). The escaping handles SQL wildcards. Existing mixed-case claims stay in scope even if F-117 changes future admission (`FINDINGS.md:300,307`).
- **Blocked by:** none (infrastructure/ is not frozen).
- **Options:** Require an exact prefix in the scan, either by filtering returned keys or by exact SQL prefix comparison. Cover claims already stored with mixed-case names.
- **Recommendation:** Add an exact-prefix filter to the scan and verify it against existing mixed-case durable claims. **Effort S.**

---

## Summary table

| ID | Recommendation | Blocked by | Effort |
|---|---|---|---|
| F-019 | Fix (freeze collections in `__post_init__`) | none (needs owner OK; F4 said no change) | S |
| F-020 | Defer with F-049 under selected controller design | B3 review hold; frozen autonomy.py | L |
| F-021 | Accept risk + doc note | frozen bootstrap.py if code | S |
| F-022 | Defer to next bootstrap unfreeze | frozen bootstrap.py | S |
| F-023 | Accept risk (single writer) | frozen audit_log.py | S |
| F-024 | Partial fix (identity.py), accept mission_id part | identity.py protected; frozen mission_runner.py | S |
| F-025 | Fix sanitizer, preserve `allowed=`, mark empty default resolved | none | S |
| F-026 | Defer to outside review and retain B-2, C-4, A5 and the naming scope question | B3 | M |
| F-027 | Disclosure-only fix | none | S |
| F-028 | Improve cleanup and disclosure, keep open pending disposition of direct task creation | Owner disposition for closure | S |
| F-035 | Classification design (likely EXEMPT with rationale) | frozen security/* | M |
| F-038 | Fix (add 3 modules to protected lists) | frozen security/* | S |
| F-046 | Keep OPEN as environment-limited, repository remedy complete | B4; separate gates; F-093/F-094 for end-to-end validation | M |
| F-049 | Carry the selected controller design as an A5 activation precondition | B3 review hold; frozen-file authorization | L |
| F-050 | Defer consume-path safeguard with controller design | B3 review hold; frozen-file authorization if needed | S |
| F-076 | Accept risk + constants-equal test | none | S |
| F-090 | Use existing PR #1 and keep OPEN | Real Linux Gate B PASS, Javed's check, security/deployment review | M |
| F-094 | Keep OPEN and follow approved P1 design when released | F-090 review and commit, F-092 Gate B and review/disposition, B4 | M |
| F-101 | Use reviewed CP-10 v5 proposal | Separate decision on exact candidate and parent | M |
| F-104 | Use CP-12 r3 with per-key review | Target-host proofs and separate implementation decision | M |
| F-106 | Defer to CP-31 design | frozen safety.py, autonomy.py | M |
| F-108 | Record partial remedy, keep OPEN through host proof and separate disposition | Reviewed verifier, B4, B3; PR #5 addresses F-114 | S / M for record and host evidence |
| F-110 | Propose BOM support and explicit failing exit on scan errors; reuse PR #10 coverage | Owner authorization for production fix | S |
| F-111 | Carry F-111 and F-015 sub-claim 2 into C-4 wiring | Evidence, authority review and F-002 activation decision | S-M |
| F-114 | Use approved test-only PR #5; track T2/T3 separately | Javed's check; separate T2/T3 gates and disposition | S |
| F-117 | Confirm host name semantics, then propose admission validation | B4; frozen mission_runner.py for `validate_step()` | M |
| F-120 | Propose accepting Windows development risk for Ubuntu target; PR #10 covers it | Owner disposition; frozen scope_guard.py if code changes | S |
| F-121 | Propose a `.git/config` pattern using PR #10 coverage | Frozen scope_guard.py | S |
| F-123 | Defer pending host benchmark; then reopen audit_log.py | frozen audit_log.py; B4 | L |
| F-124 | Apply an exact-prefix filter to scans of stored claims | none | S |
| F-134 | Owner ruling: Medium, handle with F-132. PR #12 records it on top of PR #3. Outside the 30 | Javed's check | — |