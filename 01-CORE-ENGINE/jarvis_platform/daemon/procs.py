"""Process registry + halt watcher (roadmap WP-05; AUD-1211-006; owner Decision 39).

Before this module a child started by a tool kept running after `kill_switch.trip()`: the halt
was only read between steps, a timeout killed only the direct child, and a server started by
app_run died only when the daemon itself exited. Now:

* every process the platform starts is registered to the CURRENT TASK (`track(pid)`, called from
  tools/containment.spawn, which every run_cmd / app_run / code path goes through);
* `kill_task(task_id)` / `kill_all()` kill whole process TREES while the daemon keeps running:
    - Windows: one Job Object per task (KILL_ON_JOB_CLOSE; the Job code of tools/containment.py).
      A child is assigned to it while still suspended, so everything it starts is in the job;
      the per-run limit job nests under it. kill = TerminateJobObject + close.
    - POSIX: every tracked child is its own session / process group (setsid); kill = killpg
      SIGTERM, then SIGKILL for whatever is left after TERM_GRACE_S.
    - Containers: `jarvis_platform.sandbox.get_runner().stop_task(task_id)` when that module is
      importable and a runner exists (owner: WP-04);
* `HaltWatcher` is a thread that reads `rt.kill_switch.status().halted` every <= 1 s. On a halt it
  calls kill_all(), marks RUNNING queue items INTERRUPTED (MissionQueue.interrupt_running) and
  writes one AuditLog row. It only ever reads the kill switch: it never trips, clears or
  "un-halts" anything, and it FAILS CLOSED (status() raising counts as halted).
  It runs for the lifetime of JarvisDaemon.run() (`daemon`, `daemon --api`), of run_once()
  (`once`) and of the standalone `api` verb (api/server.run_from_env; there it never touches
  queue rows). JarvisDaemon._latch() also calls kill_all(), so a caller driving start()/tick()
  by hand still kills the trees at its first halted tick. If the watcher cannot be started the
  daemon REFUSES (audited), it does not run missions without it.
  Note: KillSwitch.status() latches the process when a read fails (kernel design); the watcher
  therefore notices a broken safety store within one interval, like the daemon's own tick.

HONEST LIMITS (LABEL): best-effort, NOT a security boundary.
  - POSIX: a descendant that calls setsid()/setpgid() itself leaves the group and survives the
    killpg (same limit as tools/containment.py). A real boundary is the WP-04 container.
  - Windows: a process handed to register() AFTER it already started children leaves those
    earlier children outside the job (the platform's own spawn path registers while suspended).
    A process that cannot join the task job is REFUSED (ProcessTrackingUnavailable; spawn kills
    it before it ran): there is no "kill the direct pid only" fallback.
  - Reaction time is the poll interval (<= 1 s) plus, on POSIX, up to TERM_GRACE_S.
  - If the daemon itself is killed: on Windows the task jobs close and the trees die with it. On
    POSIX nothing here runs any more; the trees live on until (a) the service manager kills the
    unit's control group (systemd default KillMode) or (b) the NEXT daemon start, which calls
    reap_leftovers(): process groups written to the ledger file (configure_ledger; Linux only,
    it needs the /proc start time to rule out pid reuse) are killed before anything else runs.
    A halt that was tripped stays tripped (the kill switch is durable; nothing here clears it).
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

LABEL = "best-effort process-tree kill, NOT a security boundary"
UNTRACKED = "untracked"      # task id used when a process starts outside any mission step
TERM_GRACE_S = 2.0           # POSIX: SIGTERM -> wait up to this long -> SIGKILL
MAX_INTERVAL_S = 1.0         # the watcher never polls slower than this
_PRUNE_AT = 64               # POSIX: drop dead entries of a task once it holds this many
_LEDGER_COMPACT_AT = 1024    # ledger lines written before dead entries are dropped from the file
LEFTOVER = "leftover"        # task id of process groups found in the ledger at daemon start


class ProcessTrackingUnavailable(RuntimeError):
    """The tree handle for an uncontained command could not be set up: nothing was run."""


class _Task:
    __slots__ = ("task_id", "job", "groups", "container")

    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        self.job: Any = None                      # Windows: the task's Job Object
        # POSIX: pid -> (pgid to killpg or None = kill the pid only, start token or None)
        self.groups: Dict[int, Tuple[Optional[int], Optional[str]]] = {}
        self.container = False


_lock = threading.RLock()
_tasks: Dict[str, _Task] = {}
_tls = threading.local()
_current: Optional[str] = None
_halted = threading.Event()      # mirror of the watcher's last reading; never the kill switch itself
_errors: List[str] = []          # last kill's problems (bounded), for the audit row


# ------------------------------------------------------------------ current task
def set_current_task(task_id: Optional[str]) -> None:
    """Step-boundary hook (mission engine): children started from now on belong to `task_id`
    (None = no task). Never raises."""
    global _current
    tid = task_id if isinstance(task_id, str) and task_id.strip() else None
    _tls.task = tid
    _current = tid


def current_task() -> str:
    return getattr(_tls, "task", None) or _current or UNTRACKED


def track(pid: int) -> bool:
    """The single hook for spawn paths: register `pid` with the current task. Never raises.
    Returns False when the process could NOT be attached to the task's tree handle: the caller
    (tools/containment.spawn) must then kill it and refuse (fail closed), because a halt could
    not kill its whole tree."""
    try:
        register(current_task(), pid=pid)
        return True
    except Exception as exc:
        _note(f"track({pid!r}) failed: {type(exc).__name__}: {exc}")
        return False


# ------------------------------------------------------------------ registry
def _note(msg: str) -> None:
    with _lock:
        _errors.append(msg[:200])
        del _errors[:-20]


def last_errors() -> List[str]:
    with _lock:
        return list(_errors)


def drain_errors() -> List[str]:
    """Return the noted problems and forget them (the caller puts them in its audit row)."""
    with _lock:
        out = list(_errors)
        del _errors[:]
        return out


def _errors_text(limit: int = 3) -> str:
    errs = drain_errors()
    return f"; errors={len(errs)}: " + " | ".join(e[:120] for e in errs[-limit:]) if errs else ""


def _start_token(pid: int) -> Optional[str]:
    """Linux: the process start time from /proc (guards against pid reuse). None elsewhere."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            return f.read().rsplit(b")", 1)[1].split()[19].decode("ascii")
    except Exception:
        return None


