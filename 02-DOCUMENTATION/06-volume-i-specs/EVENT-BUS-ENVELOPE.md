# Volume I spec: Event bus envelope

Status: **Fixed** (canonical document lists "Event Bus transport" as Fixed). Draft for owner review; Second-person check: pending (second-person reviewer). **No event bus is built** (true when written; no longer true at `5eaf45d`, see "Known divergences" at the end of this file); the repository uses a Dispatcher/Coordinator/DecisionLedger design instead (see CLAUDE.md). This spec fixes the envelope so any future transport carries the same contract. It authorizes no implementation.

## Envelope (stable interface)

JSON object, UTF-8, one event per message.

| Field | Type | Rule |
|---|---|---|
| `schema_version` | int | starts at 1; see versioning |
| `event_id` | string | `evt_` + 10 Crockford characters (IDENTITY.md) |
| `correlation_id` | string | `cor_` ID; same value as the audit-log `correlation_id` of the action that caused it |
| `causation_id` | string or null | `event_id` of the event that directly caused this one |
| `type` | string | dotted, lowercase, for example `mission.step.requested`; from an allowlisted registry, never free text |
| `source` | string | emitting component, from an allowlist |
| `emitted_at` | number | seconds since epoch, informational only |
| `attempt` | int | 1 for the first delivery |
| `risk_tier` | int or null | declared tier if known; null means undeclared, never 0 |
| `payload` | object | type-specific; size-capped; no secrets |

## Delivery rules

- **Versioning:** additive changes (new optional fields, new types) keep `schema_version`; a removed or reinterpreted field bumps it. Consumers reject a higher major version than they know, and ignore unknown optional fields.
- **Idempotence:** at-least-once delivery. Consumers deduplicate on `event_id`.
- **Retry:** bounded; exponential backoff with a maximum attempt count (default 5). `attempt` increments; `event_id` does not change.
- **Dead letter:** after the last attempt, or on a validation failure, the event goes to a dead-letter store with its envelope, the failure reason and the attempt count. It is never dropped silently and never auto-replayed; replay is an operator action.
- **Ordering:** guaranteed only per `correlation_id`.

## Invariants

1. Every envelope carries a `correlation_id`; an event without one is rejected and dead-lettered.
2. Receiving an event grants no authority. A consumer still passes every gate in PERMISSION.md before acting.
3. Malformed, oversized or unknown-type events fail closed (dead letter), never best-effort.
4. Delivery and rejection are written to the audit log under the event's `correlation_id`.
5. The envelope field names above are the interface; transport (in-process queue, SQLite, socket) is replaceable.

## Known divergences (added 2026-12-15, JV-MNT-1801)

Status qualifier: this spec is **not reconciled** with the code. Do not sign it as "Fixed" until each row below is closed or the spec is changed by an owner Decision. This section records the gap; it authorizes no implementation and changes no rule above.

An event bus now exists at `5eaf45d`: `01-CORE-ENGINE/jarvis_platform/bus/` (`envelope.py`, `base.py`, `memory_bus.py`, `redis_bus.py`). It cites this spec and diverges from it:

| Spec says | Implementation at `5eaf45d` |
|---|---|
| Field names `schema_version`, `event_id`, `emitted_at`, `risk_tier` | `jarvis_platform/bus/envelope.py` `Envelope.to_json()` emits `version`, `id`, `ts`; there is no `risk_tier` field |
| `type` comes from an allowlisted registry, never free text | `envelope.py` accepts any string matching the dotted lowercase pattern `_TYPE_RE`; there is no registry |
| `source` comes from an allowlist | `envelope.py` `validate()` accepts any non-empty `source` |
| Invariant 4: delivery and rejection are written to the audit log | no module under `jarvis_platform/bus/` writes to the audit log |
| Dead-letter store; never dropped silently | `memory_bus.py` `InMemoryBus` keeps dead letters in a process-memory list (`self._dead`), lost on restart; `redis_bus.py` keeps them in a Redis stream |

Source: audit finding JV-MNT-1801 (2026-12-15), re-checked against the files named above.
