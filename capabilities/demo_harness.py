"""Real, local, end-to-end demonstrations of Product Tier-1 Capabilities
#2 (code writing/execution/debugging), #3 (autonomous project execution),
and #5 (terminal/computer control) — built during the 2026-08-21 overnight
campaign to reach genuine execution through the real H0 gate sequence
(`core.mission_runner.MissionRunner`) without depending on the
BLOCKED-ENVIRONMENT Codex/WSL dispatch path.

This is NOT a mock and NOT a unit test with a stub dispatcher: it builds a
real throwaway `JARVIS_*` environment (same pattern `tests/test_mission_runner.py`
and `tests/test_route_entrypoint.py` use), a real `core.bootstrap.Runtime`,
a real `LocalDispatcher` (`capabilities/local_dispatcher.py`), and calls the
real, unmodified `MissionRunner.run()` / `run_step()`.

Honesty about enforcement level: on this Windows dev machine,
`Runtime.preflight()` genuinely reports advisory-only kill switch / scope
guard (no root-owned governance files) — exactly as CLAUDE.md documents.
This harness does NOT go through `route_entrypoint.run_one_step()` (which
hard-refuses on `preflight().go == False`); it calls `MissionRunner`
directly, the same way `tests/test_mission_runner.py` does, so the real
Python-level gate logic (kill switch check, autonomy dial, scope guard,
audit log, idempotency ledger) genuinely executes and can genuinely refuse
— it is just not OS-enforced on this host. That is real ADVISORY-level
execution, not a simulation of it.

Run directly:
    python -m capabilities.demo_harness
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from types import SimpleNamespace
from typing import Any, Dict, List

from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.identity import EntityType, new_id
from core.idempotency import IdempotencyLedger
from core.mission_runner import MissionRunner, ledger_path
from core.plan_safety import PlanBudget, validate_plan_graph

from capabilities.local_dispatcher import LocalDispatcher


def build_throwaway_runtime(root: str) -> Runtime:
    """Same construction pattern as tests/test_mission_runner.py's `env`
    fixture, but as a plain function (no pytest) so this can run as a real
    standalone process."""
    app = os.path.join(root, "app")
    os.makedirs(os.path.join(app, "core"), exist_ok=True)
    with open(os.path.join(app, "core", "safety.py"), "w") as f:
        f.write("# governance stand-in\n")
    workspace = os.path.join(app, "workspace")
    os.makedirs(workspace, exist_ok=True)
    data = os.path.join(root, "data")
    os.makedirs(data, exist_ok=True)
    halt_dir = os.path.join(root, "halt")
    os.makedirs(halt_dir, exist_ok=True)
    halt_file = os.path.join(halt_dir, "HALT")  # deliberately absent = armed

    os.environ["JARVIS_HOME"] = root
    os.environ["JARVIS_APP"] = app
    os.environ["JARVIS_WORKSPACE"] = workspace
    os.environ["JARVIS_DATA"] = data
    os.environ["JARVIS_HALT_FILE"] = halt_file
    os.environ["JARVIS_SAFETY_DB"] = os.path.join(data, "jarvis_safety.db")
    os.environ["JARVIS_AUTONOMY_DB"] = os.path.join(data, "jarvis_safety.db")
    os.environ["JARVIS_AUDIT_DB"] = os.path.join(data, "jarvis_audit.db")
    os.environ["JARVIS_AUTORECOVER_SERVICES"] = ""
    return Runtime()


def run_project(rt: Runtime, steps: List[Dict[str, Any]]) -> "MissionReport":  # noqa: F821
    dispatcher = LocalDispatcher(
        workdir=rt.workspace,
        app_root=rt.app,
        db_path=os.path.join(rt.data, "product_memory.db"),
        memory_namespace="campaign-demo",
        timeout_seconds=30.0,
    )
    rt.autonomy.set_level(
        AutonomyLevel.ACT_AND_REPORT, by="campaign-operator", operator=True
    )
    mission_id = new_id(EntityType.MISSION)
    budget = PlanBudget()
    validate_plan_graph(steps, budget=budget)
    ledger = IdempotencyLedger(ledger_path(rt))
    try:
        runner = MissionRunner(
            rt, mission_id, dispatcher, ledger=ledger, actor="campaign-demo"
        )
        report = runner.run(steps)
    finally:
        ledger.close()
    return report


def _print_report(label: str, report) -> None:
    print(f"\n=== {label} ===")
    for outcome in report.outcomes:
        print(
            f"  step={outcome.index} action={outcome.step_id!r} "
            f"status={outcome.status.value} error={outcome.error!r} "
            f"result={outcome.result!r}"[:400]
        )
    print(f"  statuses={report.statuses()}")


def demo_code_exec_with_real_bug_then_fix(rt: Runtime) -> None:
    """Capability #2 MMI: write code, run it, hit a real failure, diagnose
    from the real captured traceback, fix, rerun, succeed."""
    buggy = {
        "action": "run_python",
        "risk_tier": 1,
        "description": "intentionally buggy step",
        "side_effect_free": False,
        "args": {"code": "print(1 / 0)\n"},
    }
    report = run_project(rt, [buggy])
    outcome = report.outcomes[0]
    assert outcome.status.value == "failed", outcome
    assert "ZeroDivisionError" in (outcome.error or ""), outcome.error
    print("\n=== Capability #2: real failure captured ===")
    print(f"  status={outcome.status.value}")
    print(f"  error (real traceback excerpt): {outcome.error[:300]}")

    fixed = {
        "action": "run_python",
        "risk_tier": 1,
        "description": "fixed step",
        "side_effect_free": False,
        "args": {"code": "print(1 / 2)\n"},
    }
    report2 = run_project(rt, [fixed])
    outcome2 = report2.outcomes[0]
    assert outcome2.status.value == "dispatched", outcome2
    print("=== Capability #2: fixed + rerun ===")
    print(f"  status={outcome2.status.value} stdout={outcome2.result}")


def demo_autonomous_project(rt: Runtime) -> None:
    """Capability #3 MMI: a real bounded multi-step project — write a file,
    run code that reads and transforms it, read the result back — through
    one MissionRunner.run() call, in graph order."""
    steps = [
        {
            "action": "write_file",
            "risk_tier": 1,
            "description": "create report input",
            "side_effect_free": False,
            "write_paths": ["workspace/report.txt"],
            "args": {"path": "report.txt", "content": "alpha\nbeta\ngamma\n"},
        },
        {
            "action": "run_python",
            "risk_tier": 1,
            "description": "count lines in report",
            "side_effect_free": False,
            "args": {
                "code": (
                    "with open('report.txt') as f:\n"
                    "    lines = f.readlines()\n"
                    "print(f'lines={len(lines)}')\n"
                )
            },
        },
        {
            "action": "read_file",
            "risk_tier": 1,
            "description": "read back final report",
            "side_effect_free": True,
            "args": {"path": "report.txt"},
        },
    ]
    report = run_project(rt, steps)
    _print_report("Capability #3: autonomous 3-step project", report)
    assert all(o.status.value == "dispatched" for o in report.outcomes), report.statuses()


def demo_terminal_control(rt: Runtime) -> None:
    """Capability #5 MMI: bounded OS operations (list/read) through the
    same safety-gated dispatch boundary."""
    steps = [
        {
            "action": "write_file",
            "risk_tier": 1,
            "description": "seed a file for terminal control demo",
            "side_effect_free": False,
            "write_paths": ["workspace/terminal_demo.txt"],
            "args": {"path": "terminal_demo.txt", "content": "hello from JARVIS\n"},
        },
        {
            "action": "list_dir",
            "risk_tier": 1,
            "description": "list workspace",
            "side_effect_free": True,
            "args": {"path": "."},
        },
    ]
    report = run_project(rt, steps)
    _print_report("Capability #5: terminal/computer control", report)
    assert all(o.status.value == "dispatched" for o in report.outcomes), report.statuses()
    assert "terminal_demo.txt" in report.outcomes[1].result["entries"]


def main() -> int:
    root = tempfile.mkdtemp(prefix="jarvis_tier1_demo_")
    try:
        rt = build_throwaway_runtime(root)
        preflight = rt.preflight()
        print("preflight (expected go=False on this dev machine, advisory-only):")
        print(f"  go={preflight['go']} blockers={preflight['blockers']}")

        demo_code_exec_with_real_bug_then_fix(rt)
        demo_autonomous_project(rt)
        demo_terminal_control(rt)
        print("\nAll demos completed with real MissionRunner execution.")
        return 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
