"""Bus interface: publish / subscribe / poll / ack / nack, retry, dead letter."""
from __future__ import annotations

import abc
import fnmatch
from dataclasses import dataclass
from typing import Callable, List, Optional

from .envelope import Envelope

DEFAULT_MAX_ATTEMPTS = 5


@dataclass(frozen=True)
class Delivery:
    envelope: Envelope
    group: str
    token: str  # backend-specific handle used by ack/nack


@dataclass(frozen=True)
class DeadLetter:
    envelope: Envelope
    reason: str
    attempts: int
    group: str = ""


def topic_matches(pattern: str, event_type: str) -> bool:
    return fnmatch.fnmatchcase(event_type, pattern)


class Bus(abc.ABC):
    max_attempts: int = DEFAULT_MAX_ATTEMPTS

    @abc.abstractmethod
    def publish(self, envelope: Envelope) -> None:
        """Validate and publish. Invalid envelopes are dead-lettered, then EnvelopeError is NOT raised."""

    @abc.abstractmethod
    def subscribe(self, group: str, pattern: str) -> None:
        """Register a consumer group for event types matching pattern (fnmatch)."""

    def unsubscribe(self, group: str) -> None:
        """Remove a consumer group and everything held for it (JV-REL-504). Idempotent: an
        unknown or already removed group is a no-op. After it returns, publish and poll never
        recreate the group; a late ack/nack for it is ignored. Backends override this."""
        return None

    @abc.abstractmethod
    def poll(self, group: str, count: int = 10) -> List[Delivery]: ...

    @abc.abstractmethod
    def ack(self, delivery: Delivery) -> None: ...

    @abc.abstractmethod
    def nack(self, delivery: Delivery, reason: str) -> None:
        """Retry (attempt+1) until max_attempts, then dead-letter."""

    @abc.abstractmethod
    def dead_letters(self) -> List[DeadLetter]: ...

    def process(self, group: str, handler: Callable[[Envelope], None], count: int = 10) -> int:
        """Poll once; ack on success, nack on exception. Returns number handled OK."""
        ok = 0
        for d in self.poll(group, count):
            try:
                handler(d.envelope)
            except Exception as exc:  # handler failure -> retry path
                self.nack(d, f"{type(exc).__name__}: {exc}")
            else:
                self.ack(d)
                ok += 1
        return ok