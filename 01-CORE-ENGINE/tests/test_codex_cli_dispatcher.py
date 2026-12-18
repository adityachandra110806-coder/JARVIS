"""Tests for core/codex_cli_dispatcher.py.

No real `codex` process is ever invoked here — see the module's own
docstring for why (cost, and the very containment gap it exists to disclose
rather than paper over). Two kinds of test double are used instead:

  * `subprocess.run` mocked outright, for pure argv-construction assertions.
  * `fake_codex` (below): a real, separate Python process, invoked exactly
    the way `CodexCliDispatcher` invokes the real thing (shell=False, argv
    list, timeout, cwd), so the tests exercising success/failure/timeout
    behavior go through a genuine subprocess boundary — proving the
    dispatcher's own subprocess handling, not merely its Python call graph —
    without ever running the real `codex` binary or spending a real call.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from unittest.mock import patch

import pytest

from cp13_test_support import TestExecutableBinding

from core.audit_log import ActionStatus
from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.codex_cli_dispatcher import (
    CodexCliDispatchError,
    CodexCliDispatcher,
    _build_prompt,
    _is_ancestor,
)
from core.idempotency import IdempotencyLedger
from core.mission_runner import MissionRunner, StepStatus, ledger_path

# --------------------------------------------------------------------------
# fake_codex: a real subprocess, behaving like `codex exec` only as far as
# argv/exit-code/timeout goes. Reads its own argv, looks at the trailing
# prompt for a control marker, and acts accordingly. Never touches the
# network, never touches any file outside what the test itself points it at.
# --------------------------------------------------------------------------

_FAKE_CODEX_SRC = textwrap.dedent(
    """
    import json, os, sys, time

    argv = sys.argv[1:]

    # Out-of-band dump channel (env var, not a CLI flag) so this never
    # perturbs the real argv shape the dispatcher constructs.
    dump_path = os.environ.get("FAKE_CODEX_DUMP")
    if dump_path:
        with open(dump_path, "w", encoding="utf-8") as f:
            json.dump(argv, f)

    prompt = argv[-1] if argv else ""
    if "TRIGGER_TIMEOUT" in prompt:
        time.sleep(30)
    if "TRIGGER_FAIL" in prompt:
        sys.stderr.write("synthetic failure\\n")
        sys.exit(7)
    sys.stdout.write("ok: " + prompt[:40] + "\\n")
    sys.exit(0)
    """
)


@pytest.fixture
def fake_codex(tmp_path):
    script = tmp_path / "fake_codex.py"
    script.write_text(_FAKE_CODEX_SRC, encoding="utf-8")
    # A real, separate interpreter invocation — [sys.executable, script.py] —
    # standing in for the `codex` binary in the dispatcher's `codex_bin` slot.
    return [sys.executable, str(script)]


@pytest.fixture
def workdir(tmp_path):
    d = tmp_path / "workspace"
    d.mkdir()
    return str(d)


@pytest.fixture
def app_root(tmp_path):
    d = tmp_path / "app"
    (d / "core").mkdir(parents=True)
    (d / "core" / "safety.py").write_text("# governance stand-in\n")
    return str(d)


@pytest.fixture
def fake_codex_bin(tmp_path, fake_codex):
    """`codex_bin` must be a single executable path (the dispatcher's argv is
    `[codex_bin, "exec", ...]`), but `fake_codex` is a `[python, script.py]`
    pair. This wraps that pair in a single-file shim (.cmd on Windows, a
    shebang script on POSIX) so it can sit in `codex_bin` exactly like a
    real `codex` binary would."""
    interpreter, script = fake_codex
    if os.name == "nt":
        shim = tmp_path / "fake_codex.cmd"
        shim.write_text(
            f'@echo off\r\n"{interpreter}" "{script}" %*\r\n', encoding="utf-8"
        )
    else:
        shim = tmp_path / "fake_codex.sh"
        shim.write_text(
            f'#!/bin/sh\nexec "{interpreter}" "{script}" "$@"\n', encoding="utf-8"
        )
        os.chmod(shim, 0o755)
    return str(shim)


# ------------------------------------------------------------------ __post_init__

def test_rejects_danger_full_access_sandbox_mode(workdir, app_root):
    with pytest.raises(ValueError, match="sandbox_mode"):
        CodexCliDispatcher(
            executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, sandbox_mode="danger-full-access",
            timeout_seconds=5.0,
        )


def test_rejects_arbitrary_sandbox_mode_string(workdir, app_root):
    with pytest.raises(ValueError, match="sandbox_mode"):
        CodexCliDispatcher(
            workdir=workdir, app_root=app_root,
            sandbox_mode="--dangerously-bypass-approvals-and-sandbox",
            timeout_seconds=5.0,
        )


@pytest.mark.parametrize("bad_timeout", [0, -1, -0.5])
def test_rejects_non_positive_timeout(workdir, app_root, bad_timeout):
    with pytest.raises(ValueError, match="timeout_seconds"):
        CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=bad_timeout)


def test_rejects_workdir_equal_to_app_root(app_root):
    with pytest.raises(ValueError, match="app_root"):
        CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=app_root, app_root=app_root, timeout_seconds=5.0)


def test_rejects_workdir_that_contains_app_root(tmp_path, app_root):
    parent = str(tmp_path)  # tmp_path is an ancestor of app_root
    with pytest.raises(ValueError, match="app_root"):
        CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=parent, app_root=app_root, timeout_seconds=5.0)


def test_accepts_workdir_that_is_a_sibling_of_app_root(tmp_path, workdir, app_root):
    # workdir ("<tmp>/workspace") is neither app_root nor its ancestor.
    d = CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=5.0)
    assert d.workdir == workdir


def test_rejects_nonexistent_workdir(tmp_path, app_root):
    missing = str(tmp_path / "does-not-exist")
    with pytest.raises(ValueError, match="does not exist"):
        CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=missing, app_root=app_root, timeout_seconds=5.0)


# ------------------------------------------------------------------ _is_ancestor

def test_is_ancestor_true_for_real_ancestor(tmp_path):
    child = tmp_path / "a" / "b"
    child.mkdir(parents=True)
    assert _is_ancestor(str(tmp_path), str(child)) is True


def test_is_ancestor_false_for_self():
    assert _is_ancestor("/x/y", "/x/y") is False


def test_is_ancestor_false_for_sibling(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    assert _is_ancestor(str(a), str(b)) is False


def test_is_ancestor_true_through_child_named_with_dotdot_prefix(tmp_path):
    # F-089: relpath yields "..secrets/app", a descendant -- a raw
    # startswith("..") check wrongly treated it as outside the ancestor.
    child = tmp_path / "..secrets" / "app"
    child.mkdir(parents=True)
    assert _is_ancestor(str(tmp_path), os.path.realpath(str(child))) is True


def test_is_ancestor_false_for_parent_and_uncle(tmp_path):
    a = tmp_path / "a"
    a.mkdir()
    assert _is_ancestor(str(a), str(tmp_path)) is False
    assert _is_ancestor(str(a / "x"), str(tmp_path / "b")) is False


def test_rejects_workdir_containing_app_root_under_dotdot_named_dir(tmp_path):
    # F-089: the constructor guard must not be defeated by a "..name" directory.
    app_root = tmp_path / "..secrets" / "app_root"
    app_root.mkdir(parents=True)
    with pytest.raises(ValueError, match="app_root"):
        CodexCliDispatcher(
            workdir=str(tmp_path), app_root=str(app_root), timeout_seconds=5.0
        )


# ------------------------------------------------------------------ _build_prompt

def test_build_prompt_uses_only_action_when_no_args():
    assert _build_prompt("do the thing", None) == "do the thing"


def test_build_prompt_embeds_args_as_json_not_flags():
    prompt = _build_prompt("do the thing", {"path": "x.txt", "n": 3})
    assert prompt.startswith("do the thing\n\n<args>")
    assert prompt.endswith("</args>")
    encoded = prompt[len("do the thing\n\n<args>"):-len("</args>")]
    assert json.loads(encoded) == {"path": "x.txt", "n": 3}


def test_build_prompt_never_reads_description():
    # description is not even a parameter to _build_prompt — this test pins
    # that at the call-site level, so a future edit that starts threading
    # description through would have to change this signature, not just add
    # a silent extra read.
    import inspect

    sig = inspect.signature(_build_prompt)
    assert list(sig.parameters) == ["action", "args"]


def test_build_prompt_raises_on_unserializable_args():
    class NotSerializable:
        pass

    with pytest.raises(CodexCliDispatchError, match="not JSON-serializable"):
        _build_prompt("do it", NotSerializable())


# ------------------------------------------------------------------ argv construction (mocked subprocess)

def _mock_completed(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


def test_argv_is_a_list_and_shell_is_false(workdir, app_root):
    d = CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=5.0)
    with patch("core.codex_cli_dispatcher.subprocess.run", return_value=_mock_completed()) as m:
        d({"action": "say hi"})
    args, kwargs = m.call_args
    argv = args[0]
    assert isinstance(argv, list)
    assert all(isinstance(a, str) for a in argv)
    assert kwargs["shell"] is False


def test_argv_uses_separator_before_prompt(workdir, app_root):
    d = CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=5.0)
    with patch("core.codex_cli_dispatcher.subprocess.run", return_value=_mock_completed()) as m:
        d({"action": "--dangerously-bypass-approvals-and-sandbox"})
    argv = m.call_args[0][0]
    assert argv[-2] == "--"
    assert argv[-1] == "--dangerously-bypass-approvals-and-sandbox"


def test_step_cannot_control_sandbox_mode_or_model(workdir, app_root):
    d = CodexCliDispatcher(
        executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, sandbox_mode="read-only",
        model="fixed-model", timeout_seconds=5.0,
    )
    with patch("core.codex_cli_dispatcher.subprocess.run", return_value=_mock_completed()) as m:
        d({
            "action": "say hi",
            "sandbox": "danger-full-access",
            "model": "attacker-chosen-model",
            "-s": "danger-full-access",
        })
    argv = m.call_args[0][0]
    assert argv[argv.index("-s") + 1] == "read-only"
    assert argv[argv.index("-m") + 1] == "fixed-model"
    assert "danger-full-access" not in argv
    assert "attacker-chosen-model" not in argv


def test_timeout_passed_through_to_subprocess_run(workdir, app_root):
    d = CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=42.0)
    with patch("core.codex_cli_dispatcher.subprocess.run", return_value=_mock_completed()) as m:
        d({"action": "say hi"})
    assert m.call_args[1]["timeout"] == 42.0


def test_write_paths_never_reaches_argv_at_all(tmp_path, workdir, app_root):
    """Regression pin for the removed auto-`--add-dir` feature (adversarial
    review, 2026-08-20): `write_paths` — including a directory-shaped entry
    that ScopeGuard's file-exact-match protection would never catch, and a
    flag-shaped entry that would have been unguarded by `--` — must have
    zero effect on argv. `write_paths` is simply not read by this dispatcher.
    """
    d = CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=5.0)
    with patch("core.codex_cli_dispatcher.subprocess.run", return_value=_mock_completed()) as m:
        d({
            "action": "write it",
            "write_paths": [
                os.path.join(app_root, "core"),  # directory-shaped escalation attempt
                "--dangerously-bypass-approvals-and-sandbox",  # flag-shaped injection attempt
                str(tmp_path / "elsewhere" / "f.txt"),
            ],
        })
    argv = m.call_args[0][0]
    assert "--add-dir" not in argv
    assert "--dangerously-bypass-approvals-and-sandbox" not in argv
    assert os.path.join(app_root, "core") not in argv


def test_missing_action_refuses_without_calling_subprocess(workdir, app_root):
    d = CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=5.0)
    with patch("core.codex_cli_dispatcher.subprocess.run") as m:
        with pytest.raises(CodexCliDispatchError, match="action"):
            d({})
    m.assert_not_called()


def test_nonzero_exit_raises_with_truncated_stderr(workdir, app_root):
    d = CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=5.0)
    huge_stderr = "E" * 100_000
    with patch(
        "core.codex_cli_dispatcher.subprocess.run",
        return_value=_mock_completed(returncode=3, stderr=huge_stderr),
    ):
        with pytest.raises(CodexCliDispatchError) as exc_info:
            d({"action": "do it"})
    msg = str(exc_info.value)
    assert "3" in msg
    assert len(msg) < len(huge_stderr)  # excerpted, not the full 100KB


def test_success_returns_structured_result(workdir, app_root):
    d = CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=5.0)
    with patch(
        "core.codex_cli_dispatcher.subprocess.run",
        return_value=_mock_completed(returncode=0, stdout="hello", stderr=""),
    ):
        result = d({"action": "do it"})
    assert result == {
        "returncode": 0, "stdout": "hello", "stderr": "", "truncated": False,
    }


def test_success_stdout_is_bounded_not_unbounded(workdir, app_root):
    """Adversarial-review finding (2026-08-20): the original version capped
    only the failure-path error message, leaving a large success-path
    stdout/stderr flow unbounded into `AuditLog.record_outcome` — a
    permanent, hash-chained, append-only row. Both outcomes must be capped.
    """
    d = CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=5.0)
    huge_stdout = "O" * 100_000
    with patch(
        "core.codex_cli_dispatcher.subprocess.run",
        return_value=_mock_completed(returncode=0, stdout=huge_stdout, stderr=""),
    ):
        result = d({"action": "do it"})
    assert len(result["stdout"]) < len(huge_stdout)
    assert result["truncated"] is True


def test_never_retries_single_call_only(workdir, app_root):
    d = CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=5.0)
    with patch(
        "core.codex_cli_dispatcher.subprocess.run",
        return_value=_mock_completed(returncode=1, stderr="boom"),
    ) as m:
        with pytest.raises(CodexCliDispatchError):
            d({"action": "do it"})
    assert m.call_count == 1


def test_no_background_or_detached_execution_flags(workdir, app_root):
    d = CodexCliDispatcher(executable=TestExecutableBinding("codex"), workdir=workdir, app_root=app_root, timeout_seconds=5.0)
    with patch("core.codex_cli_dispatcher.subprocess.run", return_value=_mock_completed()) as m:
        d({"action": "say hi"})
    argv = m.call_args[0][0]
    for forbidden in ("--ephemeral", "-b", "--background", "--detach"):
        assert forbidden not in argv


# ------------------------------------------------------------------ real subprocess boundary (fake_codex)

def test_real_subprocess_success_roundtrip(tmp_path, workdir, app_root, fake_codex_bin):
    d = CodexCliDispatcher(executable=TestExecutableBinding(fake_codex_bin), workdir=workdir, app_root=app_root, timeout_seconds=10.0)
    result = d({"action": "hello world"})
    assert result["returncode"] == 0
    assert "ok: hello world" in result["stdout"]


def test_real_subprocess_nonzero_exit_becomes_dispatch_error(workdir, app_root, fake_codex_bin):
    d = CodexCliDispatcher(executable=TestExecutableBinding(fake_codex_bin), workdir=workdir, app_root=app_root, timeout_seconds=10.0)
    with pytest.raises(CodexCliDispatchError, match="7"):
        d({"action": "TRIGGER_FAIL please"})


def test_real_subprocess_timeout_raises_timeout_expired_not_generic_error(workdir, app_root, fake_codex_bin):
    d = CodexCliDispatcher(executable=TestExecutableBinding(fake_codex_bin), workdir=workdir, app_root=app_root, timeout_seconds=1.0)
    with pytest.raises(subprocess.TimeoutExpired):
        d({"action": "TRIGGER_TIMEOUT please"})


def test_real_subprocess_receives_the_dispatchers_actual_argv(
    tmp_path, workdir, app_root, fake_codex_bin, monkeypatch
):
    """Proves what the real child process sees, not just what Python passed
    to `subprocess.run` — the two could in principle differ (quoting,
    encoding); this closes that gap by having the child report on itself."""
    dump_path = str(tmp_path / "argv_dump.json")
    monkeypatch.setenv("FAKE_CODEX_DUMP", dump_path)
    d = CodexCliDispatcher(
        executable=TestExecutableBinding(fake_codex_bin), workdir=workdir, app_root=app_root,
        sandbox_mode="read-only", timeout_seconds=10.0,
    )
    d({"action": "--looks-like-a-flag", "write_paths": []})

    with open(dump_path, encoding="utf-8") as f:
        dumped = json.load(f)
    assert dumped[0] == "exec"
    assert "-s" in dumped and dumped[dumped.index("-s") + 1] == "read-only"
    assert dumped[-2] == "--"
    assert dumped[-1] == "--looks-like-a-flag"


# ------------------------------------------------------------------ end-to-end through MissionRunner

@pytest.fixture
def route_env(tmp_path, monkeypatch):
    from tests._cp0708_service_worker import enroll_runtime

    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# governance stand-in\n")
    workspace = app / "workspace"
    workspace.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"

    enroll_runtime(data / "jarvis_safety.db", halt_file, monkeypatch)

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(workspace))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    from types import SimpleNamespace
    return SimpleNamespace(app=str(app), workspace=str(workspace))


def test_real_route_mission_runner_dispatcher_chain(route_env, fake_codex_bin):
    """The one real end-to-end test: `/route`-shaped construction ->
    MissionRunner.run() -> CodexCliDispatcher.__call__ -> a real (fake_codex)
    subprocess -> result flows back into a real StepOutcome, real ledger row,
    real audit OUTCOME row. Only the `codex` binary itself is a test double;
    every gate, the ledger, and the audit log are the genuine repository
    code, exercised for real.
    """
    rt = Runtime()
    dispatcher = CodexCliDispatcher(
        executable=TestExecutableBinding(fake_codex_bin), workdir=route_env.workspace, app_root=route_env.app,
        timeout_seconds=10.0,
    )
    approver = lambda step, reasons: (True, "approved for test", "test-approver")
    health_check = lambda service: True
    ledger = IdempotencyLedger(ledger_path(rt))
    try:
        runner = MissionRunner(
            rt, mission_id="test-mission", dispatcher=dispatcher, approver=approver,
            health_check=health_check, ledger=ledger,
        )
        rt.autonomy.set_level(
            AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True,
        )
        outcome = runner.run_step({
            "step_id": "s1", "action": "hello from mission runner",
            "risk_tier": 0, "side_effect_free": True,
        })
        assert outcome.status == StepStatus.DISPATCHED
        assert "ok: hello from mission runner" in outcome.result["stdout"]

        reconstruction = rt.audit.reconstruct(outcome.correlation_id)
        assert reconstruction.status == ActionStatus.SUCCEEDED
    finally:
        ledger.close()
