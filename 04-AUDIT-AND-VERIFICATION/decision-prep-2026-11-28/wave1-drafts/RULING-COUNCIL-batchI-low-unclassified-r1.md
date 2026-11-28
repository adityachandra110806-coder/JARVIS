**Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed).**

The rulings use `FINDINGS.md` at `87aaf21`. `Decisions` refers to `JARVIS-OPEN-DECISIONS-2026-11-27.md`. PR references identify branch evidence. PR #17 adds record corrections only, and the candidate rows on PRs #3 and #12 are outside this batch. Javed performs the human reviews and is the sole merger through reviewed PRs. Aditya may overrule any ruling. This session was read-only and ran no tests.

### F-029

RULING: EDIT Accept the risk on the documented kill-switch placement. Defer the approving-principal ambiguity until the next approved `mission_runner.py` scope that includes approval identity handling.

Reasons:

- The first kill-switch check runs before the handler, and the handler explicitly re-raises `SystemHalted`. `core/mission_runner.py:880–893`
- A second check runs after approval. `core/mission_runner.py:1169–1171`
- A literal `UNKNOWN` and an absent approver can produce the same principal value. The absent-approver path denies approval. `core/mission_runner.py:1710–1719,1748–1760`

Conditions: Keep the identity issue open. At the trigger, Javed reviews an explicit representation for missing identity, including how existing audit records and approval bindings will be read.

Dissent / risks: Any downstream consumer that treats the principal string as authoritative could increase the impact of the ambiguity.

### F-037

RULING: DEFER the Low hardening fix to the next approved F-001/F-005 protected-inventory scope, or before any Runtime use of a custom audit checkpoint path, whichever comes first.

Reasons:

- ALREADY DECIDED: F-037 remains an open exception to Tranche 1 closure. `Decisions:152`
- The registry derives the checkpoint and lock names from the database path. `security/protected_state_registry.py:227–236`
- `AuditLog` supports an override. Runtime currently constructs it with the default derivation. `core/audit_log.py:138–144`, `core/bootstrap.py:69–75`

Conditions: Javed reviews the protected-file scope and verifies that the registry covers the checkpoint and its lock for both default and custom paths before any custom path is enabled.

Dissent / risks: A new caller could introduce drift before the inventory work reaches review.

### F-079

RULING: DEFER final closure until all four cases exercise the rejection assertions and pass on the selected B4 Ubuntu/glibc host. Record the historical Ubuntu result now.

Reasons:

- All four cases ran and passed under WSL2 Ubuntu 24.04.5 at `1b883e4`. Rev2 missed this supplementary evidence. `t03-f039-linux/RESULT.md:17–18,69–73`, `linux-run-f079.log:2–15`
- The earlier ruling routed those results for bounded review. The register still calls for verification on the actual Linux target. `COUNCIL_RULING_F090-v3.md:18–19`, `FINDINGS.md:262`
- Resolver rejection skips a case before it reaches the SSRF assertion. B4 remains deferred. `capabilities/tests/test_research.py:618–637`, `Decisions:138`

Conditions: At the first verification session on the selected host, Javed reviews the pinned tree, runtime and individual results. Close after four exercised passes. Keep any skipped or failed case open with its reason.

Dissent / risks: WSL2 already supplies meaningful Ubuntu/glibc evidence. The remaining check is specific to the selected host and current tree.

### F-080

RULING: EDIT Accept the Low residual risk and document the hardlink check as a best-effort rejection of an anomaly observed at the pre-check.

Reasons:

- The destination link count is checked by pathname. `capabilities/local_dispatcher.py:824–854`
- The write goes to a sibling temporary file before replacement. `capabilities/local_dispatcher.py:856–876`
- The register identifies a race in the rejection guarantee. External-file content corruption was not demonstrated. `FINDINGS.md:263`

Conditions: Javed reviews the wording with the existing rejection path intact. Reopen if the write stops using sibling-temp replacement or evidence shows a confidentiality or integrity effect.

