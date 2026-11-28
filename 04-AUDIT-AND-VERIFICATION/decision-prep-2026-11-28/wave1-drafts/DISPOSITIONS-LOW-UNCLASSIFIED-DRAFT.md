# DRAFT rev2. Proposals only, not decisions. Corrected by Codex (gpt-6.2-sol) after independent review R-xcheck-low-unclassified-r1, 2026-11-28.

Scope: every finding in `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md` (master `87aaf21`) whose disposition is OPEN, OPEN candidate, PARTIALLY ADDRESSED or WAITING, and whose severity is **Low** or **not clearly classified**. P0, High and Medium rows are skipped. Code paths are relative to `01-CORE-ENGINE/`. Each "current state" line comes from reading the file at 87aaf21 unless it names a PR or a later record. Aditya makes disposition decisions and Javed does the second-person check. The owner calls below are quoted in substance for context.

Counts: **15 Low** (F-029, F-037, F-079, F-080, F-087, F-092, F-095, F-119, F-122, F-125, F-126, F-127, F-128, F-129, F-130) + **9 unclassified** (F-031, F-032, F-033 "Unknown"; F-086 "Informational"; F-097 "Pending review"; F-112, F-113, F-115, F-116 "Pending (Council)") = **24**. F-115 has an existing owner deferral.

Blocker key: **PROT** = protected/frozen file; **B4** = needs a Linux host; **B3** = needs an outside reviewer; **none**.
Open PRs that touch these rows at the reviewed checkout: draft PR #1 carries the F-092 drain and the F-095 template correction. Approved PR #4 carries the F-112 and F-116 register notes, PR #8 carries the F-130 documentation correction, and PR #10 carries tests related to F-122, F-127 and SSRF. These PRs were unmerged.

**Aditya's recorded calls on 2026-11-28 (all pending Javed's second-person check)**

- PRs #3 through #10 APPROVE, with F-008 option b for #7. PR #11 APPROVE, merge after #1. PR #1 DEFER until a real Linux Gate B PASS (B4), with Javed's review required for merge. F-017 shares that Gate B run. The earlier owner instruction put the F-095 correction in PR #1 if still correct. It is included there.
- F-015 sub-claim 2 DEFER until the ObjectionLog wiring work. It must be fixed before ObjectionLog is wired into the production Runtime.
- F-016 verify only. Test-only PR #13 reproduced the bootstrap gap.
- F-017 is a Linux-host verification task to run with PR #1's Gate B.
- CAND-03 is F-134, Medium, to be handled with F-132. PR #12 records this ruling on top of PR #3.

Sources for the owner calls: `JARVIS-OPEN-DECISIONS-2026-11-27.md:26,131-135` and `JARVIS-PROGRESS-LOG-2026-11-28.md:66-75` on `records/decision-prep-2026-11-28`, PR #13 commit `ffeabb9`, and PR #12 `FINDINGS.md:351`. F-015, F-016 and F-017 are High (`FINDINGS.md:126-128`). PR #3's candidate registrations (`FINDINGS.md:315-320` on that branch) and the F-134 ruling are outside the 24-row master inventory.

---

## Low findings (15)

### F-029 — MissionRunner: kill-switch check placement differs; "UNKNOWN" approver name is ambiguous
- State @87aaf21: still present, but the first half has been explained in code. `core/mission_runner.py:880-886` puts the first kill-switch check outside the try block on purpose (the comment says it is there so a halt is never turned into a blocked outcome), and `SystemHalted` is re-raised at `:892`. The recheck is at `:1169`. The second half is still true: `UNKNOWN_APPROVING_PRINCIPAL = "UNKNOWN"` (`:383`). An approver that returns the string "UNKNOWN" (`:1753-1757`) gets the same value as "no approver configured" (`:1717-1719`).
- Blocked by: PROT (core/mission_runner.py).
- Options: fix = reject or escape a literal "UNKNOWN" principal, or use a sentinel no caller can supply (a reviewed protected-file change) · accept risk = the kill-switch half, now documented · defer = until the next reviewed mission_runner batch · close = no, the sentinel half is still real.
- Recommendation: split it. Accept the kill-switch half as documented and intended. Defer the sentinel half to the next approved mission_runner change. **Effort S.**

