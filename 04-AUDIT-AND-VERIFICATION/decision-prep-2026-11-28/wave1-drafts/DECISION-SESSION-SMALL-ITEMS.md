# Decision session — small items: A2, F6, H2, H4, I2, I4, C2

**DRAFT rev2. Options and suggestions for a Council ruling under G-3. Corrected by Codex after cross-check R-xcheck-small-items-r1, 2026-11-28.**

Under G-3 (`Downloads\JARVIS-OPEN-DECISIONS-2026-11-27.md:157-161`), the Council (a separate read-only Codex session, key `COUNCIL-<item>-rN`, never the worker or reviewer of the same item) rules. Each ruling is recorded as "Ruled by: Council (delegated by Aditya, 2026-11-28, G-3). Second-person check: pending (Javed)." Aditya may overrule any ruling. The G-3 limits still apply: Council never merges or pushes, master is never touched, and money, accounts, the server and physical drives need Aditya's own hands. Under the G-3 amendment (`:163-166`), deletions the Council approves may run while Aditya is away, but anything that may hold unique work is exported or bundled first, the copy is verified, and every deletion is logged. Under the B3 amendment (`:169-172`), Javed does all human review work, with no external hire.

Each item ends with "Evidence suggests" (from the prep record, where one exists) and **my suggestion**, which is marked separately. Every "next step" is **proposed**. It depends on the ruling and on Javed accepting his role (still pending).