def _posix_alive(pid: int, pgid: Optional[int]) -> bool:
    try:
        if pgid is not None:
            os.killpg(pgid, 0)
        else:
            os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True      # e.g. EPERM: it exists


def _empty(t: _Task) -> bool:
    if t.container:
        return False
    if t.job is not None and t.job.active_processes() != 0:
        return False
    return not any(_posix_alive(pid, pg) for pid, (pg, _tok) in t.groups.items())


def _prune_locked() -> None:
    """Drop finished tasks (no live process, no container) so handles do not pile up."""
    for tid in [k for k, t in _tasks.items() if _empty(t)]:
        t = _tasks.pop(tid)
        if t.job is not None:
            t.job.close()


def _attach(t: _Task, pid: int) -> None:
    if os.name == "nt":
        from jarvis_platform.tools import containment as cm
        try:
            if t.job is None:
                t.job = cm.Job(None)             # no limits; KILL_ON_JOB_CLOSE
            t.job.assign(pid)
        except Exception as exc:
            # Fail closed: outside the job a halt could kill the direct process only and its
            # children would survive. No fallback: the caller must not let it run.
            raise ProcessTrackingUnavailable(
                f"task {t.task_id}: pid {pid} could not join the task job ({exc})") from None
        return
    try:
        pgid = os.getpgid(pid)
    except OSError:
        return                                   # already gone
    # killpg only a group the child leads; never our own group or somebody else's
    group = pgid if pgid == pid and pgid != os.getpgid(0) else None
    if len(t.groups) >= _PRUNE_AT:
        for dead in [p for p, (pg, _tok) in t.groups.items() if not _posix_alive(p, pg)]:
            del t.groups[dead]
    token = _start_token(pid)
    t.groups[pid] = (group, token)
    _ledger_add(t.task_id, pid, group, token)


