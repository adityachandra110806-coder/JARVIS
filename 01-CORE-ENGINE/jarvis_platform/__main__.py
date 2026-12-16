"""python -m jarvis_platform daemon|status|once|api, plus the task intake verbs
submit|list|cancel|report (jarvis_platform.daemon.intake)."""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Callable, Optional


class RefusingDispatcher:
    """No production dispatcher exists yet: every step is refused (fail closed)."""

    def __call__(self, step: Any) -> Any:
        raise RuntimeError("no production dispatcher is wired; step refused")


def production_dispatcher():
    """The real ToolDispatcher: tools + batch2 + tier3 ops tools (all gated by MissionRunner)."""
    from jarvis_platform.tier3.ops import ops_specs
    from jarvis_platform.tier3.build.tools import TOOLS as build_tools
    from jarvis_platform.tools.dispatcher import ToolDispatcher, daemon_principal, discover_tools
    # build_tools = app_write_files (tier 2, confined to the one workspace root) plus the digest-bound
    # app_test_bound / deploy_local_bound (tier 3). The principal (and its scopes) is bound here, at
    # construction, never taken from a planner step (owner decision 3, 2026-12-10).
    return ToolDispatcher(discover_tools() + ops_specs() + list(build_tools), principal=daemon_principal())


class _PlannerAdapter:
    """Planner as the Mission Engine sees it.

    With a `dispatcher` (production): every plan and every revision is planned against that
    dispatcher's real tool catalog (names + registered tiers) via `plan_with_catalog`: unknown
    actions are refused at planning, the high-risk cap uses tier >= 3 tools, and each step's
    risk_tier is floored at the tool's registered tier before the kernel gates see it.
    Without one (test/sim callers that supply their own tools in the context): validation only.
    """

    def __init__(self, provider: Any, dispatcher: Any = None) -> None:
        self.provider = provider
        self.dispatcher = dispatcher

    def catalog(self) -> Optional[dict]:
        if self.dispatcher is None:
            return None
        from jarvis_platform import task_wiring
        from jarvis_platform.tools.outcome import tool_catalog
        # JV-GOV-101: a queued mission plans (first plan and every revision) against the bound
        # action set only; outside a queued mission the catalog is unchanged.
        return task_wiring.bound_catalog(tool_catalog(self.dispatcher))

    def plan(self, goal: str, context: dict) -> dict:
        from jarvis_platform.planner.factory import plan_and_validate, plan_with_catalog
        catalog = self.catalog()
        if catalog is None:
            return plan_and_validate(self.provider, goal, context)
        return plan_with_catalog(self.provider, goal, context, catalog)


def default_objection_dir(data: str) -> str:
    """Dedicated directory for core.objection.ObjectionLog (it must share no file with other logs)."""
    return os.path.join(data, "objections")


OBJECTION_LOG_ENV = "JARVIS_OBJECTION_LOG"
_OFF_VALUES = ("0", "off", "false", "no", "disabled")


def build_objection_hook(data: str, env: Optional[dict] = None):
    """A real core.objection.ObjectionLog behind the ObjectionHook ("disagree loudly").

    Owner decision 6 (Aditya, 2026-12-10): ON by default; JARVIS_OBJECTION_LOG=0/off turns it off.
    It records only and never blocks startup or an action. When it is off (by the setting, or because
    the log could not be opened) `init_error` names why; the daemon shows "OFF (<reason>)" in its
    status and writes an AuditLog row at start -- never a silent fallback."""
    from jarvis_platform.mission import ObjectionHook
    e = os.environ if env is None else env
    if str(e.get(OBJECTION_LOG_ENV, "")).strip().lower() in _OFF_VALUES:
        hook = ObjectionHook(None)
        hook.init_error = f"disabled by {OBJECTION_LOG_ENV}"
        return hook
    try:
        from core.objection import ObjectionLog
        return ObjectionHook(ObjectionLog(default_objection_dir(data)))
    except Exception as exc:
        hook = ObjectionHook(None)
        hook.init_error = f"could not open the log: {type(exc).__name__}"
        return hook


def objection_status(hook: Any) -> str:
    """'ON' when a real log is attached, else 'OFF (<reason>)'."""
    if getattr(hook, "log", None) is not None:
        return "ON"
    return f"OFF ({getattr(hook, 'init_error', None) or 'no log attached'})"


def build_world_and_presence(data: str, bus: Any):
    """P4: a persistent World Model (data/world_state.json) attached to the bus with its feed of
    real signals (missions, scheduler, daemon health), plus AmbientPresence whose backends report
    UNAVAILABLE when not configured. Returns (world_feed, presence)."""
    from jarvis_platform.ambient import build_default_presence
    from jarvis_platform.world import build_world_feed
    return build_world_feed(data, bus), build_default_presence()


