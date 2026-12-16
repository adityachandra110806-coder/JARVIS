"""Evidence store (WP-07; AUD-1211-011): what each mission step really did, kept in the missions DB.

Per step (`mission_steps`, migration-safe columns): `correlation_id` (the kernel AuditLog
correlation id of that step, so a step row joins to its audit rows), `returncode`, `stdout_tail`,
`stderr_tail` (last TAIL_BYTES each, redacted first), `evidence_json` (action, command, error,
parsed test counts, ...). Kept for success AND failure: the dispatch-boundary check
(`tools.outcome.CheckedDispatcher`) raises on `ok: False`, so it hands the raw tool result to
`note_result()` BEFORE raising and the Mission Engine collects it with `take_capture()`.

Per mission (`mission_evidence`): the task id it ran for and the final diff of the task workspace
(`workspace.isolation.capture_diff`, when that module and a workspace exist).

Honest limits: redaction is best-effort (see redact.py); tails are bounded, so early output of a
long command is not kept here; a tool that raises instead of returning has no stdout/stderr at all.
Recording evidence never changes a mission outcome: every writer here degrades, it does not raise.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import redact as _redact
from . import testparse as _testparse

TAIL_BYTES = 4096
EVIDENCE_VERSION = 1
_MAX_ARGS, _MAX_ARG_CHARS, _MAX_ERROR, _MAX_JOINED_CHARS = 50, 300, 500, 2000
_STEP_NEW_COLS = (("correlation_id", "TEXT"), ("returncode", "INTEGER"), ("stdout_tail", "TEXT"),
                  ("stderr_tail", "TEXT"), ("evidence_json", "TEXT"))
_STEP_READ_COLS = ("seq", "mission_id", "idx", "step_id", "status", "reason", "at", "gates_json",
                   "correlation_id", "returncode", "stdout_tail", "stderr_tail", "evidence_json")
MISSIONS_DB, QUEUE_DB = "platform_missions.db", "platform_queue.db"


# ------------------------------------------------------------------ schema
def ensure_schema(conn: sqlite3.Connection) -> None:
    """Add the evidence columns/table to a missions DB of any age. Idempotent."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(mission_steps)")}
    for name, typ in _STEP_NEW_COLS:
        if name not in cols:
            try:
                conn.execute(f"ALTER TABLE mission_steps ADD COLUMN {name} {typ}")
            except sqlite3.OperationalError as exc:
                # another process (daemon + API opening an old DB at once) added it first
                if "duplicate column" not in str(exc).lower():
                    raise
    conn.execute("CREATE TABLE IF NOT EXISTS mission_evidence ("
                 "mission_id TEXT PRIMARY KEY, task_id TEXT, diff_json TEXT, at REAL NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS mission_evidence_task ON mission_evidence(task_id)")
    conn.commit()


def redact_text(text: Any) -> Any:
    """Best-effort redaction for record text written outside this module (mission reasons,
    objection text). A non-string is returned unchanged; never raises."""
    return _redact.redact(text) if isinstance(text, str) else text


# ------------------------------------------------------------------ capture hand-off (same thread)
_tls = threading.local()
_NONE = object()


def begin_capture() -> None:
    """Engine, before a step: forget any earlier result so a stale one is never attributed."""
    _tls.result = _NONE


def note_result(step: Any, result: Any) -> None:
    """Dispatch boundary: remember the raw tool result (before an ok=False result is raised)."""
    try:
        _tls.result = result
    except Exception:
        pass


def take_capture() -> Any:
    """Engine, after a step: the raw result noted during it (None when there was none)."""
    r = getattr(_tls, "result", _NONE)
    _tls.result = _NONE
    return None if r is _NONE else r


# ------------------------------------------------------------------ building one step's evidence
def tail(text: str, limit: int = TAIL_BYTES) -> Tuple[str, bool]:
    """(last `limit` UTF-8 bytes of text, truncated?)."""
    b = text.encode("utf-8", "replace")
    if len(b) <= limit:
        return text, False
    return b[-limit:].decode("utf-8", "ignore"), True


def correlation_for(mission_id: str, step: Any, index: int) -> Optional[str]:
    """The id MissionRunner.run_step derives for this (mission, step); None if it cannot be derived."""
    try:
        from core.mission_runner import derive_correlation_id, step_id_for
        return derive_correlation_id(mission_id, step_id_for(step, index))
    except Exception:
        return None