def register(task_id: str, *, pid: Optional[int] = None, container_task: bool = False) -> None:
    """Attach a process tree (by its root pid) and/or the fact "this task runs containers" to a
    task. While the halt watcher reads HALTED, a newly registered process is killed at once.
    Raises ProcessTrackingUnavailable when the process cannot join the task's tree handle
    (Windows job assignment failed): it is then NOT tracked and the caller must refuse it."""
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("task_id must be a non-empty string")
    if pid is not None:
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            raise ValueError("pid must be a positive int")
        if pid == os.getpid():
            raise ValueError("the daemon's own pid cannot be registered")
    with _lock:
        if task_id not in _tasks:
            _prune_locked()
        t = _tasks.setdefault(task_id, _Task(task_id))
        if container_task is True:
            t.container = True
        if pid is not None:
            _attach(t, pid)
    if _halted.is_set() and pid is not None:
        kill_task(task_id)


def forget_if_done(task_id: str) -> bool:
    """Drop `task_id` from the registry when nothing of it is alive (no process, no container).
    For short tracked helpers (the HALT-aware scope close's git). Never raises.
    Only the in-memory entry is dropped: a POSIX ledger line written for it stays until the
    ledger is compacted. That is harmless (start tokens keep a reused pid from being killed)."""
    try:
        with _lock:
            t = _tasks.get(task_id)
            if t is None or not _empty(t):
                return False
            _tasks.pop(task_id)
            if t.job is not None:
                t.job.close()
            return True
    except Exception:
        return False


def registered() -> Dict[str, Dict[str, Any]]:
    """Read-only view for status / tests: task id -> {"processes": n or None, "container": bool}."""
    out: Dict[str, Dict[str, Any]] = {}
    with _lock:
        for tid, t in _tasks.items():
            if os.name == "nt":
                n = t.job.active_processes() if t.job is not None else 0
            else:
                n = sum(1 for p, (pg, _tok) in t.groups.items() if _posix_alive(p, pg))
            out[tid] = {"processes": n, "container": t.container}
    return out


# ------------------------------------------------------------------ killing
def _kill_windows(tasks: List[_Task]) -> int:
    n = 0
    for t in tasks:
        if t.job is not None:
            try:
                active = t.job.active_processes()
                if t.job.kill() is False:        # TerminateJobObject said no: say so (N-1)
                    _note(f"task {t.task_id}: TerminateJobObject failed; relying on "
                          "KILL_ON_JOB_CLOSE (closing the job handle)")
                n += active if active is not None else 1
            except Exception as exc:
                _note(f"task {t.task_id}: job kill failed: {type(exc).__name__}: {exc}")
            finally:
                t.job.close()                    # KILL_ON_JOB_CLOSE: anything left dies here
                t.job = None
    return n


def _kill_posix(tasks: List[_Task], grace_s: float) -> int:
    targets: List[Tuple[int, Optional[int]]] = []
    failed: set = set()                          # pids whose signal could not be sent (not "gone")
    for t in tasks:
        for pid, (pgid, token) in t.groups.items():
            now = _start_token(pid)
            if token is not None and now is not None and now != token:
                continue                         # the pid was reused by an unrelated process
            targets.append((pid, pgid))

    def send(sig: int) -> List[Tuple[int, Optional[int]]]:
        hit = []
        for pid, pgid in targets:
            try:
                if pgid is not None:
                    os.killpg(pgid, sig)
                else:
                    os.kill(pid, sig)
                hit.append((pid, pgid))
            except ProcessLookupError:
                pass
            except OSError as exc:
                failed.add(pid)
                _note(f"signal {sig} to {pid} failed: {exc}")
        return hit

    hit = send(signal.SIGTERM)
    deadline = time.monotonic() + max(0.0, grace_s)
    while hit and time.monotonic() < deadline:
        if not any(_posix_alive(pid, pgid) for pid, pgid in hit):
            break
        time.sleep(0.05)
    targets = [x for x in hit if _posix_alive(*x)]
    send(getattr(signal, "SIGKILL", signal.SIGTERM))
    if failed:       # F-10: a tree we could not signal (e.g. EPERM) stays registered: retried later
        with _lock:
            for t in tasks:
                keep = {p: v for p, v in t.groups.items() if p in failed}
                if keep:
                    _tasks.setdefault(t.task_id, _Task(t.task_id)).groups.update(keep)
    return len(hit)