Verified on 2026-11-28 against repo master `87aaf21` (read-only). Abbreviations: **Decisions** = `C:\Users\DELL\Downloads\JARVIS-OPEN-DECISIONS-2026-11-27.md`; **Packs** = `C:\Users\DELL\Downloads\JARVIS-DECISION-PACKS-2026-11-27.md`; **FU** = `C:\Users\DELL\Downloads\jarvis-audit-2026-09-25\followups\`.

**Independence note for the Council session.** The A2 prep was produced by Codex job `R-a2-ratification-prep-r1`, and the F6, I2 and I4 prep was produced by Claude. The Council session for these items must use a fresh key and must not reuse either job.

## Order and dependencies
- **A2 first.** B13 is parked "until A2 rules" (Decisions:183). C1's use of the overnight r5–r7 material "still waits on A2" (Decisions:140, :188). B2 also waits on A2 (Decisions:188).
- **C2 is independent.** The F-131 register row is proposed in PR #3 (approved 11-28, awaiting merge). C2 only decides the *design and reproduction route*. B12 kept `W-f131-containment-design-r4b` only for that case (Decisions:148).
- **F6** depends on PR #4 for anything that touches CLAUDE.md. PR #4 already fixes the two CLAUDE.md errors that F6 names.
- **I2** is Aditya's action in the end: a ruling can settle the text, but only Aditya can send it.
- **I4** proposes verified exports and guarded Windows scratch cleanup. WSL home folders and repo-root paths stay out of the command block. Any later review of the locked repo-root directories is for Aditya.
- **H2 and H4** are independent and low-cost.

---

## 1. A2 — Ratify or re-review work done under unverified authority
**Question:** For each of the six items produced on 2026-10-20/21 under the since-revoked B59-1 delegation and an authorization file now classified UNVERIFIED, should it be ratified as-is, ratified with a record correction, sent for human re-review, or reverted (Decisions:14)?
**Why it matters:** All five commits are already on master (verified: `git merge-base --is-ancestor` exits 0 for `0927faa`, `572f4aa`, `b1e3b9d`, `b7eebc8` and `ddc6b30`). Until A2 rules, their authority is open, B13 stays parked, and C1/B2 cannot cite the r5–r7 material as evidence.

| # | Item | Prep finding (FU`codex-2026-11\R-a2-ratification-prep-r1\RESULT.md`) | Evidence suggests (prep) |
|---|---|---|---|
| 1 | `0927faa`: FINDINGS F-111/F-113/F-116 amendments | Claims check out. F-116 still calls candidate B "proposal-only" although its parent `ddc6b30` already implemented candidate B (RESULT.md:7) | Ratify with record correction |
| 2 | `572f4aa`: F-117–F-129 added, **eight** rows amended (subject says six) | Evidence supports the bounded claims. The eight amended rows are F-011, F-014, F-040, F-070, F-098, F-103, F-105, F-110 (RESULT.md:8, :17) | Ratify with record correction |
| 3 | `b1e3b9d`: F-130 (Low) | Matches the code. The quoting/misfire part is a labelled inference (RESULT.md:9) | Ratify as-is |
| 4 | `b7eebc8`: F-132 (High) | The race is demonstrated with a fake dispatcher and synthetic admission. The High label came from Council B61-2. Production reachability is unverified (RESULT.md:10, :19) | Ratify with record correction |
| 5 | `ddc6b30`: F-116B clock seam (code) | Correct and narrowly scoped; no weakened check (RESULT.md:11, :23). The Codex rerun was blocked by its sandbox (RESULT.md:25, :41) | Human re-review if fresh runs are required |
| 6 | 2026-10-21 overnight audit (J1–J6, F-132 r5–r7) | J5 maps the results faithfully but drops some qualifications. r5–r7 are correctly recorded as FAIL (RESULT.md:12, :27-32) | Ratify with record correction, as candidate evidence only |

**New since the prep:**
- **Item 5:** Claude's addendum supplies the fresh runs at `87aaf21` (FU`codex-2026-11\R-a2-ratification-prep-r1\CLAUDE-ADDENDUM-F108-FRESH-RUN-2026-11-28.md:7-9`). Windows: 36 passed, 1 skipped, ×3. Linux (WSL Ubuntu 24.04): 37 passed, ×3. The separately selected three seam tests passed on Windows (addendum:9). Claude ran these checks. Open point: The addendum and Linux log do not establish an `A-3` label for these runs. The Linux log records the pin and all three totals (`D:\jarvis-work\logs-2026-11-28\linux-f108-87aaf21.log:1–10`).
- **Item 1:** the F-116 correction is already drafted in PR #17 (`docs/findings-stale-row-corrections` at `5f80115`). Its F-116 note records both remedies on master and that `ddc6b30` stays on A2's list. Council approved PR #17 for Javed (Decisions:211).
- **Items 3 and 4:** see `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:313` (F-130) and `:314` (F-132) at `87aaf21`. F-130's doc fix is PR #8 (approved). Item 6's candidates are already being handled one by one: they are registered through PR #3, F-134 was ruled Medium, CAND-06 was ruled (Decisions:135, :154), and C1 chose Model 5 (Decisions:188).

### Dispositions available for each item

Council can choose any column independently for each row (A2 prep RESULT.md:7–12).

| Item | Ratify as-is | Ratify with record correction | Human re-review | Revert or withdraw |
|---|---|---|---|---|
| 1 · `0927faa` | Leaves candidate B’s status stale and the approval language ambiguous. | Record B as committed and B55-1 as gate acceptance and referral for separate owner approval. Keep F-116 open and preserve the failed gates. | Check clock attribution and the approval record. | Removes valid activation and remedy history along with the stale wording. |
| 2 · `572f4aa` | Carries forward the understated amendment count and historical routing. | Record eight amendments and identify Council references as historical. Preserve statuses and evidence limits. | Focus on High F-118 and any proposed deployment or host claims. | Removes 13 candidates and restores the inaccurate F-105 executable-selection wording. |
| 3 · `b1e3b9d` | Retains the bounded finding and labelled inference. | Clarify the historical finding-number reservation. | Verify Windows task-storage or firing behavior if required. | Removes the finding while the capability behavior persists. |
| 4 · `b7eebc8` | Can read as a settled High severity decision. | Mark High provisional, cite scratch evidence and retain both demonstrated lease cases and the reachability limit. | Assess target-host admission, severity and the fence separately. | Removes visibility of the race while the runner behavior persists. |
| 5 · `ddc6b30` | Accepts the narrow seam on source, historical and fresh Claude evidence. | Record the blocked Codex rerun, the fresh Claude runs and the limits of the seam evidence. | Javed checks the three seam tests and the ordinary launcher on Windows and Linux if independent execution is required. | Restores wall-clock sensitivity and removes both expiry controls. |
| 6 · Overnight audit | Risks carrying preliminary severities and old routing forward as settled. | Retain as candidate evidence with qualifications, raw results and the failed designs intact. | Resolve reachability, severity and the r7 blockers before adopting claims or a fence. | Withdraw the reconciliation from decision use and keep raw results as evidence. |

**My suggestion:** the per-item rulings below.
- **1** `0927faa`: ratify with the PR #17 correction. Also record in the ruling that B55-1 was gate acceptance and referral, not owner approval.
- **2** `572f4aa`: ratify, with the ruling text recording that eight rows were amended, not six, and that the Council references in it are historical. No FINDINGS edit is needed.
- **3** `b1e3b9d`: ratify as-is.
- **4** `b7eebc8`: ratify, keeping **High as the provisional severity** until F-132 gets an owner or Council severity disposition. Cite the scratch evidence directly. Keeping it High is the cautious choice, and C1 already treats F-132 as the top risk.
- **5** `ddc6b30`: ratify with a record correction noting the blocked Codex rerun and Claude's non-independent fresh runs. Javed may re-review it in his normal PR review; that is optional.
- **6** overnight audit: retain as **candidate evidence only**. The ruling adopts none of its severities or production claims. The r5–r7 FAIL reviews may be cited by C1/B2 as records of failed designs and their blockers.

**Proposed next step:** Claude records the ruling in the decisions file. If the B55-1 and eight-row notes are wanted in the register, a small record PR adds them (Javed merges). B13 and C1/B2 can then cite A2 as ruled.
**Ruling format:** `A2: RULE <item 1–6: disposition and conditions>` · `A2: RULE items 1–6 as suggested` · `A2: DEFER <items> until <trigger>`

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

The two CLAUDE.md errors that row F6 names are both fixed in PR #4 (`docs/record-corrections` at `e075e07`). In the diff against master, `CLAUDE.md:131` (the preflight claim) and `CLAUDE.md:135` ("SS95-adjacent" becomes `d1088ba` / SS101) are changed. `core/executor.py` is not in `security/protected_state_registry.py` or `security/scope_guard.py` (git grep at master: no match). Its A3 governance record should still be checked before a PR (`CLAUDE.md:94` at `87aaf21` points to both `HANDOVER.md` and the relevant `campaigns/*/` subdirectory).

| Option | Cost / effort / risk |
|---|---|
| 1. Drop the CLAUDE.md patches (v4, C4 v2) and R123 v4; revive D1D2 + v6 as one docs-only PR | Small: one branch, a fresh review at 87aaf21, executor tests on Windows and Linux. Low risk (docstrings only). |
| 2. Option 1, plus a fresh CLAUDE.md accuracy pass re-deriving A8's 8 points on top of PR #4 | Adds a review cycle. A8's 8 points were never checked one by one against the current file (F6 assessment:9). |
| 3. Drop everything | Free. The executor docstrings keep the hardlink and link-count wording that v6 corrects. |
| 4. Revive all, including R123 (rebuild the ordered series) | Most effort. R123 changes runtime strings, so it needs test review. Low value. |

**Evidence suggests (F6 assessment, FU`..\..\JARVIS-F6-DOCS-CHAIN-ASSESSMENT-2026-11-28.md`, lines 9-13):** don't apply the CLAUDE.md diffs as-is; D1D2 and v6 are low-risk revive candidates; revive R123 only as the full ordered series.
**My suggestion:** Option 1. Drop CLAUDE.md v4, C4 v2 and R123 v4, keeping the files as history. Revive D1D2 + v6 together as one docs-only PR, with a fresh independent review at 87aaf21 and a check of the A3 governance record. If someone later wants the A8 audit, it should be a fresh pass based on PR #4 (option 2), not a revival.
**Proposed next step:** Codex (gpt-6.2-sol) builds the branch from master with both patches applied under `01-CORE-ENGINE`. Claude runs the executor tests on Windows and Linux. A fresh Claude or Codex review that is not the worker checks it, Council gives a merge-readiness ruling, and Javed merges.
**Ruling format:** `F6: RULE option 1` · `F6: RULE option 2` · `F6: RULE option 3 (drop all)` · `F6: RULE option 4 (rebuild all, including R123)` · `F6: DEFER`

## 3. H2 — Long-term repository privacy
**Question:** Keep the GitHub repository private long-term, publish a reviewed separate snapshot, prepare a history release, or defer (Decisions:101; Packs:393-412)?
**Why it matters:** The history contains the owner's email and local paths (`Downloads\JARVIS-GIT-GUIDE.md:67`). A public release can't be fully undone.
**Local Git checks at `87aaf21`:**
- `git log --all --format=%ae` gives exactly one author email (the owner's).
- No `*.key`, `*.pem` or `*.env` files are tracked at master.
- No `settings.local.json` or `.env` was ever added on any ref (`git log --all --diff-filter=A`: none).
- Open point: Current GitHub visibility and Javed’s access could not be independently verified because the GitHub API was blocked. The Git guide records the repo as private and lists `Javed2104` with Write access (GIT-GUIDE:4,6). Verify both in H5.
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

So the committed file is pure LF, the CRLF in this worktree comes only from autocrlf, and the "mixed line endings" warning does not describe the committed state at 87aaf21. (Packs:17 recorded 20,951 CRLF and no lone LF or CR in this worktree, which fits the same picture.) Open point: H5 still needs Javed’s clone status and line-ending evidence.

| Option | Cost / effort / risk |
|---|---|
| 1. Defer, with a trigger: act only if Javed's clone shows HANDOVER.md modified | Free. Needs a short symptom-collection checklist for Javed. |
| 2. Pin `eol=lf` for this path if Javed reproduces the false modification (Packs:425) | A PR, plus checks on clean Windows and Linux clones. Changes the Windows worktree form (CRLF to LF) and may churn local tools. |
| 3. Test `-text` (no conversion) in a scratch clone | Test effort only. With an LF index a fresh checkout can be LF. An existing CRLF worktree under `-text` can compare differently and show a full-file diff (Packs:426). Compare index and worktree bytes in both cases. |

**Pack:** "The clean local state with distinct index and working-copy endings makes a symptom check on Javed's clone informative." (Packs:430)
**My suggestion:** Option 1, no attribute now. If Javed's clone ever shows the file modified, he sends `git ls-files --eol -- <path>`, `git config --get core.autocrlf`, and `git diff --stat -- <path>`. A rule is then tested in a scratch clone before any PR. I also suggest noting in the decisions record that the guide's "mixed endings" warning is stale for the committed blob. The guide's "don't checkout or restore this file" advice is harmless and can stay.
**Proposed next step:** Claude records the ruling and the symptom checklist. No repo change.
**Ruling format:** `H4: RULE option 1 (defer; trigger = Javed's clone shows it modified)` · `H4: RULE option 2 (pin LF if reproduced)` · `H4: RULE option 3 (test -text)`

## 5. I2 — Letter to the outside reviewer
**Question:** Send, update or drop the redrafted letter (Decisions:110; draft `C:\Users\DELL\Downloads\JARVIS-H0-LETTER-TO-REVIEWER-REDRAFT-2026-11-28.md`)?
**Why it matters:**
- The reviewer's 11-07 package (`Downloads\JARVIS-H0-PROJECT external reviewer's review and recommendation's.zip`, 764,072,322 bytes, size re-verified 2026-11-28) contained private material: the Claude memory folder, session records, logs with local paths, test-fixture `.key` files and a `settings.local.json` (letter:22, plus the 11-26 audit recorded in memory).
- The letter's request 1 asks the reviewer to locate, restrict and delete copies. That is the only remaining risk-reducing step.
- The local reviewer copies (`D:\javed\jarvis`, `D:\javed\javis h0`) were **deleted 2026-11-28** (G-1(h); `D:\javed` absent, verified).

**What the redraft needs before it can be sent:**
- **(a)** Letter:22 "e.g. [the 26 November copy]": the 11-26 copy was the local `D:\javed` copy, now deleted. Drop the bracket, or say the local copy on this PC has been deleted.
- **(b)** Letter:14, the test-count placeholder: the recorded pre-push numbers for layout candidate `2da722a` are **Windows 1,666 passed / 14 skipped / 0 failed (×3), Linux 1,661 passed / 19 skipped / 0 failed** (`D:\jarvis-prepush\PREPUSH-REPORT.md:12,14`). I4 below keeps that file. Open point: The report supports the counts and does not establish an `A-3` label for these runs.
- **(c)** Letter:25, optional PR-review paragraph. Open point: Aditya needs to confirm the recipient’s identity. The local copies were under `D:\javed` and the Git guide lists `Javed2104` as the collaborator (GIT-GUIDE:6). If confirmed, keep the optional paragraph. In either case, retain the requests to locate copies, restrict access, delete unneeded copies and confirm completion. If the recipient is Javed, “delete any stray or unneeded copies” is appropriate wording.
- **(d)** Letter:29, `[Your name]`.

| Option | Cost / effort / risk |
|---|---|
| 1. Update (a)–(d), then Aditya sends it | Small. Sending uses Aditya's own account, which G-3 leaves to his hands. Closes the private-material loop if the reviewer confirms deletion. |
| 2. Drop | Free. The private material in the reviewer's copies stays unaddressed. |
| 3. Defer until Aditya confirms who the reviewer is | Free. The copies stay out there meanwhile. |
| 4. Send the current redraft as-is | Immediate. Sends the test-count, local-copy and signature placeholders, plus the unresolved optional PR paragraph. |

**My suggestion:** Option 1. Claude makes edits (a) and (b) in a new file. Keep request 1’s requests to identify where copies are stored, restrict access, remove unneeded copies and confirm completion. Remove the bracketed local-copy example and apply the recipient wording in (c) if appropriate. Keep request 2’s size, hash and confirmation request verbatim. Aditya resolves (c), fills in (d) and sends. Keep the reviewer’s ZIP in Downloads as the reference for request 2.
**Proposed next step:** Claude writes `JARVIS-H0-LETTER-TO-REVIEWER-r3-2026-11-28.md`. Aditya fills in his name, decides (c), and sends. Claude records "sent <date>" when Aditya says so.
**Ruling format:** `I2: RULE option 1 (update a-d; Aditya sends)` · `I2: RULE option 2 (drop)` · `I2: RULE option 4 (send current redraft)` · `I2: DEFER until reviewer identity confirmed`

## 6. I4 — Scratch cleanup
**Question:** Which scratch paths can be cleared, which are retained, and which should be exported first (Decisions:112; inventory FU`wave1-2026-11-28\I4-CLEANUP-INVENTORY.md`)?
**Why it matters:** The two disposable WSL distros hold evidence for open B5 gates (Decisions:37). The Windows and WSL scratch trees also contain test records, source snapshots and clones. The older ~15 GB deletion group in Decisions:112 is **deferred pending an exact path and contents inventory**, under either cleanup option.

**Read-only evidence and limits:**

- `D:\javed` is absent. The preserved `cross_device_sync.py` and `test_f092_unauth_drain.py` under `D:\jarvis-final-check\uncommitted` match PR #1 commit `ea8c05b` after line-ending normalization. The preserved `HARDWARE_RUNBOOK.md` differs from every checked PR #1 revision.
- W7’s old tree and tar match the tracked pre-layout content after line-ending normalization. Retain both snapshots.
- Open point: WSL enumeration was access-denied in the cross-check and the correction pass. The inventory records the distro names and earlier states (inventory:80–88). Check current registration, state and WSL export support from an authorized local shell before execution. Live folder contents remain unverified.
- Open point: The first draft reports that `~/jarvis-branch`’s modified test matched `67d95f7` and that `~/jarvis-h0-linux-verify`’s two untracked tests matched master. Local Git confirms `ea8c05b` is an ancestor of `370f8c5`, and confirms the `67d95f7` test hash (`a3b9e90f…fd872`) and its difference from the `370f8c5` blob. Those checks do not establish the live WSL files, refs, stashes, or ignored files. Preserve both clones.
- A read-only status check at the live Windows repo showed `.claude/` and two untracked `UsersDELL*` paths. R1 and R2 are excluded from execution. No repo status check is needed for the block’s Windows deletions because its exact targets are outside the repo and its guard rejects paths through Git markers and reparse points.

### Per-path disposition

| # | Path | Proposed action |
|---|---|---|
| W1, W3, W5, W9, W10, W12, W13 | Exact Windows temp leaves in the block | Remove a leaf and its subdirectories only if the whole tree contains directories alone and passes the scope guard. Hold every populated tree for a separate contents review. W13 applies only to `f114-bt` and `f116b-bt`, leaving their parent. |
| W2, W4, W6, W8, W11 | Reorg, final-check and pre-push logs, scripts, bundles, preserved changes and records | Keep, including `uncommitted\HARDWARE_RUNBOOK.md` and `D:\jarvis-prepush\PREPUSH-REPORT.md`. |
| W7 | `D:\jarvis-final-check\agentC\{old,old.tar,venv-min}` | Keep the old tree and tar. Defer the populated venv pending an exact contents review. |
| W14 | `D:\JARVIS-H0-REORG-LOGS` | Verify a fresh ZIP against the source-relative file paths and SHA-256 hashes, including hidden files, and preserve the source records. If recovery is needed, extract into a new empty directory and compare its file paths and hashes with the recorded manifest. |
| W15, W16 | `D:\jarvis-backup-2026-09-27`, `D:\jarvis-bundles`, `D:\jarvis-work`, `D:\jarvis-scratch`, `D:\JARVIS-H0-SAFETY-SAVES-2026-11-07` | Keep. |
| R1 | Repo-root `.pytest_cache` and readable `.pytest_tmp_*` | Defer. |
| R2 | Locked repo-root `.pytest_tmp_*` and six `UsersDELL*` (inventory §4, lines 58–63) | Defer for Aditya. A separate plan would need exact paths, a readable protected-content and mount check, and a verified archive with a restore procedure. If access changes are proposed, capture ownership and ACLs first and document how to restore them. No elevation, ownership or ACL changes in this block. |
| L1 | Ubuntu-24.04 `~/jarvis-prepush` | Keep the directory, `audit-fixed.sh` and `audit-fixed.log` in place. A later proposal needs the script’s provenance or preservation of both files, source-to-copy hash verification and recovery to a fresh path. |
| L2–L4 | `~/jarvis-final-check{,-B,2}`, `~/jarvis-branch`, `~/jarvis-h0-linux-verify` | Keep. Inventory:94–98 identifies clones or directories containing clones. If an evidence copy of L3 is requested, verify the diff and any included files against the live source and record the base commit. Restore only into a separate scratch copy at that commit. |
| L5 | `~/jv_venv` and `~/jarvis_advisory_*` | Keep, including the advisory databases. |
| D1 | Distro `jarvis-f107-proof` | Export and keep registered. Preserve the evidence for the open F-107 B5 gate. |
| D2 | Distro `jarvis-f090-test` | Export and keep registered in this run. Option 1 allows a later unregister proposal only after Aditya confirms the F-090 evidence is recorded (inventory:80) and a current protected-content and mount inventory establishes that no repo, bundle or record would be lost. Option 2 closes the unregister proposal and keeps the distro registered. |
| D3 | Distros `Ubuntu` and `Ubuntu-24.04` | Keep. |

### PowerShell block for options 1 and 2

Run in a fresh PowerShell process after the ruling, with scratch writers and the two export distros idle. The block uses a new output directory outside the existing bundles. Every export must pass before deletion starts. A populated or protected Windows target is retained. There is no WSL deletion or unregister command under either option.

```powershell
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Get-ScopeItem([string]$Path) {
    $full = [IO.Path]::GetFullPath($Path)
    if ($full -cne $Path -or $full -notmatch '^D:\\') { throw "Unexpected path: $Path" }
    $resolved = Resolve-Path -LiteralPath $Path
    if ($resolved.Provider.Name -ne 'FileSystem' -or
        $resolved.ProviderPath -ine $Path) { throw "Unexpected resolution: $Path" }
    for ($part = $Path; $part; $part = [IO.Path]::GetDirectoryName($part)) {
        $item = Get-Item -LiteralPath $part -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Reparse point or mount boundary: $part"
        }
        if ($item.PSIsContainer -and
            ((Test-Path -LiteralPath (Join-Path $part '.git')) -or
             ((Test-Path -LiteralPath (Join-Path $part 'HEAD') -PathType Leaf) -and
              (Test-Path -LiteralPath (Join-Path $part 'objects') -PathType Container)))) {
            throw "Git repository or worktree: $part"
        }
    }
    Get-Item -LiteralPath $Path -Force
}

function Read-Tree([string]$Path) {
    $item = Get-ScopeItem $Path
    if ($item.PSIsContainer) {
        foreach ($child in Get-ChildItem -LiteralPath $Path -Force) {
            Read-Tree $child.FullName
        }
    }
    $item # Descendants precede parents.
}

function Get-Sha256([string]$Path) {
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
}

function Invoke-CheckedNative([string]$Program, [string[]]$Arguments) {
    $output = & $Program @Arguments
    $code = $LASTEXITCODE
    if ($code -ne 0) { throw "$Program $($Arguments -join ' ') failed with exit $code" }
    $output
}

function Write-Receipt([string]$Message) {
    Add-Content -LiteralPath $receipt -Encoding UTF8 -Value ('{0:o} {1}' -f (Get-Date), $Message)
}

function Save-VerifiedLogs([string]$Source, [string]$ZipPath) {
    if ($Source -cne 'D:\JARVIS-H0-REORG-LOGS') { throw "Wrong log source: $Source" }
    $sourceItem = Get-ScopeItem $Source
    if (-not $sourceItem.PSIsContainer) { throw "Expected a log directory: $Source" }
    $expected = [Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal)
    foreach ($file in (Read-Tree $Source | Where-Object { -not $_.PSIsContainer })) {
        $name = $file.FullName.Substring($Source.Length + 1).Replace('\','/')
        $expected.Add($name, (Get-Sha256 $file.FullName))
    }
    if ($expected.Count -eq 0) { throw "No source logs: $Source" }
    [IO.Compression.ZipFile]::CreateFromDirectory($Source, $ZipPath)
    $zip = [IO.Compression.ZipFile]::OpenRead($ZipPath)
    try {
        $seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
        $hasher = [Security.Cryptography.SHA256]::Create()
        try {
            foreach ($entry in $zip.Entries) {
                $name = $entry.FullName
                if ($name.EndsWith('/')) {
                    $dir = Join-Path $Source ($name.TrimEnd('/').Replace('/','\'))
                    if (-not $name -or $name -match '(^|/)\.\.?(/|$)|^/|\\|:' -or
                        -not (Get-ScopeItem $dir).PSIsContainer) {
                        throw "Unexpected ZIP directory: $name"
                    }
                    continue
                }
                if (-not $seen.Add($name) -or -not $expected.ContainsKey($name)) {
                    throw "Unexpected or duplicate ZIP file: $name"
                }
                $stream = $entry.Open()
                try { $hash = [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-','') }
                finally { $stream.Dispose() }
                if ($hash -cne $expected[$name]) { throw "ZIP hash mismatch: $name" }
            }
        } finally { $hasher.Dispose() }
        if ($seen.Count -ne $expected.Count) { throw 'Missing files in log ZIP' }
    } finally { $zip.Dispose() }
    $after = @(Read-Tree $Source | Where-Object { -not $_.PSIsContainer })
    if ($after.Count -ne $expected.Count) { throw 'Log source changed during export' }
    $manifest = foreach ($file in $after) {
        $name = $file.FullName.Substring($Source.Length + 1).Replace('\','/')
        if (-not $expected.ContainsKey($name) -or (Get-Sha256 $file.FullName) -cne $expected[$name]) {
            throw "Log source changed: $name"
        }
        [pscustomobject]@{ RelativePath = $name; SHA256 = $expected[$name] }
    }
    $manifest | Export-Csv -LiteralPath (Join-Path $outputDir 'W14-files.csv') -NoTypeInformation -Encoding UTF8
    Write-Receipt "VERIFIED W14 $ZipPath SHA256=$(Get-Sha256 $ZipPath) files=$($seen.Count)"
}

function Remove-EmptyTemp([string]$Path) {
    if ($Path -cnotin $tempTargets) { throw "Target outside the exact allowlist: $Path" }
    if (-not (Test-Path -LiteralPath $Path)) { Write-Receipt "ABSENT $Path"; return }
    $tree = @(Read-Tree $Path)
    if ($tree | Where-Object { -not $_.PSIsContainer }) {
        Write-Receipt "RETAINED populated target $Path"
        return
    }
    foreach ($node in $tree) {
        $dir = Get-ScopeItem $node.FullName
        if (-not $dir.PSIsContainer) { throw "Directory changed: $($node.FullName)" }
        [IO.Directory]::Delete($dir.FullName, $false)
        if (Test-Path -LiteralPath $dir.FullName) { throw "Directory still present: $($dir.FullName)" }
        Write-Receipt "REMOVED empty directory $($dir.FullName)"
    }
}

$tempTargets = @(
    'D:\jarvis-reorg\tmp-baseline', 'D:\jarvis-reorg\tmp-reorg'
    foreach ($name in 't1','t2','t3','t4','t10','t12','tf','tr') { "D:\jarvis-final-check\win\$name" }
    'D:\jarvis-final-check\branch\t1', 'D:\jarvis-final-check\sweep1'
    foreach ($name in 't1','t2','t3','t4','t5') { "D:\jarvis-prepush\tests\$name" }
    'D:\jarvis-prepush\agent1\pyc'
    'D:\jarvis-scratch-2026-10-18\f114-bt', 'D:\jarvis-scratch-2026-10-18\f116b-bt'
)

$null = Get-ScopeItem 'D:\'
$outputDir = 'D:\i4-cleanup-' + [Guid]::NewGuid().ToString('N')
if (Test-Path -LiteralPath $outputDir) { throw "Output already exists: $outputDir" }
$null = New-Item -ItemType Directory -Path $outputDir
$null = Get-ScopeItem $outputDir
$receipt = Join-Path $outputDir 'I4-RECEIPT.txt'
Start-Transcript -LiteralPath (Join-Path $outputDir 'TRANSCRIPT.txt') -NoClobber
try {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    Save-VerifiedLogs 'D:\JARVIS-H0-REORG-LOGS' (Join-Path $outputDir 'W14-reorg-logs.zip')

    $listing = @(Invoke-CheckedNative 'wsl.exe' @('--list','--quiet'))
    $registered = @($listing | ForEach-Object { ($_ -replace [char]0, '').Trim([char]0xFEFF).Trim() })
    foreach ($distro in 'jarvis-f107-proof','jarvis-f090-test') {
        if (@($registered | Where-Object { $_ -ceq $distro }).Count -ne 1) {
            throw "Expected exactly one registered distro named $distro"
        }
        $archive = Join-Path $outputDir "$distro.tar.gz"
        if (Test-Path -LiteralPath $archive) { throw "Export already exists: $archive" }
        Invoke-CheckedNative 'wsl.exe' @('--export',$distro,$archive,'--format','tar.gz')
        $artifact = Get-ScopeItem $archive
        if ($artifact.PSIsContainer -or $artifact.Length -le 0) { throw "Empty or invalid export: $archive" }
        $hash = Get-Sha256 $archive
        $members = @(Invoke-CheckedNative 'tar.exe' @('-tzf',$archive))
        if ($members.Count -lt 1000 -or
            -not ($members | Where-Object { $_ -cmatch '^(?:\./)?etc/os-release$' })) {
            throw "Incomplete distro export: $archive"
        }
        if ((Get-Sha256 $archive) -cne $hash) { throw "Export changed during verification: $archive" }
        Write-Receipt "VERIFIED $distro $archive SHA256=$hash entries=$($members.Count)"
    }

    foreach ($target in $tempTargets) { Remove-EmptyTemp $target }
} finally {
    Stop-Transcript
}
```

An unsuccessful or interrupted run leaves its output for diagnosis. Use a new output directory on retry. For a later D2 unregister proposal, verify the saved SHA-256 and successfully test recovery before any unregister. Recovery requires a fresh, unused distro name, a new empty non-reparse install directory, sufficient free space and a successful `wsl.exe --import <new-name> <new-install-dir> <verified-export> --version 2`. Check the import exit, its registration and the expected evidence and test files. A later unregister must match the exact approved distro, check the native exit and verify absence from a successful fresh registration listing before logging success.

| Option | Cost / effort / risk |
|---|---|
| 1. Verified exports and safe Windows temp cleanup now. Leave D2 unregister pending its prerequisites and a separate scoped execution plan. | Retained exports consume disk. Windows inventory’s ~0.55 GB is a gross candidate figure before retained exports and includes excluded paths. This block reclaims only verified empty trees. D2’s 3.58 GB is gross before its export, and no D2 space is reclaimed in this run. |
| 2. Same block, with D2 export-only and continued registration as the disposition. | Run the same steps. Keep the D2 VHDX and export. Windows cleanup still removes verified empty directories. |
| 3. Whole-folder deletes from the inventory | Would remove clones and records. Requires a narrower, exact-path proposal that protects both. |
| 4. Defer | Retain the listed paths and distros. |

**My suggestion:** Option 2 while B5 is open. If Council selects option 1, record D2’s prerequisites and the pending unregister separately. The inventory’s ~1.45 GB clear and ~7.2 GB upper estimate (inventory:102–108) includes items outside this block. The older ~15 GB group stays deferred.
**Proposed next step:** After the ruling, run the block and report the receipt and any retained targets. If automatic approval review refuses execution, report the rejection and reason to Aditya.
**Ruling format:** `I4: RULE option 1 (D2 unregister pending prerequisites)` · `I4: RULE option 2 (D2 export only)` · `I4: EDIT <rows and conditions>` · `I4: DEFER`

## 7. C2 — F-131 containment design route
**Question:** PR #3 proposes registering F-131 as an OPEN candidate (approved 11-28, awaiting merge). What, if anything, is done next on its reproduction and containment design, and should the historical provider-access route stay parked?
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
| 4. Option 2, then option 3 only if the reproduction succeeds and either trigger in option 1 fires | Staged. The design and its review wait. |

**Provider-access disposition for any option:** Park the historical provider-access route and record that explicitly. A future proposal to reopen it requires its own ruling. Option 2 uses the B3 human-review route.

**My suggestion:** Option 4: register through PR #3, and put the independent reproduction on Javed's review list as a low-priority item. Leave `W-f131-containment-design-r4b` undispatched. If it is ever needed, rewrite it for `87aaf21` and gpt-6.2-sol, and dispatch it only after independent reproduction succeeds and either `local_dispatcher` is proposed for non-dev use or `run_python` is turned on by default. Keep the historical provider-access route parked. Severity stays "proposed Medium, not ruled" until the reproduction is done. *(This doesn't take the "re-pin r4b now" path. Three design FAILs, a dev-only component and `run_python` default-off make a fourth AI design round low value right now.)*
**Proposed next step:** Claude records the ruling and adds "F-131 independent reproduction (Windows, scratch)" to the Javed review-inputs list, with the row's evidence paths and the harness hash (`candB_race.py` sha256 `29b2af3d…25be`). Nothing is dispatched.
**Ruling format:** `C2: RULE option 4` · `C2: RULE option 1 (defer until either trigger)` · `C2: RULE option 2` · `C2: RULE option 3 (rewrite r4b at 87aaf21)`. Record `provider-access: PARK` or an explicit alternative disposition.
