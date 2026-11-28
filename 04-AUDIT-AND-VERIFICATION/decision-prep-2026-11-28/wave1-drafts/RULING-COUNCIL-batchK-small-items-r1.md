Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed). Aditya may overrule any ruling. This session made no changes. Javed reviews and merges through pull requests. Direct pushes to `master` are prohibited.

### A2

RULING: EDIT the proposed ratification, with a separate disposition for each commit and the overnight audit.

| Commit or record | Disposition |
|---|---|
| `0927faa` | Ratify with a record correction. F-116 candidate A landed as `8eff01d` and candidate B had already landed as `ddc6b30`, the parent of `0927faa`. Record B55-1 as gate acceptance and referral for separate owner approval. Keep F-116 open at Low and preserve both failed historical Linux gates. |
| `572f4aa` | Ratify with a correction in the A2 decision record. It added F-117 through F-129 and amended eight rows: F-011, F-014, F-040, F-070, F-098, F-103, F-105 and F-110. Treat the October Council references as historical. Preserve the existing evidence qualifications and the later finding-specific rulings. |
| `b1e3b9d` | Ratify as-is. Retain the Low F-130 finding and its labelled inference about task behavior. The separate decision to close F-130 takes effect after PR #8 lands. |
| `b7eebc8` | Ratify with a record correction. Retain F-132 at provisional High and cite the raw active-lease and expired-lease results. Record that the observed dispatch used a fake dispatcher and synthetic admission. Production reachability and duplicate live effects remain unverified. The C1 Model 5 ruling governs the design work. |
| `ddc6b30` | Ratify with a record correction. Record the blocked Codex rerun, the historical exact-tree Gate 6 evidence and Claude’s fresh focused runs at `87aaf21`. Omit the unsupported `A-3` label for those fresh runs. Retain the clock seam and record its test scope. |
| October 21 overnight audit, J1–J6 and F-132 r5–r7 | Retain as candidate evidence with qualifications. Preserve the raw results, J6 qualifications and all three FAIL verdicts. Treat the October authorization as unverified and give effect to the subsequent individual candidate rulings. |

Reasons:

- The five commits are ancestors of `87aaf21`. The `0927faa` parent and the three amended rows support a record correction. B55-1 expressly refers candidate A for separate approval. `R-a2-ratification-prep-r1/RESULT.md:7–11,16`, `COUNCIL-B55/RESULT.md:3–9`, PR #17 `FINDINGS.md:299`.
- The `572f4aa` diff confirms 13 additions and eight amendments. The F-130 record distinguishes the source-confirmed mismatch from the inferred firing behavior. `R-a2-ratification-prep-r1/RESULT.md:8–9,17–19`, `FINDINGS.md:300–313`.
- The F-132 raw output records the stale caller reaching fake dispatch in both lease cases. C1 already authorizes one Model 5 design and independent review within its stated bounds. `R-f132-slow-caller-check-r1-0927faa/raw-output.txt:2–3`, `COUNCIL-B61/RESULT.md:13–17`, `Decisions:188,224`.
- The ordinary F-116B launcher still uses wall time and retains its release checks. Claude’s fresh runs recorded Windows 36 passed and 1 skipped three times, Linux 37 passed three times, and three focused Windows seam tests passed. `R-a2-ratification-prep-r1/RESULT.md:23–25`, `R-f116b-gate-evidence-r3-b837670/RESULT.md:5–9`, `CLAUDE-ADDENDUM-F108-FRESH-RUN-2026-11-28.md:5–10`, `linux-f108-87aaf21.log:1–10`.
- J5 preserves the failed reviews but compresses limitations in several candidate summaries. Later rulings separately govern F-134 and CAND-06. `J5-RECONCILIATION-2026-10-21.md:29–53,91–102`, `R-a2-ratification-prep-r1/RESULT.md:27–32`, `Decisions:135,154`.

Conditions: Claude appends this ruling and links it from the affected records. Use the already approved PR #17 for its existing correction note. Any additional register wording goes through a record-only PR for Javed. C1 and B2 may cite r5–r7 as failed designs and sources of review blockers. B2 still needs the Model 5 design and exact file scope. B13 still needs the Evidence-to-Certification specification. F-116 still needs a separate finding disposition.

Dissent / risks: The historical gates and fresh focused tests establish bounded test behavior. Host clock behavior and F-132 production reachability remain open. Ratification is effective under the current delegation and leaves the October approval history as recorded.

### F6

