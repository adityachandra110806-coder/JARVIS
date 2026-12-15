# Governance Map

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Status:** Documentation-only index. Created 2026-08-23 during the
JARVIS PRE-CAMPAIGN GOVERNANCE REPAIR phase. Records what this repository
actually establishes as authoritative vs. secondary vs. historical — it does
not decide anything, and creating it required no policy decision (every
classification below restates findings already produced by the preceding
TRUTH-FIRST GOVERNANCE PHASE v2 read-only audit, except later entries and
notes that record a Human Principal designation or an amendment, each marked
where it appears; recording such an item here does not grant authority).

This index does not supersede any individual contract document. If this
file and a contract document ever disagree, treat that as a new
inconsistency to report, not resolve by preferring one over the other.

---

## Current decision state (do not treat as changed by reading this file)

- **F-C2-3** (`capabilities/local_dispatcher.py`'s `run_python` action,
  Tier classification): **RESOLVED, 2026-08-24, direct operator decision
  authority.** Current implementation: `risk_tier: 3` at all three call
  sites (`capabilities/demo_harness.py`). Not self-inferred this time — a
  same-day 2026-08-23 attempt to resolve it as Tier 3 by implementer
  inference was reverted the same day (preserved in `C2-CODEEXEC-1.0.md`
  §5, "HISTORICAL / REVERTED"); this is a distinct, later resolution made
  directly by the operator via an explicit in-session choice, recorded in
  `capabilities/local_dispatcher.py`'s `DECISION_RECORD` and
  `C2-CODEEXEC-1.0.md` §5 "RESOLVED AGAIN."
- **F-C9-6** (`schedule_task`/`unschedule_task`/`check_task_exists` in
  `capabilities/local_dispatcher.py`, Tier classification): **RESOLVED,
  2026-08-24, direct operator decision authority.** Current implementation:
  `schedule_task` -> `risk_tier: 3`; `unschedule_task`/`check_task_exists`
  -> `risk_tier: 1`. Recorded in `capabilities/local_dispatcher.py`'s
  `DECISION_RECORD` and `C9-SCHEDULING-1.0.md` §4.

## AUTHORITATIVE

Documents whose authority over engineering behavior and conventions in
this repository, or over a stated register scope, is explicitly
established (checked into the repo, identified as governing either in the
system-level project instructions or by an explicit designation of the
Human Principal recorded below):

- **`CLAUDE.md`** — establishes, verbatim: *"Tier 3 actions (deploy,
  delete, critical) never run unattended regardless of level."* This is
  the only in-repo text that directly and unambiguously governs Tier-3
  consequences. It does **not** provide an operational definition of
  "critical," and does not itself resolve F-C2-3 or F-C9-6.

- **`FINDINGS.md`** — designated by the Human Principal as the register
  of record for **findings only** (identifier, severity, status, owner).
  Scope note: this designation does not extend to certification state,
  tier classification, or deployment authority; it neither establishes
  nor changes any authority over them, and this map does not itself
  designate a governing document for certification state or deployment
  authority. It does not describe how a finding's status is changed.

No other document in this repository carries an explicit, unambiguous
"this governs Tier classification" designation.

## CONTRACT / ACCEPTANCE MATERIAL

Capability-specific documents defining implementation/evidence
requirements and current findings for each Gate-1 capability:

`C2-CODEEXEC-1.0.md`, `C3-PROJECTEXEC-1.0.md`, `C4-MESSAGING-1.0.md`,
`C5-FS-1.0.md`, `C6-RESEARCH-1.0.md`, `C9-SCHEDULING-1.0.md`,
`C11A-IMAGE-1.0.md`, `C12A-VIDEO-1.0.md`.

These documents score real code against a 16-dimension model and record
findings; they propose classifications but do not self-certify (each
says so explicitly). Treat their finding text as current only where not
labeled historical/reverted.

## ENGINEERING ANALYSIS

Prior reports, findings, audits, or agent/reviewer analysis. These
documents interpret, react to, or opine about governing material — they
are not themselves governing material, per the anti-decision-laundering
rule established in the preceding governance-phase audit:

- `NOT_DONE_YET.md` — an audit report; contains **zero** occurrences of
  the word "frozen." Finding C-3 discusses a Tier question for a
  *different* action (autonomous service recovery), not `run_python` or
  scheduling, and explicitly states *"The canonical document does not
  adjudicate this case"* for that action.
- `VERIFICATION.md` — a verdict/review of a separate remediation plan;
  self-identifies withdrawn findings within its own text. Defect 8
  discusses the *same kind* of Tier-reclassification concern, again for a
  different action (service-recovery Tier 2 vs. 3), not `run_python` or
  scheduling.
- `COUNCIL_REVIEW_2026-08-22.md`, `FABLE_REVIEW_SESSION_2026-08-22.md`,
  `FABLE_ADVERSARIAL_REPORT_2026-08-21.md`, `CLAUDE_ARCHITECTURAL_
  JUDGMENT_2026-08-21.md` — independent reviews/critiques of implementation
  sessions. Valuable as evidence of what was found and reproduced; not
  governing authority over Tier classification.
