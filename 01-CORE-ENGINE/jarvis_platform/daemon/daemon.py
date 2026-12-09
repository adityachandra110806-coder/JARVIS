"""JarvisDaemon: the always-on loop. tick() is the unit of work; run() just repeats it."""
from __future__ import annotations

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
from .queue import MissionQueue, QState
from .state import DaemonState


class DaemonRefused(RuntimeError):
    """Startup refused (halted, or strict preflight blockers)."""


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
                 snapshot_path: Optional[str] = None, source: str = "daemon") -> None:
        self.rt, self.engine, self.queue, self.bus = rt, engine, queue, bus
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
        self._started = False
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

    def _halted(self) -> bool:
        """Fail closed: any error reading the kill switch counts as halted."""
        try:
            return bool(self.rt.kill_switch.status().halted)
        except Exception:
            return True

    def _latch(self) -> None:
        if not self._latched:
            self._latched = True
            self.state.halted = True
            self.state.set_phase("halted")
            self.state.set_current(None)
            self._publish("daemon.halted", {"reason": "kill switch"})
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
    def start(self) -> None:
        """Preflight (read-only), halt check, crash recovery, identity recall."""
        if self._halted():
            self._latch()
            self._snapshot_out()
            raise DaemonRefused("kill switch is halted; operator action required")
        try:
            report = (self._preflight or self.rt.preflight)()
            self.state.preflight_blockers = list(report.get("blockers", []))
        except Exception as exc:
            report = None
            self.state.preflight_blockers = [f"preflight failed: {type(exc).__name__}"]
        if self.state.preflight_blockers:
            self.state.set_phase("refused")
            self._snapshot_out()
            raise DaemonRefused("preflight blockers: " + "; ".join(self.state.preflight_blockers))
        n = self.queue.interrupt_running("daemon restarted while running; not re-run without operator")
        if self.identity is not None:
            self.state.recalled = self.identity.recall()
            self.state.greeting = self.identity.greeting()
        self._started = True
        self.state.set_phase("running")
        self.state.set_current(None)
        now = self.clock()
        self._last = {"heartbeat": now, "initiative": now, "reflect": now}
        self._refresh_queue_view()
        self._publish("daemon.started", {"interrupted": n, "greeting": self.state.greeting})
        self._snapshot_out()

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
        self.state.set_phase("stopped")
        self.state.set_current(None)
        self._publish("daemon.stopped", {"ticks": self.state.ticks})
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
                    self.state.add_notice({**asdict(n), "at": now})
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
        self._refresh_queue_view()
        self.state.tick_done()
        self._snapshot_out()
        return res

    def _run_item(self, item) -> Dict[str, Any]:
        """One queued mission through the Mission Engine (-> MissionRunner -> the five gates)."""
        self.state.set_current({"queue_id": item.id, "goal": item.goal})
        mid = ""
        try:
            mid = self.engine.create(item.goal)
            self.queue.set_mission(item.id, mid)
            self.state.set_current({"queue_id": item.id, "goal": item.goal, "mission_id": mid})
            rec = self.engine.run(mid)
            ok = str(getattr(rec.state, "value", rec.state)).upper() == "DONE"
            reason = getattr(rec, "reason", "")
        except SystemHalted:
            ok, reason = False, "halted by kill switch"
        except Exception as exc:
            ok, reason = False, f"{type(exc).__name__}: {exc}"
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
    def run(self, install_signals: bool = True) -> None:
        if install_signals and threading.current_thread() is threading.main_thread():
            for sig in (getattr(signal, "SIGTERM", None), signal.SIGINT):
                if sig is not None:
                    try:
                        signal.signal(sig, self.request_stop)
                    except (ValueError, OSError):
                        pass
        self.start()
        try:
            while not self._stop.is_set():
                self.tick()
                if self._latched:
                    break  # a halt ends the loop; an operator must restart/resume
                self.sleep(self.poll_interval)
        finally:
            self.stop()
