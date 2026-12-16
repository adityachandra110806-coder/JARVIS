"""Redis Streams bus (consumer groups). `redis` is imported lazily.

One stream per event type (`<prefix>:<type>`). A group subscribes to a pattern; the
bus resolves matching streams via SCAN at poll time.

Delivery is at-least-once:

* Retry and dead-letter are atomic. `nack` queues XADD (the retry with attempt+1, or
  the dead letter once max_attempts is reached) and XACK in one MULTI/EXEC pipeline,
  so a crash can leave the message pending or moved, never dropped.
* Stale pending entries are reclaimed. Each `poll` runs XAUTOCLAIM for entries that
  were delivered but not acked for `claim_idle_ms`, and treats each one as a failed
  attempt (same atomic retry/dead-letter step). A message whose consumer crashed is
  therefore redelivered, and a message that keeps killing its consumer ends in the
  dead-letter stream after max_attempts.
* `claim_idle_ms` must be longer than the slowest handler, otherwise a message still
  being handled is redelivered. Handlers must tolerate duplicates (there is no dedupe).

Needs Redis >= 6.2 (XAUTOCLAIM). Exercised only against a hand-written fake client in
the hermetic tests; never run against a real Redis server.
"""
from __future__ import annotations

import threading
from typing import Any, List, Optional

from .base import Bus, DeadLetter, Delivery, topic_matches, DEFAULT_MAX_ATTEMPTS
from .envelope import Envelope, EnvelopeError

DEFAULT_CLAIM_IDLE_MS = 60_000


def _s(v: Any) -> Any:
    return v.decode() if isinstance(v, bytes) else v


