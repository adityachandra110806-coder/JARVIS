# F-107 evidence at 87aaf21: summary (copy for the records; the bundle itself stays on D:)

Bundle: `D:\jarvis-work\f107-evidence\JAVED-F107-BUNDLE-87aaf21\` (30 files including MANIFEST.md and SHA256SUMS; SHA256SUMS sha256 `a076ede9bb01fc70920b41fbf944c6209771d7a04692f75427f88d90bcb91b97`; MANIFEST.md sha256 `459308bb5c6a18928160f45b3a955d71b4a0d02dcd4a760f63fe3fbe96a84afe`).
Census: `03-census/CALLER-CENSUS-87aaf21.md` in the bundle (also `D:\jarvis-work\f107-evidence\CALLER-CENSUS-87aaf21.md`).
Cover brief: `COVER-BRIEF.md` in the bundle. It corrects the archived brief's patch digest (`...8de74488...` should be `...8de7c74488...`) and its stale 32-file "080817" bundle reference (the real bundle is the 38-file "100810" one, preserved untouched).
Live repo: HEAD still `87aaf21`. Nothing was edited, committed or pushed; the only untracked path is the pre-existing `.claude/`.

---
# F-107 D1 r2: refreshed evidence at 87aaf21 (Council B3-a)

Run 2026-11-28 by Claude (the coding assistant). **NON-INDEPENDENT: this needs independent verification.** These are hermetic test runs only. They do not establish target-host permissions or deployment behaviour, and the target-OS permission proof is NOT RUN. The patch was applied only in throwaway scratch copies on D:. Nothing was edited, committed or pushed in the repository, and master was not touched.

## Inputs and hashes

| Item | SHA-256 |
|---|---|
| `F-107-D1-PROPOSED.patch` (D1 r2), verified before use | `f0942f4c8de7c74488c2675a20bac8aee776fce925163b088eb8316b499a5167` (matches the B3-a condition) |
| Source tarball `git -c core.autocrlf=false -C <repo> archive 87aaf21` (`src.tar`, also the Linux unpatched input) | `8ec5ad62842e546d3cb356235c6e7374168302922af302247baff6f709a69d0b` |
| Linux patched input tar (patched tree without the scratch `.git`) | `5d92bd0943df28563d20f4e823c2c8b70c809aa2e470f2e586298d1eed9e2581` |
| Unpatched `01-CORE-ENGINE/core/audit_log.py` (blob `47c1c4d`) | `ddef284776ec921e92cda21697dff0b66af95777f67dee48072369ed7b00a200` |
| Patched `core/audit_log.py` (scratch only) | `c75d9a72f25dd8a77b710a07441be9b17e559c866bde7b175eb97a89a001520f` |
| `tests/test_f107_writer_order.py` created by the patch (identical to the archived `2/test_f107_writer_order.py`) | `1f0a06f94a74d05a9f92291b7651aa2bb73f5b78ce231bda48c8a860aa9b58d5` |

## Applicability

- Scratch trees: `D:\jarvis-work\f107-evidence\unpatched` and `...\patched`, both extracted from the same `src.tar`. They are not git worktrees of the live repo. The patched tree got its own `git init` with `core.autocrlf=false` and a baseline commit.
- `git apply --check --directory=01-CORE-ENGINE` gave rc=0, and `git apply --directory=01-CORE-ENGINE` gave rc=0. `git status`: `M 01-CORE-ENGINE/core/audit_log.py`, `A 01-CORE-ENGINE/tests/test_f107_writer_order.py`, and nothing else (2 files, +353/-7). The exact applied diff is `../02-patch/APPLIED-DIFF-scratch.diff`. **The patch applied cleanly without edits.**
- **Deviation, recorded.** The first archive, plain `git archive 87aaf21` as written in the task, came out with CRLF line endings because the live repo has `core.autocrlf=true`. The extracted `audit_log.py` was 30,055 bytes with 676 CRs, while the committed blob `47c1c4d` is 29,379 bytes with LF. On that extraction `git apply --check` failed with "patch does not apply". This was a line-ending conversion artifact, not a content mismatch: the blob id equals the patch's `index 47c1c4d` line. That extraction was discarded (kept as `src-autocrlf-converted-DISCARDED.tar` on D:, not in the bundle). The archive was then re-taken with a one-shot `-c core.autocrlf=false`, which matches the historical method (`WINDOWS-CANDIDATE-RESULTS.txt`, `REPORT.md` in the old bundle) and gives the exact committed bytes. Neither the patch nor the repo config was changed.

## Results

| Platform | Tree | Passed | Failed | Skipped | Deselected | Exit |
|---|---|---|---|---|---|---|
| Windows 11 (10.0.26300), Python 3.12.10, SQLite 3.49.1 | unpatched | 1666 | 0 | 14 | 21 | 0 |
| Windows | patched | 1698 | 0 | 14 | 21 | 0 |
| Linux: WSL2 Ubuntu 24.04.4, kernel 6.18.33.2, Python 3.12.3, SQLite 3.45.1, pytest 9.1.1, uid 1000 (non-root) | unpatched | 1661 | 0 | 19 | 21 | 0 |
| Linux | patched | 1692 | **1** | 19 | 21 | 1 |

On both platforms, patched has exactly 32 more collected tests than unpatched. These are the 32 tests in `test_f107_writer_order.py`.

The D1 writer-order tests on their own in the patched tree, 3 runs per platform: Windows 32/32 passed in each run (exit 0, 0, 0), and Linux 32/32 passed in each run (exit 0, 0, 0).

Skipped tests are the same set in unpatched and patched on each platform. Windows skips are Linux-only, symlink-privilege, openssl, pdftotext and resolver cases. Linux skips are Windows-only path/device cases and pdftotext. The full lists are in the raw outputs (`-rs`).

## Baseline-failure separation

- **Failing in both unpatched and patched (environmental baseline): none** in the single full-suite runs on either platform. This differs from the historical `f71582f` Linux run, which had four failures shared with its control.
- **Failing only in patched (single full run):** one, Linux only. It is `tests/test_mission_runner.py::test_distinct_recoveries_racing_for_global_budget_dispatch_only_one` (assert 0 == 1: both racing recovery steps returned `BLOCKED`, none `DISPATCHED`).
  - This is a timing-dependent two-thread race test (threading.Barrier around `reserve_recovery`). It is flaky in both trees when repeated. The test was run alone 20 times per tree on Linux and 10 times per tree on Windows:

    | Platform | Unpatched | Patched |
    |---|---|---|
    | Linux, 20 runs | 19 pass / 1 fail | 19 pass / 1 fail |
    | Windows, 10 runs | 10 pass / 0 fail | 10 pass / 0 fail |

  - Assessment: this is a **pre-existing intermittent failure that also occurs without the patch**. It is not attributable to D1 on this evidence. Small samples cannot rule out a change in failure rate. The BLOCKED reason was not captured, because the test asserts only on status. An independent reviewer may want a larger sample, or the step `reason` captured.

## Interpreter trace (`python -m tools.interpreter_trace .`, each tree's `01-CORE-ENGINE`)

Both trees exited 0. Both reported CRITICAL 0, HIGH 10, total 15, and the outputs are identical line for line after the header. The patch introduces no new taint findings.

## Caller census

See `../03-census/CALLER-CENSUS-87aaf21.md`. In summary: 9 non-test modules reach AuditLog (2 direct constructors, `bootstrap.py` and `f108_launcher.py`; one writer module, `mission_runner.py`, with 7 writer sites; 3 verify sites; 1 production read site), plus 13 test files. It also notes that no production caller consumes `AuditWriteError.admission_hold`/`stage`/`outcome`.

## Raw files

- `windows/win-unpatched.txt`, `windows/win-patched.txt`, `windows/win-patched-writer-order-run{1,2,3}.txt`, `windows/win-race-rerun-{unpatched,patched}.txt`, `windows/run-win.ps1`
- `linux/linux-unpatched.txt`, `linux/linux-patched.txt` (which includes the 3 writer-order runs), `linux/linux-race-rerun-{unpatched,patched}.txt`, `linux/run-linux.sh`, `linux/rerun-race.sh`
- `trace/trace-unpatched.txt`, `trace/trace-patched.txt`

Commands as run:
- Windows: `python -m pytest -q -p no:cacheprovider -rs --basetemp D:\jarvis-work\pytest-tmp\f107-<label>` with TMP/TEMP set to `D:\jarvis-work\tmp-f107`. The task specified no `-rs`; it was added only to list skip reasons and does not change pass/fail.
- Linux: `~/jv_venv/bin/python -m pytest -q -p no:cacheprovider -rs` in `~/f107-<label>/01-CORE-ENGINE`, with TMPDIR inside that folder. The WSL copies `~/f107-*` were deleted afterwards (verified: none left).