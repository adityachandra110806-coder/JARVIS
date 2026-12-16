"""Executive Agent: persona, quick-answer vs mission decision, memory, visible status.

A disagreement is recorded (objection hook) but never overrides the operator: the
request still proceeds through the mission engine and its gates.

JV-ARCH-503 (Council fix1215 W3 item 24, option (a); W10 item 3(ii)): the executive is
ANSWER-ONLY by default. A message classified as a mission creates no mission and runs no tool:
the reply says to submit it as a task (task intake). Chat missions exist only for trusted test
wiring that constructs the agent with `chat_missions=True`. No environment variable, request
field or production wiring sets it.
"""
from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.identity import EntityType, new_id
from core.objection import ObjectionCategory

from jarvis_platform.bus import new_correlation_id
from jarvis_platform.memory import MemoryItem, MemoryStore, MemoryType
from jarvis_platform.mission import MissionEngine, MissionState, ObjectionHook

DEFAULT_PERSONA = {"name": "JARVIS", "tone": "concise", "greeting": "At your service."}
WORKING_TTL = 3600.0
NS = "executive"
_ACTION = re.compile(r"\b(build|create|deploy|install|fix|run|write|delete|remove|research|"
                     r"investigate|refactor|migrate|schedule|set up|implement)\b", re.I)


def load_persona(path: Optional[str] = None) -> Dict[str, Any]:
    path = path or os.path.join(os.path.dirname(__file__), "persona.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return {**DEFAULT_PERSONA, **{k: v for k, v in data.items() if isinstance(v, str)}}
    except (OSError, ValueError):
        return dict(DEFAULT_PERSONA)


@dataclass(frozen=True)
class Decision:
    kind: str                                   # "answer" | "mission"
    goal: str = ""
    objection: Optional[Tuple[ObjectionCategory, str]] = None


def heuristic_classifier(message: str, history: List[str]) -> Decision:
    """Fallback: imperative action verbs and non-questions become missions."""
    m = message.strip()
    if _ACTION.search(m) and not m.endswith("?"):
        return Decision("mission", goal=m)
    return Decision("answer")


@dataclass
class Reply:
    text: str
    mode: str                                   # "answer" | "mission"
    mission_id: Optional[str] = None
    mission_state: Optional[str] = None
    objection_recorded: bool = False
    mission_refused: bool = False               # JV-ARCH-503: a mission request, not started


# JV-ARCH-503: what an answer-only executive says to a mission request (after the persona name).
CHAT_MISSION_REFUSED = ("I do not start work from chat. Submit this as a task (task intake: "
                        "POST /api/tasks) and it will run there. Nothing was started.")


class ExecutiveAgent:
    def __init__(self, *, engine: MissionEngine, memory: MemoryStore,
                 classifier: Optional[Callable[[str, List[str]], Decision]] = None,
                 answerer: Optional[Callable[[str, Dict[str, Any], List[str]], str]] = None,
                 persona: Optional[Dict[str, Any]] = None,
                 objections: Optional[ObjectionHook] = None,
                 on_status: Optional[Callable[[str], None]] = None,
                 chat_missions: bool = False) -> None:
        self.engine, self.memory = engine, memory
        # JV-ARCH-503: only the literal True from trusted (test) wiring turns chat missions on
        self.chat_missions = chat_missions is True
        self.classifier = classifier
        self.answerer = answerer
        self.persona = persona or load_persona()
        self.objections = objections or engine.objections
        self.on_status = on_status
        self._status = "idle"
        self._turn = 0
        self._lock = threading.Lock()

    # visible "what I'm doing"
    def status(self) -> str:
        return self._status

    def _set(self, text: str) -> None:
        self._status = text
        if self.on_status:
            try:
                self.on_status(text)
            except Exception:
                pass

    def _history(self) -> List[str]:
        items = self.memory.search(MemoryType.WORKING, NS, "turn", limit=8)
        return [i.value for i in sorted(items, key=lambda i: i.key)]

    def _remember(self, kind: MemoryType, key: str, value: str, ttl: Optional[float] = None) -> None:
        exp = self.memory.now() + ttl if ttl else None
        self.memory.put(MemoryItem(kind, NS, key, value, expires_at=exp))

    def _classify(self, message: str, history: List[str]) -> Decision:
        if self.classifier is not None:
            try:
                d = self.classifier(message, history)
                if isinstance(d, Decision) and d.kind in ("answer", "mission"):
                    return d
            except Exception:
                pass
        return heuristic_classifier(message, history)

    def handle(self, message: str) -> Reply:
        with self._lock:
            self._turn += 1
            turn = self._turn
            self._set("understanding request")
            history = self._history()
            self._remember(MemoryType.WORKING, f"turn-{turn:06d}", f"user: {message}", WORKING_TTL)
            d = self._classify(message, history)
            if d.kind == "answer":
                self._set("answering")
                text = (self.answerer(message, self.persona, history) if self.answerer
                        else f"{self.persona['name']}: {self.persona.get('greeting', '')}".strip())
                self._remember(MemoryType.WORKING, f"turn-{turn:06d}-r", f"assistant: {text}", WORKING_TTL)
                self._set("idle")
                return Reply(text, "answer")
            if self.chat_missions is not True:
                # JV-ARCH-503: answer-only. No mission, no planner call, no tool call.
                self._set("answering")
                text = f"{self.persona['name']}: {CHAT_MISSION_REFUSED}"
                self._remember(MemoryType.WORKING, f"turn-{turn:06d}-r", f"assistant: {text}", WORKING_TTL)
                self._set("idle")
                return Reply(text, "answer", mission_refused=True)
            reply = self._run_mission(d, message, turn)
            self._set("idle")
            return reply

    def _run_mission(self, d: Decision, message: str, turn: int) -> Reply:
        goal = d.goal or message
        self._set("creating mission")
        mid = self.engine.create(goal)
        recorded = False
        if d.objection is not None:
            cat, evidence = d.objection
            rec = self.engine.store.get(mid)
            res = self.objections.record(mid, rec.correlation_id, cat, evidence)
            recorded = res.sequence is not None
            # note: the request still proceeds; the operator is never overridden.
        self._set(f"running mission {mid}")
        rec = self.engine.run(mid, {"history": self._history()})
        ok = rec.state is MissionState.DONE
        if not ok and (rec.reason or "").startswith("awaiting approval"):
            # fail-closed, but not a generic failure: say that a human approval is what is missing
            text = f"{self.persona['name']}: mission stopped, {rec.reason}"
        else:
            text = (f"{self.persona['name']}: mission {rec.state.value}"
                    + (f" ({rec.reason})" if rec.reason else ""))
        if recorded:
            text += " [objection recorded; proceeding as instructed]"
        self._remember(MemoryType.EPISODIC, f"mission-{mid}",
                       f"goal={goal}; state={rec.state.value}; ok={ok}")
        self._remember(MemoryType.WORKING, f"turn-{turn:06d}-r", f"assistant: {text}", WORKING_TTL)
        return Reply(text, "mission", mid, rec.state.value, recorded)
