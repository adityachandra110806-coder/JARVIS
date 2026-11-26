"""Tests for core/recovery_executor.py — the A4 bounded recovery-action
executor.

Uses a fake `systemctl`-shaped shim binary (mirroring
`tests/test_route_entrypoint.py`'s `fake_codex_bin` pattern) so these tests
run on any machine without a real systemd, and never touch a real service.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap

import pytest

from cp13_test_support import TestExecutableBinding

from core.recovery_executor import (
    ALLOWED_ACTIONS,
    RecoveryActionError,
    RecoveryExecutor,
    SystemctlHealthCheck,
)

_FAKE_SYSTEMCTL_SRC = textwrap.dedent(
    """
    import sys
    argv = sys.argv[1:]
    if not argv:
        sys.exit(1)
    verb = argv[0]
    service = argv[-1]
    if "HANG" in service:
        import time
        # Short, not long: on Windows, subprocess.run's post-timeout
        # cleanup only kills the direct .cmd-wrapper child, not this
        # grandchild python.exe (the same disclosed, accepted limitation
        # core/codex_cli_dispatcher.py's own docstring documents for the
        # identical reason) -- so subprocess.run's timeout call site still
        # blocks until THIS sleep actually finishes, even though the
        # timeout it's testing (0.2s) fires correctly. Kept short so the
        # test suite stays fast; the property under test (TimeoutExpired
        # raised / False returned) does not depend on this duration.
        time.sleep(3)
    if verb == "is-active":
        if "UNHEALTHY" in service:
            sys.stdout.write("inactive\\n")
            sys.exit(3)
        sys.stdout.write("active\\n")
        sys.exit(0)
    if "FAIL" in service:
        sys.stderr.write("synthetic systemctl failure\\n")
        sys.exit(1)
    sys.stdout.write(f"{verb} {service}: done\\n")
    sys.exit(0)
    """
)


@pytest.fixture
def fake_systemctl_bin(tmp_path):
    script = tmp_path / "fake_systemctl.py"
    script.write_text(_FAKE_SYSTEMCTL_SRC, encoding="utf-8")
    if os.name == "nt":
        shim = tmp_path / "fake_systemctl.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        shim = tmp_path / "fake_systemctl.sh"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        os.chmod(shim, 0o755)
    return str(shim)


# ------------------------------------------------------------------ vocabulary

def test_start_stop_restart_all_succeed(fake_systemctl_bin):
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    for action in ("start", "stop", "restart"):
        result = executor(action, "demo-service")
        assert result["action"] == action
        assert result["service"] == "demo-service"
        assert result["returncode"] == 0


def test_allowed_actions_is_exactly_the_closed_vocabulary():
    assert ALLOWED_ACTIONS == frozenset({"start", "stop", "restart"})


@pytest.mark.parametrize(
    "action",
    ["reload", "enable", "disable", "kill", "mask", "status", "", "START", "Start", "restart "],
)
def test_unknown_or_malformed_verbs_are_rejected(fake_systemctl_bin, action):
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    with pytest.raises(RecoveryActionError, match="unsupported action"):
        executor(action, "demo-service")


@pytest.mark.parametrize(
    "malicious_action",
    [
        "start; rm -rf /",
        "start && cat /etc/passwd",
        "$(whoami)",
        "start\ndelete-everything",
        "--danger-full-access",
        "-rf",
    ],
)
def test_arbitrary_command_strings_as_action_are_rejected(fake_systemctl_bin, malicious_action):
    """No action string outside the closed vocabulary is ever accepted,
    regardless of what it looks like it is trying to do."""
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    with pytest.raises(RecoveryActionError, match="unsupported action"):
        executor(malicious_action, "demo-service")


def test_non_string_action_is_rejected(fake_systemctl_bin):
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    with pytest.raises(RecoveryActionError, match="unsupported action"):
        executor(["start"], "demo-service")  # type: ignore[arg-type]


# ------------------------------------------------------------------ shell escape / service name

@pytest.mark.parametrize(
    "malicious_service",
    [
        "nginx; rm -rf /",
        "nginx && cat /etc/passwd",
        "$(whoami)",
        "nginx`id`",
        "../../etc/passwd",
        "nginx\nrm -rf /",
        "-rf",
        "--force",
        "nginx|cat /etc/shadow",
        "nginx>outfile",
        "",
        " ",
    ],
)
def test_shell_metacharacter_service_names_are_rejected_before_any_subprocess(
    fake_systemctl_bin, malicious_service, monkeypatch
):
    """These must be refused by `_validate_service` before `subprocess.run`
    is ever invoked -- proven here by asserting subprocess.run is never
    called, not merely that the call eventually fails."""
    calls = []
    real_run = subprocess.run

    def spy_run(*args, **kwargs):
        calls.append((args, kwargs))
        return real_run(*args, **kwargs)

    monkeypatch.setattr("core.recovery_executor.subprocess.run", spy_run)
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    with pytest.raises(RecoveryActionError, match="refusing service name"):
        executor("restart", malicious_service)
    assert calls == [], "subprocess.run must never be invoked for a rejected service name"


def test_shell_is_never_true(fake_systemctl_bin, monkeypatch):
    """Defense-in-depth on top of the character-class filter: even a
    service name that DOES pass validation must never reach a shell."""
    captured_kwargs = {}
    real_run = subprocess.run

    def spy_run(*args, **kwargs):
        captured_kwargs.update(kwargs)
        return real_run(*args, **kwargs)

    monkeypatch.setattr("core.recovery_executor.subprocess.run", spy_run)
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    executor("restart", "demo-service")
    assert captured_kwargs["shell"] is False


def test_argv_uses_double_dash_separator_before_service(fake_systemctl_bin, monkeypatch):
    captured_argv = []
    real_run = subprocess.run

    def spy_run(argv, *args, **kwargs):
        captured_argv.extend(argv)
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr("core.recovery_executor.subprocess.run", spy_run)
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    executor("restart", "demo-service")
    assert captured_argv == [fake_systemctl_bin, "restart", "--", "demo-service"]


def test_valid_service_names_with_allowed_characters_succeed(fake_systemctl_bin):
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    for service in ("nginx", "my-service", "my_service", "my.service", "app@1", "svc123"):
        result = executor("start", service)
        assert result["service"] == service


# ------------------------------------------------------------------ failure / timeout

def test_nonzero_exit_raises_recovery_action_error(fake_systemctl_bin):
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    with pytest.raises(RecoveryActionError, match="exited"):
        executor("restart", "FAIL-service")


def test_timeout_propagates_unwrapped(fake_systemctl_bin):
    """Matches CodexCliDispatcher's own documented reasoning: a distinct
    exception type is itself the timeout-vs-ordinary-failure signal."""
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=0.2)
    with pytest.raises(subprocess.TimeoutExpired):
        executor("restart", "HANG-service")


def test_missing_binary_raises_recovery_action_error(tmp_path):
    executor = RecoveryExecutor(timeout_seconds=5.0)
    with pytest.raises(RecoveryActionError, match="FD_EXEC_UNAVAILABLE"):
        executor("restart", "demo-service")


def test_timeout_seconds_must_be_positive():
    with pytest.raises(ValueError):
        RecoveryExecutor(timeout_seconds=0.0)
    with pytest.raises(ValueError):
        RecoveryExecutor(timeout_seconds=-1.0)


# ------------------------------------------------------------------ health check

def test_health_check_returns_true_for_active_service(fake_systemctl_bin):
    check = SystemctlHealthCheck(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    assert check("demo-service") is True


def test_health_check_returns_false_for_inactive_service(fake_systemctl_bin):
    check = SystemctlHealthCheck(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    assert check("UNHEALTHY-service") is False


def test_health_check_returns_false_never_raises_on_missing_binary(tmp_path):
    check = SystemctlHealthCheck(timeout_seconds=5.0)
    assert check("demo-service") is False


def test_health_check_returns_false_never_raises_on_timeout(fake_systemctl_bin):
    check = SystemctlHealthCheck(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=0.2)
    assert check("HANG-service") is False


def test_health_check_returns_false_for_malformed_service_name(fake_systemctl_bin):
    check = SystemctlHealthCheck(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    assert check("nginx; rm -rf /") is False


def test_health_check_result_is_a_real_bool_not_truthy_value(fake_systemctl_bin):
    check = SystemctlHealthCheck(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    result = check("demo-service")
    assert isinstance(result, bool)


def test_health_check_timeout_seconds_must_be_positive():
    with pytest.raises(ValueError):
        SystemctlHealthCheck(timeout_seconds=0.0)
