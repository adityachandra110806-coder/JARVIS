"""python -m jarvis_platform daemon|status|once"""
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
    from jarvis_platform.tools.dispatcher import ToolDispatcher, discover_tools
    return ToolDispatcher(discover_tools() + ops_specs())


class _PlannerAdapter:
    def __init__(self, provider: Any) -> None:
        self.provider = provider

    def plan(self, goal: str, context: dict) -> dict:
        from jarvis_platform.planner.factory import plan_and_validate
        return plan_and_validate(self.provider, goal, context)


def snapshot_path(env: Optional[dict] = None) -> str:
    e = os.environ if env is None else env
    return os.path.join(e.get("JARVIS_DATA", "."), "daemon_state.json")


def build_daemon(dispatcher: Optional[Callable] = None):
    """Always strict (fail-closed): preflight blockers refuse startup. There is no bypass flag."""
    from core.bootstrap import Runtime
    from core.idempotency import IdempotencyLedger
    from core.mission_runner import MissionRunner, ledger_path
    from jarvis_platform.bus import InMemoryBus
    from jarvis_platform.daemon import (DaemonState, Identity, InitiativeEngine, JarvisDaemon,
                                        MissionQueue)
    from jarvis_platform.memory import SQLiteMemory
    from jarvis_platform.mission import MissionEngine, MissionStore
    from jarvis_platform.planner.factory import get_provider
    from jarvis_platform.reflection import ReflectionEngine
    from jarvis_platform.world import WorldModel

    rt = Runtime()
    data = rt.data
    disp = dispatcher or production_dispatcher()
    bus = InMemoryBus()
    memory = SQLiteMemory(os.path.join(data, "platform_memory.db"))
    queue = MissionQueue(os.path.join(data, "platform_queue.db"))
    reflection = ReflectionEngine(os.path.join(data, "platform_reflection.db"))
    world = WorldModel()
    engine = MissionEngine(rt=rt, planner=_PlannerAdapter(get_provider()),
                           runner_factory=lambda mid: MissionRunner(rt, mid, disp, ledger=IdempotencyLedger(ledger_path(rt))),
                           store=MissionStore(os.path.join(data, "platform_missions.db")), bus=bus,
                           reflection=reflection)
    from jarvis_platform.tools.batch2 import scheduling
    scheduler = scheduling.Scheduler(os.path.join(data, "platform_schedule.db"), bus=bus)
    scheduling.configure(scheduler)
    from jarvis_platform.ops_wiring import configure_ops
    configure_ops(memory=memory, reflection=reflection, mission_store=engine.store)
    state = DaemonState()
    return JarvisDaemon(
        rt=rt, engine=engine, queue=queue, bus=bus, memory=memory, reflection=reflection,
        initiative=InitiativeEngine(bus=bus, memory=memory, queue=queue, world=world),
        state=state, identity=Identity(memory), scheduler=scheduler,
        snapshot_path=snapshot_path())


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
    # Fail closed: the old `--no-strict` preflight bypass was removed; any unknown flag is refused.
    allowed = {"daemon": {"--api"}, "status": set(), "once": set(), "api": set()}
    if cmd not in allowed or any(f not in allowed[cmd] for f in flags):
        if "--no-strict" in flags:
            print("refused: --no-strict was removed; preflight is always strict")
        print(USAGE)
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
    if cmd == "api":
        from jarvis_platform.api.server import run_from_env
        return run_from_env([])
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
            d.start()
            res = d.tick()
            d.stop()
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
    return 0


if __name__ == "__main__":
    sys.exit(main())