def _command(step: Any) -> Optional[List[str]]:
    args = step.get("args") if isinstance(step, dict) else None
    if not isinstance(args, dict):
        return None
    for key in ("argv", "command", "cmd"):
        v = args.get(key)
        if isinstance(v, str) and v:
            v = [v]
        if isinstance(v, (list, tuple)) and v and all(isinstance(a, str) for a in v):
            # redact over the WHOLE line first (a flag's value may sit past the cap), then bound it
            red = _redact.redact_argv(list(v))
            if len(red) == 1 and len(v) > 1:        # the joined, redacted line (see redact_argv)
                return [red[0][:_MAX_JOINED_CHARS]]
            return [a[:_MAX_ARG_CHARS] for a in red[:_MAX_ARGS]]
    return None


def build_step_evidence(step: Any, *, correlation_id: Optional[str] = None, result: Any = None,
                        error: Optional[str] = None, risk_tier: Any = None) -> Dict[str, Any]:
    """Column values for one step row: correlation_id, returncode, stdout_tail, stderr_tail,
    evidence (dict). `result` is the raw tool result (any type); `error` is StepOutcome.error."""
    action = step.get("action") if isinstance(step, dict) else None
    raw_args = step.get("args") if isinstance(step, dict) else None
    raw_argv = None
    if isinstance(raw_args, dict):
        raw_argv = next((raw_args[k] for k in ("argv", "command", "cmd") if raw_args.get(k)), None)
        if isinstance(raw_argv, str):
            raw_argv = raw_argv.split()
    ev: Dict[str, Any] = {"v": EVIDENCE_VERSION, "action": action if isinstance(action, str) else None,
                          "command": _command(step), "redaction": _redact.LABEL}
    if isinstance(risk_tier, int) and not isinstance(risk_tier, bool):
        ev["risk_tier"] = risk_tier
    returncode = None
    tails: Dict[str, Optional[str]] = {"stdout": None, "stderr": None}
    redactions = 0
    if isinstance(result, dict):
        rc = result.get("returncode")
        if isinstance(rc, int) and not isinstance(rc, bool):
            returncode = rc
        for key in ("ok", "timed_out", "sandboxed"):
            if isinstance(result.get(key), bool):
                ev[key] = result[key]
        if "sandboxed" in result and result.get("sandboxed") is not True:
            # REVIEW-safety N8: e.g. a sandboxed app_run answers ok=True while the container is
            # still starting (sandboxed=None). Not an attested sandboxed run; never a success.
            ev["sandbox_attested"] = False
        for key in ("containment", "label"):
            if isinstance(result.get(key), str):
                ev[key] = result[key][:200]
        # JV-ARCH-601 (design 2.5 N7, 2.3 N8): the repo tools' file-system label and their
        # truncated / partial flags reach the record (metadata only, never file text)
        if isinstance(result.get("fs"), str):
            ev["fs"] = result["fs"][:80]
        if isinstance(result.get("truncated"), bool):
            ev["truncated"] = result["truncated"]
        files = result.get("files")
        if isinstance(files, list) and files and all(isinstance(f, dict) for f in files):
            ev["partial"] = any(f.get("partial") is True for f in files)
            ev["redacted_view"] = any(f.get("redacted") is True for f in files)
        for key in ("sha256_before", "sha256_after"):
            if isinstance(result.get(key), str):
                ev[key] = result[key][:64]
        for name in ("stdout", "stderr"):
            raw = result.get(name)
            if not isinstance(raw, str):
                continue
            clean, n = _redact.redact_count(raw)
            redactions += n
            tails[name], cut = tail(clean)
            ev[f"{name}_chars"] = len(raw)
            ev[f"{name}_truncated"] = cut
        tests = _testparse.test_evidence(action, raw_argv, _redact.redact(result.get("stdout")),
                                         _redact.redact(result.get("stderr")))
        if tests is not None:
            ev["tests"] = tests
    elif result is not None:
        ev["result_type"] = type(result).__name__
    if isinstance(error, str) and error:
        clean, n = _redact.redact_count(error)
        redactions += n
        ev["error"] = clean[:_MAX_ERROR]
    ev["redactions"] = redactions
    return {"correlation_id": correlation_id, "returncode": returncode,
            "stdout_tail": tails["stdout"], "stderr_tail": tails["stderr"], "evidence": ev}


