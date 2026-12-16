# Volume I spec: Audit and approval log schema

Status: **Fixed from day one** (canonical document: "the approval log schema ... must be Fixed from day one, because it's the audit trail that makes every future action reviewable"; the UI above it is Disposable). Draft for owner review; Second-person check: pending (second-person reviewer). Based on `01-CORE-ENGINE/core/audit_log.py`.

## Stable interface

SQLite, two tables.

`audit_log`: `seq` INTEGER PK AUTOINCREMENT; `correlation_id` TEXT NOT NULL; `phase` TEXT NOT NULL; `actor` TEXT NOT NULL; `tool` TEXT; `payload_json` TEXT NOT NULL; `decision` TEXT; `reason` TEXT; `risk_tier` INTEGER; `recorded_at` REAL NOT NULL; `prev_hash` TEXT NOT NULL; `row_hash` TEXT NOT NULL. Index on `correlation_id`.

`chain_head` (single row, `id = 1`): `rows`, `tip`. The watermark that makes deleting every row detectable.

Phases (`Phase`): `intent`, `authorization`, `approval`, `outcome`.
Statuses derived by `reconstruct(correlation_id)` (`ActionStatus`): `not_attempted`, `unknown` (intent without outcome; possible crash mid-action), `succeeded`, `failed`, `denied`.

API: `record_intent`, `record_authorization`, `record_approval`, `record_outcome`, `reconstruct`, `reconstruct_step`, `verify_chain`, `close`. A separate checkpoint mechanism (`_append_checkpoint`, `_read_checkpoints`) witnesses the tip externally.

What counts as confirmation: an `approval`-phase row whose `decision` is an explicit approve, carrying the approver `actor` and the `apr_` ID in `payload_json`. Absence of an approval row is not approval.

**Known violation (added 2026-12-15, JV-SEC-102 record side; see also JV-GOV-1800):** at `5eaf45d` `core/audit_log.py` `record_approval` writes `payload_json` as `{}`, so an approval row does not carry the `apr_` ID and nothing in the audit trail ties consent to one single-use approval. The fix for this is ruled separately under JV-GOV-1800; this entry only records that the sentence above is not yet true. Status qualifier (JV-GOV-1802): this spec's "Fixed" status is qualified, pending reconciliation.

## Invariants

1. **Hash chain.** `row_hash = SHA-256(prev_hash + canonical fields)`; the first row's `prev_hash` is `GENESIS` (64 zeros). `verify_chain()` recomputes every row and compares the watermark and checkpoints.
2. **Append-only.** No update or delete API. Tamper-evident, not tamper-proof at the OS level.
3. **Intent before action.** The intent row is written first; an action with no intent row must not run. An intent with no outcome reads `unknown`, never `succeeded`.
4. **One `correlation_id` per action** (`cor_` ID, see IDENTITY.md); several rows may share it, and `reconstruct_step` handles repeats.
5. Writes are serialized (`BEGIN IMMEDIATE`, retry on lock); a failed write fails the action (fail closed).
6. Schema changes are additive only (new nullable columns, new tables); existing columns and canonical field set never change meaning. Any change to the hashed field set breaks old chains and needs an owner Decision plus a migration plan.
7. The audit DB path must be absolute and non-blank (F-109; PRs #60, #65).

## Known violations

- **JV-GOV-1802 (approval-row payload; COUNCIL-fix1215-w3 item 3).** The confirmation rule above (approver `actor` and the `apr_` ID in `payload_json`) is not met by every approval row. Rows written before fix1215 C2 commit `4313ce5` carry `payload_json = "{}"`: the approving principal and the approval-binding SHA-256 digest are recorded only in `reason` (`approval-principal=...; approval-binding sha256=...`), and the structured payload lacks the broker ID. Since `4313ce5` (JV-GOV-1800) the payload is `{"approval_binding": ..., "approval_id": ...}`; `approval_id` is the consumed broker `apr_` ID only for an approving broker (context) answer and is `null` for every refusal and for a non-broker approver, whose rows therefore still lack the broker ID. The Council deferred the rest of JV-GOV-1800 to the F-102 broker merge, which must carry the structured binding and the consumed `apr_` ID through the R1 audit path, with a test comparing the stored ID to the ID actually consumed (`tests/test_f102_c2_gov1800.py`). Old rows are never rewritten (append-only; invariant 6).

## Open points

F-103 (external anchor for the tip), F-107 (audit wedge), F-098/F-099 (persistence failures) remain open; they refine, not replace, this schema.
