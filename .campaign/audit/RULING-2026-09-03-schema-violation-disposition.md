# Human Operator Ruling — Schema-Violation Disposition

> DRAFT — not yet committed. Displayed for review per the same
> draft-then-explicit-authorization discipline used for
> `DURABILITY_FAILURE_RETROACTIVE.md`.

## 1. What this is

This is a **human operator ruling**, not a Council decision and not a
new Decision Record. It does not use the `CR-00N-DEC-1` naming
convention or claim Council authorship, because it has neither. It
records a disposition made directly by the repository's root human
authority, in that capacity, distinct from the Council (Codex)
process that issues `CR-*-DEC-1` records.

## 2. Background

A governance state-reconstruction pass ("JARVIS A5 — GOVERNED CAMPAIGN
CONTINUATION", 2026-09-03) checked the six archived Decision Records
(`CR-001-DEC-1` through `CR-006-DEC-1`, committed in `896e3af`) against
a 14-field schema (`DECISION_ID, CAMPAIGN_ID, QUESTION, SCOPE,
EVIDENCE_REFERENCES, OPTIONS_CONSIDERED, DECISION, RATIONALE,
AUTHORITY_BASIS, DISSENT, TEMPORALITY, SUPERSEDES, ISSUED_BY,
ISSUED_AT`) that the continuation prompt itself specified.

Result: all six records are missing the same 8 fields
(`CAMPAIGN_ID, QUESTION, SCOPE*, EVIDENCE_REFERENCES,
OPTIONS_CONSIDERED, TEMPORALITY, SUPERSEDES, ISSUED_BY`) — present in
all six: `DECISION_ID, DECISION, RATIONALE, AUTHORITY_BASIS, DISSENT,
ISSUED_AT`. (*`SCOPE` has no exact-name field except `SCOPING` in
CR-002 only.) This was reported as `SCHEMA_VIOLATION` on all six
records, uniformly — not a per-record defect, since the schema itself
post-dates every original decision and the charter section it's
attributed to (`§2.1`) is not durably present in this repository at
any commit (see every record's own `CHARTER_VALIDATION` field).

The reconstruction flagged this as the one open question controlling
whether the six records could still serve as valid authorization
evidence for the implementation work already built on them
(RecoveryGuard leg, RecoveryAuthorizer leg, reconciliation scheduler,
`core/route_entrypoint.py` wiring — see the reconstruction's
Implementation Ledger, §D) and asked the human operator to rule on it.

## 3. The ruling

Issued verbatim by the repository operator, 2026-09-03, in direct
response to that question:

> "rule accepted as a disclosed limitation, not blocking"

## 4. What this ruling does

- Establishes that the schema violation identified in §2 above is an
  **accepted, permanently disclosed limitation** on all six Decision
  Records, not a defect requiring remediation.
- Confirms that the six records, notwithstanding this limitation, may
  continue to be relied upon as governance evidence for the
  implementation work already traced to them in the reconstruction's
  Implementation Ledger (RecoveryGuard leg, RecoveryAuthorizer leg,
  scheduler, route_entrypoint.py wiring).

## 5. What this ruling does NOT do

- Does not retroactively add the missing fields to any of the six
  records, or claim they are now present. The records remain
  unmodified; the limitation remains visible, not concealed.
- Does not establish Council independence, authenticity, or charter
  durability — those remain `UNVERIFIABLE`, unchanged, per every
  existing record's `PROVENANCE`/`CHARTER_VALIDATION` sections.
- Does not resolve the CR-002-DEC-1 dual-origin discrepancy, which
  remains separately preserved and unresolved.
- Does not authorize any new implementation, wiring, deployment, or
  governance action. In particular it does **not** authorize: wiring
  the RecoveryAuthorizer/BlastRadius leg into `route_entrypoint.py` or
  any live path; production deployment (systemd/cron/timer) of the
  reconciliation scheduler; ratification of the event-class taxonomy;
  or starting M8. Each of those remains `NO_CURRENT_AUTHORIZATION`
  because no decision of any kind — schema-compliant or not —
  addresses them, a condition this ruling does not touch.
- Does not constitute a new Council decision, and must not be cited as
  one.

## 6. Provenance

- **RULING_SOURCE**: this conversation, human operator message,
  2026-09-03 (session-local at ruling time; this file is the durable
  record of it — the same class of gap this file exists to avoid
  repeating).
- **RULING_AUTHORITY**: human operator, acting as root authority, not
  as Council and not as Clerk.
- **RULING_SCOPE**: limited exactly to the disposition in §4/§5 above.
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces
  this file (pending; not yet committed as of this draft).