Dissent / risks: A concurrent link change can still make an anomalous destination appear ordinary in the result.

### F-087

RULING: DEFER closure of the original Low test-reliability finding. Record the F-112 test correction and T1Q pass, and retain F-087 as a separate row.

Reasons:

- The September 24 failure remains unlinked to the later reason-captured failures. `FINDINGS.md:270,295`
- The revised test checks the sentinel and cleanup in both outcomes and verifies the final path and captured link on rejection. `tests/test_a3_bounded_execution.py:737–770`
- T1Q recorded 1,641 passes and exit 0 on the historical exact-tree run. `linux-full-hermetic-T1Q.txt:126–127`

Conditions: Revisit when original failure-boundary evidence is recovered or the test next fails under the revised contract. Javed reviews any new evidence and preserves the existing assertions.

Dissent / risks: The original cause may remain unknown indefinitely. The passing run supports the revised test contract but cannot resolve that historical attribution.

### F-092

RULING: DEFER — ALREADY DECIDED. The reviewed drain implementation stays in PR #1. Aditya deferred PR #1 until a real Linux Gate B pass. `Decisions:26,131,138`

Reasons:

- The owner approved the reviewed implementation and reserved merger for after Gate B and Javed’s review. `Decisions:26,131`
- The handler returns the unauthorized response before reading the POST body. The failure mechanism remains unconfirmed. `capabilities/cross_device_sync.py:53–59,77–92`, `FINDINGS.md:275`
- The accepted design requires a qualifying Gate B and a separate finding disposition. `COUNCIL_RULING_F092-remedy-design.md:9–13,21–23`

Conditions: Preserve the existing Gate B protocol and shared F-017 verification. Javed reviews the patch and evidence before any merger. F-092 and UNC-009 stay open pending their applicable disposition.

Dissent / risks: A Gate B pass would support the remedy under its tested conditions. The TCP mechanism and production refusal behavior remain uncertain.

### F-095

RULING: APPROVE conditional closure of the Low template finding after the correction lands. ALREADY DECIDED: the correction stays in PR #1 under its existing deferral. `Decisions:26,131,138`

Reasons:

- The pinned template points autonomy and safety to the same database. `HARDWARE_RUNBOOK.md:199–200`
- PR #1 points them to distinct files and documents the correction. PR #1 `HARDWARE_RUNBOOK.md:365–366,386–391`
- The registered scope is the template discrepancy. `FINDINGS.md:278`

Conditions: After Gate B and Javed’s review and merger of PR #1, Javed verifies the distinct settings on master before the disposition is recorded. Any existing shared database has its own migration question.

Dissent / risks: Deployed copies of the old template may continue to point to shared storage.

### F-119

RULING: APPROVE a Low fix using `fullmatch()` at the three matching sites in `core/identity.py`.

Reasons:

- Both patterns end in `$`, and the current matching sites use `.match()`. `core/identity.py:78–79,97–102,118–123`
- Validation returns the supplied string, so an accepted newline survives validation. `core/identity.py:105–115`
- The independent check confirmed malformed canonical and legacy inputs. `R-fable-a2-core-8eff01d/RESULT.md:3`

Conditions: Javed reviews canonical and legacy acceptance, trailing-newline rejection in all modes, and entity extraction. If stored IDs with trailing newlines are found, bring their handling back for a separate decision.

Dissent / risks: A previously stored malformed ID could become unreadable through the tightened validator.

### F-122

RULING: APPROVE a Low fix moving the destination pre-check inside the existing `OSError` wrapper, with the PR #10 Windows test converted from strict xfail when the fix lands.

Reasons:

- The pre-check handles `FileNotFoundError` before the outer wrapper. `capabilities/local_dispatcher.py:839–856`
- Later I/O failures become `LocalDispatchError`. `capabilities/local_dispatcher.py:883–886`
- PR #10 records the expected Windows error contract for both test paths. PR #10 `tests/test_fable_periph_capabilities_validation.py:218–227`