def _stop_containers(task_ids: List[str]) -> int:
    if not task_ids:
        return 0
    try:
        # integration (WP-04 + WP-05): resolve through sys.modules. `from jarvis_platform import
        # sandbox` reads the package attribute, which a test stand-in in sys.modules does not replace
        # once the real module has been imported.
        import importlib
        sandbox = importlib.import_module("jarvis_platform.sandbox")
    except ImportError:
        return 0                                 # WP-04 not present: nothing to stop
    try:
        runner = sandbox.get_runner()
    except Exception as exc:
        _note(f"sandbox.get_runner failed: {type(exc).__name__}: {exc}")
        return 0
    if runner is None:
        return 0
    n = 0
    for tid in task_ids:
        try:
            n += int(runner.stop_task(tid) or 0)
        except Exception as exc:
            _note(f"sandbox stop_task({tid}) failed: {type(exc).__name__}: {exc}")
    return n


def _kill(tasks: List[_Task], container_ids: List[str]) -> int:
    n = _kill_windows(tasks) if os.name == "nt" else _kill_posix(tasks, TERM_GRACE_S)
    return n + _stop_containers(container_ids)   # processes first: the container probe may be slow


def kill_task(task_id: str) -> int:
    """Kill every process tree of the task and stop its containers. Returns how many processes
    (Windows: processes in the job; POSIX: registered trees) and containers were stopped; 0 for
    an unknown task. The daemon keeps running."""
    if not isinstance(task_id, str) or not task_id:
        return 0
    with _lock:
        t = _tasks.pop(task_id, None)
    return _kill([t] if t is not None else [], [task_id])


def kill_all() -> int:
    """kill_task for every registered task, and the current task's containers even when nothing
    else is registered (a container-only task that never called register(); N-3)."""
    with _lock:
        tasks = list(_tasks.values())
        _tasks.clear()
    ids = [t.task_id for t in tasks]
    cur = current_task()
    if cur != UNTRACKED and cur not in ids:
        ids.append(cur)
    return _kill(tasks, ids)


# ------------------------------------------------------------------ leftovers of a dead daemon
_ledger_path: Optional[str] = None
_ledger_lines = 0


def configure_ledger(path: Optional[str]) -> None:
    """Trusted wiring (build_daemon): the file where tracked POSIX process groups are written, so
    the NEXT daemon start can kill what a hard-killed daemon left behind. None = off."""
    global _ledger_path, _ledger_lines
    with _lock:
        _ledger_path, _ledger_lines = (path if isinstance(path, str) and path else None), 0


def _ledger_read(path: str, strict: bool = False) -> List[Dict[str, Any]]:
    """strict (JV-REL-1054, the start-up reap): a ledger that exists but cannot be read raises
    OSError instead of reading as empty (an unread ledger is an unverified reap)."""
    out: List[Dict[str, Any]] = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue                     # torn last line of a killed daemon
                pid, pgid, token = (e.get(k) for k in ("pid", "pgid", "token")) \
                    if isinstance(e, dict) else (None, None, None)
                if (isinstance(pid, int) and not isinstance(pid, bool) and pid > 1
                        and pgid == pid and isinstance(token, str) and token):
                    out.append(e)
    except FileNotFoundError:
        pass
    except OSError:
        if strict:
            raise
    return out


