"""Communication Agent, Relationship Manager and Tone Analyzer.

Drafting is tier 1 (no side effect). SENDING (whatsapp.send / email) is always tier 3: the
send tool is tier 3 and the draft's suggested step is declared risk_tier 3.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional

from jarvis_platform.memory.base import MemoryType
from jarvis_platform.tools.batch2._common import fail, ok, safe, tool

TONES = ("formal", "friendly", "urgent", "neutral", "negative")
_URGENT = re.compile(r"\b(urgent|asap|immediately|now|deadline|critical)\b", re.I)
_NEG = re.compile(r"\b(angry|unacceptable|terrible|worst|hate|furious|disappointed)\b", re.I)
_FRIEND = re.compile(r"\b(thanks|thank you|hey|hi|cheers|great|love|awesome)\b|[!:]\)", re.I)
_FORMAL = re.compile(r"\b(dear|regards|sincerely|kindly|please find|respectfully)\b", re.I)


class ToneAnalyzer:
    """Rules first; an optional LLM callable may refine but its output must be an allowed label."""

    def __init__(self, llm: Optional[Callable[[str], str]] = None) -> None:
        self.llm = llm

    def analyse(self, text: str) -> str:
        label = self._rules(str(text))
        if self.llm is not None:
            try:
                got = str(self.llm(str(text))).strip().lower()
                if got in TONES:
                    return got
            except Exception:
                pass
        return label

    @staticmethod
    def _rules(text: str) -> str:
        if _NEG.search(text):
            return "negative"
        if _URGENT.search(text):
            return "urgent"
        if _FORMAL.search(text):
            return "formal"
        if _FRIEND.search(text):
            return "friendly"
        return "neutral"


class RelationshipManager:
    """Contact context from memory: SEMANTIC items in namespace `contacts`, key = contact name."""

    NAMESPACE = "contacts"

    def __init__(self, memory: Any) -> None:
        self.memory = memory

    def context(self, name: str) -> Dict[str, Any]:
        item = self.memory.get(MemoryType.SEMANTIC, self.NAMESPACE, name)
        if item is None:
            return {"name": name, "known": False, "notes": "", "metadata": {}}
        return {"name": name, "known": True, "notes": item.value, "metadata": dict(item.metadata)}

    def remember(self, name: str, notes: str, **metadata: Any) -> None:
        from jarvis_platform.memory.base import MemoryItem
        self.memory.put(MemoryItem(MemoryType.SEMANTIC, self.NAMESPACE, name, notes, dict(metadata)))


_OPENERS = {"formal": "Dear {n},", "friendly": "Hi {n},", "urgent": "{n}, quick and important:",
            "neutral": "Hello {n},", "negative": "Hello {n},"}


class CommunicationAgent:
    def __init__(self, relationships: RelationshipManager, tone: Optional[ToneAnalyzer] = None,
                 email_sender: Optional[Callable[[str, str, str], None]] = None) -> None:
        self.rel, self.tone, self.email_sender = relationships, tone or ToneAnalyzer(), email_sender

    def draft(self, contact: str, message: str, channel: str = "whatsapp",
              tone: Optional[str] = None) -> Dict[str, Any]:
        if channel not in ("whatsapp", "email"):
            raise ValueError("channel must be whatsapp or email")
        ctx = self.rel.context(contact)
        pref = tone or ctx["metadata"].get("tone")
        want = pref if pref in TONES else "friendly" if ctx["known"] else "neutral"
        body = f"{_OPENERS[want].format(n=contact)} {message.strip()}"
        draft = {"contact": contact, "channel": channel, "tone": want, "text": body,
                 "detected_tone": self.tone.analyse(message), "context": ctx}
        to = ctx["metadata"].get("phone" if channel == "whatsapp" else "email")
        if to:
            action = "whatsapp.send" if channel == "whatsapp" else "comm.send_email"
            args = {"to": to, "text": body} if channel == "whatsapp" else \
                {"to": to, "subject": "", "text": body}
            draft["step"] = {"action": action, "args": args, "risk_tier": 3}
        return draft

    def send_email(self, to: str, subject: str, text: str) -> None:
        if self.email_sender is None:
            raise RuntimeError("no email backend configured: not sent")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", to):
            raise ValueError("invalid email address")
        self.email_sender(to, subject, text)


_A: Optional[CommunicationAgent] = None


def configure(agent: Optional[CommunicationAgent]) -> None:
    global _A
    _A = agent


def _a() -> CommunicationAgent:
    if _A is None:
        raise RuntimeError("communication agent not configured")
    return _A


@safe
def _draft(p: dict) -> dict:
    return ok(draft=_a().draft(str(p["contact"]), str(p["message"]), str(p.get("channel", "whatsapp")),
                               p.get("tone")))


@safe
def _tone(p: dict) -> dict:
    return ok(tone=_a().tone.analyse(str(p["text"])))


@safe
def _context(p: dict) -> dict:
    return ok(context=_a().rel.context(str(p["contact"])))


@safe
def _send_email(p: dict) -> dict:
    _a().send_email(str(p.get("to", "")), str(p.get("subject", "")), str(p.get("text", "")))
    return ok(to=str(p.get("to")))


TOOLS = [
    tool("comm.draft", 1, ["communication.draft"], _draft, "Draft a message using contact context and tone."),
    tool("comm.tone", 0, ["communication.draft"], _tone, "Classify the tone of a text."),
    tool("comm.context", 0, ["communication.draft"], _context, "Contact context from memory."),
    tool("comm.send_email", 3, ["messaging.email"], _send_email, "Send an email (tier 3, needs approval)."),
]