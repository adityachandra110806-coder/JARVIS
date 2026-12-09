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


def build_daemon(dispatcher: Optional[Callable] = None, strict_preflight: bool = True):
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
    led = IdempotencyLedger(ledger_path(rt))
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
    state = DaemonState()
    return JarvisDaemon(
        rt=rt, engine=engine, queue=queue, bus=bus, memory=memory, reflection=reflection,
        initiative=InitiativeEngine(bus=bus, memory=memory, queue=queue, world=world),
        state=state, identity=Identity(memory), strict_preflight=strict_preflight, scheduler=scheduler,
        snapshot_path=snapshot_path())


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "status"
    strict = "--no-strict" not in argv
    if cmd == "status":
        p = snapshot_path()
        try:
            with open(p, encoding="utf-8") as f:
                print(f.read())
            return 0
        except OSError:
            print(json.dumps({"phase": "not running", "snapshot": p}))
            return 1
    if cmd in ("daemon", "once"):
        from jarvis_platform.daemon import DaemonRefused
        try:
            d = build_daemon(strict_preflight=strict)
            if cmd == "daemon":
                d.run()
            else:
                d.start()
                res = d.tick()
                d.stop()
                print(json.dumps(res, default=str))
        except DaemonRefused as exc:
            print(f"refused: {exc}")
            return 2
        except Exception as exc:
            print(f"failed: {type(exc).__name__}: {exc}")
            return 1
        return 0
    if cmd == "api":
        from jarvis_platform.api.server import run_from_env
        return run_from_env(argv[1:])
    print("usage: python -m jarvis_platform daemon|status|once|api [--no-strict]")
    return 64


if __name__ == "__main__":
    sys.exit(main())
