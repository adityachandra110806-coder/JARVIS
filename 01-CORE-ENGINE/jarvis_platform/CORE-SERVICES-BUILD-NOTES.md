# Core services build notes (P1-B)

Packages under `jarvis_platform/`: `bus`, `registry`, `permissions`, `memory`, `graph`, `world`. New files only; kernel untouched.

- **bus**: `Envelope` (EVENT-BUS-ENVELOPE spec; IDs via `core.identity` STRICT, `evt_`/`cor_`). `Bus` ABC: publish/subscribe(group, fnmatch pattern)/poll/ack/nack/process. `InMemoryBus` (groups fan out, competing within a group, dedupe on event id, retry with attempt+1, dead letter after `max_attempts`, default 5; invalid envelopes dead-lettered). `RedisStreamsBus` (stream per type, XREADGROUP, retry = XACK+XADD, dead stream); `redis` imported lazily, client injectable. Tested only against a hand-written fake client, never a real Redis.
- **registry**: `RegistryEntry` tier 0-3 required (undeclared rejected); tools cannot go below `core.tool_registry.known_risk_tier`. `Registry.snapshot()` returns immutable `Snapshot`.
- **permissions**: `check(principal, action, resource, risk_tier, required_scopes)` -> `Decision`. Default deny, explicit deny wins, permanent deny prefixes, tier 3 needs `attended`, EXECUTE needs a declared tier, ADMIN needs operator. Roles: OBSERVER, AGENT, OPERATOR.
- **memory**: six `MemoryType`s, `MemoryStore` put/get/search/forget; `SQLiteMemory` (cosine over JSON embeddings, `HashEmbedder` fake, working-memory `expires_at`); `PgVectorMemory` (psycopg lazy, `vector(dim)` column, `<=>` search).
- **graph**: `SQLiteGraph`, `PostgresGraph`; neighbors (out/in/both, edge type) and BFS `path`.
- **world**: `WorldModel` applies `world.{device,environment,state}.updated` and `world.entity.removed` events; attach/pump on a bus; snapshot/query.

## Gaps
- `PgVectorMemory`, `PostgresGraph`, and real Redis are untested (no Postgres/Redis/Docker here); SQL is unverified.
- Bus has no audit-log write on delivery/rejection (spec invariant 4) and no type/source allowlist; ordering per correlation is not enforced; Redis `poll` does not reclaim stale pending entries (XAUTOCLAIM).
- Registry/permissions are not yet wired into `MissionRunner`; no persistence of registry or roles.
- No `jarvis_platform.infra.config` integration.