def snapshot_path(env: Optional[dict] = None) -> str:
    e = os.environ if env is None else env
    return os.path.join(e.get("JARVIS_DATA", "."), "daemon_state.json")


def r1_refusal() -> Optional[str]:
    """Why this process must not build a daemon/runtime, or None (F-093 R1, CONTRACT-B6-R1
    W22, S-6): R1 is required (JARVIS_STATE set, or the safety manifest is protocol 2) but
    JARVIS_STATE is unset (`R1_STATE_MISSING`), or the mode cannot be determined
    (`R1_UNDETERMINED`). Nothing is opened or created before this check."""
    from core import state_client
    try:
        state_client.require_r1_state()
    except state_client.R1StateMissing as exc:
        return f"{state_client.R1_STATE_MISSING}: {exc}"
    except state_client.R1Undetermined as exc:
        return f"{state_client.R1_UNDETERMINED}: {exc}"
    return None


class R1Refused(RuntimeError):
    """build_daemon() refused before building anything (see r1_refusal)."""


def runner_ledger(rt: Any):
    """The idempotency ledger for one MissionRunner (CONTRACT-B6-R1 W10): `rt.ledger_factory()`
    when the Runtime provides it (a RemoteIdempotencyLedger in R1 mode); otherwise the local
    ledger, but never for an R1 runtime (one with a state client or a state directory)."""
    factory = getattr(rt, "ledger_factory", None)
    if factory is not None:
        return factory()
    if getattr(rt, "state_client", None) is not None or getattr(rt, "state", None):
        raise R1Refused("R1 runtime without a ledger_factory: refusing to open a local ledger")
    from core.idempotency import IdempotencyLedger
    from core.mission_runner import ledger_path
    return IdempotencyLedger(ledger_path(rt))


def build_daemon(dispatcher: Optional[Callable] = None):
    """Always strict (fail-closed): preflight blockers refuse startup. There is no bypass flag."""
    why = r1_refusal()
    if why:
        raise R1Refused(why)
    from core.bootstrap import Runtime
    from core.mission_runner import MissionRunner
    from jarvis_platform.bus import InMemoryBus
    from jarvis_platform.daemon import (DaemonState, Identity, InitiativeEngine, JarvisDaemon,
                                        MissionQueue)
    from jarvis_platform.memory import SQLiteMemory
    from jarvis_platform.mission import MissionEngine, MissionStore
    from jarvis_platform.planner.factory import get_provider
    from jarvis_platform.reflection import ReflectionEngine

    rt = Runtime()
    data = rt.data
    from jarvis_platform.tools.outcome import CheckedDispatcher
    raw = dispatcher or production_dispatcher()
    # A tool result with ok=False raises at the dispatch boundary, so the kernel records FAILED
    # (never "dispatched"/audit ok) and the mission cannot end `done` on a failed or refused tool.
    disp = CheckedDispatcher(raw)
    bus = InMemoryBus()
    memory = SQLiteMemory(os.path.join(data, "platform_memory.db"))
    queue = MissionQueue(os.path.join(data, "platform_queue.db"))
    reflection = ReflectionEngine(os.path.join(data, "platform_reflection.db"))
    world_feed, presence = build_world_and_presence(data, bus)
    objections = build_objection_hook(data)
    # No approver is wired (F-102 pending): tier-3 steps stay fail-closed (kernel: "absence is not
    # consent") and the engine reports them as "awaiting approval: no approver configured".
    # JV-REL-103: the provider asks THIS runtime's kill switch before every model call (fail
    # closed); attach_budget() below puts the budget meter around it.
    from jarvis_platform.planner.providers import HaltCheckedProvider
    provider = HaltCheckedProvider(get_provider(), rt.kill_switch)
    engine = MissionEngine(rt=rt, planner=_PlannerAdapter(provider, disp),
                           runner_factory=lambda mid: MissionRunner(rt, mid, disp, ledger=runner_ledger(rt)),
                           store=MissionStore(os.path.join(data, "platform_missions.db")), bus=bus,
                           reflection=reflection, objections=objections)
    # --- WP-06 wiring block: durable BudgetGuard (data/platform_budget.db), engine budget hook,
    # metered planner provider (usage + estimated cost per model call), wall-clock watchdog thread.
    # App-level control: "best-effort, not a boundary".
    from jarvis_platform.budget.hook import attach_budget
    attach_budget(engine, rt, data)
    # --- end WP-06
    from jarvis_platform.tools.batch2 import scheduling
    scheduler = scheduling.Scheduler(os.path.join(data, "platform_schedule.db"), bus=bus)
    scheduling.configure(scheduler)
    from jarvis_platform.ops_wiring import configure_ops
    configure_ops(memory=memory, reflection=reflection, mission_store=engine.store)
    from jarvis_platform.batch2_wiring import configure_voice_and_self_improve
    configure_voice_and_self_improve(engine=engine, memory=memory, reflection=reflection)
    # computer control (owner decision 9) checks THIS runtime's kill switch before every action, so a
    # halt held only in the runtime's in-memory latch is seen too (not just the halt file / safety DB)
    from jarvis_platform.tools import computer
    computer.configure(kill_switch=rt.kill_switch)
    # WP-04 sandbox reaper + WP-05 process ledger: NOT here (Council COUNCIL-m1-safety-r1 S1).
    # The standalone `api` also calls build_daemon(); only the queue-owning JarvisDaemon.start()
    # configures the ledger and removes leftover containers, and only those labelled as started
    # by the daemon controller (proc_ledger / reap_containers below).
    state = DaemonState()
    state.objection_log = objection_status(objections)   # shown in status / the app (decision 6)
    # --- WP-05 halt watcher (AUD-1211-006): a thread that reads the kill switch every <= 1 s; on a
    # halt it kills every registered process tree / container, marks RUNNING queue items
    # INTERRUPTED and writes an audit row. Started by JarvisDaemon.run() / run_once() and by the
    # standalone api (api/server.run_from_env), stopped by stop(). The ledger file lets the NEXT
    # start kill what a hard-killed daemon left running (POSIX); it is configured by
    # JarvisDaemon.start(), never at construction (Council S1).
    from jarvis_platform.daemon.procs import HaltWatcher
    halt_watcher = HaltWatcher(rt, interval_s=1.0, queue=queue)
    return JarvisDaemon(
        halt_watcher=halt_watcher,
        proc_ledger=os.path.join(data, "tracked_procs.jsonl"), reap_containers=True,
        rt=rt, engine=engine, queue=queue, bus=bus, memory=memory, reflection=reflection,
        initiative=InitiativeEngine(bus=bus, memory=memory, queue=queue, world=world_feed.world),
        state=state, identity=Identity(memory), scheduler=scheduler,
        snapshot_path=snapshot_path(), world=world_feed, presence=presence)


