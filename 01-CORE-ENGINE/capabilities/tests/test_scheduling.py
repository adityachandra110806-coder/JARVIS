"""Real, opt-in integration tests for capabilities/scheduling.py against the actual
Windows Task Scheduler (`schtasks.exe`) — no mocking of the OS scheduler.

Scope: this module's own contract is create/query/delete against the real
scheduler. Whether a created task's trigger actually *fires* is a separate,
already-documented, real environment blocker (see scheduling.py's module
docstring and CAMPAIGN_REPORT_2026-08-21.md #9) that this file does not
re-attempt to verify — these tests establish and protect the
create/query/delete contract, which had zero test coverage before this file.

Every test that creates a real task cleans it up in a `finally` block so no
task is left behind in the real Windows Task Scheduler regardless of
assertion outcome.
"""

from __future__ import annotations

import datetime
import uuid

import pytest

from capabilities.scheduling import (
    SchedulingError,
    create_one_shot_task,
    delete_task,
    task_exists,
)
from capabilities.tests._io_guard import io_guard  # noqa: F401  (JV-SEC-1202 fixture)


def _future_hhmm(minutes_ahead: int = 120) -> str:
    # Real, reproduced test-flakiness bug (found incidentally while
    # re-running the full suite late at night during this campaign
    # session): adding minutes_ahead can cross midnight, producing an
    # HH:MM string that create_one_shot_task correctly (and fail-closed)
    # rejects as "not in the future" once reinterpreted against today's
    # date — this module only ever accepts an HH:MM time, never a date, so
    # a wrapped time is genuinely ambiguous/in-the-past from its
    # perspective. This made 4 tests fail for real, near midnight, with no
    # code defect involved — clamp to the last minute of today instead of
    # wrapping, so this helper always produces a genuinely future
    # same-day time regardless of what wall-clock time the suite runs at.
    now = datetime.datetime.now()
    when = now + datetime.timedelta(minutes=minutes_ahead)
    if when.date() != now.date():
        when = now.replace(hour=23, minute=59, second=0, microsecond=0)
    return when.strftime("%H:%M")


def _unique_task_name(label: str) -> str:
    return f"JarvisTest_{label}_{uuid.uuid4().hex[:8]}"


# ---------------------------------------------------------------------------
# Positive: real create -> real query -> real delete round trip
# ---------------------------------------------------------------------------

@pytest.mark.live
def test_create_then_task_exists_true():
    name = _unique_task_name("create_exists")
    assert task_exists(name) is False, "task name must not already exist before create"
    try:
        create_one_shot_task(name, "cmd.exe /c exit", _future_hhmm())
        assert task_exists(name) is True
    finally:
        delete_task(name)


@pytest.mark.live
def test_delete_removes_task_from_real_scheduler():
    name = _unique_task_name("delete_removes")
    create_one_shot_task(name, "cmd.exe /c exit", _future_hhmm())
    assert task_exists(name) is True
    delete_task(name)
    assert task_exists(name) is False


@pytest.mark.live
def test_create_accepts_task_name_with_spaces():
    name = f"Jarvis Test Spaced {uuid.uuid4().hex[:8]}"
    try:
        create_one_shot_task(name, "cmd.exe /c exit", _future_hhmm())
        assert task_exists(name) is True
    finally:
        delete_task(name)


# ---------------------------------------------------------------------------
# Negative / boundary: real scheduler rejects malformed input
# ---------------------------------------------------------------------------

@pytest.mark.live
def test_task_exists_false_for_task_that_was_never_created():
    name = _unique_task_name("never_created")
    assert task_exists(name) is False


@pytest.mark.live
def test_create_with_malformed_time_raises_schedulingerror():
    name = _unique_task_name("bad_time")
    with pytest.raises(SchedulingError):
        create_one_shot_task(name, "cmd.exe /c exit", "99:99")
    # Assert the real scheduler did not partially create the task.
    assert task_exists(name) is False


