"""BudgetGuard (roadmap WP-06; AUD-1211-008; vision L4 / AC5 / G7 / P8).

A per-task budget kept OUTSIDE the model loop: wall clock, steps, re-plans (retries), tokens and cost.
The limits live in a durable SQLite row (JARVIS_DATA/platform_budget.db). They come from the task row
or from the environment defaults, clamped to configured maxima. Nothing a model or a plan returns is
ever read as a limit.

Enforcement label (honest): this is an application-level control inside the daemon process. It is
"best-effort, not a boundary": it stops a cooperating mission loop and asks the process registry to
kill the task's processes. It is not OS-enforced. The watchdog is a thread in the daemon process: a
hung daemon stops the watchdog too, and the watchdog cannot interrupt an in-process model call (a
Claude / Ollama HTTP request has no child process to kill): such a call runs to its client timeout
and the next budget check then refuses.

The budget record is authoritative for the outcome: when the row is BUDGET_EXCEEDED the mission ends
FAILED with reason "BUDGET_EXCEEDED:<limit>", even when the step that was running finished well.
Reports read the cause with read_budget_record() (read-only; by task id or mission id).

Wall clock: time.monotonic() measures elapsed time inside one process; the accumulated elapsed time and
the last wall time are persisted at every check and watchdog tick. After a daemon restart the new
process continues from the persisted elapsed time and adds the downtime gap measured on the wall clock
(never a negative gap), so a restart cannot reset or shorten the budget.

Daily ceiling (JV-GOV-402; Council fix1215 W3 item 19, W0 item 5(c); owner Decision 71): on top of
the per-task limits, every "model_call" check is admitted against ONE ceiling for the whole store
per UTC day: USD 20.00 unless the root-set JARVIS_BUDGET_MAX_DAILY_COST_USD gives another finite
positive number (an unset or unusable value means 20.00, never "no limit"). Admission is atomic
(one BEGIN IMMEDIATE transaction, so it also holds between processes sharing the store) and
durable: the day's recorded cost of ALL tasks plus the outstanding reservations of calls already
admitted plus this call's reservation must fit under the ceiling. record_usage() reconciles: it
replaces one reservation of that task by the real usage row. Honest limits: the reservation is a
fixed estimate (DAILY_CALL_RESERVE_USD), not the call's real cost, so the day can end above the
ceiling by at most the cost of the calls in flight at the cap; a reservation whose call never
recorded usage is dropped after DAILY_RESERVE_TTL_S; cost is the same price-table estimate as the
per-task cost, not billing data.

Calls without a task (Council fix1215 W10 item 3(iv), option (a)): a paid model call made outside
any budgeted task has no row for check() to read, so the metered boundary (budget/usage.py) admits
it with admit_daily(): the same atomic, durable admission and reservation against the same
ceiling, with no per-task limit and nothing latched. Its usage row reconciles the reservation as
for a task. release_own_daily() gives back only the calling thread's reservation: it is what the
metered boundary uses for an attempt that completed with no usable usage, so a concurrent call's
reservation is never released by it. Honest limit: a call without a task whose provider has no
configured price is recorded with cost NULL (not invented), so it adds nothing to the day's total.
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional

DB_FILE = "platform_budget.db"
KINDS = ("step", "retry", "model_call")   # the contract's kinds
FINAL = "final"   # extra, non-counting: the mission loop's last check before it may report DONE
DAILY = "daily_cost"   # the cross-task UTC-day ceiling (JV-GOV-402)
LIMITS = ("wall_clock", "steps", "retries", "tokens", "cost", DAILY)
RUNNING, FINISHED, EXCEEDED = "RUNNING", "FINISHED", "BUDGET_EXCEEDED"
UNREGISTERED = "unregistered"   # check() on a task that was never start()ed: refused (fail closed)
_EPS = 1e-9


@dataclass(frozen=True)
class Budget:
    wall_clock_s: float
    max_retries: int
    max_steps: int
    max_tokens: int
    max_cost_usd: float


class BudgetExceeded(Exception):
    """Raised by BudgetGuard.check(); `limit` is one of LIMITS (or UNREGISTERED)."""

    def __init__(self, limit: str, task_id: str = "", detail: str = "") -> None:
        self.limit = limit
        self.task_id = task_id
        self.detail = detail
        super().__init__(f"{EXCEEDED}:{limit}" + (f" ({detail})" if detail else ""))


def reason_for(limit: str) -> str:
    """The mission/queue reason text for a stopped task: 'BUDGET_EXCEEDED:<limit>'."""
    return f"{EXCEEDED}:{limit}"


def limit_from_reason(reason: Any) -> str:
    """The limit named by a mission reason that starts with 'BUDGET_EXCEEDED:<limit>', else ''."""
    if not isinstance(reason, str) or not reason.startswith(EXCEEDED + ":"):
        return ""
    head = reason[len(EXCEEDED) + 1:].split(" ", 1)[0].strip()
    return head if head in LIMITS or head == UNREGISTERED else ""


# ------------------------------------------------------------------ budgets from configuration
# Conservative built-in defaults (owner brief, WP-06) and hard ceilings. Each can be changed only
# through the daemon's environment (root-controlled on a deployed host), never by a plan.
# Steps count across re-plans, so the default (50) leaves room for one full-size plan (plan_safety
# allows 25 steps) plus a re-plan. The default retry budget (2) equals the engine's max_retries.
_DEFAULTS = {"minutes": 45.0, "retries": 2, "steps": 50, "tokens": 100_000, "cost_usd": 2.00}
_MAXIMA = {"minutes": 480.0, "retries": 10, "steps": 200, "tokens": 2_000_000, "cost_usd": 20.00}
_ENV = {"minutes": "MINUTES", "retries": "RETRIES", "steps": "STEPS", "tokens": "TOKENS",
        "cost_usd": "COST_USD"}


# JV-GOV-402: one ceiling per UTC day across every task in the store (owner Decision 71).
DAILY_COST_CAP_USD = 20.00
DAILY_COST_CAP_ENV = "JARVIS_BUDGET_MAX_DAILY_COST_USD"
DAILY_CALL_RESERVE_USD = 0.50     # headroom held for one admitted call until its usage is recorded
DAILY_RESERVE_TTL_S = 1800.0      # a reservation never reconciled (failed call) stops counting
_DAY_S = 86400.0


def daily_cost_cap(env: Optional[Mapping[str, str]] = None) -> float:
    """The UTC-day ceiling in USD: JARVIS_BUDGET_MAX_DAILY_COST_USD when it is a finite number
    > 0, else the fixed default 20.00. Never unlimited."""
    e = os.environ if env is None else env
    raw = e.get(DAILY_COST_CAP_ENV)
    if raw is not None and str(raw).strip():
        v = _num(raw, integer=False, allow_zero=False)
        if v is not None:
            return float(v)
    return DAILY_COST_CAP_USD


def utc_day_start(wall: float) -> float:
    """Epoch seconds of 00:00:00 UTC of the day containing `wall`."""
    return math.floor(float(wall) / _DAY_S) * _DAY_S


def _num(value: Any, *, integer: bool, allow_zero: bool) -> Optional[float]:
    """A finite number >= 0 (or > 0), else None. bool is not a number here."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    if value < 0 or (value == 0 and not allow_zero):
        return None
    if integer:
        if float(value) != math.floor(value):
            return None
        return int(value)
    return float(value)


