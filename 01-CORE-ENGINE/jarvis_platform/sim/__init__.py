"""P7 simulation harness: local, deterministic stand-ins for outside resources.

Everything produced here is labelled SIMULATED. A pass proves the platform parts work together
(real daemon, MissionEngine, ToolDispatcher, MissionRunner kernel gates and API); it does NOT
prove that real WhatsApp, Claude, Home Assistant, a microphone or a phone work.
"""
TAG = "SIMULATED"