Conditions: Javed reviews a Windows run of both cases and checks that new-file writes and multiply-linked destination rejection still behave as before. PR #10’s approval is ALREADY DECIDED. `Decisions:131`

Dissent / risks: The POSIX variant remains unverified. Windows results support the reported defect.

### F-125

RULING: APPROVE a Low fix replacing recursive graph validation with iterative validation while preserving the existing plan-budget contract.

Reasons:

- The defaults are 25 steps and depth 15, and callers can raise both. `core/plan_safety.py:42–46`
- The traversal descends recursively before checking depth. `core/plan_safety.py:108–133`
- The recorded long-chain case raised `RecursionError`, while the cycle driver handles `PlanRejected`. `R-fable-a6-profiler-8eff01d/RESULT.md:13`, `core/continuous_cycle.py:373–375`

Conditions: Javed reviews coverage for an allowed deep chain, a chain one node over budget, a cycle and shared successors, with existing reachability checks preserved.

Dissent / risks: Traversal changes can introduce depth-counting errors where branches rejoin.

### F-126

RULING: EDIT Accept the Low fail-closed connection-cleanup risk in `core/safety.py` and `core/autonomy.py` while frozen. Approve a separate fix for the related connection-lifetime issue in `infrastructure/guards.py`.

Reasons:

- The two frozen readers close on success and return restricted states on exceptions. `core/safety.py:141–159`, `core/autonomy.py:87–98`
- The guard store uses SQLite connection contexts at four sites. The context handles transaction exit, while explicit closure is separate. `infrastructure/guards.py:85–128`, `R-fable-a4-deps-8eff01d/RESULT.md:7`
- The approved B6 reopening is bounded to named KillSwitch work. `Decisions:141,177`

Conditions: In the guard store, use `contextlib.closing` around each connection lifetime while preserving the existing transaction context and SQL. Javed reviews claim, query and release behavior. Revisit the accepted reader risk on a measured resource impact or an approved freeze exception covering those paths.

Dissent / risks: The lasting resource impact is unmeasured. The guard-store follow-up has its own verification.

### F-127

RULING: APPROVE a Low tools-only scanner fix covering stale-copy exclusions, test filename matching, file closure and the nested-definition check.

Reasons:

- Default traversal can include worktrees and scratch copies, while the substring filter omits ordinary modules. `tools/interpreter_trace.py:528–544`
- `scan_file()` leaves closure implicit, and the nested traversal can visit a definition twice. Duplicate output remains unverified. `tools/interpreter_trace.py:374–384,497–525`, `FINDINGS.md:310`
- PR #10 covers ordinary module names containing the test substring. PR #10 `tests/test_fable_periph_interpreter_trace.py:470–477`

Conditions: Javed reviews the exclusion behavior for default scans and explicitly selected roots, the now-passing filename test, and a nested-definition regression check. Correct duplicate traversal if that check confirms duplicate output.

Dissent / risks: Broad exclusions can hide legitimate source. Review the effect on both default and explicit scans.

### F-128

RULING: DEFER closure of the Low dev-environment finding until Javed checks the intended interpreter and refreshes advisory applicability against its pip version and workflows.

Reasons:

- The October record documents the upgrade from 25.0.1 to 26.2.1 in the named dev environment. `SESSION-RECORD-2026-10-19.md:116–120`
- The local package metadata I read still lists 26.2.1. `.venv/Lib/site-packages/pip-26.2.1.dist-info/METADATA:1–3`
- The register requires fresh applicability evidence before further pip action. The tracked requirements pin capability dependencies. `FINDINGS.md:311`, `capabilities/requirements.txt:11–14`

Conditions: Javed verifies which interpreter supplies pip and checks current advisories for the relevant operations, including downloads. Close the environment finding if the refresh supports closure. Bring back any applicable exposure for a scoped remedy. This ruling relies on dated advisory evidence.

Dissent / risks: A different environment or a newly applicable advisory could change the disposition.

### F-129

RULING: APPROVE a Low fix in `dominant_colors()` that checks original dimensions against the existing pixel ceiling before RGB conversion and replaces `getdata()` with `get_flattened_data()`.

