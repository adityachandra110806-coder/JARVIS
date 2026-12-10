"""In-process bus with consumer-group semantics, retry and dead letter."""
from __future__ import annotations

import itertools
import threading
from collections import deque
from typing import Deque, Dict, List, Tuple

from .base import Bus, DeadLetter, Delivery, topic_matches, DEFAULT_MAX_ATTEMPTS
from .envelope import Envelope, EnvelopeError


class InMemoryBus(Bus):
    def __init__(self, max_attempts: int = DEFAULT_MAX_ATTEMPTS) -> None:
        self.max_attempts = max_attempts
        self._lock = threading.RLock()
        self._patterns: Dict[str, List[str]] = {}
        self._queues: Dict[str, Deque[Envelope]] = {}
        self._pending: Dict[str, Tuple[str, Envelope]] = {}
        self._seen: Dict[str, set] = {}
        self._dead: List[DeadLetter] = []
        self._tok = itertools.count(1)

    def subscribe(self, group: str, pattern: str) -> None:
        with self._lock:
            self._patterns.setdefault(group, []).append(pattern)
            self._queues.setdefault(group, deque())
            self._seen.setdefault(group, set())

    def publish(self, envelope: Envelope) -> None:
        try:
            envelope.validate()
        except EnvelopeError as exc:
            with self._lock:
                self._dead.append(DeadLetter(envelope, f"validation: {exc}", envelope.attempt))
            return
        with self._lock:
            for group, pats in self._patterns.items():
                if any(topic_matches(p, envelope.type) for p in pats):
                    self._queues[group].append(envelope)

    def poll(self, group: str, count: int = 10) -> List[Delivery]:
        out: List[Delivery] = []
        with self._lock:
            q = self._queues.get(group)
            while q and len(out) < count:
                env = q.popleft()
                if env.id in self._seen[group] and env.attempt == 1:
                    continue  # dedupe on event_id (at-least-once consumers)
                self._seen[group].add(env.id)
                tok = f"t{next(self._tok)}"
                self._pending[tok] = (group, env)
                out.append(Delivery(env, group, tok))
        return out

    def ack(self, delivery: Delivery) -> None:
        with self._lock:
            self._pending.pop(delivery.token, None)

    def nack(self, delivery: Delivery, reason: str) -> None:
        with self._lock:
            item = self._pending.pop(delivery.token, None)
            if item is None:
                return
            group, env = item
            if env.attempt >= self.max_attempts:
                self._dead.append(DeadLetter(env, reason, env.attempt, group))
            else:
                self._queues[group].append(env.retried())

    def dead_letters(self) -> List[DeadLetter]:
        with self._lock:
            return list(self._dead)

    def pending_count(self, group: str) -> int:
        with self._lock:
            return sum(1 for g, _ in self._pending.values() if g == group)