"""A3 (fable squad 2026-10-18) -- input validation at capability boundaries:
scheduling.py length/type/format gates (exact boundaries, OS never reached on
rejection), task_exists() error classification, documents._pdf_escape()
literal-string breakout, ProductMemory forget/all_for scoping, and one
LocalDispatcher error-contract gap kept as xfail(strict=True)
(was FINDING-CANDIDATE A3-FC-4; now registered as F-122).

PROPOSAL tests: new file only; no product code changed. No wall clock: the
scheduling module's datetime is replaced by a fixed clock, and
subprocess.run is replaced by a recorder, so no real task is ever created.
"""
import datetime as real_datetime
import os
import sys
import types

import pytest

from capabilities import scheduling
from capabilities.documents import _pdf_escape, generate_pdf
from capabilities.local_dispatcher import LocalDispatchError, LocalDispatcher
from capabilities.product_memory import ProductMemory
from capabilities.scheduling import SchedulingError


# ----------------------------------------------------------------- scheduling


class _Proc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


@pytest.fixture
def fixed_clock(monkeypatch):
    class FixedDateTime(real_datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 10, 18, 9, 30, 0)

    monkeypatch.setattr(scheduling, "datetime", types.SimpleNamespace(
        datetime=FixedDateTime, time=real_datetime.time))


@pytest.fixture
def os_calls(monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((argv, kwargs))
        return _Proc(0)

    monkeypatch.setattr(scheduling.subprocess, "run", fake_run)
    return calls


def test_create_accepts_exact_length_boundaries_and_passes_argv_unchanged(fixed_clock, os_calls):
    name = "n" * 260
    command = "c" * 8000
    scheduling.create_one_shot_task(name, command, "09:31")
    argv, kwargs = os_calls[0]
    assert argv == ["schtasks", "/create", "/tn", name, "/tr", command,
                    "/sc", "once", "/st", "09:31", "/f"]
    assert kwargs["shell"] is False


@pytest.mark.parametrize("task_name,command,match", [
    ("n" * 261, "c", "task_name exceeds 260"),
    ("n", "c" * 8001, "command exceeds 8000"),
    ("", "c", "task_name must not be empty"),
    ("n", "", "command must not be empty"),
    (None, "c", "task_name must be a str, got NoneType"),
    ("n", b"c", "command must be a str, got bytes"),
])
def test_create_rejects_bad_name_or_command_before_the_os(fixed_clock, os_calls,
                                                          task_name, command, match):
    with pytest.raises(SchedulingError, match=match):
        scheduling.create_one_shot_task(task_name, command, "09:31")
    assert os_calls == []


@pytest.mark.parametrize("hhmm", ["24:00", "12:60", "12", "12:30:00", "ab:cd", None, 930])
def test_create_rejects_malformed_time_before_the_os(fixed_clock, os_calls, hhmm):
    with pytest.raises(SchedulingError, match="HH:MM"):
        scheduling.create_one_shot_task("n", "c", hhmm)
    assert os_calls == []


@pytest.mark.parametrize("hhmm", ["09:30", "09:29", "00:00"])
def test_create_rejects_now_or_past_time_before_the_os(fixed_clock, os_calls, hhmm):
    with pytest.raises(SchedulingError, match="not in the future"):
        scheduling.create_one_shot_task("n", "c", hhmm)
    assert os_calls == []


def test_create_surfaces_os_failure(fixed_clock, monkeypatch):
    monkeypatch.setattr(scheduling.subprocess, "run",
                        lambda argv, **kw: _Proc(1, stderr="ERROR: Access is denied."))
    with pytest.raises(SchedulingError, match="rc=1.*Access is denied"):
        scheduling.create_one_shot_task("n", "c", "10:00")


@pytest.mark.parametrize("proc,expected", [
    (_Proc(0), True),
    (_Proc(1, stderr="ERROR: The system cannot find the file specified."), False),
    (_Proc(1, stdout="ERROR: The System Cannot Find The File Specified."), False),
])
def test_task_exists_classifies_absence(monkeypatch, proc, expected):
    monkeypatch.setattr(scheduling.subprocess, "run", lambda argv, **kw: proc)
    assert scheduling.task_exists("n") is expected


def test_task_exists_other_failures_are_errors_not_absence(monkeypatch):
    # F-066's concern: a scheduler failure must not read as "task gone".
    monkeypatch.setattr(scheduling.subprocess, "run",
                        lambda argv, **kw: _Proc(1, stderr="ERROR: Access is denied."))
    with pytest.raises(SchedulingError, match="Access is denied"):
        scheduling.task_exists("n")


def test_task_exists_rejects_non_str_before_the_os(os_calls):
    with pytest.raises(SchedulingError, match="task_name must be a str"):
        scheduling.task_exists(42)
    assert os_calls == []


# ------------------------------------------------------------------ documents


@pytest.mark.parametrize("text,escaped", [
    ("a(b)c", "a\\(b\\)c"),
    ("back\\slash", "back\\\\slash"),
    ("trail\\", "trail\\\\"),
    ("\\)", "\\\\\\)"),
])
def test_pdf_escape_escapes_backslash_before_parens(text, escaped):
    assert _pdf_escape(text) == escaped


def _unescaped_parens(s):
    """Count literal-string delimiters that are NOT escaped."""
    count, i = 0, 0
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] in "()":
            count += 1
        i += 1
    return count