def _ledger_live(e: Dict[str, Any]) -> bool:
    """True only when the pid still names the SAME process (start time matches)."""
    return _start_token(e["pid"]) == e["token"]


def _ledger_add(task_id: str, pid: int, pgid: Optional[int], token: Optional[str]) -> None:
    """Best effort. Only a group the child leads AND a start token (Linux) are written: without
    the token a later start could not tell the process from an unrelated one with the same pid."""
    global _ledger_lines
    path = _ledger_path
    if path is None or pgid is None or token is None:
        return
    try:
        if _ledger_lines >= _LEDGER_COMPACT_AT:
            live = [e for e in _ledger_read(path) if _ledger_live(e)]
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(json.dumps(e) + "\n" for e in live)
            _ledger_lines = len(live)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"task": task_id, "pid": pid, "pgid": pgid, "token": token}) + "\n")
        _ledger_lines += 1
    except OSError as exc:
        # JV-REL-1054: a tracked child whose ledger entry cannot be persisted would be invisible
        # to the next daemon's reap: refused (register() fails, spawn kills the child)
        _note(f"process ledger not written: {exc}")
        raise ProcessTrackingUnavailable(f"process ledger entry not persisted: {type(exc).__name__}") from None


def _group_alive(pgid: int) -> bool:
    """JV-REL-1054: does the process group still exist? (signal 0; no killpg = cannot tell: True)"""
    killpg = getattr(os, "killpg", None)
    if killpg is None:
        return True
    try:
        killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def reap_leftovers() -> int:
    """Daemon start only (the process that owns the queue): kill the process groups a previous
    daemon left behind (it was killed hard, or exited while a server it started still ran), then
    empty the ledger. A pid is touched only when its start time still matches the ledger entry
    (never a reused pid), never our own group. Returns the number of trees signalled. On Windows
    there is nothing to do: the task jobs died with the old daemon (KILL_ON_JOB_CLOSE)."""
    path = _ledger_path
    if path is None:
        return 0
    own = getattr(os, "getpgid", lambda _p: None)(0)
    t = _Task(LEFTOVER)
    entries = _ledger_read(path, strict=True)      # unreadable: raises (start refused)
    for e in entries:
        if e["pid"] not in (os.getpid(), own) and _ledger_live(e):
            t.groups[e["pid"]] = (e["pgid"], e["token"])
    n = _kill_posix([t], TERM_GRACE_S) if t.groups else 0
    # JV-REL-1054: entries whose process still lives after the kill are KEPT in the ledger and
    # the reap is reported unverified (the daemon refuses to start)
    left = [e for e in entries if e["pid"] in t.groups and _ledger_live(e) and _group_alive(e["pgid"])]
    if left or os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:   # OSError: not verified, start refused
            f.writelines(json.dumps(e) + "\n" for e in left)
    if left:
        raise ProcessTrackingUnavailable(
            f"{len(left)} leftover process group(s) of a previous daemon survived the reap: "
            "kept in the ledger")
    return n


# ------------------------------------------------------------------ tracked subprocess.run
def run(argv, **kw: Any) -> "subprocess.CompletedProcess":
    """subprocess.run(capture_output=True, text=True) for an UNCONTAINED command (tools/_common
    run_cmd), with the child registered to the current task and, on timeout, the WHOLE tree
    killed (subprocess.run kills only the direct child). No resource limits are applied here.
    Processes the command leaves behind when it ends normally stay registered to the task.
    JV-REL-205 (COUNCIL-fix1215-w3 item 17): `text=False` keeps bytes output (no decoding), for
    callers such as workspace/isolation's git launches that read binary patches; the default
    stays text with errors="replace"."""
    from jarvis_platform.tools import containment as cm
    timeout = kw.pop("timeout", None)
    text = kw.pop("text", True) is not False
    for k in ("capture_output", "shell", "stdout", "stderr"):
        kw.pop(k, None)
    if text:
        kw.setdefault("errors", "replace")
    else:
        kw.pop("errors", None)
        kw.pop("encoding", None)
    try:
        p, job = cm.spawn(list(argv), None, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=text, shell=False, **kw)
    except cm.ContainmentUnavailable as exc:
        raise ProcessTrackingUnavailable(
            f"process-tree tracking could not be applied ({exc}): refused, nothing was run") from None
    try:
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            cm._kill_tree(p, job)
            try:
                p.communicate(timeout=5)
            except subprocess.TimeoutExpired:    # pipes held by an escaped process
                pass
            raise
    finally:
        if job is not None:
            job.close()                          # no kill-on-close: only the handle goes away
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