class RedisStreamsBus(Bus):
    def __init__(self, url: str = "redis://localhost:6379/0", prefix: str = "jarvis:bus",
                 consumer: str = "c1", max_attempts: int = DEFAULT_MAX_ATTEMPTS,
                 client: Optional[Any] = None, block_ms: int = 0,
                 claim_idle_ms: Optional[int] = DEFAULT_CLAIM_IDLE_MS) -> None:
        if claim_idle_ms is not None and (isinstance(claim_idle_ms, bool)
                                          or not isinstance(claim_idle_ms, int) or claim_idle_ms < 0):
            raise ValueError("claim_idle_ms must be a non-negative int, or None to disable reclaim")
        if client is None:
            import redis  # lazy: platform requirement, not kernel
            client = redis.Redis.from_url(url, decode_responses=True)
        self._r = client
        self.prefix = prefix
        self.consumer = consumer
        self.max_attempts = max_attempts
        self.block_ms = block_ms
        self.claim_idle_ms = claim_idle_ms
        self._patterns: dict = {}
        # JV-REL-504: subscribe / unsubscribe / publish / poll change or use the group set under
        # one lock, so a publish or poll racing a disconnect cannot recreate a destroyed group.
        self._lock = threading.RLock()

    @property
    def _dead_key(self) -> str:
        return f"{self.prefix}:dead"

    def _stream(self, event_type: str) -> str:
        return f"{self.prefix}:{event_type}"

    def subscribe(self, group: str, pattern: str) -> None:
        with self._lock:
            self._patterns.setdefault(group, []).append(pattern)

    def unsubscribe(self, group: str) -> None:
        """Forget the group and XGROUP DESTROY it on every stream it matched. Idempotent. Every
        stream is attempted; the first error (if any) is raised after the group is forgotten."""
        with self._lock:
            if group not in self._patterns:
                return
            first: Optional[BaseException] = None
            try:
                streams = self._streams_for(group)
            except Exception as exc:
                streams, first = [], exc
            del self._patterns[group]          # from here publish/poll never recreate it
            for s in streams:
                try:
                    self._r.xgroup_destroy(s, group)
                except Exception as exc:
                    first = first or exc
            if first is not None:
                raise first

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
        with self._lock:
            # make sure every subscribed group exists before the message lands
            for group, pats in list(self._patterns.items()):
                if any(topic_matches(p, envelope.type) for p in pats):
                    self._ensure_group(stream, group)
            self._r.xadd(stream, {"envelope": envelope.to_json()})

    def _streams_for(self, group: str) -> List[str]:
        found = set()
        for key in self._r.scan_iter(match=f"{self.prefix}:*"):
            key = _s(key)
            if key == self._dead_key or not key.startswith(self.prefix + ":"):
                continue
            etype = key[len(self.prefix) + 1:]
            if any(topic_matches(p, etype) for p in self._patterns.get(group, [])):
                found.add(key)
        return sorted(found)

    # -- atomic moves ---------------------------------------------------------
    def _move(self, stream: str, group: str, mid: str, target: str, fields: dict) -> None:
        """XADD `fields` to `target` and XACK the original entry in ONE transaction."""
        pipe = self._r.pipeline(transaction=True)
        pipe.xadd(target, fields)
        pipe.xack(stream, group, mid)
        pipe.execute()

    def _dead(self, stream: str, group: str, mid: str, raw: Any, reason: str, attempts: int) -> None:
        self._move(stream, group, mid, self._dead_key,
                   {"envelope": str(raw), "reason": reason, "attempts": attempts, "group": group})

    def _fail(self, stream: str, group: str, mid: str, env: Envelope, reason: str) -> None:
        """One failed attempt: retry with attempt+1, or dead-letter at max_attempts."""
        if env.attempt >= self.max_attempts:
            self._dead(stream, group, mid, env.to_json(), reason, env.attempt)
        else:
            self._move(stream, group, mid, stream, {"envelope": env.retried().to_json()})

    def _decode(self, stream: str, group: str, mid: str, fields: Any) -> Optional[Envelope]:
        """Parse and validate one entry; a bad entry is dead-lettered and None returned."""
        raw = None
        if isinstance(fields, dict):
            raw = _s(fields.get("envelope") if "envelope" in fields else fields.get(b"envelope"))
        try:
            if not isinstance(raw, str):
                raise EnvelopeError("malformed envelope: no envelope field")
            return Envelope.from_json(raw).validate()
        except EnvelopeError as exc:
            # any Redis client can XADD to a stream, so entries are validated on read too
            self._dead(stream, group, mid, raw, str(exc), 1)
            return None

    def _reclaim(self, stream: str, group: str, count: int) -> None:
        """Treat entries left pending for claim_idle_ms (crashed consumer) as failed attempts."""
        res = self._r.xautoclaim(stream, group, self.consumer, min_idle_time=self.claim_idle_ms,
                                 start_id="0-0", count=count)
        entries = res[1] if isinstance(res, (list, tuple)) and len(res) >= 2 else []
        for mid, fields in entries or []:
            mid = _s(mid)
            if fields is None:  # entry was deleted from the stream; nothing left to deliver
                self._r.xack(stream, group, mid)
                continue
            env = self._decode(stream, group, mid, fields)
            if env is not None:
                self._fail(stream, group, mid, env,
                           f"stale pending: not acked within {self.claim_idle_ms} ms")

    def poll(self, group: str, count: int = 10) -> List[Delivery]:
        with self._lock:
            if group not in self._patterns:    # never subscribed, or unsubscribed: no group is created
                return []
            streams = self._streams_for(group)
            if not streams:
                return []
            for s in streams:
                self._ensure_group(s, group)
                if self.claim_idle_ms is not None:
                    self._reclaim(s, group, count)
            if not self.block_ms:
                res = self._r.xreadgroup(group, self.consumer, {s: ">" for s in streams},
                                         count=count, block=None)
        if self.block_ms:
            # a blocking read is not held under the lock (it would stall publish); if the group
            # was unsubscribed meanwhile the read fails or is void, and nothing is delivered
            try:
                res = self._r.xreadgroup(group, self.consumer, {s: ">" for s in streams},
                                         count=count, block=self.block_ms)
            except Exception:
                with self._lock:
                    if group not in self._patterns:
                        return []
                raise
            with self._lock:
                if group not in self._patterns:
                    return []
        out: List[Delivery] = []
        for stream, entries in res or []:
            stream = _s(stream)
            for mid, fields in entries:
                mid = _s(mid)
                env = self._decode(stream, group, mid, fields)
                if env is not None:
                    out.append(Delivery(env, group, f"{stream}|{mid}"))
        return out

    def ack(self, delivery: Delivery) -> None:
        stream, mid = delivery.token.split("|", 1)
        with self._lock:
            if delivery.group not in self._patterns:
                return                          # group unsubscribed: its PEL went with it
            self._r.xack(stream, delivery.group, mid)

    def nack(self, delivery: Delivery, reason: str) -> None:
        stream, mid = delivery.token.split("|", 1)
        with self._lock:
            if delivery.group not in self._patterns:
                return                          # no retry is queued for a departed group
            self._fail(stream, delivery.group, mid, delivery.envelope, reason)

    def dead_letters(self) -> List[DeadLetter]:
        out = []
        for _, f in self._r.xrange(self._dead_key):
            g = lambda k: _s(f.get(k, f.get(k.encode())))
            try:
                env = Envelope.from_json(g("envelope"))
            except EnvelopeError:
                continue
            out.append(DeadLetter(env, g("reason"), int(g("attempts")), g("group") or ""))
        return out
