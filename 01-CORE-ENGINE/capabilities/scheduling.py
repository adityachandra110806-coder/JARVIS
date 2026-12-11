"""DEPRECATED (owner decision 8, Aditya 2026-12-10): use jarvis_platform.tools.batch2.scheduling instead.

This old capabilities/ module is kept only for reference and its existing tests;
production code (jarvis_platform) must not import it. Importing it emits a
DeprecationWarning. Deletion is a separate, later owner decision.

Scheduling — Capability #9 MMI, via a real OS scheduling primitive
(Windows Task Scheduler, `schtasks.exe`) rather than an in-process sleep
loop, so the trigger is genuinely external to this Python process.

MMI: create a real scheduled task, persist it in the OS scheduler, let it
actually fire, and record the result — not merely expose an API that could
schedule something.

Real-environment finding (2026-08-21, `capabilities/scheduling_demo.py` run
three times, root-caused, not assumed): task creation, `/query` persistence,
and `/delete` cleanup all genuinely execute against the real Windows Task
Scheduler (`schtasks.exe`) — verified with `/query /v /fo list` showing the
task's actual stored config. The first diagnostic pass also found a real
quoting bug: `schtasks /tr` re-quotes its argument when storing the task,
corrupting nested quotes inside an inline `python -c "..."` payload (the
inner `'`s were rewritten to `"`s, breaking argv parsing). The demo
(`capabilities/scheduling_demo.py`) works around it by writing its trigger
action to a real script file, so the demo's `/tr` never contains nested
quotes. This module does NOT apply that workaround: `create_one_shot_task()`
passes the caller's `command` to `/tr` unchanged, so a command containing
nested quotes is not protected from the re-quoting (F-130, documentation
corrected; any behavior change needs a separate reviewed proposal). Even
with the demo's workaround, the task did not fire: a third
diagnostic run waited past the scheduled time and queried again, finding
`Last Run Time: 30-11-1999 00:00:00` (Windows's "never ran" sentinel),
`Last Result: 267011`, and `Next Run Time: N/A` — the task's own
`Logon Mode: Interactive only` / `Run As User: DELL` configuration appears
to need a real interactive Windows logon session that this automation
environment does not provide the Task Scheduler service. BLOCKED-ENVIRONMENT
for "the trigger actually fires"; not re-attempted with `/ru`/`/rp`
(run-whether-logged-on-or-not) per this campaign's directive against
repeatedly probing the same environment boundary — a password-bearing
run-as-user is also a materially different security posture that should not
be adopted silently for a demo.

Structural, real, deliberately UNFIXED limitation (independent Council
architectural review, COUNCIL_REVIEW_2026-08-22.md): a scheduled task's
actual firing happens entirely inside the OS Task Scheduler service, at a
time when no JARVIS process needs to be running at all. This is genuinely
outside every H0 gate by construction, not a bug in this wrapper: the kill
switch cannot revoke an already-scheduled task once created (nothing here
subscribes to or intercepts scheduler firing events), and no audit row is
ever written for the fire event itself — only for the real, gated
create/query/delete calls this module actually makes. Closing this gap
would mean building a genuinely new architectural component (a monitor
process bridging OS scheduler events back into `AuditLog`/`KillSwitch`),
which is out of scope here and was not attempted. Anyone treating a
created task as "still under JARVIS's control until it fires" would be
wrong; it is not, from the moment `/create` succeeds.
"""

from __future__ import annotations

import warnings as _warnings

_warnings.warn(
    "capabilities.scheduling is DEPRECATED (owner decision 8, 2026-12-10); "
    "use jarvis_platform.tools.batch2.scheduling instead",
    DeprecationWarning, stacklevel=2)

import datetime
import subprocess

_MAX_TASK_NAME_CHARS = 260  # Windows MAX_PATH-adjacent; schtasks itself has no documented cap
_MAX_COMMAND_CHARS = 8000  # Windows CreateProcess command-line limit is ~32767; bounded well under it


class SchedulingError(RuntimeError):
    pass


def _require_str(value, field_name: str) -> str:
    """Landed from a real, directly-reproduced gap found while extending
    this campaign's mutation-testing coverage: a non-str task_name/command
    (e.g. None) let a raw TypeError leak from subprocess.run's own argv
    validation ("expected str, bytes or os.PathLike object, not
    NoneType") instead of the documented SchedulingError contract every
    other malformed-input path in this module uses."""
    if not isinstance(value, str):
        raise SchedulingError(
            f"{field_name} must be a str, got {type(value).__name__}"
        )
    return value


