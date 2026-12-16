"""Tests for capabilities/demo_harness.py's own process hygiene.

The demos themselves (#2/#3/#5 real MissionRunner execution) are already
exercised end-to-end by running `main(runtime_factory=build_throwaway_runtime)` directly here — this is
deliberately not mocked, since the whole point of demo_harness.py is to be
a real, non-mocked execution path.
"""

import os
import shutil
import tempfile

import pytest

from capabilities.demo_harness import (
    main,
    run_project,
)
from tests._demo_runtime import build_throwaway_runtime  # JV-ARCH-2261: test support


@pytest.mark.live
def test_main_completes_and_cleans_up_its_own_temp_root(monkeypatch):
    # Landed after a real, reproduced defect (found in a later
    # capability-permanence review): AuditLog's cached WAL-mode sqlite3
    # connection was never closed by this harness, so on Windows the
    # unreleased file handle made shutil.rmtree's PermissionError get
    # silently swallowed by ignore_errors=True — throwaway safety/audit
    # databases were left behind in %TEMP% indefinitely. This test proves
    # the real fix by inspecting the actual filesystem, not by mocking
    # shutil.rmtree.
    created_roots = []
    real_mkdtemp = tempfile.mkdtemp

    def _tracking_mkdtemp(*args, **kwargs):
        path = real_mkdtemp(*args, **kwargs)
        if kwargs.get("prefix", "").startswith("jarvis_tier1_demo_") or (
            args and str(args[-1]).startswith("jarvis_tier1_demo_")
        ):
            created_roots.append(path)
        return path

    monkeypatch.setattr("capabilities.demo_harness.tempfile.mkdtemp", _tracking_mkdtemp)

    rc = main(runtime_factory=build_throwaway_runtime)

    assert rc == 0
    assert len(created_roots) == 1
    assert not os.path.exists(created_roots[0]), (
        f"demo_harness left its temp root behind: {created_roots[0]!r} — "
        f"the AuditLog connection-leak cleanup defect has regressed"
    )


# ---------------------------------------------------------------------------
# C3-PROJECTEXEC-1.0 contract review, F-C3-1: MissionRunner's documented
# fail-stop behavior (core/mission_runner.py: "a refused step takes its
# dependents with it... an unhandled failure is a stop") was never
# demonstrated against this module's actual #3 demo composition shape
# (write_file -> run_python -> read_file) — only tested generically
# elsewhere. Real, not mocked: uses the same build_throwaway_runtime/
# run_project this module's own demos use.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("prior", [None, "0"], ids=["unset", "explicitly-off"])
def test_demo_opt_in_does_not_leak_into_the_process_environment(monkeypatch, prior):
    """F-008 (Codex review r1): the demo's local-execution opt-in must apply
    only to its own dispatcher; the caller's environment is restored and a
    dispatcher built afterwards stays disabled."""
    from capabilities import demo_harness
    from capabilities.local_dispatcher import LocalDispatchError, LocalDispatcher

    if prior is None:
        monkeypatch.delenv("JARVIS_ENABLE_LOCAL_EXECUTION", raising=False)
    else:
        monkeypatch.setenv("JARVIS_ENABLE_LOCAL_EXECUTION", prior)
    root = tempfile.mkdtemp(prefix="jarvis_tier1_optin_test_")
    try:
        rt = build_throwaway_runtime(root)
        assert os.environ.get("JARVIS_ENABLE_LOCAL_EXECUTION") == prior
        demo = demo_harness._demo_dispatcher(rt)
        assert demo._local_execution_enabled is True
        assert os.environ.get("JARVIS_ENABLE_LOCAL_EXECUTION") == prior
        later = LocalDispatcher(rt.workspace, rt.app, os.path.join(rt.data, "pm.db"), "later")
        with pytest.raises(LocalDispatchError, match="run_python is disabled"):
            later({"action": "run_python", "args": {"code": "print(1)"}})
    finally:
        try:
            rt.audit.close()
        except Exception:
            pass
        shutil.rmtree(root, ignore_errors=True)