@pytest.mark.live
def test_create_with_empty_time_raises_schedulingerror():
    name = _unique_task_name("empty_time")
    with pytest.raises(SchedulingError):
        create_one_shot_task(name, "cmd.exe /c exit", "")
    assert task_exists(name) is False


@pytest.mark.live
def test_schedulingerror_message_includes_schtasks_diagnostic():
    # Use a task name schtasks itself rejects (contains a real forbidden
    # character) so this exercises the real subprocess-diagnostic wrapping
    # path specifically, distinct from the pre-validation tested above.
    with pytest.raises(SchedulingError) as excinfo:
        create_one_shot_task("Jarvis/Bad\\Name*?", "cmd.exe /c exit", _future_hhmm())
    assert str(excinfo.value).strip() != ""
    assert "schtasks" in str(excinfo.value)


# ---------------------------------------------------------------------------
# Landed from FABLE_ADVERSARIAL_REPORT_2026-08-21.md Finding F-05:
# `schtasks /create` itself silently accepts a start time already in the
# past rather than rejecting it — this module must refuse it before ever
# reaching the real OS call.
# ---------------------------------------------------------------------------

@pytest.mark.live
def test_create_with_past_time_raises_schedulingerror_before_calling_schtasks():
    # Landed from a real mutation-testing pass (C9-SCHEDULING-1.0 contract
    # review, F-C9-3): the original version of this test was not
    # exception-safe against its own regression scenario — if the past-time
    # check it exists to verify were ever actually broken, the real
    # schtasks call it's meant to prevent WOULD succeed, `pytest.raises`
    # would fail first, and the `task_exists(name) is False` cleanup-proof
    # assertion below it would never run — leaving a genuine orphaned task
    # on the real OS scheduler. Confirmed by direct reproduction: mutating
    # the past-time check and running the original version of this test
    # left exactly that orphan (`JarvisTest_past_time_...`), found via
    # `schtasks /query` and deleted manually. Fixed: guaranteed cleanup in
    # a finally block, regardless of which assertion fails.
    name = _unique_task_name("past_time")
    past = (datetime.datetime.now() - datetime.timedelta(minutes=5)).strftime("%H:%M")
    try:
        with pytest.raises(SchedulingError):
            create_one_shot_task(name, "cmd.exe /c exit", past)
        # Real proof the OS call never happened: no task was actually created.
        assert task_exists(name) is False
    finally:
        delete_task(name)


# ---------------------------------------------------------------------------
# Found while extending this campaign's mutation-testing coverage: a
# non-str task_name/command let a raw TypeError leak from subprocess.run's
# own argv validation instead of the documented SchedulingError contract.
# ---------------------------------------------------------------------------


def test_create_with_non_str_task_name_raises_schedulingerror(io_guard):
    with pytest.raises(SchedulingError):
        create_one_shot_task(None, "cmd.exe /c exit", _future_hhmm())


def test_create_with_non_str_command_raises_schedulingerror(io_guard):
    with pytest.raises(SchedulingError):
        create_one_shot_task(_unique_task_name("bad_command"), 123, _future_hhmm())


def test_create_with_empty_command_raises_schedulingerror(io_guard):
    with pytest.raises(SchedulingError):
        create_one_shot_task(_unique_task_name("empty_command"), "", _future_hhmm())


def test_create_with_empty_task_name_raises_schedulingerror(io_guard):
    with pytest.raises(SchedulingError):
        create_one_shot_task("", "cmd.exe /c exit", _future_hhmm())


def test_create_with_oversized_command_raises_schedulingerror(io_guard):
    with pytest.raises(SchedulingError, match="exceeds"):
        create_one_shot_task(
            _unique_task_name("oversized_command"), "x" * 8001, _future_hhmm()
        )


def test_create_with_oversized_task_name_raises_schedulingerror(io_guard):
    with pytest.raises(SchedulingError, match="exceeds"):
        create_one_shot_task(
            "x" * 261, "cmd.exe /c exit", _future_hhmm()
        )


