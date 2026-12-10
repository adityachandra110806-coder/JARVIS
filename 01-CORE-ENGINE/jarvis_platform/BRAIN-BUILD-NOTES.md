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
- Production wiring (audit fix 2026-12-10): `build_daemon` wires the real ToolDispatcher (behind `CheckedDispatcher`), the
  planner adapter with the tool catalog, and a real `core.objection.ObjectionLog` under `<JARVIS_DATA>/objections`.
  No approver is wired (F-102 pending): tier-3 steps fail closed with reason "awaiting approval: no approver configured
  (F-102 pending)". Dispatcher/tool refusals (`ToolRefused`, `ToolSafetyRefused`, `ToolError`) are final: never re-planned.
  Executive `Decision` classifier/answerer are injected (no LLM wired). The SWE/Research agents still name actions that
  are not production tools.
- No live Postgres memory test; reflection is not yet fed automatically from the engine (caller records outcomes).
- Revised plans re-use step ids only via a `revN-i` default; planner output with colliding ids is not deduplicated.
