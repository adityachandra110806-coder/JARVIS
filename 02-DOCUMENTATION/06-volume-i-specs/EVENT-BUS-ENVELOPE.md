# Volume I spec: Event bus envelope

Status: **Fixed** (canonical document lists "Event Bus transport" as Fixed). Draft for owner review; Second-person check: pending (Javed). **No event bus is built**; the repository uses a Dispatcher/Coordinator/DecisionLedger design instead (see CLAUDE.md). This spec fixes the envelope so any future transport carries the same contract. It authorizes no implementation.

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
