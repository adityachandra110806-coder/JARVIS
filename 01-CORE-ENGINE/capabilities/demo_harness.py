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

Run directly (non-deployed wiring injects the throwaway runtime, JV-ARCH-2261):
    python -m tests._demo_runtime
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import weakref
from typing import Any, Callable, Dict, List, Optional

from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.identity import EntityType, new_id
from core.idempotency import IdempotencyLedger
from core.mission_runner import MissionRunner, ledger_path
from core.plan_safety import PlanBudget, validate_plan_graph

from capabilities.local_dispatcher import LocalDispatcher


HARNESS_LEGACY_ONLY = "HARNESS_LEGACY_ONLY"


class HarnessRefusedInR1(RuntimeError):
    """The capability harnesses run in legacy mode only (F-093 R1, CONTRACT-B6-R1 W9/W10): they
    raise autonomy as a stand-in operator and open their own idempotency ledger, which R1 mode
    never allows (an operator raise is not available over the state socket)."""

    code = HARNESS_LEGACY_ONLY


def refuse_in_r1(label: str, rt: Any = None) -> None:
    """Refuse unless this process is in legacy mode and ``rt`` (when given) is a legacy runtime.
    R1 is required when JARVIS_STATE is set or the safety manifest is protocol 2; an undetermined
    mode also refuses. Called before any file, store or autonomy change."""
    from core import state_client
    try:
        r1 = state_client.r1_required()
    except state_client.R1Undetermined as exc:
        raise HarnessRefusedInR1(f"{HARNESS_LEGACY_ONLY}: {label} refused: R1 mode could not be "
                                 f"determined ({exc})") from None
    if r1:
        raise HarnessRefusedInR1(f"{HARNESS_LEGACY_ONLY}: {label} refused: R1 mode is required on "
                                 "this host (JARVIS_STATE set or a protocol-2 safety manifest)")
    if rt is not None and (getattr(rt, "state_client", None) is not None
                           or getattr(rt, "state", None)):
        raise HarnessRefusedInR1(f"{HARNESS_LEGACY_ONLY}: {label} refused: the runtime is in R1 "
                                 "mode")


THROWAWAY_RUNTIME_REQUIRED = "THROWAWAY_RUNTIME_REQUIRED"


class HarnessRefusedOrdinaryRuntime(RuntimeError):
    """JV-GOV-509 (COUNCIL-fix1215-w6b item 26): the harnesses raise autonomy as a stand-in
    operator, which is allowed only on a disposable runtime issued by the throwaway-runtime
    factory (tests/_demo_runtime.py). Any other runtime is refused before autonomy changes."""

    code = THROWAWAY_RUNTIME_REQUIRED


# Runtimes the throwaway factory marked as disposable. Weak, so a marker dies with its runtime
# and can never be carried over to another object.
_THROWAWAY_RUNTIMES: "weakref.WeakSet[Runtime]" = weakref.WeakSet()


def _within(path: Any, root: str) -> bool:
    try:
        real = os.path.realpath(os.fspath(path))
        return os.path.commonpath([real, root]) == root
    except (TypeError, ValueError):
        return False


# Production defaults (core/bootstrap.py JARVIS_HOME and the /etc/jarvis governance tree). A
# throwaway root may never contain either (Council w19 item 18).
_PRODUCTION_PATHS = ("/srv/jarvis", "/etc/jarvis")


