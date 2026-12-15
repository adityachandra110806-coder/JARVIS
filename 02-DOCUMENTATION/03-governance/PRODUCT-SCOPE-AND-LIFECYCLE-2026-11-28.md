# Product scope and lifecycle rulings — 2026-11-28

A faithful restatement (not verbatim) of Council ruling `COUNCIL-batchE-g1-g6-r1`, issued under the owner's delegation decision **G-3** of 2026-11-28 (Council rules on pending decisions; G-3 is that delegation, not section G3 below). The decision summary and related rulings are in `records/JARVIS-OPEN-DECISIONS-2026-11-27.md` under `04-AUDIT-AND-VERIFICATION/decision-prep-2026-11-28/` on branch `records/decision-prep-2026-11-28`. In the internal audit `followups` archive, the verbatim ruling is at `codex-2026-11/COUNCIL-batchE-g1-g6-r1/RESULT.md` and the October reconciliation is at `codex-free-2026-10-20/NOT-DONE-YET-RECONCILIATION-2026-10-20.md`. Aditya may overrule these rulings. Javed retains human PR review and merge. Numbered evidence references use repository-relative paths at `87aaf21`.

## G3 — Initial production scope

Council approved options 1 and 3 together. The initial production target is **operator-supervised infrastructure recovery for explicitly approved local services on one Ubuntu 24.04 LTS host**. JARVIS is the safety kernel for an infrastructure-recovery daemon intended to run as an unprivileged systemd service. Keep unresolved capability workflows in isolated demos and development with test assets. `CLAUDE.md:7,122`

Aditya is the initial operator and selects the host under B4. The deployment proposal must name the allowed services and recovery actions. Existing gates apply, including human approval for every Tier 3 action at every AutonomyDial level and operator-only dial increases. Ordinary `/route` dispatch uses `CodexCliDispatcher`. A5 remains inactive, and the F-132/F-134 ruling authorizes design only. `CLAUDE.md:64`, `01-CORE-ENGINE/core/route_entrypoint.py:317–335`

Revisit production readiness after B4 selects the host and the F-093/F-094 remedies are verified, subject to G5 and the applicable host and recovery gates. Deployment and recovery activation remain pending. Scope additions require a linked ruling. Single-host evidence leaves multi-host assumptions untested. `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:276–277`

Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed).

## G2 — Capability safety classification at `87aaf21`

Council adopted the amended October proposal. The matrix covers the 18 capability modules under `01-CORE-ENGINE/capabilities/` at `87aaf21`.

| Class | Criteria | Modules | Review controls |
| --- | --- | --- | --- |
| **S (12)** | Real action execution, H0 gate reachability, subprocess launch, OS control or state changes, or a network listener. | `local_dispatcher.py`, `demo_harness.py`, `memory_documents_integration_harness.py`, `scheduling.py`, `scheduling_demo.py`, `deployment.py`, `security_assistant.py`, `voice.py`, `cross_device_sync.py`, `cross_device_sync_server.py`, `messaging_whatsapp.py`, `reflection.py`. | B11 independent cross-review, Windows and Linux test evidence, and a written PR Decision section. |
| **A (5)** | Planning or lessons input, application persistence, ordinary caller-supplied file I/O, or outbound queries with no S effect. | `research.py`, `product_memory.py`, `smart_home.py`, `image_understanding.py`, `video_understanding.py`. | Cross-review and relevant tests. |
| **N (1)** | Pure local, in-memory transform. | `documents.py`. | Normal PR review. |

Classify by the highest-risk reachable behavior, including indirect calls. **Unclassified changes use S controls** until classification is reviewed. **Any smart-home control action moves the module to S.** Review the changed call path as well as the module label and recheck the classification when reachability or effects change. G1 and G3 govern permitted use. B9 governs A5 activation and the reserved tier questions.

- `reflection.py` moves to S because even a throwaway runtime reaches a real `MissionRunner.run()` through `LocalDispatcher`. WhatsApp is S because it launches a real browser to probe the login surface. `01-CORE-ENGINE/capabilities/reflection.py:40,73,94`, `01-CORE-ENGINE/capabilities/demo_harness.py:96–105,117–126`, `01-CORE-ENGINE/capabilities/messaging_whatsapp.py:81–112`
- Smart-home discovery sends SSDP queries. Image and video perform caller-supplied file I/O. PDF generation and validation use in-memory bytes. `01-CORE-ENGINE/capabilities/smart_home.py:43–52`, `01-CORE-ENGINE/capabilities/image_understanding.py:154`, `01-CORE-ENGINE/capabilities/video_understanding.py:97`, `01-CORE-ENGINE/capabilities/documents.py:28,95`
- Sync correction. F-092 is in **PR #1**, which remains deferred pending a real Linux Gate B PASS. The findings register records F-092. `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:275`

Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed).

## G1 — Component lifecycle

