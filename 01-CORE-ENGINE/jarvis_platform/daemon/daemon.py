"""JarvisDaemon: the always-on loop. tick() is the unit of work; run() just repeats it."""
from __future__ import annotations

import os
import signal
import threading
import time
from dataclasses import asdict
from typing import Any, Callable, Dict, List, Optional

from core.identity import EntityType, new_id
from core.safety import SystemHalted
from jarvis_platform.bus.envelope import Envelope
from .identity import Identity
from .initiative import InitiativeEngine
from .intake import task_context
from .queue import MissionQueue, QState
from .state import DaemonState


class DaemonRefused(RuntimeError):
    """Startup refused (halted, or strict preflight blockers)."""


class DaemonHaltedAtStart(DaemonRefused):
    """Startup refused because the kill switch is already halted (CLI exit code 3)."""


class DaemonAlreadyRunning(DaemonRefused):
    """Startup refused: another queue-owning daemon holds this data directory's lock, or the
    lock could not be taken (JV-REL-1053 R-1). Nothing was reaped or recovered."""


COOLDOWN_FILE = "initiative_cooldowns.json"
# JV-REL-1053 R-1 (COUNCIL-fix1215-w10 item 9): the single-instance lock file of the queue-owning
# daemon, in its data directory. The OS lock on it is what counts, not the file's existence: the
# file is never deleted, and a lock dies with the process that holds it.
LOCK_FILE = "daemon.lock"