def _require_bounded_nonempty_str(value, field_name: str, max_chars: int) -> str:
    """F-C9-1 (RESOLVED, 2026-08-23, TRUTH-FIRST CERTIFICATION CAMPAIGN):
    `command` (and `task_name`) had zero content validation — any length,
    including empty, reached the real OS scheduler unbounded. Combined with
    dimension 10's structural finding (a fired task runs entirely outside
    every H0 gate), an unbounded `command` was this contract's most severe
    single gap. This does not, and cannot, validate that `command` is SAFE
    to run later — that is unknowable from content alone and is not this
    check's job — only that it is bounded and non-empty, the same
    resource/boundary discipline every other action in this campaign
    applies (research.py's URL length cap, local_dispatcher.py's
    max_file_bytes, run_python's timeout)."""
    value = _require_str(value, field_name)
    if not value:
        raise SchedulingError(f"{field_name} must not be empty")
    if len(value) > max_chars:
        raise SchedulingError(
            f"{field_name} exceeds {max_chars} characters ({len(value)} given)"
        )
    return value


def create_one_shot_task(task_name: str, command: str, start_time_hhmm: str) -> None:
    """`start_time_hhmm` — 24h "HH:MM", must be in the future today.

    Real, reproduced finding (FABLE_ADVERSARIAL_REPORT_2026-08-21.md,
    F-05): `schtasks /create` does NOT itself reject a past time — it
    silently creates the task anyway, which is exactly the kind of silent
    wrong-success this campaign's own directive forbids. Validated here,
    before the real OS call, so a caller gets a real, immediate
    `SchedulingError` instead of a task that was quietly created wrong.
    """
    _require_bounded_nonempty_str(task_name, "task_name", _MAX_TASK_NAME_CHARS)
    _require_bounded_nonempty_str(command, "command", _MAX_COMMAND_CHARS)
    try:
        hour, minute = start_time_hhmm.split(":")
        requested = datetime.time(int(hour), int(minute))
    except (ValueError, AttributeError) as exc:
        raise SchedulingError(
            f"start_time_hhmm must be 24h 'HH:MM', got {start_time_hhmm!r}: {exc}"
        ) from exc
    now = datetime.datetime.now()
    if datetime.datetime.combine(now.date(), requested) <= now:
        raise SchedulingError(
            f"start_time_hhmm {start_time_hhmm!r} is not in the future "
            f"(current time {now.strftime('%H:%M')}) — refusing to silently "
            f"create a task that schtasks would otherwise accept without "
            f"actually scheduling it as requested"
        )
    proc = subprocess.run(
        [
            "schtasks", "/create", "/tn", task_name, "/tr", command,
            "/sc", "once", "/st", start_time_hhmm, "/f",
        ],
        capture_output=True, text=True, shell=False, timeout=30,
    )
    if proc.returncode != 0:
        raise SchedulingError(
            f"schtasks /create failed (rc={proc.returncode}): {proc.stderr or proc.stdout}"
        )


def task_exists(task_name: str) -> bool:
    _require_str(task_name, "task_name")
    proc = subprocess.run(
        ["schtasks", "/query", "/tn", task_name],
        capture_output=True, text=True, shell=False, timeout=30,
    )
    if proc.returncode != 0:
        message = proc.stderr or proc.stdout
        if "cannot find the file specified" in message.lower():
            return False
        raise SchedulingError(
            f"schtasks /query failed (rc={proc.returncode}): {message}"
        )
    return True


def delete_task(task_name: str) -> None:
    """Deleting a task that never existed is intentionally a no-op (not an
    error) — matching the pre-existing documented contract this module
    already had. Any OTHER real failure (permission denied, scheduler
    service unavailable, etc.) previously vanished silently too, because
    the return code was never checked at all. Landed from an independent
    Council architectural review (COUNCIL_REVIEW_2026-08-22.md): distinguish
    the two so a genuine deletion failure is no longer indistinguishable
    from a successful delete of an already-gone task.
    """
    _require_str(task_name, "task_name")
    proc = subprocess.run(
        ["schtasks", "/delete", "/tn", task_name, "/f"],
        capture_output=True, text=True, shell=False, timeout=30,
    )
    if proc.returncode != 0:
        message = proc.stderr or proc.stdout
        if "cannot find the file specified" in message.lower():
            return  # task did not exist — intentional no-op, not an error
        raise SchedulingError(
            f"schtasks /delete failed (rc={proc.returncode}): {message}"
        )
