# DRAFT — proposals only, not decisions (prepared by a Claude agent 2026-11-28)

Scope: every finding in `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md` (master `87aaf21`) whose disposition is OPEN, OPEN candidate, PARTIALLY ADDRESSED or WAITING, and whose severity is **Low** or **not clearly classified**. P0, High and Medium rows are skipped. Code paths are relative to `01-CORE-ENGINE/`. Each "current state" line comes from reading the file at 87aaf21 (working tree = master, clean). Nothing in this file is a decision. Aditya decides; Javed does the second-person check.

Counts: **15 Low** (F-029, F-037, F-079, F-080, F-087, F-092, F-095, F-119, F-122, F-125, F-126, F-127, F-128, F-129, F-130) + **9 unclassified** (F-031, F-032, F-033 "Unknown"; F-086 "Informational"; F-097 "Pending review"; F-112, F-113, F-115, F-116 "Pending (Council)") = **24**. One of the 24 (F-115) is already DECIDED (deferred by the owner).

Blocker key: **PROT** = protected/frozen file; **B4** = needs a Linux host; **B3** = needs an outside reviewer; **none**.
Open PRs that touch these rows: #1 `wip/f092-and-runbook-hardening` (draft: F-092 drain + runbook, includes the F-095 template fix), #4 `docs/record-corrections` (adds correction notes to F-112, F-116, F-100), #8 `docs/f130-scheduling-doc` (F-130), #10 `test/fable-periph-tests` (tests related to F-122/F-127/SSRF).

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
- State @87aaf21: the tests exist (`capabilities/tests/test_research.py:619` covers `fe80::1%eth0`, `2130706433`, `0177.0.0.1` and `0x7f000001`). Cases this Windows machine cannot resolve are skipped, and the skips are disclosed. The Linux/glibc check is still missing.
- Blocked by: B4.
- Options: fix = run the test file on Ubuntu 24.04 and record the result · accept risk = validation runs on the resolved IP · defer = until B4 · close = after a Linux run passes.
- Recommendation: defer to the first B4 Linux session, then close if it passes. **Effort S** (once a Linux host exists).

### F-080 — `write_file` hardlink pre-check is a separate stat call (small race window)
- State @87aaf21: still present. `capabilities/local_dispatcher.py` around `:840-854` runs `os.stat(target).st_nlink` by path, then `mkstemp` + `os.replace` later. The race window is unchanged. The code's own comment says the replace cannot corrupt an external file.
- Blocked by: none (capabilities layer).
- Options: fix = re-check through an fd after replace, or document the guarantee as "best effort" · accept risk = no data-leak path is established · defer · close = no.
- Recommendation: accept the risk with a one-line docstring change that calls the REJECTED guarantee best-effort, not atomic. **Effort S.**

### F-087 — Intermittent A3 hardlink-race test failure — **ROW IS STALE**
- State @87aaf21: commit `84c2716` (Council B47-1, F-112 test-only) changed the test. `tests/test_a3_bounded_execution.py:737-768` now accepts `REJECTED` with the exact reason `_HARDLINK_REJECTION_REASON` and checks the rejected path (final path unchanged, sentinel intact, captured link empty). The row still says `:726 asserts SUCCEEDED unconditionally`, which is no longer true. The recorded failure signature (fail-closed REJECTED) is now the expected outcome of the test.
- Blocked by: none for the record update. B4 to confirm a clean Linux run.
- Options: fix = done in 84c2716 · accept · defer = keep it OPEN until a Linux run is clean · close = as resolved by 84c2716, or merged into F-112.
- Recommendation: close it (merged into F-112) once one clean Linux full-suite run at 84c2716+ is on record. Until then, add a record-only stale note. **Effort S.**

### F-092 — Sync-server auth test fails intermittently (401 sent before the body is read)
- State @87aaf21: still present on master. `capabilities/cross_device_sync.py:56-57` sends 401 before `do_POST` reads the body at `:85-92`. The drain remedy (design v4) and `tests/test_f092_unauth_drain.py` exist only in draft PR #1.
- Blocked by: B3 (the Council-mandated independent security review before commit). B4 for Linux behaviour.
- Options: fix = finish PR #1 (bounded drain) · accept risk = test-only flakiness, no bypass · defer = until B3 · close = no.
- Recommendation: fix through PR #1, but split the F-092 code out from the large runbook rewrite so it can be reviewed separately. **Effort M.**

