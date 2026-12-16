# Volume I spec: Identity (Mission/Memory/entity ID scheme)

Status: **Fixed** (canonical document, Fixed / Emerging / Disposable rule: "Mission/Memory ID schemes" should almost never change once set). Draft for owner review; Second-person check: pending (second-person reviewer). Describes `01-CORE-ENGINE/core/identity.py` as it exists.

## Stable interface

- Canonical form: `<prefix>_<10 Crockford base32 characters>`, for example `mis_7K3M9QZ4TB`. Alphabet `0123456789ABCDEFGHJKMNPQRSTVWXYZ` (no I, L, O, U), uppercase. `ID_LENGTH = 10`.
- Prefixes (`EntityType`): `mis` mission, `agt` agent, `mem` memory, `tool`, `tsk` task, `evt` event, `apr` approval, `cor` correlation, `rcv` recovery attempt.
- Functions: `new_id(entity)`, `is_canonical`, `is_legacy`, `validate(value, mode, field)`, `entity_of`, `audit_ids(db_path, columns)` (census of legacy IDs, read-only), `migration_verdict`.
- Modes (`IdMode`): `STRICT` (canonical only; write path), `LEGACY` (canonical or legacy; read path during migration), `SEALED` (canonical only everywhere; post-migration).
- `InvalidId` (a `ValueError`) is the single failure type.

## Invariants

1. IDs are generated only with `secrets.choice`; no clock, counter or caller-supplied entropy.
2. Validation matches the **full string** (F-119: `fullmatch`, never a prefix match); trailing newline or text fails.
3. Writers use `STRICT`. Legacy IDs are never rewritten by the census (`audit_ids` does not modify data).
4. The prefix set is append-only; an existing prefix is never reassigned. A new entity type needs a Council-ruled addition, not a silent edit.
5. An ID names one entity for life. `correlation_id` links every audit phase of one action (see AUDIT-APPROVAL-LOG-SCHEMA.md) and every event-bus envelope (see EVENT-BUS-ENVELOPE.md).
6. Fail closed: an unparseable or empty ID is invalid, never a wildcard.

## Open points (not decided here)

- Migration of legacy IDs to `SEALED` needs an owner decision; `migration_verdict` reports readiness only.
- No central ID registry or uniqueness store exists; uniqueness rests on 50 bits of entropy per prefix.