USAGE = "usage: python -m jarvis_platform daemon [--api]|status|once|api"

# Exit codes (deploy/systemd/jarvis-platform.service lists the "do not restart" ones in
# RestartPreventExitStatus: restarting cannot fix a refusal, a halt or a bad configuration).
EXIT_OK, EXIT_FAILED, EXIT_REFUSED, EXIT_HALTED, EXIT_USAGE, EXIT_CONFIG = 0, 1, 2, 3, 64, 78


def planner_config_error(env: Optional[dict] = None) -> Optional[str]:
    """A clear message when JARVIS_PLANNER_PROVIDER names no known provider, else None."""
    from jarvis_platform.planner.factory import PROVIDERS
    e = os.environ if env is None else env
    raw = (e.get("JARVIS_PLANNER_PROVIDER") or "").strip()
    if raw.lower() in PROVIDERS:
        # JV-ARCH-601 A (design 4.6): a bad JARVIS_PLANNER_MAX_TOKENS / JARVIS_PLANNER_TIMEOUT_S
        # refuses startup with exit 78 (not restarted), like a bad provider name
        from jarvis_platform.planner.providers import planner_limits_error
        limits = planner_limits_error(dict(e))
        if limits:
            return (f"config error: {limits}. Fix the environment file (/etc/jarvis/"
                    "jarvis-platform.env on a deployed host). Not started; exit code "
                    f"{EXIT_CONFIG} is not restarted by the systemd unit.")
        return None
    shown = repr(raw) if raw else "unset"
    return (f"config error: JARVIS_PLANNER_PROVIDER is {shown}; it must be one of "
            f"{', '.join(sorted(PROVIDERS))} ('fake' = offline, plans nothing real). "
            "Fix the environment file (/etc/jarvis/jarvis-platform.env on a deployed host). "
            f"Not started; exit code {EXIT_CONFIG} is not restarted by the systemd unit.")