def insert_step(conn: sqlite3.Connection, mission_id: str, idx: int, step_id: str, status: str,
                reason: str, gates: Optional[Dict[str, Any]] = None, *,
                correlation_id: Optional[str] = None, returncode: Optional[int] = None,
                stdout_tail: Optional[str] = None, stderr_tail: Optional[str] = None,
                evidence: Optional[Dict[str, Any]] = None) -> None:
    conn.execute(
        "INSERT INTO mission_steps (mission_id,idx,step_id,status,reason,at,gates_json,correlation_id,"
        "returncode,stdout_tail,stderr_tail,evidence_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (mission_id, idx, step_id, status, reason, time.time(),
         json.dumps(gates, sort_keys=True) if gates is not None else None,
         correlation_id, returncode, stdout_tail, stderr_tail,
         json.dumps(evidence, sort_keys=True, default=str) if evidence is not None else None))
    conn.commit()


def record_step_evidence(store: Any, mission_id: str, idx: int, step_id: str, status: str,
                         reason: str, gates: Optional[Dict[str, Any]] = None, *, step: Any = None,
                         correlation_id: Optional[str] = None, result: Any = None,
                         error: Optional[str] = None, risk_tier: Any = None) -> bool:
    """Write one mission step row WITH its evidence through `store.log_step`. The step row is
    never lost to an evidence problem: if building the evidence fails, the row is written with the
    failure named in evidence_json. Returns True when full evidence was stored."""
    try:
        fields = build_step_evidence(step, correlation_id=correlation_id, result=result,
                                     error=error, risk_tier=risk_tier)
        full = True
    except Exception as exc:
        fields = {"correlation_id": correlation_id, "returncode": None, "stdout_tail": None,
                  "stderr_tail": None,
                  "evidence": {"v": EVIDENCE_VERSION, "evidence_error": type(exc).__name__}}
        full = False
    # the step's reason text can quote a tool error: stored redacted, like the evidence error
    store.log_step(mission_id, idx, step_id, status,
                   _redact.redact(reason) if isinstance(reason, str) else reason, gates, **fields)
    return full


# ------------------------------------------------------------------ mission-level evidence
def _get(obj: Any, key: str) -> Any:
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)


def task_workspace(task: Any) -> Any:
    """The workspace carried by context['task'] (a TaskWorkspace or a dict of its fields), or None."""
    if task is None:
        return None
    ws = _get(task, "workspace")
    if ws is None and _get(task, "base_commit") and _get(task, "path"):
        ws = task
    return ws


def task_id_of(task: Any) -> Optional[str]:
    for src in (task, task_workspace(task)):
        for key in ("task_id", "id"):
            v = _get(src, key) if src is not None else None
            if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v):
                return str(v)
    return None


def _sha256_file(path: str, limit: int = 64 * 1024 * 1024) -> Optional[str]:
    try:
        if os.path.getsize(path) > limit:
            return None
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 16), b""):
                h.update(block)
        return h.hexdigest()
    except OSError:
        return None


def capture_task_diff(task: Any) -> Optional[Dict[str, Any]]:
    """Final diff of the task workspace via WP-03's capture_diff. None when the task has no
    workspace; {"captured": False, "reason": ...} when it could not be captured (never raises)."""
    ws = task_workspace(task)
    if ws is None:
        return None
    try:
        from jarvis_platform.workspace import isolation
    except ImportError:
        return {"captured": False, "reason": "workspace isolation module not available (WP-03 not installed)"}
    try:
        if isinstance(ws, dict):
            ws = isolation.TaskWorkspace(**{k: ws[k] for k in
                                            ("task_id", "path", "branch", "base_commit", "original_repo")})
        d = isolation.capture_diff(ws)
        if not isinstance(d, dict):
            raise TypeError("capture_diff did not return a dict")
    except Exception as exc:
        return {"captured": False, "reason": f"capture_diff failed: {type(exc).__name__}"}
    out: Dict[str, Any] = {"captured": True, "stat": str(d.get("stat") or "")[:16000],
                           "patch_path": str(d.get("patch_path") or ""), "head": str(d.get("head") or "")}
    for key in ("branch", "base_commit", "path", "original_repo"):
        v = _get(ws, key)
        if isinstance(v, str):
            out[key] = v
    if out["patch_path"]:
        out["patch_sha256"] = _sha256_file(out["patch_path"])
    return out