RULING: EDIT option 1. Retire `CLAUDE.md` v4, C4 v2 and R123 v4 from the active backlog and preserve their artifacts. Revive D1D2 plus executor docs v6 together in one PR, with a narrow exception to the A3 freeze for comments and docstrings in `01-CORE-ENGINE/core/executor.py`. Use the same PR to satisfy the separately approved F-112 wording corrections at both executor sites.

Reasons:

- The two old `CLAUDE.md` patches fail the dry run at `87aaf21`. PR #4 already supplies the approved preflight and SS101 corrections. `F6-DOCS-CHAIN-ASSESSMENT:9–10,17`, `DECISION-SESSION-SMALL-ITEMS.md:69–79`, `Decisions:131`.
- D1D2 and the hash-matched v6 patch pass the combined apply check. Their historical reviews confirm the bounded crash, durability and link-count wording. `R-exec-d1d2-6b2eec8/RESULT.md:1–6`, `R-executor-docs-correction-v6/RESULT.md:1–5`.
- R123 v4 fails as a standalone patch and its historical review identifies three changed runtime string literals. `F6-DOCS-CHAIN-ASSESSMENT:13`, `R-exec-r123-v4-6b2eec8/RESULT.md:3–5`.
- The A3 executor is a frozen, reviewed test-only milestone. The later F-112 ruling specifically approves correcting the module docstring and nearby comment. `HANDOVER.md:3770–3790`, `Decisions:204,225`, `RULING-COUNCIL-batchI-low-unclassified-r1.md:285–295`.

Conditions: The worker starts from a fresh branch, verifies the diff is confined to the approved wording, and checks that executable syntax, runtime strings and test behavior are preserved. Both F-112 passages must say that exclusive creation refuses a pre-existing entry at the chosen temporary name and that the descriptor check can detect a post-open link before writing. Run the executor tests on Windows and Linux and obtain a fresh independent review of the PR head. Javed reviews and merges. Record F-112 closure after the corrections land and keep F-087 separate. DEC-48 v3c remains dropped under its prior decision.

Dissent / risks: The eight historical A8 points were never individually reconciled against today’s `CLAUDE.md`. This ruling settles the old patches. A later A8 accuracy pass would need current evidence.

### H2

RULING: APPROVE option 1. Keep the repository private long-term. Reconsider only for a concrete publication need. Any future release requires separate approval for a reviewed snapshot in a separate repository. Preserve the private Git history and its commit references.

Reasons:

- The Git guide records the private visibility and identifies the owner email and local paths in history. The local Git check found one distinct author email. `JARVIS-GIT-GUIDE.md:4–6,65–67`, `DECISION-SESSION-SMALL-ITEMS.md:93–101`.
- Local filename checks found no tracked `.key`, `.pem` or `.env` at `87aaf21` and no additions of `.env` or `settings.local.json` on local refs. The pack still identifies a broader disclosure review as a prerequisite for release. `DECISION-SESSION-SMALL-ITEMS.md:96–101`, `JARVIS-DECISION-PACKS-2026-11-27.md:395–410`.
- A separate snapshot preserves private audit links. Publication can leave durable public copies, and rewriting history can break those links. `JARVIS-DECISION-PACKS-2026-11-27.md:401–408`, `DECISION-SESSION-SMALL-ITEMS.md:103–111`.

Conditions: Claude records the policy. Aditya verifies actual visibility and collaborator access with Javed under H5. A future release proposal must name the revision and document review of the exact export for secrets, personal data and private records.

Dissent / risks: Live GitHub visibility and access remain unverified. The targeted local checks have limited coverage.

### H4

RULING: DEFER under option 1. Add no attribute now. Reopen if Javed’s H5 clone reproduces an unexpected, line-ending-only modification of `02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md`.

Reasons:

- The current index is LF, the worktree is CRLF, `core.autocrlf=true`, both attributes are unspecified, and the file has clean status. `DECISION-SESSION-SMALL-ITEMS.md:118–126`.
- The committed blob and PR #9 tip contain no CR line endings. The guide’s mixed-ending warning is stale for the checked committed blob. `DECISION-SESSION-SMALL-ITEMS.md:124–126`, `JARVIS-GIT-GUIDE.md:66`.
- A path-specific LF rule changes the Windows worktree representation. A `-text` rule can produce a full-file diff against an existing CRLF checkout. `JARVIS-DECISION-PACKS-2026-11-27.md:418–430`.

Conditions: At H5, Javed records status for the path. If it appears unexpectedly modified, he supplies the pinned commit, `git ls-files --eol`, `git check-attr text eol`, `core.autocrlf` and the path’s `git diff --stat`. Preserve any local edits. If the symptom is confirmed as conversion-only, test a path-specific `eol=lf` rule in scratch Windows and Linux clones and compare staged blob bytes and worktree behavior before proposing a PR.