def _env_values(prefix: str, base: Dict[str, Any], env: Optional[Mapping[str, str]]) -> Dict[str, Any]:
    e = os.environ if env is None else env
    out = dict(base)
    for key, suffix in _ENV.items():
        raw = e.get(prefix + suffix)
        if raw is None or not str(raw).strip():
            continue
        v = _num(raw, integer=key in ("retries", "steps", "tokens"), allow_zero=key == "retries")
        if v is not None:   # an unusable value keeps the conservative built-in
            out[key] = v
    return out


def _mk(v: Dict[str, Any]) -> Budget:
    return Budget(wall_clock_s=float(v["minutes"]) * 60.0, max_retries=int(v["retries"]),
                  max_steps=int(v["steps"]), max_tokens=int(v["tokens"]),
                  max_cost_usd=float(v["cost_usd"]))


def max_budget(env: Optional[Mapping[str, str]] = None) -> Budget:
    """Configured ceilings: JARVIS_BUDGET_MAX_{MINUTES,RETRIES,STEPS,TOKENS,COST_USD}."""
    return _mk(_env_values("JARVIS_BUDGET_MAX_", _MAXIMA, env))


def clamp(budget: Budget, maxima: Budget) -> Budget:
    return Budget(wall_clock_s=min(budget.wall_clock_s, maxima.wall_clock_s),
                  max_retries=min(budget.max_retries, maxima.max_retries),
                  max_steps=min(budget.max_steps, maxima.max_steps),
                  max_tokens=min(budget.max_tokens, maxima.max_tokens),
                  max_cost_usd=min(budget.max_cost_usd, maxima.max_cost_usd))


def default_budget(env: Optional[Mapping[str, str]] = None) -> Budget:
    """JARVIS_BUDGET_{MINUTES,RETRIES,STEPS,TOKENS,COST_USD}; built-ins: 45 min, 2 retries, 50 steps,
    100k tokens, $2.00. Always clamped to max_budget()."""
    return clamp(_mk(_env_values("JARVIS_BUDGET_", _DEFAULTS, env)), max_budget(env))