Council approved all 18 dispositions under G3 and G2. Retain the 17 existing components in the table and their tests. Hold daemon entry and implementation under G5. Capability tests are part of the test collection. `01-CORE-ENGINE/pytest.ini:2`

| # | Component | Disposition | Evidence at `87aaf21` |
| ---: | --- | --- | --- |
| 1 | `research.py` | **Production-later candidate** for bounded retrieval. Demo/dev today. | The dispatcher imports the outbound retrieval helper. `01-CORE-ENGINE/capabilities/local_dispatcher.py:105`, `01-CORE-ENGINE/capabilities/research.py:1–14` |
| 2 | `documents.py` | **Demo/dev.** Retain the dispatcher's in-memory PDF helper. | The dispatcher imports PDF generation and validation. `01-CORE-ENGINE/capabilities/local_dispatcher.py:103`, `01-CORE-ENGINE/capabilities/documents.py:28,95` |
| 3 | `image_understanding.py` | **Demo/dev.** Retain the Pillow path. Revisit for a named workflow and backend. | The module opens images with Pillow and the dispatcher imports its helper. `01-CORE-ENGINE/capabilities/image_understanding.py:3–12,154`, `01-CORE-ENGINE/capabilities/local_dispatcher.py:112` |
| 4 | `video_understanding.py` | **Demo/dev.** Retain the OpenCV path and regression coverage. Revisit for a named workflow and backend. | Video capture and the frame-limit regression. `01-CORE-ENGINE/capabilities/video_understanding.py:97`, `01-CORE-ENGINE/tests/test_review_regressions.py:328–334` |
| 5 | `scheduling.py` | **Windows demo/dev.** Any Ubuntu scheduling design needs its own scope. | Uses Windows Task Scheduler. `01-CORE-ENGINE/capabilities/scheduling.py:1–3,123–125` |
| 6 | `voice.py` | **Windows demo/dev.** Retain the speech-output prototype. | Uses the Windows speech stack and PowerShell. `01-CORE-ENGINE/capabilities/voice.py:7–11,61–63` |
| 7 | `messaging_whatsapp.py` | **Demo/dev, login-surface probe only.** Session use or messaging requires a separate ruling. | Browser launch and login-surface probe. `01-CORE-ENGINE/capabilities/messaging_whatsapp.py:81–112` |
| 8 | `smart_home.py` | **Demo/dev, discovery only.** Control requires separate scope and S review. | Read-only device discovery via SSDP. `01-CORE-ENGINE/capabilities/smart_home.py:1–13,43–52` |
| 9 | `security_assistant.py` | **Keep as a defensive repo development tool.** Exclude it from daemon workflows. | Repository analysis and interpreter tracing. `01-CORE-ENGINE/capabilities/security_assistant.py:1–14,81–83` |
| 10 | `deployment.py` | **Demo/dev.** Retain the test HTTP artifact lifecycle. | Artifact launch, health check, and teardown. `01-CORE-ENGINE/capabilities/deployment.py:1–13,60–89` |
| 11 | `cross_device_sync.py` | **Demo/dev, isolated testing.** Preserve the existing F-010 and F-092 PR ordering and gates. | HTTP listener and the two findings. `01-CORE-ENGINE/capabilities/cross_device_sync.py:117–125`, `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:121,275` |
| 12 | `cross_device_sync_server.py` | **Demo/dev, follows row 11.** The standalone launcher inherits the listener's restrictions. | The launcher calls `serve`. `01-CORE-ENGINE/capabilities/cross_device_sync_server.py:1–11` |
| 13 | `product_memory.py` | **Production-later candidate** for scoped product memory. Demo/dev today. Preserve its separate SQLite store. | The dispatcher imports `ProductMemory`, which uses its own database. `01-CORE-ENGINE/capabilities/product_memory.py:1–11,24`, `01-CORE-ENGINE/capabilities/local_dispatcher.py:104` |
| 14 | `reflection.py` | **Demo/dev.** Keep trials in throwaway runtimes. A production lessons feed requires a new ruling and the applicable B9 disposition. | Reflection builds a throwaway runtime and runs trials through the harness. `01-CORE-ENGINE/capabilities/reflection.py:36–40,73,94` |
| 15 | `local_dispatcher.py` | **Keep as the dev/test dispatcher** for gated demos and tests. Ordinary `/route` dispatch continues through `CodexCliDispatcher`. Preserve PR #7's `run_python` default-off condition. | The demo harness constructs `LocalDispatcher` and passes it to `MissionRunner`. `/route` constructs `CodexCliDispatcher`. `01-CORE-ENGINE/capabilities/demo_harness.py:96–105,122–126`, `01-CORE-ENGINE/core/route_entrypoint.py:317–335` |
| 16 | `core/executor.py` | **Keep A3 as a reviewed, test-only milestone.** Preserve its isolation contract and F-087 coverage. | The isolation test checks forbidden reachability, and F-087 records the bounded-execution regression. `01-CORE-ENGINE/tests/test_a3_isolation_boundary.py:16,109–110`, `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:270` |
| 17 | `core/evidence.py` | **Keep for reflection and kernel tests.** Reassess its lifecycle with row 14. | Reflection and the patch tests import it. `01-CORE-ENGINE/capabilities/reflection.py:36`, `01-CORE-ENGINE/tests/test_patch.py:12` |
| 18 | JARVIS daemon entry point | **Production-later, currently absent.** Apply G5's interim runbook disposition and design trigger. | The tracked tree lacks the daemon entry invoked in Stage 9. `02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md:306` |

