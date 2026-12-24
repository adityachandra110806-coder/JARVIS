"""Event bus envelope (EVENT-BUS-ENVELOPE spec)."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Optional

from core.identity import EntityType, IdMode, new_id, validate

SCHEMA_VERSION = 1
MAX_PAYLOAD_BYTES = 64 * 1024
_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")


class EnvelopeError(ValueError):
    pass


@dataclass(frozen=True)
class Envelope:
    type: str
    source: str
    correlation_id: str
    payload: Dict[str, Any] = field(default_factory=dict)
    causation_id: Optional[str] = None
    id: str = field(default_factory=lambda: new_id(EntityType.EVENT))
    version: int = SCHEMA_VERSION
    ts: float = field(default_factory=time.time)
    attempt: int = 1

    def validate(self) -> "Envelope":
        if not self.correlation_id:
            raise EnvelopeError("correlation_id is required")
        try:
            validate(self.id, IdMode.STRICT, "id")
            validate(self.correlation_id, IdMode.STRICT, "correlation_id")
            if self.causation_id is not None:
                validate(self.causation_id, IdMode.STRICT, "causation_id")
        except ValueError as exc:
            raise EnvelopeError(str(exc)) from exc
        if not isinstance(self.type, str) or not _TYPE_RE.match(self.type):
            raise EnvelopeError(f"bad type {self.type!r}")
        if not self.source:
            raise EnvelopeError("source is required")
        if not isinstance(self.version, int) or self.version > SCHEMA_VERSION:
            raise EnvelopeError(f"unsupported version {self.version!r}")
        if isinstance(self.attempt, bool) or not isinstance(self.attempt, int) or self.attempt < 1:
            raise EnvelopeError(f"bad attempt {self.attempt!r}")
        if not isinstance(self.payload, dict):
            raise EnvelopeError("payload must be an object")
        if len(json.dumps(self.payload, default=str).encode()) > MAX_PAYLOAD_BYTES:
            raise EnvelopeError("payload too large")
        return self

    def retried(self) -> "Envelope":
        return replace(self, attempt=self.attempt + 1)

    def child(self, type: str, source: str, payload: Optional[Dict[str, Any]] = None) -> "Envelope":
        """New event caused by this one: same correlation, causation = this id."""
        return Envelope(type=type, source=source, correlation_id=self.correlation_id,
                        causation_id=self.id, payload=payload or {})

    def to_json(self) -> str:
        return json.dumps({
            "id": self.id, "type": self.type, "version": self.version,
            "correlation_id": self.correlation_id, "causation_id": self.causation_id,
            "ts": self.ts, "source": self.source, "attempt": self.attempt,
            "payload": self.payload}, sort_keys=True, default=str)

    @classmethod
    def from_json(cls, text: str) -> "Envelope":
        try:
            d = json.loads(text)
            env = cls(type=d["type"], source=d["source"], correlation_id=d.get("correlation_id", ""),
                      payload=d.get("payload", {}), causation_id=d.get("causation_id"),
                      id=d["id"], version=d.get("version", SCHEMA_VERSION),
                      ts=d.get("ts", 0.0), attempt=d.get("attempt", 1))
        except (KeyError, TypeError, ValueError) as exc:
            raise EnvelopeError(f"malformed envelope: {exc}") from exc
        return env


def new_correlation_id() -> str:
    return new_id(EntityType.CORRELATION)