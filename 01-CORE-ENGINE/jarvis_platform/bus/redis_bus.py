"""Redis Streams bus (consumer groups). `redis` is imported lazily.

One stream per event type (`<prefix>:<type>`). A group subscribes to a pattern; the
bus resolves matching streams via SCAN at poll time. Retry = XACK + XADD with
attempt+1; after max_attempts the envelope is XADDed to `<prefix>:dead`.
"""
from __future__ import annotations

import json
from typing import Any, List, Optional

from .base import Bus, DeadLetter, Delivery, topic_matches, DEFAULT_MAX_ATTEMPTS
from .envelope import Envelope, EnvelopeError


class RedisStreamsBus(Bus):
    def __init__(self, url: str = "redis://localhost:6379/0", prefix: str = "jarvis:bus",
                 consumer: str = "c1", max_attempts: int = DEFAULT_MAX_ATTEMPTS,
                 client: Optional[Any] = None, block_ms: int = 0) -> None:
        if client is None:
            import redis  # lazy: platform requirement, not kernel
            client = redis.Redis.from_url(url, decode_responses=True)
        self._r = client
        self.prefix = prefix
        self.consumer = consumer
        self.max_attempts = max_attempts
        self.block_ms = block_ms
        self._patterns: dict = {}

    @property
    def _dead_key(self) -> str:
        return f"{self.prefix}:dead"

    def _stream(self, event_type: str) -> str:
        return f"{self.prefix}:{event_type}"

    def subscribe(self, group: str, pattern: str) -> None:
        self._patterns.setdefault(group, []).append(pattern)

    def _ensure_group(self, stream: str, group: str) -> None:
        try:
            self._r.xgroup_create(stream, group, id="0", mkstream=True)
        except Exception as exc:  # BUSYGROUP is expected
            if "BUSYGROUP" not in str(exc):
                raise

    def publish(self, envelope: Envelope) -> None:
        try:
            envelope.validate()
        except EnvelopeError as exc:
            self._r.xadd(self._dead_key, {"envelope": envelope.to_json(), "reason": f"validation: {exc}",
                                          "attempts": envelope.attempt, "group": ""})
            return
        stream = self._stream(envelope.type)
        # make sure every subscribed group exists before the message lands
        for group, pats in self._patterns.items():
            if any(topic_matches(p, envelope.type) for p in pats):
                self._ensure_group(stream, group)
        self._r.xadd(stream, {"envelope": envelope.to_json()})

    def _streams_for(self, group: str) -> List[str]:
        found = set()
        for key in self._r.scan_iter(match=f"{self.prefix}:*"):
            key = key.decode() if isinstance(key, bytes) else key
            if key == self._dead_key:
                continue
            etype = key[len(self.prefix) + 1:]
            if any(topic_matches(p, etype) for p in self._patterns.get(group, [])):
                found.add(key)
        return sorted(found)

    def poll(self, group: str, count: int = 10) -> List[Delivery]:
        streams = self._streams_for(group)
        if not streams:
            return []
        for s in streams:
            self._ensure_group(s, group)
        res = self._r.xreadgroup(group, self.consumer, {s: ">" for s in streams},
                                 count=count, block=self.block_ms or None)
        out: List[Delivery] = []
        for stream, entries in res or []:
            stream = stream.decode() if isinstance(stream, bytes) else stream
            for mid, fields in entries:
                mid = mid.decode() if isinstance(mid, bytes) else mid
                raw = fields.get("envelope") if "envelope" in fields else fields.get(b"envelope")
                raw = raw.decode() if isinstance(raw, bytes) else raw
                try:
                    env = Envelope.from_json(raw)
                except EnvelopeError as exc:
                    self._r.xadd(self._dead_key, {"envelope": str(raw), "reason": str(exc),
                                                  "attempts": 1, "group": group})
                    self._r.xack(stream, group, mid)
                    continue
                out.append(Delivery(env, group, f"{stream}|{mid}"))
        return out

    def ack(self, delivery: Delivery) -> None:
        stream, mid = delivery.token.split("|", 1)
        self._r.xack(stream, delivery.group, mid)

    def nack(self, delivery: Delivery, reason: str) -> None:
        stream, mid = delivery.token.split("|", 1)
        env = delivery.envelope
        self._r.xack(stream, delivery.group, mid)
        if env.attempt >= self.max_attempts:
            self._r.xadd(self._dead_key, {"envelope": env.to_json(), "reason": reason,
                                          "attempts": env.attempt, "group": delivery.group})
        else:
            self._r.xadd(stream, {"envelope": env.retried().to_json()})

    def dead_letters(self) -> List[DeadLetter]:
        out = []
        for _, f in self._r.xrange(self._dead_key):
            g = lambda k: f.get(k, f.get(k.encode()))
            dec = lambda v: v.decode() if isinstance(v, bytes) else v
            try:
                env = Envelope.from_json(dec(g("envelope")))
            except EnvelopeError:
                continue
            out.append(DeadLetter(env, dec(g("reason")), int(dec(g("attempts"))), dec(g("group")) or ""))
        return out