def isolation_diff(ws: Any) -> Dict[str, Any]:
    """Mission-end diff of a task that ran in a WP-03 task scope, for `mission_evidence.diff_json`.

    Read from the end-of-task record the scope wrote when it closed
    (`workspace.isolation.last_result`), AFTER the worktree was released: no process is started
    and no live worktree is needed, so a mission that a budget stop or a failure finishes after the
    release still gets its diff. `ws` is that scope's TaskWorkspace; the record must be the one of
    this very attempt (same attempt name and path), otherwise nothing is attributed.
    Never raises: {"captured": False, "reason": ...} when there is no usable record."""
    try:
        from jarvis_platform.workspace import isolation
    except ImportError:
        return {"captured": False, "reason": "workspace isolation module not available (WP-03 not installed)"}
    try:
        attempt, path = getattr(ws, "task_id", None), getattr(ws, "path", None)
        res = isolation.last_result(attempt) if isinstance(attempt, str) else None
        if not isinstance(res, dict):
            return {"captured": False, "reason": "the task scope left no end-of-task record"}
        if res.get("task_id") != attempt or res.get("path") != path:
            return {"captured": False,
                    "reason": "the end-of-task record found belongs to another attempt; not attributed"}
        base: Dict[str, Any] = {"source": "workspace.isolation.last_result",
                                "released": res.get("released") is True}
        for key in ("branch", "base_commit", "path", "original_repo"):
            if isinstance(res.get(key), str):
                base[key] = res[key]
        if res.get("error") or not res.get("patch_path"):
            why = res.get("error") or "the end-of-task record holds no patch"
            return {**base, "captured": False, "reason": _redact.redact(str(why))[:300]}
        out = {**base, "captured": True, "stat": str(res.get("stat") or "")[:16000],
               "patch_path": str(res["patch_path"]), "head": str(res.get("head") or "")}
        out["patch_sha256"] = _sha256_file(out["patch_path"])
        return out
    except Exception as exc:
        return {"captured": False, "reason": f"end-of-task record unusable: {type(exc).__name__}"}


def upsert_mission_evidence(conn: sqlite3.Connection, mission_id: str, *, task_id: Optional[str] = None,
                            diff: Optional[Dict[str, Any]] = None) -> None:
    conn.execute(
        "INSERT INTO mission_evidence (mission_id, task_id, diff_json, at) VALUES (?,?,?,?) "
        "ON CONFLICT(mission_id) DO UPDATE SET task_id=COALESCE(excluded.task_id, task_id), "
        "diff_json=COALESCE(excluded.diff_json, diff_json), at=excluded.at",
        (mission_id, task_id, json.dumps(diff, sort_keys=True, default=str) if diff is not None else None,
         time.time()))
    conn.commit()


# ------------------------------------------------------------------ reading
def default_paths(data_dir: Optional[str] = None, env: Optional[dict] = None) -> Dict[str, str]:
    """Where the platform keeps its records (same defaults as build_daemon / core.bootstrap:
    JARVIS_DATA, else <JARVIS_HOME or /srv/jarvis>/data; never ./data). With an explicit
    `data_dir` the audit DB is <data_dir>/jarvis_audit.db unless the caller passes its own
    (intake's `report` verb passes core.bootstrap's resolved audit DB)."""
    e = os.environ if env is None else env
    data = data_dir or e.get("JARVIS_DATA") or os.path.join(e.get("JARVIS_HOME") or "/srv/jarvis", "data")
    audit = e.get("JARVIS_AUDIT_DB") if data_dir is None else None
    return {"data": data, "missions_db": os.path.join(data, MISSIONS_DB),
            "queue_db": os.path.join(data, QUEUE_DB),
            "audit_db": audit or os.path.join(data, "jarvis_audit.db"),
            "objections_dir": os.path.join(data, "objections")}


