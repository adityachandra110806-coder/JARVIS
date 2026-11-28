# I4 Cleanup Inventory (2026-11-28)

**Inventory only — nothing deleted; the owner decides.**

Complete (paused once, resumed the same day).

Sizes via `Get-ChildItem -Recurse -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum`. None of the D: scratch subfolders checked below is a git checkout (no `.git`), so no uncommitted git work sits in them.

## 1. D:\jarvis-reorg (0.045 GB, last write 2026-11-27)

| Path | Size | Date | What | Suggestion |
|---|---|---|---|---|
| D:\jarvis-reorg\tmp-baseline | 0.023 GB | 2026-11-26 | pytest basetemp from the pre-layout baseline run | CANDIDATE-DELETE (throwaway test temp) |
| D:\jarvis-reorg\tmp-reorg | 0.023 GB | 2026-11-26 | pytest basetemp from the post-layout run | CANDIDATE-DELETE (throwaway test temp) |
| D:\jarvis-reorg\baseline-pytest.log, reorg-pytest.log | ~0 | 2026-11-26 | pytest logs showing the layout move kept the tests green | KEEP or copy into records first (small; evidence for b409d6d) |

## 2. Remaining scratch folders

### D:\jarvis-final-check (0.204 GB, 2026-11-28)
| Path | Size | Date | What | Suggestion |
|---|---|---|---|---|
| win\ (t1..t12, tf, tr) | 0.136 GB | 2026-11-27 | Windows pytest basetemps | CANDIDATE-DELETE |
| agentC\ (old, old.tar, venv-min, scripts) | 0.038 GB | 2026-11-28 | link-check work from an agent: old tree snapshot plus a minimal venv | CANDIDATE-DELETE (after reading the scripts and outputs if anyone wants them) |
| branch\ (t1, full.log, SUMMARY.txt) | 0.023 GB | 2026-11-28 | branch test run: basetemp plus summary | CANDIDATE-DELETE the t1 temp; KEEP the logs/summary until PRs are decided |
| agentA\, agentB\ | 0.003 GB | 2026-11-26/28 | agent check scripts plus CSV/JSON outputs (path checks, ledger, linux parse) | KEEP until the PRs are decided (tiny; evidence) |
| branch-linux, linux, sweep1, sweep2, uncommitted | 0 | 2026-11-26/27 | empty or near-empty | CANDIDATE-DELETE |
| jarvis-h0-7f122ca-all.bundle | 0.0034 GB | 2026-11-26 | git bundle at 7f122ca | CANDIDATE-DELETE (7f122ca is an ancestor of the pushed master 87aaf21) or KEEP (tiny) |
| *.md / *.sh / *.ps1 / *.csv / codex.log | ~0.001 GB | 2026-11-26/27 | Codex prompt/result, CONFIDENCE-SHEET, PR bodies, run scripts | KEEP / move to records (unique records: PR bodies and the confidence sheet) |

### D:\jarvis-prepush (0.125 GB, 2026-11-28)
| Path | Size | Date | What | Suggestion |
|---|---|---|---|---|
| tests\ (t1..t5, logs, SUMMARY.txt) | 0.113 GB | 2026-11-26 | pre-push pytest basetemps plus logs | CANDIDATE-DELETE the t* temps; KEEP SUMMARY and the logs |
| agent1\, agent2\ | 0.011 GB | 2026-11-26 | pyc/path sweep scripts plus outputs | CANDIDATE-DELETE (or KEEP the reports) |
| PREPUSH-REPORT.md, CODEX-RESULT.md, codex-prompt.md, scripts | ~0.001 GB | 2026-11-26 | pre-push report and Codex review record | KEEP / move to records (unique) |

### D:\jarvis-scratch-2026-10-18 (0.001 GB)
| Path | Size | Date | What | Suggestion |
|---|---|---|---|---|
| f114-bt\, f116b-bt\ | 0.001 GB | 2026-10-18 | pytest basetemps from the F-114/F-116B runs (the 11 clones are already gone) | CANDIDATE-DELETE |

## 3. Repo-root pytest temp dirs (C:\Users\DELL\Downloads\jarvis-h0)

All are ignored by `.gitignore:32 /.*`. No `pytest-*` dirs exist at the root.

