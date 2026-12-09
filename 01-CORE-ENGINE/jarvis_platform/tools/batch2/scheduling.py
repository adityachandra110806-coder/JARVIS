"""Scheduling that actually fires: SQLite store + due-checker the daemon calls each tick.

check_due(now) atomically claims due items (state pending -> fired), publishes
`schedule.fired` on the bus, and re-arms recurring items. Fixes F-130's never-fires gap
in new code. Optional ICS import (icalendar, lazy; minimal fallback parser).
"""
from __future__ import annotations

import sqlite3
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from ._common import fail, ok, publish, safe, tool

FIRED_EVENT = "schedule.fired"


class Scheduler:
    def __init__(self, path: str = ":memory:", bus: Any = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.bus, self.clock = bus, clock
        self._lock = threading.RLock()
        self._c = sqlite3.connect(path, check_same_thread=False)
        self._c.executescript("""
        CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT,
          kind TEXT NOT NULL, text TEXT NOT NULL, due REAL, repeat_s REAL,
          state TEXT NOT NULL DEFAULT 'pending', created REAL NOT NULL, fired_at REAL,
          uid TEXT UNIQUE);
        """)
        self._c.commit()

    def add(self, kind: str, text: str, due: Optional[float] = None,
            repeat_s: Optional[float] = None, uid: Optional[str] = None) -> int:
        if kind not in ("reminder", "todo"):
            raise ValueError("kind must be reminder or todo")
        if kind == "reminder" and due is None:
            raise ValueError("reminder needs due")
        with self._lock:
            cur = self._c.execute("INSERT OR IGNORE INTO items (kind,text,due,repeat_s,created,uid) "
                                  "VALUES (?,?,?,?,?,?)",
                                  (kind, text, due, repeat_s, self.clock(), uid))
            self._c.commit()
            if cur.rowcount == 0:
                return self._c.execute("SELECT id FROM items WHERE uid=?", (uid,)).fetchone()[0]
            return cur.lastrowid

    def complete(self, item_id: int) -> bool:
        with self._lock:
            cur = self._c.execute("UPDATE items SET state='done' WHERE id=? AND state!='done'", (item_id,))
            self._c.commit()
            return cur.rowcount == 1

    def list(self, state: Optional[str] = None) -> List[Dict[str, Any]]:
        q = "SELECT id,kind,text,due,repeat_s,state,fired_at FROM items"
        args: tuple = ()
        if state:
            q += " WHERE state=?"
            args = (state,)
        with self._lock:
            rows = self._c.execute(q + " ORDER BY id", args).fetchall()
        keys = ("id", "kind", "text", "due", "repeat_s", "state", "fired_at")
        return [dict(zip(keys, r)) for r in rows]

    def check_due(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        """Claim and fire everything due. Safe to call every daemon tick; never double-fires."""
        now = self.clock() if now is None else now
        fired: List[Dict[str, Any]] = []
        with self._lock:
            rows = self._c.execute("SELECT id,kind,text,due,repeat_s FROM items WHERE state='pending' "
                                   "AND due IS NOT NULL AND due<=? ORDER BY due,id", (now,)).fetchall()
            for i, kind, text, due, rep in rows:
                if rep and rep > 0:
                    nxt = due + rep
                    while nxt <= now:
                        nxt += rep
                    self._c.execute("UPDATE items SET due=?, fired_at=? WHERE id=?", (nxt, now, i))
                else:
                    self._c.execute("UPDATE items SET state='fired', fired_at=? WHERE id=?", (now, i))
                fired.append({"id": i, "kind": kind, "text": text, "due": due})
            self._c.commit()
        for f in fired:
            publish(self.bus, FIRED_EVENT, "scheduling", f)
        return fired

    def import_ics(self, data: str) -> int:
        n = 0
        for uid, summary, start in parse_ics(data):
            self.add("reminder", summary, due=start, uid=uid)
            n += 1
        return n


def parse_ics(data: str):
    """Yield (uid, summary, epoch) per VEVENT. Uses icalendar when installed."""
    from datetime import datetime, timezone
    try:
        from icalendar import Calendar  # lazy
        for comp in Calendar.from_ical(data).walk("VEVENT"):
            dt = comp.get("DTSTART").dt
            if not isinstance(dt, datetime):
                dt = datetime(dt.year, dt.month, dt.day, tzinfo=timezone.utc)
            elif dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            yield str(comp.get("UID", "")) or None, str(comp.get("SUMMARY", "event")), dt.timestamp()
        return
    except ImportError:
        pass
    cur: Dict[str, str] = {}
    for line in data.replace("\r\n ", "").splitlines():
        line = line.strip()
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            if "DTSTART" in cur:
                s = cur["DTSTART"].rstrip("Z")
                fmt = "%Y%m%dT%H%M%S" if "T" in s else "%Y%m%d"
                ts = datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).timestamp()
                yield cur.get("UID"), cur.get("SUMMARY", "event"), ts
        elif ":" in line:
            k, v = line.split(":", 1)
            cur[k.split(";")[0]] = v


_S: Optional[Scheduler] = None


def configure(s: Optional[Scheduler]) -> None:
    global _S
    _S = s


def _s() -> Scheduler:
    global _S
    if _S is None:
        _S = Scheduler()
    return _S


@safe
def _add(p: dict) -> dict:
    due = p.get("due")
    if due is None and p.get("in_seconds") is not None:
        due = _s().clock() + float(p["in_seconds"])
    return ok(id=_s().add(str(p.get("kind", "reminder")), str(p["text"]),
                          None if due is None else float(due), p.get("repeat_s")))


@safe
def _list(p: dict) -> dict:
    return ok(items=_s().list(p.get("state")))


@safe
def _done(p: dict) -> dict:
    return ok(done=_s().complete(int(p["id"])))


@safe
def _import(p: dict) -> dict:
    return ok(imported=_s().import_ics(str(p["ics"])))


@safe
def _tick(p: dict) -> dict:
    return ok(fired=_s().check_due())


TOOLS = [
    tool("scheduling.add", 1, ["schedule"], _add, "Add a reminder or to-do."),
    tool("scheduling.list", 0, ["schedule"], _list, "List reminders and to-dos."),
    tool("scheduling.complete", 1, ["schedule"], _done, "Mark an item done."),
    tool("scheduling.import_ics", 1, ["schedule"], _import, "Import ICS calendar events as reminders."),
    tool("scheduling.check_due", 1, ["schedule"], _tick, "Fire due items (daemon calls each tick)."),
]