@pytest.mark.parametrize("payload", [
    ") Tj ET BT /F1 99 Tf 0 0 Td (INJECTED",
    "ends with backslash\\",
    "\\) Tj ET (",
])
def test_pdf_text_cannot_break_out_of_its_literal_string(payload):
    pdf = generate_pdf("t", [payload]).decode("latin-1")
    line = [ln for ln in pdf.splitlines() if ln.startswith("BT /F1 11 Tf")][0]
    assert line.endswith(") Tj ET")
    inner = line[line.index("(") + 1:line.rindex(")")]
    assert _unescaped_parens(inner) == 0, line
    # The closing delimiter itself must be unescaped: an odd run of trailing
    # backslashes in `inner` would escape the final ")" and break out.
    trailing = len(inner) - len(inner.rstrip("\\"))
    assert trailing % 2 == 0, line


# ------------------------------------------------------------- product memory


def test_forget_and_all_for_are_scoped_to_exact_namespace_and_key(tmp_path):
    m = ProductMemory(str(tmp_path / "pm.db"))
    try:
        m.remember("mission-a", "k", "1")
        m.remember("mission-b", "k", "2")
        m.remember("mission-%", "k", "3")
        m.remember("mission-a", "k2", "4")
        m.forget("mission-a", "k")
        assert m.recall("mission-a", "k") is None
        assert m.recall("mission-b", "k") == "2"
        assert m.all_for("mission-a") == {"k2": "4"}
        assert m.all_for("mission-%") == {"k": "3"}
        assert m.all_for("mission-_") == {}
        m.forget("mission-%", "%")
        assert m.recall("mission-%", "k") == "3"
    finally:
        m.close()


@pytest.mark.parametrize("namespace,key", [("", "k"), ("n", "")])
def test_remember_rejects_empty_namespace_or_key(tmp_path, namespace, key):
    m = ProductMemory(str(tmp_path / "pm.db"))
    try:
        with pytest.raises(ValueError):
            m.remember(namespace, key, "v")
        assert m.all_for(namespace) == {}
    finally:
        m.close()


# ------------------------------------------------------- local dispatcher


@pytest.fixture
def dispatcher(tmp_path):
    app = tmp_path / "app"
    workdir = app / "workspace"
    workdir.mkdir(parents=True)
    return LocalDispatcher(
        workdir=str(workdir), app_root=str(app),
        db_path=str(tmp_path / "product_memory.db"), memory_namespace="mission-a",
        timeout_seconds=10.0,
    )


@pytest.mark.skipif(os.name != "nt", reason="Windows device-name syntax")
@pytest.mark.parametrize("path", ["AUX:", "sub/AUX:"])
@pytest.mark.xfail(strict=True, raises=OSError, reason=(
    "F-122 (registered OPEN candidate; was A3-FC-4): write_file's pre-existing-destination stat "
    "(local_dispatcher.py:839-842) catches only FileNotFoundError, so other "
    "OSErrors (here WinError 123 for 'AUX:') leak raw instead of "
    "LocalDispatchError, against the module's error contract"))
def test_write_file_wraps_every_os_error(dispatcher, path):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "write_file", "args": {"path": path, "content": "x"}})


@pytest.mark.skipif(os.name != "nt", reason="Windows device-name syntax")
@pytest.mark.parametrize("action", ["read_file", "delete_file", "list_dir"])
def test_other_file_actions_wrap_the_same_os_error(dispatcher, action):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": action, "args": {"path": "AUX:"}})


def _write_through_regular_file(dispatcher):
    """Try to write "plain.txt/child.txt" through an existing regular file.
    Returns (exception or None, plain.txt content afterwards)."""
    plain = os.path.join(dispatcher.workdir, "plain.txt")
    with open(plain, "w") as f:
        f.write("keep")
    error = None
    try:
        dispatcher({"action": "write_file",
                    "args": {"path": "plain.txt/child.txt", "content": "x"}})
    except (LocalDispatchError, OSError) as exc:
        error = exc
    with open(plain) as f:
        return error, f.read()


def test_write_file_through_a_regular_file_fails_and_keeps_the_file(dispatcher):
    # Asserted on every platform, independent of which error type is raised.
    error, content = _write_through_regular_file(dispatcher)
    assert error is not None, "write through a regular file unexpectedly succeeded"
    assert content == "keep"


@pytest.mark.xfail(sys.platform != "win32", strict=True, raises=NotADirectoryError, reason=(
    "F-122 POSIX variant (unverified in the register): the stat pre-check "
    "(local_dispatcher.py:839-842) catches only FileNotFoundError, so a raw "
    "NotADirectoryError escapes instead of LocalDispatchError"))
def test_write_file_through_a_regular_file_raises_the_dispatcher_error(dispatcher):
    # Called directly (not via the helper) so that only a raw
    # NotADirectoryError satisfies the POSIX xfail; any other wrong exception
    # fails the test. File preservation is asserted in the test above.
    with open(os.path.join(dispatcher.workdir, "plain.txt"), "w") as f:
        f.write("keep")
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "write_file",
                    "args": {"path": "plain.txt/child.txt", "content": "x"}})
