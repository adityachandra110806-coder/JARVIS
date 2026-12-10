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
  It runs for the lifetime of JarvisDaemon.run() (`daemon`, `daemon --api`). JarvisDaemon._latch()
  also calls kill_all(), so a caller driving start()/tick() itself (`once`) still kills the trees
  at its first halted tick. NOT covered: the standalone `api` verb (no loop, no tick) starts no
  watcher; it reads the halt before each step only.
  Note: KillSwitch.status() latches the process when a read fails (kernel design); the watcher
  therefore notices a broken safety store within one interval, like the daemon's own tick.

HONEST LIMITS (LABEL): best-effort, NOT a security boundary.
  - POSIX: a descendant that calls setsid()/setpgid() itself leaves the group and survives the
    killpg (same limit as tools/containment.py). A real boundary is the WP-04 container.
  - Windows: a process handed to register() AFTER it already started children leaves those
    earlier children outside the job (the platform's own spawn path registers while suspended).
  - Reaction time is the poll interval (<= 1 s) plus, on POSIX, up to TERM_GRACE_S.
  - If the daemon itself is killed: on Windows the task jobs close and the trees die with it; on
    POSIX nothing here runs any more (the systemd unit's control-group kill is the interlock).
"""
from __future__ import annotations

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


class ProcessTrackingUnavailable(RuntimeError):
    """The tree handle for an uncontained command could not be set up: nothing was run."""


class _Task:
    __slots__ = ("task_id", "job", "loose", "groups", "container")

    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        self.job: Any = None                      # Windows: the task's Job Object
        self.loose: set = set()                   # Windows: pids that could not join the job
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


def track(pid: int) -> None:
    """The single hook for spawn paths: register `pid` with the current task. Never raises (a
    process that cannot be tracked is reported by register()'s fallbacks, not by an exception
    in the middle of a spawn)."""
    try:
        register(current_task(), pid=pid)
    except Exception as exc:
        _note(f"track({pid!r}) failed: {type(exc).__name__}: {exc}")


# ------------------------------------------------------------------ registry
def _note(msg: str) -> None:
    with _lock:
        _errors.append(msg[:200])
        del _errors[:-20]


def last_errors() -> List[str]:
    with _lock:
        return list(_errors)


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
    if t.container or t.loose:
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
        except Exception as exc:                 # still killable, but the direct process only
            t.loose.add(pid)
            _note(f"task {t.task_id}: pid {pid} not in the task job ({exc}); direct kill only")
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
    t.groups[pid] = (group, _start_token(pid))


def register(task_id: str, *, pid: Optional[int] = None, container_task: bool = False) -> None:
    """Attach a process tree (by its root pid) and/or the fact "this task runs containers" to a
    task. While the halt watcher reads HALTED, a newly registered process is killed at once."""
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


def registered() -> Dict[str, Dict[str, Any]]:
    """Read-only view for status / tests: task id -> {"processes": n or None, "container": bool}."""
    out: Dict[str, Dict[str, Any]] = {}
    with _lock:
        for tid, t in _tasks.items():
            if os.name == "nt":
                n = t.job.active_processes() if t.job is not None else 0
                n = None if n is None else n + len(t.loose)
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
                t.job.kill()
                n += active if active is not None else 1
            except Exception as exc:
                _note(f"task {t.task_id}: job kill failed: {type(exc).__name__}: {exc}")
            finally:
                t.job.close()                    # KILL_ON_JOB_CLOSE: anything left dies here
                t.job = None
        for pid in t.loose:
            try:
                os.kill(pid, signal.SIGTERM)     # TerminateProcess; the direct process only
                n += 1
            except OSError:
                pass
    return n


def _kill_posix(tasks: List[_Task], grace_s: float) -> int:
    targets: List[Tuple[int, Optional[int]]] = []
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
    return len(hit)


def _stop_containers(task_ids: List[str]) -> int:
    if not task_ids:
        return 0
    try:
        from jarvis_platform import sandbox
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
    """kill_task for every registered task (and the current one's containers)."""
    with _lock:
        tasks = list(_tasks.values())
        _tasks.clear()
    ids = [t.task_id for t in tasks]
    cur = current_task()
    if tasks and cur != UNTRACKED and cur not in ids:
        ids.append(cur)
    return _kill(tasks, ids)


# ------------------------------------------------------------------ tracked subprocess.run
def run(argv, **kw: Any) -> "subprocess.CompletedProcess":
    """subprocess.run(capture_output=True, text=True) for an UNCONTAINED command (tools/_common
    run_cmd), with the child registered to the current task and, on timeout, the WHOLE tree
    killed (subprocess.run kills only the direct child). No resource limits are applied here.
    Processes the command leaves behind when it ends normally stay registered to the task."""
    from jarvis_platform.tools import containment as cm
    timeout = kw.pop("timeout", None)
    for k in ("capture_output", "text", "shell", "stdout", "stderr"):
        kw.pop(k, None)
    kw.setdefault("errors", "replace")
    try:
        p, job = cm.spawn(list(argv), None, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, shell=False, **kw)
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
                    self._audit(f"halt_watcher.sweep: {why}; killed={killed} (registered after the halt)")
                return True
            interrupted = 0
            if self.queue is not None and self.interrupt_queue:
                try:
                    interrupted = int(self.queue.interrupt_running("halted: stopped by the halt watcher"))
                except Exception as exc:
                    _note(f"queue interrupt failed: {type(exc).__name__}: {exc}")
            audited = self._audit(f"halt_watcher.kill: {why}; killed={killed}; "
                                  f"queue_interrupted={interrupted}")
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