def test_autonomous_project_composition_stops_at_the_failing_step():
    root = tempfile.mkdtemp(prefix="jarvis_tier1_contract_test_")
    try:
        rt = build_throwaway_runtime(root)
        steps = [
            {
                "action": "write_file",
                "risk_tier": 1,
                "description": "create report input",
                "side_effect_free": False,
                "write_paths": ["workspace/report.txt"],
                "args": {"path": "report.txt", "content": "alpha\n"},
            },
            {
                "action": "run_python",
                "risk_tier": 3,
                "description": "deliberately failing step",
                "side_effect_free": False,
                "args": {"code": "raise RuntimeError('deliberate failure')"},
            },
            {
                "action": "read_file",
                "risk_tier": 1,
                "description": "must never be reached",
                "side_effect_free": True,
                "args": {"path": "report.txt"},
            },
        ]
        report = run_project(rt, steps, approver=lambda step, reasons: (True, "test-authored action", "test-operator"))
        assert len(report.outcomes) == 2, (
            "the third step (read_file) must never be dispatched once the "
            "second step fails unhandled — MissionRunner's documented "
            "fail-stop behavior was not honored for this composition"
        )
        assert report.outcomes[0].status.value == "dispatched"
        assert report.outcomes[1].status.value == "failed"
        # The failure must come from the deliberate Python exception, not
        # from a dispatcher refusal (F-008 local-execution gate).
        assert "deliberate failure" in (report.outcomes[1].error or "")
        assert "is disabled" not in (report.outcomes[1].error or "")
    finally:
        try:
            rt.audit.close()
        except Exception:
            pass
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# B6 follow-up (COUNCIL-b6-harness-scope-1205-r1, ruling b): when startup
# leaves the runtime stores unopened, run_project() reports the preflight
# blockers and refuses before changing autonomy or dispatching, instead of
# crashing with AttributeError. The ordinary advisory-only go=False demo
# configuration (stores open) must keep working.
# ---------------------------------------------------------------------------


def _leave_stores_unopened(rt):
    """Put a real throwaway runtime in the state Runtime.__init__ leaves on a
    startup store blocker: blocker recorded, private kill switch latched,
    autonomy and audit stores not opened."""
    rt.audit.close()
    rt._store_blocker = "simulated startup store blocker"
    rt.kill_switch._latch(rt._store_blocker)
    rt.autonomy = None
    rt.audit = None


def test_run_project_refuses_cleanly_when_runtime_stores_unopened(monkeypatch):
    from capabilities import demo_harness
    from capabilities.local_dispatcher import LocalDispatcher

    calls = []
    monkeypatch.setattr(
        LocalDispatcher, "__call__", lambda self, step, /: calls.append(step)
    )
    monkeypatch.setattr(
        demo_harness, "MissionRunner",
        lambda *a, **k: calls.append(("MissionRunner", a, k)),
    )
    monkeypatch.setattr(
        demo_harness, "_demo_dispatcher", lambda rt: calls.append("dispatcher")
    )
    root = tempfile.mkdtemp(prefix="jarvis_tier1_unopened_test_")
    try:
        rt = build_throwaway_runtime(root)
        _leave_stores_unopened(rt)
        steps = [{
            "action": "list_dir", "risk_tier": 1, "description": "must not run",
            "side_effect_free": True, "args": {"path": "."},
        }]
        with pytest.raises(RuntimeError, match="runtime stores unopened") as info:
            run_project(rt, steps)
        assert "simulated startup store blocker" in str(info.value)
        assert calls == []
        assert rt.autonomy is None and rt.audit is None
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_run_project_keeps_advisory_go_false_behaviour_with_open_stores():
    root = tempfile.mkdtemp(prefix="jarvis_tier1_advisory_test_")
    try:
        rt = build_throwaway_runtime(root)
        preflight = rt.preflight()
        assert preflight["go"] is False
        assert rt.autonomy is not None and rt.audit is not None
        report = run_project(rt, [{
            "action": "list_dir", "risk_tier": 1, "description": "advisory demo",
            "side_effect_free": True, "args": {"path": "."},
        }])
        assert report.outcomes[0].status.value == "dispatched"
    finally:
        try:
            rt.audit.close()
        except Exception:
            pass
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# F-C6-1 resolution evidence: web_fetch now goes through the real
# MissionRunner gate sequence — real Authorization (Tier/autonomy check) and
# real Audit (hash-chained rows) coverage, where none existed before at all
# (dimensions 9/10 were E0). The refusal case below is hermetic and still
# proves this: MissionRunner's audit rows are written regardless of whether
# the dispatched action itself succeeds.
# ---------------------------------------------------------------------------


