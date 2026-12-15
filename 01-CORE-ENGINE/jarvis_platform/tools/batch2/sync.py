"""Cross-device sync: signed change log over HTTP to a phone web app.

Every change is HMAC-SHA256 signed (key from secrets: sync_key). Receiving applies
last-writer-wins on (ts, device) and records losers in a conflict log.

What checks a write (JV-MNT-1056; this replaces an earlier claim that every write went through
an injected gate):
  * `SyncStore(gate=...)` is OPTIONAL. When a `gate(action, params) -> bool` is given, apply()
    asks it before writing and answers 'denied' on False. With no gate the store itself checks
    only the signature, the shape and the timestamp skew. The production store built by `_s()`
    has NO gate.
  * Tool callers (sync.put / sync.apply / sync.push / sync.pull, tier 2): a mission step, so it
    is dispatched by MissionRunner and passes the kernel gates (kill switch, autonomy, scope
    guard, audit) before the tool body runs.
  * API caller (POST /api/sync/changes in api/server.py): NOT a MissionRunner step. Its checks
    are the API's own: the bearer token, the 1..page-size batch limit, a HALT refusal, the HMAC
    signature of every change before any is applied, an integer-timestamp refusal, and one audit
    row for the batch (a failed audit write refuses the batch; a runtime with no audit log at
    all is a separate finding, JV-GOV-507, which is OPEN: it is blocked on api/server.py and
    is not fixed here or on any branch; until then such a sync write is applied unaudited).
The lazily built module store is created once, under a lock shared with configure().

Audit 2026-12-10 (FIX-P4B):
  * push/pull talk ONLY to the one configured peer URL (constructor `peer_url`, in production
    the JARVIS_SYNC_PEER_URL environment variable). A step may omit `url` or repeat the
    configured one; any other destination is refused. The peer must be https; plain http is
    accepted only for a loopback host and only when the store was built with
    allow_loopback_http=True (tests and the sim).
  * A change whose timestamp is more than MAX_FUTURE_SKEW_S ahead of this device's clock is
    rejected, so one signed "future" change cannot win last-writer-wins forever.
  * Malformed changes are 'rejected', never raised; an empty HMAC key is refused.
The HMAC gives integrity, not confidentiality: the https requirement is what protects the
content in transit. Phone side (P4 voice-phone, 2026-12-10): the PWA in apps/phone pulls/pushes
through the local API's token-authenticated GET/POST /api/sync/changes (api/server.py), which
read/write this desktop store; the phone signs and verifies changes with the same HMAC scheme.
The API stays loopback-only (no LAN until HTTPS), so today the phone panel works only on this host.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import sqlite3
import threading
import time
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit, urlunsplit

from ._common import dumps, fail, ok, safe, tool
from jarvis_platform.infra.secrets import get_secret

MAX_FUTURE_SKEW_S = 300.0
MIN_KEY_BYTES = 16                    # production secret length floor (see _s())
PEER_ENV = "JARVIS_SYNC_PEER_URL"
_LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})


def normalize_peer(url: Any, allow_loopback_http: bool = False) -> str:
    """Canonical form of an acceptable peer URL; ValueError for anything else."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("sync peer URL must be a non-empty string")
    u = urlsplit(url.strip())
    try:
        port = u.port
    except ValueError:
        raise ValueError("sync peer URL has an invalid port") from None
    host, scheme = (u.hostname or "").lower(), u.scheme.lower()
    if not host or u.username is not None or u.password is not None or u.fragment:
        raise ValueError("sync peer URL must be scheme://host[:port]/path without credentials")
    if scheme != "https" and not (scheme == "http" and allow_loopback_http and host in _LOOPBACK):
        raise ValueError("sync peer URL must be https (plain http only for an explicitly allowed "
                         "loopback test peer)")
    if (scheme, port) in (("https", 443), ("http", 80)):
        port = None
    netloc = (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")
    return urlunsplit((scheme, netloc, u.path.rstrip("/"), u.query, ""))


def sign(key: bytes, change: Dict[str, Any]) -> str:
    body = {k: change[k] for k in ("key", "value", "ts", "device", "deleted")}
    return hmac.new(key, dumps(body).encode(), hashlib.sha256).hexdigest()


def make_change(key: bytes, device: str, k: str, value: Any, ts: Optional[float] = None,
                deleted: bool = False) -> Dict[str, Any]:
    c = {"key": k, "value": value, "ts": time.time() if ts is None else ts,
         "device": device, "deleted": bool(deleted)}
    c["sig"] = sign(key, c)
    return c


def verify(key: bytes, change: Dict[str, Any]) -> bool:
    try:
        return hmac.compare_digest(sign(key, change), str(change.get("sig", "")))
    except Exception:
        return False


class SyncStore:
    def __init__(self, device: str, key: bytes, path: str = ":memory:",
                 gate: Optional[Callable[[str, dict], bool]] = None,
                 clock: Callable[[], float] = time.time, peer_url: Optional[str] = None,
                 allow_loopback_http: bool = False) -> None:
        if not isinstance(key, (bytes, bytearray)) or len(key) == 0:
            raise ValueError("sync key must be non-empty bytes")
        self.device, self.key, self.gate, self.clock = device, bytes(key), gate, clock
        self.peer_url: Optional[str] = None
        self.allow_loopback_http = False
        if peer_url is not None:
            self.set_peer(peer_url, allow_loopback_http)
        self._lock = threading.RLock()
        self._c = sqlite3.connect(path, check_same_thread=False)
        self._c.executescript("""
        CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT, ts REAL NOT NULL,
          device TEXT NOT NULL, deleted INTEGER NOT NULL, sig TEXT NOT NULL, seq INTEGER);
        CREATE TABLE IF NOT EXISTS conflicts (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT,
          loser_json TEXT, winner_json TEXT, at REAL);
        CREATE TABLE IF NOT EXISTS seqs (n INTEGER);
        """)
        self._c.commit()

    def set_peer(self, peer_url: str, allow_loopback_http: bool = False) -> None:
        """Configure the ONE destination push/pull may use (operator/config call, not a step)."""
        self.peer_url = normalize_peer(peer_url, bool(allow_loopback_http))
        self.allow_loopback_http = bool(allow_loopback_http)

    def _dest(self, url: Optional[str]) -> str:
        if self.peer_url is None:
            raise PermissionError(f"no sync peer configured (set {PEER_ENV}): refused")
        if url is None or url == "":
            return self.peer_url
        try:
            want = normalize_peer(url, self.allow_loopback_http)
        except ValueError as exc:
            raise PermissionError(f"sync destination refused: {exc}") from None
        if want != self.peer_url:
            raise PermissionError("sync destination is not the configured peer: refused")
        return self.peer_url

    @staticmethod
    def _well_formed(change: Any) -> bool:
        if not isinstance(change, dict):
            return False
        if not isinstance(change.get("key"), str) or not isinstance(change.get("device"), str):
            return False
        ts = change.get("ts")
        if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not math.isfinite(ts):
            return False
        return isinstance(change.get("deleted"), bool) and "value" in change

    def _next_seq(self) -> int:
        self._c.execute("INSERT INTO seqs VALUES (1)")
        return self._c.execute("SELECT COUNT(*) FROM seqs").fetchone()[0]

    def _allowed(self, change: dict) -> bool:
        if self.gate is None:
            return True
        return bool(self.gate("sync.write", {"key": change["key"], "device": change["device"]}))

    def _row(self, k: str):
        return self._c.execute("SELECT key,value,ts,device,deleted,sig FROM kv WHERE key=?", (k,)).fetchone()

    @staticmethod
    def _as_change(r) -> Dict[str, Any]:
        return {"key": r[0], "value": json.loads(r[1]) if r[1] is not None else None, "ts": r[2],
                "device": r[3], "deleted": bool(r[4]), "sig": r[5]}

    def apply(self, change: Dict[str, Any]) -> str:
        """Returns 'applied' | 'stale' | 'rejected' | 'denied'.

        'rejected': malformed, bad signature, or a timestamp more than MAX_FUTURE_SKEW_S ahead
        of this device's clock (a far-future ts would otherwise win last-writer-wins forever)."""
        if not self._well_formed(change) or not verify(self.key, change):
            return "rejected"
        if change["ts"] > self.clock() + MAX_FUTURE_SKEW_S:
            return "rejected"
        if not self._allowed(change):
            return "denied"
        with self._lock:
            cur = self._row(change["key"])
            if cur is not None:
                mine = self._as_change(cur)
                if (change["ts"], change["device"]) <= (mine["ts"], mine["device"]):
                    if (change["value"], change["deleted"]) != (mine["value"], mine["deleted"]):
                        self._conflict(change["key"], change, mine)
                    return "stale"
                if (change["value"], change["deleted"]) != (mine["value"], mine["deleted"]) \
                        and mine["device"] != change["device"]:
                    self._conflict(change["key"], mine, change)
            self._c.execute("INSERT OR REPLACE INTO kv VALUES (?,?,?,?,?,?,?)",
                            (change["key"], json.dumps(change["value"]), change["ts"], change["device"],
                             int(change["deleted"]), change["sig"], self._next_seq()))
            self._c.commit()
            return "applied"

    def _conflict(self, k: str, loser: dict, winner: dict) -> None:
        self._c.execute("INSERT INTO conflicts (key,loser_json,winner_json,at) VALUES (?,?,?,?)",
                        (k, dumps(loser), dumps(winner), self.clock()))
        self._c.commit()

    def put(self, k: str, value: Any, deleted: bool = False) -> Dict[str, Any]:
        c = make_change(self.key, self.device, k, value, self.clock(), deleted)
        res = self.apply(c)
        if res not in ("applied", "stale"):
            raise PermissionError(f"write {res}")
        return c

    def get(self, k: str) -> Any:
        r = self._row(k)
        return None if r is None or r[4] else json.loads(r[1])

    def changes_since(self, seq: int = 0) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._c.execute("SELECT key,value,ts,device,deleted,sig FROM kv WHERE seq>? ORDER BY seq",
                                   (seq,)).fetchall()
        return [self._as_change(r) for r in rows]

    def changes_page(self, since: int = 0, limit: int = 500) -> Dict[str, Any]:
        """Signed changes with seq > since (oldest first, at most `limit`) and `last_seq`, the
        value to pass as `since` next time (unchanged when nothing new). Used by the local API's
        GET /api/sync/changes for the phone app."""
        with self._lock:
            rows = self._c.execute("SELECT key,value,ts,device,deleted,sig,seq FROM kv WHERE seq>? "
                                   "ORDER BY seq LIMIT ?", (int(since), int(limit))).fetchall()
        last = rows[-1][6] if rows else int(since)
        return {"changes": [self._as_change(r[:6]) for r in rows], "last_seq": int(last)}

    def last_seq(self) -> int:
        """The highest change seq in the store (0 when empty)."""
        with self._lock:
            return int(self._c.execute("SELECT COALESCE(MAX(seq), 0) FROM kv").fetchone()[0])

    def conflicts(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._c.execute("SELECT key,loser_json,winner_json FROM conflicts ORDER BY id").fetchall()
        return [{"key": k, "loser": json.loads(l), "winner": json.loads(w)} for k, l, w in rows]

    def push(self, url: Optional[str] = None, http: Any = None, since: int = 0) -> int:
        """POST the signed change log to the configured peer; returns number sent.
        `url` may be omitted; if given it must be the configured peer (else PermissionError)."""
        url = self._dest(url)
        if http is None:
            import requests  # lazy
            http = requests
        ch = self.changes_since(since)
        r = http.post(url, json={"device": self.device, "changes": ch}, timeout=15)
        r.raise_for_status()
        return len(ch)

    def pull(self, url: Optional[str] = None, http: Any = None) -> Dict[str, int]:
        url = self._dest(url)
        if http is None:
            import requests
            http = requests
        r = http.get(url, timeout=15)
        r.raise_for_status()
        out: Dict[str, int] = {}
        body = r.json()
        changes = body.get("changes", []) if isinstance(body, dict) else []
        for c in changes if isinstance(changes, list) else []:
            res = self.apply(c)
            out[res] = out.get(res, 0) + 1
        return out


_S: Optional[SyncStore] = None
# JV-MNT-1056: one lock for the lazy construction in _s() and for configure(), so two threads
# (API handler threads, a mission step) can never build two stores or lose a configured one.
_S_LOCK = threading.RLock()


def configure(s: Optional[SyncStore]) -> None:
    global _S
    with _S_LOCK:
        _S = s


def _s() -> SyncStore:
    global _S
    with _S_LOCK:
        if _S is None:
            k = get_secret("sync_key")
            if not k:
                raise RuntimeError("no sync_key configured")
            if len(k.encode()) < MIN_KEY_BYTES:
                raise RuntimeError(f"sync_key secret too short (need at least {MIN_KEY_BYTES} bytes)")
            # peer comes from root-set environment only; never from a step
            _S = SyncStore("desktop", k.encode(), peer_url=os.environ.get(PEER_ENV) or None)
        return _S


@safe
def _put(p: dict) -> dict:
    _s().put(str(p["key"]), p.get("value"), bool(p.get("deleted")))
    return ok(key=p["key"])


@safe
def _apply(p: dict) -> dict:
    changes = p.get("changes", [])
    if not isinstance(changes, list):
        return fail("changes must be a list")
    res = [_s().apply(c) for c in changes]
    return ok(results=res, applied=res.count("applied"))


@safe
def _push(p: dict) -> dict:
    url = p.get("url")
    return ok(sent=_s().push(None if url is None else str(url), since=int(p.get("since", 0))))


@safe
def _pull(p: dict) -> dict:
    url = p.get("url")
    return ok(results=_s().pull(None if url is None else str(url)))


@safe
def _conf(p: dict) -> dict:
    return ok(conflicts=_s().conflicts())


TOOLS = [
    tool("sync.put", 2, ["sync"], _put, "Write a synced key (signed, last-writer-wins)."),
    tool("sync.apply", 2, ["sync"], _apply, "Apply signed remote changes."),
    tool("sync.push", 2, ["sync", "network"], _push, "Push the signed change log to the configured peer only."),
    tool("sync.pull", 2, ["sync", "network"], _pull, "Pull and apply changes from the configured peer only."),
    tool("sync.conflicts", 0, ["sync"], _conf, "Read the conflict log."),
]
