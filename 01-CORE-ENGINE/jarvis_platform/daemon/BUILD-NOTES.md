# daemon BUILD-NOTES (P3-A, UNVERIFIED BUILD)
- daemon.py: `start()` (halt check, read-only `rt.preflight()`, strict by default, crash recovery, identity recall) then `tick()` / `run()`. A halt latches: queue RUNNING -> INTERRUPTED, loop ends, only `resume(operator=True)` clears it. Kill-switch read errors count as halted.
- A tick runs at most `max_missions_per_tick` whole missions via `MissionEngine.run` (engine runs a mission to a terminal state, so "one step at a time" is per mission, not per step; the engine itself checks the kill switch before every step).
- queue.py: SQLite, priority desc then FIFO; RUNNING at startup becomes INTERRUPTED (never auto re-run); `requeue(operator=True)`.
- initiative.py: deadline (PROJECT memory metadata `deadline`, epoch seconds), stalled, failure-rate, world `alert` attr. Publishes `initiative.notice` only.
- state.py snapshot JSON (+ atomic file for `status`); identity.py recall from episodic memory.
- `python -m jarvis_platform daemon|status|once`.
Gaps: `__main__` wires a REFUSING dispatcher (no production dispatcher exists yet; missions run but every step is denied/failed until one is injected via `build_daemon(dispatcher=...)`); planner provider needs JARVIS_PLANNER_PROVIDER; real SIGTERM untested (handler only); deadline source relies on memory search heuristics (query "deadline due"); no Postgres/Redis wiring in `__main__` (SQLite + InMemoryBus); single-process bus means `status` reads the snapshot file.
