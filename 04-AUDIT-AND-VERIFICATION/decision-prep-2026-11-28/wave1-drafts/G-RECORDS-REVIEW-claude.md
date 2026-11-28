# Independent review: G1/G2/G3/G4/G5 records (R-g-records-r1)

Reviewer: Claude (independent, read-only; replaces the Codex reviewer, credits out). Worker draft: Codex W-g-records-r1.
Target: `D:\jarvis-work\g-records`, branch `docs/g1-g2-g4-product-scope-records`, commit `d1511e9`, base `87aaf21`.
Diff: `02-DOCUMENTATION/03-governance/PRODUCT-SCOPE-AND-LIFECYCLE-2026-11-28.md` (new, 80 lines) and `02-DOCUMENTATION/03-governance/GOVERNANCE_MAP.md` (+1 line). `git diff --check` is clean.
Source of truth: `followups/codex-2026-11/COUNCIL-batchE-g1-g6-r1/RESULT.md`, sections G3, G2, G1, G4, G5.

## What I checked

- **Fidelity, section by section.** I compared every ruling, condition, reason and dissent line in RESULT.md against the record.
  - G3: scope, the operator, B4, the named services and actions, Tier 3 and operator-only dial increases, demos on test assets, the revisit trigger, linked-ruling additions, and both dissent risks. All present.
  - G2: the class criteria, the review controls, the highest-risk and indirect-call rule, S controls for unclassified changes, the smart-home control-to-S rule, the recheck, G1/G3/B9 governance, the reflection move to S, and the sync note correction to PR #1. All present.
  - G1: 18 rows, the G5 hold, the promotion precondition, and the retirement review. All present.
  - G4: the SQLite variance attributed to the audit with "canonical wording unverified" (this satisfies the dissent's attribution requirement), rationale, date and approver unknown, the reopen trigger, the Volume I five, the Part 9 five, the monitoring trigger, and the October reconciliation (b837670; 6/4/2/8; refresh before closure; Javed handles PR #16). All present.
  - G5: unit disabled and unstarted, the PR #1 route, the Stage 4 and Stage 9 retentions, the Gate B and B4 holds, the either-first design trigger, the design contents including the exit-78 proof, Claude's cross-review followed by separate approval and Javed review, the entry point **and** shutdown hook hold on daemon-entry edits and the B6 merge, the evidence requirement, the deployment requirements, and the dissent about the provisional unit. All present.
  - No added scope found. I found no condition that was dropped in substance (minor omissions are listed as NITs).
- **G2 matrix.** S has 12 entries (local_dispatcher, demo_harness, memory_documents_integration_harness, scheduling, scheduling_demo, deployment, security_assistant, voice, cross_device_sync, cross_device_sync_server, messaging_whatsapp, reflection). A has 5 (research, product_memory, smart_home, image_understanding, video_understanding). N has 1 (documents). Criteria and controls match RESULT.md:33-35 exactly.
- **G1 table.** All 18 rows are present in RESULT.md order. Each disposition matches RESULT.md:46-63.
- **G4 triggers and G5 interim disposition.** Both match (see above). I checked the October reconciliation counts against the source file, `followups/codex-free-2026-10-20/NOT-DONE-YET-RECONCILIATION-2026-10-20.md:1-13`: 6 RESOLVED/moot, 4 PARTLY, 2 DRAFTED, 8 OPEN, pinned to b837670, NON-INDEPENDENT. They match.
- **Citations at 87aaf21.** I checked every cited line with `git show 87aaf21:<path>`, and every one supports the claim made:
  - `CLAUDE.md:7,64,122`
  - `core/route_entrypoint.py:1-6`: one step per process
  - `core/route_entrypoint.py:317-335`: `build_dispatcher` constructs `CodexCliDispatcher`
  - `FINDINGS.md:121` (F-010), `:270` (F-087), `:275` (F-092), `:276-277` (F-093/F-094)
  - `pytest.ini:2`: `testpaths = tests capabilities/tests`
  - `HARDWARE_RUNBOOK.md:179`: the app-root requirements.txt, which is absent from the tree (only `capabilities/requirements.txt` exists)
  - `HARDWARE_RUNBOOK.md:306`: `-m main`; there is no main.py or `__main__.py` in the tree
  - `reflection.py:36,40,73,94`
  - `demo_harness.py:96-105` (LocalDispatcher) and `:117-126` / `:122-126` (MissionRunner(...).run)
  - `messaging_whatsapp.py:81-112`: browser launch and goto
  - `smart_home.py:1-13,43-52`: SSDP sendto
  - `image_understanding.py:3-12,154`: Image.open
  - `video_understanding.py:97`: VideoCapture
  - `documents.py:28,95`: generate_pdf returns bytes, validate_pdf takes bytes
  - `local_dispatcher.py:103,104,105,112`: documents, ProductMemory, research, image imports
  - `research.py:1-14`
  - `scheduling.py:1-3,123-125`: schtasks
  - `voice.py:7-11,61-63`: powershell.exe
  - `security_assistant.py:1-14,81-83`
  - `deployment.py:1-13,60-89`
  - `cross_device_sync.py:117-125`: ThreadingHTTPServer
  - `cross_device_sync_server.py:1-11`
  - `product_memory.py:1-11,24`
  - `tests/test_review_regressions.py:328-334`: the frame-limit test
  - `tests/test_a3_isolation_boundary.py:16,109-110`
  - `tests/test_patch.py:12`
  - `NOT_DONE_YET.md:126-137,166-176,496-508,510-527`
  - `RETROSPECTIVE-DECISIONS.md:17-33`
- **Repo-relative paths.** Where RESULT.md cited out-of-repo files (JARVIS-OPEN-DECISIONS, CAPABILITIES-SAFETY-CLASSIFICATION-PROPOSAL, 02-COMPONENT-LIFECYCLE-MAP), the record substitutes in-repo sources that do support the claim. This is consistent with its header ("repository-relative paths at 87aaf21").
- **Attribution.** All five sections end with "Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed)." The header records Aditya's overrule right and Javed's review and merge. The commit message carries the ruling attribution and the Co-Authored-By trailer.
- **GOVERNANCE_MAP.** Exactly one added line, appended to the "OTHER ROOT RECORDS AND THEIR STATED PURPOSES" navigation list (GOVERNANCE_MAP.md:146 at d1511e9). That placement is sensible.

## CONFIRMED

None.

## SUSPECTED

1. `PRODUCT-SCOPE-AND-LIFECYCLE-2026-11-28.md:3` (whole file): RESULT.md:3 says "Claude records them verbatim". The record is a faithful restatement, reorganised and lightly reworded, not a verbatim copy. The header does not say it is a restatement and does not name the source RESULT.md. I found no substantive drift. The owner may want one sentence saying "restated from the Council result; the Council text governs", or a pointer to the source.
2. `PRODUCT-SCOPE-AND-LIFECYCLE-2026-11-28.md:3`: "Council ruling under G-3." could be misread as section G3 (product scope). The commit message suggests it means the goal's G-3 delegation. Suggest wording such as "delegated by Aditya under goal pre-authorization G-3".
3. Out-of-repo references with no locator. Like RESULT.md, the record leans on identifiers that a repo-only reader cannot resolve:
   - B4, B6, B9, B11, PR #7, PR #16, F8 and F-134 at lines 11, 13, 26, 63 and 71. F-134 is not in `FINDINGS.md` at 87aaf21; only F-132 is.
   - `NOT-DONE-YET-RECONCILIATION-2026-10-20.md` at line 71. It is not in the tracked tree; it lives at `followups/codex-free-2026-10-20/`.

   These references are faithful to the ruling, but they are not traceable from the repo.

## NIT

1. `PRODUCT-SCOPE...:31`: the F-092 sentence ("in PR #1, deferred pending a real Linux Gate B PASS") cites only `FINDINGS.md:275`. That line records F-092 but not the PR #1 deferral. The record partly signals this ("The findings register records F-092").
2. `PRODUCT-SCOPE...:47` (row 7): the evidence cite drops `messaging_whatsapp.py:1-13`, which RESULT.md:52 includes. What remains is still correct.
3. `PRODUCT-SCOPE...:35-58` (G1): RESULT.md:71's permission, "A documentation-only lifecycle PR may add the table and applicable component labels for Javed's review", is not restated. This PR exercises it, so nothing is lost in practice.
4. `PRODUCT-SCOPE...:26` (G2): the dissent is condensed. "A module-level class can overstate the risk of a pure helper or miss late-bound behavior" survives only as the instruction to review the changed call path.
5. `PRODUCT-SCOPE...:74` (G5): the dissent "the base runbook retains its unwarned placeholder until PR #1 lands" is rendered as "At the pinned base, the runbook still names the absent ... daemon module". The "until PR #1 lands" point is implicit only.
6. `PRODUCT-SCOPE...:3`: RESULT.md:3's "Direct pushes to master are prohibited" is not restated. This is process, not ruling scope.
7. `PRODUCT-SCOPE...:9`: "Keep demos on test assets and isolated environments" is merged into "Keep unresolved capability workflows in isolated demos and development with test assets". The meaning is preserved.
8. `GOVERNANCE_MAP.md:146` (d1511e9): the new entry uses a markdown link plus prose. Sibling entries use a backticked name with `--`. The section is titled "root-level records", but the target lives in `03-governance/`. This is a cosmetic inconsistency.

VERDICT: PASS