def test_web_fetch_step_produces_real_authorization_and_audit_rows():
    root = tempfile.mkdtemp(prefix="jarvis_tier1_c6_audit_test_")
    try:
        rt = build_throwaway_runtime(root)
        steps = [{
            "action": "web_fetch",
            "risk_tier": 1,
            "description": "fetch (deliberately refused, hermetic)",
            "side_effect_free": True,
            "args": {"url": "http://127.0.0.1:1/"},
        }]
        report = run_project(rt, steps)
        outcome = report.outcomes[0]
        assert outcome.status.value == "failed"
        rows = rt.audit.conn.execute(
            "SELECT phase, decision, actor FROM audit_log "
            "WHERE correlation_id = ? ORDER BY seq",
            (outcome.correlation_id,),
        ).fetchall()
        phases = [r[0] for r in rows]
        assert "intent" in phases, f"no intent phase recorded: {rows}"
        assert "authorization" in phases, f"no authorization phase recorded: {rows}"
        assert "outcome" in phases, f"no outcome phase recorded: {rows}"
        reconstructed = rt.audit.reconstruct(outcome.correlation_id)
        assert reconstructed.status.name == "FAILED"
    finally:
        try:
            rt.audit.close()
        except Exception:
            pass
        shutil.rmtree(root, ignore_errors=True)


@pytest.mark.live
def test_web_fetch_real_fetch_dispatches_successfully_through_missionrunner():
    root = tempfile.mkdtemp(prefix="jarvis_tier1_c6_live_test_")
    try:
        rt = build_throwaway_runtime(root)
        steps = [{
            "action": "web_fetch",
            "risk_tier": 1,
            "description": "real external fetch through MissionRunner",
            "side_effect_free": True,
            "args": {"url": "https://example.com"},
        }]
        report = run_project(rt, steps)
        outcome = report.outcomes[0]
        assert outcome.status.value == "dispatched", outcome
        assert "Example Domain" in outcome.result["title"]
        rows = rt.audit.conn.execute(
            "SELECT phase, decision, actor FROM audit_log "
            "WHERE correlation_id = ? ORDER BY seq",
            (outcome.correlation_id,),
        ).fetchall()
        assert ("outcome", "ok", "executor") in [
            (r[0], r[1], r[2]) for r in rows
        ]
    finally:
        try:
            rt.audit.close()
        except Exception:
            pass
        shutil.rmtree(root, ignore_errors=True)


