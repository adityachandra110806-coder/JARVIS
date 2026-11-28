# Decision session — small items: A2, F6, H2, H4, I2, I4, C2

**DRAFT — options and suggestions for a Council ruling under G-3 (prepared by a Claude agent 2026-11-28)**

These are options and suggestions, not decisions. Under G-3 (`Downloads\JARVIS-OPEN-DECISIONS-2026-11-27.md:157-161`), the Council (a separate read-only Codex session, key `COUNCIL-<item>-rN`, never the worker or reviewer of the same item) rules. Each ruling is recorded as "Ruled by: Council (delegated by Aditya, 2026-11-28, G-3). Second-person check: pending (Javed)." Aditya may overrule any ruling. The G-3 limits still apply: Council never merges or pushes, master is never touched, and money, accounts, the server and physical drives need Aditya's own hands. Under the G-3 amendment (`:163-166`), deletions the Council approves may run while Aditya is away, but anything that may hold unique work is exported or bundled first, the copy is verified, and every deletion is logged. Under the B3 amendment (`:169-172`), Javed does all human review work, with no external hire.

Each item ends with "Evidence suggests" (from the prep record, where one exists) and **my suggestion**, which is marked separately. Every "next step" is **proposed**. It depends on the ruling and on Javed accepting his role (still pending).

