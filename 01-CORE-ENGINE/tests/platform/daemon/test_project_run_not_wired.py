"""REVIEW-M1-fixes finding 3 (safety review N1, partial): production does not wire `project_run`.

A nested mission started by `project_run` shares its parent's budget row (budget/hook.py), but its
processes and containers are still registered under the SUB-mission's key (mission/engine.py sets
`procs.set_current_task(<sub-mission key>)` per step), so a budget stop of the parent
(`kill_task(parent)`) misses them; only HALT (`kill_all`) still reaches them. That gap is latent
only while production never configures project mode. This test pins that fact: if
`build_daemon()` ever wires `projects.configure(...)`, it fails, and the nested process key must be
fixed first (the engine must reuse the enclosing task's key when `budget.current_task()` is set).
No mission runs; the production dispatcher's `project_run` is called directly and must refuse.
"""
import pytest

from jarvis_platform import __main__ as M
from jarvis_platform.daemon import procs
from jarvis_platform.tools import projects


@pytest.fixture
def world(tmp_path, monkeypatch, b6_binding):
    app, data = tmp_path / "app", tmp_path / "data"
    (app / "workspace").mkdir(parents=True)
    data.mkdir()
    (tmp_path / "halt").mkdir()
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")
    # start from the unconfigured module state whatever an earlier test (e.g. the sim harness) did
    monkeypatch.setattr(projects, "_engine_factory", None)
    procs.configure_ledger(None)
    yield
    procs.configure_ledger(None)


def test_build_daemon_leaves_project_run_unconfigured_and_refusing(world):
    d = M.build_daemon()                       # production wiring, production dispatcher
    assert d is not None
    assert projects._engine_factory is None, (
        "build_daemon() now wires project_run: fix the nested-mission process key first "
        "(REVIEW-M1-fixes finding 3) and then update this test")
    disp = M.production_dispatcher()
    try:
        res = disp({"action": "project_run", "args": {"goal": "a nested goal"}})
    except Exception as exc:                   # ToolError / ToolRefused: refused before any mission
        assert "no Mission Engine configured" in str(exc), repr(exc)
    else:
        assert isinstance(res, dict) and res.get("ok") is not True, res
        assert "no Mission Engine configured" in repr(res), res