Dissent / risks: Javed’s Git configuration or editor could differ from this checkout. His clone is the outstanding check.

### I2

RULING: EDIT option 1. **The letter is still needed.** Update the redraft for the original package sender and have **Aditya** send it after confirming the recipient. Javed is the designated reviewer under the B3 amendment. The package follow-up addresses copies of private material.

Reasons:

- I verified the local ZIP’s size and SHA-256, and found `settings.local.json` in the embedded working-folder archive. The package also contains Claude memory and fixture keys. `JARVIS-H0-LETTER-TO-REVIEWER-REDRAFT-2026-11-28.md:20–23`, `R-xcheck-small-items-r1/RESULT.md:9`.
- `D:\javed` is absent. The local cleanup leaves the package sender’s copies unaccounted for. `Decisions:26`, `DECISION-SESSION-SMALL-ITEMS.md:139–149`.
- The pre-push report gives the actual counts at `2da722a`. The current letter still has placeholders and an unresolved optional paragraph. `PREPUSH-REPORT.md:1,12–14`, `JARVIS-H0-LETTER-TO-REVIEWER-REDRAFT-2026-11-28.md:14,22–29`.
- Aditya assigned Javed the review work, with his acceptance pending. That assignment does not establish who sent the November package. `Decisions:160,169–172`.

Conditions: Claude prepares the corrected draft. Replace line 14 with “At layout candidate `2da722a`, the hermetic suite recorded 1,666 passed, 14 skipped and 0 failed on Windows in each of three runs, and 1,661 passed, 19 skipped and 0 failed on Linux.” Remove the bracketed November 26 example. Ask the package sender to identify where copies are stored, restrict access, delete stray or unneeded copies, and confirm completion. Preserve request 2’s verified size, hash and confirmation request. Retain the optional PR paragraph only if Aditya confirms the recipient is Javed, and describe his role as pending acceptance if it remains pending. Aditya signs and sends from his account. Claude records the send date and tracks the reply. Preserve the reference ZIP and send the letter without attaching it.

Dissent / risks: Recipient identity and the existence of additional copies remain unverified. Closure depends on the recipient’s response.

### I4

RULING: EDIT option 2. Approve verified exports and conditional removal of empty directory trees at the **20 exact Windows paths** below. Keep both proof distros registered. This ruling authorizes zero WSL unregisters. Destructive execution waits for Aditya’s next message after he sees this ruling.

```text
D:\jarvis-reorg\tmp-baseline
D:\jarvis-reorg\tmp-reorg
D:\jarvis-final-check\win\t1
D:\jarvis-final-check\win\t2
D:\jarvis-final-check\win\t3
D:\jarvis-final-check\win\t4
D:\jarvis-final-check\win\t10
D:\jarvis-final-check\win\t12
D:\jarvis-final-check\win\tf
D:\jarvis-final-check\win\tr
D:\jarvis-final-check\branch\t1
D:\jarvis-final-check\sweep1
D:\jarvis-prepush\tests\t1
D:\jarvis-prepush\tests\t2
D:\jarvis-prepush\tests\t3
D:\jarvis-prepush\tests\t4
D:\jarvis-prepush\tests\t5
D:\jarvis-prepush\agent1\pyc
D:\jarvis-scratch-2026-10-18\f114-bt
D:\jarvis-scratch-2026-10-18\f116b-bt
```

Reasons:

- The Windows inventory distinguishes test temp paths from nearby bundles, reports and preserved work. The preserved runbook differs from the checked PR #1 revisions. `I4-CLEANUP-INVENTORY.md:9–40`, `DECISION-SESSION-SMALL-ITEMS.md:167–185`.
- The original review found unsafe path matching and verification gaps. Rev2 adds literal-path checks, reparse and Git checks, source-to-ZIP hashing, native exit checks and nonrecursive directory removal. `R-xcheck-small-items-r1/RESULT.md:18–23`, `DECISION-SESSION-SMALL-ITEMS.md:201–228,236–310,331–355`.
- Both proof distros carry open B5 evidence. The Ubuntu-24.04 scratch directories include clones, local work and test evidence. `Decisions:37,138`, `I4-CLEANUP-INVENTORY.md:78–98`.
- This session could read `sweep1` as empty. `agent1\pyc` had a subdirectory, traversal of the other 18 candidates was access-denied, and WSL enumeration was access-denied. The inventory is insufficient to clear those paths for execution. `I4-CLEANUP-INVENTORY.md:19–40,84–88`, `DECISION-SESSION-SMALL-ITEMS.md:167–173`.

Conditions:

