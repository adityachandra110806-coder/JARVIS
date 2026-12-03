# JARVIS resume, written 2026-12-03 before the laptop restart

## State at restart
- **master:** GitHub master `b42e31e` (Javed merged #13-#28 on 12-03). Local master is the same. Claude merged nothing.
- **Open PRs for Javed:**
  - #29-#34: for #33, change its base to master after #31 merges.
  - #36-#44 (today):
    - #37 first: it makes master's tests pass.
    - #38 needs a disposition.
  - Combined test copy of #36-#44: Windows 2025 passed / 0 failed; Linux 1969 / 0.
- **Codex:** on hold (CODEX-HOLD-UNTIL = 2099; credits out).
- **B6 KillSwitch:** WIP commit `e451a91` on `fix/b6-killswitch-cp0708`. Untested and broken (Windows: 30 failed, 164 errors); no PR. Delete the locked `.b6-pytest` folders in `D:\jarvis-work\b6` before the next run.
- **Restart reason:** Hyper-V is set to off (`bcdedit hypervisorlaunchtype off`) so VirtualBox can run the Ubuntu VM. WSL does not work until `bcdedit /set hypervisorlaunchtype auto` and another restart.

## First job after the restart
Follow memory `project_b4_test_vm_2026_12_01.md`, section "RESUME HERE":
1. Check that VBox.log says VT-x (not NEM).
2. Boot `jarvis-gateb2` headless and SSH to 127.0.0.1:2222 with key `D:\jarvis-vm\access\id_ed25519`.
3. Set up passwordless sudo.
4. Run the stage scripts in `D:\jarvis-vm\gateb\` in order, under nohup:
   - s1
   - take the "clean" snapshot
   - s2, s3, s4, s6
5. Run:
   - F-092 tests x5;
   - the F-017 -rs list;
   - Stage 9/9b verify;
   - UFW;
   - tests 4/5/10/15;
   - test 1, with a snapshot first.
6. Show Aditya the evidence.

## Waiting on Codex credits
- Finish and review B6.
- F-096 r2 and F-109 r2 re-reviews; F-102/F-118 review; F-103 CP-11 design.
- Council ruling on F-093 (the O2 v3 design failed G1).

## Aditya's own items (no restart needed)
- pip upgrade (F-128)
- H3 branch protection
- A9 hash copy
- "go I3" / "go I4"
- B1-a reviewer line
- Later: A5, A8, I2, I5, B4

## Records
- Decisions: `Downloads\JARVIS-OPEN-DECISIONS-2026-11-27.md` (read its end).
- Wave2 results: `followups\wave2-2026-12-03\`.
- Backup branch: `records/decision-prep-2026-11-28`.
- Memory: `project_wave2_round_2026_12_03.md`.
