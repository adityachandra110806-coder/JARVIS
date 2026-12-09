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