Reasons:

- `dominant_colors()` converts and counts pixels without a size check. `capabilities/image_understanding.py:76–82`
- The adjacent region routine provides a ceiling, but applies it after conversion. `capabilities/image_understanding.py:82–104`
- The replacement API materializes pixel data, and the frequency counter scales with distinct colors. `R-fable-a4-deps-8eff01d/RESULT.md:5`

Conditions: Javed verifies early rejection of oversized images and unchanged color counts and ordering for ordinary inputs, using the pinned Pillow dependency.

Dissent / risks: Images near the ceiling can still consume substantial memory. The recorded measurements were unverified. `FINDINGS.md:312`

### F-130

RULING: APPROVE conditional closure of the Low documentation finding after PR #8 lands. ALREADY DECIDED: Aditya approved PR #8. `Decisions:131`

Reasons:

- The dispatcher path passes the command inline to `/tr`. `capabilities/scheduling.py:123–129`
- PR #8 attributes script-file wrapping to the demo and corrects the capability documentation. PR #8 `capabilities/scheduling.py:13–22`, `C9-SCHEDULING-1.0.md:41–45`
- The reviewed branch also adds dated corrections to the historical reports. `PR-BODY-f130.md:1–9`

Conditions: Javed verifies the reviewed docs-only diff and its historical notes, merges PR #8, and confirms the correction on master before the finding is closed.

Dissent / risks: Nested quoting remains a potential scheduling behavior issue. Any behavior change requires its own reviewed proposal.

### F-031

RULING: DEFER closure. Assign **Low** to the residual source-identification issue. Keep the probable `cc00016` link and the existing origin-trace trigger.

Reasons:

- The register identifies Campaign Order §14 as the source and says it is absent from the checkout. `FINDINGS.md:142`
- The pinned CLI catches Runtime construction failures, reports a halt and returns 1. `core/bootstrap.py:163–181`
- The historical ruling preserved the probable duplicate link pending source confirmation. `HANDOVER.md:19342`

Conditions: Revisit when the Campaign Order passage or equivalent contemporaneous evidence identifies the failing path. Javed checks whether that path matches `cc00016` before recording duplicate closure or reassessing severity.

Dissent / risks: The original report could identify a different SQLite failure surface.

### F-032

RULING: EDIT Assign **Low** and fix the runbook. Add: “This repository does not read `JARVIS_PLANNER_PROVIDER`, `JARVIS_PLANNER_ENDPOINT`, `JARVIS_PLANNER_MODEL`, or `JARVIS_OLLAMA_MODEL`. These settings belong to the separate Phase 4 build.”

Reasons:

- Stage 5 and Stage 14 present the variables, including an instruction to set two of them. `HARDWARE_RUNBOOK.md:208–222,740–747`
- The pinned Python search returned no references to those names, consistent with the register’s documented search. `FINDINGS.md:143`
- F-057 corrected the disclosure in `CLAUDE.md` and records the same provider mismatch. `FINDINGS.md:240`

Conditions: Put the note immediately before the Stage 14 variable instruction and cross-reference it at the Stage 5 template. Javed reviews the final text against any overlapping PR #1 edits. Close after the clarification lands.

Dissent / risks: An external Phase 4 integration could consume the variables. The sentence is scoped to this repository.

### F-033

RULING: EDIT Assign **Informational** to the incomplete audit record. Defer closing the placeholder until a scoped audit task has an owner, acceptance criteria and a register cross-reference.

Reasons:

- The row records a partial sweep of a general category. `FINDINGS.md:144`
- F-027 identifies the existing set of named capability paths that the remaining audit must distinguish from new findings. `FINDINGS.md:138`
- Rev2 proposes a tracked audit with defined scope and completion criteria. `DISPOSITIONS-LOW-UNCLASSIFIED-DRAFT.md:130–134`

Conditions: The Director prepares the task with a pinned tree, named entry points, expected H0 gates and a route for registering confirmed gaps. Javed reviews the task before the placeholder closes and reviews the audit results when available.