Before promoting research or product memory, submit a named G3 workflow and review its data, authority, and gate boundaries under G2. Production wiring and activation require separate decisions. Any retirement requires its own caller and test review. Retained demo paths can have real side effects and carry maintenance costs.

Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed).

## G4 — SQLite variance, deferrals, and October reconciliation

- **SQLite variance.** Record SQLite as the current single-host persistence choice. The audit reports a variance against the Part 5.4 baseline, including its reported PostgreSQL requirement. The canonical wording remains unverified. The retrospective confirms SQLite usage and found no contemporaneous record of the original rationale, date, or approver. All three remain unknown. Reopen migration planning when measured workload, durability, or multi-host requirements show a gap. `02-DOCUMENTATION/03-governance/NOT_DONE_YET.md:496–508`, `01-CORE-ENGINE/campaigns/historical-decisions-retrospective/RETROSPECTIVE-DECISIONS.md:17–33`
- **Volume I.** Defer Identity System, Permission Model, Trust & Approval Engine, Audit & Approval Log, and Event Bus. Reopen when Aditya supplies the canonical requirements or approves an explicit replacement baseline, then scope drafting and ratification for each specification. `02-DOCUMENTATION/03-governance/NOT_DONE_YET.md:126–137`
- **Part 9.** Defer Volume I completion, Mission Engine data model, memory per type, Tool SDK trigger, and Agent SDK trigger individually. Reopen each when the canonical Part 9 text or an approved restatement is available and the item's claim has been checked at the active pin. `02-DOCUMENTATION/03-governance/NOT_DONE_YET.md:166–176`
- **Monitoring.** Defer the build-versus-reuse decision until B4 selects a host and the operator documents probing, alerting, and recovery-integration requirements. The audit distinguishes commodity probing and alerting from recovery decision logic. `02-DOCUMENTATION/03-governance/NOT_DONE_YET.md:510–527`
- **October reconciliation.** Keep `NOT-DONE-YET-RECONCILIATION-2026-10-20.md` as dated, non-independent review input pinned to `b837670`. It reported six resolved or moot, four partial, two drafted, and eight open. Refresh affected rows against the active pin before citing them for closure. Javed handles the later F8/PR #16 disposition under its existing ruling.

Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed).

## G5 — Runbook stop and daemon design commission

**Keep the Stage 9 systemd unit disabled and unstarted.** Use the existing PR #1 route for the interim runbook changes. Retain PR #1's Stage 4 dependency-path correction to `capabilities/requirements.txt` and its Stage 9 warning that `-m main` is a placeholder. The PR #1 real Linux Gate B hold and B4 host deferral still apply. At the pinned base, the runbook still names the absent app-root requirements file and daemon module. The existing `/route` entry runs one step per process. F-093 blocks preflight and F-094 blocks the reconciliation heartbeat. `02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md:179,306`, `01-CORE-ENGINE/core/route_entrypoint.py:1–6`, `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:276–277`

> **Dated correction (2026-12-15, JV-GOV-2224; record only, the ruling text above is not edited).** The sentence "The PR #1 real Linux Gate B hold and B4 host deferral still apply" is stale in its first half. (1) **2026-11-29:** PR #1 was merged to master (merge commit `b592535`), so the hold on PR #1 itself no longer applies. Scope: PR #1 only. (2) **2026-12-04:** the owner decided that the VM runs are the official Gate B for PR #1 / F-092 (recorded in `FINDINGS.md`: the F-093 row disposition note of 2026-12-04 and the 2026-12-04 register entry "official Linux Gate B PASS credited"). Scope: the Gate B requirement for PR #1 only. Neither decision is about the B4 host choice; this note does not change the **B4 host deferral**, which is a separate decision. The rest of G5 is unchanged by this note. Second-person check: pending.

**Commission design only when an F-093/F-094 remedy design is accepted or B6 reaches its integration-merge gate, whichever comes first.** Once triggered, Codex drafts the exact daemon module path and shutdown hook, service lifecycle, gates, event intake, heartbeat, and proof of clean KillSwitch shutdown with exit 78. Claude cross-reviews and sends the exact scope for separate approval and Javed review.

Daemon-entry edits and the B6 full integration merge remain held pending approval of the real entry point **and** shutdown hook. Full integration also requires reviewed evidence from the approved path, including clean shutdown and exit 78. Deployment requires B4, verified F-093/F-094 remedies, and applicable host gates. The design may reveal further changes needed to the provisional unit.

Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed).
