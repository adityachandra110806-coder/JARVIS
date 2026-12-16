"""JV-SEC-1202 (COUNCIL-fix1215-w6c item 5): the affected non-live tests carry an independent,
test-local network and process guard (capabilities/tests/_io_guard.py), and that guard holds
when the primary check is switched off. Nothing here reaches the network or starts a process:
every boundary is a stub that raises GuardTripped.
"""
import ast
import os

import pytest

from capabilities.tests import _io_guard
from capabilities.tests._io_guard import GuardTripped

HERE = os.path.dirname(os.path.abspath(__file__))

# Non-live tests whose only barrier against a real request or process was the control under test.
AFFECTED = {
    "test_research.py": [
        "test_link_local_target_refused_by_default",              # 169.254.169.254
    ],
    "test_local_dispatcher.py": [
        "test_web_fetch_rejects_non_str_url",                     # example.com fetches
        "test_web_fetch_rejects_invalid_timeout",
        "test_web_fetch_rejects_invalid_max_excerpt",
        "test_web_fetch_rejects_invalid_max_response_bytes",
        "test_web_fetch_rejects_url_exceeding_length_cap",
        "test_schedule_task_requires_task_name",                  # real scheduled tasks
        "test_schedule_task_requires_command",
        "test_schedule_task_requires_start_time_hhmm",
        "test_schedule_task_rejects_wildcard_task_name",
        "test_unschedule_task_requires_task_name",
        "test_check_task_exists_requires_task_name",
    ],
    "test_scheduling.py": [                                       # real scheduled tasks
        "test_create_with_non_str_task_name_raises_schedulingerror",
        "test_create_with_non_str_command_raises_schedulingerror",
        "test_create_with_empty_command_raises_schedulingerror",
        "test_create_with_empty_task_name_raises_schedulingerror",
        "test_create_with_oversized_command_raises_schedulingerror",
        "test_create_with_oversized_task_name_raises_schedulingerror",
        "test_delete_with_non_str_task_name_raises_schedulingerror",
        "test_task_exists_with_non_str_task_name_raises_schedulingerror",
    ],
}


def _functions(fname):
    with open(os.path.join(HERE, fname), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    return {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}


@pytest.mark.parametrize("fname,test", [(f, t) for f, ts in AFFECTED.items() for t in ts])
def test_affected_non_live_test_uses_the_io_guard(fname, test):
    fn = _functions(fname)[test]
    marks = [ast.unparse(d) for d in fn.decorator_list]
    assert not any("mark.live" in m for m in marks), "a live test is out of scope"
    assert "io_guard" in [a.arg for a in fn.args.args], f"{fname}::{test} has no io_guard"


def test_guard_blocks_a_connection_and_a_process_launch(monkeypatch):
    import socket
    import subprocess
    attempts = _io_guard.install(monkeypatch)
    with pytest.raises(GuardTripped):
        socket.create_connection(("192.0.2.1", 9), timeout=0.1)
    with pytest.raises(GuardTripped):
        socket.socket().connect(("192.0.2.1", 9))
    with pytest.raises(GuardTripped):
        subprocess.run(["schtasks", "/query"], capture_output=True)
    assert [a[0] for a in attempts] == ["socket.create_connection", "socket.socket.connect",
                                        "subprocess.Popen"]


def test_guard_holds_with_the_ssrf_check_switched_off(monkeypatch):
    from capabilities import research
    attempts = _io_guard.install(monkeypatch)
    monkeypatch.setattr(research, "_is_blocked_ip", lambda ip: False)    # SSRF policy off
    with pytest.raises(GuardTripped):
        research.fetch_and_extract("http://169.254.169.254/", timeout=1.0)
    assert attempts and all(a[0].startswith("socket") for a in attempts)


def test_guard_holds_with_the_scheduling_argument_check_switched_off(monkeypatch):
    from capabilities import scheduling
    attempts = _io_guard.install(monkeypatch)
    monkeypatch.setattr(scheduling, "_require_str", lambda value, field_name: value)
    with pytest.raises(GuardTripped):
        scheduling.task_exists("JarvisSec1202_guard_probe")
    assert [a[0] for a in attempts] == ["subprocess.Popen"]