Dissent / risks: A confirmed bypass may warrant a higher severity. The Informational rating applies to the audit record.

### F-086

RULING: APPROVE a records fix at **Informational** severity. Reconcile the original 14 campaign folders against dated evidence.

Reasons:

- The row records self-reported status for 14 other folders and says the cross-check was incomplete. `FINDINGS.md:269`
- The governance map points to both continuity and review records and identifies limits on their coverage. `GOVERNANCE_MAP.md:137–145`
- Rev2 identifies a 16-directory pinned inventory and leaves reconstruction-audit coverage unresolved. `DISPOSITIONS-LOW-UNCLASSIFIED-DRAFT.md:136–141`

Conditions: The Director maps each original folder to its stated status and dated supporting record. Javed reviews the reconciliation. Close when all 14 are accounted for, with discrepancies or missing evidence resolved or explicitly tracked as open follow-ups.

Dissent / risks: Renames and later campaigns can distort the historical comparison if the current inventory is used as the denominator.

### F-097

RULING: DEFER at **Medium** until a proposal seeks full unattended A5 operation or makes a C7/C8 claim. D-P2 assurance is a precondition for either.

Reasons:

- The register calls exactly-once ownership a material assurance gap across concurrent loops. `FINDINGS.md:280`
- The claim map ties D-P2 to shared `DecisionLedger` and `CampaignStateStore` lifecycle and distinguishes the narrow Section 6 driver. `BLOCKER_CLAIM_MAP.md:18–19`
- A5 activation already has a separately ruled hold. `Decisions:185`

Conditions: At the trigger, the Director supplies concurrent-ownership and shared-lifecycle evidence. Javed reviews it before the operation or claim advances.

Dissent / risks: Current reachability of concurrent loops is unresolved. New evidence about reachable concurrent execution would justify earlier review.

### F-112

RULING: EDIT Assign **Low**. Treat `84c2716` as the completed test fix. Approve wording corrections at both executor sites and close this finding after those corrections land. Retain F-087 separately.

Reasons:

- The test change is ALREADY DECIDED and recorded as resolved. T1Q passed. `Decisions:119–120`, `linux-full-hermetic-T1Q.txt:126–127`
- Reason-captured failures match the descriptor check, and the current test verifies the exact rejection and its invariants. `linux-race-reasons.txt:1–7`, `tests/test_a3_bounded_execution.py:737–770`
- The module docstring overstates exclusive creation, and the nearby comment leaves post-open link changes unexplained. `core/executor.py:17–21,158–166`

Conditions: Correct both sites to say that exclusive creation refuses a pre-existing entry at the selected temporary name and that a link added after open can be detected by the descriptor check before writing. Javed reviews the wording and the separate disposition record. PR #4’s record correction is ALREADY DECIDED. `Decisions:131`

Dissent / risks: The descriptor check samples the link count at one point. The wording must preserve that limit.

### F-113

RULING: APPROVE closure at **Medium** for the bounded fetch-deadline defect, effective after Javed’s separate review of the disposition record.

Reasons:

- `b837670` starts the deadline at fetch entry and applies the remaining budget to DNS, with capped resolver workers. `capabilities/research.py:103–114,131–146,477–500`
- The exact-tree runs recorded 1,664 Windows and 1,659 Linux passes, both with exit 0. `windows-full-hermetic-F113-r3.txt:128–129`, `linux-full-hermetic-F113-r3.txt:126–127`
- The register requires a separately reviewed disposition and preserves historical failures and scheduling limits. `FINDINGS.md:296`, `COUNCIL-B57/RESULT.md:7–13`

Conditions: Javed verifies the evidence and reviews the finding-status PR, including the historical failed gates and unchanged timing assertion. If the review identifies a material remaining gap in this remedy, keep the finding open and return it with the evidence.

Dissent / risks: Host descheduling can still delay return beyond the configured deadline. Closure covers the deadline-accounting remedy.

### F-115