# Task-row field names accepted (WP-02 writes budget_json; `--max-minutes` / `--max-cost`).
_TASK_FIELDS = (
    ("wall_clock_s", ("wall_clock_s",), False, False, 1.0),
    ("wall_clock_s", ("max_minutes", "minutes"), False, False, 60.0),
    ("max_retries", ("max_retries", "retries"), True, True, 1),
    ("max_steps", ("max_steps", "steps"), True, False, 1),
    ("max_tokens", ("max_tokens", "tokens"), True, False, 1),
    ("max_cost_usd", ("max_cost_usd", "max_cost", "cost_usd"), False, False, 1.0),
)


def budget_for_task(task: Any, env: Optional[Mapping[str, str]] = None) -> Budget:
    """The budget for one task: the task row's `budget` (a dict, or the budget_json text) over the
    defaults, clamped to the maxima. A missing or unusable field keeps the default. `task` is the
    operator-submitted queue row (context["task"]), never model output."""
    base = asdict(default_budget(env))
    raw = task.get("budget") if isinstance(task, Mapping) else None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = None
    if isinstance(raw, Mapping):
        for field, names, integer, allow_zero, scale in _TASK_FIELDS:
            for name in names:
                if name in raw:
                    v = _num(raw[name], integer=integer, allow_zero=allow_zero)
                    if v is not None:
                        base[field] = v * scale
                    break
    return clamp(Budget(**base), max_budget(env))


def default_db_path(env: Optional[Mapping[str, str]] = None) -> str:
    e = os.environ if env is None else env
    data = e.get("JARVIS_DATA")
    if not data:
        raise RuntimeError("JARVIS_DATA is not set: the budget store has no home (refusing a temp default)")
    return os.path.join(data, DB_FILE)


# ------------------------------------------------------------------ shared readers
def _fetch_row(c: sqlite3.Connection, where: str, value: str) -> Optional[Dict[str, Any]]:
    cur = c.execute(f"SELECT * FROM budget_tasks WHERE {where}=? ORDER BY last_wall DESC LIMIT 1",
                    (value,))
    r = cur.fetchone()
    return dict(zip([d[0] for d in cur.description], r)) if r else None


def _fetch_sums(c: sqlite3.Connection, task_id: str) -> tuple:
    r = c.execute(
        "SELECT COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0), "
        "COALESCE(SUM(cost_usd),0.0), COUNT(*), SUM(CASE WHEN cost_usd IS NULL THEN 1 ELSE 0 END) "
        "FROM budget_usage WHERE task_id=?", (task_id,)).fetchone()
    return int(r[0]), int(r[1]), float(r[2]), int(r[3]), int(r[4] or 0)


def _usage_dict(c: sqlite3.Connection, task_id: str, row: Optional[Dict[str, Any]],
                elapsed: Optional[float]) -> Dict[str, Any]:
    tin, tout, cost, calls, unknown = _fetch_sums(c, task_id)
    rows = c.execute(
        "SELECT at,provider,model,input_tokens,output_tokens,cost_usd FROM budget_usage "
        "WHERE task_id=? ORDER BY seq", (task_id,)).fetchall()
    limit = row["exceeded_limit"] if row and row["state"] == EXCEEDED else ""
    return {
        "task_id": task_id, "mission_id": (row.get("mission_id") or "") if row else "",
        "state": row["state"] if row else "UNKNOWN",
        "exceeded_limit": row["exceeded_limit"] if row else "",
        # the mission reason prefix for this record ('' when the budget did not stop the task)
        "reason": reason_for(limit) if limit else "",
        "limits": ({k: row[k] for k in ("wall_clock_s", "max_retries", "max_steps", "max_tokens",
                                         "max_cost_usd")} if row else None),
        "elapsed_s": elapsed, "steps": row["steps"] if row else 0,
        "retries": row["retries"] if row else 0,
        "input_tokens": tin, "output_tokens": tout, "tokens": tin + tout,
        "cost_usd": round(cost, 6), "cost_basis": "configured price table (estimate, not billing data)",
        "calls": calls, "calls_without_cost": unknown,
        "rows": [{"at": r[0], "provider": r[1], "model": r[2], "input_tokens": r[3],
                  "output_tokens": r[4], "cost_usd": r[5]} for r in rows]}