def open_readonly(path: str) -> sqlite3.Connection:
    """Read-only SQLite connection (the file must exist; nothing is created or written)."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    conn.execute("PRAGMA query_only=ON")
    return conn


def _loads(text: Any) -> Any:
    if not isinstance(text, str) or not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return {"unparseable_json": True}


def _cols(conn: sqlite3.Connection, table: str) -> List[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def read_mission(conn: sqlite3.Connection, mission_id: str) -> Optional[Dict[str, Any]]:
    r = conn.execute("SELECT mission_id,goal,state,correlation_id,plan_json,retries,reason,created_at,"
                     "updated_at FROM missions WHERE mission_id=?", (mission_id,)).fetchone()
    if not r:
        return None
    return {"mission_id": r[0], "goal": r[1], "state": r[2], "correlation_id": r[3],
            "plan": _loads(r[4]), "retries": r[5], "reason": r[6], "created_at": r[7], "updated_at": r[8]}


def read_steps(conn: sqlite3.Connection, mission_id: str) -> List[Dict[str, Any]]:
    """Every step row of a mission, oldest first. Columns a pre-WP-07 database lacks read as None."""
    have = set(_cols(conn, "mission_steps"))
    sel = ",".join(c if c in have else f"NULL AS {c}" for c in _STEP_READ_COLS)
    out = []
    for r in conn.execute(f"SELECT {sel} FROM mission_steps WHERE mission_id=? ORDER BY seq", (mission_id,)):
        d = dict(zip(_STEP_READ_COLS, r))
        d["gates"] = _loads(d.pop("gates_json"))
        d["evidence"] = _loads(d.pop("evidence_json"))
        out.append(d)
    return out


def read_mission_evidence(conn: sqlite3.Connection, mission_id: str) -> Optional[Dict[str, Any]]:
    if "mission_id" not in _cols(conn, "mission_evidence"):
        return None
    r = conn.execute("SELECT task_id, diff_json, at FROM mission_evidence WHERE mission_id=?",
                     (mission_id,)).fetchone()
    return {"task_id": r[0], "diff": _loads(r[1]), "at": r[2]} if r else None


def read_queue_row(queue_db: Optional[str], task_id: str) -> Optional[Dict[str, Any]]:
    """The daemon queue row whose id is `task_id` (all its columns, whatever the schema version)."""
    if not queue_db or not str(task_id).isdigit():
        return None
    try:
        with closing(open_readonly(queue_db)) as q:
            cols = _cols(q, "queue")
            r = q.execute(f"SELECT {','.join(cols)} FROM queue WHERE id=?", (int(task_id),)).fetchone() \
                if cols else None
    except (OSError, sqlite3.Error):
        return None
    return dict(zip(cols, r)) if r else None


def resolve_missions(conn: sqlite3.Connection, task_id: str,
                     queue_row: Optional[Dict[str, Any]] = None) -> List[str]:
    """Mission ids recorded for a task, newest last: by the task link written at mission start, by
    the queue row's mission_id, or `task_id` itself when it is a mission id."""
    found: List[str] = []
    if "mission_id" in _cols(conn, "mission_evidence"):
        found += [r[0] for r in conn.execute(
            "SELECT e.mission_id FROM mission_evidence e JOIN missions m ON m.mission_id=e.mission_id "
            "WHERE e.task_id=? ORDER BY m.created_at, m.rowid", (str(task_id),))]
    qmid = (queue_row or {}).get("mission_id")
    for mid in (qmid, str(task_id)):
        if isinstance(mid, str) and mid and mid not in found and \
                conn.execute("SELECT 1 FROM missions WHERE mission_id=?", (mid,)).fetchone():
            found.append(mid)
    return found


def read_task(conn: sqlite3.Connection, task_id: str, queue_db: Optional[str] = None) -> Dict[str, Any]:
    queue_row = read_queue_row(queue_db, str(task_id))
    mids = resolve_missions(conn, str(task_id), queue_row)
    out: Dict[str, Any] = {"task_id": str(task_id), "found": bool(mids), "mission_id": None,
                           "mission_ids": mids, "mission": None, "steps": [], "diff": None,
                           "queue": queue_row, "linked_task_id": None}
    if mids:
        mid = mids[-1]
        me = read_mission_evidence(conn, mid)
        out.update(mission_id=mid, mission=read_mission(conn, mid), steps=read_steps(conn, mid),
                   diff=(me or {}).get("diff"), linked_task_id=(me or {}).get("task_id"))
    return out


def task_evidence(task_id: Any, *, store: Any = None, missions_db: Optional[str] = None,
                  queue_db: Optional[str] = None, data_dir: Optional[str] = None) -> Dict[str, Any]:
    """Everything recorded for a task: {"task_id", "found", "mission_id", "mission_ids", "mission",
    "steps" (each with correlation_id, returncode, stdout_tail, stderr_tail, evidence, gates),
    "diff", "queue"}. `task_id` is the task id linked at mission start, a queue row id, or a mission
    id. Reads only (read-only connections, or `store.read` for a live MissionStore)."""
    task_id = str(task_id)
    if store is not None:
        return store.read(lambda conn: read_task(conn, task_id, queue_db))
    paths = default_paths(data_dir)
    path = missions_db or paths["missions_db"]
    qdb = queue_db if queue_db is not None else (paths["queue_db"] if missions_db is None else None)
    try:
        with closing(open_readonly(path)) as conn:
            return read_task(conn, task_id, qdb)
    except (OSError, sqlite3.Error) as exc:
        return {"task_id": task_id, "found": False, "mission_id": None, "mission_ids": [],
                "mission": None, "steps": [], "diff": None, "queue": None,
                "error": f"missions DB unavailable: {type(exc).__name__}"}