Verified on 2026-11-28 against repo master `87aaf21` (read-only). Abbreviations: **Decisions** = `C:\Users\DELL\Downloads\JARVIS-OPEN-DECISIONS-2026-11-27.md`; **Packs** = `C:\Users\DELL\Downloads\JARVIS-DECISION-PACKS-2026-11-27.md`; **FU** = `C:\Users\DELL\Downloads\jarvis-audit-2026-09-25\followups\`.

**Independence note for the Council session.** The A2 prep was produced by Codex job `R-a2-ratification-prep-r1`, and the F6, I2 and I4 prep was produced by Claude. The Council session for these items must use a fresh key and must not reuse either job.

## Order and dependencies
- **A2 first.** B13 is parked "until A2 rules" (Decisions:183). C1's use of the overnight r5–r7 material "still waits on A2" (Decisions:140, :188). B2 also waits on A2 (Decisions:188).
- **C2 is independent.** The F-131 register row is already in PR #3 (approved 11-28, not merged). C2 only decides the *design and reproduction route*. B12 kept `W-f131-containment-design-r4b` only for that case (Decisions:148).
- **F6** depends on PR #4 for anything that touches CLAUDE.md. PR #4 already fixes the two CLAUDE.md errors that F6 names.
- **I2** is Aditya's action in the end: a ruling can settle the text, but only Aditya can send it.
- **I4** has two parts. The Windows temp deletions and the WSL home folders can run on the ruling. The locked repo-root directories need an elevated (admin) shell, which Aditya must run himself.
- **H2 and H4** are independent and low-cost.

---

## 1. A2 — Ratify or re-review work done under unverified authority
**Question:** For each of the six items produced on 2026-10-20/21 under the since-revoked B59-1 delegation and an authorization file now classified UNVERIFIED, should it be ratified as-is, ratified with a record correction, sent for human re-review, or reverted (Decisions:14)?
**Why it matters:** All five commits are already on master (verified: `git merge-base --is-ancestor` exits 0 for `0927faa`, `572f4aa`, `b1e3b9d`, `b7eebc8` and `ddc6b30`). Until A2 rules, their authority is open, B13 stays parked, and C1/B2 cannot cite the r5–r7 material as evidence.

| # | Item | Prep finding (FU`codex-2026-11\R-a2-ratification-prep-r1\RESULT.md`) | Evidence suggests (prep) |
|---|---|---|---|
| 1 | `0927faa`: FINDINGS F-111/F-113/F-116 amendments | Claims check out. F-116 still calls candidate B "proposal-only" although `ddc6b30` was its child commit (RESULT.md:7) | Ratify with record correction |
| 2 | `572f4aa`: F-117–F-129 added, **eight** rows amended (subject says six) | Evidence supports the bounded claims. The eight amended rows are F-011, F-014, F-040, F-070, F-098, F-103, F-105, F-110 (RESULT.md:8, :17) | Ratify with record correction |
| 3 | `b1e3b9d`: F-130 (Low) | Matches the code. The quoting/misfire part is a labelled inference (RESULT.md:9) | Ratify as-is |
| 4 | `b7eebc8`: F-132 (High) | The race is demonstrated with a fake dispatcher and synthetic admission. The High label came from Council B61-2. Production reachability is unverified (RESULT.md:10, :19) | Ratify with record correction |
| 5 | `ddc6b30`: F-116B clock seam (code) | Correct and narrowly scoped; no weakened check (RESULT.md:11, :23). The Codex rerun was blocked by its sandbox (RESULT.md:25, :41) | Human re-review if fresh runs are required |
| 6 | 2026-10-21 overnight audit (J1–J6, F-132 r5–r7) | J5 maps the results faithfully but drops some qualifications. r5–r7 are correctly recorded as FAIL (RESULT.md:12, :27-32) | Ratify with record correction, as candidate evidence only |

**New since the prep:**
- **Item 5:** Claude's addendum supplies the fresh runs at `87aaf21` (FU`codex-2026-11\R-a2-ratification-prep-r1\CLAUDE-ADDENDUM-F108-FRESH-RUN-2026-11-28.md:7-9`). Windows: 36 passed, 1 skipped, ×3. Linux (WSL Ubuntu 24.04): 37 passed, ×3. The three seam tests pass. These runs are by Claude, so they are not independent.
- **Item 1:** the F-116 correction is already drafted in PR #17 (`docs/findings-stale-row-corrections` at `5f80115`). Its F-116 note records both remedies on master and that `ddc6b30` stays on A2's list. Council approved PR #17 for Javed (Decisions:211).
- **Items 3 and 4:** the rows are at FINDINGS.md:314 (F-132) at `87aaf21`. F-130's doc fix is PR #8 (approved). Item 6's candidates are already being handled one by one: they are registered through PR #3, F-134 was ruled Medium, CAND-06 was ruled (Decisions:135, :154), and C1 chose Model 5 (Decisions:188).

| Option | Cost / effort / risk |
|---|---|
| 1. Per-item ruling as in the "Evidence suggests" column, with item 5 upgraded to ratify now that fresh runs exist | Low. The corrections are record-only (the ruling text plus PR #17). Risk: item 5's fresh runs are not independent. |
| 2. Ratify 1–4 and 6 with corrections; send item 5 to Javed for re-review first | Adds one review to Javed's queue (3 seam tests, launcher path). The seam stays on master meanwhile. |
| 3. Human re-review of everything by Javed | High reviewer load for mostly register text the prep already checked. Delays B13, C1 and B2. |
| 4. Revert any item | Item 4's revert removes visibility of the High race. Item 5's revert restores wall-clock sensitivity in the crash test. Not supported by the evidence. |

**My suggestion:** Option 1.
- **1** `0927faa`: ratify with the PR #17 correction. Also record in the ruling that B55-1 was gate acceptance and referral, not owner approval.
- **2** `572f4aa`: ratify, with the ruling text recording that eight rows were amended, not six, and that the Council references in it are historical. No FINDINGS edit is needed.
- **3** `b1e3b9d`: ratify as-is.
- **4** `b7eebc8`: ratify, keeping **High as the provisional severity** until F-132 gets an owner or Council severity disposition. Cite the scratch evidence directly. Keeping it High is the cautious choice, and C1 already treats F-132 as the top risk.
- **5** `ddc6b30`: ratify with a record correction noting the blocked Codex rerun and Claude's non-independent fresh runs. Javed may re-review it in his normal PR review; that is optional.
- **6** overnight audit: retain as **candidate evidence only**. The ruling adopts none of its severities or production claims. The r5–r7 FAIL reviews may be cited by C1/B2 as records of failed designs and their blockers.

**Proposed next step:** Claude records the ruling in the decisions file. If the B55-1 and eight-row notes are wanted in the register, a small record PR adds them (Javed merges). B13 and C1/B2 can then cite A2 as ruled.
**Ruling format:** `A2: RULE option 1 (items 1-6 as suggested)` · `A2: RULE option 2 (item 5 to Javed)` · `A2: EDIT <per-item>` · `A2: DEFER until <trigger>`

## 2. F6 — Old reviewed-but-uncommitted documentation patches
**Question:** For each remaining patch in the October docs chain, revive it (as a fresh branch/PR) or drop it? DEC-48 v3c is already recorded DROPPED (Decisions:79).
**Why it matters:** These are small accuracy fixes that passed historical reviews. Leaving them open keeps a stale backlog. Reviving them blindly could re-introduce text that later work has superseded.

Dry-run `git apply --check` against `87aaf21`, re-run by me on 2026-11-28 (nothing applied):

| Patch | Touches | Historical review | Applies at 87aaf21? | Notes |
|---|---|---|---|---|
| CLAUDE.md v4 (FU`commit-prep-2026-10-19\claude-md-v4\out\CLAUDE-v4.diff`) | `CLAUDE.md` | no RESULT found (F6 assessment:9) | **No**, fails at `CLAUDE.md:20` | Layout commits rewrote CLAUDE.md |
| C4 v2 (FU`sol-wave-2026-10-03\W-claude-md-c4-v2\C4-v2.patch`) | `CLAUDE.md` | PASS at 6b2eec8 | **No**, fails at `CLAUDE.md:53` | C-4 is now described in CLAUDE.md Status |
| D1D2 (FU`sol-wave-2026-10-03\W-exec-d1d2-docs\D1D2.patch`) | `core/executor.py` docs | PASS (R-exec-d1d2-6b2eec8 RESULT.md:1) | **Yes**, with `--directory=01-CORE-ENGINE` | |
| Executor docs v6 (FU`evidence-gaps-2026-10-10\EXECUTOR-DOCS-CORRECTION-CLAUDE-DRAFT.patch`, SHA-256 `9AD0A35F…6199E`, same as the hash the review recorded) | `core/executor.py` docstrings/comments | PASS (R-executor-docs-correction-v6 RESULT.md:1) | **Yes**, and **D1D2 + v6 apply together** (exit 0) | Its review notes leftover overstated F-052 wording as out of scope |
| R123 v4 (FU`sol-wave-2026-10-03\W-exec-r123-v4\R123-v4.patch`) | `core/executor.py` **runtime messages** | PASS (R-exec-r123-v4-6b2eec8 RESULT.md:1) | **No**: fails at `core/executor.py:171` standalone and also after D1D2 | Was the last of an ordered series. Not docs-only. |

The two CLAUDE.md errors that row F6 names are both fixed in PR #4 (`docs/record-corrections` at `e075e07`). In the diff against master, `CLAUDE.md:131` (the preflight claim) and `CLAUDE.md:135` ("SS95-adjacent" becomes `d1088ba` / SS101) are changed. `core/executor.py` is not in `security/protected_state_registry.py` or `security/scope_guard.py` (git grep at master: no match). Its A3 governance record should still be checked before a PR (CLAUDE.md "see the relevant `campaigns/*/` subdirectory").

| Option | Cost / effort / risk |
|---|---|
| 1. Drop the CLAUDE.md patches (v4, C4 v2) and R123 v4; revive D1D2 + v6 as one docs-only PR | Small: one branch, a fresh review at 87aaf21, executor tests on Windows and Linux. Low risk (docstrings only). |
| 2. Option 1, plus a fresh CLAUDE.md accuracy pass re-deriving A8's 8 points on top of PR #4 | Adds a review cycle. A8's 8 points were never checked one by one against the current file (F6 assessment:9). |
| 3. Drop everything | Free. The executor docstrings keep the hardlink and link-count wording that v6 corrects. |
| 4. Revive all, including R123 (rebuild the ordered series) | Most effort. R123 changes runtime strings, so it needs test review. Low value. |

**Evidence suggests (F6 assessment, FU`..\..\JARVIS-F6-DOCS-CHAIN-ASSESSMENT-2026-11-28.md`, lines 9-13):** don't apply the CLAUDE.md diffs as-is; D1D2 and v6 are low-risk revive candidates; revive R123 only as the full ordered series.
**My suggestion:** Option 1. Drop CLAUDE.md v4, C4 v2 and R123 v4, keeping the files as history. Revive D1D2 + v6 together as one docs-only PR, with a fresh independent review at 87aaf21 and a check of the A3 governance record. If someone later wants the A8 audit, it should be a fresh pass based on PR #4 (option 2), not a revival.
**Proposed next step:** Codex (gpt-6.2-sol) builds the branch from master with both patches applied under `01-CORE-ENGINE`. Claude runs the executor tests on Windows and Linux. A fresh Claude or Codex review that is not the worker checks it, Council gives a merge-readiness ruling, and Javed merges.
**Ruling format:** `F6: RULE option 1` · `F6: RULE option 2` · `F6: RULE option 3 (drop all)` · `F6: DEFER`

## 3. H2 — Long-term repository privacy
**Question:** Keep the GitHub repository private long-term, publish a reviewed separate snapshot, prepare a history release, or defer (Decisions:101; Packs:393-412)?
**Why it matters:** The history contains the owner's email and local paths (`Downloads\JARVIS-GIT-GUIDE.md:67`). A public release can't be fully undone.
**Verified 2026-11-28:**
- `gh repo view adityachandra110806-coder/JARVIS --json visibility` returns `"PRIVATE"`.
- `git log --all --format=%ae` gives exactly one author email (the owner's).
- No `*.key`, `*.pem` or `*.env` files are tracked at master.
- No `settings.local.json` or `.env` was ever added on any ref (`git log --all --diff-filter=A`: none).
- Javed (`Javed2104`) has Write access (GIT-GUIDE:6).
- **Unverified:** a full secret scan of the history, and other private material in the docs (the history contains local Windows paths throughout).

| Option | Cost / effort / risk |
|---|---|
| 1. Keep private, with a trigger for reconsidering | Free. Outside collaboration needs invited access or an evidence bundle (as B3 did). |
| 2. Publish a reviewed separate snapshot (no history) | Review effort for the chosen tree. Public copies persist. Readers lose lineage. |
| 3. Prepare a reviewed history release (rewrite/redact) | High effort. A rewrite breaks commit references across all records (FINDINGS, followups and PRs cite hashes). Old copies keep the data. |
| 4. Defer | Free. Same effect as 1, but with no stated policy. |

**Pack:** "The documented email and local-path exposure makes history review material to any option that releases history." (Packs:410)
**My suggestion:** Option 1. Keep it private. Set the policy now: if anything is ever published, it is a separately reviewed **snapshot** (option 2), never a rewrite of this history. The governance records cite commit hashes everywhere, so a rewrite would break the audit trail. Reconsider only when there is a concrete publication need.
**Proposed next step:** Claude records the ruling. Nothing changes on GitHub.
**Ruling format:** `H2: RULE option 1 (private; any release = reviewed snapshot, no history rewrite)` · `H2: RULE option 2|3` · `H2: DEFER`

## 4. H4 — `.gitattributes` for HANDOVER.md line endings
**Question:** Add a path-specific Git attribute for `02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md`, and if so, which one and on what trigger (Decisions:103; Packs:414-432)?
**Why it matters:** The Git guide warns that HANDOVER.md has mixed line endings and must not be checked out or restored (GIT-GUIDE:66). If Javed's clone shows a false modification, a fix is needed. If it doesn't, a new attribute can itself cause a full-file diff.
**Verified 2026-11-28 at `87aaf21`:**
- `git ls-files --eol`: `i/lf w/crlf attr/`.
- `git check-attr text eol`: both unspecified.
- No `.gitattributes` exists at master.
- Local `core.autocrlf=true`.
- `git status` is clean for the file.
- `git grep -c -P "\r$"` finds **no CR in the committed blob** at master or at the PR #9 tip (`docs/g2-handover-continuity`, which appends to the file; blob sizes 1,825,981 and 1,827,857 bytes).

So the committed file is pure LF, the CRLF in this worktree comes only from autocrlf, and the "mixed line endings" warning does not describe the committed state at 87aaf21. (Packs:17 recorded 20,951 CRLF and no lone LF or CR in this worktree, which fits the same picture.) Javed's clone has not been checked (H5 pending).

| Option | Cost / effort / risk |
|---|---|
| 1. Defer, with a trigger: act only if Javed's clone shows HANDOVER.md modified | Free. Needs a short symptom-collection checklist for Javed. |
| 2. Pin `eol=lf` for this path now | A PR, plus checks on clean Windows and Linux clones. Changes the Windows worktree form (CRLF to LF) and may churn local tools. |
| 3. Test `-text` (no conversion) in a scratch clone | Test effort only. Against an all-LF index it gives LF worktrees, so in practice the same as option 2. |

**Pack:** "The clean local state with distinct index and working-copy endings makes a symptom check on Javed's clone informative." (Packs:430)
**My suggestion:** Option 1, no attribute now. If Javed's clone ever shows the file modified, he sends `git ls-files --eol -- <path>`, `git config --get core.autocrlf`, and `git diff --stat -- <path>`. A rule is then tested in a scratch clone before any PR. I also suggest noting in the decisions record that the guide's "mixed endings" warning is stale for the committed blob. The guide's "don't checkout or restore this file" advice is harmless and can stay.
**Proposed next step:** Claude records the ruling and the symptom checklist. No repo change.
**Ruling format:** `H4: RULE option 1 (defer; trigger = Javed's clone shows it modified)` · `H4: RULE option 2` · `H4: RULE option 3`

## 5. I2 — Letter to the outside reviewer
**Question:** Send, update or drop the redrafted letter (Decisions:110; draft `C:\Users\DELL\Downloads\JARVIS-H0-LETTER-TO-REVIEWER-REDRAFT-2026-11-28.md`)?
**Why it matters:**
- The reviewer's 11-07 package (`Downloads\JARVIS-H0-PROJECT external reviewer's review and recommendation's.zip`, 764,072,322 bytes, size re-verified 2026-11-28) contained private material: the Claude memory folder, session records, logs with local paths, test-fixture `.key` files and a `settings.local.json` (letter:22, plus the 11-26 audit recorded in memory).
- The letter's request 1 asks the reviewer to locate, restrict and delete copies. That is the only remaining risk-reducing step.
- The local reviewer copies (`D:\javed\jarvis`, `D:\javed\javis h0`) were **deleted 2026-11-28** (G-1(h); `D:\javed` absent, verified).

**What the redraft needs before it can be sent:**
- **(a)** Letter:22 "e.g. [the 26 November copy]": the 11-26 copy was the local `D:\javed` copy, now deleted. Drop the bracket, or say the local copy on this PC has been deleted.
- **(b)** Letter:14, the test-count placeholder: the recorded pre-push numbers for the layout are **Windows 1,666 passed / 14 skipped / 0 failed (×3), Linux 1,661 passed / 19 skipped / 0 failed** (`D:\jarvis-prepush\PREPUSH-REPORT.md:12,14`). I4 below keeps that file.
- **(c)** Letter:25, the optional paragraph about the reviewer reviewing PRs: **unverified** whether the outside reviewer is Javed. The reviewer's material was stored under `D:\javed`, and Javed has Write access. Aditya must confirm. If it is Javed, keep the paragraph and soften request 1 to "delete stray copies".
- **(d)** Letter:29, `[Your name]`.

| Option | Cost / effort / risk |
|---|---|
| 1. Update (a)–(d), then Aditya sends it | Small. Sending uses Aditya's own account, which G-3 leaves to his hands. Closes the private-material loop if the reviewer confirms deletion. |
| 2. Drop | Free. The private material in the reviewer's copies stays unaddressed. |
| 3. Defer until Aditya confirms who the reviewer is | Free. The copies stay out there meanwhile. |

**My suggestion:** Option 1. Claude makes edits (a), (b) and (d)-as-placeholder in a new file (keeping the 11-28 redraft unchanged). Aditya confirms (c) and sends. Keep request 1 (private material) and request 2 (package hash) as written. Keep the reviewer's zip in Downloads until the reviewer confirms request 2, because it is the hash reference.
**Proposed next step:** Claude writes `JARVIS-H0-LETTER-TO-REVIEWER-r3-2026-11-28.md`. Aditya fills in his name, decides (c), and sends. Claude records "sent <date>" when Aditya says so.
**Ruling format:** `I2: RULE option 1 (update a-d; Aditya sends)` · `I2: RULE option 2 (drop)` · `I2: DEFER until reviewer identity confirmed`

## 6. I4 — Scratch cleanup
**Question:** Which scratch paths are deleted, which are kept, and which are exported first (Decisions:112; inventory FU`wave1-2026-11-28\I4-CLEANUP-INVENTORY.md`)?
**Why it matters:** Up to about 5 GB of space, and less clutter. But two WSL distros hold evidence for open B5 gates (Decisions:37: F-107 disposable permission proof on `jarvis-f107-proof`, and the F-090 v4 fresh-distro gate). Some scratch folders also hold the only copies of the pre-push records. Free space: C: 16 GB, D: 198 GB (verified), so space is not urgent.

**Re-verified 2026-11-28, read-only:**
- All inventory paths still exist with the same sizes. `D:\javed` is absent.
- `wsl -l -v`: Ubuntu (default), jarvis-f090-test, Ubuntu-24.04 and jarvis-f107-proof, all Stopped. WSL 2.7.11.0 supports `--export … --format tar.gz`.
- **`~/jarvis-branch`** (Ubuntu-24.04): HEAD `ea8c05b`, which is an ancestor of PR #1 (`370f8c5`). Its one uncommitted file `01-CORE-ENGINE/tests/test_f092_unauth_drain.py` (SHA-256 `a3b9e90f…fd872`) is **byte-identical to that file at PR #1 commit `67d95f7`** ("give slot-accounting tests a longer drain deadline"), which `370f8c5` later superseded. It is not byte-identical to the `370f8c5` version itself. No unique work.
- **`~/jarvis-h0-linux-verify`**: its two untracked files `tests/_recovery_guard_worker.py` and `tests/test_recovery_guard_cross_process.py` are **byte-identical (cmp)** to master's `01-CORE-ENGINE/tests/` copies. No unique work.
- **`D:\jarvis-final-check\uncommitted\`** holds the pre-layout dirty files. `cross_device_sync.py` and `test_f092_unauth_drain.py` match PR #1 commit `ea8c05b`. `HARDWARE_RUNBOOK.md` matches **no** PR #1 version, so it is possibly unique. Keep it.
- Not in the inventory: `~/jarvis_advisory_etc` (empty) and `~/jarvis_advisory_home` (09-04, holds `jarvis_safety.db` and `jarvis_audit.db`). Keep them; no ruling is requested for them.
- Repo root: 1 `.pytest_cache`, **21 readable** and **35 locked** `.pytest_tmp_*` directories, and 6 locked `UsersDELL*` directories (names listed below).

### Per-path table
| # | Path | Size | Action | Why |
|---|---|---|---|---|
| W1 | `D:\jarvis-reorg\tmp-baseline`, `D:\jarvis-reorg\tmp-reorg` | 0.045 GB | **DELETE** | pytest basetemps |
| W2 | `D:\jarvis-reorg\baseline-pytest.log`, `reorg-pytest.log` | ~9 KB | **KEEP** | evidence for b409d6d |
| W3 | `D:\jarvis-final-check\win\{t1,t2,t3,t4,t10,t12,tf,tr}` | ~0.136 GB | **DELETE** | basetemps |
| W4 | `D:\jarvis-final-check\win\{SUMMARY.txt,per-file.csv,*.log}` | small | **KEEP** | test records |
| W5 | `D:\jarvis-final-check\branch\t1` | ~0.023 GB | **DELETE** | basetemp |
| W6 | `D:\jarvis-final-check\branch\{full.log,SUMMARY.txt}`, `branch-linux\`, `linux\`, `sweep2\`, `agentA\`, `agentB\`, `uncommitted\`, top-level `*.md/*.sh/*.ps1/*.csv/codex.log/bundle-verify.txt`, `jarvis-h0-7f122ca-all.bundle` | ~2 MB + 3.7 MB bundle | **KEEP** | records and PR bodies; `uncommitted\HARDWARE_RUNBOOK.md` possibly unique |
| W7 | `D:\jarvis-final-check\agentC\{old,old.tar,venv-min}` | ~0.038 GB | **DELETE** | old tree snapshot and venv (the tree is in git) |
| W8 | `D:\jarvis-final-check\agentC\{scripts,new_links.txt,old_links.txt}` | small | **KEEP** | agent scripts and outputs |
| W9 | `D:\jarvis-final-check\sweep1` | empty | **DELETE** | empty |
| W10 | `D:\jarvis-prepush\tests\{t1,t2,t3,t4,t5}` | ~0.113 GB | **DELETE** | basetemps |
| W11 | `D:\jarvis-prepush\tests\{SUMMARY.txt,*.log}`, `linux\`, `agent2\`, `agent1\{check.py,pyc.py,report.txt}`, top-level `PREPUSH-REPORT.md`, `CODEX-RESULT.md`, `codex-prompt.md`, `codex.log`, `*.ps1/*.sh` | small | **KEEP** | pre-push records (cited by I2) |
| W12 | `D:\jarvis-prepush\agent1\pyc` | ~0.011 GB | **DELETE** | compiled-bytecode sweep output |
| W13 | `D:\jarvis-scratch-2026-10-18` (all: `f114-bt`, `f116b-bt`) | 0.001 GB | **DELETE** | basetemps, clones already gone |
| W14 | `D:\JARVIS-H0-REORG-LOGS` | 0.125 GB | **EXPORT (zip) → DELETE** | robocopy dry-run logs of the never-executed 11-07 script, kept as a zip |
| W15 | `D:\jarvis-backup-2026-09-27` | 0.717 GB | **KEEP** | full 09-27 working-tree copy. Not proven superseded (it may hold untracked files) |
| W16 | `D:\jarvis-bundles`, `D:\jarvis-work`, `D:\jarvis-scratch`, `D:\JARVIS-H0-SAFETY-SAVES-2026-11-07` | — | **KEEP** | records, worktrees, bundles |
| R1 | Repo root `.pytest_cache` + 21 readable `.pytest_tmp_*` (list below) | ~0.09 GB | **DELETE** | old test basetemps, gitignored (`.gitignore:32`) |
| R2 | Repo root: 35 locked `.pytest_tmp_*` + 6 `UsersDELL*` (list below) | unknown | **ADITYA (elevated): take ownership → zip → delete** | Content unreadable, so a unique-work check is impossible without ownership. An admin shell is Aditya's hands. |
| L1 | WSL Ubuntu-24.04 `~/jarvis-prepush` | 597 MB | **COPY `audit-fixed.log` out → DELETE** | test temps and trees |
| L2 | `~/jarvis-final-check`, `~/jarvis-final-check-B`, `~/jarvis-final-check2` | 303 MB | **DELETE** | temps; clean clones at 7f122ca/87aaf21 |
| L3 | `~/jarvis-branch` | 76 MB | **SAVE DIFF → DELETE** | the uncommitted file = PR #1 commit `67d95f7` (verified) |
| L4 | `~/jarvis-h0-linux-verify` | 40 MB | **DELETE** | untracked files = master (verified) |
| L5 | `~/jv_venv`, `~/jarvis_advisory_*` | — | **KEEP** | live test venv / not inventoried |
| D1 | Distro `jarvis-f107-proof` (1.417 GB vhdx) | 1.4 GB | **EXPORT, KEEP REGISTERED** | evidence for the open B5 F-107 permission proof (Javed's B3 review input) |
| D2 | Distro `jarvis-f090-test` (3.583 GB vhdx) | 3.6 GB | **EXPORT → verify → UNREGISTER** | A used distro can't serve the F-090 *fresh*-distro gate. The export keeps its contents and can be re-imported. |
| D3 | Distros `Ubuntu` (default) and `Ubuntu-24.04` | — | **KEEP** | default distro and live test distro |

Readable R1 names: `.pytest_cache`, `.pytest_tmp_adv_review_xproc_1` … `_5`, `.pytest_tmp_c4_fullenv_20260818`, `.pytest_tmp_codex_b5_full_20260818`, `.pytest_tmp_codex_b5_lock_audit_20260818`, `.pytest_tmp_codex_b5_lock_full_20260818`, `.pytest_tmp_codex_b5_lock_repro_20260818`, `.pytest_tmp_codex_b5_lock_target_20260818`, `.pytest_tmp_codex_c3_fb5d940370014f17bd40eab12a21b282`, `.pytest_tmp_codex_c3_full_9887e9ce9fbd4ce7b9db89bca4c5f9e6`, `.pytest_tmp_cr013_post_merge_full`, `.pytest_tmp_cr014_postmerge_master`, `.pytest_tmp_cr014_premerge_master`, `.pytest_tmp_indep_verify_trust`, `.pytest_tmp_indep_verify_trust_callers`, `.pytest_tmp_post_incorporation_full`, `.pytest_tmp_precommit_final`, `.pytest_tmp_verify_recovery_guard_xproc`.
Locked R2 names: `.pytest_tmp_a1_{defect_postfix,defect_repro,full_run1,full_run2,targeted,targeted_final}_20260825`, `.pytest_tmp_approval_identity_{baseline,callers,final_callers,final_focused,final_full,full,full_rerun,new}`, `.pytest_tmp_c4_{bootstrap,required}_20260818`, `.pytest_tmp_codex_b2_{full,mr,required,target}_20260818`, `.pytest_tmp_codex_b3_{evidence2,evidence,exact,full,patch,required,target}_20260818`, `.pytest_tmp_current_full`, `.pytest_tmp_current_full_final`, `.pytest_tmp_m1_{after,baseline,targeted}_20260821`, `.pytest_tmp_t1_b_fix`, `.pytest_tmp_t1_b_fix_baseline_extra`, `.pytest_tmp_t1_b_fix_targeted2`, and the six `UsersDELL…` directories listed in the inventory (§4).

### Exact commands (PowerShell; run in this order; stop at the first failed check)
```powershell
# --- 0. Log folder, transcript, guard ---
$B = 'D:\jarvis-bundles\i4-cleanup-2026-11-28'
New-Item -ItemType Directory -Force $B | Out-Null
Start-Transcript -Path "$B\DELETION-TRANSCRIPT.txt" -Append
function Remove-Logged([string]$P) {
  if (-not (Test-Path -LiteralPath $P)) { "SKIP (absent) $P" | Tee-Object -Append "$B\DELETION-LOG.txt"; return }
  if ($P -notmatch '^(D:\\jarvis-reorg\\|D:\\jarvis-final-check\\|D:\\jarvis-prepush\\|D:\\jarvis-scratch-2026-10-18|D:\\JARVIS-H0-REORG-LOGS|C:\\Users\\DELL\\Downloads\\jarvis-h0\\\.pytest_)') { throw "REFUSED (outside approved scope): $P" }
  $s = (Get-ChildItem -LiteralPath $P -Recurse -Force -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum)
  "{0:o} DELETE {1} files={2} bytes={3}" -f (Get-Date), $P, $s.Count, $s.Sum | Tee-Object -Append "$B\DELETION-LOG.txt"
  Remove-Item -LiteralPath $P -Recurse -Force -Confirm:$false
}

# --- 1. EXPORTS FIRST (D1, D2, W14, L1, L3) ---
wsl.exe --terminate jarvis-f107-proof; wsl.exe --terminate jarvis-f090-test
wsl.exe --export jarvis-f107-proof "$B\jarvis-f107-proof-2026-11-28.tar.gz" --format tar.gz
wsl.exe --export jarvis-f090-test  "$B\jarvis-f090-test-2026-11-28.tar.gz"  --format tar.gz
foreach ($t in "$B\jarvis-f107-proof-2026-11-28.tar.gz","$B\jarvis-f090-test-2026-11-28.tar.gz") {
  $n = (tar -tzf $t | Measure-Object).Count; if ($n -lt 1000) { throw "export check FAILED: $t ($n entries)" }
  if (-not (tar -tzf $t | Select-String -SimpleMatch 'etc/os-release')) { throw "export check FAILED (no etc/os-release): $t" }
  "{0}  {1}  entries={2}" -f (Get-FileHash $t -Algorithm SHA256).Hash, (Split-Path $t -Leaf), $n | Tee-Object -Append "$B\SHA256SUMS.txt"
}
Compress-Archive -LiteralPath 'D:\JARVIS-H0-REORG-LOGS' -DestinationPath "$B\JARVIS-H0-REORG-LOGS-2026-11-07.zip"
Add-Type -AssemblyName System.IO.Compression.FileSystem
$z = [IO.Compression.ZipFile]::OpenRead("$B\JARVIS-H0-REORG-LOGS-2026-11-07.zip"); $zc = ($z.Entries | ? { $_.Length -gt 0 -or $_.Name }).Count; $z.Dispose()
$fc = (Get-ChildItem -LiteralPath 'D:\JARVIS-H0-REORG-LOGS' -Recurse -Force -File).Count
if ($zc -lt $fc) { throw "zip check FAILED: $zc entries vs $fc files" }
"{0}  JARVIS-H0-REORG-LOGS-2026-11-07.zip  files={1}" -f (Get-FileHash "$B\JARVIS-H0-REORG-LOGS-2026-11-07.zip").Hash, $fc | Tee-Object -Append "$B\SHA256SUMS.txt"
wsl.exe -d Ubuntu-24.04 --cd ~ -- cp -p jarvis-prepush/audit-fixed.log /mnt/d/jarvis-bundles/i4-cleanup-2026-11-28/wsl-jarvis-prepush-audit-fixed.log
wsl.exe -d Ubuntu-24.04 --cd ~ -- bash -c "git -C jarvis-branch diff > /mnt/d/jarvis-bundles/i4-cleanup-2026-11-28/wsl-jarvis-branch-uncommitted.diff"
wsl.exe -d Ubuntu-24.04 --cd ~ -- sha256sum jarvis-branch/01-CORE-ENGINE/tests/test_f092_unauth_drain.py   # expect a3b9e90f...fd872 (= PR #1 67d95f7)

# --- 2. Windows D: temps (W1, W3, W5, W7, W9, W10, W12, W13, W14) ---
'D:\jarvis-reorg\tmp-baseline','D:\jarvis-reorg\tmp-reorg' | % { Remove-Logged $_ }
't1','t2','t3','t4','t10','t12','tf','tr' | % { Remove-Logged "D:\jarvis-final-check\win\$_" }
Remove-Logged 'D:\jarvis-final-check\branch\t1'
'old','old.tar','venv-min' | % { Remove-Logged "D:\jarvis-final-check\agentC\$_" }
Remove-Logged 'D:\jarvis-final-check\sweep1'
't1','t2','t3','t4','t5' | % { Remove-Logged "D:\jarvis-prepush\tests\$_" }
Remove-Logged 'D:\jarvis-prepush\agent1\pyc'
Remove-Logged 'D:\jarvis-scratch-2026-10-18'
Remove-Logged 'D:\JARVIS-H0-REORG-LOGS'      # only after the zip check above passed

# --- 3. Repo-root readable temps (R1) ---
$root = 'C:\Users\DELL\Downloads\jarvis-h0'
$r1 = '.pytest_cache','.pytest_tmp_adv_review_xproc_1','.pytest_tmp_adv_review_xproc_2','.pytest_tmp_adv_review_xproc_3','.pytest_tmp_adv_review_xproc_4','.pytest_tmp_adv_review_xproc_5','.pytest_tmp_c4_fullenv_20260818','.pytest_tmp_codex_b5_full_20260818','.pytest_tmp_codex_b5_lock_audit_20260818','.pytest_tmp_codex_b5_lock_full_20260818','.pytest_tmp_codex_b5_lock_repro_20260818','.pytest_tmp_codex_b5_lock_target_20260818','.pytest_tmp_codex_c3_fb5d940370014f17bd40eab12a21b282','.pytest_tmp_codex_c3_full_9887e9ce9fbd4ce7b9db89bca4c5f9e6','.pytest_tmp_cr013_post_merge_full','.pytest_tmp_cr014_postmerge_master','.pytest_tmp_cr014_premerge_master','.pytest_tmp_indep_verify_trust','.pytest_tmp_indep_verify_trust_callers','.pytest_tmp_post_incorporation_full','.pytest_tmp_precommit_final','.pytest_tmp_verify_recovery_guard_xproc'
$r1 | % { Remove-Logged (Join-Path $root $_) }
git -C $root status --short    # must show only the pre-existing '?? .claude/' (plus Permission-denied warnings for the R2 dirs)

# --- 4. WSL home folders (L1-L4) ---
wsl.exe -d Ubuntu-24.04 --cd ~ -- rm -rf -- jarvis-prepush jarvis-final-check jarvis-final-check-B jarvis-final-check2 jarvis-branch jarvis-h0-linux-verify
wsl.exe -d Ubuntu-24.04 --cd ~ -- ls -d jarvis-prepush jarvis-final-check jarvis-final-check-B jarvis-final-check2 jarvis-branch jarvis-h0-linux-verify   # expect "No such file" x6
"{0:o} WSL Ubuntu-24.04 ~/ removed: jarvis-prepush jarvis-final-check jarvis-final-check-B jarvis-final-check2 jarvis-branch jarvis-h0-linux-verify" -f (Get-Date) | Tee-Object -Append "$B\DELETION-LOG.txt"

# --- 5. Distro D2 only (D1 stays registered) ---
wsl.exe --unregister jarvis-f090-test
"{0:o} WSL unregister jarvis-f090-test (export: jarvis-f090-test-2026-11-28.tar.gz, hash in SHA256SUMS.txt)" -f (Get-Date) | Tee-Object -Append "$B\DELETION-LOG.txt"
wsl.exe -l -v
# Rollback for D2: wsl.exe --import jarvis-f090-test D:\wsl\jarvis-f090-test "$B\jarvis-f090-test-2026-11-28.tar.gz"
Stop-Transcript

# --- 6. R2 locked dirs: ADITYA ONLY, in an elevated PowerShell, one directory at a time ---
# $p = 'C:\Users\DELL\Downloads\jarvis-h0\<exact name from the R2 list>'
# takeown /F $p /R /D Y ; icacls $p /grant "$($env:USERNAME):(OI)(CI)F" /T
# Get-ChildItem -LiteralPath $p -Recurse -Force | Select FullName,Length   # look before deleting
# Compress-Archive -LiteralPath $p -DestinationPath "D:\jarvis-bundles\i4-cleanup-2026-11-28\R2-$(Split-Path $p -Leaf).zip" ; Remove-Item -LiteralPath $p -Recurse -Force
```
The vhdx of Ubuntu-24.04 does not shrink after step 4 unless it is compacted. That is not proposed here: D: has 198 GB free. Claude's own delete commands were refused earlier by the auto-mode classifier (`Downloads\JARVIS-PROGRESS-LOG-2026-11-28.md:62`). If that happens again, Aditya runs the same block.

| Option | Cost / effort / risk |
|---|---|
| 1. Table as written (temps only; exports first; f107 kept registered; f090 exported and unregistered; R2 left to Aditya elevated) | About 0.55 GB on D: now, about 1 GB inside WSL, and 3.6 GB vhdx minus the f090 export size. Low risk: everything possibly unique is kept or exported. |
| 2. Option 1, but keep `jarvis-f090-test` registered too (export only) | Frees about 3.6 GB less. Zero loss risk. |
| 3. Whole-folder deletes per the inventory's CANDIDATE-DELETE column | More space, but it would delete the pre-push records and `uncommitted\HARDWARE_RUNBOOK.md` (possibly unique). Not supported. |
| 4. Defer | Free. Clutter stays. |

**Inventory:** about 1.45 GB certain and up to about 7.2 GB with the conditional items (inventory:102-108). It flags `~/jarvis-branch` and `~/jarvis-h0-linux-verify` "bundle first". Both are now verified as holding no unique work.
**My suggestion:** Option 1. If the Council prefers zero irreversibility while B5 is open, option 2. Either way R2 stays with Aditya, because it needs an elevated shell and its contents can't be checked first.
**Proposed next step:** Claude runs steps 0–5 (or hands the block to Aditya if refused), then reports the DELETION-LOG and SHA256SUMS. Aditya runs step 6 when convenient.
**Ruling format:** `I4: RULE option 1` · `I4: RULE option 2 (no unregister)` · `I4: EDIT <rows>` · `I4: DEFER`

## 7. C2 — F-131 containment design route
**Question:** F-131 is now registered as an OPEN candidate in PR #3 (approved 11-28, not merged). What, if anything, is done next on its reproduction and containment design?
**Why it matters:**
- F-131 is a check-then-use race in `LocalDispatcher._confine()`. The path is resolved and checked once, then the file operation acts on the returned string by name (`01-CORE-ENGINE/capabilities/local_dispatcher.py:403-425` at master, verified).
- Proposed severity is Medium (Council B59-4, provisional, never ruled).
- The register row (`docs/register-candidates` `c9c8c42`, FINDINGS.md:315) records non-independent Director scratch results. With a deterministic hook, 5/5 runs escaped. In an unhooked race, `delete_file` escaped 207/3000 and 75/3000 times. Windows/NTFS only; Linux and MissionRunner end-to-end were not run.
- B59-4's condition, an independent reproduction, was **never met**. The provider filter refused the Codex reproduction 4 times, and the Claude route was cut off by a safety classifier (FU`SESSION-SUMMARY-2026-10-19.md:113`; FU`sol-wave-2026-10-03\COUNCIL-B62\RESULT.md:17`). That is what the original "provider-access route" in C2 (Decisions:51) referred to.

**Design history:** r1, r2 and r3 all **FAIL** (FU`sol-wave-2026-10-03\R-f131-containment-design-r{1,2,3}-*\RESULT.md:1`). The r4 run hit a credit failure and its partial DESIGN.md is unreviewed. The kept `W-f131-containment-design-r4b` brief (FU`sol-wave-2026-10-03\QUEUE-2026-10-17-NOT-DISPATCHED\W-f131-containment-design-r4b.BRIEF.md`) is pinned to `b7eebc8`, uses pre-layout paths and names model `gpt-6-sol`. "Re-pinning" it therefore means rewriting it for `87aaf21`, the `01-CORE-ENGINE/` paths and `--model gpt-6.2-sol` (P2).

**Exposure context:**
- G1 made `local_dispatcher` the dev/test dispatcher, not production (Decisions:204).
- G2 classed it S, safety-relevant (Decisions:203).
- PR #7 (approved, option b) makes `run_python` default-off. A background process left by an approved `run_python` step is the precondition example the row gives.

| Option | Cost / effort / risk |
|---|---|
| 1. Register only (PR #3); defer reproduction and design with a trigger: before `local_dispatcher` is proposed for any non-dev use, or if `run_python` is turned back on by default | Free now. The race stays open in a dev/test component. |
| 2. Independent reproduction first, by Javed under the B3 amendment, on his own Windows machine (non-network, scratch folder) | One bounded human task. It meets B59-4 and gives a basis for a severity ruling. Needs Javed's acceptance. |
| 3. Rewrite and dispatch r4b (design only, handle-bound containment with a requirement trace) plus an independent review | One Codex worker run plus a review. Three earlier rounds failed. The provider filter may refuse again. |
| 4. Option 2, then option 3 only if the reproduction succeeds and the trigger in option 1 fires | Staged. No spend until it's needed. |

**My suggestion:** Option 4: register now (already done in PR #3), and put the independent reproduction on Javed's review list as a low-priority item. Leave `W-f131-containment-design-r4b` undispatched. If it is ever needed, rewrite it for `87aaf21` and gpt-6.2-sol, and dispatch it only once the reproduction succeeds and `local_dispatcher` moves toward non-dev use. Severity stays "proposed Medium, not ruled" until the reproduction is done. *(This doesn't take the "re-pin r4b now" path. Three design FAILs, a dev-only component and `run_python` default-off make a fourth AI design round low value right now.)*
**Proposed next step:** Claude records the ruling and adds "F-131 independent reproduction (Windows, scratch)" to the Javed review-inputs list, with the row's evidence paths and the harness hash (`candB_race.py` sha256 `29b2af3d…25be`). Nothing is dispatched.
**Ruling format:** `C2: RULE option 4` · `C2: RULE option 1 (defer; trigger <...>)` · `C2: RULE option 2` · `C2: RULE option 3 (rewrite r4b at 87aaf21)`
