"""F-094 / P1: role-scoped preflight (P1-G0-design-v1 sections 3-6, Council
O2-P1-G1, COUNCIL-f093-remedy-design-r1 O-2b, CONTRACT-B6-R1 WP-P1; owner
Decisions 47-48).

`Runtime.preflight(*, role="full")` recognizes exactly two built-in role
strings. Only the literal ``"reconciliation_sweep"`` role, passed by
`core.reconciliation_sweep.run_one_sweep` alone, drops the workspace-writable
REQUIREMENT (the measured value is still reported). Every other check and
blocker is identical for every role; an unknown role is refused.

Mocked nominal enforcement here is hermetic branch coverage only, not
evidence of production enforceability or of F-093 resolution.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

from core.autonomy import AutonomyLevel
from core.bootstrap import (
    PREFLIGHT_ROLE_FULL,
    PREFLIGHT_ROLE_RECONCILIATION_SWEEP,
    UNKNOWN_PREFLIGHT_ROLE_BLOCKER,
    Runtime,
)
from security.exec_verify import ExecutableRefusal
from tests._cp0708_service_worker import setup_enrollment
from tests.cp13_test_support import TestExecutableBinding

SWEEP = "reconciliation_sweep"
ENGINE_ROOT = Path(__file__).resolve().parents[1]
_REAL_ACCESS = os.access


@pytest.fixture
def env(tmp_path, monkeypatch):
    """An unhardened throwaway environment (same shape as tests/test_bootstrap.py)."""
    app = tmp_path / "app"
    app.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    workspace = app / "workspace"
    workspace.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"          # absent = armed

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(workspace))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    setup_enrollment(data / "jarvis_safety.db", halt_file, monkeypatch)
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    return halt_file


def make_nominal(monkeypatch, *, workspace_writable=True, data_writable=True,
                 level=AutonomyLevel.OBSERVE):
    """A real Runtime whose enforcement reports are nominal (the dev host is
    advisory) and whose workspace/data writability is controlled. The real
    `preflight` method, halt file, safety binding and audit chain are used."""
    rt = Runtime()
    rt.codex_executable = TestExecutableBinding("codex")
    rt.systemctl_executable = TestExecutableBinding("systemctl")
    monkeypatch.setattr(rt.kill_switch, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    monkeypatch.setattr(rt.scope_guard, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    monkeypatch.setattr(rt.autonomy, "current", lambda: level)
    workspace, data = rt.workspace, rt.data

    def access(path, mode, *args, **kwargs):
        if path == workspace:
            return workspace_writable
        if path == data:
            return data_writable
        return True

    monkeypatch.setattr(os, "access", access)
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    return rt


def ws_blocker(rt):
    return f"workspace not writable: {rt.workspace}"


# ---------------------------------------------------- P1-T1 default compatibility

def test_t1_default_equals_explicit_full(env, monkeypatch):
    rt = make_nominal(monkeypatch, workspace_writable=False)
    default, full = rt.preflight(), rt.preflight(role="full")
    for key in ("go", "checks", "blockers", "halted", "autonomy"):
        assert default[key] == full[key]
    assert default["blockers"] == [ws_blocker(rt)]
    assert default["role"] == full["role"] == PREFLIGHT_ROLE_FULL == "full"
    assert default["role_valid"] is True
    assert default["resource_requirements"] == {"workspace_writable": True,
                                                "data_writable": True}


@pytest.mark.xfail(strict=True, reason="JV-SEC-2321 / JV-SEC-1702: pins the preflight report key set from "
                                       "before the host_boundary and audit_log sections (COUNCIL-fix1215-w1 item 10)")
def test_pin_t1_report_key_set_without_host_boundary(env, monkeypatch):
    """Split out of test_t1_report_keys_are_additive_only."""
    assert set(make_nominal(monkeypatch).preflight()) == {
        "go", "checks", "blockers", "executable_security", "autonomy", "halted",
        "kill_switch", "scope_guard", "safety_binding",
        "role", "role_valid", "resource_requirements",
    }


def test_t1_report_keys_are_additive_only(env, monkeypatch):
    report = make_nominal(monkeypatch).preflight()
    # JV-SEC-2321 / JV-SEC-1702 (COUNCIL-fix1215-w1 item 10): two report sections are added
    # (host_boundary, audit_log). The checks list below, which decides go/no-go, is unchanged.
    assert set(report) == {
        "go", "checks", "blockers", "executable_security", "autonomy", "halted",
        "kill_switch", "scope_guard", "safety_binding",
        "role", "role_valid", "resource_requirements",
        "host_boundary", "audit_log",
    }
    assert list(report["checks"]) == [
        "kill_switch_os_enforced", "scope_guard_os_enforced", "audit_chain_intact",
        "autonomy_is_observe", "workspace_nested_under_app", "workspace_writable",
        "data_writable", "running_as_root", "executable_identity_bound",
        "state_paths_absolute",
    ]


def test_t1_role_is_keyword_only(env, monkeypatch):
    rt = make_nominal(monkeypatch)
    with pytest.raises(TypeError):
        rt.preflight(SWEEP)


# ---------------------------------------------------- P1-T2 resource matrix

@pytest.mark.parametrize("workspace_writable,data_writable,role,go,expected", [
    (True, True, "full", True, []),
    (True, True, SWEEP, True, []),
    (False, True, "full", False, ["ws"]),
    (False, True, SWEEP, True, []),          # the F-094 fix
    (True, False, "full", False, ["data"]),
    (True, False, SWEEP, False, ["data"]),
    (False, False, "full", False, ["ws", "data"]),
    (False, False, SWEEP, False, ["data"]),
])
def test_t2_resource_matrix(env, monkeypatch, workspace_writable, data_writable,
                            role, go, expected):
    rt = make_nominal(monkeypatch, workspace_writable=workspace_writable,
                      data_writable=data_writable)
    report = rt.preflight(role=role)
    names = {"ws": ws_blocker(rt), "data": f"data not writable: {rt.data}"}
    assert report["go"] is go
    assert report["blockers"] == [names[n] for n in expected]
    # Measured values are reported honestly for both roles, never manufactured.
    assert report["checks"]["workspace_writable"] is workspace_writable
    assert report["checks"]["data_writable"] is data_writable
    assert report["resource_requirements"] == {
        "workspace_writable": role == "full", "data_writable": True}
    assert report["role"] == role and report["role_valid"] is True


def test_t2_missing_workspace_is_reported_not_required_for_sweep(env, monkeypatch):
    rt = make_nominal(monkeypatch)
    # Real os.access for the workspace: measure a genuinely missing directory.
    monkeypatch.setattr(os, "access", lambda path, mode, *a, **k:
                        _REAL_ACCESS(path, mode) if path == rt.workspace else True)
    os.rmdir(rt.workspace)
    sweep = rt.preflight(role=SWEEP)
    assert sweep["checks"]["workspace_writable"] is False
    assert sweep["go"] is True
    assert rt.preflight()["blockers"] == [ws_blocker(rt)]


# ---------------------------------------------------- P1-T3 safety parity

def _halt(rt, env, monkeypatch):
    env.write_text("")
    return "kill switch halted"


def _ks_advisory(rt, env, monkeypatch):
    monkeypatch.setattr(rt.kill_switch, "enforcement_report",
                        lambda: {"os_enforced": False, "verdict": "ADVISORY test"})
    return "kill switch is advisory: ADVISORY test"


def _sg_advisory(rt, env, monkeypatch):
    monkeypatch.setattr(rt.scope_guard, "enforcement_report",
                        lambda: {"os_enforced": False, "verdict": "ADVISORY test"})
    return "scope guard is advisory: ADVISORY test"


def _audit_broken(rt, env, monkeypatch):
    monkeypatch.setattr(rt.audit, "verify_chain", lambda: {"intact": False, "reason": "broken"})
    return "audit chain: broken"


def _root(rt, env, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    return "running as root"


def _topology(rt, env, monkeypatch):
    rt.workspace = rt.app
    previous = os.access
    monkeypatch.setattr(os, "access", lambda path, mode, *a, **k:
                        False if path == rt.app else previous(path, mode, *a, **k))
    return "workspace not nested under app"


def _safety_binding(rt, env, monkeypatch):
    (env.parent / "RESTART_BLOCK").mkdir()
    return "safety binding or restart block unverified"


def _executable_binding(rt, env, monkeypatch):
    class Refusing:
        def verify(self):
            raise ExecutableRefusal("EXECUTABLE_TEST_REFUSAL")
    rt.codex_executable = Refusing()
    return "executable configuration: EXECUTABLE_TEST_REFUSAL"


def _state_path(rt, env, monkeypatch):
    rt.halt_file = "relative/HALT"
    return "state path not absolute: JARVIS_HALT_FILE"


def _data_unwritable(rt, env, monkeypatch):
    real = os.access
    monkeypatch.setattr(os, "access", lambda path, mode, *a, **k:
                        False if path == rt.data else real(path, mode, *a, **k))
    return "data not writable"


FAILURES = {
    "halt": _halt,
    "kill_switch_advisory": _ks_advisory,
    "scope_guard_advisory": _sg_advisory,
    "audit": _audit_broken,
    "root": _root,
    "topology": _topology,
    "safety_binding": _safety_binding,
    "executable_binding": _executable_binding,
    "state_path": _state_path,
    "data_unwritable": _data_unwritable,
}


@pytest.mark.parametrize("failure", sorted(FAILURES))
@pytest.mark.parametrize("role", ["full", SWEEP, "bogus"])
def test_t3_every_other_check_still_blocks_every_role(env, monkeypatch, failure, role):
    # Read-only workspace throughout: the sweep must still refuse on the
    # injected failure alone.
    rt = make_nominal(monkeypatch, workspace_writable=False)
    expected = FAILURES[failure](rt, env, monkeypatch)
    report = rt.preflight(role=role)
    assert report["go"] is False
    assert any(b.startswith(expected) for b in report["blockers"]), report["blockers"]
    if role == SWEEP:
        assert ws_blocker(rt) not in report["blockers"]
    else:
        assert any(b.startswith("workspace not writable") for b in report["blockers"])


def test_t3_sweep_blocker_wording_matches_full(env, monkeypatch):
    """Each injected failure produces the same blockers for both recognized
    roles, apart from the single workspace-writable blocker."""
    # Each role gets its own freshly built runtime with the same injection.
    # A real HALT file is covered by the parametrized test above; here it is
    # replaced by a fixed status double, because a real halt is also recorded
    # durably and its detail text then differs between successive runtimes in
    # one data directory (independent of role).
    def halt_double(rt, env, m):
        from types import SimpleNamespace
        m.setattr(rt.kill_switch, "status",
                  lambda: SimpleNamespace(halted=True, detail="test halt"))
        return "kill switch halted: test halt"

    for name, inject in {**FAILURES, "halt": halt_double}.items():
        reports = {}
        for role in ("full", SWEEP):
            with monkeypatch.context() as m:
                rt = make_nominal(m, workspace_writable=False)
                inject(rt, env, m)
                reports[role] = rt.preflight(role=role)["blockers"]
            if env.exists():
                env.unlink()
            restart = env.parent / "RESTART_BLOCK"
            if restart.exists():
                restart.rmdir()
        assert reports[SWEEP] == [b for b in reports["full"]
                                  if not b.startswith("workspace not writable")], name
        assert len(reports[SWEEP]) >= 1, name
        if name == "halt":
            # Faked-HALT case (CONTRACT-B6-R1 r2 WP-P1 deviation iii): exact text.
            # A REAL halt file through the kernel is exercised by
            # test_t3_every_other_check_still_blocks_every_role[*-halt] above,
            # tests/test_reconciliation_scheduler.py::
            # test_p1_sweep_role_still_refuses_before_any_store_or_heartbeat[halt]
            # and tests/test_bootstrap.py::test_present_halt_file_reports_halted.
            assert reports[SWEEP] == ["kill switch halted: test halt"]
            assert reports["full"] == ["kill switch halted: test halt",
                                       f"workspace not writable: {rt.workspace}"]


# ---------------------------------------------------- P1-T4 unknown roles

class _StrSub(str):
    pass


UNKNOWN_ROLES = ["reconcile_sweep", "", None, True, False, 0, [], {}, (), object(),
                 "Reconciliation_Sweep", "RECONCILIATION_SWEEP", "Full", " full",
                 "reconciliation_sweep ", _StrSub("reconciliation_sweep"), _StrSub("full"),
                 b"reconciliation_sweep", [SWEEP], {"role": SWEEP}]


@pytest.mark.parametrize("role", UNKNOWN_ROLES, ids=lambda r: f"{type(r).__name__}:{r!r}")
def test_t4_unknown_role_is_refused_with_full_requirements(env, monkeypatch, role):
    rt = make_nominal(monkeypatch, workspace_writable=False)
    report = rt.preflight(role=role)
    assert report["go"] is False
    assert report["blockers"] == [ws_blocker(rt), UNKNOWN_PREFLIGHT_ROLE_BLOCKER]
    assert report["role"] is None and report["role_valid"] is False
    assert report["resource_requirements"] == {"workspace_writable": True,
                                               "data_writable": True}


@pytest.mark.parametrize("role", [None, "", _StrSub(SWEEP), "bogus"])
def test_t4_unknown_role_never_goes_even_when_everything_is_nominal(env, monkeypatch, role):
    report = make_nominal(monkeypatch).preflight(role=role)
    assert report["go"] is False
    assert report["blockers"] == ["unknown preflight role"]


# ---------------------------------------------------- P1-T5 autonomy regression

@pytest.mark.parametrize("role", ["full", SWEEP])
@pytest.mark.parametrize("level", list(AutonomyLevel))
def test_t5_autonomy_is_reported_not_a_blocker(env, monkeypatch, role, level):
    report = make_nominal(monkeypatch, level=level).preflight(role=role)
    assert report["checks"]["autonomy_is_observe"] is (level is AutonomyLevel.OBSERVE)
    assert report["autonomy"] == level.name
    assert report["go"] is True and report["blockers"] == []


# ------------------------------------ the role is not selectable from outside

@pytest.mark.parametrize("name", ["JARVIS_PREFLIGHT_ROLE", "PREFLIGHT_ROLE", "JARVIS_ROLE",
                                  "ROLE", "JARVIS_SWEEP", "JARVIS_RECONCILIATION_SWEEP"])
def test_environment_cannot_select_the_sweep_role(env, monkeypatch, name):
    monkeypatch.setenv(name, SWEEP)
    rt = make_nominal(monkeypatch, workspace_writable=False)
    report = rt.preflight()
    assert report["role"] == "full"
    assert report["go"] is False and report["blockers"] == [ws_blocker(rt)]


def test_role_is_not_stored_on_the_runtime(env, monkeypatch):
    rt = make_nominal(monkeypatch, workspace_writable=False)
    before = set(vars(rt))
    assert rt.preflight(role=SWEEP)["go"] is True
    assert set(vars(rt)) == before
    assert rt.preflight()["blockers"] == [ws_blocker(rt)]


def test_bootstrap_does_not_read_a_role_from_environment():
    """Static: core/bootstrap.py never reads an environment variable whose
    name mentions a role."""
    tree = ast.parse((ENGINE_ROOT / "core" / "bootstrap.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.startswith("JARVIS_"):
                assert "ROLE" not in node.value.upper()


# ---------------------------------------------------- P1-T11 census

def _production_python_files():
    for path in ENGINE_ROOT.rglob("*.py"):
        rel = path.relative_to(ENGINE_ROOT)
        if "tests" in rel.parts or rel.parts[0].startswith("."):
            continue
        yield rel, path


def test_t11_only_the_sweep_passes_a_preflight_role():
    found = []
    for rel, path in _production_python_files():
        # A production file that cannot be parsed must fail the census, not be skipped
        # (REVIEW-P1 finding 2).
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "preflight" and (node.args or node.keywords)):
                found.append((rel.as_posix(), node))
    assert [f for f, _ in found] == ["core/reconciliation_sweep.py"], found
    node = found[0][1]
    assert node.args == []
    assert len(node.keywords) == 1 and node.keywords[0].arg == "role"
    value = node.keywords[0].value
    assert isinstance(value, ast.Constant) and value.value == PREFLIGHT_ROLE_RECONCILIATION_SWEEP


def _protocol_sweep_role_declaration(tree):
    """The value node of the exact module-level `SWEEP_ROLE = "reconciliation_sweep"`
    assignment (Council COUNCIL-b6r1-trip-sweeprole-r1 Q2), or None."""
    matches = [stmt.value for stmt in tree.body
               if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
               and isinstance(stmt.targets[0], ast.Name) and stmt.targets[0].id == "SWEEP_ROLE"
               and isinstance(stmt.value, ast.Constant)
               and stmt.value.value == PREFLIGHT_ROLE_RECONCILIATION_SWEEP]
    return matches[0] if len(matches) == 1 else None


def _names_with_functions(tree):
    """(name, enclosing function qualname or None, node) for every Name/Attribute/alias."""
    out = []

    def visit(node, scope):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = f"{scope}.{node.name}" if scope else node.name
        name = (node.id if isinstance(node, ast.Name)
                else node.attr if isinstance(node, ast.Attribute)
                else node.name if isinstance(node, ast.alias) else None)
        if isinstance(name, str):
            out.append((name, scope, node))
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, None)
    return out


def test_t11_sweep_role_literal_and_constant_appear_only_where_expected():
    """REVIEW-P1 finding 1: indirect routes (functools.partial, getattr, an imported constant)
    would escape the call census above. The literal role string may appear only in
    core/bootstrap.py (definition) and core/reconciliation_sweep.py (the one call), plus ONE
    additional occurrence admitted by Council COUNCIL-b6r1-trip-sweeprole-r1 Q2: the exact
    module-level declaration `SWEEP_ROLE = "reconciliation_sweep"` in core/state_protocol.py.
    The role constant names may be used only in core/bootstrap.py. Parse errors fail."""
    literal_files, constant_files = set(), set()
    exempt_seen = 0
    for rel, path in _production_python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        exempt = (_protocol_sweep_role_declaration(tree)
                  if rel.as_posix() == "core/state_protocol.py" else None)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value == PREFLIGHT_ROLE_RECONCILIATION_SWEEP:
                if exempt is not None and node is exempt:
                    exempt_seen += 1
                    continue
                literal_files.add(rel.as_posix())
            name = (node.id if isinstance(node, ast.Name)
                    else node.attr if isinstance(node, ast.Attribute)
                    else node.name if isinstance(node, ast.alias) else None)
            if isinstance(name, str) and name.startswith("PREFLIGHT_ROLE"):
                constant_files.add(rel.as_posix())
    assert literal_files <= {"core/bootstrap.py", "core/reconciliation_sweep.py"}, literal_files
    assert "core/reconciliation_sweep.py" in literal_files
    assert constant_files <= {"core/bootstrap.py"}, constant_files
    assert exempt_seen == 1


def test_t11_protocol_sweep_role_used_only_as_wire_value():
    """Council Q2: in production SWEEP_ROLE may appear only in its protocol declaration,
    its SWEEP_PASS schema validator (state_protocol._role) and as the fixed wire value in
    StateClient.sweep_pass; never for preflight role selection."""
    allowed = {("core/state_protocol.py", None), ("core/state_protocol.py", "_role"),
               ("core/state_client.py", "StateClient.sweep_pass")}
    uses = set()
    for rel, path in _production_python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for name, scope, node in _names_with_functions(tree):
            if name == "SWEEP_ROLE":
                uses.add((rel.as_posix(), scope))
    assert uses <= allowed, uses - allowed
    assert ("core/state_protocol.py", None) in uses
    import inspect
    from core.state_client import StateClient
    assert list(inspect.signature(StateClient.sweep_pass).parameters) == ["self", "report_sha256"]


def test_t11_sweep_pass_sole_production_caller_is_run_one_sweep():
    callers = set()
    for rel, path in _production_python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for name, scope, node in _names_with_functions(tree):
            if name == "sweep_pass" and isinstance(node, ast.Attribute):
                callers.add((rel.as_posix(), scope))
    assert callers == {("core/reconciliation_sweep.py", "run_one_sweep")}, callers


def test_t11_run_one_sweep_takes_no_role_parameter():
    import inspect

    from core.reconciliation_sweep import run_one_sweep
    assert list(inspect.signature(run_one_sweep).parameters) == ["rt"]