RULING: DEFER — ALREADY DECIDED by Aditya. Record **Low** for the presently evidenced candidate. The deferral ends when Aditya decides to invest in quorum/key infrastructure. `Decisions:67`, `HP-DECISIONS-2026-10-09.md:134–136`

Reasons:

- The owner kept the candidate open as a design record and deferred implementation and deployment design. `HP-DECISIONS-2026-10-09.md:136`
- The parent persists a wall deadline derived from remaining monotonic time. The launcher compares it with wall time. `core/f108_supervision.py:218–220`, `core/f108_launcher.py:129–162`
- The candidate is inferred. The historical record leaves production execution and any causal connection to T2 unproved. `FINDINGS.md:298`, `COUNCIL-B43/RULING.md:13`

Conditions: When the owner trigger is met, Javed reviews the deadline contract, including restart, reboot and fail-closed behavior, before any claim of verified F-108 deadline enforcement.

Dissent / risks: Demonstrated production exposure or prolonged admission after parent expiry would warrant reassessing the Low severity.

### F-116

RULING: DEFER at **Low** pending A2’s resolution of `ddc6b30`. Keep the finding open and preserve the two historical failed Linux gates.

Reasons:

- `8eff01d` introduced the guard test clock and recorded 1,649 Linux passes. `ddc6b30` introduced the in-process worker and release-fence clock and recorded 1,661 Linux passes. `tests/test_persistent_recovery_guard.py:44–70`, `core/f108_worker.py:106–117`, PR #17 `FINDINGS.md:299`
- A2 explicitly lists `ddc6b30` for ratification or re-review. `Decisions:14,68`
- The captured mechanisms explain specific observations. The earlier gates remain failed, and a production clock-step defect was not established. `COUNCIL-B46/RESULT.md:3–5,11`

Conditions: PR #4 and PR #17’s record work is ALREADY DECIDED. After A2 resolves, Javed reviews the disposition against the accepted evidence and identifies any necessary fresh Linux verification, subject to B4. `Decisions:131,138,211`

Dissent / risks: Test-owned clocks improve repeatability while leaving real-clock production behavior to separate evidence.

### Summary

| Item | Ruling |
|---|---|
| F-029 | EDIT · Accept kill-switch placement risk and defer the principal ambiguity |
| F-037 | DEFER · Protected-inventory scope or before use of an override |
| F-079 | DEFER · Record four historical passes and verify on the selected host |
| F-080 | EDIT · Accept residual risk and clarify the rejection guarantee |
| F-087 | DEFER · Preserve the original failure separately from F-112 |
| F-092 | ALREADY DECIDED · PR #1 deferred until real Linux Gate B passes |
| F-095 | APPROVE · Close after PR #1 lands and the correction is verified |
| F-119 | APPROVE · Fix full-string ID validation |
| F-122 | APPROVE · Fix error wrapping and enable the Windows regression test |
| F-125 | APPROVE · Fix graph validation to support raised budgets |
| F-126 | EDIT · Accept the frozen-reader risk and fix guard connection closure |
| F-127 | APPROVE · Fix scanner coverage and file closure |
| F-128 | DEFER · Refresh interpreter and advisory applicability |
| F-129 | APPROVE · Guard size before conversion and replace deprecated API |
| F-130 | APPROVE · Close after the already-approved PR #8 lands |
| F-031 | DEFER · Low · Await origin evidence |
| F-032 | EDIT · Low · Clarify the runbook and close after merge |
| F-033 | EDIT · Informational · Scope and assign the remaining audit |
| F-086 | APPROVE · Informational · Reconcile the campaign records |
| F-097 | DEFER · Medium · Gate full unattended A5 operation and C7/C8 claims |
| F-112 | EDIT · Low · Correct both executor passages and close after merge |
| F-113 | APPROVE · Medium · Close the bounded remedy after separate review |
| F-115 | ALREADY DECIDED · Owner deferral retained, Low recorded |
| F-116 | DEFER · Low · Await A2 resolution |

COUNCIL: DONE