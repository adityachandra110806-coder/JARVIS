"""Daemon-startup configuration of the batch2 voice and self-improvement tools (audit
2026-12-10, AUDIT-P4-CAPABILITIES-2 issue 10). Before this, production `voice.turn` answered
"voice loop not configured" and every `self_improve.*` action "self-improver not configured".

Nothing here grants authority. Both are ordinary tool specs that run only when MissionRunner
dispatches a mission step (kernel gates, tiers unchanged: voice.turn tier 1, self_improve.propose
tier 0, self_improve.apply / revert tier 3 = human approval; production wires no approver, so
apply/revert stay denied until F-102 lands).

  * voice: OWNER DECISION 15 (2026-12-10, REVIEW-P4-1210 #3 option c): the `voice.turn` TOOL is
    always REFUSED (a planner-generated mission step must never start a conversation turn, whose
    responder can create and run a new mission). Turns run only through the microphone loop's
    own entry `voice.mic_turn()`, which is not a tool spec (NOT yet wired in production: there is
    no microphone capture loop, so mic_turn has no production caller). The real faster-whisper / pyttsx3
    backends are used when importable; when TTS is missing (true on the build laptop) mic_turn
    returns ok False "voice unavailable: <missing backend>".
    The responder is a real ExecutiveAgent over the daemon's MissionEngine and memory: a turn's
    reply is the Executive's reply (an answer, or a mission run through the same gates), never a
    canned string. It is a separate ExecutiveAgent instance from the API's, so a voice turn that
    runs inside an API-started mission cannot deadlock on the API executive's lock; a voice turn
    nested inside a voice turn is refused by voice.py.
  * self_improve: SelfImprover over the daemon's own ReflectionEngine (the same one the Mission
    Engine records outcomes into). Proposals are kept in memory (lost on restart); applied changes
    are in the ReflectionEngine's strategy_log (persistent, reversible).
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional


def configure_voice_and_self_improve(*, engine: Any, memory: Any, reflection: Any,
                                     importable: Optional[Callable[[str], bool]] = None
                                     ) -> Dict[str, Any]:
    """Configure voice.turn and self_improve.*; returns {"voice": <status>, "self_improve": "ON"}.

    `importable` (tests only) overrides the backend probe; production uses the real import check."""
    from jarvis_platform.executive import ExecutiveAgent
    from jarvis_platform.tools.batch2 import self_improve, voice

    executive = ExecutiveAgent(engine=engine, memory=memory)
    loop = voice.production_voice_loop(executive.handle, importable)
    voice.configure(loop)
    self_improve.configure(self_improve.SelfImprover(reflection))
    return {"voice": f"OFF (voice unavailable: {loop.unavailable})" if loop.unavailable else "ON",
            "self_improve": "ON", "voice_executive": executive}
