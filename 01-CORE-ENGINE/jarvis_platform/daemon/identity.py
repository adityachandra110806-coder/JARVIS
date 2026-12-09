"""Persistent identity: persona plus recall of recent episodic memory at startup."""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

from jarvis_platform.executive.agent import NS as EXEC_NS, load_persona
from jarvis_platform.memory.base import MemoryItem, MemoryStore, MemoryType

SESSION_KEY_PREFIX = "daemon-session-"


class Identity:
    def __init__(self, memory: MemoryStore, persona_path: Optional[str] = None,
                 clock: Callable[[], float] = time.time, namespace: str = EXEC_NS) -> None:
        self.memory, self.clock, self.ns = memory, clock, namespace
        self.persona: Dict[str, Any] = load_persona(persona_path)
        self.recalled: List[str] = []

    @property
    def name(self) -> str:
        return str(self.persona.get("name", "JARVIS"))

    def recall(self, limit: int = 3) -> List[str]:
        """Most recently updated episodic items for this identity (newest first)."""
        try:
            items = self.memory.search(MemoryType.EPISODIC, self.ns, "mission working on goal", limit=50)
        except Exception:
            items = []
        items = sorted(items, key=lambda i: i.updated_at or i.created_at, reverse=True)[:limit]
        self.recalled = [i.value for i in items]
        return self.recalled

    def greeting(self) -> str:
        base = str(self.persona.get("greeting", "At your service."))
        if not self.recalled:
            return base
        return f"{base} Last time you were working on: {self.recalled[0]}"

    def remember_session(self, summary: str) -> None:
        key = f"{SESSION_KEY_PREFIX}{int(self.clock())}"
        self.memory.put(MemoryItem(MemoryType.EPISODIC, self.ns, key, summary))