| Group | Count | Size | Dates | Accessible | Suggestion |
|---|---|---|---|---|---|
| .pytest_cache | 1 | ~0 | 2026-08-15 | yes (owner DESKTOP-QBK02B6\DELL) | CANDIDATE-DELETE (regenerates) |
| .pytest_tmp_* readable (adv_review_xproc_1-5, c4_fullenv, codex_b5_*, codex_c3_*, cr013/cr014_*, indep_verify_trust*, post_incorporation_full, precommit_final, verify_recovery_guard_xproc) | ~21 | ~0.09 GB total (largest 0.015 GB each: cr013/cr014/post_incorporation) | 2026-08-18 .. 2026-09-05 | yes, owner DELL | CANDIDATE-DELETE (old test basetemps) |
| .pytest_tmp_* UNREADABLE (a1_*_20260825 x6, approval_identity_* x8, c4_bootstrap/required, codex_b2_* x4, codex_b3_* x7, current_full(_final), m1_* x3, t1_b_fix* x3) | ~35 | shows 0 GB (cannot be read, so the size is unknown) | 2026-08-18 .. 2026-09-10 | NO (Get-Acl also says "unauthorized operation") | CANDIDATE-DELETE, but this needs an admin/ownership step; owner decides |

## 4. UsersDELL* dirs at the repo root

The owner can't be read. `Get-Acl` returns "Attempted to perform an unauthorized operation", `dir /q` shows the owner as `...` (meaning it can't be resolved), and `icacls` returns "Access is denied". Same for the unreadable `.pytest_tmp_*` dirs (checked: `.pytest_tmp_current_full`, `.pytest_tmp_current_full_final`). I did not try to take ownership.

| Name | Date | Accessible | Owner |
|---|---|---|---|
| UsersDELLAppDataLocalTempjarvis_f040_after_78935e9105fe4e51b0e2ce5a4759e6fe | 2026-09-14 | NO | unreadable (dir /q: `...`) |
| UsersDELLAppDataLocalTempjarvis_f040_baseline_511e3040d9384671950a2e520c4784bc | 2026-09-14 | NO | unreadable |
| UsersDELLDownloadsjarvis-h0.round2_barriers_c8e454898eae43ea82b4bfe66e223e24cache | 2026-09-24 | NO | unreadable |
| UsersDELLDownloadsjarvis-h0.round2_mutation_d99e80cf2fd943408fcdda759405fd95cache | 2026-09-24 | NO | unreadable |
| UsersDELLDownloadsjarvis-h0.round2_review_3a7095f4f7cc4bbf8753bf5ae8ba028dcache | 2026-09-24 | NO | unreadable |
| UsersDELLDownloadsjarvis-h0.round2_review_aaa1f681e753436ca58da022b4b3d80ccache | 2026-09-24 | NO | unreadable |

The names look like pytest basetemp/cache paths that lost their separators (`C:\Users\DELL\...` with the backslashes dropped). Their ACL is probably restricted the same way as the locked `.pytest_tmp_*` dirs, which were most likely created by a sandboxed or other-identity test run. These dirs are NOT covered by .gitignore. `git status` prints a "Permission denied" warning for each one. Suggestion: CANDIDATE-DELETE (needs admin), owner decides.

## 5. D:\ top-level folders (jarvis / scratch / javed / codex / wsl)

| Path | Size | Date | What | Suggestion |
|---|---|---|---|---|
| D:\jarvis-bundles | not sized | 2026-11-28 | git bundles | KEEP |
| D:\jarvis-work | not sized | 2026-11-28 | worktrees with F-015/F-010/F-008 diffs plus logs | KEEP |
| D:\jarvis-scratch | not sized | 2026-11-26 | preservation records, session record | KEEP |
| D:\JARVIS-H0-SAFETY-SAVES-2026-11-07 | not sized | 2026-11-07 | safety saves | KEEP |
| D:\jarvis-backup-2026-09-27 | 0.717 GB | 2026-09-27 | full copy of jarvis-h0 (0.678) plus audit (0.034) plus incremental, 09-26..28 | KEEP or "bundle first" (old snapshot; likely superseded by bundles and the USB backup, so check first) |
| D:\JARVIS-H0-REORG-LOGS | 0.125 GB | 2026-11-07 | robocopy logs from the 11-07 reorg-package dry runs (6 runs) | CANDIDATE-DELETE (logs of a script that was never executed) |
| D:\jarvis-final-check, D:\jarvis-prepush, D:\jarvis-reorg, D:\jarvis-scratch-2026-10-18 | see section 2 | | | see above |
| D:\wsl\Ubuntu-24.04 (ext4.vhdx) | 9.75 GB | vhdx 2026-11-28 | live test distro (jv_venv) | KEEP |
| D:\wsl\Ubuntu (ext4.vhdx) | 3.507 GB | vhdx 2026-11-27 | default WSL distro (Stopped, marked *default*) | KEEP unless the owner confirms it is unused (it was touched 11-27) |
| D:\wsl\jarvis-f090-test (ext4.vhdx) | 3.583 GB | vhdx 2026-11-26 | F-090 test distro (Stopped) | CANDIDATE-DELETE via `wsl --unregister` after the owner confirms the F-090 evidence is recorded (unregistering destroys the contents) |
| D:\wsl\jarvis-f107-proof (ext4.vhdx) | 1.417 GB | vhdx 2026-11-26 | F-107 proof distro (Stopped) | "bundle first" / export before unregister (proof evidence) |
| (no top-level `*javed*` or `*codex*` folders found on D:) | | | | |