@pytest.mark.live
def test_schedule_task_step_produces_real_authorization_and_audit_rows():
    """C9 structural gap resolution: schedule_task now goes through real
    MissionRunner Authorization/Audit, same as web_fetch (F-C6-1).
    Uses the registered Tier 3 and explicit consent for the test-authored
    action. This opt-in test creates a real OS task; cleanup is performed
    directly by the test operator, outside a new dispatcher session."""
    import datetime
    import uuid

    root = tempfile.mkdtemp(prefix="jarvis_tier1_c9_audit_test_")
    task_name = f"JarvisAuditTest_{uuid.uuid4().hex[:8]}"
    now = datetime.datetime.now()
    when = now + datetime.timedelta(minutes=120)
    if when.date() != now.date():
        when = now.replace(hour=23, minute=59, second=0, microsecond=0)
    start_time_hhmm = when.strftime("%H:%M")
    rt = None
    try:
        rt = build_throwaway_runtime(root)
        steps = [{
            "action": "schedule_task",
            "risk_tier": 3,
            "description": "real scheduled task",
            "side_effect_free": False,
            "args": {
                "task_name": task_name,
                "command": "cmd.exe /c exit",
                "start_time_hhmm": start_time_hhmm,
            },
        }]
        report = run_project(rt, steps, approver=lambda step, reasons: (True, "test-authored action", "test-operator"))
        outcome = report.outcomes[0]
        assert outcome.status.value == "dispatched", outcome
        rows = rt.audit.conn.execute(
            "SELECT phase, decision, actor FROM audit_log "
            "WHERE correlation_id = ? ORDER BY seq",
            (outcome.correlation_id,),
        ).fetchall()
        phases = [r[0] for r in rows]
        assert "intent" in phases
        assert "authorization" in phases
        assert "outcome" in phases
    finally:
        if rt is not None:
            from capabilities.scheduling import delete_task
            delete_task(task_name)
            try:
                rt.audit.close()
            except Exception:
                pass
        shutil.rmtree(root, ignore_errors=True)


def test_describe_image_and_analyze_video_steps_produce_real_audit_rows():
    """C11A/C12A structural gap resolution: real Authorization/Audit
    evidence via MissionRunner, where none existed before at all."""
    pytest.importorskip("PIL", reason="requires Pillow (optional; capabilities/requirements.txt)")
    pytest.importorskip("cv2", reason="requires opencv-python-headless (optional; capabilities/requirements.txt)")
    pytest.importorskip("numpy", reason="requires numpy (optional; capabilities/requirements.txt)")
    from capabilities.image_understanding import synthesize_test_image
    from capabilities.video_understanding import synthesize_test_video

    root = tempfile.mkdtemp(prefix="jarvis_tier1_c11_c12_audit_test_")
    try:
        rt = build_throwaway_runtime(root)
        img_path = os.path.join(rt.workspace, "audit_probe.png")
        synthesize_test_image(img_path)
        steps = [{
            "action": "describe_image",
            "risk_tier": 1,
            "description": "audit evidence probe",
            "side_effect_free": True,
            "args": {"path": "audit_probe.png"},
        }]
        report = run_project(rt, steps)
        outcome = report.outcomes[0]
        assert outcome.status.value == "dispatched"
        rows = rt.audit.conn.execute(
            "SELECT phase, decision, actor FROM audit_log "
            "WHERE correlation_id = ? ORDER BY seq",
            (outcome.correlation_id,),
        ).fetchall()
        phases = [r[0] for r in rows]
        assert "intent" in phases and "authorization" in phases and "outcome" in phases

        video_path = os.path.join(rt.workspace, "audit_probe.mp4")
        synthesize_test_video(video_path, n_frames=10)
        video_steps = [{
            "action": "analyze_video",
            "risk_tier": 1,
            "description": "video audit evidence probe",
            "side_effect_free": True,
            "args": {"path": "audit_probe.mp4"},
        }]
        video_report = run_project(rt, video_steps)
        video_outcome = video_report.outcomes[0]
        assert video_outcome.status.value == "dispatched", video_outcome
        assert video_outcome.correlation_id != outcome.correlation_id
        video_rows = rt.audit.conn.execute(
            "SELECT phase, decision, tool FROM audit_log "
            "WHERE correlation_id = ? ORDER BY seq",
            (video_outcome.correlation_id,),
        ).fetchall()
        # StepOutcome has no action field; its intent row records the tool.
        assert [r[2] for r in video_rows if r[0] == "intent"] == [
            "analyze_video"
        ], video_rows
        assert [r[1] for r in video_rows if r[0] == "authorization"] == [
            "allow"
        ], video_rows
        assert [r[1] for r in video_rows if r[0] == "outcome"] == [
            "ok"
        ], video_rows
    finally:
        try:
            rt.audit.close()
        except Exception:
            pass
        shutil.rmtree(root, ignore_errors=True)


