"""AmbientPresence: map daemon states to signals and fan out to backends."""
from __future__ import annotations

import enum
from typing import Dict, Iterable, List, Optional


class DaemonState(str, enum.Enum):
    IDLE = "idle"
    WORKING = "working"
    NEEDS_APPROVAL = "needs-approval"
    HALTED = "halted"


# Per-state signal spec. `light`: rgb/brightness or off. `speak`/`notify` gate voice/phone.
STATE_SIGNALS: Dict[DaemonState, dict] = {
    DaemonState.IDLE: {"light": {"rgb": (0, 80, 255), "brightness": 10}, "speak": False,
                       "notify": False, "message": "JARVIS is idle."},
    DaemonState.WORKING: {"light": {"rgb": (0, 200, 120), "brightness": 40}, "speak": False,
                          "notify": False, "message": "JARVIS is working."},
    DaemonState.NEEDS_APPROVAL: {"light": {"rgb": (255, 160, 0), "brightness": 80}, "speak": True,
                                 "notify": True, "priority": 4,
                                 "message": "JARVIS needs your approval."},
    DaemonState.HALTED: {"light": {"rgb": (255, 0, 0), "brightness": 100}, "speak": True,
                         "notify": True, "priority": 5,
                         "message": "JARVIS is halted."},
}


class AmbientPresence:
    def __init__(self, backends: Iterable, dedupe: bool = True):
        self.backends: List = list(backends)
        self.dedupe = dedupe
        self.last_state: Optional[DaemonState] = None

    def set_state(self, state, detail: str = "") -> Dict[str, bool]:
        """Signal a state. Repeats of the same state are suppressed. Returns {backend: delivered}."""
        st = DaemonState(state)
        if self.dedupe and st == self.last_state:
            return {}
        self.last_state = st
        spec = STATE_SIGNALS[st]
        message = spec["message"] + (" " + detail if detail else "")
        results: Dict[str, bool] = {}
        for b in self.backends:
            try:
                results[b.name] = bool(b.send(st.value, message, spec))
            except Exception:
                results[b.name] = False
        return results

    # ---- honest reporting (used by the daemon)
    def status(self) -> Dict[str, str]:
        """{backend: "available" | "UNAVAILABLE: <why>"} -- configuration only, nothing is sent."""
        out: Dict[str, str] = {}
        for b in self.backends:
            why = _availability(b)
            out[b.name] = "available" if why is None else f"UNAVAILABLE: {why}"
        return out

    def notice(self, message: str, severity: str = "info", kind: str = "notice") -> Dict[str, str]:
        """Deliver one initiative notice. Returns {backend: outcome} where outcome is one of
        "delivered", "UNAVAILABLE: <why>" (not configured; nothing was attempted),
        "skipped: <why>" (this backend does not carry this severity) or "failed" (attempted and
        the backend reported no delivery). Never raises; never reports a delivery that did not
        happen."""
        spec = NOTICE_SIGNALS.get(severity, NOTICE_SIGNALS["info"])
        text = f"[{kind}] {message}"
        out: Dict[str, str] = {}
        for b in self.backends:
            why = _availability(b)
            if why is not None:
                out[b.name] = f"UNAVAILABLE: {why}"
                continue
            gate = _CARRIES.get(b.name)
            if gate and not spec.get(gate):
                out[b.name] = f"skipped: {gate} not used for {severity} notices"
                continue
            try:
                out[b.name] = "delivered" if b.send("notice", text, spec) else "failed"
            except Exception:
                out[b.name] = "failed"
        return out


# Notice signal spec by severity (same keys as STATE_SIGNALS; no light for notices).
NOTICE_SIGNALS: Dict[str, dict] = {
    "info": {"light": None, "speak": False, "notify": False, "priority": 2},
    "warn": {"light": None, "speak": False, "notify": True, "priority": 4},
    "high": {"light": None, "speak": True, "notify": True, "priority": 5},
}
_CARRIES = {"tts": "speak", "ntfy": "notify", "home_assistant_light": "light"}


def _availability(backend) -> Optional[str]:
    fn = getattr(backend, "availability", None)
    if fn is None:
        return None
    try:
        return fn()
    except Exception as exc:
        return f"availability check failed: {type(exc).__name__}"


def build_default_presence(stream=None) -> AmbientPresence:
    """Production backends. Console goes to stderr (the service journal); TTS needs pyttsx3 AND
    JARVIS_AMBIENT_TTS=1; the Home Assistant light needs ha_url/ha_token secrets plus
    JARVIS_AMBIENT_LIGHT_ENTITY; ntfy needs the ntfy_url secret. Anything not configured reports
    UNAVAILABLE -- never a pretend delivery. Secrets are read at send time, never stored here."""
    import sys
    from .backends import ConsoleBackend, HomeAssistantLightBackend, NtfyBackend, TTSBackend
    return AmbientPresence([ConsoleBackend(stream or sys.stderr), TTSBackend(require_opt_in=True),
                            HomeAssistantLightBackend(), NtfyBackend()])