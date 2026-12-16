"""Morning Report (WP-08; AUD-1211-011; vision L6 / AC7 / MR1-MR10).

`render(task_id)` builds a Markdown report from RECORDS ONLY: the missions DB (mission, step rows
and their WP-07 evidence, task diff), the kernel AuditLog (rows joined by each step's correlation
id, and `verify_chain()`), the objection log and the budget usage records.

  * Every factual line is tagged **VERIFIED** and is a rendering of a stored value.
  * Anything the planner/model wrote (its step descriptions) is confined to a MODEL-EXPLAINED
    block and is never tagged VERIFIED.
  * A value that no record holds is tagged **NOT RECORDED**: it is never guessed.
  * A value from a store that processes running as jarvis can alter (the objection log,
    JV-GOV-803), or that the code under test wrote itself (test counts, failing test ids and the
    test verdict, JV-SEC-405), is tagged **RECORDED**: it is what the record says, not
    independently verified.
  * The first line states the audit chain status and the final mission state. FAILED and
    BUDGET_EXCEEDED are stated plainly.

`verify(task_id)` re-derives the whole report from the databases and returns the mismatches
against the saved report (plus inconsistencies between the missions DB and the audit log). An
empty list means: a saved report exists, every line of it (the banner and NOT RECORDED lines
included; only the footer's clock time is ignored) is still what the records say, and the audit
chain is intact.

Read-only: the report opens the missions, queue, audit and budget databases read-only (SQLite URI
mode=ro; the budget record through WP-06's `read_budget_record`). One honest exception: verifying
the audit chain takes the writer's checkpoint lock file. Every untrusted value printed is
pattern-redacted first (best-effort, not a guarantee). In F-093 R1 mode (CONTRACT-B6-R1) the audit
log is read only through the state writer (AUDIT_VERIFY, AUDIT_READ_BY_CORRELATION with read-side
truncation); the report opens no audit file and takes no lock itself.

Honest limits: the report can only be as true as the records. The audit log is tamper-EVIDENT (hash
chain + checkpoint), not tamper-proof; the missions DB has no hash chain of its own, so verify()
detects a change made AFTER the report was saved, or one that disagrees with the audit log, not a
record that was wrong from the start. Text from tools and the planner is untrusted and is escaped
so it cannot forge a VERIFIED line.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from jarvis_platform.evidence import redact as _red
from jarvis_platform.evidence import store as _ev
from security import path_containment as _host

VERIFIED = "**VERIFIED**"
# A stored value from a store that processes running as jarvis can alter, or that the code under
# test wrote itself (JV-GOV-803, JV-SEC-405): it is what the record says, never independently
# verified. Never confused with VERIFIED (is_verified_line is False for it).
RECORDED = "**RECORDED**"
NOT_RECORDED = "**NOT RECORDED**"
MODEL_EXPLAINED = "MODEL-EXPLAINED"
SECTIONS = ("Request", "Investigated", "Changes", "Commands and exit codes", "Tests pass/fail",
            "Evidence", "Time / tokens / cost", "Blocked actions", "Unresolved", "Decisions needed")
_TERMINAL = ("done", "failed", "cancelled", "budget_exceeded")
_REFUSED = ("denied", "blocked", "escalated")
_NON_RETRIABLE = ("ToolRefused", "ToolSafetyRefused", "ToolError", "ToolOutcomeUnknown")
_BUDGET_STATE = "BUDGET_EXCEEDED"          # WP-06: budget record state and mission-reason prefix
_BUDGET_REASON = re.compile(r"^BUDGET_EXCEEDED\b\s*:?\s*([A-Za-z_]+)?")
# WP-06 limit name -> (its key in usage()["limits"], the key of what was used)
_BUDGET_KEYS = {"wall_clock": ("wall_clock_s", "elapsed_s"), "steps": ("max_steps", "steps"),
                "retries": ("max_retries", "retries"), "tokens": ("max_tokens", "tokens"),
                "cost": ("max_cost_usd", "cost_usd")}
_FOOTER = re.compile(r"^Generated \d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC by `jarvis_platform\.report` "
                     r"\(clock time, not a record\)\.$")
_EXCERPT_LINES, _EXCERPT_COLS, _MAX_STAT_LINES = 25, 240, 100


@dataclass(frozen=True)
class Sources:
    """Where the records are. Paths default to the daemon's (JARVIS_DATA / JARVIS_AUDIT_DB).
    `store` / `audit` / `objection_log` / `usage` let an in-process caller pass live objects."""
    data_dir: Optional[str] = None
    missions_db: Optional[str] = None
    queue_db: Optional[str] = None
    audit_db: Optional[str] = None
    objections_dir: Optional[str] = None
    reports_dir: Optional[str] = None
    store: Any = None                 # a live MissionStore
    audit: Any = None                 # a live core.audit_log.AuditLog
    objection_log: Any = None         # a live core.objection.ObjectionLog
    usage: Optional[Callable[[str], Optional[dict]]] = None   # task_id -> usage dict

    def resolved(self) -> Dict[str, str]:
        p = _ev.default_paths(self.data_dir)
        return {"data": p["data"],
                "missions_db": self.missions_db or p["missions_db"],
                "queue_db": self.queue_db or p["queue_db"],
                "audit_db": self.audit_db or p["audit_db"],
                "objections_dir": self.objections_dir or p["objections_dir"],
                "reports_dir": self.reports_dir or os.path.join(p["data"], "reports")}


# ------------------------------------------------------------------ untrusted text
def _clean(x: Any, cap: int) -> str:
    s = x if isinstance(x, str) else ("" if x is None else str(x))
    # Pattern redaction of EVERY untrusted value the report prints (goal, reasons, objection text,
    # queue fields, ...), before any cut. Patterns only, no environment literals: the daemon that
    # renders and the CLI that verifies must produce the same text. Best-effort, not a guarantee.
    s = _red.redact_patterns(s) if s else s
    s = "".join(ch if ch.isprintable() else " " for ch in s)
    s = " ".join(s.split())
    return s if len(s) <= cap else s[:cap] + " ...(truncated)"


def code(x: Any, cap: int = 400) -> str:
    """Untrusted value as an inline code span: one line, no backticks, so it cannot start a line,
    close the span or be read as Markdown/HTML."""
    s = _clean(x, cap).replace("`", "'")
    return f"`{s}`" if s else "`(empty)`"


def prose(x: Any, cap: int = 600) -> str:
    """Untrusted prose (MODEL-EXPLAINED block only): escaped so it stays inert text."""
    s = _clean(x, cap).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\`*_\[\]|#])", r"\\\1", s)


def _excerpt(text: str) -> List[str]:
    """Stored output as an indented block: every line starts with '    | ', never with a tag."""
    lines = _red.redact_patterns(text).splitlines()[-_EXCERPT_LINES:]
    out = [""]
    for ln in lines:
        ln = "".join(ch if ch.isprintable() else " " for ch in ln.replace("\t", "    "))
        out.append("    | " + ln[:_EXCERPT_COLS])
    out.append("")
    return out


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def _utc(t: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(float(t))) + " UTC"
    except (TypeError, ValueError, OverflowError, OSError):
        return "unreadable timestamp"


def v(text: str) -> str:
    return f"- {VERIFIED} {text}"


def recorded(text: str) -> str:
    return f"- {RECORDED} {text}"


def is_verified_line(line: str) -> bool:
    s = line.strip()
    if s.startswith("- "):
        s = s[2:].lstrip()
    return s.startswith(VERIFIED)


# ------------------------------------------------------------------ collecting records
def _chain(audit: Any) -> Dict[str, str]:
    if audit is None:
        return {"status": "UNAVAILABLE", "reason": "audit log not found"}
    try:
        res = audit.verify_chain()
    except Exception as exc:
        return {"status": "UNAVAILABLE", "reason": f"verify_chain raised {type(exc).__name__}"}
    if isinstance(res, dict) and res.get("intact") is True:
        return {"status": "INTACT", "reason": ""}
    reason = str(res.get("reason", "")) if isinstance(res, dict) else "unreadable result"
    if reason.startswith(("audit verification unavailable", "state writer unavailable")):
        return {"status": "UNAVAILABLE", "reason": reason}
    return {"status": "BROKEN", "reason": reason or "verify_chain reported not intact"}


def _r1_row(row: Dict[str, Any], keys: Tuple[str, ...]) -> Dict[str, Any]:
    """One AUDIT_READ_BY_CORRELATION row in the shape the SQL path gives. The writer may replace
    an oversize `payload_json` or `reason` IN THE REPLY ONLY by a truncation object (F-4); it is
    kept as the `payload_truncated` / `reason_truncated` keys and the field becomes text that
    names it (the stored row is never modified)."""
    out = {k: row.get(k) for k in keys}
    p = out.get("payload_json")
    if isinstance(p, dict):
        out["payload_truncated"] = p
        out["payload_json"] = json.dumps(p, sort_keys=True)
    r = out.get("reason")
    if isinstance(r, dict):
        out["reason_truncated"] = r
        out["reason"] = (f"[reason truncated in the state writer's reply: {r.get('bytes')} bytes, "
                         f"sha256 {r.get('sha256')}]")
    return out


def _audit_rows(audit: Any, correlation_ids: List[str],
                truncated: Optional[List[str]] = None,
                unreadable: Optional[List[str]] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Rows per correlation id. `truncated` (when given) collects the ids whose R1 reply dropped
    rows from the end (`rows_truncated`); `unreadable` (when given) collects the ids whose R1
    read raised (REVIEW-C2 L-4: rendered NOT RECORDED, never as "no row")."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    if audit is None:
        return out
    keys = ("seq", "phase", "actor", "tool", "decision", "reason", "risk_tier", "payload_json")
    from jarvis_platform.r1_audit import is_r1_audit
    if is_r1_audit(audit):
        # F-093 R1 (CONTRACT-B6-R1 W6, F-4): AUDIT_READ_BY_CORRELATION, one id per call; a failed
        # id is skipped as before (and recorded as unreadable). Never `.conn` on the R1 audit
        # object.
        from jarvis_platform import r1_audit
        for cid in correlation_ids:
            try:
                rows, cut = r1_audit.read_by_correlation(audit, cid)
            except Exception:
                if unreadable is not None:
                    unreadable.append(cid)
                continue
            out[cid] = [_r1_row(r, keys) for r in rows if isinstance(r, dict)]
            if cut and truncated is not None:
                truncated.append(cid)
        return out
    for cid in correlation_ids:
        try:
            rows = audit.conn.execute(
                f"SELECT {','.join(keys)} FROM audit_log WHERE correlation_id=? ORDER BY seq",
                (cid,)).fetchall()
        except Exception:
            # JV-MNT-410: a failed legacy read takes the same unreadable path as a failed R1
            # read (rendered NOT RECORDED); it is never shown as "the audit log has no row".
            if unreadable is not None:
                unreadable.append(cid)
            continue
        out[cid] = [dict(zip(keys, r)) for r in rows]
    return out


def _audit_source(audit: Any) -> str:
    """Where audit rows are read from, for the wording of an unreadable-row line (JV-MNT-410):
    the state writer in R1 mode, the local audit log otherwise."""
    try:
        from jarvis_platform.r1_audit import is_r1_audit
        return "the state writer" if is_r1_audit(audit) else "the audit log"
    except Exception:
        return "the audit log"


def _readonly_audit(db_path: str) -> Any:
    """The kernel AuditLog over a READ-ONLY SQLite connection (URI mode=ro + query_only).

    A report tool must not write to the production audit DB: the stock constructor runs the schema
    script and switches the journal mode. This view skips both, reuses the kernel's own
    verify_chain() unchanged (no kernel file is modified) and refuses every append. verify_chain()
    still takes the writer's checkpoint lock, so it opens `<db>.checkpoint.lock` (creating that
    empty lock file if it is missing); without access to it the chain reads UNAVAILABLE."""
    from core.audit_log import AuditLog

    class ReadOnlyAuditLog(AuditLog):
        def __init__(self, path: str) -> None:      # deliberately NOT calling AuditLog.__init__
            self.db_path = path
            self.checkpoint_path = f"{path}.checkpoint"
            self._checkpoint_lock_path = f"{self.checkpoint_path}.lock"
            self._append_lock = threading.Lock()
            self._local = threading.local()
            self._connect()

        def _connect(self):
            c = _ev.open_readonly(self.db_path)
            self._local.conn = c
            return c

        def _append(self, **f: Any) -> str:
            raise PermissionError("read-only audit view: the report never writes audit rows")

    return ReadOnlyAuditLog(db_path)


def _open_audit(src: Sources, paths: Dict[str, str]) -> Tuple[Any, bool]:
    """(AuditLog or None, opened_here). Opened here = read-only; never falls back to read-write.

    F-093 R1 (CONTRACT-B6-R1 W5/W6/W22): in R1 mode the report reads through the state writer
    (`core.state_client.open_audit()`: AUDIT_VERIFY, AUDIT_READ_BY_CORRELATION), never a local
    view by path. R1 required without JARVIS_STATE (R1StateMissing) or an undetermined mode
    (R1Undetermined) raises: the report refuses rather than read an unregistered store."""
    if src.audit is not None:
        return src.audit, False
    from core import state_client
    if state_client.r1_required():
        audit = state_client.open_audit()
        if src.audit_db is None:
            paths["audit_db"] = audit.db_path
        return audit, True
    if not os.path.isfile(paths["audit_db"]):
        return None, False
    try:
        return _readonly_audit(paths["audit_db"]), True
    except Exception:
        return None, False


def _objections(src: Sources, paths: Dict[str, str], mission_id: Optional[str]) -> Dict[str, Any]:
    if not mission_id:
        return {"known": False, "why": "no mission"}
    log = src.objection_log
    if log is None:
        # JV-GOV-803: never construct ObjectionLog here (its constructor creates the directory,
        # sets WAL, and may replay a pending record). Read committed rows through a read-only view.
        if not os.path.isfile(os.path.join(paths["objections_dir"], _OBJ_DB)):
            return {"known": False, "why": "no objection log exists in the data directory"}
        return _objections_readonly(paths["objections_dir"], mission_id)
    try:
        items = log.history(mission_id=mission_id)
    except Exception as exc:
        return {"known": False, "why": f"objection log unreadable ({type(exc).__name__})"}
    return {"known": True, "items": [
        {"category": getattr(o.primary_category, "name", str(o.primary_category)),
         "evidence": o.evidence, "raised_at": o.raised_at, "correlation_id": o.correlation_id}
        for o in items]}


_OBJ_DB = "objections.sqlite3"
_OBJ_LOCK = "objections.checkpoint.lock"
_OBJECTION_LOCK_TIMEOUT = 5.0


class _ObjectionLogBusy(Exception):
    pass


def _lock_existing(path: str, timeout: float):
    """Take the objection writer's checkpoint lock WITHOUT creating the lock file (r+b; a missing
    file raises). Returns the open handle; the caller unlocks with _unlock."""
    handle = open(path, "r+b")
    deadline = time.monotonic() + timeout
    while True:
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except OSError:
            if time.monotonic() >= deadline:
                handle.close()
                raise _ObjectionLogBusy() from None
            time.sleep(0.01)


def _unlock(handle) -> None:
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


def _objections_readonly(directory: str, mission_id: str) -> Dict[str, Any]:
    """JV-GOV-803: committed objection rows for `mission_id`, read without writing anything in
    `directory`. Under the writer's own checkpoint lock (so no append is in progress), the database
    and any WAL file are COPIED to a private temporary directory and only the copy is opened: the
    source database is never checkpointed, no SQLite sidecar is created or modified in the source
    directory, and a pending (uncommitted) record is never replayed or shown. The row hash chain
    and the objection_head watermark of the copy are checked. Any failure is NOT RECORDED."""
    import shutil
    import sqlite3
    import tempfile
    from contextlib import closing
    db = os.path.join(directory, _OBJ_DB)
    try:
        from core.objection import _hash as _obj_hash
        handle = _lock_existing(os.path.join(directory, _OBJ_LOCK), _OBJECTION_LOCK_TIMEOUT)
    except _ObjectionLogBusy:
        return {"known": False, "why": "objection log busy (a writer holds its lock); no safe read"}
    except Exception as exc:
        return {"known": False, "why": f"objection log unreadable ({type(exc).__name__}); no safe read"}
    tmp = tempfile.mkdtemp(prefix="jarvis-report-objections-")
    try:
        try:
            copy = os.path.join(tmp, _OBJ_DB)
            shutil.copyfile(db, copy)
            if os.path.isfile(db + "-wal"):
                shutil.copyfile(db + "-wal", copy + "-wal")
        finally:
            _unlock(handle)
        with closing(sqlite3.connect(copy, isolation_level=None)) as conn:
            conn.row_factory = sqlite3.Row
            rows = [dict(r) for r in conn.execute("SELECT * FROM objections ORDER BY seq")]
            head = conn.execute("SELECT rows, tip FROM objection_head WHERE id=1").fetchone()
        previous = "0" * 64
        for row in rows:
            fields = {k: val for k, val in row.items() if k not in ("prev_hash", "row_hash")}
            if row["prev_hash"] != previous or row["row_hash"] != _obj_hash(previous, fields):
                return {"known": False, "why": "objection log unreadable (row hash chain broken)"}
            previous = row["row_hash"]
        if (head is None and rows) or (head is not None and tuple(head) != (len(rows), previous)):
            return {"known": False, "why": "objection log unreadable (watermark mismatch)"}
    except Exception as exc:
        return {"known": False, "why": f"objection log unreadable ({type(exc).__name__})"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"known": True, "items": [
        {"category": r["primary_category"], "evidence": r["evidence"], "raised_at": r["raised_at"],
         "correlation_id": r["correlation_id"]}
        for r in rows if r["mission_id"] == mission_id]}


def _has_budget_record(u: Any) -> bool:
    """A usage dict that holds something. WP-06's BudgetGuard.usage() answers for ANY task id: a
    task it has never seen comes back with state UNKNOWN and no model call."""
    if not isinstance(u, dict) or not u:
        return False
    return not (u.get("state") == "UNKNOWN" and not u.get("calls"))


def _usage(src: Sources, paths: Dict[str, str], task_ids: List[str]) -> Dict[str, Any]:
    """Budget usage for the task: `src.usage` when injected, else WP-06's read-only
    `jarvis_platform.budget.read_budget_record(task_id, <data>/platform_budget.db)`.

    Read-only (SQLite URI mode=ro): the budget store is never created, migrated or written by a
    report. The record is looked up by the task key first (the queue task id; see
    jarvis_platform.task_wiring), then by the other ids known for the task."""
    fn = src.usage
    if fn is None:
        try:
            import importlib   # resolved through sys.modules, like procs resolves the sandbox
            _budget = importlib.import_module("jarvis_platform.budget")
            _guard = importlib.import_module("jarvis_platform.budget.guard")
        except ImportError:
            return {"known": False, "why": "budget module not available"}
        db = os.path.join(paths["data"], str(getattr(_guard, "DB_FILE", "platform_budget.db")))
        if not os.path.isfile(db):
            return {"known": False, "why": "no budget database exists in the data directory"}

        def fn(tid: str) -> Optional[dict]:
            rec = dict(_budget.read_budget_record(tid, db))
            # "found" is the reader's own flag, not a stored value: it decides, it is not printed
            return rec if rec.pop("found", False) else None
    for tid in task_ids:
        try:
            u = fn(tid)
        except Exception as exc:
            return {"known": False, "why": f"budget usage unreadable ({type(exc).__name__})"}
        if _has_budget_record(u):
            return {"known": True, "task_id": tid, "usage": u}
    return {"known": False, "why": "no usage was recorded for this task"}


def collect(task_id: Any, sources: Optional[Sources] = None) -> Dict[str, Any]:
    """Every record the report uses, read fresh from the databases."""
    src = sources or Sources()
    paths = src.resolved()
    task_id = str(task_id)
    if src.store is not None:
        ev = _ev.task_evidence(task_id, store=src.store, queue_db=src.queue_db)
    else:
        ev = _ev.task_evidence(task_id, missions_db=paths["missions_db"], queue_db=paths["queue_db"])
    audit, opened = _open_audit(src, paths)
    cut: List[str] = []
    unreadable: List[str] = []
    source = _audit_source(audit)
    try:
        chain = _chain(audit)
        cids =[s["correlation_id"] for s in ev["steps"] if isinstance(s.get("correlation_id"), str)]
        rows = _audit_rows(audit, list(dict.fromkeys(cids)), cut, unreadable)
    finally:
        if opened:
            try:
                audit.close()
            except Exception:
                pass
    # the budget row is keyed by the queue task id when the daemon supplied one, else the mission id
    q = ev.get("queue") if isinstance(ev.get("queue"), dict) else {}
    ids = list(dict.fromkeys(str(x) for x in (task_id, ev.get("linked_task_id"), q.get("id"),
                                               ev.get("mission_id")) if x not in (None, "")))
    return {"task_id": task_id, "ev": ev, "chain": chain, "audit": rows,
            "audit_available": audit is not None, "audit_rows_truncated": cut,
            "audit_rows_unreadable": unreadable, "audit_source": source,
            "objections": _objections(src, paths, ev.get("mission_id")),
            "usage": _usage(src, paths, ids), "paths": paths,
            # JV-SEC-2321 / JV-SEC-1702: observed on this host now, through the kernel's one
            # host-detection helper. It is not a stored record.
            "host_boundary": _host_boundary()}


HOST_BOUNDARY_PREFIX = "HOST BOUNDARY, observed on this host when the report was made (not a record): "


_HOST_DETECTION_FAILED = {"host_root_boundary": "unknown", "enforced_against": "unknown",
                          "host_boundary_qualifier": "HOST BOUNDARY UNVERIFIED: host detection failed; treat "
                                                     "kill-switch and file-ownership enforcement as ADVISORY"}


def _host_boundary() -> Dict[str, Any]:
    try:
        return dict(_host.host_boundary_report())
    except Exception:  # noqa: BLE001 - a report must still render; say the boundary is unknown
        return dict(_HOST_DETECTION_FAILED)


def _known_host_lines() -> frozenset:
    """REVIEW-M1-candidates F-2: the exact host-boundary lines this renderer can emit (one per known
    qualifier). Only these are exempt from comparison, like the exact `Generated ...` footer."""
    hosts = [{"host_root_boundary": b, "host_boundary_qualifier": q}
             for b, q in getattr(_host, "_HOST_QUALIFIER", {}).items() if q]
    hosts.append(_HOST_DETECTION_FAILED)
    return frozenset(_host_boundary_lines({"host_boundary": h})[0].rstrip() for h in hosts)


def _host_boundary_lines(rec: Dict[str, Any]) -> List[str]:
    """Header lines for a host whose root is reachable from outside the Linux accounts (WSL2, or
    unreadable host data). Nothing on plain Linux or off Linux."""
    host = rec.get("host_boundary") or {}
    qualifier = host.get("host_boundary_qualifier")
    if not qualifier:
        return []
    return [f"**{HOST_BOUNDARY_PREFIX}{code(host.get('host_root_boundary'), 60)}.** "
            f"{prose(qualifier, 400)}. This applies to the kill switch (HALT), the scope guard and "
            "the audit log's file ownership on this host.", ""]


# ------------------------------------------------------------------ derived values
def _evd(step: Dict[str, Any]) -> Dict[str, Any]:
    e = step.get("evidence")
    return e if isinstance(e, dict) else {}


def _label(step: Dict[str, Any]) -> str:
    return f"step {step.get('idx')} {code(step.get('step_id'), 80)} (row {step.get('seq')})"


def _command_text(step: Dict[str, Any]) -> str:
    e = _evd(step)
    cmd = e.get("command")
    parts = [f"action {code(e.get('action'), 80)}"] if e.get("action") else ["action not recorded"]
    if isinstance(cmd, list) and cmd:
        parts.append(f"command {code(' '.join(_red.redact_argv([str(c) for c in cmd], env=False)), 500)}")
    return ", ".join(parts)


def _budget_record(usage: Any) -> Dict[str, Any]:
    """The usage dict out of rec["usage"] (or a bare usage dict); {} when there is none."""
    if isinstance(usage, dict) and "known" in usage:
        usage = usage.get("usage") if usage.get("known") else None
    return usage if isinstance(usage, dict) else {}


def final_state(mission: Optional[Dict[str, Any]], usage: Any = None) -> str:
    """The word the top line uses for the mission's final state.

    BUDGET_EXCEEDED comes from structured values only: the mission state `budget_exceeded`, or a
    FAILED mission whose reason STARTS with `BUDGET_EXCEEDED` (the prefix WP-06 writes) or whose
    budget record is in state BUDGET_EXCEEDED. Free text elsewhere in a reason (which can quote a
    tool's error) never selects it."""
    if not mission:
        return "NO RECORD"
    state = str(mission.get("state") or "").lower()
    reason = str(mission.get("reason") or "")
    budget_hit = _budget_record(usage).get("state") == _BUDGET_STATE
    if state == "budget_exceeded" or (state == "failed" and (_BUDGET_REASON.match(reason) or budget_hit)):
        return _BUDGET_STATE
    if state not in _TERMINAL:
        return f"{state.upper() or 'UNKNOWN'} (NOT FINAL)"
    return state.upper()


def _budget_limit_lines(rec: Dict[str, Any]) -> List[str]:
    """Which limit stopped a BUDGET_EXCEEDED task: from the budget record, never from free text."""
    u = _budget_record(rec["usage"])
    m = _BUDGET_REASON.match(str(rec["ev"]["mission"].get("reason") or ""))
    named = m.group(1) if m and m.group(1) else None
    if u.get("state") != _BUDGET_STATE:
        why = (f"the budget record is in state {code(u.get('state'), 40)}" if u
               else f"no budget record ({rec['usage'].get('why')})")
        return [f"- {NOT_RECORDED} budget limit that stopped the task: {why}; the mission reason names "
                f"{code(named or 'no limit', 40)}"]
    limit = str(u.get("exceeded_limit") or "")
    text = f"budget limit that stopped the task, from the budget record: {code(limit or 'not named', 40)}"
    keys, limits = _BUDGET_KEYS.get(limit), u.get("limits")
    if keys and isinstance(limits, dict) and keys[0] in limits:
        text += f"; limit {code(keys[0], 40)} = {code(limits.get(keys[0]), 40)}, used {code(u.get(keys[1]), 40)}"
    out = [v(text)]
    if named and limit and named != limit:
        out.append(v(f"RECORD INCONSISTENCY: the mission reason names limit {code(named, 40)} but the "
                     f"budget record names {code(limit, 40)}"))
    return out


def _error_class(step: Dict[str, Any]) -> str:
    err = _evd(step).get("error")
    return err.split(":", 1)[0].strip() if isinstance(err, str) else ""


def _outcome_row(rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    outs = [r for r in rows if r.get("phase") == "outcome"]
    return outs[-1] if outs else None


def _audit_returncode(row: Dict[str, Any]) -> Optional[int]:
    payload = _ev._loads(row.get("payload_json"))
    result = payload.get("result") if isinstance(payload, dict) else None
    rc = result.get("returncode") if isinstance(result, dict) else None
    if isinstance(rc, int) and not isinstance(rc, bool):
        return rc
    m = re.search(r"\breturncode=(-?\d+)\b", str(row.get("reason") or ""))
    return int(m.group(1)) if m else None


def cross_checks(rec: Dict[str, Any]) -> List[str]:
    """Inconsistencies between the missions DB and the kernel audit log (two independent stores).

    A correlation id is derived from (mission id, step id), so two attempts of one step id (a
    revision plan that reuses "s1") share it. Rows are therefore paired in order: the k-th step row
    that RAN (dispatched / failed) under a correlation id with the k-th audit OUTCOME row (and the
    k-th INTENT row) for that id, by seq. Rows that did not run (denied, blocked, escalated,
    skipped) wrote no OUTCOME and are not paired. If the counts differ, that is reported as one
    inconsistency and no pairing is guessed."""
    out: List[str] = []
    if not rec["audit_available"]:
        return out
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for s in rec["ev"]["steps"]:
        if isinstance(s.get("correlation_id"), str):
            groups.setdefault(s["correlation_id"], []).append(s)

    def where(s: Dict[str, Any]) -> str:
        return f"step {s.get('idx')} (row {s.get('seq')})"

    cut = set(rec.get("audit_rows_truncated") or ())
    unreadable = set(rec.get("audit_rows_unreadable") or ())
    for cid, group in groups.items():
        if cid in cut:      # R1 reply dropped rows (F-4): no pairing is guessed (see Unresolved)
            continue
        if cid in unreadable:   # R1 read failed (REVIEW-C2 L-4): nothing to pair (see Unresolved)
            continue
        rows = rec["audit"].get(cid, [])
        ran = [s for s in group if str(s.get("status") or "") in ("dispatched", "failed")]
        outs = [r for r in rows if r.get("phase") == "outcome"]
        intents = [r for r in rows if r.get("phase") == "intent"]
        if not rows:
            out += [f"{where(s)}: mission_steps says {s.get('status')} but the audit log has no row for "
                    f"its correlation id {cid}" for s in ran]
            continue
        if not outs:
            out += [f"{where(s)}: mission_steps says {s.get('status')} but the audit log has no OUTCOME row"
                    for s in ran]
        elif len(ran) != len(outs):
            out.append(f"correlation id {cid}: mission_steps has {len(ran)} step row(s) that ran "
                       f"({', '.join(where(s) for s in ran) or 'none'}) but the audit log has "
                       f"{len(outs)} OUTCOME row(s) (seq {', '.join(str(r.get('seq')) for r in outs)})")
        else:
            for s, outcome in zip(ran, outs):
                status = str(s.get("status") or "")
                want = {"dispatched": "ok", "failed": "error"}.get(status)
                if want and outcome.get("decision") != want:
                    out.append(f"{where(s)}: mission_steps status is {status} but the audit OUTCOME row "
                               f"(seq {outcome.get('seq')}) says {outcome.get('decision')}")
                arc = _audit_returncode(outcome)
                if arc is not None and s.get("returncode") != arc:
                    out.append(f"{where(s)}: exit code in mission_steps is {s.get('returncode')} but the "
                               f"audit OUTCOME row (seq {outcome.get('seq')}) says {arc}")
        if len(intents) == len(ran):
            for s, intent in zip(ran, intents):
                action = _evd(s).get("action")
                if action and intent.get("tool") and intent["tool"] != action:
                    out.append(f"{where(s)}: evidence action is {action} but the audit INTENT row "
                               f"(seq {intent.get('seq')}) says {intent['tool']}")
    return out


def _patch_state(diff: Dict[str, Any]) -> str:
    path, want = diff.get("patch_path"), diff.get("patch_sha256")
    if not path:
        return "no patch path was recorded"
    if not os.path.isfile(path):
        return "MISSING on disk now"
    if not want:
        return "present on disk; no sha256 was recorded at capture, so it cannot be checked"
    return ("present on disk and matches the sha256 recorded at capture"
            if _ev._sha256_file(path) == want else "present on disk but DOES NOT MATCH the recorded sha256")


# ------------------------------------------------------------------ sections
def _s_request(rec, L):
    ev, m = rec["ev"], rec["ev"]["mission"]
    L.append(v(f"task id {code(rec['task_id'], 120)}; mission id {code(ev['mission_id'], 120)}"))
    if len(ev["mission_ids"]) > 1:
        L.append(v("earlier missions recorded for this task (this report covers the newest): "
                   + ", ".join(code(x, 120) for x in ev["mission_ids"][:-1])))
    L.append(v(f"request as recorded: {code(m.get('goal'), 2000)}"))
    q = ev.get("queue")
    if isinstance(q, dict):
        bits = [f"state {code(q.get('state'), 40)}"]
        for key in ("actor", "repo", "budget_json", "priority"):
            if q.get(key) not in (None, ""):
                bits.append(f"{key} {code(q.get(key), 300)}")
        L.append(v(f"queue row {code(q.get('id'), 40)}: " + ", ".join(bits)))
    L.append(v(f"mission created {_utc(m.get('created_at'))}; last record update {_utc(m.get('updated_at'))}; "
               f"plan revisions after a failed step: {code(m.get('retries'), 20)}"))


def _s_investigated(rec, L):
    m = rec["ev"]["mission"]
    low = [s for s in rec["ev"]["steps"] if s.get("status") == "dispatched"
           and isinstance(_evd(s).get("risk_tier"), int) and _evd(s)["risk_tier"] <= 1]
    L.append("Steps that ran at risk tier 0-1 (the low-risk tiers: reads and checks).")
    L.append("")
    for s in low:
        L.append(v(f"{_label(s)}: {_command_text(s)}, tier {_evd(s)['risk_tier']}"))
    if not low:
        L.append(v("no tier 0-1 step ran"))
    plan = m.get("plan") if isinstance(m.get("plan"), dict) else {}
    described = [(st.get("step_id"), st.get("description")) for st in (plan.get("steps") or [])
                 if isinstance(st, dict) and isinstance(st.get("description"), str) and st["description"].strip()]
    L.append("")
    L.append(f"> **{MODEL_EXPLAINED}** (the planner's own words about its latest plan; NOT checked "
             "against any record, do not rely on it)")
    L.append(">")
    for sid, desc in described[:40]:
        L.append(f"> - step {prose(sid, 80)}: {prose(desc)}")
    if not described:
        L.append("> - (the plan carries no step descriptions)")


def _fp_side(x: Any) -> str:
    if not isinstance(x, dict) or not x.get("digest"):
        why = x.get("detail") if isinstance(x, dict) else None
        return f"UNAVAILABLE ({code(why or 'not recorded', 200)})"
    st = x.get("status")
    return code(x["digest"], 80) + ("" if st == "complete" else " (INCOMPLETE: some files compared "
                                                                "by size and time only)")


def _fingerprint_line(d: Dict[str, Any], L) -> None:
    """JV-ARCH-615: the user repository's before / after fingerprint digests."""
    fp = d.get("fingerprint")
    if not isinstance(fp, dict):
        L.append(v("user repository fingerprint: NOT RECORDED for this task"))
        return
    pair = f"before {_fp_side(fp.get('before'))}, after {_fp_side(fp.get('after'))}"
    if fp.get("match") is True and fp.get("verified") is True:
        L.append(v(f"user repository untouched: fingerprints MATCH ({pair})"))
    elif fp.get("match") is True:
        L.append(v(f"user repository fingerprints match but the capture was INCOMPLETE ({pair})"))
    elif fp.get("match") is False:
        L.append(v(f"user repository fingerprint MISMATCH: the repository changed during the task "
                   f"({pair})"))
    else:
        L.append(v(f"user repository fingerprint NOT VERIFIED: a capture is unavailable ({pair})"))


def _s_changes(rec, L):
    d = rec["ev"]["diff"]
    if not isinstance(d, dict):
        L.append(v("no diff was recorded for this task (the mission ran without a task workspace)"))
        return
    _fingerprint_line(d, L)
    if d.get("captured") is not True:
        L.append(v(f"the diff was NOT captured: {code(d.get('reason'), 300)}"))
        return
    L.append(v(f"diff captured at mission end: branch {code(d.get('branch'), 200)}, base commit "
               f"{code(d.get('base_commit'), 80)}, head {code(d.get('head'), 80)}"))
    stat = [ln.rstrip() for ln in str(d.get("stat") or "").splitlines() if ln.strip()]
    if not stat:
        L.append(v("diff stat: empty (no file changed)"))
    else:
        L.append(v(f"diff stat summary: {code(stat[-1], 300)}"))
        for ln in stat[:-1][:_MAX_STAT_LINES]:
            L.append(v(f"changed: {code(ln, 300)}"))
        if len(stat) - 1 > _MAX_STAT_LINES:
            L.append(v(f"{len(stat) - 1 - _MAX_STAT_LINES} more changed-file line(s) are in the patch"))
    L.append(v(f"patch file: {code(d.get('patch_path'), 500)} (sha256 at capture "
               f"{code(d.get('patch_sha256') or 'not recorded', 80)}); {_patch_state(d)}"))


def _exit_text(s: Dict[str, Any]) -> str:
    status, e = str(s.get("status") or ""), _evd(s)
    if status in _REFUSED or status == "skipped":
        return "NOT RUN in this attempt" if status != "skipped" else "not re-run (already completed earlier)"
    if e.get("timed_out") is True:
        return "TIMED OUT (no exit code)"
    if s.get("returncode") is None:
        return "exit code not recorded (the tool returned none)"
    return f"exit code `{s['returncode']}`"


def _s_commands(rec, L):
    steps = rec["ev"]["steps"]
    if not steps:
        L.append(v("no step was recorded (the mission ended before any step ran)"))
        return
    for s in steps:
        status = str(s.get("status") or "")
        if s.get("evidence") is None and s.get("correlation_id") is None:
            L.append(v(f"{_label(s)} [{status.upper()}]: this row predates evidence capture; no "
                       "command or exit code is recorded"))
            continue
        L.append(v(f"{_label(s)} [{status.upper()}]: {_command_text(s)}; {_exit_text(s)}"))
        if _evd(s).get("sandbox_attested") is False:
            # REVIEW-safety N8: a tool `ok` without the runner's attestation is not a success
            L.append(v(f"{_label(s)}: the sandbox runner did NOT attest a sandboxed run for this "
                       "step (e.g. a server still starting); it is not counted as a successful "
                       "sandboxed run"))
        if status != "failed" and status not in _REFUSED:
            continue
        if _evd(s).get("error"):
            L.append(v(f"{_label(s)} recorded error: {code(_evd(s)['error'], 500)}"))
        elif s.get("reason"):
            L.append(v(f"{_label(s)} recorded reason: {code(s['reason'], 500)}"))
        for name in ("stderr_tail", "stdout_tail"):
            t = s.get(name)
            if isinstance(t, str) and t.strip():
                L.append(v(f"{_label(s)} stored {name.split('_')[0]} tail ({len(t.encode('utf-8', 'replace'))} "
                           f"bytes, sha256 {code(_sha(t), 64)}; secrets redacted best-effort); its last "
                           "lines:"))
                L.extend(_excerpt(t))


def _test_steps(rec) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    return [(s, _evd(s)["tests"]) for s in rec["ev"]["steps"] if isinstance(_evd(s).get("tests"), dict)]


_SELF_REPORTED = "self-reported by the test run (not verified)"


def _s_tests(rec, L):
    runs = _test_steps(rec)
    if not runs:
        L.append(v("no test run was recorded for this task"))
        return
    for s, t in runs:
        if t.get("parsed") is not True:
            L.append(v(f"{_label(s)}: a test command ran but its summary could not be parsed; {_exit_text(s)}"))
            continue
        # JV-SEC-405: counts, failing ids and the verdict come from output the code under test
        # controls (a conftest.py can print "5 passed" and force exit 0): RECORDED, self-reported.
        L.append(recorded(f"{_label(s)} test run: {int(t.get('passed', 0))} passed, {int(t.get('failed', 0))} "
                          f"failed, {int(t.get('errors', 0))} errors, {int(t.get('skipped', 0))} skipped; "
                          f"{_exit_text(s)}; pytest summary as printed by the test run "
                          f"{code(t.get('summary_line'), 300)}; {_SELF_REPORTED}"))
        for tid in (t.get("failed_ids") or []):
            L.append(recorded(f"{_label(s)} failing test: {code(tid, 300)}; {_SELF_REPORTED}"))
        total = t.get("failed_ids_total")
        if isinstance(total, int) and total > len(t.get("failed_ids") or []):
            L.append(recorded(f"{_label(s)}: {total - len(t['failed_ids'])} more failing test id(s) were not "
                              f"stored; {_SELF_REPORTED}"))
    s, t = runs[-1]
    if t.get("parsed") is True:
        bad = int(t.get("failed", 0)) + int(t.get("errors", 0))
        rc = s.get("returncode")
        # REVIEW-features N3: a missing exit code is NOT RECORDED, never "tests passed"
        L.append(recorded(f"last recorded test run ({_label(s)}), {_SELF_REPORTED}: " + (
            f"TESTS FAILED ({bad} failed or errored)" if bad or rc not in (0, None)
            else "test result NOT RECORDED (no exit code was recorded; not counted as passed)"
            if rc is None else "tests passed")))


def _s_evidence(rec, L):
    p = rec["paths"]
    L.append(f"Record locations: missions DB {code(p['missions_db'], 500)}; audit DB "
             f"{code(p['audit_db'], 500)}. Join key: `mission_steps.correlation_id` = "
             "`audit_log.correlation_id`.")
    L.append("")
    if not rec["audit_available"]:
        L.append(f"- {NOT_RECORDED} audit rows: the audit log could not be opened, so no audit "
                 "sequence number is shown")
    for s in rec["ev"]["steps"]:
        cid = s.get("correlation_id")
        if not isinstance(cid, str):
            L.append(v(f"{_label(s)}: no correlation id is recorded on this step row"))
            continue
        rows = rec["audit"].get(cid, [])
        if not rec["audit_available"]:
            L.append(v(f"{_label(s)}: correlation id {code(cid, 80)}"))
        elif rows:
            seqs = ", ".join(f"{r['seq']} ({r['phase']}" + (f": {r['decision']}" if r.get("decision") else "") + ")"
                             for r in rows)
            L.append(v(f"{_label(s)}: correlation id {code(cid, 80)}; audit seqs {seqs}"))
            for r in rows:
                for field in ("payload", "reason"):
                    t = r.get(f"{field}_truncated")
                    if isinstance(t, dict):
                        L.append(v(f"{_label(s)}: audit seq {code(r.get('seq'), 20)} {field} is shown "
                                   f"truncated by the state writer's reply budget ({code(t.get('bytes'), 20)} "
                                   f"bytes stored, sha256 {code(t.get('sha256'), 64)}); the stored row is "
                                   "unchanged"))
        truncated_ids = rec.get("audit_rows_truncated") or ()
        unreadable_ids = rec.get("audit_rows_unreadable") or ()
        if cid in unreadable_ids:
            # REVIEW-C2 L-4: a failed read is not evidence of "no row"
            L.append(f"- {NOT_RECORDED} {_label(s)}: the audit rows for correlation id "
                     f"{code(cid, 80)} could not be read from "
                     f"{rec.get('audit_source') or 'the state writer'}; they are not shown")
        elif rec["audit_available"] and not rows and cid not in truncated_ids:
            L.append(v(f"{_label(s)}: correlation id {code(cid, 80)}; the audit log has no row for it"))
        if cid in truncated_ids:
            L.append(f"- {NOT_RECORDED} {_label(s)}: further audit rows for correlation id {code(cid, 80)} "
                     "were cut from the state writer's reply (reply budget); they are not shown")
    if not rec["ev"]["steps"]:
        L.append(v("no step rows, so no audit rows are linked"))


def _s_cost(rec, L):
    m = rec["ev"]["mission"]
    try:
        wall = f"{float(m['updated_at']) - float(m['created_at']):.1f} s"
    except (TypeError, ValueError, KeyError):
        wall = "unreadable"
    L.append(v(f"wall-clock time from mission creation to its last record update: {wall}"))
    L.append(v(f"step rows recorded: {len(rec['ev']['steps'])}"))
    try:   # JV-MNT-411: a configured price table that could not be used is named here
        from jarvis_platform.budget.usage import price_table_status
        pts = price_table_status()
    except Exception as exc:   # noqa: BLE001
        pts = {"fallback": True, "error": f"price table status unavailable: {type(exc).__name__}"}
    if pts.get("fallback"):
        L.append(f"- WARNING: cost estimates use the built-in prices: the configured price table "
                 f"is unusable ({code(pts.get('error'), 200)})")
    u = rec["usage"]
    if not u.get("known"):
        L.append(f"- {NOT_RECORDED} tokens and cost: not recorded ({u.get('why')})")
        return
    L.append(v(f"budget record read for id {code(u.get('task_id'), 120)}"))
    for key in sorted(u["usage"]):
        val = u["usage"][key]
        if key == "rows" and isinstance(val, list):      # per-call rows stay in the budget DB
            L.append(v(f"budget usage {code(key, 80)}: {len(val)} model-call row(s) in the budget records"))
        elif isinstance(val, (str, int, float, bool)) or val is None:
            L.append(v(f"budget usage {code(key, 80)}: {code(val, 200)}"))
        else:
            L.append(v(f"budget usage {code(key, 80)}: {code(json.dumps(val, sort_keys=True, default=str), 600)}"))
    missing = u["usage"].get("calls_without_cost")
    if isinstance(missing, int) and not isinstance(missing, bool) and missing > 0:
        L.append(v(f"the recorded cost leaves out {missing} model call(s) that had no configured price"))


def _deny_gate(s: Dict[str, Any]) -> str:
    g = s.get("gates")
    if isinstance(g, dict):
        for name, r in g.items():
            if isinstance(r, dict) and r.get("result") == "deny":
                return str(name)
    return "not recorded"


def _s_blocked(rec, L):
    n = 0
    for s in rec["ev"]["steps"]:
        status = str(s.get("status") or "")
        if status in _REFUSED:
            n += 1
            L.append(v(f"{_label(s)} [{status.upper()}] by gate {code(_deny_gate(s), 40)}; {_command_text(s)}; "
                       f"reason: {code(s.get('reason'), 500)}; it was not run"))
        elif status == "failed" and _error_class(s) in _NON_RETRIABLE and _error_class(s) != "ToolOutcomeUnknown":
            n += 1
            L.append(v(f"{_label(s)} REFUSED at dispatch (final, not retried); {_command_text(s)}; "
                       f"error: {code(_evd(s).get('error'), 500)}"))
    if not n:
        L.append(v("no step was refused by a gate or at dispatch"))
    o = rec["objections"]
    if not o.get("known"):
        L.append(f"- {NOT_RECORDED} objections: {o.get('why')}")
    elif not o["items"]:
        # JV-GOV-803: the objection log is jarvis-writable evidence: RECORDED, not VERIFIED
        L.append(recorded("the objection log holds no objection for this mission"))
    else:
        for it in o["items"]:
            L.append(recorded(f"objection [{code(it['category'], 60)}] raised {_utc(it['raised_at'])}: "
                              f"{code(it['evidence'], 600)}"))


def _s_unresolved(rec, L, checks):
    ev, m, start = rec["ev"], rec["ev"]["mission"], len(L)
    fs = final_state(m, rec["usage"])
    if fs != "DONE":
        L.append(v(f"the mission did not complete: {fs}; recorded reason: {code(m.get('reason'), 600)}"))
    if rec["chain"]["status"] != "INTACT":
        L.append(v(f"the audit chain is {rec['chain']['status']}: {code(rec['chain']['reason'], 300)}"))
    for s in ev["steps"]:
        status = str(s.get("status") or "")
        if status == "failed" and _error_class(s) == "ToolOutcomeUnknown":
            L.append(v(f"{_label(s)}: OUTCOME UNKNOWN, its side effect may have happened; check by hand "
                       "before any retry"))
        elif status == "failed":
            L.append(v(f"{_label(s)} failed; {_exit_text(s)}"))
        elif status == "escalated":
            L.append(v(f"{_label(s)} was escalated to a human and is undecided"))
        cid = s.get("correlation_id")
        rows = rec["audit"].get(cid, []) if isinstance(cid, str) else []
        if any(r.get("phase") == "intent" for r in rows) and _outcome_row(rows) is None:
            L.append(v(f"{_label(s)}: the audit log has an INTENT row and no OUTCOME row (interrupted "
                       "mid-action); what the step did is UNKNOWN"))
        if _evd(s).get("evidence_error"):
            L.append(v(f"{_label(s)}: evidence could not be built ({code(_evd(s)['evidence_error'], 80)})"))
    runs = _test_steps(rec)
    if runs and runs[-1][1].get("parsed") is True:
        t = runs[-1][1]
        if int(t.get("failed", 0)) + int(t.get("errors", 0)):
            L.append(recorded(f"the last recorded test run has {int(t.get('failed', 0))} failing and "
                              f"{int(t.get('errors', 0))} errored test(s); {_SELF_REPORTED}"))
    plan = m.get("plan") if isinstance(m.get("plan"), dict) else {}
    ran = {str(s.get("step_id")) for s in ev["steps"]}
    for i, st in enumerate(plan.get("steps") or []):
        sid = str(st.get("step_id") or f"step-{i}") if isinstance(st, dict) else f"step-{i}"
        if sid not in ran:
            L.append(v(f"planned step {code(sid, 80)} has no step row: it was never run"))
    d = ev["diff"]
    if isinstance(d, dict) and d.get("captured") is not True:
        L.append(v(f"the final diff was not captured: {code(d.get('reason'), 300)}"))
    for c in checks:
        L.append(v(f"RECORD INCONSISTENCY: {code(c, 600)}"))
    for cid in rec.get("audit_rows_truncated") or ():
        L.append(v(f"the audit rows for correlation id {code(cid, 80)} could not all be read (the state "
                   "writer's reply was cut short); they were not cross-checked against mission_steps"))
    for cid in rec.get("audit_rows_unreadable") or ():
        L.append(v(f"the audit rows for correlation id {code(cid, 80)} could not be read from "
                   f"{rec.get('audit_source') or 'the state writer'}; they were not cross-checked "
                   "against mission_steps"))
    if len(L) == start:
        L.append(v("nothing unresolved was found in the records"))


def _s_decisions(rec, L, checks):
    ev, m = rec["ev"], rec["ev"]["mission"]
    fs = final_state(m, rec["usage"])
    L.append("Derived by fixed rules from the records above (not written by a model).")
    L.append("")
    start = len(L)
    for s in ev["steps"]:
        if s.get("status") == "denied" and "approval" in str(s.get("reason") or ""):
            L.append(v(f"DECIDE: approve or reject {_label(s)} ({_command_text(s)}). It needs explicit "
                       "human approval and was not run"))
        if s.get("status") == "escalated":
            L.append(v(f"DECIDE: inspect {_label(s)} by hand; JARVIS will not guess its state"))
        if s.get("status") == "failed" and _error_class(s) == "ToolOutcomeUnknown":
            L.append(v(f"DECIDE: check the side effect of {_label(s)} before allowing any retry"))
    d = ev["diff"]
    if isinstance(d, dict) and d.get("captured") is True and str(d.get("stat") or "").strip():
        L.append(v(f"DECIDE: review the patch {code(d.get('patch_path'), 500)} and merge or discard it. "
                   "JARVIS does not merge"))
    if fs == "BUDGET_EXCEEDED":
        L.append(v("DECIDE: the task stopped at its budget. Raise the budget and resubmit, or drop it"))
    elif fs == "FAILED":
        L.append(v("DECIDE: the task FAILED. Retry it, change the request, or drop it"))
    elif fs not in ("DONE", "CANCELLED"):
        L.append(v(f"DECIDE: the mission is not in a final state ({fs}); check the daemon"))
    if rec["chain"]["status"] != "INTACT" or checks:
        L.append(v("DECIDE: the records are not consistent (see Unresolved). Investigate before trusting "
                   "this report"))
    if len(L) == start:
        L.append(v("no decision is required by the report rules"))


# ------------------------------------------------------------------ render / verify
def render_records(rec: Dict[str, Any], now: Optional[float] = None) -> str:
    """Markdown for already-collected records (pure: reads nothing but the patch file state)."""
    ev, chain = rec["ev"], rec["chain"]
    m = ev["mission"]
    fs = final_state(m, rec["usage"])
    L: List[str] = [f"{VERIFIED} AUDIT CHAIN: {chain['status']} | FINAL MISSION STATE: {fs}", "",
                    f"# Morning Report: task {code(rec['task_id'], 120)}", ""]
    L += _host_boundary_lines(rec)
    if chain["status"] != "INTACT":
        L += [f"**The audit chain is {chain['status']} ({_clean(chain['reason'], 200).replace('*', '')}). "
              "Audit-derived lines below are NOT trustworthy until this is resolved.**", ""]
    if not m:
        why = ev.get("error") or "no mission is recorded for this task id"
        L += [v(f"no record found for task {code(rec['task_id'], 120)}: {code(why, 200)}"), "",
              "Nothing can be reported: there are no records to report from.", ""]
        return "\n".join(L) + "\n"
    if fs == "FAILED":
        L += ["**This task FAILED.** Nothing in this report means it succeeded.", ""]
    elif fs == "BUDGET_EXCEEDED":
        L += ["**This task stopped with BUDGET_EXCEEDED.** It did not finish.", ""]
        L += _budget_limit_lines(rec) + [""]
    elif fs == "CANCELLED":
        L += ["**This task was CANCELLED.** It did not finish.", ""]
    elif fs != "DONE":
        L += [f"**This task is not finished: {fs}.**", ""]
    L += [v(f"recorded final reason: {code(m.get('reason'), 600)}"), "",
          f"Lines tagged {VERIFIED} are renderings of stored records; the whole report can be re-checked "
          f"with `python -m jarvis_platform.report <task_id> --verify`. Untrusted text shown here is "
          f"pattern-redacted (best-effort, not a guarantee). {MODEL_EXPLAINED} blocks are the "
          f"planner's own words and are not checked. {NOT_RECORDED} means no record holds the value.", ""]
    checks = cross_checks(rec)
    builders = (_s_request, _s_investigated, _s_changes, _s_commands, _s_tests, _s_evidence, _s_cost,
                _s_blocked, lambda r, out: _s_unresolved(r, out, checks),
                lambda r, out: _s_decisions(r, out, checks))
    for n, (title, build) in enumerate(zip(SECTIONS, builders), 1):
        L += [f"## {n}. {title}", ""]
        build(rec, L)
        L.append("")
    L.append(f"Generated {_utc(time.time() if now is None else now)} by `jarvis_platform.report` "
             "(clock time, not a record).")
    return "\n".join(L) + "\n"


def _safe_name(task_id: str) -> str:
    return "task-" + (re.sub(r"[^A-Za-z0-9_.\-]", "_", task_id)[:80] or "unnamed") + ".md"


def saved_path(task_id: Any, sources: Optional[Sources] = None) -> str:
    return os.path.join((sources or Sources()).resolved()["reports_dir"], _safe_name(str(task_id)))


def render(task_id: Any, *, sources: Optional[Sources] = None, save: bool = True) -> str:
    """The Morning Report for a task, as Markdown. With save=True (default) a copy is kept at
    `<JARVIS_DATA>/reports/task-<id>.md` so verify(task_id) can compare it with the records later
    (best-effort: an unwritable data directory does not stop the report)."""
    text = render_records(collect(task_id, sources))
    if save:
        _save(task_id, sources, text)
    return text


def _save(task_id: Any, sources: Optional[Sources], text: str) -> bool:
    try:
        path = saved_path(task_id, sources)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return True
    except OSError:
        return False


def _comparable(text: str) -> List[str]:
    """The lines verify() compares: every non-blank line, trailing space dropped. Only the
    `Generated <clock time> ...` footer is normalised (it is clock time, not a record)."""
    out, host_lines = [], _known_host_lines()
    for ln in text.splitlines():
        ln = ln.rstrip()
        if ln:
            if ln in host_lines:
                continue        # an exact host line is observed on the rendering host, not a record;
                                # verify() still checks its count and presence. Anything else is compared.
            out.append("Generated <clock time>" if _FOOTER.match(ln) else ln)
    return out


def verify(task_id: Any, *, sources: Optional[Sources] = None, report: Optional[str] = None) -> List[str]:
    """Re-derive the WHOLE report from the databases; return the mismatches ([] = all match).

    Compared against `report` (the report text) or, by default, the copy render() saved. Every
    non-blank line is compared, not only the VERIFIED ones: the first line, the plain-language
    banner (FAILED / BUDGET_EXCEEDED / CANCELLED), NOT RECORDED lines, the MODEL-EXPLAINED block,
    headings and output excerpts. Only the `Generated ...` footer's clock time is ignored. Also
    returned: disagreements between the missions DB and the audit log, and a non-intact audit
    chain. No saved report and no `report` argument is itself a mismatch (nothing was checked)."""
    rec = collect(task_id, sources)
    out: List[str] = []
    if report is None:
        try:
            with open(saved_path(task_id, sources), encoding="utf-8") as f:
                report = f.read()
        except OSError:
            out.append(f"no saved report for task {task_id}: nothing to compare (render it first)")
    if report is not None:
        fresh_text = render_records(rec)
        fresh, saved = _comparable(fresh_text), _comparable(report)
        # F-2: the exempt host line may appear at most once, and the line this host renders now
        # must be in the report (a deleted qualifier is a mismatch). A report rendered on WSL2 and
        # re-checked on a host that renders no host line is still accepted.
        known = _known_host_lines()
        saved_host = [ln.rstrip() for ln in report.splitlines() if ln.rstrip() in known]
        if len(saved_host) > 1:
            out.append(f"the report has {len(saved_host)} HOST BOUNDARY lines (at most one is rendered)")
        for ln in (ln.rstrip() for ln in fresh_text.splitlines() if ln.rstrip() in known):
            if ln not in saved_host:
                out.append(f"HOST BOUNDARY line this host renders is missing from the report: {ln.strip()}")
        if not any(is_verified_line(ln) for ln in saved):
            out.append("the report contains no VERIFIED line")
        have, want = Counter(saved), Counter(fresh)
        for ln, n in (have - want).items():
            out += [f"report line is not what the records say now: {ln.strip()}"] * n
        for ln, n in (want - have).items():
            out += [f"records now say (missing from the report): {ln.strip()}"] * n
        if have == want and saved != fresh:
            out.append("the report has the right lines in a different order than the records give")
    out += [f"missions DB and audit log disagree: {c}" for c in cross_checks(rec)]
    if rec["chain"]["status"] != "INTACT":
        out.append(f"audit chain is {rec['chain']['status']}: {rec['chain']['reason']}")
    return [_red.redact_patterns(x) for x in out]


# ------------------------------------------------------------------ CLI
USAGE = ("usage: python -m jarvis_platform.report <task_id> [--out FILE | --verify [--report FILE]] "
         "[--data-dir DIR]\n"
         "  reads the missions, queue and audit databases read-only; writes only the report copy "
         "under <data>/reports (and --out)\n"
         "  exit: 0 ok / every line matches, 1 MISMATCH (--verify), 2 no mission record (render), "
         "64 usage or an unreadable --report / unwritable --out; --out and --verify are exclusive")
EXIT_OK, EXIT_MISMATCH, EXIT_NO_RECORD, EXIT_USAGE = 0, 1, 2, 64
EXIT_CONFIG = 78       # F-093 R1: R1 required without JARVIS_STATE, or an undetermined mode


def _emit(text: str) -> None:
    try:
        sys.stdout.write(text)
    except UnicodeEncodeError:
        sys.stdout.write(text.encode("ascii", "replace").decode("ascii"))


def main(argv: Optional[List[str]] = None, sources: Optional[Sources] = None) -> int:
    """CLI. `sources`: trusted in-process callers only (the `python -m jarvis_platform report`
    verb passes the configured data dir and audit DB); `--data-dir` then is a usage error."""
    args = list(sys.argv[1:] if argv is None else argv)
    opts: Dict[str, Any] = {"verify": False}
    task_id = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--verify":
            opts["verify"] = True
        elif a in ("--out", "--report", "--data-dir") and i + 1 < len(args):
            opts[a[2:]] = args[i + 1]
            i += 1
        elif a.startswith("-") or task_id is not None:
            print(USAGE)
            return EXIT_USAGE
        else:
            task_id = a
        i += 1
    if not task_id or (sources is not None and opts.get("data-dir")) \
            or (opts["verify"] and opts.get("out")) \
            or (opts.get("report") and not opts["verify"]):
        # --out with --verify would be silently ignored (REVIEW-features N5), and so would
        # --report without --verify (REVIEW-M1-fixes NIT 10): both refused instead
        print(USAGE)
        return EXIT_USAGE
    src = sources if sources is not None else Sources(data_dir=opts.get("data-dir"))
    try:
        return _main_records(task_id, src, opts)
    except Exception as exc:
        from core import state_client
        if isinstance(exc, (state_client.R1StateMissing, state_client.R1Undetermined)):
            print(f"refused: {exc}")     # F-093 R1 (W22): no report from an unregistered store
            return EXIT_CONFIG
        raise


def _main_records(task_id: str, src: Sources, opts: Dict[str, Any]) -> int:
    if opts["verify"]:
        text = None
        if opts.get("report"):
            try:
                with open(opts["report"], encoding="utf-8") as f:
                    text = f.read()
            except OSError as exc:
                print(f"cannot read {opts['report']}: {type(exc).__name__}")
                return EXIT_USAGE
        bad = verify(task_id, sources=src, report=text)
        _emit("".join(f"MISMATCH: {b}\n" for b in bad) or "verify: every line of the report matches the records\n")
        return EXIT_MISMATCH if bad else EXIT_OK
    rec = collect(task_id, src)
    text = render_records(rec)
    if rec["ev"]["mission"]:
        _save(task_id, src, text)
    if opts.get("out"):
        try:
            with open(opts["out"], "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        except OSError as exc:   # REVIEW-features N5: reported, not a traceback
            print(f"cannot write {opts['out']}: {type(exc).__name__}; report not written there")
            return EXIT_USAGE
        print(f"report written to {opts['out']}")
    else:
        _emit(text)
    return EXIT_OK if rec["ev"]["mission"] else EXIT_NO_RECORD