## 6. WSL

`wsl -l -v` reports: Ubuntu (default, Stopped, v2); jarvis-f090-test (Stopped, v2); Ubuntu-24.04 (Running, v2); jarvis-f107-proof (Stopped, v2).

Ubuntu-24.04 home folders (`du -sh`; git state checked read-only):

| Path | Size | Date | What | Suggestion |
|---|---|---|---|---|
| ~/jv_venv | 412M | | the test venv | KEEP |
| ~/jarvis-prepush | 597M | 2026-11-26 | not a git repo: pre-push Linux test temps (t0..t3), old/new trees, audit-fixed.sh/.log | CANDIDATE-DELETE (keep audit-fixed.log if wanted) |
| ~/jarvis-final-check | 257M | 2026-11-26 | not a git repo: test temps t1..t5, old tree, `repo` = clone of the fake remote D:\jarvis-final-check\fake-github.git at 7f122ca (clean) | CANDIDATE-DELETE |
| ~/jarvis-branch | 76M | 2026-11-27 | git clone of the Windows repo, branch `wip/f092-and-runbook-hardening` @ ea8c05b, **1 uncommitted change: `01-CORE-ENGINE/tests/test_f092_unauth_drain.py`** | **KEEP / "bundle first"**: diff that file against PR #1 (F-092) before deleting; it might hold the Linux flaky-test fix |
| ~/jarvis-h0-linux-verify | 40M | 2026-09-04 | git clone @ 7caa86d (old master), **2 untracked files: `tests/_recovery_guard_worker.py`, `tests/test_recovery_guard_cross_process.py`** | **KEEP / "bundle first"**: check whether these are in master (the cross-process recovery-guard test) before deleting |
| ~/jarvis-final-check-B | 32M | 2026-11-26 | not a git repo: `repo` (fake-remote clone @ 7f122ca, clean), rules.js, a venv (yvenv) | CANDIDATE-DELETE |
| ~/jarvis-final-check2 | 14M | 2026-11-26 | git clone, master @ 87aaf21, clean, nothing unpushed | CANDIDATE-DELETE |

These folders live inside D:\wsl\Ubuntu-24.04\ext4.vhdx. Deleting them frees space inside the distro, but the .vhdx file on D: does not shrink unless it is compacted (`wsl --manage <distro> --resize` or Optimize-VHD).

## Reclaimable estimate

- Clear candidates (Windows): final-check/prepush/reorg/scratch-10-18 temps ~0.33 GB, REORG-LOGS 0.125 GB, readable repo-root pytest temps ~0.09 GB, so about 0.55 GB.
- Clear candidates (inside WSL Ubuntu-24.04): jarvis-prepush, jarvis-final-check, jarvis-final-check-B and jarvis-final-check2, about 0.9 GB. The D: drive only gets this back after the vhdx is compacted.
- Conditional: jarvis-f090-test 3.58 GB, jarvis-f107-proof 1.42 GB (export first), jarvis-backup-2026-09-27 0.72 GB, so up to ~5.7 GB more.
- Unknown size: the ~35 locked `.pytest_tmp_*` dirs and the six UsersDELL* dirs (these need admin).
- **Total: about 1.45 GB certain, up to about 7.2 GB with the owner's approval for the conditional items.**
