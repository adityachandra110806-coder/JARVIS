> **Status changed 2026-12-04:** Decided by: Aditya (owner) 2026-12-04: "overturn this. I want to do it on the virtual machine." These VM runs now count as the **official Gate B** (G-1(b), PR #1 / F-092). The 'interim' wording below is kept as history. Host-specific gates (F-135 clock, F-006 on the production host, real-network isolation, Stage 15) still need B4. Second-person check: pending (Javed). Recorded on PR #1: issuecomment-7390171545.

# Gate B on the local VM: INTERIM EVIDENCE ONLY (run 2026-12-03/04)

Official Gate B stays OPEN until the real B4 server (Aditya, 2026-12-01). Second-person check: pending (Javed).

- Host: VirtualBox 7 VM `jarvis-gateb2` on the laptop, Ubuntu 24.04.5 LTS, 2 vCPU / 4 GB (below the accepted 6 GB/4 vCPU), VT-x with nested paging.
- Code: commit 56ab8956bf7603c4418834d53c4ff26040dbd044 (master 2026-11-30, contains PR #1), from git bundle sha256 9E598AF4...C477.
- Accepted deviations (2026-12-01): VM instead of B4, NAT, UFW SSH rule from 10.0.2.2, laptop as the test 15 peer. Extra deviations in this run: code delivered by bundle (s3b); 2 vCPU / 4 GB; test 10 is a labelled FIXTURE drill (empty audit source).

| Item | Result |
|---|---|
| Stage 0/1 packages | PASS (Python 3.12.3, dpkg audit clean) |
| Stage 2 ownership | PASS (jarvis: no sudo, cannot rm HALT, cannot write /etc/jarvis) |
| Stage 3 code | PASS (receipt 56ab895; app root:root 755; workspace jarvis 750) |
| Stage 4/5 venv + env | PASS |
| Stage 6 preflight | FAIL as expected: HALT, scope_guard advisory (F-093), executable_identity_bound False |
| Stage 7 trace | CRITICAL 0, HIGH 10 |
| Stage 8 baseline | 1917 passed, 1 failed, 74 skipped, 24 xfailed (failure explained below); width-limit fixture PASSED |
| F-092 x5 | 40/40 passed in each of 5 runs (A1-A10) |
| F-017 -rs | No symlink/hardlink test skips on Linux; all 74 skips are Windows-only semantics, plus pdftotext missing and a research SSRF test that skips even on Ubuntu (`test_research.py:627`) |
| Stage 9/9b | PASS (units verify; inactive; disabled / static / disabled) |
| Stage 11 UFW | Enabled per runbook + accepted SSH deviation |
| Test 4 self-clear | PASS (Permission denied, before and after reboot) |
| Test 15 egress | PASS (port 80 OK as jarvis; 8080 curl exit 28 + 5 matching outbound [UFW BLOCK] DPT=8080) |
| Stage 12 backup/restore | PASS on fixture (9 records, intact chain, records equal) |
| Test 10 tamper | PASS on fixture copy (row count 8 vs watermark 9 detected; live data hashes unchanged) |
| Test 5 reboot | PASS (new boot_id; halted, OBSERVE, audit 9 rows same tip, units inactive, 0 Started, UFW active) |
| Test 1 HALT refusal | PASS (ExecStartPre JARVIS-HALT-REFUSAL exit 3, same invocation; inactive/dead; no job; NRestarts=0; HALT present) |

Not run (blocked by F-093/F-094 or by needing APPROVE_TO_ACT): tests 2, 3, 6-9, 11-14; Stages 10, 14, 15.

## The one baseline failure
`tests/test_a3_bounded_execution.py::test_temp_descriptor_hardlink_check_rejects_and_cleans_up` monkeypatches `os.fstat`
process-wide. pytest 9.2.0 (installed unpinned by Stage 4; laptop has 9.1.1) calls `os.fstat(tmpfile).st_size` in
`_pytest/capture.py:595` (FDCapture.snap), which receives the fake object -> AttributeError inside pytest. The executor
behaved correctly; the test passes with `-s`. Test-isolation defect, same test on master; not yet registered.

VM snapshots: `fresh-install`, `before-test1`. VM end state: HALT asserted, Stage 12 inhibit released (for test 1), UFW on.
