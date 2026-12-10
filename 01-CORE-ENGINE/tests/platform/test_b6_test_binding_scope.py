"""Owner Decision 33 (2026-12-10): the B6 test emulation is TEST-ONLY and production stays fail-closed.

1. A production Runtime (and the production daemon entry point) built on this host WITHOUT the
   test emulation, with B6 (PR #83) present, is HALTED: binding unverified, autonomy/audit
   unopened, preflight no-go, and `python -m jarvis_platform once` exits EXIT_HALTED. On Windows
   the reason is the binding's own "Linux descriptor and mount checks unavailable". Nothing here
   is silently armed.
2. tests/platform/_b6_test_binding.py is referenced only by tests/ and the [SIMULATED] sim harness;
   no production module (daemon entry point, kernel, deploy) names it or #83's test helper.
3. Without B6 code in the tree the emulation is a no-op.
"""
import os
import pathlib
import sys

import pytest

from tests.platform import _b6_test_binding as T

ENGINE = pathlib.Path(__file__).resolve().parents[2]          # 01-CORE-ENGINE
REPO = ENGINE.parent

needs_b6 = pytest.mark.skipif(not T.b6_present(), reason="B6 (core/safety_binding.py, PR #83) not in this tree")


@pytest.fixture
def production_env(tmp_path, monkeypatch):
    """The same temp layout the platform fixtures use, but with NO b6_binding emulation."""
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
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
    from core import safety, safety_binding
    # Start from a clean process latch so the halt below is proven to come from THIS Runtime
    # (monkeypatch restores the previous value afterwards), and prove no emulation is installed.
    monkeypatch.setattr(safety, "_LATCH_REASON", None)
    assert safety_binding.pin_directory.__module__ == "core.safety_binding"
    assert safety_binding.SafetyBinding.require_daemon.__module__ == "core.safety_binding"
    return data


@needs_b6
def test_production_runtime_with_b6_and_no_emulation_is_halted_not_armed(production_env):
    from core.bootstrap import Runtime
    from core.safety import SystemHalted
    rt = Runtime()
    binding = rt.kill_switch.binding_report()
    assert binding["verified"] is False
    assert rt.autonomy is None and rt.audit is None            # stores never opened
    status = rt.kill_switch.status()
    assert status.halted is True and status.running is False
    with pytest.raises(SystemHalted):
        rt.kill_switch.assert_running("production start")
    assert rt.kill_switch.permits_new_work() is False
    report = rt.preflight()
    assert report["go"] is False and report["blockers"]
    if sys.platform == "win32":
        assert "Linux descriptor and mount checks unavailable" in status.detail
    # still halted on a second look: the latch holds for the process
    assert rt.kill_switch.status().halted is True


@needs_b6
def test_production_daemon_entry_point_with_b6_exits_halted(production_env, capsys):
    from jarvis_platform import __main__ as M
    assert M.main(["once"]) == M.EXIT_HALTED == 3
    out = capsys.readouterr().out
    assert out.startswith("refused: ") and "halted" in out


def _py_files(root):
    return [p for p in root.rglob("*.py") if "__pycache__" not in p.parts]


def test_test_emulation_is_not_referenced_by_production_code():
    names = ("_b6_test_binding", "_cp0708_service_worker", "enroll_test_binding", "enroll_runtime")
    allowed = {ENGINE / "jarvis_platform" / "sim" / "harness.py"}       # [SIMULATED] only
    roots = [ENGINE / "jarvis_platform", ENGINE / "core", ENGINE / "security", ENGINE / "infrastructure"]
    offenders = []
    for root in roots:
        for p in _py_files(root):
            if p in allowed:
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            offenders += [f"{p.relative_to(ENGINE)}: {n}" for n in names if n in text]
    for deploy in (ENGINE / "deploy", REPO / "deploy"):
        if deploy.is_dir():
            for p in deploy.rglob("*"):
                if p.is_file() and "__pycache__" not in p.parts:
                    text = p.read_text(encoding="utf-8", errors="replace")
                    offenders += [f"{p}: {n}" for n in ("_b6_test_binding", "enroll_test_binding") if n in text]
    assert offenders == []


def test_production_entry_points_do_not_import_the_sim():
    for rel in ("jarvis_platform/__main__.py", "jarvis_platform/daemon/daemon.py",
                "jarvis_platform/api/server.py"):
        text = (ENGINE / rel).read_text(encoding="utf-8")
        assert "jarvis_platform.sim" not in text and "from .sim" not in text and "tests." not in text, rel


def test_sim_harness_uses_the_emulation_only_when_b6_is_present_and_labels_it():
    text = (ENGINE / "jarvis_platform" / "sim" / "harness.py").read_text(encoding="utf-8")
    assert "if _b6_present():" in text and "self._b6_patch.undo()" in text
    from jarvis_platform.sim.harness import b6_binding_mode
    mode = b6_binding_mode()
    if T.b6_present():
        assert mode == T.LABEL and "TEST-EMULATED" in mode and "NOT a production enrollment" in mode
    else:
        assert mode == T.ABSENT_LABEL


def test_emulation_is_a_no_op_without_b6(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "b6_present", lambda: False)
    assert T.enroll_test_binding(tmp_path / "data" / "s.db", tmp_path / "halt" / "HALT", monkeypatch) is False
    assert not (tmp_path / "halt").exists() and not (tmp_path / "data").exists()
    assert T.describe() == T.ABSENT_LABEL


@needs_b6
def test_emulation_refuses_without_a_caller_owned_monkeypatch(tmp_path):
    with pytest.raises(ValueError, match="TEST-ONLY"):
        T.enroll_test_binding(tmp_path / "data" / "s.db", tmp_path / "halt" / "HALT", None)