1. **Before any deletion**, Claude must pause scratch writers and verify current distro registration, idle state, export support and available space from an authorized local shell. Use a fresh `D:\i4-cleanup-<unique-id>` outside all repos, bundles, records and deletion targets. Keep the receipt there.
2. **Complete and verify all three exports first.** Read `D:\JARVIS-H0-REORG-LOGS` in place. Create a fresh ZIP and verify the complete source-relative file set, including hidden files, and every member’s SHA-256 against a stable source inventory. Record the manifest and ZIP hash. Export `jarvis-f107-proof` and `jarvis-f090-test` to fresh archives. Require successful export and full archive-read exit codes, nonempty archives, a stable SHA-256, a complete listing with `etc/os-release`, and the expected proof or test evidence identified for each distro. Record hashes and verification results before any delete. An export or verification failure blocks every deletion.
3. **Edit the rev2 execution sequence to preflight every exact Windows target before deleting any.** Resolve each literal path, its ancestors and descendants. Exclude any target that is absent, unreadable, populated with files or named data streams, in or containing a repo, bundle or record, or crossing a reparse point or mount. Record the reason for each skipped path. Use no elevation or ownership or ACL changes. For passing trees, recheck immediately before removal and remove directories bottom-up with nonrecursive calls. Verify each absence before logging success. Stop on unexpected change or removal failure and keep the partial receipt.
4. Preserve W2/W4/W6/W8/W11, W7’s tree, tar and venv, W14 source logs, W15/W16, all repo-root paths including R1/R2, all WSL home paths L1–L5, all existing repos, bundles and records, and all four registered distros. The older ~15 GB group stays deferred pending exact paths and a contents inventory. Any later WSL unregister requires a separate exact-distro ruling, Aditya’s next-message authorization for that ruling, verified protected contents and mount boundaries, confirmed evidence custody, and a successful recovery test from the verified export before unregister.

Dissent / risks: Access and contents can change before execution. Empty-directory cleanup may recover negligible space, and the retained exports consume space. The receipt must report actual outcomes per path.

### C2

RULING: DEFER under option 1, with a defensive source-review trigger. Keep F-131 as an OPEN, code-read-only candidate through the already approved PR #3. Severity stays proposed Medium. Park provider access and leave r4b undispatched. Reopen before any proposed non-dev use of `local_dispatcher` or any proposal to make `run_python` default-on.

Reasons:

- The source checks containment and returns a pathname later used by file operations. That supports recording the defensive concern. `local_dispatcher.py:403–425,716–738,969–999`.
- PR #3 distinguishes the source observation from non-independent Windows scratch results. Independent reproduction is absent, and Linux and MissionRunner end-to-end reachability remain unverified. PR #3 `FINDINGS.md:315`, `COUNCIL-B59/RESULT.md:21–27`.
- The historical provider attempts yielded no independent result, three containment-design reviews failed, and B12 retained r4b only if design work is chosen. `SESSION-SUMMARY-2026-10-19.md:113`, `COUNCIL-B62/RESULT.md:17`, `R-f131-containment-design-r1-572f4aa/RESULT.md:1`, `R-f131-containment-design-r2-b7eebc8/RESULT.md:1`, `R-f131-containment-design-r3-b7eebc8/RESULT.md:1`, `Decisions:148`.
- G1 restricts the dispatcher to dev/test, G2 applies safety-relevant controls, and PR #7’s approved disposition is default-off for `run_python`. `Decisions:131,203–204`.

Conditions: Claude records the hold and the two triggers. Javed reviews PR #3 through the existing approval route. If either trigger fires, require a current-tree defensive review of containment and a separately ruled mitigation proposal before expanding exposure. Keep the historical provider-access route parked.

Dissent / risks: Dev/test use retains the source-level concern wherever a workspace is writable by competing processes. The present evidence leaves severity and broader reachability unresolved.

| Item | Ruling |
|---|---|
| A2 | EDIT: Ratify per commit with stated corrections and retain the overnight audit as candidate evidence |
| F6 | EDIT: One D1D2 + v6 documentation PR, including the approved F-112 wording |
| H2 | APPROVE: Private long-term, with separate reviewed snapshot approval if a publication need arises |
| H4 | DEFER: Reopen on a confirmed line-ending-only modification in Javed’s clone |
| I2 | EDIT: Letter still needed, with Aditya sending after recipient confirmation |
| I4 | EDIT: Verified exports first, conditional empty-directory cleanup after Aditya’s next message, zero WSL unregisters |
| C2 | DEFER: OPEN candidate through PR #3, provider route parked, reopen before exposure expands |

COUNCIL: DONE