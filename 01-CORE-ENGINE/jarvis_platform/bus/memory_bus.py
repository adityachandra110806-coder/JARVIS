"""In-process bus with consumer-group semantics, retry and dead letter."""
from __future__ import annotations

import itertools
import threading
from collections import OrderedDict, deque
from typing import Deque, Dict, List, Set, Tuple

from .base import Bus, DeadLetter, Delivery, topic_matches, DEFAULT_MAX_ATTEMPTS
from .envelope import Envelope, EnvelopeError

# JV-REL-504: per group, at most this many COMPLETED (acked / nacked) event ids are remembered
# for dedupe; the oldest is forgotten first. Ids still in flight are tracked apart and never evicted.
DEFAULT_SEEN_MAX = 4096


class InMemoryBus(Bus):
    def __init__(self, max_attempts: int = DEFAULT_MAX_ATTEMPTS,
                 seen_max: int = DEFAULT_SEEN_MAX) -> None:
        if isinstance(seen_max, bool) or not isinstance(seen_max, int) or seen_max < 1:
            raise ValueError("seen_max must be a positive int")
        self.max_attempts = max_attempts
        self.seen_max = seen_max
        self._lock = threading.RLock()
        self._patterns: Dict[str, List[str]] = {}
        self._queues: Dict[str, Deque[Envelope]] = {}
        self._pending: Dict[str, Tuple[str, Envelope]] = {}
        self._seen: Dict[str, "OrderedDict[str, None]"] = {}   # completed ids, bounded
        self._inflight: Dict[str, Set[str]] = {}               # delivered, not yet acked/nacked
        self._dead: List[DeadLetter] = []
        self._tok = itertools.count(1)

    def subscribe(self, group: str, pattern: str) -> None:
        with self._lock:
            self._patterns.setdefault(group, []).append(pattern)
            self._queues.setdefault(group, deque())
            self._seen.setdefault(group, OrderedDict())
            self._inflight.setdefault(group, set())

    def unsubscribe(self, group: str) -> None:
        """Drop the group's patterns, queue, pending deliveries and seen ids. Idempotent."""
        with self._lock:
            self._patterns.pop(group, None)
            self._queues.pop(group, None)
            self._seen.pop(group, None)
            self._inflight.pop(group, None)
            for tok in [t for t, (g, _) in self._pending.items() if g == group]:
                del self._pending[tok]

    def _completed(self, group: str, event_id: str) -> None:
        """Move an id from in-flight to the bounded completed-id memory (lock held)."""
        inflight, seen = self._inflight.get(group), self._seen.get(group)
        if inflight is None or seen is None:
            return   # group was unsubscribed
        inflight.discard(event_id)
        seen[event_id] = None
        seen.move_to_end(event_id)
        while len(seen) > self.seen_max:
            seen.popitem(last=False)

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
                if (env.id in self._seen[group] or env.id in self._inflight[group]) and env.attempt == 1:
                    continue  # dedupe on event_id (at-least-once consumers)
                self._inflight[group].add(env.id)
                tok = f"t{next(self._tok)}"
                self._pending[tok] = (group, env)
                out.append(Delivery(env, group, tok))
        return out

    def ack(self, delivery: Delivery) -> None:
        with self._lock:
            item = self._pending.pop(delivery.token, None)
            if item is not None:
                self._completed(item[0], item[1].id)

    def nack(self, delivery: Delivery, reason: str) -> None:
        with self._lock:
            item = self._pending.pop(delivery.token, None)
            if item is None:
                return
            group, env = item
            self._completed(group, env.id)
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