### F-095 — Runbook `jarvis.env` template puts autonomy and safety in one DB file
- State @87aaf21: still present. `02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md:199-200` (the row cites the old `:190-191`) sets both variables to `jarvis_safety.db`. Draft PR #1 changes it to `jarvis_autonomy.db` and adds an explanatory note.
- Blocked by: none (documentation only). Bundled in PR #1 today.
- Options: fix = a one-line template change (Council already authorized a narrow template package) · accept · defer · close = after the fix merges.
- Recommendation: fix it as its own tiny docs PR (split from PR #1) so it is not held behind F-092's review. **Effort S.**

### F-119 — ID regexes accept one trailing newline
- State @87aaf21: still present. `core/identity.py:78-79` patterns end in `$` and are used with `.match()` at `:98,102,119`. `fullmatch`/`\Z` is not used.
- Blocked by: none (identity.py is not on the protected list). Changing it affects every ID check, so it needs a review.
- Options: fix = `fullmatch` (plus a test for `\n`) · accept risk = no collision or exploit shown · defer · close = no.
- Recommendation: fix it with `fullmatch` and a regression test, then have it reviewed. **Effort S.**

### F-125 — Raised PlanBudget can cause `RecursionError` instead of `PlanRejected`
- State @87aaf21: still present. `core/plan_safety.py:108-128` uses a recursive `visit()` and checks depth after the recursion. `core/continuous_cycle.py:373-375` catches only `PlanRejected`. Default budgets (25/15) cannot trigger it.
- Blocked by: none (plan_safety is not on the protected list). continuous_cycle is A5-governed.
- Options: fix = check depth before recursing, or use iteration; or cap budgets at the defaults · accept risk = defaults cannot reach it · defer · close = no.
- Recommendation: fix in plan_safety (check depth before recursing, plus a test). Leave continuous_cycle unchanged. **Effort S.**

### F-126 — KillSwitch/AutonomyDial read paths skip `conn.close()` when an exception occurs
- State @87aaf21: still present. `core/safety.py:142-150` and `core/autonomy.py:91-94` call close only on success. `infrastructure/guards.py:87,97,115,123` use `with sqlite3.connect` (on 3.12 this does not close the connection either).
- Blocked by: PROT/frozen (core/safety.py, core/autonomy.py, DEC-13). guards.py is not frozen.
- Options: fix = try/finally close (needs a freeze exception for safety/autonomy) · accept risk = both paths already fail closed, and the impact was not measured · defer = until the freeze lifts · close = no.
- Recommendation: accept the risk for safety.py/autonomy.py while they are frozen. Fix guards.py now with `contextlib.closing`. **Effort S.**

### F-127 — The interpreter_trace default scan includes stale copies and skips `test_` files
- State @87aaf21: still present. `tools/interpreter_trace.py:528-544` has no `.worktrees`/`.claude` exclusion, `:542` skips any filename containing `test_`, and `:499` uses `open(...).read()` without closing the file.
- Blocked by: none.
- Options: fix = add exclusions + a `with open` · accept risk = scanner only, not an enforcement point · defer · close = no.
- Recommendation: fix it as a small tools-only change. PR #10 has related tests, so check it first. **Effort S.**

### F-128 — The dev venv's pip was inside the affected range of published advisories
- State @87aaf21: `capabilities/requirements.txt` does not pin pip (it is dev environment only). The session record says the dev venv was upgraded to pip 26.2.1 on 2026-10-20. No tracked file is affected.
- Blocked by: none.
- Options: fix = n/a (environment) · accept · defer · close = record-only, after a fresh live check of the venv's pip version.
- Recommendation: close as environment-only after checking `pip --version` in the venv. **Effort S.**

### F-129 — `dominant_colors` uses the deprecated `getdata()` and has no pixel-count guard
- State @87aaf21: still present. `capabilities/image_understanding.py:76-78` uses `Counter(rgb.getdata())` with no guard. `find_regions` has `max_pixels` at `:82-104`.
- Blocked by: none.
- Options: fix = reuse the `_DEFAULT_MAX_PIXELS` guard (and optionally the new API) · accept · defer · close = no.
- Recommendation: fix by adding the same pixel guard. **Effort S.**

### F-130 — Scheduling docs claim a script-file fix that the dispatcher path does not use
- State @87aaf21: still present. `capabilities/scheduling.py:125` passes `command` straight to `/tr`. Open PR #8 corrects the documentation.
- Blocked by: none (PR #8 is waiting on a decision/merge).
- Options: fix = merge PR #8 (docs) · fix-behaviour = a separate reviewed proposal · defer · close = after PR #8 merges.
- Recommendation: decide on PR #8 and close the row as a documentation fix once it merges. **Effort S.**

### F-122 — Windows `write_file`: OSError from a device-like name escapes its error contract
- State @87aaf21: still present. `capabilities/local_dispatcher.py` around `:838-841` catches only `FileNotFoundError` around `os.stat`, so other OSErrors (WinError 123 for `AUX:`) escape before the wrapper at `:881-884`. `_reject_reserved_windows_device_name` (`:223-254`) does not catch `AUX:`.
- Blocked by: none.
- Options: fix = move the pre-check inside the OSError wrapper · accept risk = it still fails, just with the wrong exception type · defer · close = no.
- Recommendation: fix it with a one-block change plus the PR #10 test. **Effort S.**

---

## Unclassified findings (9)

### F-031 — bootstrap raw SQLite failure mode — proposed severity **Low**
- State @87aaf21: the probable fix is present. `core/bootstrap.py:163-181` `main()` catches exceptions and returns 1 (the cc00016 fix). The source document (Campaign Order §14) is not in the repo, so the identity of the two cannot be proven.
- Blocked by: none for closure (the code is PROT, but closure needs no edit).
- Options: fix = n/a · accept · defer = keep waiting for an origin trace that cannot happen · close = as a probable duplicate of cc00016, with the caveat recorded.
- Recommendation: close it as a probable duplicate. The owner records that the origin trace is impossible. **Effort S.**

### F-032 — Ollama/planner-provider variables documented but never read — proposed severity **Low**
- State @87aaf21: still true. No `*.py` reads `JARVIS_PLANNER_PROVIDER/ENDPOINT/MODEL` or `JARVIS_OLLAMA_MODEL`. `prompt_fingerprint`/`provider_for` (`core/plan_safety.py:236,276`) are called only from `tests/test_patch.py`. The runbook already labels them as Phase 4/Stage 14 (`HARDWARE_RUNBOOK.md:209,220-221,743-747`). CLAUDE.md discloses the same (F-057).
- Blocked by: none.
- Options: fix = add a "not read by this repo" note in Stage 14 · accept = documentation drift that is already disclosed · close = as covered by F-057/DRIFT-003.
- Recommendation: add a one-line note to Stage 14, then close. **Effort S.**

### F-033 — "Undocumented H0 bypasses beyond F-027" (open-ended category) — proposed severity **not rateable; placeholder Low**
- State @87aaf21: not a concrete defect. It is a request for an audit (the sweep is incomplete). Nothing to check in code.
- Blocked by: B3 (only an exhaustive outside review can discharge it).
- Options: convert = turn it into an audit task for the B3 reviewer's scope · defer · close = as "not a finding", with the work tracked elsewhere.
- Recommendation: close it as a finding and move it into the B3 outside-review scope. **Effort S** (record) / **L** (the audit itself).

### F-086 — 14 campaign folders' self-reported statuses not cross-checked — proposed severity **Informational**
- State @87aaf21: `campaigns/` now has 16 subdirectories. Not re-checked.
- Blocked by: none.
- Options: fix = a one-time read-only cross-check against HANDOVER · accept · close = as superseded by the 2026-10-20 reconstruction audit / GOVERNANCE_MAP.
- Recommendation: run the cross-check during the next records sweep, then close. **Effort M.**

### F-097 — A5 D-P2: exactly-once cycle ownership across concurrent loops not established — proposed severity **Medium**
- State @87aaf21: an assurance gap, not a demonstrated race. A5 full activation is not authorized (CLAUDE.md), so nothing runs concurrent loops today.
- Blocked by: B3 (concurrency proof review). Not needed while A5 is inactive.
- Options: fix = a concurrency design + proof · accept = while A5 stays inactive · defer = until A5 activation is considered · close = no.
- Recommendation: defer, keeping it as a hard precondition for any A5 activation or C7/C8 claim. Record it as Medium. **Effort L.**

### F-112 — A3 race-test contract (follow-on to F-087) — proposed severity **Low** — **ROW IS STALE**
- State @87aaf21: the test-only remedy is **committed** as `84c2716` (Council B47-1). The row still says the patch is "not authorized". Still open: `core/executor.py:20` docstring ("O_EXCL makes failure structurally unreachable in practice"), which the measurements contradict, and the comment at `:160-163`. PR #4 adds a correction note to this row.
- Blocked by: none for the docstring (executor.py is not on the protected list, but it is A3-governed). B4 for one clean Linux run.
- Options: fix = a docstring/comment correction · accept · close = after the docstring fix + a clean Linux run, absorbing F-087.
- Recommendation: merge the PR #4 note, fix the two executor comments, then close F-112 + F-087 together. **Effort S.**

### F-113 — research fetch timeout started after DNS/setup — proposed severity **Medium** (security-relevant availability)
- State @87aaf21: the remedy is in master (`b837670`). `capabilities/research.py:428-497` starts the budget at fetch entry, and DNS is bounded by `budget.deadline` (`:103,131,142`). The row is still OPEN only because no separate status disposition was made.
- Blocked by: none (record decision). A second exact-tree gate would need B4.
- Options: close = as FIXED by b837670, recording that one gate run per platform gives no hard wall-clock guarantee · defer = until more gate runs · accept.
- Recommendation: close as FIXED (bounded). **Effort S.**

### F-115 — Backward wall-clock step can extend a persisted deadline — **DECIDED: deferred by the owner until quorum/key infrastructure exists**
- State @87aaf21: still present. `core/f108_supervision.py:220` builds `deadline_wall = time.time() + (deadline - monotonic)`. `core/f108_launcher.py:130,153,162` compare it with `time.time()`.
- Proposed severity (for the record only): **Low**. It is inferred, needs a privileged clock step, and production exposure is unproven.
- Blocked by: owner deferral (quorum/key infrastructure).
- Recommendation: none; already decided. Re-open when the infrastructure exists. **Effort M** (deadline-contract design).

### F-116 — Intermittent Linux recovery-test/gate failures (wall-clock steps) — proposed severity **Low** — **ROW PARTLY STALE**
- State @87aaf21: Candidate A (test-owned clock) is in master as `8eff01d`, and `tests/test_persistent_recovery_guard.py:36-39` uses the test clock. Candidate B (the F-116B production clock seam) is still a proposal. PR #4 adds a correction note.
- Blocked by: B4 (Linux gate reruns). Candidate B may touch recovery modules, so check the protected list before drafting.
- Options: fix = Candidate B (seam) · accept = the test-only fix, with no production defect proven · defer = until B4 · close = after a clean Linux gate with 8eff01d.
- Recommendation: defer to B4. If a clean Linux gate passes with 8eff01d, close it and drop Candidate B. **Effort M.**

---

## Summary table

| ID | proposed severity | recommendation | blocked by | effort |
|---|---|---|---|---|
| F-029 | Low (as registered) | Accept kill-switch half (documented); defer "UNKNOWN" sentinel fix to next mission_runner batch | PROT (mission_runner.py) | S |
| F-037 | Low | Defer into F-001/F-005 protected-inventory cluster with guard test | PROT (security/*, audit_log, bootstrap) | S |
| F-079 | Low | Run SSRF tests on Linux at B4, close if pass | B4 | S |
| F-080 | Low | Accept risk; docstring says REJECTED is best-effort | none | S |
| F-087 | Low (STALE) | Merge into F-112; close after clean Linux run (test fixed in 84c2716) | B4 (confirm only) | S |
| F-092 | Low | Fix via PR #1, split from runbook rewrite; independent security review | B3 (+B4) | M |
| F-095 | Low | Fix as separate tiny docs PR (runbook :199-200) | none | S |
| F-119 | Low | Fix: `fullmatch` + regression test | none | S |
| F-122 | Low | Fix: move pre-check under OSError wrapper + PR #10 test | none | S |
| F-125 | Low | Fix: depth check before recursion in plan_safety | none | S |
| F-126 | Low | Accept for frozen safety/autonomy; fix guards.py with `closing` | PROT/frozen (safety, autonomy) | S |
| F-127 | Low | Fix exclusions + file close in interpreter_trace | none | S |
| F-128 | Low | Close as environment-only after a live pip check | none | S |
| F-129 | Low | Fix: add max_pixels guard to dominant_colors | none | S |
| F-130 | Low | Decide PR #8; close as doc fix on merge | none | S |
| F-031 | Low (proposed) | Close as probable duplicate of cc00016 | none | S |
| F-032 | Low (proposed) | Add Stage 14 "not read here" note; close | none | S |
| F-033 | not rateable; Low placeholder (proposed) | Close as finding; move to B3 audit scope | B3 | S / L |
| F-086 | Informational (proposed) | Cross-check in next records sweep, then close | none | M |
| F-097 | Medium (proposed) | Defer; hard precondition for any A5 activation / C7-C8 claim | B3 | L |
| F-112 | Low (proposed; STALE) | Fix executor docstring/comment; close with F-087 | none (+B4 confirm) | S |
| F-113 | Medium (proposed) | Close as FIXED (bounded) by b837670 | none | S |
| F-115 | Low (proposed, record only) | DECIDED — deferred until quorum/key infrastructure | owner deferral | M |
| F-116 | Low (proposed; partly STALE) | Defer to B4; close if clean Linux gate with 8eff01d | B4 | M |