### F-037 — The registry assumes the default audit checkpoint path
- State @87aaf21: still present (latent). `security/protected_state_registry.py:227-236` hard-codes `f"{db}.checkpoint"`. `core/audit_log.py:140-143` still accepts a `checkpoint_path=` override. `core/bootstrap.py:75` does not use that override, so there is no divergence today.
- Blocked by: PROT (security/*, core/audit_log.py, core/bootstrap.py).
- Options: fix = have the registry read `AuditLog.checkpoint_path` from the instance, or remove the override · accept risk = nothing uses the override today · defer = until the protected-inventory work (F-001 cluster) · close = no.
- Recommendation: defer it into the F-001/F-005 protected-inventory cluster and add a guard test there. **Effort S.**

### F-079 — SSRF tests do not cover odd IP encodings on Linux (PARTIALLY ADDRESSED)
- State @87aaf21: the four cases are IPv6 zone, decimal IPv4, octal IPv4 and hex IPv4. A resolver error skips the case, leaving resolved-address filtering unverified for it (`capabilities/tests/test_research.py:618-637`). Linux/glibc verification is still missing.
- Blocked by: B4.
- Options: verify = run the four cases on Ubuntu 24.04 and record each outcome (PASS, FAIL or SKIP with reason) · accept risk = explicitly record any remaining coverage gap · defer = until B4 · close = propose after all four cases exercise the rejection check and pass.
- Recommendation: run during the first B4 Linux session. Keep any skipped or failed case open for follow-up. **Effort S.**

### F-080 — `write_file` hardlink pre-check is a separate stat call (small race window)
- State @87aaf21: still present. `capabilities/local_dispatcher.py` around `:840-854` runs `os.stat(target).st_nlink` by path, then `mkstemp` + `os.replace` later. The race window is unchanged. The code's own comment says the replace cannot corrupt an external file.
- Blocked by: none (capabilities layer).
- Options: fix = re-check through an fd after replace, or document the guarantee as "best effort" · accept risk = no data-leak path is established · defer · close = no.
- Recommendation: accept the risk with a one-line docstring change that calls the REJECTED guarantee best-effort, not atomic. **Effort S.**

### F-087 — Intermittent A3 hardlink-race test failure — **ROW IS STALE**
- State @87aaf21: `84c2716` (Council B47-1) changed the test to accept success or the specific fail-closed rejection. It checks the sentinel and temp cleanup for both outcomes, the written payload on success, and the unchanged final path and empty captured link on rejection (`tests/test_a3_bounded_execution.py:737-770`, empty link at `:769`). T1Q passed on the exact tree committed as `84c2716` (Linux full suite, 1,641 passed, exit 0, `linux-full-hermetic-T1Q.txt:126-127`). The register's unconditional success assertion describes the old test. The original September 24 failure remains unlinked to the later fail-closed signature (`FINDINGS.md:270`).
- Blocked by: none for a record update. B4 only if a fresh Linux run is requested.
- Options: update the row with the test change and T1Q pass and keep F-087 separate · combine it with F-112 while preserving the original failure and its unknown cause · request a fresh run for more evidence.
- Recommendation: update the record and keep F-087 separate for now. Review its disposition alongside F-112. **Effort S.**

### F-092 — Sync-server auth test fails intermittently (cause unconfirmed)
- State @87aaf21: the handler sends 401 before the POST body read (`capabilities/cross_device_sync.py:53-59,77-92`). The cause of the intermittent failure remains unconfirmed (`FINDINGS.md:275`). Draft PR #1 carries the reviewed bounded-drain design and `tests/test_f092_unauth_drain.py`.
- Blocked by: B4 for a real Linux Gate B PASS. The register also requires independent security review (B3) after Gate B. Javed reviews before merge.
- Options: continue through PR #1 after the required checks · keep the finding open if the gate fails or the evidence remains incomplete.
- Recommendation: keep the work in PR #1 under the owner's deferral and review the finding after Gate B and the required reviews. **Effort M.**

### F-095 — Runbook `jarvis.env` template puts autonomy and safety in one DB file
- State @87aaf21: `HARDWARE_RUNBOOK.md:199-200` sets both variables to `jarvis_safety.db` (`FINDINGS.md:278`). PR #1 sets the autonomy variable to `jarvis_autonomy.db` and explains the correction (PR #1 `HARDWARE_RUNBOOK.md:366,390`).
- Blocked by: PR #1's real Linux Gate B PASS and merge review.
- Options: take the existing template correction through PR #1 under the owner's routing · keep the row open while PR #1 is deferred · propose closure after the correction merges.
- Recommendation: keep the template correction in PR #1 and propose closure after merge. **Effort S.**

### F-119 — ID regexes accept one trailing newline
- State @87aaf21: still present. `core/identity.py:78-79` patterns end in `$` and are used with `.match()` at `:98,102,119`. `fullmatch`/`\Z` is not used.
- Blocked by: none (identity.py is not on the protected list). Changing it affects every ID check, so it needs a review.
- Options: fix = `fullmatch` (plus a test for `\n`) · accept risk = no collision or exploit shown · defer · close = no.
- Recommendation: fix it with `fullmatch` and a regression test, then have it reviewed. **Effort S.**

### F-125 — Raised PlanBudget can cause `RecursionError` instead of `PlanRejected`
- State @87aaf21: recursive graph validation can reach Python's recursion limit before it checks the caller's depth budget. Defaults are 25 steps and depth 15. The cycle driver catches `PlanRejected` (`core/plan_safety.py:42-46,108-133`, `core/continuous_cycle.py:373-375`, `FINDINGS.md:308`).
- Blocked by: none for a plan_safety change.
- Options: fix = use iterative graph validation, or enforce an independent safe bound before recursion if a lower supported cap is acceptable · accept risk = defaults stay below the recursion limit · defer.
- Recommendation: use iterative validation in plan_safety. Preserve cycle and depth checks and test a plan whose raised budgets would previously exhaust the Python stack, including rejection with `PlanRejected` when depth exceeds the budget. **Effort M.**

### F-126 — KillSwitch/AutonomyDial read paths skip `conn.close()` when an exception occurs
- State @87aaf21: still present. `core/safety.py:142-150` and `core/autonomy.py:91-94` call close only on success. `infrastructure/guards.py:87,97,115,123` use `with self._connect()`. The helper returns a SQLite connection at `:92`, and its context manager leaves the connection open (`FINDINGS.md:309`).
- Blocked by: PROT/frozen (core/safety.py, core/autonomy.py, DEC-13). guards.py is not frozen.
- Options: fix = try/finally close (needs a freeze exception for safety/autonomy) · accept risk = both paths already fail closed, and the impact was not measured · defer = until the freeze lifts · close = no.
- Recommendation: accept the risk for safety.py/autonomy.py while they are frozen. Fix guards.py now with `contextlib.closing`. **Effort S.**

### F-127 — The interpreter_trace default scan includes stale copies and skips `test_` files
- State @87aaf21: the scan includes stale copies and worktrees, and skips every filename containing `test_` (`tools/interpreter_trace.py:528-544`). `scan_file()` reads without explicitly closing the file (`:497-502`). Nested definitions can be visited twice, and duplicate findings remain unverified (`:374-384,516-525`, `FINDINGS.md:310`).
- Blocked by: none for a scanner change. PR #10 already carries the strict-xfail test for the filename filter (`tests/test_fable_periph_interpreter_trace.py:471-478` on that branch).
- Options: fix = exclude stale copies and worktrees, narrow the filter to actual tests, close the file explicitly, and account for nested traversal · accept scanner-only risk · defer.
- Recommendation: fix the scanner in a tools-only follow-up to PR #10. Turn its filename test into a normal regression test with the fix. Check nested definitions for duplicate results and correct the traversal if duplicates are confirmed. **Effort M.**

### F-128 — The dev venv's pip was inside the affected range of published advisories
- State @87aaf21: `capabilities/requirements.txt:11-14` has no pip pin. The dev venv upgrade to pip 26.2.1 on 2026-10-20 is recorded in `SESSION-RECORD-2026-10-19.md:116-120`. The installed version and applicable advisories can change (`FINDINGS.md:311`).
- Blocked by: none for verification.
- Options: verify the current dev-venv pip version and refresh advisory applicability using live sources · defer · propose environment-only closure if the refreshed evidence supports it.
- Recommendation: do both checks before proposing closure or taking any further pip action. **Effort S.**

### F-129 — `dominant_colors` uses the deprecated `getdata()` and has no pixel-count guard
- State @87aaf21: `dominant_colors` converts to RGB and then calls the deprecated `getdata()` without a pixel limit. `find_regions` checks the count after RGB conversion (`capabilities/image_understanding.py:76-104`, `FINDINGS.md:312`).
- Blocked by: none.
- Options: fix = check the original image dimensions against a pixel limit before conversion and replace `getdata()` with `get_flattened_data()` · accept · defer.
- Recommendation: make both changes in `dominant_colors`. Check that oversized images are rejected before conversion and that ordinary images keep the same color counts. **Effort S.**

### F-130 — Scheduling docs claim a script-file fix that the dispatcher path does not use
- State @87aaf21: `capabilities/scheduling.py:123-129` passes the caller's `command` inline to `/tr` (`FINDINGS.md:313`). Approved PR #8 corrects the documentation (`capabilities/scheduling.py:13-22` on that branch).
- Blocked by: Javed's check and merge of PR #8.
- Options: propose closure after PR #8 merges · keep the row open until then. A behavior change would need a separate reviewed proposal.
- Recommendation: use PR #8 for the documentation correction and propose closure after merge. **Effort S.**

### F-122 — Windows `write_file`: OSError from a device-like name escapes its error contract
- State @87aaf21: the `os.stat` pre-check catches only `FileNotFoundError` (`capabilities/local_dispatcher.py:839-842`). Other OSErrors escape before the outer wrapper (`:883-886`). The register records WinError 123 for `AUX:` (`FINDINGS.md:305`).
- Blocked by: none.
- Options: fix = move the pre-check under the OSError wrapper · accept the error-contract gap · defer.
- Recommendation: move the pre-check and update PR #10's Windows reproduction to a normal regression test by removing its strict xfail when the fix is in place (`tests/test_fable_periph_capabilities_validation.py:219-227` on PR #10). **Effort S.**

---

## Unclassified findings (9)

### F-031 — bootstrap raw SQLite failure mode — proposed severity **Low**
- State @87aaf21: `cc00016` added the CLI handler for `Runtime()` construction failure. The handler still reports a halt and returns 1 (`core/bootstrap.py:163-181`). Campaign Order section 14 is absent from this checkout. The prior ruling kept the row open pending an origin trace, so the relationship to `cc00016` remains a probable duplicate (`FINDINGS.md:142`, `HANDOVER.md:19342`).
- Blocked by: missing origin evidence for verified duplicate closure.
- Options: keep open pending an origin trace · close as a verified duplicate if the source confirms it · ask Aditya whether to accept the uncertainty and close it as a probable duplicate.
- Recommendation: retain the open row and record the probable link. Revisit if the origin evidence is recovered. **Effort S.**

### F-032 — Ollama/planner-provider variables documented but never read — proposed severity **Low**
- State @87aaf21: still true. No `*.py` reads `JARVIS_PLANNER_PROVIDER/ENDPOINT/MODEL` or `JARVIS_OLLAMA_MODEL`. `prompt_fingerprint`/`provider_for` (`core/plan_safety.py:236,276`) are called only from `tests/test_patch.py`. The runbook already labels them as Phase 4/Stage 14 (`HARDWARE_RUNBOOK.md:209,220-221,743-747`). CLAUDE.md discloses the same (F-057).
- Blocked by: none.
- Options: fix = add a "not read by this repo" note in Stage 14 · accept = documentation drift that is already disclosed · close = as covered by F-057/DRIFT-003.
- Recommendation: add a one-line note to Stage 14, then close. **Effort S.**

### F-033 — "Undocumented H0 bypasses beyond F-027" (open-ended category) — proposed severity **not rateable; placeholder Low**
- State @87aaf21: the register records an incomplete H0 bypass sweep beyond F-027 (`FINDINGS.md:144`).
- Blocked by: completion and review of a scoped audit.
- Options: agree on scope and a reviewer, then track the sweep as an audit task · defer in the current row · propose closure of the placeholder once the audit task has an owner, scope and completion criteria.
- Recommendation: track the sweep as an audit task. Define the remaining scope and how any confirmed gaps will be registered before proposing closure of the placeholder. **Effort S** (record) / **L** (audit).

### F-086 — 14 campaign folders' self-reported statuses not cross-checked — proposed severity **Informational**
- State @87aaf21: `01-CORE-ENGINE/campaigns/` has 16 tracked subdirectories. The finding records 14 other folders in the original scope and a missing cross-check against HANDOVER (`FINDINGS.md:269`). `GOVERNANCE_MAP.md:137-145` points to continuity and review records without a per-campaign reconciliation.
- Blocked by: none.
- Options: cross-check campaign statuses against HANDOVER and the reconstruction audit · defer · propose closure if the dated evidence supports each status in scope.
- Recommendation: record the source and outcome for each campaign in the next records sweep. If the evidence agrees, propose closure. If there are discrepancies or missing records, list them and keep the affected checks open for follow-up. **Effort M.**
- Open point: whether the reconstruction audit covers each campaign in scope awaits that cross-check.

### F-097 — A5 D-P2: exactly-once cycle ownership across concurrent loops not established — proposed severity **Medium**
- State @87aaf21: exactly-once ownership across concurrent loops remains an assurance gap. The register ties it to full unattended A5 operation and claims C7/C8 and treats the narrow Section 6 driver separately (`FINDINGS.md:280`). The activation status in `CLAUDE.md:88` does not establish whether loops can run concurrently.
- Blocked by: B3 for review of the concurrency evidence.
- Options: develop and review evidence for exactly-once ownership · defer that work until full unattended operation or C7/C8 is under consideration.
- Recommendation: defer the review until needed and keep D-P2 as a precondition for full unattended A5 operation and C7/C8 claims. Keep Medium as a severity proposal. **Effort L.**

### F-112 — A3 race-test contract (follow-on to F-087) — proposed severity **Low** — **ROW IS STALE**
- State @87aaf21: Council B47-1's test-only remedy is committed as `84c2716`. Its exact-tree T1Q Linux run passed (1,641 passed, exit 0, `linux-full-hermetic-T1Q.txt:126-127`). Approved PR #4 corrects the stale register wording (`FINDINGS.md:295` on that branch). The executor docstring overstates what exclusive creation guarantees. The nearby comment needs to distinguish links made before the open from links made after it (`core/executor.py:19-20,160-166`).
- Blocked by: A3 review for the executor wording. B4 only if a fresh run is requested.
- Options: use PR #4 for the register correction and propose a separate wording fix · request a fresh run for more evidence · retain F-087 and F-112 separately or combine them, preserving the unlinked September 24 failure (`FINDINGS.md:270,295`).
- Recommendation: use approved PR #4 for the register note, then review both executor wording changes and propose a disposition for F-112. Keep F-087 separate for now. **Effort S.**

### F-113 — research fetch timeout started after DNS/setup — proposed severity **Medium** (security-relevant availability)
- State @87aaf21: `b837670` starts the deadline at fetch entry and applies it to DNS (`capabilities/research.py:103,131,142,477,497`). `0927faa` records the committed remedy and the exact-tree Windows and Linux passes (`FINDINGS.md:296`). The historical failed runs remain on record. One pass per platform establishes no hard wall-clock guarantee under host scheduling.
- Blocked by: a separately reviewed finding disposition. B4 applies if a fresh Linux run is requested.
- Options: propose closure for the bounded remedy through separate review · defer for more evidence · keep open if review finds a remaining gap.
- Recommendation: submit a separately reviewed closure proposal for the bounded remedy, preserving the earlier failures and the limit on wall-clock guarantees. **Effort S.**

### F-115 — Backward wall-clock step can extend a persisted deadline — **Owner deferral until quorum/key infrastructure exists**
- State @87aaf21: still present. `core/f108_supervision.py:220` builds `deadline_wall = time.time() + (deadline - monotonic)`. `core/f108_launcher.py:130,153,162` compare it with `time.time()`.
- Proposed severity (for the record only): **Low**. It is inferred, needs a privileged clock step, and production exposure is unproven.
- Blocked by: owner deferral (quorum/key infrastructure).
- Recommendation: follow the recorded owner deferral and revisit when the infrastructure exists. **Effort M** (deadline-contract design).

### F-116 — Intermittent Linux recovery-test/gate failures (wall-clock steps) — proposed severity **Low** — **ROW PARTLY STALE**
- State @87aaf21: both remedies are on master. `8eff01d` gave the persistent guard tests a test-owned clock and recorded an exact-tree Linux pass (1,649 passed). `ddc6b30` added the in-process worker and release-fence test clock and recorded another exact-tree Linux pass (1,661 passed). See `tests/test_persistent_recovery_guard.py:44-70`, `core/f108_worker.py:53-56,106-117`, and `core/f108_supervision.py:30-38,174-183`. Approved PR #4 corrects the stale register wording. The finding is open, the historical failed gates stand, and the evidence does not establish a production clock-step defect (`FINDINGS.md:299`).
- Blocked by: A2 ratification or re-review of `ddc6b30` (`JARVIS-OPEN-DECISIONS-2026-11-27.md:14,68` on `records/decision-prep-2026-11-28`). B4 applies if further Linux verification is requested.
- Options: use PR #4 for the record correction and keep the row open pending A2 · request more verification after A2 if needed · propose a separate disposition once review supports it.
- Recommendation: use approved PR #4 for the record correction. Keep F-116 open pending A2, then review what evidence is needed for disposition. **Effort M.**

---

## Summary table

| ID | proposed severity | recommendation | blocked by | effort |
|---|---|---|---|---|
| F-029 | Low (as registered) | Accept kill-switch half (documented); defer "UNKNOWN" sentinel fix to next mission_runner batch | PROT (mission_runner.py) | S |
| F-037 | Low | Defer into F-001/F-005 protected-inventory cluster with guard test | PROT (security/*, audit_log, bootstrap) | S |
| F-079 | Low | Record all four Ubuntu outcomes. Propose closure after four exercised passes. | B4 | S |
| F-080 | Low | Accept risk; docstring says REJECTED is best-effort | none | S |
| F-087 | Low | Record test change and T1Q pass. Keep separate from F-112 for now. | none (B4 if requesting a fresh run) | S |
| F-092 | Low | Keep in PR #1 under owner deferral. Review after Gate B and required reviews. | B4, B3, Javed review | M |
| F-095 | Low | Use existing template correction in PR #1. Propose closure after merge. | PR #1 Gate B and merge | S |
| F-119 | Low | Fix: `fullmatch` + regression test | none | S |
| F-122 | Low | Move pre-check under OSError wrapper and remove PR #10 test xfail with fix. | none | S |
| F-125 | Low | Use iterative validation and test raised budgets. | none | M |
| F-126 | Low | Accept for frozen safety/autonomy; fix guards.py with `closing` | PROT/frozen (safety, autonomy) | S |
| F-127 | Low | Fix exclusions, filename filter and file close. Check nested traversal. Use PR #10 test. | none | M |
| F-128 | Low | Check live pip version and advisory applicability before proposing closure. | none for verification | S |
| F-129 | Low | Guard pixel count before conversion and replace deprecated API. | none | S |
| F-130 | Low | Use approved PR #8. Propose closure after merge. | Javed check and PR #8 merge | S |
| F-031 | Low (proposed) | Keep open pending origin trace. Record probable duplicate of cc00016. | missing origin evidence | S |
| F-032 | Low (proposed) | Add Stage 14 "not read here" note; close | none | S |
| F-033 | not rateable (Low placeholder proposed) | Scope and track the remaining audit before proposing placeholder closure. | scoped audit and review | S / L |
| F-086 | Informational (proposed) | Record evidence per campaign. Propose closure if reconciled, follow up on gaps. | none | M |
| F-097 | Medium (proposed) | Defer. Keep precondition for full unattended A5 operation and C7/C8 claims. | B3 | L |
| F-112 | Low (proposed) | Use approved PR #4 and review both executor wording changes. T1Q pass recorded. | A3 review (B4 if requesting a fresh run) | S |
| F-113 | Medium (proposed) | Submit a separately reviewed closure proposal for the bounded remedy. | separate disposition review | S |
| F-115 | Low (proposed, record only) | Revisit after owner deferral for quorum/key infrastructure. | owner deferral | M |
| F-116 | Low (proposed) | Use approved PR #4. Both exact-tree Linux passes recorded. Keep open pending A2. | A2 (B4 if further verification requested) | M |
