# Merge order for Javed (2026-12-04)

Written by Claude for Aditya to pass on. Claude merges nothing; Javed merges. Master is `aec1c87`.

**Tested result:** master + every PR below merged together (a throwaway copy, never pushed) passed with
**0 failures**: Ubuntu 24.04 on the Gate B VM, 1,988 passed; Windows, 2,044 passed. F-092 tests 5/5,
the HALT refusal test (test 1), and test 4 passed on the VM. The VM is interim evidence, not the B4 server.

| Step | PR(s) | Why this order |
|---|---|---|
| 1 | **#37**, **#38** | Master currently fails one F-122 test (strict xfail that now passes). These two make master pass on Windows (#37) and Linux (#38). |
| 2 | **#45**, then **#46**, then **#47** | Owner decision 2026-12-04: APPROVE all three. #45 fixes a test that breaks on pytest 9.2 and marks the smart-home network test `live` (F-140); #47 pins pytest 9.2.0 and must come after #45. |
| 3 | **#31**, then **#33** | Updated 2026-12-04: each now carries its own xfail-marker fix, so each passes on its own. #33 is stacked on #31; after #31 merges, set #33's base to master. |
| 4 | **#32**, **#36** | #32 is #33's companion runbook change (Stage 7 stops on any non-zero trace exit). #36 is independent. |
| 5 | **#34**, then **#39** | **Conflict:** both edit the F-134 row in `FINDINGS.md` (and one other line). Whichever merges second needs a hand merge; keep both changes. |
| 6 | **#40**–**#44** | Documentation only; any order. |

Notes:
- If a test named `test_parent_deadline_with_independent_blocked_process` fails once on a slow machine, rerun it; it is a load-timing test already on master (passed 10/10 alone on the VM).
- Evidence: `D:\jarvis-vm\evidence-2026-12-04\` on Aditya's laptop, also on branch `records/decision-prep-2026-11-28`.