- `CERTIFICATION_EVALUATION_2026-08-22.md`, `CERTIFICATION_LEDGER_2026-08-22.md`,
  `CAMPAIGN_STATE_2026-08-22.md`, `CAMPAIGN_CLOSURE_2026-08-22.md`,
  `CAMPAIGN_REPORT_SESSION_2026-08-22.md`, `SESSION_HANDOFF_2026-08-22.md`,
  `TRUTH_FIRST_CAMPAIGN_REPORT_2026-08-23.md` — campaign state/evaluation
  reports. Record what was done and found; do not themselves grant Tier-
  classification authority.

## HISTORICAL RECORD

Past decisions, attempts, reversions, and superseded material. Preserved,
not deleted, and explicitly labeled where a future reader could otherwise
mistake them for current state:

- `C2-CODEEXEC-1.0.md` §5's F-C2-3 entry — the original "RESOLVED"
  finding text is preserved verbatim, immediately followed by a REVERTED
  correction; the heading is labeled "HISTORICAL / REVERTED — NOT CURRENT
  DECISION" as of this repair phase.
- `HANDOVER.md`'s own "frozen" milestone list (M1, M1b, T1, B1–B4, C5,
  C/N1, C3, C1) — governs a **different, unrelated** set of H0 code-fix
  milestones (idempotency, scope guard, mission-runner correctness). Not
  applicable to F-C2-3/F-C9-6.
- `MASTER_PROMPT.md` sections 1.1 and 5 - the clause giving Claude "authorization
  to reopen frozen milestones" was AMENDED in MASTER_PROMPT.md; the prior
  clause is SUPERSEDED as a statement of current practice. Current practice:
  a frozen module or milestone is reopened only by an explicit, bounded
  human decision of the owner (owner decision A3, 2026-11-27), recorded with
  "Decided by / date / second-person check". Only an APPROVE of the exact
  scope permits reopening; REJECT or DEFER stops, and EDIT returns the
  request for a revised scope (MASTER_PROMPT.md section 5, step 3).
  Council/Codex rulings are advisory input only.
  Claude prepares the request and does not authorize its own reopening.
  (Until 2026-11-27 the text said "Council ruling"; superseded by A3.)
  The prior text is preserved in git history.

## OTHER ROOT RECORDS AND THEIR STATED PURPOSES (N4 proposal, 2026-10-13)

These root-level records are listed for navigation. The descriptions below
are bounded to what the committed documents say about themselves. Listing
them grants no authority or new decision.

- `HARDWARE_RUNBOOK.md` -- the Stage 1 hardware validation runbook. Its
  committed banner says deployment is blocked by F-093/F-094, the procedure
  is unaccepted, and it confers no deployment or activation authority.
- `A5_CONTRACT.md` -- the Bounded Continuous Autonomy contract, authored
  against the frozen A4 checkpoint.
- `REMEDIATION_STATE.md` -- a Remediation Campaign continuity/resume artifact.
  Its notice marks the 2026-09-16 checkpoint historical and points to
  `HANDOVER.md` SS242 onward for the live continuity record.
- `ORCHESTRATION_BOUNDARY.md` -- the orchestration boundary decision record.
  Its later correction says `MissionRunner` has a real production caller.
- `HANDOVER.md` -- the session-by-session handover log.
- `REVIEW_INDEX.md` -- the independent-review ledger per Campaign Order
  section 20. Its coverage note says its tables are incomplete after
  2026-09-11.
- [PRODUCT-SCOPE-AND-LIFECYCLE-2026-11-28.md](PRODUCT-SCOPE-AND-LIFECYCLE-2026-11-28.md) records the Council rulings on product scope, capability classification, component lifecycle, deferrals, and daemon design.

---

## UNKNOWN / MISSING SOURCE

Referenced canonical material that cannot currently be inspected in this
repository:

- **"Canonical Part 5.6"** and the numbered "Safety Principles" it is
  quoted alongside (referenced in `core/autonomy.py`, `core/
  recovery_authorization.py`, `NOT_DONE_YET.md`, `VERIFICATION.md`) — **no
  file containing the complete canonical document was located in this
  repository.** Only fragmentary quotes exist, scattered across the
  secondary documents listed above. This repository does not establish
  that `CLAUDE.md` is a complete substitute for that missing source, and
  this index does not declare it to be one.

## Explicit statements (restated per the repair directive's requirement)

- F-C2-3 = RESOLVED (2026-08-24, direct operator decision authority):
  `run_python` is `risk_tier: 3`.
- F-C9-6 = RESOLVED (2026-08-24, direct operator decision authority):
  `schedule_task` is `risk_tier: 3`; `unschedule_task`/`check_task_exists`
  are `risk_tier: 1`.
- Neither classification was silently resolved — both were made by the
  operator directly, in session, via an explicit choice, not inferred by
  this session from prose or by analogy.
- The canonical Part 5.6 source could not be verified from the repository;
  this remains true as of this writing.
- `CLAUDE.md` contains the verified Tier-3 consequence and named
  categories ("deploy, delete, critical"), but does not provide a
  deterministic operational definition of "critical" sufficient to
  classify F-C2-3.
- No repository governing text deterministically classifies scheduling
  (`schedule_task`/`unschedule_task`); a repository-wide search for
  "schedul" across `CLAUDE.md`, `NOT_DONE_YET.md`, `VERIFICATION.md`,
  `core/recovery_authorization.py`, and `core/autonomy.py` returns zero
  matches.