class _InstanceLock:
    """An exclusive, non-blocking OS lock on one file: fcntl.flock on POSIX, msvcrt.locking
    (byte 0) on Windows. Held while this object is alive and not released; the OS drops it when
    the process dies. The descriptor is not inherited by child processes started with exec
    (Python opens it non-inheritable)."""

    def __init__(self, path: str) -> None:
        self.path = path
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        self._fd: Optional[int] = os.open(path, flags, 0o600)   # OSError: the caller refuses
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(self._fd, 0, os.SEEK_SET)
                msvcrt.locking(self._fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            fd, self._fd = self._fd, None
            os.close(fd)
            raise

    def release(self) -> None:
        fd, self._fd = getattr(self, "_fd", None), None
        if fd is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass                     # closing the descriptor releases the lock too
        try:
            os.close(fd)
        except OSError:
            pass

    __del__ = release                # a dropped daemon object does not keep the directory locked
# JV-REL-1053: the owner this (queue-owning) daemon records on the missions it runs, and the
# reason given to the ones a restart finds still RUNNING / REVISING.
MISSION_OWNER = "daemon"
INTERRUPTED_BY_RESTART = "interrupted by restart"


class JarvisDaemon:
    def __init__(self, *, rt: Any, engine: Any, queue: MissionQueue, bus: Any = None,
                 memory: Any = None, reflection: Any = None,
                 initiative: Optional[InitiativeEngine] = None,
                 state: Optional[DaemonState] = None, identity: Optional[Identity] = None,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep,
                 poll_interval: float = 1.0, heartbeat_interval: float = 30.0,
                 initiative_interval: float = 60.0, reflect_interval: float = 3600.0, scheduler: Any = None,
                 max_missions_per_tick: int = 1, preflight: Optional[Callable[[], Dict[str, Any]]] = None,
                 snapshot_path: Optional[str] = None, source: str = "daemon",
                 world: Any = None, presence: Any = None, halt_watcher: Any = None,
                 engine_report: Optional[Callable[[], Dict[str, Any]]] = None,
                 proc_ledger: Optional[str] = None, reap_containers: bool = False) -> None:
        self.rt, self.engine, self.queue, self.bus = rt, engine, queue, bus
        # Council COUNCIL-m1-safety-r1 S1: the process ledger and the container reaper belong to
        # the queue-owning daemon. Both are applied in start() only; constructing or authorizing a
        # daemon object (the standalone `api`) touches neither.
        self.proc_ledger = proc_ledger
        self.reap_containers = reap_containers is True
        # Phase 4 wiring: `engine_report` replaces sandbox.engine_enforcement_report (the read-only
        # container-engine check) for in-process tests only; see _sandbox_engine().
        self._engine_probe = engine_report
        self._engine_summary: Optional[Dict[str, Any]] = None
        # WP-05: a daemon.procs.HaltWatcher (or None). Started when missions may run, stopped by stop().
        self.halt_watcher = halt_watcher
        self._watch_on = False                      # True while the watcher is supposed to run
        self._watch_owns_queue = True
        self._watch_error: Optional[str] = None     # set when it could not be started: missions refused
        # world: a WorldFeed (jarvis_platform.world.feed) stepped once per tick, bounded.
        # presence: an AmbientPresence; every initiative notice is delivered through it and the
        # per-backend outcome ("delivered" / "UNAVAILABLE: ..." / ...) is kept with the notice.
        self.world, self.presence = world, presence
        self.memory, self.reflection = memory, reflection
        self.scheduler = scheduler
        self.initiative, self.identity = initiative, identity
        self.state = state or DaemonState(clock)
        self.clock, self.sleep = clock, sleep
        self.poll_interval, self.heartbeat_interval = poll_interval, heartbeat_interval
        self.initiative_interval, self.reflect_interval = initiative_interval, reflect_interval
        self.max_missions_per_tick = max(1, int(max_missions_per_tick))
        # Preflight is ALWAYS strict: any blocker refuses startup (owner decision 2026-12-09, no bypass).
        # `preflight` is dependency injection for in-process test/sim callers only (default: the kernel
        # Runtime.preflight). No CLI flag or environment variable reaches it.
        self._preflight = preflight
        self.snapshot_path, self.source = snapshot_path, source
        self._stop = threading.Event()
        self._latched = False   # set on first observed halt; cleared only by resume(operator=True)
        # Interlock v2 (COUNCIL-b6r1-interlock-v2-r1 Condition 2): whether this run EVER observed a
        # halt, kept apart from _latched (which resume() clears). Never cleared.
        self._halt_seen = False
        self._latch_lock = threading.Lock()
        self._started = False
        self._authorized = False   # set only by authorize_missions() (standalone API: preflight, no loop)
        self._stopped = False
        self._instance_lock: Optional[_InstanceLock] = None   # JV-REL-1053 R-1; taken by start()
        # Notice cooldowns survive a restart: keep them in the kernel data dir when there is one.
        data_dir = getattr(rt, "data", None)
        if (self.initiative is not None and isinstance(data_dir, str)
                and getattr(self.initiative, "state_path", "missing") is None):
            self.initiative.attach_state(os.path.join(data_dir, COOLDOWN_FILE))
        self._last = {"heartbeat": None, "initiative": None, "reflect": None}
        self._corr = new_id(EntityType.CORRELATION)

    @property
    def strict_preflight(self) -> bool:
        """Always True; read-only so callers/tests can assert it. There is no non-strict mode."""
        return True

    # ---- helpers
    def _publish(self, etype: str, payload: Dict[str, Any]) -> None:
        if self.bus is None:
            return
        try:
            self.bus.publish(Envelope(type=etype, source=self.source, correlation_id=self._corr,
                                      payload=payload).validate())
        except Exception:
            pass

    def _audit(self, event: str, decision: str, detail: str = "") -> bool:
        """Write one daemon lifecycle event to the kernel AuditLog (its public API only).

        One AUTHORIZATION row per event, each with its own correlation id: actor = this daemon,
        decision = allow (started) | deny (refused, halted) | info (stopped, recovery), reason =
        "daemon.<event>: <detail>". No INTENT row is written: INTENT means "a tool is about to
        run", and a lifecycle event runs no tool. Returns False when the row could not be written
        (callers decide whether that is fatal). A runtime without an audit log (in-process test
        doubles) is not an error."""
        audit = getattr(self.rt, "audit", None)
        if audit is None:
            return True
        try:
            reason = f"daemon.{event}" + (f": {detail}" if detail else "")
            audit.record_authorization(new_id(EntityType.CORRELATION), decision, reason[:500],
                                       actor=self.source)
            return True
        except Exception:
            return False

    def _halted(self) -> bool:
        """Fail closed: any error reading the kill switch counts as halted."""
        try:
            halted = bool(self.rt.kill_switch.status().halted)
        except Exception:
            halted = True
        if halted:
            self._halt_seen = True
        return halted

    @property
    def halt_observed(self) -> bool:
        """True once this run observed a halt (here or in the halt watcher); never cleared,
        not even by resume(). The interlock's clean-exit marker is withheld after such a run."""
        hw_halts = getattr(self.halt_watcher, "halts", 0)
        return self._halt_seen or (type(hw_halts) is int and hw_halts > 0)

    def final_safety_check(self) -> bool:
        """Final fail-closed safety check at exit: True only when the kill switch reads clear now
        and this run never observed a halt."""
        return not self._halted() and not self.halt_observed

    def _latch(self, interrupt_queue: bool = True) -> None:
        self._halt_seen = True
        with self._latch_lock:
            if self._latched:
                return
            self._latched = True
        try:   # WP-05 backstop: also without the watcher thread, a halt kills every registered tree
            from . import procs
            kill_note = f"; killed={procs.kill_all()}"
            errs = procs.drain_errors()
            if errs:
                kill_note += f"; kill_errors={len(errs)}: " + " | ".join(e[:100] for e in errs[-3:])
        except Exception as exc:   # never hidden: the row says the backstop kill itself failed
            kill_note = f"; kill_all FAILED: {type(exc).__name__}"
        self.state.halted = True
        self.state.set_phase("halted")
        self.state.set_current(None)
        self._publish("daemon.halted", {"reason": "kill switch"})
        self._audit("halted", "deny", f"kill switch; ticks={self.state.ticks}{kill_note}")
        if self.presence is not None:
            try:
                self.state.ambient_last = {"halted": self.presence.set_state("halted")}
            except Exception:
                pass
        if interrupt_queue:
            self.queue.interrupt_running("halted")

    def _refresh_queue_view(self) -> None:
        head = [{"id": i.id, "goal": i.goal, "priority": i.priority}
                for i in self.queue.list(QState.QUEUED, limit=5)]
        self.state.set_queue(self.queue.counts(), head)

    def _snapshot_out(self) -> None:
        if self.snapshot_path:
            try:
                self.state.write(self.snapshot_path)
            except OSError:
                pass

    # ---- lifecycle
    def _collect_blockers(self) -> None:
        """Run the preflight once and keep its blockers in the visible state. Fail closed: a
        preflight that raises, or a report that is not a mapping with a list of blockers, is
        itself a blocker."""
        try:
            report = (self._preflight or self.rt.preflight)()
            self.state.preflight_blockers = [str(b) for b in list(report.get("blockers", []))]
        except Exception as exc:
            self.state.preflight_blockers = [f"preflight failed: {type(exc).__name__}"]

    def _preflight_note(self) -> str:
        """Wording for the lifecycle audit row (AUD-1211-022). The kernel preflight is the only
        production path; when an in-process test/sim caller replaced it (constructor `preflight=`
        or `_preflight`), the row must not claim "strict preflight passed": it names the
        replacement instead. Records only: this grants nothing and adds no way to replace it.
        Known limit (disclosed, review wp00c NIT 7): only `_preflight` is looked at. A test that
        patches `rt.preflight` or `core.bootstrap.Runtime.preflight` directly still gets "strict
        preflight passed" in its own (test-only) audit log; the daemon cannot see that patch."""
        fn = self._preflight
        if fn is None:
            return "strict preflight passed"
        name = getattr(fn, "waiver_name", None)
        if not isinstance(name, str) or not name.strip():
            name = getattr(fn, "__qualname__", None) or type(fn).__name__
        name = "".join(ch if ch.isprintable() else "?" for ch in str(name))[:120]
        return (f"PREFLIGHT WAIVER (test/sim only): kernel preflight replaced in-process by "
                f"'{name}'; the replacement reported no blockers; strict kernel preflight NOT "
                "confirmed by this row")

    def _check_start(self, owns_queue: bool = True) -> None:
        """Halt check + strict preflight. Raises DaemonRefused; every refusal is audited.
        owns_queue=False (standalone API): never touch queue rows, another process may own them."""
        if self._halted():
            self._latch(interrupt_queue=owns_queue)
            self._audit("refused", "deny", "kill switch is halted")
            # AUD-1211-017: the refusal is the halt, but `status` and /api/state must still show
            # what else blocks a start (e.g. a host that halts at build because nothing is
            # provisioned). Report only: the read-only preflight changes no decision here.
            self._collect_blockers()
            self._snapshot_out()
            raise DaemonHaltedAtStart("kill switch is halted; operator action required")
        self._collect_blockers()
        if self.state.preflight_blockers:
            self.state.set_phase("refused")
            why = "preflight blockers: " + "; ".join(self.state.preflight_blockers)
            self._audit("refused", "deny", why)
            self._snapshot_out()
            raise DaemonRefused(why)

    def _preflight_label(self) -> str:
        """What the lifecycle audit row may claim about preflight (AUD-1211-022). The kernel
        Runtime.preflight is the strict check; when an injected callable replaced it (in-process
        test/sim callers only), the row names that waiver instead of saying "strict"."""
        # Integration (WP-00c + WP-07/08): ONE wording. Both branches fixed AUD-1211-022; the
        # WP-00c text (_preflight_note: names the replacement, honours `waiver_name`, strips
        # unprintable characters) is the one written to the audit log. This name is kept as an
        # alias so WP-07 callers keep working.
        return self._preflight_note()

    def _sandbox_engine(self) -> Dict[str, Any]:
        """Phase 4 wiring (REVIEW-wp04 F4; Decisions 40/45): run the read-only container-engine
        check once per daemon object and keep its summary in the visible state (`status`
        snapshot, /api/state). A ROOTFUL engine reachable by the daemon user (or one that cannot
        be verified rootless) makes this host ADVISORY: root-owned HALT / governance files are
        not protected from the daemon process.

        Platform-level REPORT only: it does not change the kernel preflight, its blockers or its
        ENFORCED/ADVISORY labels (core/bootstrap.py is not touched) and it blocks nothing
        (tier-1 `sandbox_test_run` has its own gate: `sandbox.verify_runner_rootless`). A
        status that is not advisory proves nothing by itself either: it only means this check
        found no reason to downgrade. FAIL CLOSED in what it says: a check that raises or returns
        something unusable is reported as UNVERIFIED (advisory). Never raises; starts no
        container."""
        if self._engine_summary is not None:
            return self._engine_summary
        try:
            probe = self._engine_probe
            if probe is None:
                from jarvis_platform.sandbox import engine_enforcement_report as probe
            rep = probe()
            if not isinstance(rep, dict) or not isinstance(rep.get("status"), str) \
                    or not isinstance(rep.get("advisory"), bool):
                raise TypeError("engine report has no status/advisory")
        except Exception as exc:
            rep = {"status": "UNVERIFIED", "advisory": True, "engine": None, "rootless": None,
                   "docker_group": None, "label": "container engine check failed",
                   "downgrades": ["kill_switch_os_enforced", "scope_guard_os_enforced"],
                   "verdict": f"ADVISORY - the container engine check failed "
                              f"({type(exc).__name__}); treated as a rootful engine"}
        out = {k: rep.get(k) for k in ("status", "advisory", "engine", "rootless", "docker_group",
                                       "label", "downgrades", "verdict")}
        out["os_enforcement"] = ("ADVISORY on this host (kill switch and ScopeGuard file ownership "
                                 "do not bind the daemon user)" if out["advisory"]
                                 else "not downgraded by the engine check (this check alone does "
                                      "not prove ENFORCED)")
        self._engine_summary = out
        self.state.sandbox_engine = dict(out)
        return out

    def _started_note(self) -> str:
        """The "started" audit row's detail: the preflight wording plus the engine check, both
        bounded so neither can push the other out of the 500-character row."""
        e = self._sandbox_engine()
        note = f"sandbox engine {str(e['status'])[:20]}"
        if e["advisory"]:
            label = "".join(ch if ch.isprintable() else "?" for ch in str(e.get("label") or ""))[:60]
            note += f": OS enforcement ADVISORY on this host ({label})"
        return f"{self._preflight_note()[:330]}; {note}"

    def authorize_missions(self) -> None:
        """Standalone API process (`python -m jarvis_platform api`): the SAME halt check and strict
        preflight as start(), without the loop, crash recovery or session bookkeeping (another
        process may be the daemon that owns the queue). Raises DaemonRefused."""
        self._sandbox_engine()   # shown in /api/state also when the check below refuses
        self._check_start(owns_queue=False)
        if not self._audit("api_authorized", "allow", "standalone api: " + self._preflight_note()):
            self.state.preflight_blockers = ["audit log not writable"]
            self.state.set_phase("refused")
            raise DaemonRefused("audit log not writable: lifecycle event could not be recorded")
        self._audit_objection_log_off()
        self._authorized = True
        self.state.set_phase("api-only")

    def _halt_watch(self, on: bool, owns_queue: bool = True) -> None:
        """WP-05: start/stop the halt watcher (kills running children within about 1 s of a halt).
        It only reads the kill switch. It runs for the lifetime of run() / run_once() (both always
        end in stop()) and of the standalone API; a caller that drives start()/tick() itself gets
        the _latch() backstop instead (trees are killed at the first halted tick).

        Starting is FAIL CLOSED: if the watcher cannot be started, one audit row
        (daemon.halt_watcher_unavailable, deny) is written, missions are refused
        (mission_refusal) and DaemonRefused is raised. Stopping never raises."""
        hw = self.halt_watcher
        if hw is None:
            return
        if not on:
            self._watch_on = False
            try:
                hw.stop()
            except Exception:
                pass
            return
        self._watch_owns_queue = owns_queue
        try:
            hw.interrupt_queue = owns_queue
            hw.start()
            if getattr(hw, "running", True) is not True:
                raise RuntimeError("the watcher thread is not running after start()")
        except Exception as exc:
            self._watch_on = False
            self._watch_error = f"halt watcher unavailable: {type(exc).__name__}: {exc}"[:300]
            self.state.preflight_blockers = [self._watch_error]
            self.state.set_phase("refused")
            self._audit("halt_watcher_unavailable", "deny",
                        f"{self._watch_error}; missions refused in this process")
            self._snapshot_out()
            raise DaemonRefused(self._watch_error) from None
        self._watch_on = True
        self._watch_error = None

    def _check_halt_watch(self) -> None:
        """WP-05 liveness (called by tick): a watcher that should be running but is not is audited
        once per death and restarted; if it cannot be restarted _halt_watch raises DaemonRefused."""
        hw = self.halt_watcher
        if self._watch_on and hw is not None and getattr(hw, "running", True) is not True:
            self._audit("halt_watcher_died", "deny", "the watcher thread was not running; restarting it")
            self._halt_watch(True, self._watch_owns_queue)

    def _audit_objection_log_off(self) -> bool:
        """Owner decision 6 (2026-12-10): an objection log that is off must be visible, never silent.
        Called by every path that lets missions run (start() and the standalone API's
        authorize_missions()). Records only; never blocks. True when a row was written."""
        ol = str(getattr(self.state, "objection_log", "unknown"))
        if ol.startswith("OFF"):
            return self._audit("objection_log_off", "info", ol)
        return False

    def mission_refusal(self) -> Optional[str]:
        """None when missions may run in this process; otherwise the reason they may not.
        Fail closed: not started (preflight never passed), stopped, latched or halted all refuse."""
        if self._latched or self._halted():
            return "halted by kill switch; operator action required"
        if self._stopped:
            return "daemon stopped"
        if self._watch_error:       # WP-05: no missions without the halt watcher (fail closed)
            return self._watch_error
        if not (self._started or self._authorized):
            if self.state.preflight_blockers:
                return "preflight refused: " + "; ".join(self.state.preflight_blockers)
            return "daemon not started: strict preflight has not passed"
        return None

    def _lock_dir(self) -> Optional[str]:
        """The directory the single-instance lock lives in: the one that holds this daemon's
        queue database (production: JARVIS_DATA, which also holds the missions DB and the process
        ledger). With an in-memory queue, the runtime's data directory. None when there is
        neither (in-process test doubles: nothing on disk is shared with another process)."""
        qpath = getattr(self.queue, "path", None)
        if isinstance(qpath, str) and qpath and qpath != ":memory:" and not qpath.startswith("file:"):
            return os.path.dirname(os.path.abspath(qpath))
        data = getattr(self.rt, "data", None)
        return data if isinstance(data, str) and data else None

    def _acquire_instance_lock(self) -> None:
        """JV-REL-1053 R-1 (COUNCIL-fix1215-w10 item 9): take the exclusive OS lock on this
        daemon's data directory BEFORE controller takeover, reaping, or queue and mission
        recovery. All of those assume that the previous queue-owning daemon is dead; the lock is
        what makes that true. FAIL CLOSED: when another daemon holds the lock, or the lock file
        cannot be opened or locked, DaemonAlreadyRunning is raised and nothing else has been
        done: no ledger, no reaper, no queue or mission row touched. The refusal is audited; the
        status snapshot is NOT rewritten (it belongs to the daemon that is running)."""
        if self._instance_lock is not None:
            return                                   # this object already holds it
        folder = self._lock_dir()
        if folder is None:
            return
        path = os.path.join(folder, LOCK_FILE)
        try:
            self._instance_lock = _InstanceLock(path)
        except Exception as exc:
            why = (f"another daemon holds the data directory lock, or it could not be taken "
                   f"({type(exc).__name__}): {path}")
            self.state.preflight_blockers = [why[:300]]
            self.state.set_phase("refused")
            self._audit("refused", "deny", why)
            raise DaemonAlreadyRunning(why) from None

    def _release_instance_lock(self) -> None:
        lock, self._instance_lock = self._instance_lock, None
        if lock is not None:
            lock.release()

    def start(self) -> None:
        """Single-instance lock, preflight (read-only), halt check, crash recovery, identity
        recall. The lock (JV-REL-1053 R-1) is kept until stop() has finished; a start that fails
        for any reason releases it."""
        self._acquire_instance_lock()
        try:
            self._start_locked()
        except BaseException:
            self._release_instance_lock()
            raise

    def _start_locked(self) -> None:
        self._take_controller_role()   # Council S1: ledger + this daemon's own containers only
        self._reap_leftovers()   # WP-05: before the halt check, so a refused start reaps too
        self._sandbox_engine()   # Phase 4: in the state / snapshot also when the start is refused
        self._check_start()
        # the row records the engine check too (rootful engine = ADVISORY host)
        if not self._audit("started", "allow", self._started_note()):
            self.state.preflight_blockers = ["audit log not writable"]
            self.state.set_phase("refused")
            self._snapshot_out()
            raise DaemonRefused("audit log not writable: daemon start could not be recorded")
        self._audit_objection_log_off()
        n =self.queue.interrupt_running("daemon restarted while running; not re-run without operator")
        if n:
            self._audit("recovered", "info", f"{n} item(s) left RUNNING marked INTERRUPTED; not re-run")
        self._recover_missions()
        if self.identity is not None:
            self.state.recalled = self.identity.recall()
            self.state.greeting = self.identity.greeting()
        if self.world is not None:
            self.state.world = self.world.status()
        if self.presence is not None:
            self.state.ambient = self.presence.status()   # configuration only; sends nothing
        self._started = True
        self.state.set_phase("running")
        self.state.set_current(None)
        now = self.clock()
        self._last = {"heartbeat": now, "initiative": now, "reflect": now}
        self._refresh_queue_view()
        self._publish("daemon.started", {"interrupted": n, "greeting": self.state.greeting})
        self._snapshot_out()

    def _recover_missions(self) -> int:
        """JV-REL-1053: a mission this daemon was running when it died stays `running` (or
        `revising`) in the missions DB for ever: nothing will ever move it. At start, such
        missions OWNED BY THIS CONTROLLER (owner column = MISSION_OWNER, or named by one of this
        daemon's own queue rows) become FAILED with the reason "interrupted by restart", and one
        audit row records them. Missions of another controller (the standalone API runs its own)
        and every terminal record are not touched. Not re-run. Never raises; a store without the
        recovery call (in-process test doubles) is skipped.

        Known limits (COUNCIL-fix1215-w10 item 9, R-2 ACCEPT-RISK):
        * a mission started in-process through the API of a `daemon --api` process, outside the
          queue, has no owner and no queue row names it. It is outside queue recovery: a restart
          leaves it RUNNING / REVISING, so it can remain stale.
        * a recovery error is audited (`daemon.mission_recovery_failed`, deny) and startup
          CONTINUES: the stale missions then stay as they were until a later start.
        Start() holds the data-directory lock (R-1) while this runs, so no live queue-owning
        daemon's missions can be failed here."""
        fail = getattr(getattr(self.engine, "store", None), "fail_interrupted", None)
        if not callable(fail):
            return 0
        try:
            ids = fail(MISSION_OWNER, INTERRUPTED_BY_RESTART, also_ids=self.queue.mission_ids())
        except Exception as exc:
            self._audit("mission_recovery_failed", "deny",
                        f"stale missions could not be marked FAILED: {type(exc).__name__}")
            return 0
        if ids:
            self._audit("missions_recovered", "info",
                        f"{len(ids)} mission(s) left RUNNING/REVISING marked FAILED "
                        f"({INTERRUPTED_BY_RESTART}); not re-run: " + ", ".join(ids[:8])
                        + (" ..." if len(ids) > 8 else ""))
        return len(ids)

    def _take_controller_role(self) -> None:
        """Queue-owning daemon start only (Council COUNCIL-m1-safety-r1 S1): write tracked
        process groups to this daemon's ledger, label the containers this process starts
        jarvis.controller=daemon, and remove leftover containers carrying THAT label (a previous
        daemon's), never a standalone API's or another controller's. Never raises."""
        if self.proc_ledger:
            try:
                from . import procs
                procs.configure_ledger(self.proc_ledger)
            except Exception as exc:
                self._audit("reap_failed", "deny", f"process ledger not configured: {type(exc).__name__}")
        if not self.reap_containers:
            return
        try:
            from jarvis_platform import sandbox
            sandbox.set_controller(sandbox.DAEMON_CONTROLLER)
            n = sandbox.startup_reap(controller=sandbox.DAEMON_CONTROLLER)
        except Exception as exc:
            self._audit("reap_failed", "deny", f"container reaper failed: {type(exc).__name__}")
            return
        if n:
            self._audit("reaped", "info", f"{n} leftover sandbox container(s) of a previous daemon removed")

    def _reap_leftovers(self) -> None:
        """WP-05 controller-death recovery: a daemon that was killed hard could not stop what it
        had started. Kill those leftover process groups now (procs.reap_leftovers: POSIX ledger;
        on Windows the old daemon's task jobs already died with it). Audited when anything was
        found; never raises (start() goes on to its own fail-closed checks). Only start() calls
        this: the standalone API does not own the processes of a running daemon."""
        try:
            from . import procs
            n = procs.reap_leftovers()
            errs = procs.drain_errors() if n else []
        except Exception as exc:
            # JV-REL-1054: a reap that cannot be verified refuses the start (leftover process
            # groups of a previous daemon may still run; their ledger entries are kept)
            self._audit("reap_failed", "deny", f"leftover process check failed: {type(exc).__name__}")
            raise DaemonRefused(f"leftover process reap could not be verified: "
                                f"{type(exc).__name__}: {str(exc)[:160]}") from None
        if n:
            self._audit("reaped", "info", f"{n} leftover process tree(s) of a previous daemon killed"
                        + (f"; errors={len(errs)}: " + " | ".join(e[:100] for e in errs[-3:]) if errs else ""))

    def resume(self, operator: bool = False) -> None:
        """Only an operator may clear a halt latch, and only if the kill switch is clear."""
        if operator is not True:
            raise PermissionError("resume requires operator=True")
        if self._halted():
            raise DaemonRefused("kill switch still halted")
        self._latched = False
        self.state.halted = False
        self.state.set_phase("running")

    def request_stop(self, *_a: Any) -> None:
        self._stop.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    def stop(self) -> None:
        """Shutdown. The single-instance lock (JV-REL-1053 R-1) is released last, also when a
        shutdown step raises: a successor may start only after this daemon is done."""
        try:
            self._stop_locked()
        finally:
            self._release_instance_lock()

    def _stop_locked(self) -> None:
        self._stopped = True
        self._halt_watch(False)
        # A halt stays visible: `status` and the API must say "halted", not "stopped".
        self.state.set_phase("halted" if self._latched else "stopped")
        self.state.set_current(None)
        self._publish("daemon.stopped", {"ticks": self.state.ticks})
        self._audit("stopped", "info", f"ticks={self.state.ticks}; halted={self._latched}")
        if self.world is not None:
            try:
                self.world.world.flush()
            except Exception:
                pass
        if self.identity is not None and self.state.ticks:
            try:
                self.identity.remember_session(f"daemon ran {self.state.ticks} ticks")
            except Exception:
                pass
        self._snapshot_out()

    # ---- the unit of work
    def tick(self) -> Dict[str, Any]:
        res: Dict[str, Any] = {"ran": [], "notices": [], "heartbeat": False, "reflected": False,
                               "halted": False, "due": []}
        if not self._started:
            raise RuntimeError("start() first")
        if self._stop.is_set():
            return res
        self._check_halt_watch()
        if self._latched or self._halted():
            self._latch()
            res["halted"] = True
            self.state.tick_done()
            self._snapshot_out()
            return res
        for _ in range(self.max_missions_per_tick):
            if self._stop.is_set():
                break
            item = self.queue.claim_next()
            if item is None:
                break
            res["ran"].append(self._run_item(item))
            if self._latched:
                res["halted"] = True
                break
        now = self.clock()
        if not self._latched:
            if self.initiative and now - self._last["initiative"] >= self.initiative_interval:
                self._last["initiative"] = now
                for n in self.initiative.check():
                    self.state.add_notice({**asdict(n), "at": now, **self._deliver(n)})
                    res["notices"].append(n.key)
            if self.reflection and now - self._last["reflect"] >= self.reflect_interval:
                self._last["reflect"] = now
                self.state.set_reflection(self._reflect())
                res["reflected"] = True
        if now - self._last["heartbeat"] >= self.heartbeat_interval:
            self._last["heartbeat"] = now
            self._publish("daemon.heartbeat", {"ticks": self.state.ticks,
                                               "queue": self.queue.counts(),
                                               "phase": self.state.phase})
            res["heartbeat"] = True
        if self.scheduler is not None and not self._latched:
            # A scheduler failure must not kill the tick, and must not be silent either (audit
            # 2026-12-10): it is reported in the tick result; a check_due() exception also goes on the
            # bus, once per distinct error (per-row errors are published by the Scheduler itself).
            sched_err = raised = None
            try:
                due = list(self.scheduler.check_due())
                rows = getattr(self.scheduler, "last_errors", None)
                if rows:
                    sched_err = "; ".join(f"item {e.get('id')}: {e.get('error')}" for e in rows[:5])[:500]
            except Exception as exc:
                due = []
                sched_err = raised = f"{type(exc).__name__}: {str(exc)[:200]}"
            if sched_err:
                res["scheduler_error"] = sched_err
            if raised and raised != getattr(self, "_sched_raised", None):
                self._publish("schedule.error", {"error": raised})
            self._sched_raised = raised
            if due:
                res["due"] = due
                self._publish("schedule.due", {"items": due})
        if self.world is not None:
            res["world"] = self._world_step(res)
        self._refresh_queue_view()
        self.state.tick_done()
        self._snapshot_out()
        return res

    def _deliver(self, notice) -> Dict[str, Any]:
        """Send one notice through ambient presence; {} when none is wired. Never raises."""
        if self.presence is None:
            return {}
        try:
            return {"delivery": self.presence.notice(notice.message, notice.severity, notice.kind)}
        except Exception as exc:
            return {"delivery": {"presence": f"failed: {type(exc).__name__}"}}

    def _world_step(self, res: Dict[str, Any]) -> Dict[str, Any]:
        """One bounded World Model step: translate this tick's events + daemon health into world.*
        events, apply them, save if changed. Initiative sees the result on its next check."""
        try:
            out = self.world.step({"phase": self.state.phase, "halted": self._latched,
                                   "queue": self.queue.counts(),
                                   "has_scheduler": self.scheduler is not None,
                                   "scheduler_error": res.get("scheduler_error")})
            self.state.world = self.world.status()
            return out
        except Exception as exc:
            return {"error": f"{type(exc).__name__}"}

    def _run_item(self, item) -> Dict[str, Any]:
        """One queued mission through the Mission Engine (-> MissionRunner -> the five gates)."""
        self.state.set_current({"queue_id": item.id, "goal": item.goal})
        mid = ""
        try:
            mid = self.engine.create(item.goal)
            self.queue.set_mission(item.id, mid)
            try:   # JV-REL-1053: mark the mission as this daemon's (restart recovery reads it)
                self.engine.store.set_owner(mid, MISSION_OWNER)
            except Exception:
                pass   # the queue row above names it too; recovery also goes by that
            self.state.set_current({"queue_id": item.id, "goal": item.goal, "mission_id": mid})
            # WP-02 task intake: a task submitted with a repo/budget carries them to the mission as
            # context["task"] = {"id", "repo", "budget"} (read by the workspace, budget and report
            # packages). An internal enqueue() without them keeps the old call.
            task = task_context(item)
            # JV-GOV-101: the queue boundary. Every queued mission (with or without a task
            # repository) is planned, revised and dispatched inside the fixed queued-mission
            # action set; the scope is gone again before this method returns.
            from jarvis_platform.task_wiring import queue_mission_scope
            with queue_mission_scope():
                rec = self.engine.run(mid, {"task": task}) if task else self.engine.run(mid)
            ok = str(getattr(rec.state, "value", rec.state)).upper() == "DONE"
            reason = getattr(rec, "reason", "")
        except SystemHalted:
            ok, reason = False, "halted by kill switch"
        except Exception as exc:
            ok, reason = False, f"{type(exc).__name__}: {exc}"
        # REVIEW-features S5: the stored queue reason is redacted before it is written (exception
        # text and WP-06 _stop reasons can carry secrets); the API task view redacts again
        from .intake import redact_text
        reason = redact_text(reason)
        try:   # WP-05: the mission is over; later processes are not attributed to it
            from . import procs
            procs.set_current_task(None)
        except Exception:
            pass
        if not ok and self._halted():
            self._latch()
            self.queue.finish(item.id, QState.INTERRUPTED, reason or "halted")
            outcome = "INTERRUPTED"
        else:
            self.queue.finish(item.id, QState.DONE if ok else QState.FAILED, reason)
            outcome = "DONE" if ok else "FAILED"
            if self.initiative:
                self.initiative.record_outcome(ok)
            if self.reflection and item.strategy:
                try:
                    self.reflection.record_outcome(mid or str(item.id), item.strategy, ok)
                except Exception:
                    pass
        self.state.set_current(None)
        return {"queue_id": item.id, "mission_id": mid, "outcome": outcome, "reason": reason}

    def _reflect(self) -> str:
        try:
            block = self.reflection.lessons_block()
            active = self.reflection.active_strategies()
        except Exception as exc:
            return f"reflection failed: {type(exc).__name__}"
        return f"strategies={list(active)}; lessons={block or 'none'}"

    # ---- loop
    def run(self, install_signals: bool = True, hold_on_halt: bool = False) -> None:
        """hold_on_halt (used by `daemon --api`): after a halt the loop keeps idling instead of
        returning, so the in-process API can go on serving status. A latched tick runs nothing:
        no mission, no initiative, no scheduler. Only a stop request (SIGTERM/SIGINT) ends it."""
        if install_signals and threading.current_thread() is threading.main_thread():
            for sig in (getattr(signal, "SIGTERM", None), signal.SIGINT):
                if sig is not None:
                    try:
                        signal.signal(sig, self.request_stop)
                    except (ValueError, OSError):
                        pass
        self.start()
        try:
            self._halt_watch(True)
            while not self._stop.is_set():
                self.tick()
                if self._latched and not hold_on_halt:
                    break  # a halt ends the loop; an operator must restart/resume
                self.sleep(self.poll_interval)
        finally:
            self.stop()

    def run_once(self) -> Dict[str, Any]:
        """The `once` verb: start(), ONE tick with the halt watcher running, stop(). A halt tripped
        during that tick's long step is acted on within about 1 s, as in run(); the watcher thread
        cannot outlive the call (stop() is in the finally)."""
        self.start()
        try:
            self._halt_watch(True)
            return self.tick()
        finally:
            self.stop()
