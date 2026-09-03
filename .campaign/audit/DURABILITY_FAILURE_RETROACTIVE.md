# DURABILITY_FAILURE — Retroactive Archival Repair Record

## 1. Original finding
Forensic reconstruction ("POST-DECISION-D FORENSIC RECONSTRUCTION v2",
2026-09-03) found that Council decisions CR-001-DEC-1 through
CR-006-DEC-1 existed only as (a) non-versioned OS-temp session
scratchpad files and (b) HANDOVER.md narrative quotations — never as
committed repository artifacts.

## 2. What was non-durable
The full text of every Council decision governing this campaign's
Decision D authorization path (RecoveryGuard and RecoveryAuthorizer
persistence legs). Durability failure, not content failure — the
decisions were internally consistent and traceable but could vanish
with the OS temp directory at any time and were never independently
recoverable from repository state alone.

## 3. Affected decisions
CR-001-DEC-1, CR-002-DEC-1, CR-003-DEC-1, CR-004-DEC-1, CR-005-DEC-1,
CR-006-DEC-1 — all six.

## 4. Non-durable at original decision time
Confirmed: `git ls-files | grep -iE ".campaign|decision.*log"` and
`git ls-files | grep -i charter` both returned empty prior to commit
`896e3af`. No `.campaign/decisions.log` or charter file ever existed
in this repository before that commit.

## 5. Human authorization for remediation
Authorized by the repository operator via an explicit, fully-specified
governance-repair directive ("JARVIS — GOVERNANCE DURABILITY REPAIR",
issued 2026-09-03), following an earlier explicit authorization for the
initial archival operation (also 2026-09-03).

## 6. Date of remediation
Initial archival: 2026-09-03 (commit `896e3af`).
This record: 2026-09-03 (commit hash below, filled in post-commit).

## 7. Remediation commit hash
`896e3af521202e9049ff23ebf79746f3fa3a082e` (the six Decision Records
and INDEX.md). This file's own commit hash: see the commit that
introduces this file (recorded post-commit below; no self-referential
hash was written into the committed content, since a file cannot
durably contain its own future hash).

**POST-COMMIT: this file was committed as part of commit
`<FILLED IN AFTER COMMIT — see repository git log for
".campaign: DURABILITY_FAILURE_RETROACTIVE record" for the actual
hash>`.**

## 8. Archival does not cure the original failure
This repair converts the *content* into durable repository state. It
does **not** retroactively make the original decisions durable at the
time they were issued, and does not establish that the original
Council process was independent or authentic. Every archived record's
own PROVENANCE section states:
`DURABILITY: RETROACTIVELY ARCHIVED — NOT DURABLE AT ORIGINAL DECISION TIME.`
`AUTHENTICITY/INDEPENDENCE: NOT ESTABLISHED BY THIS OPERATION.`
The correct characterization of this repair is
**"RETROACTIVE ARCHIVAL REPAIR OF HISTORICAL NON-DURABILITY,"** not a
cure, not a disproof, and not a new ratification.

## 9. Remaining authenticity/independence limitations
- INDEPENDENCE_STATUS is UNVERIFIABLE_BY_COMMISSIONER for all six
  records: the same Claude continuity that authored each evidence
  packet also requested and interpreted the Council response to it.
- CHARTER_VALIDATION is UNVERIFIABLE for all six records: the
  governing charter itself was supplied as chat text, never as a
  durable file, and no charter artifact exists at any commit.
- The Charter §2.1 schema this repair operation was asked to validate
  against cannot be fully satisfied by any of the six records: 6 of 14
  named fields (CAMPAIGN_ID, QUESTION, OPTIONS_CONSIDERED, TEMPORALITY,
  SUPERSEDES, ISSUED_BY) are absent from every original decision text
  and are not reconstructable without fabrication. Present in all six:
  DECISION_ID, DECISION, RATIONALE, AUTHORITY_BASIS, DISSENT,
  ISSUED_AT. SCOPE has no exact-name field in five of six; related
  content appears under SCOPING (CR-002 only) or is folded into
  DECISION/GAP_DISPOSITIONS text elsewhere. This gap is disclosed, not
  fixed — the six existing Decision Records were not modified by this
  repair to paper over it.

## 10. CR-002-DEC-1 dual-origin discrepancy
Two distinct, complete, differently-worded Council outputs exist for
the same DECISION_ID (JARVIS-A5-CAMPAIGN-CR-002-DEC-1), issued ~1
minute apart. Both preserved verbatim in `CR-002-DEC-1.md`. The
discrepancy was not resolved by Claude and was not resolved by this
repair. The repository operator has explicitly directed that the dual
record remain as-is; this is recorded as a standing, permanently
visible limitation, not a defect that was fixed.

## 11. TECHNICAL event record (facts only — not a RATIFIED event; no
## event-log mechanism exists in this repository to hold this
## natively, so it is recorded here as plain text instead of inventing
## one)

- purpose: retroactive durability repair, governance decision archival
- source artifacts examined: 6 scratchpad decision logs (session temp
  directory, non-versioned), HANDOVER.md §53-§76, prior commit
  `896e3af`
- recovered decision records: CR-001-DEC-1 .. CR-006-DEC-1 (already
  committed in `896e3af`, unchanged by this event)
- CR-002 discrepancy: present, unresolved, preserved (see §10)
- files created by this event: this file only
  (`.campaign/audit/DURABILITY_FAILURE_RETROACTIVE.md`)
- commit hash: see §7 above
- production-code-change status: NO
- test-change status: NO
- history-rewrite status: NO
- remaining limitations: see §9 above

## 12. Scope of this repair
This operation is authorization-scoped to this single file. It does
not authorize, and was not represented to the repository operator as
authorizing, any continuation of the A5 campaign, any Decision D
implementation work, any wiring, any new Council request, or any
resolution of the CR-002 discrepancy or the Charter §2.1 schema gap
disclosed in §9. Those remain open, disclosed limitations pending
separate, explicit human authorization.
