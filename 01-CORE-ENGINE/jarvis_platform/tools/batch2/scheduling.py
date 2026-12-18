"""Scheduling that actually fires: SQLite store + due-checker the daemon calls each tick.

check_due(now) atomically claims due items (state pending -> fired), publishes
`schedule.fired` on the bus, and re-arms recurring items. Fixes F-130's never-fires gap
in new code. Optional ICS import (icalendar, lazy; minimal fallback parser).

Audit 2026-12-10 (FIX-P4B): `repeat_s`/`due` are validated when stored (numeric, finite,
MIN_REPEAT_S..MAX_REPEAT_S); the next due time is computed arithmetically (no loop); a row
that cannot be processed is marked `failed`, reported (`last_errors`, `schedule.error`) and
does not stop the other rows from firing.
"""
from __future__ import annotations

import math
import sqlite3
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from ._common import fail, ok, publish, safe, tool

FIRED_EVENT = "schedule.fired"
ERROR_EVENT = "schedule.error"
MIN_REPEAT_S = 60.0                      # nothing recurs faster than once a minute
MAX_REPEAT_S = 10 * 366 * 86400.0        # ... or slower than once in ten years
MAX_TEXT = 2000


def _number(v: Any, name: str) -> float:
    """A real, finite number (numeric strings accepted); anything else is a ValueError."""
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ValueError(f"{name} must be a number")
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{name} must be a number") from None
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite")
    return f


def valid_repeat(v: Any) -> Optional[float]:
    """None (no repeat) or a period in [MIN_REPEAT_S, MAX_REPEAT_S] seconds; else ValueError."""
    if v is None:
        return None
    f = _number(v, "repeat_s")
    if not MIN_REPEAT_S <= f <= MAX_REPEAT_S:
        raise ValueError(f"repeat_s must be between {MIN_REPEAT_S:g} and {MAX_REPEAT_S:g} seconds")
    return f


def next_due(due: float, rep: float, now: float) -> float:
    """First due + k*rep strictly after now, computed arithmetically (never a loop)."""
    if now < due:
        return due + rep
    nxt = due + (math.floor((now - due) / rep) + 1) * rep
    if not math.isfinite(nxt) or nxt <= now:      # float rounding at extreme magnitudes
        nxt = now + rep
    return nxt


class Scheduler:
    def __init__(self, path: str = ":memory:", bus: Any = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.bus, self.clock = bus, clock
        self.last_errors: List[Dict[str, Any]] = []   # row errors from the latest check_due()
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
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            raise ValueError(f"text must be a non-empty string of at most {MAX_TEXT} characters")
        due = None if due is None else _number(due, "due")
        repeat_s = valid_repeat(repeat_s)
        if repeat_s is not None and due is None:
            raise ValueError("repeat_s needs due")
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
        """Claim and fire everything due. Safe to call every daemon tick; never double-fires.

        Bounded work per row (no loop over missed periods). A row that cannot be processed
        (e.g. a repeat_s stored before validation existed) is marked `failed` and listed in
        `self.last_errors`; the remaining rows still fire."""
        now = _number(self.clock() if now is None else now, "now")
        fired: List[Dict[str, Any]] = []
        errors: List[Dict[str, Any]] = []
        with self._lock:
            # typeof filter: a non-numeric due sorts above every number in SQLite and would never match
            rows = self._c.execute("SELECT id,kind,text,due,repeat_s FROM items WHERE state='pending' "
                                   "AND due IS NOT NULL AND typeof(due) IN ('real','integer') AND due<=? "
                                   "ORDER BY due,id", (now,)).fetchall()
            for i, kind, text, due, rep in rows:
                try:
                    rep = valid_repeat(rep)
                    if rep is not None:
                        self._c.execute("UPDATE items SET due=?, fired_at=? WHERE id=?",
                                        (next_due(float(due), rep, now), now, i))
                    else:
                        self._c.execute("UPDATE items SET state='fired', fired_at=? WHERE id=?", (now, i))
                    fired.append({"id": i, "kind": kind, "text": text, "due": due})
                except Exception as exc:  # isolate: one bad row must not block the others
                    errors.append({"id": i, "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
                    try:
                        self._c.execute("UPDATE items SET state='failed' WHERE id=?", (i,))
                    except Exception:
                        pass
            self._c.commit()
            self.last_errors = errors
        for f in fired:
            publish(self.bus, FIRED_EVENT, "scheduling", f)
        for e in errors:
            publish(self.bus, ERROR_EVENT, "scheduling", e)
        return fired

    def import_ics(self, data: str) -> int:
        n = 0
        for uid, summary, start in parse_ics(data):
            self.add("reminder", (str(summary).strip() or "event")[:MAX_TEXT], due=start, uid=uid)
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
        due = _s().clock() + _number(p["in_seconds"], "in_seconds")
    return ok(id=_s().add(str(p.get("kind", "reminder")), str(p["text"]), due, p.get("repeat_s")))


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
    s = _s()
    return ok(fired=s.check_due(), errors=list(s.last_errors))


TOOLS = [
    tool("scheduling.add", 1, ["schedule"], _add, "Add a reminder or to-do."),
    tool("scheduling.list", 0, ["schedule"], _list, "List reminders and to-dos."),
    tool("scheduling.complete", 1, ["schedule"], _done, "Mark an item done."),
    tool("scheduling.import_ics", 1, ["schedule"], _import, "Import ICS calendar events as reminders."),
    tool("scheduling.check_due", 1, ["schedule"], _tick, "Fire due items (daemon calls each tick)."),
]
