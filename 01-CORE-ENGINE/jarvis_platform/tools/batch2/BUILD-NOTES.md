# batch2 BUILD-NOTES (P4-B, UNVERIFIED BUILD)
Modules (each exports TOOLS; `batch2.all_tools()` collects them): voice, vision, scheduling, whatsapp, smarthome, sync, self_improve. Each has `configure(...)` to inject a backend; tests use fakes.
- scheduling: the daemon must call `scheduling.TOOLS`' `check_due` (or `Scheduler.check_due()`) each tick; it is NOT yet wired into daemon.tick (that file belongs to another builder). Publishes `schedule.fired`.
- whatsapp: Playwright selector `footer div[contenteditable]` is unverified against live WhatsApp Web; QR scan manual, profile dir via JARVIS_WHATSAPP_PROFILE. `probe()` reuses capabilities.messaging_whatsapp.
- smarthome: lock/alarm/cover/siren domains require `smarthome.secure` (tier 3); HA token via secret `ha_token`, URL via JARVIS_HA_URL.
- sync: signed with secret `sync_key`; the `gate` callable is how writes pass the gates when used outside the dispatcher; no server side phone app exists (only the client push/pull); device clocks assumed roughly synced (LWW).
- voice: faster-whisper/pyttsx3 untested live (no mic); interruption only between sentences; VAD is a simple energy gate.
- vision: model id defaults to claude-sonnet-5-5 (unverified); webcam/video need opencv, untested live.
- self_improve: proposal list is in-memory; apply goes through ReflectionEngine.set_strategies (logged).
- No `@pytest.mark.live` tests written yet.
