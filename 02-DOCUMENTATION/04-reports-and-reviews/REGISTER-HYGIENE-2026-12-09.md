# Register hygiene list, 2026-12-09

Read-only list of inconsistencies between `FINDINGS.md` on master (`aec1c87`) and PR state. Nothing is fixed here. Checked by comparing row statuses with merged PR titles (#1-#30) and open PR titles.

## A. Merged fixes whose rows still read OPEN on master

Most are covered by #39 (register update after #13-#28); confirm each after #39 merges.

| Row | Merged PR | Master row status |
|---|---|---|
| F-008 | #7 (run_python and schedule_task off unless opted in) | OPEN |
| F-010 | #11 (5 s socket timeout) | PARTIALLY ADDRESSED |
| F-015 | #6 (CAS exhaustion logged) | OPEN |
| F-016 | #18 (single-transaction schema), #13 (repro test) | OPEN |
| F-019 | #26 (freeze authority collections) | OPEN |
| F-025 | #27 (validate rendered lessons) | OPEN |
| F-027 | #28 (disclosure docstrings) | OPEN |
| F-028 | #30 (simulated scheduling demo) | OPEN |
| F-092 | #1 (body drain fix, runbook) | OPEN (#48 credits Gate B) |
| F-114 | #5 (late_spawn clock) | OPEN |
| F-119 | #21 (fullmatch IDs) | OPEN candidate |
| F-122 | #22 (dispatcher errors; test enabled) | OPEN candidate; also #37/#38 open |
| F-124 | #29 (case-exact claim scan) | OPEN candidate |
| F-125 | #23 (graph depth) | OPEN candidate |
| F-129 | #24 (image size before RGB) | OPEN candidate |
| F-130 | #8 (scheduling /tr claim) | OPEN |
| F-134 | #12 (owner ruling Medium) | OPEN candidate; text conflict with #39 |

## B. Open PRs that will change a row (status should follow the merge)

- F-110 (#33, #32), F-127 (#31): rows stay OPEN until merged; then dispositions needed.
- F-126 (#36) and F-141 (#64, #69): the F-126 row and the F-141 row (registered by #62, not on master) need a link to the fix PRs.
- F-109 (#60, #65), F-144/F-145 (#68), F-146 (fix branch): rows exist only in #62 or REGISTER-ADDITIONS-2026-12-09; none on master.
- F-138..F-140 exist only in #45; F-141..F-143 only in #62. Any count of "open findings" based on master undercounts.
- F-098/F-099/F-103 and F-146: #49 rewrites `KillSwitch`; its row text must say it is unverified and not merged (B6 run failed 66/74).

## C. Structural inconsistencies on master

- Duplicate rows: F-100, F-112, F-113, F-114, F-115, F-116 appear twice (addressed by #53/#58 dedupe, still present on master).
- Order: F-132 precedes F-131; F-038 sits after F-039/F-040 (F-131/F-132 order fixed by #53).
- Severity labels: F-112, F-113, F-115, F-116 "Pending (Council)"; F-097 "Pending review"; F-131/F-133/F-134/F-135/F-137 "Proposed ... not ruled"; F-136 "Not rated". F-134 was ruled Medium by owner (#12) but its row still reads Proposed.
- F-126 row says `core/safety.py` and `core/autonomy.py` are frozen (DEC-13); F-144..F-146 touch `safety.py` and `bootstrap.py`, which needs the Decision sections in their PRs.
- F-122 is Low, "no remedy authorized", yet #22, #37 and #38 changed it; its status text should name the dispositions.
- #55 is still open though superseded by #59; any row citing #55 should cite #59.
- NOT_DONE_YET B-6 (World Model) had no deferral; REGISTER-ADDITIONS-2026-12-09 records the owner's deferral, to be applied via #61.
- CLAUDE.md "open item" counts and the F-count in the register predate #45, #58 and #62.
