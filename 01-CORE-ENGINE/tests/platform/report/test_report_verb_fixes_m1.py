"""REVIEW-features S3 / S5 / N2 / N3 / N5 and REVIEW-safety N8 (report and intake side).

S3: `python -m jarvis_platform report <id> [--verify]` routes to the report module with the
configured data dir; exit codes 0 / 1 MISMATCH / 2 no mission / 64 usage.
"""
import os

import pytest

from jarvis_platform import __main__ as M
from jarvis_platform.daemon import MissionQueue, intake
from jarvis_platform.daemon.queue import QState, prepare_queue_db
from jarvis_platform.evidence import store as ev_store
from jarvis_platform.report import morning
from tests.platform._provenance import seed



def step(step_id, action, argv=None, tier=1, description="d"):
    s = {"step_id": step_id, "action": action, "risk_tier": tier, "description": description,
         "side_effect_free": True, "args": {}}
    if argv is not None:
        s["args"] = {"argv": list(argv)}
    return s


def _tool(name, tier, result):
    return {"action": name, "tier": tier, "scopes": [], "run": lambda args: dict(result),
            "description": f"{name} stand-in"}

SECRET = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2"


@pytest.fixture
def queued(seeded, env):
    q = MissionQueue(prepare_queue_db(str(env.data)))
    tid = seed(q, "fix the failing calc test", repo=str(env.tmp / "repo"), budget={}, actor="t")
    q.set_mission(tid, seeded.mission_id)
    bare = seed(q, "not started yet", repo=str(env.tmp / "repo"), budget={}, actor="t")
    q.close()
    return tid, bare


def test_report_verb_renders_verifies_and_uses_the_configured_data_dir(queued, env, capsys):
    tid, bare = queued
    assert M.main(["report", str(tid)]) == 0
    assert os.path.isfile(env.data / "reports" / f"task-{tid}.md")          # JARVIS_DATA, not ./data
    capsys.readouterr()
    assert M.main(["report", str(tid), "--verify"]) == morning.EXIT_OK
    assert "every line of the report matches" in capsys.readouterr().out
    saved = env.data / "reports" / f"task-{tid}.md"
    saved.write_text(saved.read_text(encoding="utf-8") + "\n**VERIFIED** forged line\n", encoding="utf-8")
    assert M.main(["report", str(tid), "--verify"]) == morning.EXIT_MISMATCH
    assert "MISMATCH" in capsys.readouterr().out
    assert M.main(["report", str(tid), "--bogus"]) == morning.EXIT_USAGE
    assert M.main(["report", str(tid), "--data-dir", str(env.tmp)]) == 64      # data dir is JARVIS_DATA
    assert M.main(["report", str(bare)]) == morning.EXIT_NO_RECORD              # no mission: non-zero
    assert M.main(["report", "999"]) == intake.EXIT_FAILED


def test_report_out_write_failure_is_reported_not_a_traceback(queued, env, capsys):
    tid, _ = queued
    bad = env.tmp / "no-such-dir" / "r.md"
    assert M.main(["report", str(tid), "--out", str(bad)]) == morning.EXIT_USAGE
    assert "cannot write" in capsys.readouterr().out
    assert M.main(["report", str(tid), "--verify", "--out", str(env.tmp / "x.md")]) == morning.EXIT_USAGE
    # REVIEW-M1-fixes NIT 10: --report without --verify would be ignored silently: refused
    capsys.readouterr()
    assert M.main(["report", str(tid), "--report", str(env.tmp / "x.md")]) == morning.EXIT_USAGE
    assert "usage" in capsys.readouterr().out.lower()


def test_default_paths_never_fall_back_to_cwd_data():
    p = ev_store.default_paths(env={})
    assert p["data"] == os.path.join("/srv/jarvis", "data")


def test_missing_exit_code_is_not_reported_as_tests_passed(make_engine, env):
    no_rc = _tool("t_pytest_norc", 1, {"ok": True, "stdout": "..\n2 passed in 0.05s\n", "stderr": ""})
    eng = make_engine([step("s1", "t_pytest_norc", ["python", "-m", "pytest", "-q"])],
                      extra_tools=[no_rc])
    mid = eng.create("tests without an exit code")
    eng.run(mid, {"task": {"task_id": "T-9"}})
    text = morning.render("T-9", save=False)
    assert "tests passed" not in text
    assert "test result NOT RECORDED" in text


def test_unattested_sandboxed_start_is_never_a_success(make_engine, env):
    start = _tool("t_app_run", 1, {"ok": True, "running": True, "sandboxed": None, "pid": None})
    eng = make_engine([step("s1", "t_app_run", ["python", "app.py"])], extra_tools=[start])
    mid = eng.create("start the app")
    eng.run(mid, {"task": {"task_id": "T-8"}})
    text = morning.render("T-8", save=False)
    assert "did NOT attest a sandboxed run" in text


def test_report_fallback_and_queue_reason_are_redacted(env, capsys, monkeypatch):
    q = MissionQueue(prepare_queue_db(str(env.data)))
    tid = seed(q, "g", repo="/r", budget={}, actor="t")
    q.claim_next()
    q.finish(tid, QState.FAILED, f"boom {SECRET}")
    import sys
    monkeypatch.setitem(sys.modules, "jarvis_platform.report", None)   # report package unavailable
    assert intake._report(q, tid, [], str(env.data)) == intake.EXIT_FAILED
    out = capsys.readouterr().out
    assert SECRET not in out and "boom" in out
    assert SECRET not in str(intake.task_view(q.get(tid)))


def test_interrupt_running_reason_is_capped(env):
    q = MissionQueue(str(env.data / "q2.db"))
    tid = seed(q, "g")
    q.claim_next()
    q.interrupt_running("x" * 2000)
    assert len(q.get(tid).reason) == 500


def test_budget_above_ceiling_is_reported(monkeypatch, capsys):
    monkeypatch.setenv("JARVIS_BUDGET_MAX_COST_USD", "20")
    notes = intake.budget_ceiling_notes(intake.build_budget(max_cost=50))
    assert notes and "above the configured ceiling 20" in notes[0]
    assert intake.budget_ceiling_notes(intake.build_budget(max_cost=5)) == []
