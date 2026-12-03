## Gate B: PASS (Ubuntu 24.04 VM), recorded 2026-12-04

**Decision:** Decided by: Aditya (owner) 2026-12-04: "overturn this. I want to do it on the virtual machine." The Gate B VM runs count as the **official** Gate B (G-1(b)) for this PR. This overturns the owner's 2026-12-01 decision that the VM run was interim evidence only. Second-person check: pending (Javed).

**Gate B definition (2026-11-29):** a real Ubuntu 24.04 deployment run, the runbook stages, the HALT refusal and reboot tests, and F-092 A1-A10 on that host. All four were done on the VM `jarvis-gateb2` (VirtualBox on the owner's laptop, Ubuntu 24.04.5, VT-x, real systemd).

| Gate B item | Result |
|---|---|
| Runbook Stages 0-9b, 11, 12 | PASS (Stage 6 preflight fails as expected: HALT, F-093 advisory, executable identity) |
| HALT refusal (test 1) | PASS: ExecStartPre `JARVIS-HALT-REFUSAL` exit 3 in the same invocation; inactive/dead; no job; NRestarts=0; HALT still present |
| Reboot (test 5) | PASS: new boot; halted, OBSERVE, same audit tip, units inactive, 0 Started |
| F-092 A1-A10 | PASS: `tests/test_f092_unauth_drain.py` 40/40 in each of 5 runs, on three code states: `56ab895` (contains this PR's merge b592535), master `aec1c87`, and master + all open PRs (`57a3ece`) |
| Also run | tests 4, 10 (fixture drill), 15; F-017 skip list (no symlink tests skip on Linux) |

Full hermetic suite on master + all open PRs: 1,988 passed, 0 failed (VM); 2,044 passed, 0 failed (Windows).

**Recorded deviations:** VM on a laptop instead of a server; 2 vCPU / 4 GB (agreed spec 6 GB / 4 vCPU); VirtualBox NAT with an SSH rule from 10.0.2.2 and the laptop as the test 15 peer; code installed from a git bundle of the exact commit; test 10 run on a labelled fixture (empty audit source).

**Not covered by this decision (still need the real host, B4):** F-135 clock-policy evidence, F-006 OS enforcement on the production host, network isolation on the real network, and Stage 15 arming. These are separate gates, not part of Gate B. Tests 2, 3, 6-9 and 11-14 remain blocked by F-093/F-094 on any host.

Evidence: `records/decision-prep-2026-11-28` branch, `04-AUDIT-AND-VERIFICATION/decision-prep-2026-11-28/gateb-vm-2026-12-04/` (summary: `GATE-B-VM-SUMMARY.md`; hashes: `SHA256SUMS.txt`).

🤖 Generated with [Claude Code](https://claude.com/claude-code)