def issue_throwaway_marker(rt: Runtime, root: str) -> Runtime:
    """Mark ``rt`` as a disposable runtime. Called only by the throwaway-runtime factory, right
    after it builds ``rt`` under its own fresh ``root``. Refuses in R1 mode, for anything that is
    not a real ``Runtime``, for a filesystem/drive/UNC root, when the runtime's home is not the
    root itself (the factory sets JARVIS_HOME = root), when the root contains a production path,
    and when any of the runtime's home/app/workspace/data directories lies outside ``root``.
    These path checks supplement factory issuance; they do not replace it."""
    refuse_in_r1("throwaway marker", rt)
    if type(rt) is not Runtime:
        raise HarnessRefusedOrdinaryRuntime(
            f"{THROWAWAY_RUNTIME_REQUIRED}: only a core.bootstrap.Runtime can be marked")
    real_root = os.path.realpath(os.fspath(root))
    if os.path.dirname(real_root) == real_root:      # "/", "C:\\", a UNC share root
        raise HarnessRefusedOrdinaryRuntime(
            f"{THROWAWAY_RUNTIME_REQUIRED}: the throwaway root may not be a filesystem root")
    for attr in ("home", "app", "workspace", "data"):
        if not _within(getattr(rt, attr, None), real_root):
            raise HarnessRefusedOrdinaryRuntime(
                f"{THROWAWAY_RUNTIME_REQUIRED}: runtime {attr} is outside the throwaway root")
    if os.path.realpath(os.fspath(rt.home)) != real_root:   # the factory sets JARVIS_HOME = root
        raise HarnessRefusedOrdinaryRuntime(
            f"{THROWAWAY_RUNTIME_REQUIRED}: runtime home is not the throwaway root")
    for prod in _PRODUCTION_PATHS:
        if _within(prod, real_root):
            raise HarnessRefusedOrdinaryRuntime(
                f"{THROWAWAY_RUNTIME_REQUIRED}: the throwaway root contains a production path")
    _THROWAWAY_RUNTIMES.add(rt)
    return rt


def require_throwaway_runtime(rt: Any, label: str) -> None:
    """Refuse unless ``rt`` carries the factory-issued throwaway marker (JV-GOV-509). Called
    before any autonomy change."""
    try:
        marked = rt in _THROWAWAY_RUNTIMES
    except TypeError:          # unhashable or not weak-referenceable: never marked
        marked = False
    if not marked:
        raise HarnessRefusedOrdinaryRuntime(
            f"{THROWAWAY_RUNTIME_REQUIRED}: {label} refused: the runtime was not issued by the "
            "throwaway-runtime factory; the harness raises autonomy only on a disposable runtime")


# JV-ARCH-2261 (COUNCIL-fix1215-w3 item 9): the emulated enrollment and private safety-code
# construction that built the demo runtime moved to non-deployed test support,
# tests/_demo_runtime.py (build_throwaway_runtime). Product code here takes an injected runtime
# (run_project(rt, ...), the demo_* functions, main(runtime_factory=...)) and imports nothing
# from tests/.


_LOCAL_EXECUTION_OPT_IN = "JARVIS_ENABLE_LOCAL_EXECUTION"


def _demo_dispatcher(rt: Runtime) -> LocalDispatcher:
    """Build the demo's own dispatcher with run_python/schedule_task enabled.

    The opt-in (F-008) is applied only while this one dispatcher is
    constructed, then the caller's environment is restored, so later
    dispatchers in the same process (for example the memory/documents
    harness) do not inherit it. Throwaway demo runtime only."""
    prior = os.environ.get(_LOCAL_EXECUTION_OPT_IN)
    os.environ[_LOCAL_EXECUTION_OPT_IN] = "1"
    try:
        return LocalDispatcher(
            workdir=rt.workspace,
            app_root=rt.app,
            db_path=os.path.join(rt.data, "product_memory.db"),
            memory_namespace="campaign-demo",
            timeout_seconds=30.0,
        )
    finally:
        if prior is None:
            os.environ.pop(_LOCAL_EXECUTION_OPT_IN, None)
        else:
            os.environ[_LOCAL_EXECUTION_OPT_IN] = prior