def test_delete_with_non_str_task_name_raises_schedulingerror(io_guard):
    with pytest.raises(SchedulingError):
        delete_task(None)


def test_task_exists_with_non_str_task_name_raises_schedulingerror(io_guard):
    with pytest.raises(SchedulingError):
        task_exists(None)


@pytest.mark.live
def test_delete_of_nonexistent_task_does_not_raise():
    # Real, current, intentional contract: deleting a task that never
    # existed is a no-op, not an error. delete_task() distinguishes this
    # from a genuine failure by inspecting the real schtasks diagnostic
    # ("cannot find the file specified"), verified below.
    name = _unique_task_name("delete_nonexistent")
    assert task_exists(name) is False
    delete_task(name)  # must not raise
    assert task_exists(name) is False


@pytest.mark.parametrize("channel", ["stderr", "stdout"])
@pytest.mark.parametrize("diagnostic", ["Access is denied", "Scheduler service unavailable"])
def test_task_exists_genuine_failure_raises_schedulingerror(monkeypatch, channel, diagnostic):
    import subprocess as sp
    import capabilities.scheduling as sched_module

    def _fake_run(argv, **kwargs):
        assert argv == ["schtasks", "/query", "/tn", "irrelevant-name"]
        return sp.CompletedProcess(argv, 1, **{
            "stdout": diagnostic if channel == "stdout" else "",
            "stderr": diagnostic if channel == "stderr" else "",
        })

    monkeypatch.setattr(sched_module.subprocess, "run", _fake_run)
    with pytest.raises(SchedulingError, match=rf"schtasks /query failed \(rc=1\): {diagnostic}"):
        task_exists("irrelevant-name")


@pytest.mark.parametrize("channel", ["stderr", "stdout"])
def test_task_exists_missing_task_returns_false(monkeypatch, channel):
    import subprocess as sp
    import capabilities.scheduling as sched_module

    message = "ERROR: The system cannot find the file specified."
    monkeypatch.setattr(sched_module.subprocess, "run", lambda *a, **k:
                        sp.CompletedProcess(a[0], 1, **{
                            "stdout": message if channel == "stdout" else "",
                            "stderr": message if channel == "stderr" else "",
                        }))
    assert task_exists("missing-name") is False


def test_delete_task_genuine_failure_raises_schedulingerror(monkeypatch):
    # Landed from COUNCIL_REVIEW_2026-08-22.md: delete_task previously
    # never checked the subprocess return code at all, so ANY real failure
    # (permission denied, scheduler service unavailable, etc.) — not just
    # "task doesn't exist" — vanished silently. This proves a genuine,
    # different failure now surfaces as SchedulingError.
    import subprocess as sp
    import capabilities.scheduling as sched_module

    class _FakeCompletedProcess:
        returncode = 1
        stdout = ""
        stderr = "ERROR: Access is denied.\n"

    def _fake_run(*args, **kwargs):
        return _FakeCompletedProcess()

    monkeypatch.setattr(sched_module.subprocess, "run", _fake_run)
    with pytest.raises(SchedulingError, match="Access is denied"):
        delete_task("irrelevant-name")


# ---------------------------------------------------------------------------
# State / idempotency-adjacent: re-create with the same name uses /f (force)
# ---------------------------------------------------------------------------

@pytest.mark.live
def test_recreate_same_task_name_overwrites_via_force_flag():
    name = _unique_task_name("recreate")
    try:
        create_one_shot_task(name, "cmd.exe /c exit", _future_hhmm(60))
        assert task_exists(name) is True
        # Re-create under the same name with a different schedule; /f means
        # this must succeed rather than fail with "task already exists".
        create_one_shot_task(name, "cmd.exe /c exit", _future_hhmm(180))
        assert task_exists(name) is True
    finally:
        delete_task(name)
