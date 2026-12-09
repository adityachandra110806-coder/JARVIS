# P2-B brain build notes (UNVERIFIED BUILD)

New files only, under `jarvis_platform/{mission,executive,agents,reflection}` and `tests/platform/brain/`.

- **mission/**: `MissionEngine` (CREATED->PLANNED->RUNNING->REVISING->DONE|FAILED|CANCELLED), SQLite `MissionStore`,
  plan/revision/final records in `DecisionLedger` (propose+commit), bus events `mission.<state>` / `mission.step`,
  kill switch asserted before every step, bounded revision (`max_retries`, FAILED steps only). DENIED/BLOCKED/ESCALATED
  are final (never revised around) and write an AUTHORITY_VIOLATION objection. Planner is the `PlannerLike` Protocol (injected).
- **executive/**: `ExecutiveAgent.handle()`; persona from `persona.json`; injected classifier with heuristic fallback;
  working + episodic memory; `status()` / `on_status` callback.
- **agents/**: `BaseAgent`, `SoftwareEngineeringAgent`, `ResearchAgent`; actions only via `runner.run_step`;
  `register_agents()` registers agents and tools with tiers.
- **reflection/**: `ReflectionEngine`; outcomes keyed only by `ALLOWED_STRATEGIES`; lessons through
  `sanitize_lessons` / `render_lessons_block`; strategy changes logged before/after, `revert()` supported.
- **mission/objection_hook.py**: writes to `core.objection.ObjectionLog`; never raises, never blocks the operator.

## Gaps
- The runner/dispatcher actually used in production is not wired (needs the verify stage); a real MissionRunner is only
  tested with a counting dispatcher on temp DBs. Executive `Decision` classifier/answerer are injected (no LLM wired).
- No live Postgres memory test; reflection is not yet fed automatically from the engine (caller records outcomes).
- Revised plans re-use step ids only via a `revN-i` default; planner output with colliding ids is not deduplicated.
