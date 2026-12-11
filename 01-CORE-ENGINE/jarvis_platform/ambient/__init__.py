"""Ambient presence: map daemon states to voice, light, phone and console signals."""
from .backends import (AmbientBackend, ConsoleBackend, FakeBackend, HomeAssistantLightBackend,
                       NtfyBackend, TTSBackend)
from .presence import (AmbientPresence, DaemonState, NOTICE_SIGNALS, STATE_SIGNALS,
                       build_default_presence)

__all__ = ["AmbientBackend", "ConsoleBackend", "FakeBackend", "HomeAssistantLightBackend",
           "NtfyBackend", "TTSBackend", "AmbientPresence", "DaemonState", "NOTICE_SIGNALS",
           "STATE_SIGNALS", "build_default_presence"]