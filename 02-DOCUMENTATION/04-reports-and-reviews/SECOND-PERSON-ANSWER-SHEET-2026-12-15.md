# Answer sheet for the second-person reviewer: open PRs, 2026-12-15

This sheet supersedes `JAVED-ANSWER-SHEET-2026-12-09.md` and the records-branch merge guide dated for 2026-12-21 (finding JV-GOV-1751; Council ruling COUNCIL-fix1215-w5 item 2). It is a status record prepared by a Claude agent. The agent merged, edited, retargeted and closed nothing. A newer dated sheet supersedes this one.

Inventory taken 2026-12-15 from read-only GitHub queries (`gh pr list --state open` and `--state all`, fields number, title, base, head, head commit, draft, state) and from local git objects. Master is `aec1c87`. The pinned PR #94 head is `5eaf45d` (branch `b6r1/integration-final`).

## What changed since the 12-09 sheet

- The 12-09 sheet listed the PRs open on that date (#31 to #69). On 2026-12-15 GitHub shows **14 open PRs: #80 to #87 and #89 to #94, all drafts.** PRs #31 to #79 and #88 are closed and were not merged.
- **Withdrawn directions.** The 12-09 sheet's steps 32, 33 and 34 (merge #60, #65, #68) and its hold rows for #49 and #50 are withdrawn. Those five PRs are closed, and each head commit is already an ancestor of the #94 head (table below). Merging or reopening them would apply the same audit-path, state-path and HALT changes a second time to `core/bootstrap.py` and `core/safety.py`.
- The F-146 branch `fix/halt-parent-fail-closed` named in the 12-09 sheet became PR #79 (closed, not merged); its head `ccb1f40` is also an ancestor of the #94 head.

## How each disposition was decided

- **CONTAINED**: the PR's exact head commit is an ancestor of the pinned #94 head. Evidence: `git merge-base --is-ancestor <head> 5eaf45d` returned 0.
- **SUPERSEDED**: the head is not an ancestor, but tree or patch evidence shows its content was integrated through different commits. The evidence is stated in the row.
- **PENDING**: not verified either way. A failed ancestry check alone does not make a PR independent. Pending PRs are kept out of the merge order.
- **INTEGRATION HEAD**: PR #94 itself.

No PR is classified as independent.

## Inventory of open PRs (2026-12-15)

| PR | Head | Base | Draft | Disposition | Merge | Evidence |
|---|---|---|---|---|---|---|
| #80 | `7d966cb` | `master` | draft | CONTAINED | no | ancestor check of `7d966cb8e983c47591c074f32134980008ed0614` against `5eaf45d`: rc=0 |
| #81 | `7bada3f` | `master` | draft | CONTAINED | no | ancestor check of `7bada3ffb3ffaa3f4e319c92a6eba5c3361bb652` against `5eaf45d`: rc=0 |
| #82 | `1d5df91` | `master` | draft | CONTAINED | no | ancestor check of `1d5df913e872faf70f32a22545f73eca7948329c` against `5eaf45d`: rc=0 |
| #83 | `9174a46` | `master` | draft | CONTAINED | no | ancestor check of `9174a462375dfcdd9c3e79a7eb3ae2d29cee86ae` against `5eaf45d`: rc=0 |
| #84 | `c3ad34b` | `master` | draft | PENDING | no | ancestor check of `c3ad34b1e0e54cec1d6c04f44aea210d69f794cc` against `5eaf45d`: rc=1. Six commits on its first-parent line are not in #94 (five merge commits and `c3ad34b`, a 3-line change to `tests/platform/conftest.py`). Every branch tip those merges brought in (`3b2c206`, `3c9dc1f`, `2f12eeb`, `ed1e487`, `d795003`, `4df8364`) is an ancestor of `5eaf45d`. Partial tree evidence only: of the 31 files this head changes relative to `4df8364`, 26 are identical on the M1 line (`ec1c093`) and 5 differ (`jarvis_platform/sim/harness.py`, `tests/platform/deploy/test_wsl_deploy_w8_w9.py`, `deploy/.gitattributes`, `deploy/systemd/jarvis-platform.service`, `deploy/wsl/README.md`). Whether the M1 versions of those 5 files replace this head's versions on purpose is not verified. |
| #85 | `6087fc1` | `master` | draft | CONTAINED | no | ancestor check of `6087fc1c20b6cb572b059d1f7a24fb72bef3891c` against `5eaf45d`: rc=0 |
| #86 | `ed3db74` | `master` | draft | CONTAINED | no | ancestor check of `ed3db74ab702e04ad5e12c921750e22a5347abb7` against `5eaf45d`: rc=0 |
| #87 | `10de2ce` | `master` | draft | CONTAINED | no | ancestor check of `10de2ceb1ba9474fc52cfe36e569b94829e1da85` against `5eaf45d`: rc=0 |
| #89 | `777891c` | `bundle/platform` | draft | SUPERSEDED | no | ancestor check of `777891cb7767cf4badbd66e4533d9509aef22d68` against `5eaf45d`: rc=1. Tree evidence: `777891c` is a merge of `ec1c093` and `c3ad34b` whose tree (`65f5cb9`) is identical to the tree of its first parent `ec1c093`, and `ec1c093` is an ancestor of `5eaf45d` (rc=0). The head adds no content beyond `ec1c093`. |
| #90 | `4e2e808` | `integrate/m1-night-shift` | draft | CONTAINED | no | ancestor check of `4e2e808f9d6ba2c6093728449f3dc6527b984115` against `5eaf45d`: rc=0 |
| #91 | `62e6fc1` | `m1/pin-sandbox-base` | draft | CONTAINED | no | ancestor check of `62e6fc125f2ed66b0eb798db67f7269e1e5de04d` against `5eaf45d`: rc=0 |
| #92 | `45430f1` | `m1/nproc-linux-fix` | draft | CONTAINED | no | ancestor check of `45430f13474814c97504a6170912debe1ccf3ef3` against `5eaf45d`: rc=0 |
| #93 | `5d5a40d` | `m1/host-pins` | draft | CONTAINED | no | ancestor check of `5d5a40d0cefe5078ae9a0a7fc9a64cac645be575` against `5eaf45d`: rc=0 |
| #94 | `5eaf45d` | `m1/review-fixes` | draft | INTEGRATION HEAD | not yet | head `5eaf45d2eebbb5f97237163a0b70b97225135923` is the pin itself. Audit verdict on this head is REQUEST CHANGES; the fix1215 fix waves are in progress on branches stacked on it. |

## Closed PRs named by the 12-09 sheet (withdrawn directions)

| PR | Head | Base | Draft | Disposition | Merge | Evidence |
|---|---|---|---|---|---|---|
| #60 | `2130c76` | `master` | closed | CONTAINED | no | closed unmerged 2026-12-09; ancestor check of `2130c766c2a01c73bacb7c1c18f1c1f73371aa36` against `5eaf45d`: rc=0 (also an ancestor of the #81 head) |
| #65 | `4623515` | `fix/f109-blank-audit-path` | closed | CONTAINED | no | closed unmerged 2026-12-09; ancestor check of `4623515d6be2f374dc7d1ec27739321361196ba8` against `5eaf45d`: rc=0 (also an ancestor of the #81 head) |
| #68 | `1f18c10` | `fix/f109-audit-db-absolute-path` | closed | CONTAINED | no | closed unmerged 2026-12-09; ancestor check of `1f18c10950ea902397043328cb602f90b283cf4b` against `5eaf45d`: rc=0 (also an ancestor of the #81 head) |
| #49 | `80c9f5c` | `master` | closed | CONTAINED | no | closed unmerged 2026-12-09; ancestor check of `80c9f5cffd5081e3c153b892594c08546220d861` against `5eaf45d`: rc=0 (also an ancestor of the #83 head) |
| #50 | `b4a6a1e` | `fix/b6-killswitch-cp0708` | closed | CONTAINED | no | closed unmerged 2026-12-09; ancestor check of `b4a6a1ef472b8c41dc9e1f697b6b523b333c4ce9` against `5eaf45d`: rc=0 (also an ancestor of the #83 head) |
| #79 | `ccb1f40` | `master` | closed | CONTAINED | no | closed unmerged 2026-12-09; ancestor check of `ccb1f4044f6a2415169094a952adb9ff76fcf8f8` against `5eaf45d`: rc=0 |

The other closed, unmerged PRs (#31 to #34, #36 to #48, #52 to #54, #56 to #59, #61 to #64, #66, #67, #69 to #78): each head commit is an ancestor of `5eaf45d` (same check, rc=0 for all 40). Two closed PRs are not contained and are not to be merged: #55 (`6bf2b4b`, rc=1; the 12-09 sheet already said to close it without merging) and #88 (`234bd7f`, rc=1; a scratch CI proof marked "do not merge").

## Stack order (information, not a merge direction)

The open PRs form one stack on GitHub, bottom first:

`master` <- #84 <- #89 <- #90 <- #91 <- #92 <- #93 <- #94

#80, #81, #82, #83, #85, #86 and #87 are separate bundles based on `master`; their heads are all inside #94.

## Merge order

No PR is directed to merge by this sheet.

- The CONTAINED and SUPERSEDED PRs are not merged separately: their content is in #94.
- #84 is PENDING and stays out of any merge order until its five differing files are checked.
- #94 is a draft with an audit verdict of REQUEST CHANGES. It is not ready to merge. How its content reaches `master` (for example by retargeting #94, or by merging the stack bottom-up) is a decision for the owner and the second-person reviewer; it is not decided here.

## Steps for the second-person reviewer

1. Do not merge or reopen #60, #65, #68, #49 or #50.
2. Review #94 at its current head, not at `5eaf45d`, once the fix waves land; check that the head has moved only by the recorded fix commits.
3. Closing the CONTAINED and SUPERSEDED drafts (#80 to #83, #85 to #87, #89 to #93) after #94 lands is the second-person reviewer's step. Nothing was closed for this sheet.
4. F-107 D1 verdict: before reading the sealed cover brief, read `COVER-BRIEF-ERRATUM-2026-12-15.md`. It sits next to `COVER-BRIEF.md` in `04-AUDIT-AND-VERIFICATION/decision-prep-2026-11-28/JAVED-F107-BUNDLE-aec1c87/` on the records branch (`records/decision-prep-2026-11-28`). The erratum corrects the packet's two statements about independent verification (finding JV-GOV-2121).
5. The register notes dated 2026-12-15 in `FINDINGS.md` (finding JV-GOV-1750) say which open rows have a fix in the #94 stack. They change no status.

## Limits of this sheet

- The inventory is a snapshot. Re-run the two queries and the ancestor checks if any head has moved.
- The file lists and conflict notes of the 12-09 sheet were not regenerated; they describe closed PRs and are history.
- CONTAINED means the commits are in #94. It does not mean reviewed, tested or approved.

Prepared by: a Claude agent (fix1215 wave W5). Ruled by: the Council under the owner's delegation (COUNCIL-fix1215-w5, family Codex/GPT). Second-person check: pending (the second-person reviewer).
