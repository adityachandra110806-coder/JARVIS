"""Mission Engine: CREATED -> PLANNED -> RUNNING -> (REVISING) -> DONE|FAILED|CANCELLED.

Every step is executed by MissionRunner.run_step() (injected via `runner_factory`);
the engine adds persistence, bus events, ledger records, a kill-switch check before
every step, and bounded revision. It never dispatches anything itself and a gate
refusal (DENIED/BLOCKED/ESCALATED) fails the mission: it is never revised around.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Protocol, Tuple

from core.identity import EntityType, new_id
from core.mission_runner import StepStatus, next_index
from core.plan_safety import PlanRejected, validate_plan_graph
from core.safety import SystemHalted
from core.objection import ObjectionCategory

from jarvis_platform import task_wiring as _wiring        # Phase 4: the one task key + task scope
from jarvis_platform.bus import Envelope, new_correlation_id
from jarvis_platform.evidence import store as _evidence   # WP-07: step + mission evidence
from . import gates as _gates
from .objection_hook import ObjectionHook


class MissionError(RuntimeError):
    pass


# MissionRunner._ask_approval's wording when no approver is injected (pinned by a platform test).
NO_APPROVER_MARK = "no approver configured"
AWAITING_APPROVAL = "awaiting approval: no approver configured (F-102 pending)"


def _is_non_retriable(error: Any) -> bool:
    from jarvis_platform.tools.outcome import is_non_retriable
    return is_non_retriable(error)


class MissionState(str, Enum):
    CREATED = "created"
    PLANNED = "planned"
    RUNNING = "running"
    REVISING = "revising"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL = {MissionState.DONE, MissionState.FAILED, MissionState.CANCELLED}
_ALLOWED = {
    MissionState.CREATED: {MissionState.PLANNED, MissionState.FAILED, MissionState.CANCELLED},
    MissionState.PLANNED: {MissionState.RUNNING, MissionState.FAILED, MissionState.CANCELLED},
    MissionState.RUNNING: {MissionState.DONE, MissionState.FAILED, MissionState.REVISING,
                           MissionState.CANCELLED},
    MissionState.REVISING: {MissionState.RUNNING, MissionState.FAILED, MissionState.CANCELLED},
    MissionState.DONE: set(), MissionState.FAILED: set(), MissionState.CANCELLED: set(),
}


class PlannerLike(Protocol):
    def plan(self, goal: str, context: Dict[str, Any]) -> Dict[str, Any]: ...


class StepRunnerLike(Protocol):
    def run_step(self, step: Dict[str, Any], index: int = 0) -> Any: ...


@dataclass(frozen=True)
class MissionRecord:
    mission_id: str
    goal: str
    state: MissionState
    correlation_id: str
    plan: Optional[Dict[str, Any]]
    retries: int
    reason: str
    created_at: float
    updated_at: float


class MissionStore:
    def __init__(self, path: str = ":memory:") -> None:
        self._lock = threading.RLock()
        self.path = path
        self._c = sqlite3.connect(path, check_same_thread=False)
        self._c.executescript("""
        CREATE TABLE IF NOT EXISTS missions (
          mission_id TEXT PRIMARY KEY, goal TEXT NOT NULL, state TEXT NOT NULL,
          correlation_id TEXT NOT NULL, plan_json TEXT, retries INTEGER NOT NULL DEFAULT 0,
          reason TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, updated_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS mission_steps (
          seq INTEGER PRIMARY KEY AUTOINCREMENT, mission_id TEXT NOT NULL, idx INTEGER NOT NULL,
          step_id TEXT, status TEXT NOT NULL, reason TEXT, at REAL NOT NULL, gates_json TEXT);
        """)
        cols = [r[1] for r in self._c.execute("PRAGMA table_info(mission_steps)")]
        if "gates_json" not in cols:  # databases created before per-gate recording
            self._c.execute("ALTER TABLE mission_steps ADD COLUMN gates_json TEXT")
        # JV-PERF-609: every step read is "WHERE mission_id=?"; idempotent, also on an old DB.
        self._c.execute("CREATE INDEX IF NOT EXISTS ix_mission_steps_mid ON mission_steps(mission_id)")
        # JV-REL-1053: which controller runs the mission ('' = not recorded: rows written before
        # this column existed, and engines no controller has claimed).
        if "owner" not in [r[1] for r in self._c.execute("PRAGMA table_info(missions)")]:
            try:
                self._c.execute("ALTER TABLE missions ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                # another process (daemon + standalone API) added it between the check and the ALTER
                if "owner" not in [r[1] for r in self._c.execute("PRAGMA table_info(missions)")]:
                    raise
        self._c.commit()
        # WP-07: correlation_id, returncode, stdout_tail, stderr_tail, evidence_json + mission_evidence
        _evidence.ensure_schema(self._c)

    def create(self, mission_id: str, goal: str, correlation_id: str) -> None:
        now = time.time()
        with self._lock:
            self._c.execute("INSERT INTO missions (mission_id,goal,state,correlation_id,created_at,updated_at)"
                            " VALUES (?,?,?,?,?,?)",
                            (mission_id, goal, MissionState.CREATED.value, correlation_id, now, now))
            self._c.commit()

    def get(self, mission_id: str) -> Optional[MissionRecord]:
        with self._lock:
            r = self._c.execute("SELECT mission_id,goal,state,correlation_id,plan_json,retries,reason,"
                                "created_at,updated_at FROM missions WHERE mission_id=?",
                                (mission_id,)).fetchone()
        if not r:
            return None
        return MissionRecord(r[0], r[1], MissionState(r[2]), r[3], json.loads(r[4]) if r[4] else None,
                             r[5], r[6], r[7], r[8])

    def update(self, mission_id: str, **fields: Any) -> None:
        cols = {"state": lambda v: v.value, "plan": None, "retries": None, "reason": None}
        sets, vals = ["updated_at=?"], [time.time()]
        for k, v in fields.items():
            if k not in cols:
                raise KeyError(k)
            if k == "plan":
                sets.append("plan_json=?"); vals.append(json.dumps(v, sort_keys=True, default=str))
            elif k == "state":
                sets.append("state=?"); vals.append(v.value)
            else:
                sets.append(f"{k}=?"); vals.append(v)
        vals.append(mission_id)
        with self._lock:
            self._c.execute(f"UPDATE missions SET {','.join(sets)} WHERE mission_id=?", vals)
            self._c.commit()

    def log_step(self, mission_id: str, idx: int, step_id: str, status: str, reason: str,
                 gates: Optional[Dict[str, Any]] = None, *, correlation_id: Optional[str] = None,
                 returncode: Optional[int] = None, stdout_tail: Optional[str] = None,
                 stderr_tail: Optional[str] = None, evidence: Optional[Dict[str, Any]] = None) -> None:
        """One step row. The keyword fields are the WP-07 evidence columns (see evidence/store.py)."""
        with self._lock:
            _evidence.insert_step(self._c, mission_id, idx, step_id, status, reason, gates,
                                  correlation_id=correlation_id, returncode=returncode,
                                  stdout_tail=stdout_tail, stderr_tail=stderr_tail, evidence=evidence)

    def step_records(self, mission_id: str) -> List[Dict[str, Any]]:
        """Full step rows (dicts) including the evidence columns, oldest first."""
        with self._lock:
            return _evidence.read_steps(self._c, mission_id)

    def set_mission_evidence(self, mission_id: str, *, task_id: Optional[str] = None,
                             diff: Optional[Dict[str, Any]] = None) -> None:
        """Link a mission to its task id and/or store the final workspace diff (WP-07)."""
        with self._lock:
            _evidence.upsert_mission_evidence(self._c, mission_id, task_id=task_id, diff=diff)

    def mission_evidence(self, mission_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return _evidence.read_mission_evidence(self._c, mission_id)

    def read(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        """Run a read-only function against this store's connection, under its lock."""
        with self._lock:
            return fn(self._c)

    # ---- JV-REL-1053: mission ownership + restart recovery
    def set_owner(self, mission_id: str, owner: str) -> None:
        """Record which controller runs this mission (the queue-owning daemon marks its own)."""
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("owner must be a non-empty string")
        with self._lock:
            self._c.execute("UPDATE missions SET owner=? WHERE mission_id=?", (owner, mission_id))
            self._c.commit()

    def owner(self, mission_id: str) -> Optional[str]:
        with self._lock:
            r = self._c.execute("SELECT owner FROM missions WHERE mission_id=?",
                                (mission_id,)).fetchone()
        return r[0] if r else None

    def fail_interrupted(self, owner: str, reason: str,
                         also_ids: Optional[List[str]] = None) -> List[str]:
        """Restart recovery for ONE controller: every mission still RUNNING or REVISING that
        this controller owns (owner column, or an id in `also_ids`: missions the controller's
        own queue rows name) becomes FAILED with `reason`. Returns the ids changed, oldest
        first. A mission of any other owner, and every terminal / created / planned record, is
        left exactly as it is. The UPDATE is conditional on the state, so a second call (a
        repeated startup) changes nothing."""
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("owner must be a non-empty string")
        stale = (MissionState.RUNNING.value, MissionState.REVISING.value)
        extra = {i for i in (also_ids or []) if isinstance(i, str) and i}
        changed: List[str] = []
        with self._lock:
            rows = self._c.execute(
                "SELECT mission_id, owner FROM missions WHERE state IN (?,?) ORDER BY created_at",
                stale).fetchall()
            now = time.time()
            for mid, row_owner in rows:
                # a queue-named mission is this controller's unless another owner is recorded
                if row_owner != owner and not (mid in extra and not row_owner):
                    continue
                cur = self._c.execute(
                    "UPDATE missions SET state=?, reason=?, updated_at=? "
                    "WHERE mission_id=? AND state IN (?,?)",
                    (MissionState.FAILED.value, str(reason)[:500], now, mid) + stale)
                if cur.rowcount > 0:
                    changed.append(mid)
            self._c.commit()
        return changed

    def steps(self, mission_id: str) -> List[tuple]:
        with self._lock:
            return self._c.execute("SELECT idx,step_id,status,reason FROM mission_steps "
                                   "WHERE mission_id=? ORDER BY seq", (mission_id,)).fetchall()

    def step_gates(self, mission_id: str) -> List[Optional[Dict[str, Any]]]:
        """Per-gate results recorded with each step (same order as steps()); None for old rows."""
        with self._lock:
            rows = self._c.execute("SELECT gates_json FROM mission_steps WHERE mission_id=? ORDER BY seq",
                                   (mission_id,)).fetchall()
        return [json.loads(r[0]) if r[0] else None for r in rows]

    def list(self, state: Optional[MissionState] = None) -> List[str]:
        with self._lock:
            q, a = "SELECT mission_id FROM missions", ()
            if state:
                q, a = q + " WHERE state=?", (state.value,)
            return [r[0] for r in self._c.execute(q + " ORDER BY created_at", a)]


HALTED_REASON = "halted by kill switch"


class MissionEngine:
    def __init__(self, *, rt: Any, planner: PlannerLike,
                 runner_factory: Callable[[str], StepRunnerLike],
                 store: Optional[MissionStore] = None, bus: Any = None, ledger: Any = None,
                 objections: Optional[ObjectionHook] = None, max_retries: int = 2, reflection: Any = None,
                 source: str = "mission_engine") -> None:
        self.rt, self.planner, self.runner_factory = rt, planner, runner_factory
        self.store = store or MissionStore()
        self.bus, self.ledger = bus, ledger
        self.objections = objections or ObjectionHook(None)
        self.max_retries = max(0, int(max_retries))
        self.reflection = reflection
        self.source = source
        self._cancel: set = set()
        self._tasks: Dict[str, Any] = {}   # WP-07: mission id -> context["task"] while it runs
        self._keys: Dict[str, str] = {}    # mission id -> task key (task_wiring.task_key) while it runs

    # ------------------------------------------------------------ helpers
    def _emit(self, rec_corr: str, etype: str, payload: Dict[str, Any]) -> None:
        if self.bus is None:
            return
        try:
            self.bus.publish(Envelope(type=etype, source=self.source, correlation_id=rec_corr,
                                      payload=payload).validate())
        except Exception:  # eventing must never change mission outcome
            pass

    def _emit_gates(self, corr: str, mid: str, step_id: str, gates: Dict[str, Any]) -> None:
        for g, r in gates.items():
            self._emit(corr, "gate.result", {"mission_id": mid, "step_id": step_id, "gate": g,
                                              "result": r["result"], "reason": r.get("reason", "")})

    def _ledger(self, decision_id: str, payload: Dict[str, Any]) -> None:
        if self.ledger is None:
            return
        rec = self.ledger.propose(decision_id, payload)
        self.ledger.commit(rec.decision_key)

    def _move(self, mid: str, new: MissionState, **extra: Any) -> MissionRecord:
        rec = self.store.get(mid)
        if rec is None:
            raise MissionError(f"unknown mission {mid}")
        if new not in _ALLOWED[rec.state]:
            raise MissionError(f"illegal transition {rec.state.value} -> {new.value}")
        if isinstance(extra.get("reason"), str):
            # WP-07: a reason can quote a tool's own error text; it is stored (and emitted) redacted
            extra["reason"] = _evidence.redact_text(extra["reason"])
        self.store.update(mid, state=new, **extra)
        self._emit(rec.correlation_id, f"mission.{new.value}",
                   {"mission_id": mid, "from": rec.state.value, **{k: v for k, v in extra.items()
                                                                  if k == "reason"}})
        return self.store.get(mid)

    @staticmethod
    def _steps_of(plan: Dict[str, Any]) -> List[Dict[str, Any]]:
        steps = plan.get("steps") if isinstance(plan, dict) else None
        if not isinstance(steps, list):
            raise PlanRejected("plan has no steps list")
        return steps

    # ------------------------------------------------------------ lifecycle
    def create(self, goal: str) -> str:
        if not isinstance(goal, str) or not goal.strip():
            raise MissionError("goal required")
        mid = new_id(EntityType.MISSION)
        corr = new_correlation_id()
        self.store.create(mid, goal, corr)
        self._emit(corr, "mission.created", {"mission_id": mid})
        return mid

    def _stop_reason(self, mid: str, where: str) -> Optional[Tuple[MissionState, str]]:
        """JV-REL-103 (Council fix1215-w1 item 4): the stop check made before every planner call
        and before worktree setup. A cancelled mission -> (CANCELLED, ...); a HALT, or a kill
        switch that cannot be read (fail closed) -> (FAILED, "halted by kill switch"); None =
        go on. Nothing is started, and no model call is made, once this returns a stop."""
        if mid in self._cancel:
            return MissionState.CANCELLED, "cancelled by operator"
        try:
            self.rt.kill_switch.assert_running(f"mission {mid} {where}")
        except Exception:   # SystemHalted, or an unreadable kill switch: both stop the mission
            return MissionState.FAILED, HALTED_REASON
        return None

    def plan(self, mid: str, context: Optional[Dict[str, Any]] = None) -> MissionRecord:
        rec = self.store.get(mid)
        stop = self._stop_reason(mid, "first plan")
        if stop is not None:   # no provider call after a HALT or a cancel (JV-REL-103)
            if rec is not None and rec.state in TERMINAL:
                return rec
            return self._move(mid, stop[0], reason=stop[1])
        try:
            # context["task"] (task id, repo path, budget) is never shown to the planner
            plan = self.planner.plan(rec.goal, _wiring.planner_context(context))
            validate_plan_graph(self._steps_of(plan))
        except SystemHalted:   # the provider boundary refused: a halted failure, not a bad plan
            return self._move(mid, MissionState.FAILED, reason=HALTED_REASON)
        except Exception as exc:
            why = f"planning failed: {type(exc).__name__}"
            if type(exc).__name__ in ("PlanRefused", "PlanRejected"):   # validator text, bounded
                why += f": {str(exc)[:200]}"
            return self._move(mid, MissionState.FAILED, reason=why)
        self._ledger(f"{mid}:plan", {"mission_id": mid, "plan": plan})
        return self._move(mid, MissionState.PLANNED, plan=plan)

    def cancel(self, mid: str) -> None:
        self._cancel.add(mid)
        rec = self.store.get(mid)
        if rec and rec.state not in TERMINAL and rec.state is not MissionState.RUNNING:
            self._move(mid, MissionState.CANCELLED, reason="cancelled by operator")

    # --- WP-06 budget hook (jarvis_platform.budget.hook.MissionBudgetHook, set by build_daemon; None =
    # no budget supervision, e.g. unit tests). The hook owns every budget decision; the engine only calls it.
    budget: Any = None

    def _budget_check(self, mid: str, kind: str) -> None:
        if self.budget is not None:
            self.budget.check(mid, kind)   # raises BudgetExceeded -> the hook ends the mission

    def run(self, mid: str, context: Optional[Dict[str, Any]] = None) -> MissionRecord:
        """Plan if needed, then execute to a terminal state. Gate refusals are final.

        Integration wrapper chain (one chain for WP-06 + WP-03):
        run() -> budget hook (outermost, WP-06) -> task scope / repo isolation (WP-03) -> _run() loop.
        A budget stop raised inside the loop leaves the task scope first (diff captured, worktree
        released by task_scope's finally), then the budget hook ends the mission."""
        if self.budget is None:
            return self._run_scoped(mid, context)
        return self.budget.run(self, mid, context, self._run_scoped)

    def _run_scoped(self, mid: str, context: Optional[Dict[str, Any]] = None) -> MissionRecord:
        # --- WP-03 hook (repo isolation, AUD-1211-005): with context["task"]["repo"] set, every
        # tool of this mission is confined to a per-task worktree for the whole run (diff captured
        # and worktree released at the end). No task repo: no-op. A setup failure FAILS the
        # mission (fail closed): it never falls back to the global workspace or the original repo.
        #
        # --- Phase 4 wiring (task_wiring.py): ONE task key (queue task id, else mission id) for
        # isolation, procs, budget and sandbox. With a task worktree, task_runtime binds sandbox
        # routing, sandboxed test runs and the process registry to that key IN THIS THREAD (the one
        # that dispatches the steps) and removes them at mission end. After the scope has closed,
        # the WP-07 mission-end diff is taken from the record the scope wrote
        # (isolation.last_result): also when a budget stop or a failure ends the mission.
        from jarvis_platform.workspace.isolation import IsolationError, task_scope
        rec = self.store.get(mid)
        if rec is None or rec.state not in (MissionState.CREATED, MissionState.PLANNED):
            return self._run(mid, context)   # nothing will execute: no worktree, no branch
        stop = self._stop_reason(mid, "worktree setup")
        if stop is not None:   # JV-REL-103: no `git worktree add` after a HALT or a cancel
            return self._finish(mid, stop[0], stop[1])
        ws = None
        try:
            key = self._keys[mid] = _wiring.task_key(mid, context)
            # Council S3: the scope close reads this fail-closed HALT check before capture, before
            # release and at every git launch; after a HALT the worktree is kept for the operator
            with task_scope(context, mid, halted=self._halted) as ws:
                with _wiring.task_runtime(ws, key):
                    return self._run(mid, context)
        except (IsolationError, _wiring.TaskWiringError) as exc:
            rec = self.store.get(mid)
            if rec is None or rec.state in TERMINAL:
                raise
            what = "repo isolation" if isinstance(exc, IsolationError) else "task wiring"
            return self._finish(mid, MissionState.FAILED, f"{what} failed: {exc}"[:500])
        finally:
            self._keys.pop(mid, None)
            self._record_task_diff(mid, ws)

    def _run(self, mid: str, context: Optional[Dict[str, Any]] = None) -> MissionRecord:
        rec = self.store.get(mid)
        if rec is None:
            raise MissionError(f"unknown mission {mid}")
        if rec.state is MissionState.CREATED:
            rec = self.plan(mid, context)
        if rec.state is not MissionState.PLANNED:
            return rec
        rec = self._move(mid, MissionState.RUNNING)
        runner = self.runner_factory(mid)
        steps = list(self._steps_of(rec.plan))
        base_context = dict(context or {})   # the original goal context is kept for every revision
        self._note_task(mid, base_context.get("task"))   # WP-07: task link; diff captured in _finish
        retries, revision = rec.retries, 0
        index = 0
        while True:
            if mid in self._cancel:
                return self._finish(mid, MissionState.CANCELLED, "cancelled by operator")
            if index is None or index >= len(steps):
                self._budget_check(mid, "final")   # WP-06: no DONE over an exceeded budget record
                return self._finish(mid, MissionState.DONE, "all steps completed")
            step = steps[index]
            # WP-05 hook: this step's child processes belong to the task key (the queue task id
            # when there is one, else `mid`; task_wiring.task_key). Lazy import: daemon -> mission
            from jarvis_platform.daemon import procs as _procs
            _procs.set_current_task(self._keys.get(mid, mid))
            # Integration order at the step boundary: 1. halt check, 2. budget check (WP-06),
            # 3. dispatch. A budget stop is carried out of the try block and re-raised unchanged,
            # so the budget hook (not the generic "runner error" handler) ends the mission; on a
            # halt no budget step is counted.
            budget_stop: Optional[BaseException] = None
            _evidence.begin_capture()   # WP-07: the dispatch boundary notes the raw tool result
            try:  # kill switch before EVERY step (run_step re-checks it too)
                self.rt.kill_switch.assert_running(f"mission {mid} step {index}")
                try:
                    self._budget_check(mid, "step")   # WP-06: step boundary
                except Exception as exc:
                    budget_stop = exc
                else:
                    outcome = runner.run_step(step, index)
            except SystemHalted:
                _evidence.record_step_evidence(
                    self.store, mid, index, str(step.get("step_id", f"step-{index}")), "blocked",
                    "halted by kill switch", _gates.halted_gates(), step=step,
                    correlation_id=_evidence.correlation_for(mid, step, index),
                    result=_evidence.take_capture())
                return self._finish(mid, MissionState.FAILED, HALTED_REASON)
            except Exception as exc:
                return self._finish(mid, MissionState.FAILED, f"runner error: {type(exc).__name__}")
            if budget_stop is not None:
                _evidence.take_capture()   # nothing was dispatched: drop the empty capture
                raise budget_stop   # BudgetExceeded / BudgetGuardError: handled by budget.run()
            gates = _gates.gates_for(outcome.status.value, outcome.reason, step)   # JV-GOV-104
            # WP-07: the step row carries the kernel correlation id, exit code, output tails and
            # parsed test counts, for success AND failure (a failed step's raw result was noted by
            # CheckedDispatcher before it raised; outcome.result is None then).
            noted = _evidence.take_capture()
            _evidence.record_step_evidence(
                self.store, mid, index, outcome.step_id, outcome.status.value, outcome.reason, gates,
                step=step, correlation_id=getattr(outcome, "correlation_id", None),
                result=noted if noted is not None else getattr(outcome, "result", None),
                error=getattr(outcome, "error", None), risk_tier=getattr(outcome, "risk_tier", None))
            self._emit_gates(rec.correlation_id, mid, outcome.step_id, gates)
            self._reflect(mid, step, outcome)
            self._emit(rec.correlation_id, "mission.step",
                       {"mission_id": mid, "index": index, "step_id": outcome.step_id,
                        "status": outcome.status.value})
            if outcome.status in (StepStatus.DISPATCHED, StepStatus.SKIPPED):
                index = next_index(step, index, outcome, len(steps))
                continue
            unknown = self._outcome_unknown(outcome)
            if unknown:
                # The step's side effect MAY have happened (e.g. a WhatsApp message submitted with no
                # delivery evidence). Re-running or re-planning could repeat it (owner decision 5):
                # final, recorded, never retried. A human must check before any retry.
                self.objections.record(
                    mid, rec.correlation_id, ObjectionCategory.UNRESOLVED_UNCERTAINTY,
                    f"step {index} outcome unknown (side effect may have happened): {unknown}")
                return self._finish(mid, MissionState.FAILED,
                                    f"step {index} outcome unknown (not retried; check the result, "
                                    f"e.g. check the chat, before retrying): {unknown}"[:500])
            refusal = self._safety_refusal(outcome)
            if refusal:
                # The dispatcher / tool REFUSED the step (unknown action, tier below the tool floor,
                # scope, containment ...). That is a safety refusal like a gate's: final, recorded,
                # never re-planned around and never re-run.
                self.objections.record(
                    mid, rec.correlation_id, ObjectionCategory.AUTHORITY_VIOLATION,
                    f"step {index} refused at dispatch: {refusal}")
                return self._finish(mid, MissionState.FAILED,
                                    f"step {index} refused (not retried): {refusal}"[:500])
            if outcome.status is StepStatus.FAILED and retries < self.max_retries:
                # JV-REL-103: a HALT or a cancel that arrived during the failed step ends the
                # mission here: no revision model call, and no failure text sent to the provider.
                stop = self._stop_reason(mid, "revision planning")
                if stop is not None:
                    return self._finish(mid, stop[0], stop[1])
                self._budget_check(mid, "retry")   # WP-06: re-plan boundary
                retries += 1
                revision += 1
                self._move(mid, MissionState.REVISING, retries=retries, reason=outcome.reason)
                try:
                    # context["task"] is kept out of the revision context too (same rule as the
                    # first plan: task_wiring.planner_context).
                    new_plan = self.planner.plan(rec.goal, {
                        **_wiring.planner_context(base_context),
                        "revision": retries, "failed_step": step, "failed_index": index,
                        "failure_reason": self._failure_text(outcome)})
                    new_steps = self._steps_of(new_plan)
                    validate_plan_graph(new_steps)
                except SystemHalted:   # refused at the provider boundary (halt during planning)
                    return self._finish(mid, MissionState.FAILED, HALTED_REASON)
                except Exception as exc:
                    return self._finish(mid, MissionState.FAILED,
                                        f"revision failed: {type(exc).__name__}")
                steps = []
                for i, s in enumerate(new_steps):
                    s = dict(s)
                    s.setdefault("step_id", f"rev{retries}-{i}")
                    steps.append(s)
                self._ledger(f"{mid}:revision{retries}", {"mission_id": mid, "plan": new_plan})
                self.store.update(mid, plan={"steps": steps})
                self._move(mid, MissionState.RUNNING)
                index = 0
                continue
            # DENIED / BLOCKED / ESCALATED, or retries exhausted: final. Never route around a gate.
            if outcome.status is not StepStatus.FAILED:
                self.objections.record(
                    mid, rec.correlation_id, ObjectionCategory.AUTHORITY_VIOLATION,
                    f"step {index} {outcome.status.value}: {outcome.reason}")
            if outcome.status is StepStatus.DENIED and NO_APPROVER_MARK in (outcome.reason or ""):
                # Still fail-closed (nothing ran, nothing is auto-approved); say WHY in plain words
                # instead of a generic failure: nobody can approve yet.
                return self._finish(mid, MissionState.FAILED,
                                    f"{AWAITING_APPROVAL}; step {index} was not run "
                                    f"({outcome.status.value}: {outcome.reason})"[:500])
            return self._finish(mid, MissionState.FAILED,
                                f"step {index} {outcome.status.value}: {self._failure_text(outcome)}")

    @staticmethod
    def _safety_refusal(outcome: Any) -> str:
        """The refusal text when a FAILED outcome is a dispatcher/tool safety refusal, else ''."""
        if outcome.status is not StepStatus.FAILED:
            return ""
        err = getattr(outcome, "error", None)
        return err if _is_non_retriable(err) else ""

    @staticmethod
    def _outcome_unknown(outcome: Any) -> str:
        """The error text when a FAILED outcome's side effect may have happened, else ''."""
        if outcome.status is not StepStatus.FAILED:
            return ""
        err = getattr(outcome, "error", None)
        from jarvis_platform.tools.outcome import is_outcome_unknown
        return err if is_outcome_unknown(err) else ""

    @staticmethod
    def _failure_text(outcome: Any) -> str:
        """Reason plus the (bounded) dispatch error MissionRunner recorded, when there is one."""
        err = getattr(outcome, "error", None)
        if outcome.status is StepStatus.FAILED and isinstance(err, str) and err:
            return f"{outcome.reason}: {err}"[:400]
        return outcome.reason

    def _reflect(self, mid: str, step: Dict[str, Any], outcome: Any) -> None:
        """Feed a step outcome to the ReflectionEngine. Only a step-declared strategy that is in
        the allowlist is recorded (the engine refuses anything else); never alters the mission."""
        if self.reflection is None or not isinstance(step, dict):
            return
        strategy = step.get("strategy")
        if not isinstance(strategy, str):
            return
        try:
            ok = outcome.status in (StepStatus.DISPATCHED, StepStatus.SKIPPED)
            self.reflection.record_outcome(mid, strategy, ok)
        except Exception:
            pass

    def _note_task(self, mid: str, task: Any) -> None:
        """WP-07: remember context["task"] for the mission-end diff and store the task link.
        Evidence bookkeeping never changes a mission outcome."""
        if task is None:
            return
        self._tasks[mid] = task
        try:
            tid = _evidence.task_id_of(task)
            if tid:
                self.store.set_mission_evidence(mid, task_id=tid)
        except Exception:
            pass

    def _record_task_diff(self, mid: str, ws: Any) -> None:
        """WP-07 mission-end diff of a task that ran in a WP-03 task scope (`ws`: its
        TaskWorkspace; None = no scope was opened, nothing to record). Called AFTER the scope
        closed, so it reads the record the scope wrote (isolation.last_result) and starts no
        process; it works the same for DONE, a failure, a halt and a budget stop (which finishes
        after the worktree was released). Evidence bookkeeping never changes a mission outcome."""
        if ws is None:
            return
        try:
            self.store.set_mission_evidence(mid, diff=_evidence.isolation_diff(ws))
        except Exception:
            pass

    def _capture_diff(self, mid: str) -> None:
        """WP-07, explicit-workspace callers only: when context["task"] itself carries a
        workspace (no WP-03 task scope ran), store that workspace's final diff at mission end.
        The daemon path does not use this: its diff comes from _record_task_diff."""
        task = self._tasks.pop(mid, None)
        if task is None:
            return
        try:
            if _evidence.task_workspace(task) is None:
                return
            if self._halted():
                # After a HALT nothing new is started, not even a read-only `git diff` (it would
                # also race the halt watcher killing the task's processes). Recorded, not captured.
                diff = {"captured": False, "reason": "not captured: system halted"}
            else:
                diff = _evidence.capture_task_diff(task)
            if diff is not None:
                self.store.set_mission_evidence(mid, task_id=_evidence.task_id_of(task), diff=diff)
        except Exception:
            pass

    def _halted(self) -> bool:
        """Kill-switch state for evidence bookkeeping. Fail closed: unreadable counts as halted."""
        try:
            return bool(self.rt.kill_switch.status().halted)
        except Exception:
            return True

    def _finish(self, mid: str, state: MissionState, reason: str) -> MissionRecord:
        # WP-05 hook (other half): the mission is over; later processes are not attributed to it
        from jarvis_platform.daemon import procs as _procs
        _procs.set_current_task(None)
        reason = _evidence.redact_text(reason)   # WP-07: also what the ledger's final record holds
        self._capture_diff(mid)
        rec = self._move(mid, state, reason=reason)
        self._ledger(f"{mid}:final", {"mission_id": mid, "state": state.value, "reason": reason})
        return rec