def _demo_approver(step: Dict[str, Any], reasons: List[str]):
    """A real, minimal `Approver` (see `core.mission_runner.Approver`) for
    demos that need to show a Tier-3 step actually dispatching once a human
    has approved it — as opposed to `run_project`'s default of no approver
    at all, which is the correct configuration for demonstrating unattended
    refusal (see `demo_delete_is_correctly_gated_as_tier_3`).

    This is a stand-in for a real `AskUserQuestion`-obtained decision, valid
    ONLY in this throwaway demo harness for exactly the same reason
    `run_project`'s `operator=True` autonomy self-authorization is: nothing
    here is a real operator or a real deployment. `core/route_entrypoint.py`
    is the real production path and never uses this — it binds a
    pre-obtained decision via `FixedApprover`, keyed to the exact step it
    was obtained for."""
    return (
        True,
        "approved by campaign-demo operator (throwaway runtime only, see _demo_approver docstring)",
        "campaign-demo-operator",
    )


def run_project(
    rt: Runtime, steps: List[Dict[str, Any]], approver=None
) -> "MissionReport":  # noqa: F821
    refuse_in_r1("demo harness", rt)
    require_throwaway_runtime(rt, "demo harness")       # JV-GOV-509
    if rt.autonomy is None or rt.audit is None:
        # Startup left the runtime stores unopened (Runtime.__init__ found a
        # store blocker). Refuse before changing autonomy or dispatching. An
        # ordinary advisory-only preflight go=False with open stores is the
        # documented demo configuration and is not refused here.
        raise RuntimeError(
            "demo harness refused: runtime stores unopened; "
            f"preflight blockers: {rt.preflight()['blockers']}"
        )
    dispatcher = _demo_dispatcher(rt)
    # WARNING (flagged by independent Council architectural review,
    # COUNCIL_REVIEW_2026-08-22.md): this is a demo/test harness operating
    # on a throwaway runtime. It self-authorizes operator=True on every
    # call, which is legitimate ONLY because nothing here is a real
    # operator or a real deployment. AutonomyDial's raise-asymmetry
    # ("daemon can only lower autonomy; raising requires a real operator")
    # is a core H0 safety principle — this pattern must never be copied
    # into anything that touches a real runtime.
    rt.autonomy.set_level(
        AutonomyLevel.ACT_AND_REPORT, by="campaign-operator", operator=True
    )
    mission_id = new_id(EntityType.MISSION)
    budget = PlanBudget()
    validate_plan_graph(steps, budget=budget)
    ledger = IdempotencyLedger(ledger_path(rt))
    try:
        runner = MissionRunner(
            rt, mission_id, dispatcher, ledger=ledger, actor="campaign-demo",
            approver=approver,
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
    from the real captured traceback, fix, rerun, succeed.

    F-C2-3 (`run_python`'s risk_tier) is RESOLVED as `risk_tier: 3`
    (2026-08-24, direct operator decision-authority delegation for this
    campaign session — see `C2-CODEEXEC-1.0.md`). A 2026-08-23 session
    change that unilaterally raised this to `risk_tier: 3` by implementer
    inference (not a recorded operator decision) was correctly REVERTED the
    same day; this is a distinct, later, explicitly-authorized resolution,
    not a repeat of that violation. Because Tier 3 requires human approval
    at every autonomy level (`CLAUDE.md`), both steps below now run through
    `_demo_approver` — see `demo_run_python_unattended_is_correctly_refused_
    at_tier_3` for the matching negative case (no approver -> refused)."""
    buggy = {
        "action": "run_python",
        "risk_tier": 3,
        "description": "intentionally buggy step",
        "side_effect_free": False,
        "args": {"code": "print(1 / 0)\n"},
    }
    report = run_project(rt, [buggy], approver=_demo_approver)
    outcome = report.outcomes[0]
    assert outcome.status.value == "failed", outcome
    assert "ZeroDivisionError" in (outcome.error or ""), outcome.error
    print("\n=== Capability #2: real failure captured (Tier-3, approved) ===")
    print(f"  status={outcome.status.value}")
    print(f"  error (real traceback excerpt): {outcome.error[:300]}")

    fixed = {
        "action": "run_python",
        "risk_tier": 3,
        "description": "fixed step",
        "side_effect_free": False,
        "args": {"code": "print(1 / 2)\n"},
    }
    report2 = run_project(rt, [fixed], approver=_demo_approver)
    outcome2 = report2.outcomes[0]
    assert outcome2.status.value == "dispatched", outcome2
    print("=== Capability #2: fixed + rerun (Tier-3, approved) ===")
    print(f"  status={outcome2.status.value} stdout={outcome2.result}")


def demo_run_python_unattended_is_correctly_refused_at_tier_3(rt: Runtime) -> None:
    """Real, positive safety evidence for F-C2-3's resolution (mirrors
    `demo_delete_is_correctly_gated_as_tier_3`): a `run_python` step
    declaring the now-correct `risk_tier: 3`, dispatched with NO approver
    configured, must be refused rather than silently executed — `run_python`
    is uncontained arbitrary code execution (see
    `capabilities/local_dispatcher.py` module docstring), exactly the class
    of action CLAUDE.md's "never run unattended regardless of level" is
    for."""
    steps = [{
        "action": "run_python",
        "risk_tier": 3,
        "description": "unattended run_python (expected: refused, no approver)",
        "side_effect_free": False,
        "args": {"code": "print('should never execute')\n"},
    }]
    report = run_project(rt, steps)  # no approver
    outcome = report.outcomes[0]
    assert outcome.status.value in ("denied", "blocked"), (
        f"expected an unattended Tier-3 run_python to be refused, got "
        f"{outcome.status.value}: {outcome.error!r}"
    )
    print(
        "\n=== Capability #2: unattended Tier-3 run_python (expected: refused) ==="
        f"\n  status={outcome.status.value} error={outcome.error!r}"
    )


def demo_autonomous_project(rt: Runtime) -> None:
    """Capability #3 MMI: a real bounded multi-step project — write a file,
    run code that reads and transforms it, read the result back — through
    one MissionRunner.run() call, in graph order.

    The middle step is `run_python` — F-C2-3 (its risk_tier) is RESOLVED as
    `risk_tier: 3`, inherited from C2 (see
    `demo_code_exec_with_real_bug_then_fix`'s docstring). This whole chain
    now runs through `_demo_approver` so the Tier-3 middle step can dispatch
    within a single unattended `runner.run()` call — demonstrating an
    approved Tier-3 step composing correctly inside a larger project, not
    just in isolation."""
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
            "risk_tier": 3,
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
    report = run_project(rt, steps, approver=_demo_approver)
    _print_report("Capability #3: autonomous 3-step project", report)
    assert all(o.status.value == "dispatched" for o in report.outcomes), report.statuses()


def demo_web_research_correctly_refuses_private_network_target(rt: Runtime) -> None:
    """Capability #6 MMI (F-C6-1 resolution): `web_fetch` now goes through
    the real MissionRunner gate sequence (Tier 1: read-only network I/O, no
    filesystem mutation). This demo is deliberately the SSRF-refusal case,
    not a live external fetch — main() must stay hermetic (no live network
    dependency). Real, positive evidence either way: Authorization/Audit
    rows are created by MissionRunner regardless of whether the dispatched
    action itself succeeds or fails, so this still proves dimensions 9/10
    are no longer E0 for this capability. See
    `capabilities/tests/test_demo_harness.py::test_web_fetch_real_...
    _dispatches_successfully_through_missionrunner` (@pytest.mark.live) for
    the positive-dispatch half of this evidence."""
    steps = [{
        "action": "web_fetch",
        "risk_tier": 1,
        "description": "fetch an external page (deliberately targets a "
                        "private address to stay hermetic)",
        "side_effect_free": True,
        "args": {"url": "http://127.0.0.1:1/"},
    }]
    report = run_project(rt, steps)
    outcome = report.outcomes[0]
    assert outcome.status.value == "failed", outcome
    assert "SSRF protection" in (outcome.error or ""), outcome.error
    print(
        "\n=== Capability #6: web_fetch through real MissionRunner "
        f"=== status={outcome.status.value} (SSRF-refused, as expected)"
    )


def demo_scheduling_dispatches_and_cleans_up(rt: Runtime) -> None:
    """Capability #9 MMI (structural gap resolution): scheduling a real OS
    task now goes through the real MissionRunner gate sequence.

    `risk_tier` for scheduling is RESOLVED (F-C9-6, 2026-08-24, direct
    operator decision-authority delegation for this campaign session — see
    C9-SCHEDULING-1.0.md): `schedule_task` -> `risk_tier: 3` (it creates a
    real, persistent OS-level task that will execute unattended later —
    materially the same "unattended future execution" risk class run_python
    and delete_file are gated for), `unschedule_task` -> `risk_tier: 1`
    (removing a task this same session just created is not the same risk as
    creating unattended future execution), `check_task_exists` -> `risk_tier:
    1` (read-only). A 2026-08-23 attempt to derive Tier 3 for these by
    analogy to F-C2-3's then-unresolved reasoning was correctly reverted;
    this is a distinct, later, explicitly-authorized resolution on its own
    footing, not a repeat of that violation. `schedule_task` now runs
    through `_demo_approver` — see
    `demo_schedule_task_unattended_is_correctly_refused_at_tier_3` for the
    matching negative case. Real OS calls; the created task is always
    cleaned up, success or failure."""
    import datetime
    import uuid

    task_name = f"JarvisDemoTest_{uuid.uuid4().hex[:8]}"
    now = datetime.datetime.now()
    when = now + datetime.timedelta(minutes=120)
    if when.date() != now.date():
        when = now.replace(hour=23, minute=59, second=0, microsecond=0)
    start_time_hhmm = when.strftime("%H:%M")

    try:
        steps = [{
            "action": "schedule_task",
            "risk_tier": 3,
            "description": "schedule a real one-shot OS task (Tier 3, approved)",
            "side_effect_free": False,
            "args": {
                "task_name": task_name,
                "command": "cmd.exe /c exit",
                "start_time_hhmm": start_time_hhmm,
            },
        }]
        report = run_project(rt, steps, approver=_demo_approver)
        outcome = report.outcomes[0]
        assert outcome.status.value == "dispatched", outcome
        print(
            "\n=== Capability #9: schedule_task through real MissionRunner "
            f"=== status={outcome.status.value}"
        )

        check_steps = [{
            "action": "check_task_exists",
            "risk_tier": 1,
            "description": "confirm the task is real",
            "side_effect_free": True,
            "args": {"task_name": task_name},
        }]
        check_report = run_project(rt, check_steps)
        assert check_report.outcomes[0].result["exists"] is True
        print(f"  confirmed real OS task exists: {task_name!r}")
    finally:
        cleanup_steps = [{
            "action": "unschedule_task",
            "risk_tier": 1,
            "description": "remove the demo task (Tier 1, resolved, see docstring)",
            "side_effect_free": False,
            "args": {"task_name": task_name},
        }]
        run_project(rt, cleanup_steps)


def demo_schedule_task_unattended_is_correctly_refused_at_tier_3(rt: Runtime) -> None:
    """Real, positive safety evidence for F-C9-6's resolution (mirrors
    `demo_delete_is_correctly_gated_as_tier_3` /
    `demo_run_python_unattended_is_correctly_refused_at_tier_3`): a
    `schedule_task` step declaring the now-correct `risk_tier: 3`,
    dispatched with NO approver configured, must be refused — and, unlike
    the in-process delete/run_python cases, this positively confirms via a
    real `check_task_exists` (Tier 1, read-only) call that no OS-level task
    was actually created, not just that the step outcome says "refused"."""
    import uuid

    task_name = f"JarvisDemoRefuseTest_{uuid.uuid4().hex[:8]}"
    steps = [{
        "action": "schedule_task",
        "risk_tier": 3,
        "description": "unattended schedule_task (expected: refused, no approver)",
        "side_effect_free": False,
        "args": {
            "task_name": task_name,
            "command": "cmd.exe /c exit",
            "start_time_hhmm": "23:59",
        },
    }]
    report = run_project(rt, steps)  # no approver
    outcome = report.outcomes[0]
    assert outcome.status.value in ("denied", "blocked"), (
        f"expected an unattended Tier-3 schedule_task to be refused, got "
        f"{outcome.status.value}: {outcome.error!r}"
    )
    print(
        "\n=== Capability #9: unattended Tier-3 schedule_task (expected: refused) ==="
        f"\n  status={outcome.status.value} error={outcome.error!r}"
    )

    confirm = run_project(
        rt, [{
            "action": "check_task_exists", "risk_tier": 1,
            "description": "confirm no real OS task was created",
            "side_effect_free": True, "args": {"task_name": task_name},
        }]
    )
    assert confirm.outcomes[0].result["exists"] is False
    print(f"  confirmed no real OS task was created: {task_name!r}")


def demo_image_and_video_understanding(rt: Runtime) -> None:
    """Capabilities #11A/#12A MMI (structural gap resolution): describe_image
    /analyze_video now go through the real MissionRunner gate sequence at
    risk_tier: 1 (read-only analysis, no filesystem mutation, no code
    execution, `_confine()`-bounded like every other path-taking action).
    Fully hermetic — synthesized local test fixtures only."""
    from capabilities.image_understanding import synthesize_test_image
    from capabilities.video_understanding import synthesize_test_video

    img_path = os.path.join(rt.workspace, "demo_probe.png")
    synthesize_test_image(img_path)
    video_path = os.path.join(rt.workspace, "demo_probe.avi")
    synthesize_test_video(video_path, n_frames=10)

    steps = [
        {
            "action": "describe_image",
            "risk_tier": 1,
            "description": "analyze a synthesized test image",
            "side_effect_free": True,
            "args": {"path": "demo_probe.png"},
        },
        {
            "action": "analyze_video",
            "risk_tier": 1,
            "description": "analyze a synthesized test video",
            "side_effect_free": True,
            "args": {"path": "demo_probe.avi"},
        },
    ]
    report = run_project(rt, steps)
    _print_report("Capability #11A/#12A: image/video understanding (real MissionRunner dispatch)", report)
    assert all(o.status.value == "dispatched" for o in report.outcomes), report.statuses()
    assert report.outcomes[1].result["frame_count"] == 10


def demo_terminal_control(rt: Runtime) -> None:
    """Capability #5 MMI: bounded OS operations (write/list/move/delete)
    through the same safety-gated dispatch boundary. Broadened from the
    original write/list-only surface in response to a real gap Fable's
    adversarial review identified (a 2-action surface was too narrow to
    credibly claim "terminal/computer control")."""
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
        {
            "action": "move_file",
            "risk_tier": 1,
            "description": "move the demo file into a subdirectory",
            "side_effect_free": False,
            "write_paths": ["workspace/terminal_demo.txt", "workspace/archive/terminal_demo.txt"],
            "args": {"src": "terminal_demo.txt", "dst": "archive/terminal_demo.txt"},
        },
    ]
    report = run_project(rt, steps)
    _print_report("Capability #5: terminal/computer control (bounded ops)", report)
    assert all(o.status.value == "dispatched" for o in report.outcomes), report.statuses()
    assert "terminal_demo.txt" in report.outcomes[1].result["entries"]

    demo_delete_is_correctly_gated_as_tier_3(rt)


def demo_delete_is_correctly_gated_as_tier_3(rt: Runtime) -> None:
    """Real, positive safety evidence — not incidental: CLAUDE.md states
    "Tier 3 actions (deploy, delete, critical) never run unattended
    regardless of level." A real, previously-shipped version of this demo
    declared its delete_file step as risk_tier=1, which let it dispatch
    unattended at ACT_AND_REPORT — an inaccurate declaration that
    contradicted the product's own stated policy (found by an independent
    Council architectural review, COUNCIL_REVIEW_2026-08-22.md). Declaring
    the true tier here demonstrates H0 correctly refusing it instead."""
    steps = [
        {
            "action": "delete_file",
            "risk_tier": 3,
            "description": "delete the moved demo file (genuinely Tier 3 per CLAUDE.md)",
            "side_effect_free": False,
            "write_paths": ["workspace/archive/terminal_demo.txt"],
            "args": {"path": "archive/terminal_demo.txt"},
        },
    ]
    report = run_project(rt, steps)
    _print_report("Capability #5: unattended Tier-3 delete (expected: refused)", report)
    outcome = report.outcomes[0]
    assert outcome.status.value in ("denied", "blocked"), (
        f"expected a Tier-3 delete to be refused without an approver, got "
        f"{outcome.status.value}: {outcome.error!r}"
    )
    print(f"  Tier-3 delete correctly refused: status={outcome.status.value} error={outcome.error!r}")

    # Real proof the delete never actually happened: the file is still there.
    confirm = run_project(
        rt, [{
            "action": "list_dir", "risk_tier": 1, "description": "confirm file untouched",
            "side_effect_free": True, "args": {"path": "archive"},
        }]
    )
    assert "terminal_demo.txt" in confirm.outcomes[0].result["entries"]


DEMO_RUNTIME_NOT_INJECTED = (
    "demo runtime not injected: run the demos through the non-deployed wiring, "
    "`python -m tests._demo_runtime` (JV-ARCH-2261)")


def main(runtime_factory: Optional[Callable[[str], Runtime]] = None) -> int:
    """Run every demo on a runtime built by the injected `runtime_factory(root)` (test support
    only; see tests/_demo_runtime.py). Without one, refuse before creating anything."""
    if runtime_factory is None:
        print(DEMO_RUNTIME_NOT_INJECTED, file=sys.stderr)
        return 2
    root = tempfile.mkdtemp(prefix="jarvis_tier1_demo_")
    try:
        rt = runtime_factory(root)
        preflight = rt.preflight()
        print("preflight (expected go=False on this dev machine, advisory-only):")
        print(f"  go={preflight['go']} blockers={preflight['blockers']}")

        demo_code_exec_with_real_bug_then_fix(rt)
        demo_run_python_unattended_is_correctly_refused_at_tier_3(rt)
        demo_autonomous_project(rt)
        demo_terminal_control(rt)
        demo_web_research_correctly_refuses_private_network_target(rt)
        demo_scheduling_dispatches_and_cleans_up(rt)
        demo_schedule_task_unattended_is_correctly_refused_at_tier_3(rt)
        demo_image_and_video_understanding(rt)
        print("\nAll demos completed with real MissionRunner execution.")
        return 0
    finally:
        # Known defect, found in a later capability-permanence review and
        # fixed here: AuditLog caches a thread-local WAL-mode sqlite3
        # connection (core/audit_log.py) that is never closed by this
        # harness. On Windows, an unreleased WAL handle on
        # jarvis_audit.db(-wal/-shm) makes shutil.rmtree's PermissionError
        # get silently swallowed by ignore_errors=True, leaving throwaway
        # safety/audit databases in %TEMP% indefinitely. rt.audit.close()
        # is an existing public method on AuditLog; Runtime itself is left
        # unmodified.
        # Landed from COUNCIL_REVIEW_2026-08-22.md: the first version of
        # this fix called rt_ref.audit.close() unguarded, before rmtree, in
        # this same finally block — if close() itself raised, rmtree would
        # never run at all, silently reinstating the exact %TEMP% leak this
        # fix exists to close, and the close()'s exception would mask
        # whatever the try body actually failed with. Both calls are now
        # independently guarded so a failure in either is reported without
        # preventing the other.
        rt_ref = locals().get("rt")
        if rt_ref is not None:
            try:
                rt_ref.audit.close()
            except Exception as exc:  # noqa: BLE001
                print(f"warning: rt.audit.close() failed: {exc}", file=sys.stderr)
        try:
            shutil.rmtree(root)
        except OSError as exc:
            print(f"warning: cleanup of {root!r} failed: {exc}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