# ------------------------------------------------------------------ halt watcher
class HaltWatcher:
    """Thread polling `rt.kill_switch.status().halted` every <= 1 s.

    On a halt (or when status() raises: fail closed) it calls kill_all(), marks RUNNING queue
    items INTERRUPTED and writes one audit row, ONCE per halt. While the halt lasts, every poll
    sweeps again (a process registered late is killed too; a sweep that killed something is
    audited). It never writes to the kill switch. `queue` is optional: a process that does not
    own the queue (standalone API) sets interrupt_queue=False."""

    ACTOR = "halt_watcher"

    def __init__(self, rt: Any, interval_s: float = 1.0, *, queue: Any = None) -> None:
        try:
            iv = float(interval_s)
        except (TypeError, ValueError):
            iv = MAX_INTERVAL_S
        if not 0 < iv <= MAX_INTERVAL_S:
            iv = MAX_INTERVAL_S                  # never slower than 1 s
        self.rt, self.interval_s, self.queue = rt, iv, queue
        self.interrupt_queue = True
        self.acted = False                       # True while a halt has been acted on
        self.halts = 0                           # halts acted on since start
        self.last: Dict[str, Any] = {}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    # -- reading (fail closed)
    def _read(self) -> Tuple[bool, str]:
        try:
            st = self.rt.kill_switch.status()
            return bool(st.halted), "kill switch halted"
        except Exception as exc:
            return True, f"kill switch unreadable ({type(exc).__name__}): treated as halted"

    def _audit(self, reason: str) -> bool:
        audit = getattr(self.rt, "audit", None)
        if audit is None:
            return False
        try:
            from core.identity import EntityType, new_id
            audit.record_authorization(new_id(EntityType.CORRELATION), "deny", reason[:500],
                                       actor=self.ACTOR)
            return True
        except Exception:
            return False

    def poll_once(self) -> bool:
        """One reading + reaction. Returns True when halted. Never raises."""
        with self._lock:
            halted, why = self._read()
            if not halted:
                _halted.clear()
                self.acted = False               # re-armed for the next halt; nothing is un-halted
                return False
            _halted.set()
            try:
                killed = kill_all()
            except Exception as exc:             # keep going: the queue and the audit row still matter
                killed = 0
                _note(f"kill_all failed: {type(exc).__name__}: {exc}")
            if self.acted:
                if killed:
                    self._audit(f"halt_watcher.sweep: {why}; killed={killed} (registered after "
                                f"the halt){_errors_text()}")
                return True
            interrupted = 0
            if self.queue is not None and self.interrupt_queue:
                try:
                    interrupted = int(self.queue.interrupt_running("halted: stopped by the halt watcher"))
                except Exception as exc:
                    _note(f"queue interrupt failed: {type(exc).__name__}: {exc}")
            audited = self._audit(f"halt_watcher.kill: {why}; killed={killed}; "
                                  f"queue_interrupted={interrupted}{_errors_text()}")
            self.acted = True
            self.halts += 1
            self.last = {"why": why, "killed": killed, "interrupted": interrupted,
                         "audited": audited, "at": time.time()}
            return True

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception:                    # a watcher that dies silently would be a hole
                pass
            self._stop.wait(self.interval_s)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-halt-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=TERM_GRACE_S + 5)
        self._thread = None
        _halted.clear()      # the mirror only means something while a watcher is reading

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()
