"""Cross-device sync: signed change log over HTTP to a phone web app.

Every change is HMAC-SHA256 signed (key from secrets: sync_key). Receiving applies
last-writer-wins on (ts, device) and records losers in a conflict log. Every write goes
through an injected `gate(action, params) -> bool` so it is an action under the gates.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from ._common import dumps, fail, ok, safe, tool
from jarvis_platform.infra.secrets import get_secret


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
                 clock: Callable[[], float] = time.time) -> None:
        self.device, self.key, self.gate, self.clock = device, key, gate, clock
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
        """Returns 'applied' | 'stale' | 'rejected' | 'denied'."""
        if not verify(self.key, change):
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

    def conflicts(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._c.execute("SELECT key,loser_json,winner_json FROM conflicts ORDER BY id").fetchall()
        return [{"key": k, "loser": json.loads(l), "winner": json.loads(w)} for k, l, w in rows]

    def push(self, url: str, http: Any = None, since: int = 0) -> int:
        """POST the signed change log to the phone web app; returns number sent."""
        if http is None:
            import requests  # lazy
            http = requests
        ch = self.changes_since(since)
        r = http.post(url, json={"device": self.device, "changes": ch}, timeout=15)
        r.raise_for_status()
        return len(ch)

    def pull(self, url: str, http: Any = None) -> Dict[str, int]:
        if http is None:
            import requests
            http = requests
        r = http.get(url, timeout=15)
        r.raise_for_status()
        out: Dict[str, int] = {}
        for c in r.json().get("changes", []):
            res = self.apply(c)
            out[res] = out.get(res, 0) + 1
        return out


_S: Optional[SyncStore] = None


def configure(s: Optional[SyncStore]) -> None:
    global _S
    _S = s


def _s() -> SyncStore:
    global _S
    if _S is None:
        k = get_secret("sync_key")
        if not k:
            raise RuntimeError("no sync_key configured")
        _S = SyncStore("desktop", k.encode())
    return _S


@safe
def _put(p: dict) -> dict:
    _s().put(str(p["key"]), p.get("value"), bool(p.get("deleted")))
    return ok(key=p["key"])


@safe
def _apply(p: dict) -> dict:
    res = [_s().apply(c) for c in p.get("changes", [])]
    return ok(results=res, applied=res.count("applied"))


@safe
def _push(p: dict) -> dict:
    return ok(sent=_s().push(str(p["url"]), since=int(p.get("since", 0))))


@safe
def _pull(p: dict) -> dict:
    return ok(results=_s().pull(str(p["url"])))


@safe
def _conf(p: dict) -> dict:
    return ok(conflicts=_s().conflicts())


TOOLS = [
    tool("sync.put", 2, ["sync"], _put, "Write a synced key (signed, last-writer-wins)."),
    tool("sync.apply", 2, ["sync"], _apply, "Apply signed remote changes."),
    tool("sync.push", 2, ["sync", "network"], _push, "Push the signed change log to the phone app."),
    tool("sync.pull", 2, ["sync", "network"], _pull, "Pull and apply changes from the phone app."),
    tool("sync.conflicts", 0, ["sync"], _conf, "Read the conflict log."),
]