def read_budget_record(key: str, path: Optional[str] = None, *,
                       env: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """Read-only view of one task's budget record, for reports (WP-07/08): the same dict as
    BudgetGuard.usage() plus "found". `key` is the budget task id, or the id of the mission that last
    ran under it. The store is opened read-only (never created or changed). A missing store or row
    gives state "UNKNOWN" and found False. For a task that is still RUNNING, elapsed_s is the last
    persisted value. `exceeded_limit` / `reason` are the authoritative cause of a budget stop."""
    key = str(key)
    p = path or default_db_path(env)
    if not os.path.isfile(p):
        return {"task_id": key, "mission_id": "", "found": False, "state": "UNKNOWN",
                "exceeded_limit": "", "reason": "", "limits": None, "elapsed_s": None, "steps": 0,
                "retries": 0, "input_tokens": 0, "output_tokens": 0, "tokens": 0, "cost_usd": 0.0,
                "cost_basis": "configured price table (estimate, not billing data)", "calls": 0,
                "calls_without_cost": 0, "rows": []}
    c = sqlite3.connect(pathlib.Path(p).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        row = _fetch_row(c, "task_id", key)
        if row is None:
            try:
                row = _fetch_row(c, "mission_id", key)
            except sqlite3.OperationalError:   # a store written before the mission_id column
                row = None
        out = _usage_dict(c, row["task_id"] if row else key, row,
                          float(row["elapsed_s"]) if row else None)
    finally:
        c.close()
    out["found"] = row is not None
    return out


# ------------------------------------------------------------------ the guard
class BudgetOwnerMismatch(ValueError):
    """An existing budget row belongs to a different queue row (reset queue DB, reused id)."""


class BudgetGuard:
    """Durable per-task budget. Thread-safe. `monotonic` / `wall` are injectable for tests."""

    def __init__(self, path: Optional[str] = None, *, monotonic: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time,
                 env: Optional[Mapping[str, str]] = None) -> None:
        self.path = path or default_db_path()
        self.daily_cap_usd = daily_cost_cap(env)   # read once, from the root-set environment
        self._mono, self._wall = monotonic, wall
        self._lock = threading.RLock()
        self._anchor: Dict[str, tuple] = {}     # task_id -> (monotonic at anchor, elapsed at anchor)
        self._listeners: List[Callable[[str, str], None]] = []
        self._wd_stop = threading.Event()
        self._wd_thread: Optional[threading.Thread] = None
        self._held: Dict[int, tuple] = {}       # JV-GOV-406: rid -> (task, in, out, cost) bounds
        self._next_rid = 0
        self._c = sqlite3.connect(self.path, check_same_thread=False)
        self._c.executescript("""
        CREATE TABLE IF NOT EXISTS budget_tasks (
          task_id TEXT PRIMARY KEY, wall_clock_s REAL NOT NULL, max_retries INTEGER NOT NULL,
          max_steps INTEGER NOT NULL, max_tokens INTEGER NOT NULL, max_cost_usd REAL NOT NULL,
          started_wall REAL NOT NULL, last_wall REAL NOT NULL, elapsed_s REAL NOT NULL DEFAULT 0,
          steps INTEGER NOT NULL DEFAULT 0, retries INTEGER NOT NULL DEFAULT 0,
          state TEXT NOT NULL, exceeded_limit TEXT NOT NULL DEFAULT '', exceeded_at REAL);
        CREATE TABLE IF NOT EXISTS budget_usage (
          seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL, at REAL NOT NULL,
          provider TEXT NOT NULL, model TEXT NOT NULL, input_tokens INTEGER NOT NULL,
          output_tokens INTEGER NOT NULL, cost_usd REAL);
        CREATE INDEX IF NOT EXISTS budget_usage_task ON budget_usage(task_id);
        CREATE INDEX IF NOT EXISTS budget_usage_at ON budget_usage(at);
        CREATE TABLE IF NOT EXISTS budget_daily_reservations (
          seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL, at REAL NOT NULL,
          amount_usd REAL NOT NULL, holder TEXT NOT NULL DEFAULT '');
        """)
        if "mission_id" not in [r[1] for r in self._c.execute("PRAGMA table_info(budget_tasks)")]:
            self._c.execute("ALTER TABLE budget_tasks ADD COLUMN mission_id TEXT NOT NULL DEFAULT ''")
        if "owner" not in [r[1] for r in self._c.execute("PRAGMA table_info(budget_tasks)")]:
            # REVIEW-safety N3: which queue row owns the budget row (queue created_at); a reset
            # queue DB reusing an id must not inherit an old row's limits or state
            self._c.execute("ALTER TABLE budget_tasks ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
        self._c.commit()

    # ---- listeners (called once, when a task first becomes BUDGET_EXCEEDED)
    def add_listener(self, fn: Callable[[str, str], None]) -> None:
        self._listeners.append(fn)

    def _fire(self, task_id: str, limit: str) -> None:
        for fn in list(self._listeners):
            try:
                fn(task_id, limit)
            except Exception:   # a listener failure must never un-stop a task
                pass

    # ---- rows
    def _row(self, task_id: str) -> Optional[Dict[str, Any]]:
        return _fetch_row(self._c, "task_id", task_id)

    def _sums(self, task_id: str) -> tuple:
        return _fetch_sums(self._c, task_id)

    def _elapsed(self, row: Dict[str, Any], persist: bool = True) -> float:
        """Elapsed seconds now. First sight of a task in this process (start, or after a restart):
        continue from the persisted value plus the wall-clock gap since it was last persisted."""
        tid = row["task_id"]
        now_m, now_w = self._mono(), self._wall()
        if tid not in self._anchor:
            gap = max(0.0, now_w - float(row["last_wall"]))
            self._anchor[tid] = (now_m, float(row["elapsed_s"]) + gap)
        m0, e0 = self._anchor[tid]
        elapsed = max(float(row["elapsed_s"]), e0 + max(0.0, now_m - m0))
        if persist:
            self._c.execute("UPDATE budget_tasks SET elapsed_s=?, last_wall=? WHERE task_id=?",
                            (elapsed, now_w, tid))
        return elapsed

    def _latch(self, task_id: str, limit: str) -> bool:
        """Mark BUDGET_EXCEEDED (first limit wins). True when this call made the transition."""
        cur = self._c.execute(
            "UPDATE budget_tasks SET state=?, exceeded_limit=?, exceeded_at=? "
            "WHERE task_id=? AND state<>?", (EXCEEDED, limit, self._wall(), task_id, EXCEEDED))
        self._c.commit()
        return cur.rowcount > 0

    # ---- daily ceiling (JV-GOV-402)
    def _daily_totals(self, now: float) -> tuple:
        """(recorded cost of every task since 00:00 UTC, outstanding reservations) at `now`."""
        day = utc_day_start(now)
        spent = self._c.execute(
            "SELECT COALESCE(SUM(cost_usd),0.0) FROM budget_usage WHERE at>=? AND at<?",
            (day, day + _DAY_S)).fetchone()[0]
        reserved = self._c.execute(
            "SELECT COALESCE(SUM(amount_usd),0.0) FROM budget_daily_reservations "
            "WHERE at>=? AND at>?", (day, now - DAILY_RESERVE_TTL_S)).fetchone()[0]
        return float(spent), float(reserved)

    def _admit_daily(self, task_id: str) -> str:
        """Atomically admit one model call against the UTC-day ceiling and hold its reservation.
        Returns '' when admitted, else the refusal detail. Caller holds self._lock."""
        self._c.commit()                       # end the implicit transaction of this check
        self._c.execute("BEGIN IMMEDIATE")     # one writer at a time, across processes too
        try:
            now = self._wall()
            holder = self._holder()
            # one thread makes one call at a time: a reservation this thread still holds for this
            # task belongs to a call that ended without recording usage (failed, or no usage data)
            self._c.execute("DELETE FROM budget_daily_reservations WHERE task_id=? AND holder=?",
                            (str(task_id), holder))
            spent, reserved = self._daily_totals(now)
            if spent + reserved + DAILY_CALL_RESERVE_USD > self.daily_cap_usd + _EPS:
                self._c.execute("DELETE FROM budget_daily_reservations WHERE at<=?",
                                (now - DAILY_RESERVE_TTL_S,))
                self._c.commit()
                return (f"${spent:.4f} spent + ${reserved:.4f} reserved today (UTC), all tasks; "
                        f"daily ceiling ${self.daily_cap_usd:.2f}")
            self._c.execute(
                "INSERT INTO budget_daily_reservations (task_id,at,amount_usd,holder) "
                "VALUES (?,?,?,?)", (str(task_id), now, DAILY_CALL_RESERVE_USD, holder))
            self._c.commit()
            return ""
        except BaseException:
            self._c.rollback()
            raise

    @staticmethod
    def _holder() -> str:
        return f"{os.getpid()}:{threading.get_ident()}"

    def _release_one(self, task_id: str) -> None:
        """Drop one reservation of the task: this thread's own if it holds one, else the oldest."""
        cur = self._c.execute("DELETE FROM budget_daily_reservations WHERE task_id=? AND holder=?",
                              (str(task_id), self._holder()))
        if cur.rowcount == 0:
            self._c.execute(
                "DELETE FROM budget_daily_reservations WHERE seq=(SELECT MIN(seq) FROM "
                "budget_daily_reservations WHERE task_id=?)", (str(task_id),))

    def release_daily(self, task_id: str) -> None:
        """A model call admitted by check() ended WITHOUT a usage row (it failed before the
        provider was reached): give its reservation back. Idempotent."""
        with self._lock:
            self._release_one(task_id)
            self._c.commit()

    def release_own_daily(self, task_id: str) -> bool:
        """JV-GOV-402 (W10 item 3(iv)): the attempt this thread made for `task_id` completed with
        no usable usage (it failed, or the provider reported none): give back ITS reservation.
        Strict: only a reservation held by the calling thread is dropped, never another thread's
        or process's (unlike release_daily(), there is no fall-back to the oldest one). True when
        a reservation was released; idempotent."""
        with self._lock:
            cur = self._c.execute(
                "DELETE FROM budget_daily_reservations WHERE task_id=? AND holder=?",
                (str(task_id), self._holder()))
            self._c.commit()
            return cur.rowcount > 0

    def admit_daily(self, account: str) -> None:
        """JV-GOV-402 (W10 item 3(iv)): UTC-day admission for a paid model call that has NO
        budgeted task. `account` is the usage label the call will be recorded under
        ("unattributed"). Same atomic, durable admission and reservation as a "model_call"
        check(); raises BudgetExceeded(limit "daily_cost") and then the call must not be made.
        Nothing is latched (there is no task row). An id that HAS a budget row is refused: a
        budgeted task must go through check(), which also applies its own limits."""
        if not isinstance(account, str) or not account:
            raise ValueError("account required")
        with self._lock:
            if self._row(account) is not None:
                raise ValueError(f"{account!r} is a budgeted task: use check(), not admit_daily()")
            detail = self._admit_daily(account)
        if detail:
            raise BudgetExceeded(DAILY, account, detail)

    def daily_usage(self) -> dict:
        """Read-only view of today's (UTC) spend against the ceiling, for reports."""
        with self._lock:
            now = self._wall()
            spent, reserved = self._daily_totals(now)
        return {"utc_day_start": utc_day_start(now), "cap_usd": self.daily_cap_usd,
                "spent_usd": round(spent, 6), "reserved_usd": round(reserved, 6),
                "cost_basis": "configured price table (estimate, not billing data)"}

    # ---- contract
    def start(self, task_id: str, budget: Budget, owner: Optional[str] = None) -> None:
        """Register the task's budget. Idempotent: a task that already has a row KEEPS its limits,
        counters and elapsed time (a restart or a requeue cannot reset the budget). A FINISHED task
        resumes with its clock paused while it was not running; a BUDGET_EXCEEDED task stays so.
        `owner` (the queue row's created_at): an existing row recorded for a DIFFERENT owner is
        refused (BudgetOwnerMismatch): the queue DB was reset and the id reused (review N3)."""
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("task_id required")
        if not isinstance(budget, Budget):
            raise TypeError("budget must be a Budget")
        owner = owner if isinstance(owner, str) else ""
        now = self._wall()
        with self._lock:
            row = self._row(task_id)
            if row is not None and owner:
                have = str(row.get("owner") or "")
                if have and have != owner:
                    raise BudgetOwnerMismatch(
                        f"budget row {task_id} belongs to another task (owner {have}, this task "
                        f"{owner}): the queue was reset and the id reused; refused")
                if not have:
                    self._c.execute("UPDATE budget_tasks SET owner=? WHERE task_id=?", (owner, task_id))
            if row is None:
                self._c.execute(
                    "INSERT INTO budget_tasks (task_id,wall_clock_s,max_retries,max_steps,max_tokens,"
                    "max_cost_usd,started_wall,last_wall,state,owner) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (task_id, float(budget.wall_clock_s), int(budget.max_retries), int(budget.max_steps),
                     int(budget.max_tokens), float(budget.max_cost_usd), now, now, RUNNING, owner))
                self._anchor[task_id] = (self._mono(), 0.0)
            elif row["state"] == FINISHED:
                self._c.execute("UPDATE budget_tasks SET state=?, last_wall=? WHERE task_id=?",
                                (RUNNING, now, task_id))
                self._anchor[task_id] = (self._mono(), float(row["elapsed_s"]))
            elif row["state"] == RUNNING:
                self._elapsed(row)   # adopt after a restart: adds the downtime gap
            self._c.commit()

    def bind_mission(self, task_id: str, mission_id: str) -> None:
        """Remember which mission is running under this budget row (the latest one wins), so a
        report can find the record from either id. No effect on limits or counters."""
        with self._lock:
            self._c.execute("UPDATE budget_tasks SET mission_id=? WHERE task_id=?",
                            (str(mission_id), task_id))
            self._c.commit()

    def finish(self, task_id: str) -> None:
        """The task's run ended: stop its clock (state FINISHED unless it is BUDGET_EXCEEDED)."""
        with self._lock:
            row = self._row(task_id)
            if row is not None and row["state"] == RUNNING:
                self._elapsed(row)
                self._c.execute("UPDATE budget_tasks SET state=? WHERE task_id=?", (FINISHED, task_id))
            # JV-GOV-402: a finished run has no model call in flight; drop what it still holds
            self._c.execute("DELETE FROM budget_daily_reservations WHERE task_id=?", (str(task_id),))
            self._c.commit()
            self._anchor.pop(task_id, None)

    def exceeded(self, task_id: str) -> str:
        """The limit that stopped the task, or '' when it is not BUDGET_EXCEEDED."""
        with self._lock:
            row = self._row(task_id)
        return row["exceeded_limit"] if row and row["state"] == EXCEEDED else ""

    def check(self, task_id: str, kind: str) -> None:
        """Called before every step dispatch ("step"), every re-plan ("retry") and every model call
        ("model_call"). Raises BudgetExceeded(limit=...). Every kind checks wall clock, tokens and
        cost; "step" / "retry" also count one step / retry against their limit; "model_call" is
        also admitted against the UTC-day ceiling of all tasks (limit "daily_cost", JV-GOV-402). Once a task is
        BUDGET_EXCEEDED every later check raises the same limit. "final" (an extra kind) counts
        nothing: the mission loop calls it before it may report DONE."""
        if kind not in KINDS and kind != FINAL:
            raise ValueError(f"unknown budget check kind {kind!r}")
        fired = False
        with self._lock:
            row = self._row(task_id)
            if row is None:
                raise BudgetExceeded(UNREGISTERED, task_id, "no budget row; start() was never called")
            if row["state"] == EXCEEDED:
                raise BudgetExceeded(row["exceeded_limit"], task_id)
            limit, detail = "", ""
            elapsed = self._elapsed(row)
            tin, tout, cost, _n, _unk = self._sums(task_id)
            tokens = tin + tout
            if elapsed > float(row["wall_clock_s"]):
                limit, detail = "wall_clock", f"{elapsed:.1f}s > {row['wall_clock_s']:.1f}s"
            elif tokens > row["max_tokens"] or (kind == "model_call" and tokens >= row["max_tokens"]):
                limit, detail = "tokens", f"{tokens} used of {row['max_tokens']}"
            elif cost > row["max_cost_usd"] + _EPS or (
                    kind == "model_call" and cost >= row["max_cost_usd"] - _EPS):
                limit, detail = "cost", f"${cost:.4f} used of ${row['max_cost_usd']:.4f}"
            elif kind == "step":
                if row["steps"] >= row["max_steps"]:
                    limit, detail = "steps", f"{row['steps']} used of {row['max_steps']}"
                else:
                    self._c.execute("UPDATE budget_tasks SET steps=steps+1 WHERE task_id=?", (task_id,))
            elif kind == "retry":
                if row["retries"] >= row["max_retries"]:
                    limit, detail = "retries", f"{row['retries']} used of {row['max_retries']}"
                else:
                    self._c.execute("UPDATE budget_tasks SET retries=retries+1 WHERE task_id=?",
                                    (task_id,))
            elif kind == "model_call":
                # JV-GOV-402: within the task's own limits; now the UTC-day ceiling of all tasks
                detail = self._admit_daily(task_id)
                limit = DAILY if detail else ""
            self._c.commit()
            if limit:
                fired = self._latch(task_id, limit)
        if limit:
            if fired:
                self._fire(task_id, limit)
            raise BudgetExceeded(limit, task_id, detail)

    # ---- JV-GOV-406: per-attempt reservations (in this process; one guard per daemon)
    def reserve(self, task_id: str, input_tokens: int, output_tokens: int, cost_usd: float) -> int:
        """Atomically admit ONE metered model attempt: its conservative bound (input + output
        tokens, and their cost) must fit under the task's ceilings together with the usage
        already recorded and every reservation still held. Returns a reservation id for
        settle() / release(). Otherwise raises BudgetExceeded BEFORE the call is dispatched (the
        task is latched BUDGET_EXCEEDED, as for check())."""
        tin, tout = int(input_tokens), int(output_tokens)
        cost = float(cost_usd)
        if tin < 0 or tout < 0 or not math.isfinite(cost) or cost < 0:
            raise ValueError("reservation bounds must be >= 0")
        fired, limit, detail = False, "", ""
        with self._lock:
            self.check(task_id, "model_call")   # unregistered / EXCEEDED / wall clock / at ceiling
            row = self._row(task_id)
            used_in, used_out, used_cost, _n, _unk = self._sums(task_id)
            held = [r for r in self._held.values() if r[0] == task_id]
            held_tokens = sum(r[1] + r[2] for r in held)
            held_cost = sum(r[3] for r in held)
            if used_in + used_out + held_tokens + tin + tout > row["max_tokens"]:
                limit = "tokens"
                detail = (f"{used_in + used_out} used + {held_tokens} reserved + up to {tin + tout} "
                          f"for this call > {row['max_tokens']}")
            elif used_cost + held_cost + cost > row["max_cost_usd"] + _EPS:
                limit = "cost"
                detail = (f"${used_cost:.4f} used + ${held_cost:.4f} reserved + up to ${cost:.4f} "
                          f"for this call > ${row['max_cost_usd']:.4f}")
            else:
                self._next_rid += 1
                self._held[self._next_rid] = (task_id, tin, tout, cost)
                return self._next_rid
            fired = self._latch(task_id, limit)
        if fired:
            self._fire(task_id, limit)
        raise BudgetExceeded(limit, task_id, detail)

    def settle(self, rid: int, provider: str, model: str,
               actual: Optional[tuple] = None) -> None:
        """Reconcile a reservation once. `actual` = (input_tokens, output_tokens, cost_usd) as
        recorded from the API's usage report; None = the attempt was SENT but its usage is
        unknown: the reserved (pessimistic) bound is charged instead. A second settle of the same
        id, or a released one, records nothing (no double charge)."""
        with self._lock:
            r = self._held.pop(rid, None)
            if r is None:
                return
            if actual is None:
                self.record_usage(r[0], provider, model, r[1], r[2], r[3])
            else:
                self.record_usage(r[0], provider, model, actual[0], actual[1], actual[2])

    def release(self, rid: int) -> None:
        """Drop a reservation without a charge: the call is known not to have been dispatched."""
        with self._lock:
            self._held.pop(rid, None)

    def reserved(self, task_id: str) -> tuple:
        """(tokens, cost) currently held by open reservations of the task."""
        with self._lock:
            held = [r for r in self._held.values() if r[0] == task_id]
        return sum(r[1] + r[2] for r in held), sum(r[3] for r in held)

    def record_usage(self, task_id: str, provider: str, model: str, input_tokens: int,
                     output_tokens: int, cost_usd: Optional[float]) -> None:
        """One row per model call. cost_usd None = no configured price (the row says so; it is not
        counted as zero silently: usage() reports calls_without_cost)."""
        tin, tout = int(input_tokens), int(output_tokens)
        if tin < 0 or tout < 0:
            raise ValueError("token counts must be >= 0")
        if cost_usd is not None:
            cost_usd = float(cost_usd)
            if not math.isfinite(cost_usd) or cost_usd < 0:
                raise ValueError("cost_usd must be a finite number >= 0 or None")
        with self._lock:
            self._c.execute(
                "INSERT INTO budget_usage (task_id,at,provider,model,input_tokens,output_tokens,cost_usd)"
                " VALUES (?,?,?,?,?,?,?)",
                (str(task_id), self._wall(), str(provider), str(model), tin, tout, cost_usd))
            # JV-GOV-402 reconciliation: the real usage row replaces one reservation of this task
            # (same transaction, so the day's total never counts the call twice or not at all)
            self._release_one(task_id)
            self._c.commit()

    def usage(self, task_id: str) -> dict:
        with self._lock:
            row = self._row(task_id)
            elapsed = None
            if row is not None:
                elapsed = (self._elapsed(row, persist=False) if row["state"] == RUNNING
                           else float(row["elapsed_s"]))
            return _usage_dict(self._c, task_id, row, elapsed)

    # ---- watchdog: the wall clock must also fire while one long step is running
    def watchdog_tick(self) -> List[str]:
        """Check the wall clock of every task running in this process. Returns the tasks stopped."""
        hit: List[str] = []
        with self._lock:
            for tid in list(self._anchor):
                row = self._row(tid)
                if row is None or row["state"] != RUNNING:
                    continue
                if self._elapsed(row) > float(row["wall_clock_s"]) and self._latch(tid, "wall_clock"):
                    hit.append(tid)
            self._c.commit()
        for tid in hit:
            self._fire(tid, "wall_clock")
        return hit

    def start_watchdog(self, interval_s: float = 1.0) -> None:
        if self._wd_thread is not None and self._wd_thread.is_alive():
            return
        self._wd_stop.clear()

        def loop() -> None:
            while not self._wd_stop.wait(interval_s):
                try:
                    self.watchdog_tick()
                except Exception:   # keep watching; the step-boundary checks still fail closed
                    pass

        self._wd_thread = threading.Thread(target=loop, name="budget-watchdog", daemon=True)
        self._wd_thread.start()

    def stop_watchdog(self) -> None:
        self._wd_stop.set()
        t = self._wd_thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=5.0)
        self._wd_thread = None

    def close(self) -> None:
        self.stop_watchdog()
        with self._lock:
            self._c.close()
