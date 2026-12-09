# sim BUILD-NOTES (P7-A, SIMULATED evidence only)
Run: `python -m jarvis_platform.sim run-all --report jarvis_platform/sim/LAST-RUN-REPORT.md [--json out.json] [--only F01,S02]`.
Each scenario boots a fresh world (temp dirs, real `build_daemon`, MissionEngine, ToolDispatcher wrapped by a recorder, real MissionRunner/kernel gates, real HTTP API) and drives it through the API. Only the edges are simulated: scripted planner/classifier/vision/role-LLM, a scripted operator callback as the approver, Home Assistant / WhatsApp page / phone peer / web / email / STT-TTS / webcam simulators.
- strict preflight is OFF in the harness (OS enforcement is advisory on a laptop). Tier 3 approval is a callback, not FIDO2.
- WhatsApp: the REAL `playwright_sender` drives a local HTML page (headless chromium); needed a `base_url` parameter (default unchanged).
- Platform fixes found by the scenarios: (1) `build_daemon` shared one IdempotencyLedger sqlite connection across API handler threads -> every API-driven mission failed closed; now one ledger per mission. (2) `daemon._run_item` compared the mission state to "DONE" but the enum value is "done" -> every queued mission was recorded FAILED. (3) API `/api/state` read `queue_counts`/`queue_head` which the snapshot does not have (key is `queue`) -> queue always empty.
- Open observation (not fixed): `security_scan` accepts `authorized_roots` from step args, so a plan can widen its own scope.
- Tests: `tests/platform/sim/test_sim_runall_p7.py` (runs run-all once, asserts every scenario, safety ones individually).