def status_exit_code(text: str) -> int:
    """`status` is 0 only for a daemon whose last snapshot says running (or api-only)."""
    try:
        snap = json.loads(text)
        phase = snap.get("phase") if isinstance(snap, dict) else None
    except ValueError:
        return EXIT_FAILED
    if isinstance(snap, dict) and snap.get("halted") is True or phase == "halted":
        return EXIT_HALTED
    if phase == "refused":
        return EXIT_REFUSED
    return EXIT_OK if phase in ("running", "api-only") else EXIT_FAILED


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "status"
    flags = argv[1:]
    # --- WP-02 task intake verbs (submit | list | cancel | report): they work on the queue DB in
    # JARVIS_DATA, need no running daemon and no planner, and start nothing. Their own strict
    # parser refuses unknown flags with the same exit code 64.
    from jarvis_platform.daemon import intake
    if cmd in intake.VERBS:
        return intake.main(argv)
    # --- end WP-02
    # Fail closed: the old `--no-strict` preflight bypass was removed; any unknown flag is refused.
    allowed = {"daemon": {"--api"}, "status": set(), "once": set(), "api": set()}
    if cmd not in allowed or any(f not in allowed[cmd] for f in flags):
        if "--no-strict" in flags:
            print("refused: --no-strict was removed; preflight is always strict")
        print(USAGE)
        print(intake.USAGE)
        return 64
    if cmd == "status":
        p = snapshot_path()
        try:
            with open(p, encoding="utf-8") as f:
                text = f.read()
            print(text)
            return status_exit_code(text)
        except OSError:
            print(json.dumps({"phase": "not running", "snapshot": p}))
            return 1
    bad = planner_config_error()
    if bad:
        print(bad)
        return EXIT_CONFIG
    why = r1_refusal()     # F-093 R1 (W22): before any store, socket or file is opened
    if why:
        print(f"refused: {why}. Not started; exit code {EXIT_CONFIG} is not restarted by the "
              "systemd unit.")
        return EXIT_CONFIG
    if cmd == "api":
        from jarvis_platform.api.server import run_from_env
        return run_from_env([])
    marker_on = False
    if cmd == "daemon":
        from core import interlock_marker
        try:
            marker_on = interlock_marker.marker_required()
        except interlock_marker.MarkerError as exc:
            print(f"refused: {exc}. Not started; exit code {EXIT_CONFIG}.")
            return EXIT_CONFIG
    from jarvis_platform.daemon import DaemonRefused
    from jarvis_platform.daemon.daemon import DaemonHaltedAtStart
    srv = None
    try:
        d = build_daemon()
        if cmd == "daemon":
            if "--api" in flags:
                from jarvis_platform.api.server import start_api_in_daemon
                srv = start_api_in_daemon(d)
            # With the API in-process a halt must not take the API down (the UI would show
            # OFFLINE instead of HALTED): keep idling, run nothing, until SIGTERM/SIGINT.
            d.run(hold_on_halt=srv is not None)
        else:
            res = d.run_once()   # WP-05: start, one tick with the halt watcher running, stop
            print(json.dumps(res, default=str))
    except DaemonHaltedAtStart as exc:
        print(f"refused: {exc}")
        return EXIT_HALTED
    except DaemonRefused as exc:
        print(f"refused: {exc}")
        return EXIT_REFUSED
    except Exception as exc:
        print(f"failed: {type(exc).__name__}: {exc}")
        return 1
    finally:
        if srv is not None:
            srv.shutdown()
            srv.server_close()
    # Reached only when d.run() returned and the API (if any) was shut down without raising.
    if marker_on:
        return interlock_clean_exit(d)
    return 0


MARKER_LINE = "JARVIS-CLEAN-EXIT-MARKER"


def interlock_clean_exit(d: Any) -> int:
    """cp0708 interlock v2 (COUNCIL-b6r1-interlock-v2-r1 Condition 2; Owner Decision 59, Q-6).

    Called only after d.run() returned and the API shut down. The clean-exit marker is written
    only after an orderly stop request, completed daemon shutdown, a run that never observed a
    halt, and a final fail-closed safety check. Otherwise, or when the write or its verification
    fails, the exit is 1: no clean receipt, and the root post-stop path opens the incident (both
    flags asserted or verified, one correlated writer TRIP attempt, fresh HP release required)."""
    from core import interlock_marker
    if not getattr(d, "stopping", False):
        reason = "no orderly stop request"
    elif getattr(d, "_stopped", False) is not True:
        reason = "daemon shutdown incomplete"
    elif getattr(d, "halt_observed", True) is not False:
        reason = "this run observed a halt"
    else:
        try:
            ok = d.final_safety_check() is True
        except Exception:
            ok = False
        reason = None if ok else "final safety check: halted or unverifiable"
    if reason is not None:
        print(f"{MARKER_LINE}: not written ({reason})")
        return EXIT_FAILED
    try:
        interlock_marker.write_clean_exit_marker()
    except Exception as exc:
        print(f"{MARKER_LINE}: write failed: {type(exc).__name__}: {exc}")
        return EXIT_FAILED
    print(f"{MARKER_LINE}: written")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())