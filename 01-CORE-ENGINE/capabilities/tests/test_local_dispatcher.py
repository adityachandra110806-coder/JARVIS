import os
import hashlib
import sys
from dataclasses import FrozenInstanceError
from unittest.mock import Mock

import pytest

from capabilities import local_dispatcher
from capabilities.documents import generate_pdf, validate_pdf
from capabilities.local_dispatcher import LocalDispatchError, LocalDispatcher
from capabilities.tests._io_guard import io_guard  # noqa: F401  (JV-SEC-1202 fixture)


@pytest.fixture
def dispatcher(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_ENABLE_LOCAL_EXECUTION", "1")
    app = tmp_path / "app"
    app.mkdir()
    workdir = tmp_path / "app" / "workspace"
    workdir.mkdir()
    return LocalDispatcher(
        workdir=str(workdir),
        app_root=str(app),
        db_path=str(tmp_path / "product_memory.db"),
        memory_namespace="mission-a",
        timeout_seconds=10.0,
    )


def test_rejects_workdir_equal_to_app_root(tmp_path):
    with pytest.raises(ValueError):
        LocalDispatcher(
            workdir=str(tmp_path),
            app_root=str(tmp_path),
            db_path=str(tmp_path / "product_memory.db"),
            memory_namespace="mission-a",
        )


def test_rejects_workdir_containing_app_root(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    with pytest.raises(ValueError):
        LocalDispatcher(
            workdir=str(tmp_path),
            app_root=str(app),
            db_path=str(tmp_path / "product_memory.db"),
            memory_namespace="mission-a",
        )


@pytest.mark.parametrize(
    ("initial_value", "later_value", "allowed"),
    [
        pytest.param(None, None, False, id="default-off"),
        pytest.param("1", "1", True, id="enabled"),
        pytest.param(None, "1", False, id="late-opt-in"),
        pytest.param("1", None, True, id="late-opt-out"),
    ],
)
def test_local_execution_gate(tmp_path, monkeypatch, initial_value, later_value, allowed):
    env_var = "JARVIS_ENABLE_LOCAL_EXECUTION"
    if initial_value is None:
        monkeypatch.delenv(env_var, raising=False)
    else:
        monkeypatch.setenv(env_var, initial_value)
    workdir = tmp_path / "app" / "workspace"
    workdir.mkdir(parents=True)
    dispatcher = LocalDispatcher(
        str(workdir), str(workdir.parent), str(tmp_path / "product_memory.db"), "test",
    )
    if later_value is None:
        monkeypatch.delenv(env_var, raising=False)
    else:
        monkeypatch.setenv(env_var, later_value)

    run = Mock(return_value=Mock(stdout="hi\n", returncode=0))
    task_exists = Mock(return_value=False)
    create_task = Mock()
    monkeypatch.setattr(local_dispatcher.subprocess, "run", run)
    monkeypatch.setattr(local_dispatcher, "task_exists", task_exists)
    monkeypatch.setattr(local_dispatcher, "create_one_shot_task", create_task)

    python_step = {"action": "run_python", "args": {"code": "print('hi')"}}
    schedule_step = {
        "action": "schedule_task",
        "args": {"task_name": "example", "command": "cmd.exe /c exit", "start_time_hhmm": "23:59"},
    }
    if allowed:
        assert dispatcher(python_step) == {"stdout": "hi\n", "returncode": 0}
        run.assert_called_once()
        assert dispatcher(schedule_step) == {"task_name": "example", "scheduled": True}
        task_exists.assert_called_once_with("example")
        create_task.assert_called_once_with("example", "cmd.exe /c exit", "23:59")
    else:
        for step in (python_step, schedule_step):
            with pytest.raises(
                LocalDispatchError, match=rf"{step['action']} is disabled.*{env_var}=1",
            ):
                dispatcher(step)
        run.assert_not_called()
        task_exists.assert_not_called()
        create_task.assert_not_called()
        assert list(workdir.iterdir()) == []


def test_run_python_success(dispatcher):
    result = dispatcher({"action": "run_python", "args": {"code": "print('hi')"}})
    assert result["returncode"] == 0
    assert "hi" in result["stdout"]


def test_run_python_success_removes_generated_script(dispatcher):
    result = dispatcher({"action": "run_python", "args": {"code": "print('hi')"}})
    assert result["returncode"] == 0
    assert result["stdout"].strip() == "hi"
    leftovers = [
        n for n in os.listdir(dispatcher.workdir)
        if n.startswith(".step_") and n.endswith(".py")
    ]
    assert leftovers == [], f"successful run left a temp script behind: {leftovers}"


def test_run_python_failure_raises_with_traceback_excerpt(dispatcher):
    with pytest.raises(LocalDispatchError) as exc:
        dispatcher({"action": "run_python", "args": {"code": "print(1/0)"}})
    assert "ZeroDivisionError" in str(exc.value)


# ---------------------------------------------------------------------------
# C2-CODEEXEC-1.0 contract review, F-C2-1: run_python's own guard
# (local_dispatcher.py "not isinstance(code, str) or not code") existed but
# was never exercised by a named test for any of its three invalid shapes.
# ---------------------------------------------------------------------------


def test_run_python_rejects_missing_code(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "run_python", "args": {}})


def test_run_python_rejects_non_str_code(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "run_python", "args": {"code": 123}})


def test_run_python_rejects_empty_code(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "run_python", "args": {"code": ""}})


# ---------------------------------------------------------------------------
# C2-CODEEXEC-1.0 contract review, F-C2-2: a timeout previously raised a raw
# subprocess.TimeoutExpired instead of the module's own LocalDispatchError
# contract that every other run_python failure path uses.
# ---------------------------------------------------------------------------


def test_run_python_timeout_raises_localdispatcherror_not_raw_timeoutexpired(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_ENABLE_LOCAL_EXECUTION", "1")
    app = tmp_path / "app"
    app.mkdir()
    workdir = tmp_path / "app" / "workspace"
    workdir.mkdir()
    fast_timeout_dispatcher = LocalDispatcher(
        workdir=str(workdir),
        app_root=str(app),
        db_path=str(tmp_path / "product_memory.db"),
        memory_namespace="mission-a",
        timeout_seconds=0.2,
    )
    with pytest.raises(LocalDispatchError) as exc:
        fast_timeout_dispatcher(
            {"action": "run_python", "args": {"code": "import time; time.sleep(5)"}}
        )
    assert "timeout" in str(exc.value).lower()


# ---------------------------------------------------------------------------
# Landed from COUNCIL_REVIEW_2026-08-22.md: run_python is NOT covered by
# _confine() at all — this is a documented, known, unfixed limitation (real
# process-level sandboxing is out of scope), pinned here as a real,
# reproducible regression test rather than left as an assumption.
# ---------------------------------------------------------------------------

def test_run_python_is_not_contained_by_confine_documented_limitation(dispatcher, tmp_path):
    # This test intentionally documents a real, KNOWN, UNFIXED gap — see
    # local_dispatcher.py's module docstring. It exists so this property
    # cannot silently change (e.g. someone "fixing" it without updating the
    # docs, or someone assuming containment that isn't there) without a
    # test actually noticing.
    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("original")
    code = (
        f"with open({str(outside_file)!r}, 'w') as f:\n"
        f"    f.write('written from run_python, outside workdir')\n"
    )
    dispatcher({"action": "run_python", "args": {"code": code}})
    assert outside_file.read_text() == "written from run_python, outside workdir"


# ---------------------------------------------------------------------------
# Real symlink-escape probe against _confine() — independently authorized
# hardened-Ubuntu-24.04-WSL verification, 2026-08-22. Council's
# architectural review identified that no containment test anywhere in
# this session (or the 2026-08-21 campaign) had ever exercised a real
# symlink, because os.symlink() requires elevated privilege on the Windows
# dev host this work was otherwise done on — the canonical realpath()
# containment attack was the one thing never actually tried. First run for
# real on a native Linux filesystem (any regular user can create a symlink
# there, no privilege needed): a symlink placed inside workdir, pointing to
# a real secret file outside it, correctly failed to escape containment on
# both a read and a write attempt through the link. Skips gracefully
# (rather than failing) on hosts where symlink creation itself requires a
# privilege this process doesn't have, e.g. Windows without Developer Mode.
# ---------------------------------------------------------------------------

def test_symlink_inside_workdir_pointing_outside_is_not_followed(dispatcher, tmp_path):
    secret_dir = tmp_path / "secret_outside_workdir"
    secret_dir.mkdir()
    secret_file = secret_dir / "secret.txt"
    secret_file.write_text("TOP SECRET - outside workdir")

    link_path = os.path.join(str(dispatcher.workdir), "innocent_looking_link.txt")
    try:
        os.symlink(str(secret_file), link_path)
    except OSError as exc:
        pytest.skip(f"host cannot create symlinks (no privilege): {exc}")

    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "read_file", "args": {"path": "innocent_looking_link.txt"}})
    with pytest.raises(LocalDispatchError):
        dispatcher(
            {
                "action": "write_file",
                "args": {"path": "innocent_looking_link.txt", "content": "OVERWRITTEN"},
            }
        )
    # Real proof nothing leaked through: the secret is untouched.
    assert secret_file.read_text() == "TOP SECRET - outside workdir"


# ---------------------------------------------------------------------------
# LocalDispatcher hardlink audit (HANDOVER.md SS30/31): unlike the symlink
# case immediately above, a hardlink is a second directory entry for the
# SAME inode -- there is no symlink-style target for realpath() to resolve
# through, so `_confine()`'s pathname/realpath containment is structurally
# blind to it (the same class of gap A1's ScopeGuard hardlink audit found
# and closed in security/scope_guard.py, in a different module). Hardlinks
# are independently creatable on this Windows host (unlike symlinks, which
# need SeCreateSymbolicLinkPrivilege), so these tests are NOT privilege-
# gated and must run unconditionally.
# ---------------------------------------------------------------------------

def test_read_file_hardlink_to_external_file_is_blocked(dispatcher, tmp_path):
    external = tmp_path / "app" / "external_secret.dat"
    external.write_text("TOP SECRET - outside workdir, aliased via hardlink")

    link_path = os.path.join(str(dispatcher.workdir), "innocuous_looking_file.dat")
    os.link(str(external), link_path)

    with pytest.raises(LocalDispatchError, match="multiply-linked"):
        dispatcher({"action": "read_file", "args": {"path": "innocuous_looking_file.dat"}})

    # Real proof nothing leaked through, not just that an exception fired.
    assert external.read_text() == "TOP SECRET - outside workdir, aliased via hardlink"


@pytest.mark.parametrize("role", ["source", "destination"])
def test_move_file_hardlink_is_rejected_without_changes(dispatcher, tmp_path, role):
    external = tmp_path / "app" / "external.dat"
    external.write_text("EXTERNAL")
    src = os.path.join(dispatcher.workdir, "src.dat")
    dst = os.path.join(dispatcher.workdir, "dst.dat")
    linked, ordinary = (src, dst) if role == "source" else (dst, src)
    os.link(str(external), linked)
    with open(ordinary, "w") as f:
        f.write("ORDINARY")
    identities = [os.stat(path).st_ino for path in (src, dst, external)]

    with pytest.raises(LocalDispatchError, match=f"move_file {role} .*multiply-linked"):
        dispatcher({"action": "move_file", "args": {"src": "src.dat", "dst": "dst.dat"}})

    assert [os.stat(path).st_ino for path in (src, dst, external)] == identities
    assert os.path.samefile(external, linked)
    assert external.read_text() == "EXTERNAL"
    with open(ordinary) as f:
        assert f.read() == "ORDINARY"


def test_generate_pdf_discloses_character_replacement():
    assert "Latin-1" in generate_pdf.__doc__
    assert "replaced with question" in generate_pdf.__doc__
    assert "without an error or warning" in generate_pdf.__doc__
    data = generate_pdf("Title \u2603", ["Line \u2603", "caf\u00e9"])
    assert b"(Title ?) Tj" in data
    assert b"(Line ?) Tj" in data
    assert b"(caf\xe9) Tj" in data
    assert validate_pdf(data)[1] == 1


def test_read_file_ordinary_single_link_file_still_succeeds(dispatcher):
    dispatcher({"action": "write_file", "args": {"path": "plain.txt", "content": "hello"}})
    result = dispatcher({"action": "read_file", "args": {"path": "plain.txt"}})
    assert result["content"] == "hello"


def test_read_file_security_decision_is_bound_to_the_opened_fd_not_a_separate_stat(
    dispatcher, monkeypatch
):
    """Object-identity binding, demonstrated deterministically (not via a
    probabilistic race): read_file's hardlink check must be performed via
    os.fstat() on the exact fd subsequently read from, never via a separate
    os.stat()/os.path.getsize() call on the path string -- a separate
    pathname-based check would reopen the same TOCTOU window a symlink/
    hardlink race already exploits elsewhere in this campaign (A3's own
    lesson: a check bound to a pathname, not an already-open descriptor,
    cannot be race-resistant). Patching os.stat/os.path.getsize to fail
    loudly and confirming an ordinary read still succeeds proves neither is
    on the read_file execution path at all."""
    dispatcher({"action": "write_file", "args": {"path": "plain2.txt", "content": "hello again"}})

    def _boom(*a, **k):
        raise AssertionError(
            "read_file must not call a separate pathname-based stat; the "
            "identity check must be bound to the already-open fd"
        )

    monkeypatch.setattr(os, "stat", _boom)
    monkeypatch.setattr(os.path, "getsize", _boom)

    result = dispatcher({"action": "read_file", "args": {"path": "plain2.txt"}})
    assert result["content"] == "hello again"


def test_write_file_to_hardlinked_destination_is_rejected(dispatcher, tmp_path):
    external = tmp_path / "app" / "external_target.dat"
    external.write_text("ORIGINAL-EXTERNAL-CONTENT")
    external_ino_before = os.stat(str(external)).st_ino

    link_path = os.path.join(str(dispatcher.workdir), "looks_like_a_normal_file.dat")
    os.link(str(external), link_path)

    with pytest.raises(LocalDispatchError, match="REJECTED"):
        dispatcher(
            {
                "action": "write_file",
                "args": {"path": "looks_like_a_normal_file.dat", "content": "ATTACKER-CONTROLLED"},
            }
        )

    # The anomaly must not be silently converted into ordinary write
    # semantics: external content AND inode identity both survive, and the
    # workdir-side directory entry must not have been repointed either --
    # the whole point of REJECTED is that nothing observable changed.
    assert external.read_text() == "ORIGINAL-EXTERNAL-CONTENT"
    assert os.stat(str(external)).st_ino == external_ino_before
    assert os.path.samefile(str(external), link_path)
    with open(link_path, "r", encoding="utf-8") as f:
        assert f.read() == "ORIGINAL-EXTERNAL-CONTENT"


def test_write_file_ordinary_existing_single_link_file_can_still_be_overwritten(dispatcher):
    dispatcher({"action": "write_file", "args": {"path": "existing.txt", "content": "v1"}})
    result = dispatcher({"action": "write_file", "args": {"path": "existing.txt", "content": "v2"}})
    assert result["written"] is True
    read_back = dispatcher({"action": "read_file", "args": {"path": "existing.txt"}})
    assert read_back["content"] == "v2"


def test_write_file_ordinary_new_file_still_succeeds(dispatcher):
    result = dispatcher({"action": "write_file", "args": {"path": "brand_new.txt", "content": "v1"}})
    assert result["written"] is True


def test_write_file_hardlink_entirely_within_workdir_is_also_rejected_known_conservative_tradeoff(
    dispatcher,
):
    """Disclosed, deliberate false-positive: the precondition is a
    conservative st_nlink != 1 signal (mirroring core/executor.py's own
    precondition exactly), not a precise external-vs-internal inode
    classifier -- LocalDispatcher has no forbidden-target list to compare
    against the way security/scope_guard.py does, so it cannot distinguish
    "hardlinked to something outside workdir" from "hardlinked to another
    file that happens to also be inside workdir" using this signal alone.
    Both are refused. This is the same conservative trade-off A3's own
    precondition accepts."""
    dispatcher({"action": "write_file", "args": {"path": "inside_a.txt", "content": "x"}})
    inside_a = os.path.join(str(dispatcher.workdir), "inside_a.txt")
    inside_b = os.path.join(str(dispatcher.workdir), "inside_b.txt")
    os.link(inside_a, inside_b)

    with pytest.raises(LocalDispatchError, match="REJECTED"):
        dispatcher({"action": "write_file", "args": {"path": "inside_b.txt", "content": "y"}})


def test_read_file_hardlink_entirely_within_workdir_is_also_rejected_known_conservative_tradeoff(
    dispatcher,
):
    """Read-side mirror of the write-side test immediately above -- flagged
    by independent adversarial review as an undocumented gap: the same
    conservative st_nlink != 1 signal applies to read_file too, so two files
    hardlinked to each other entirely inside workdir are also refused on
    read, not just on write. Disclosed here explicitly so this is a known,
    accepted trade-off rather than an unexplained refusal a future reader
    has to re-discover."""
    dispatcher({"action": "write_file", "args": {"path": "inside_c.txt", "content": "x"}})
    inside_c = os.path.join(str(dispatcher.workdir), "inside_c.txt")
    inside_d = os.path.join(str(dispatcher.workdir), "inside_d.txt")
    os.link(inside_c, inside_d)

    with pytest.raises(LocalDispatchError, match="multiply-linked"):
        dispatcher({"action": "read_file", "args": {"path": "inside_d.txt"}})


# ---------------------------------------------------------------------------
# Landed from FABLE_ADVERSARIAL_REPORT_2026-08-21.md Finding F-04: no test
# proved run_python actually executes in a genuinely separate OS process
# (vs. an in-process `exec()`, which would satisfy every other existing
# assertion identically). These prove real process isolation directly.
# ---------------------------------------------------------------------------

def test_run_python_executes_in_a_genuinely_separate_os_process(dispatcher):
    result = dispatcher(
        {"action": "run_python", "args": {"code": "import os; print(os.getpid())"}}
    )
    child_pid = int(result["stdout"].strip())
    assert child_pid != os.getpid()


def test_run_python_sys_exit_does_not_kill_the_calling_process(dispatcher):
    # If this were in-process exec(), sys.exit() would raise SystemExit and
    # terminate/abort the calling (test) process instead of being contained
    # to a child. Reaching this assertion at all is part of the proof.
    with pytest.raises(LocalDispatchError) as exc:
        dispatcher({"action": "run_python", "args": {"code": "import sys; sys.exit(3)"}})
    assert "exited 3" in str(exc.value)


def test_write_then_read_roundtrip(dispatcher):
    dispatcher(
        {"action": "write_file", "args": {"path": "x.txt", "content": "hello"}}
    )
    result = dispatcher({"action": "read_file", "args": {"path": "x.txt"}})
    assert result["content"] == "hello"


def test_path_escape_is_refused(dispatcher, tmp_path):
    # Landed from a real mutation-testing pass (C5-FS-1.0 contract review,
    # dimension 14): the original version of this test targeted a path with
    # NO real file behind it, so it "passed" even with _confine()'s
    # containment check completely disabled — read_file's own
    # file-not-found wrapping produced the same LocalDispatchError for an
    # unrelated reason, making the test not actually prove containment.
    # Confirmed by direct mutation (containment disabled, full suite
    # re-run): this test kept passing while 4 genuine containment tests
    # correctly failed. Fixed: targets a real file outside workdir, so a
    # disabled containment check would let the read genuinely succeed.
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "read_file", "args": {"path": "../../outside.txt"}})


# ---------------------------------------------------------------------------
# C5-FS-1.0 contract review, F-C5-3: the 4096-char excerpt cap on RETURNED
# results never bounded the underlying write_file/read_file I/O itself —
# there was no actual size limit on disk. A small max_file_bytes is used
# here to test the boundary without writing genuinely large files.
# ---------------------------------------------------------------------------


def test_write_file_rejects_content_exceeding_max_file_bytes(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    workdir = tmp_path / "app" / "workspace"
    workdir.mkdir()
    small_cap_dispatcher = LocalDispatcher(
        workdir=str(workdir),
        app_root=str(app),
        db_path=str(tmp_path / "product_memory.db"),
        memory_namespace="mission-a",
        max_file_bytes=10,
    )
    with pytest.raises(LocalDispatchError):
        small_cap_dispatcher(
            {"action": "write_file", "args": {"path": "big.txt", "content": "x" * 11}}
        )


def test_read_file_rejects_existing_file_exceeding_max_file_bytes(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    workdir = tmp_path / "app" / "workspace"
    workdir.mkdir()
    (workdir / "big.txt").write_text("x" * 11)
    small_cap_dispatcher = LocalDispatcher(
        workdir=str(workdir),
        app_root=str(app),
        db_path=str(tmp_path / "product_memory.db"),
        memory_namespace="mission-a",
        max_file_bytes=10,
    )
    with pytest.raises(LocalDispatchError):
        small_cap_dispatcher({"action": "read_file", "args": {"path": "big.txt"}})


def test_write_file_within_max_file_bytes_still_succeeds(dispatcher):
    result = dispatcher(
        {"action": "write_file", "args": {"path": "ok.txt", "content": "small"}}
    )
    assert result["written"] is True


# ---------------------------------------------------------------------------
# Task D (campaign queue): the old write_file implementation opened `target`
# directly in truncate mode (open(target, "w")), so a failure any time
# between that open() and the write completing left a truncated/partial
# file sitting at `target` — a real crash-mid-write corruption, not a
# hypothetical one. Fixed by writing to a sibling temp file in the same
# directory and only replacing `target` via os.replace() (atomic rename on
# both POSIX and Windows) once the write is known good.
# ---------------------------------------------------------------------------

def test_write_file_crash_mid_write_leaves_original_file_unmodified(dispatcher, monkeypatch):
    # Pre-seed target with known content, then simulate a crash partway
    # through a second write via a failing os.fsync — called only by the
    # fixed implementation. Against the OLD implementation this test fails
    # outright: os.fsync is never called there, so write_file silently
    # "succeeds" with the new content instead of raising, and
    # pytest.raises(LocalDispatchError) below sees no exception.
    dispatcher({"action": "write_file", "args": {"path": "target.txt", "content": "original-content"}})

    import capabilities.local_dispatcher as ld_module

    def _boom(*a, **k):
        raise OSError("simulated crash mid-write")

    monkeypatch.setattr(ld_module.os, "fsync", _boom)

    with pytest.raises(LocalDispatchError):
        dispatcher(
            {
                "action": "write_file",
                "args": {"path": "target.txt", "content": "new-content-that-must-never-land"},
            }
        )

    target_path = os.path.join(dispatcher.workdir, "target.txt")
    with open(target_path, "r", encoding="utf-8") as f:
        assert f.read() == "original-content"

    leftovers = [n for n in os.listdir(dispatcher.workdir) if n.startswith(".jarvis_write_")]
    assert leftovers == [], f"aborted write left a temp artifact behind: {leftovers}"


def test_write_file_uses_atomic_replace_not_in_place_truncation(dispatcher, monkeypatch):
    # Positive-mechanism pin (independent of the crash-simulation test
    # above): confirms the fix path is actually exercised — os.replace is
    # called exactly once, and never os.open/open(target, "w") directly.
    import capabilities.local_dispatcher as ld_module

    replace_calls = []
    real_replace = ld_module.os.replace

    def _tracking_replace(src, dst):
        replace_calls.append((src, dst))
        return real_replace(src, dst)

    monkeypatch.setattr(ld_module.os, "replace", _tracking_replace)

    dispatcher({"action": "write_file", "args": {"path": "atomic.txt", "content": "hello"}})

    assert len(replace_calls) == 1
    src, dst = replace_calls[0]
    assert dst == os.path.join(dispatcher.workdir, "atomic.txt")
    assert os.path.dirname(src) == os.path.dirname(dst), (
        "temp file must be a sibling of the target so os.replace is a same-"
        "filesystem atomic rename, not a cross-filesystem copy"
    )


def test_crash_mid_write_leaves_ledger_and_file_in_a_reconcilable_state(dispatcher, monkeypatch, tmp_path):
    """Task C (C5-FS-1.0.md dimension 6, real previously-untested gap:
    "not independently exercised against a crash mid-write_file ... is the
    ledger state consistent with a possibly-truncated file?"). Simulates a
    process dying between `IdempotencyLedger.begin()` and dispatch actually
    finishing, for a `write_file` step, and confirms the ledger's IN_FLIGHT
    record and the file on disk never disagree in a way that would make a
    resume decision unsafe.

    Before Task D's atomic-write fix, a crash mid-write could leave the
    target file truncated/partial while the ledger said IN_FLIGHT — neither
    RUN (retry) nor SKIP (assume done) is safe against a partial file, and
    nothing could tell the two apart. After the fix, the target is always in
    exactly one of two well-defined states — fully unchanged (crash before
    the atomic replace) or fully written (crash after) — never a hybrid, so
    a verifier can resolve the state correctly."""
    from core.idempotency import IdempotencyLedger, ResumeAction

    ledger = IdempotencyLedger(str(tmp_path / "intent.db"))
    try:
        mission_id, step_id = "mission-crash-test", "step-0"
        payload = {"action": "write_file", "args": {"path": "target.txt", "content": "new-content"}}

        # A previous, successfully-completed step created this file.
        dispatcher({"action": "write_file", "args": {"path": "target.txt", "content": "original-content"}})

        # Model MissionRunner's real sequence: intent committed BEFORE the
        # tool call, then the process dies mid-dispatch — nothing ever
        # calls ledger.complete()/fail(), the same shape a real SIGKILL
        # between begin() and completion leaves behind.
        record = ledger.begin(mission_id, step_id, payload, side_effect_free=False)
        assert record.state.value == "in_flight"

        import capabilities.local_dispatcher as ld_module

        def _boom(*a, **k):
            raise OSError("simulated crash mid-write")

        monkeypatch.setattr(ld_module.os, "fsync", _boom)

        with pytest.raises(LocalDispatchError):
            dispatcher({"action": "write_file", "args": {"path": "target.txt", "content": "new-content"}})

        # Reconciliation: ledger still says IN_FLIGHT (never updated)...
        looked_up = ledger.lookup(mission_id, step_id, payload)
        assert looked_up.state.value == "in_flight"

        # ...and the file on disk is fully consistent with exactly ONE
        # well-defined outcome, never a partial/truncated hybrid: the crash
        # here was before the atomic replace, so the ORIGINAL content must
        # be fully intact.
        target_path = os.path.join(dispatcher.workdir, "target.txt")
        with open(target_path, "r", encoding="utf-8") as f:
            actual_content = f.read()
        assert actual_content == "original-content", (
            "crash-mid-write left neither the original nor the new content "
            "fully intact -- exactly the corruption Task D closes"
        )

        # resume_action correctly refuses to guess without a verifier, and
        # a verifier is now viable precisely because the file can only be
        # in one of two well-defined states.
        assert ledger.resume_action(
            mission_id, step_id, payload, side_effect_free=False, has_verifier=False
        ) == ResumeAction.ESCALATE
        assert ledger.resume_action(
            mission_id, step_id, payload, side_effect_free=False, has_verifier=True
        ) == ResumeAction.VERIFY_FIRST
    finally:
        ledger.close()


def test_absolute_path_outside_workdir_is_refused(dispatcher, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "read_file", "args": {"path": str(outside)}})


def test_crafted_nonexistent_path_raises_localdispatcherror_not_raw_oserror(dispatcher):
    # Landed from FABLE_ADVERSARIAL_REPORT_2026-08-21.md Finding F-06: this
    # exact crafted path resolves INSIDE workdir (containment is correct —
    # no escape occurs) but names a file that doesn't exist. The real,
    # reproduced defect was that the resulting FileNotFoundError leaked out
    # raw instead of honoring this module's own documented
    # "LocalDispatchError for any dispatch failure this module itself
    # detects" contract. Fixed by wrapping the file I/O calls; this test
    # pins the fix.
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "read_file", "args": {"path": "....//....//outside.txt"}})


def test_write_file_to_nonexistent_deep_path_wraps_oserror(dispatcher, monkeypatch):
    # A second real OS-error path (distinct from F-06's read case): force
    # os.makedirs to fail and confirm write_file wraps it too, rather than
    # only the read side.
    import capabilities.local_dispatcher as ld_module

    def _boom(*a, **k):
        raise OSError("simulated real OS failure")

    monkeypatch.setattr(ld_module.os, "makedirs", _boom)
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "write_file", "args": {"path": "sub/x.txt", "content": "x"}})


# ---------------------------------------------------------------------------
# Landed from FABLE_REVIEW_SESSION_2026-08-22.md Area 6: NUL/CON/etc as a
# path component silently discarded data while reporting false success.
# Windows-only: real, reproduced on a native Linux run (independent
# hardened-WSL verification, 2026-08-22) — these names are ordinary legal
# filenames on Linux (the documented production target), so
# _reject_reserved_windows_device_name() is itself platform-guarded
# (os.name == "nt") and correctly does NOT reject them there. These tests
# assert Windows-specific behavior and must not run on other platforms.
# ---------------------------------------------------------------------------

@pytest.mark.skipif(os.name != "nt", reason="Windows-only reserved device names")
@pytest.mark.parametrize("path", ["NUL", "nul", "NUL.txt", "sub/NUL", "CON", "COM1", "LPT1"])
def test_write_file_rejects_reserved_windows_device_name(dispatcher, path):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "write_file", "args": {"path": path, "content": "x"}})


@pytest.mark.skipif(os.name != "nt", reason="Windows-only device-name syntax")
@pytest.mark.parametrize("path", ["AUX:", "sub/AUX:"])
def test_write_file_wraps_windows_destination_stat_error(dispatcher, path):
    with pytest.raises(LocalDispatchError, match="write_file failed") as exc:
        dispatcher({"action": "write_file", "args": {"path": path, "content": "x"}})

    assert isinstance(exc.value.__cause__, OSError)


@pytest.mark.skipif(os.name != "nt", reason="Windows-only reserved device names")
def test_read_file_rejects_reserved_windows_device_name(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "read_file", "args": {"path": "NUL"}})


def test_reserved_name_check_does_not_false_positive_on_substring(dispatcher):
    # "nullable.txt" contains "nul" as a prefix of a longer real word — must
    # not be treated as the reserved device name NUL.
    result = dispatcher(
        {"action": "write_file", "args": {"path": "nullable.txt", "content": "ok"}}
    )
    assert result["written"] is True


# ---------------------------------------------------------------------------
# Landed from FABLE_REVIEW_SESSION_2026-08-22.md Area 6: a legitimate
# "\\?\"-prefixed extended-length path pointing at a real in-workdir file
# was incorrectly refused as "outside workdir" (safe direction, but a real
# correctness bug). Windows-only: "\\?\" is a Windows path-namespace
# convention with no meaning on Linux (backslash is an ordinary filename
# character there, not a separator) — confirmed by a real, independent
# hardened-WSL run (2026-08-22): this file was collected and would either
# fail outright or pass for the wrong reason on native Linux.
# ---------------------------------------------------------------------------

@pytest.mark.skipif(os.name != "nt", reason="\"\\\\?\\\" is a Windows-only path convention")
def test_extended_length_path_to_real_in_workdir_file_is_accepted(dispatcher):
    dispatcher({"action": "write_file", "args": {"path": "x.txt", "content": "hello"}})
    real_workdir = os.path.realpath(str(dispatcher.workdir))
    extended_path = "\\\\?\\" + os.path.join(real_workdir, "x.txt")
    result = dispatcher({"action": "read_file", "args": {"path": extended_path}})
    assert result["content"] == "hello"


@pytest.mark.skipif(os.name != "nt", reason="\"\\\\?\\\" is a Windows-only path convention")
def test_extended_length_path_escape_is_still_refused(dispatcher, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    extended_outside = "\\\\?\\" + os.path.realpath(str(outside))
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "read_file", "args": {"path": extended_outside}})


def test_delete_file_removes_real_file(dispatcher):
    dispatcher({"action": "write_file", "args": {"path": "x.txt", "content": "hi"}})
    result = dispatcher({"action": "delete_file", "args": {"path": "x.txt"}})
    assert result["deleted"] is True
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "read_file", "args": {"path": "x.txt"}})


def test_delete_nonexistent_file_raises_localdispatcherror(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "delete_file", "args": {"path": "does_not_exist.txt"}})


def test_delete_file_path_escape_is_refused(dispatcher, tmp_path):
    # Same real mutation-testing finding as test_path_escape_is_refused
    # (see its comment): the original version targeted a nonexistent path,
    # so it passed even with containment disabled (delete_file's own
    # file-not-found wrapping produced the same error for an unrelated
    # reason). Fixed: targets a real file, and confirms it survives.
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "delete_file", "args": {"path": "../../outside.txt"}})
    assert outside.read_text() == "secret"  # untouched


def test_move_file_within_workdir(dispatcher):
    dispatcher({"action": "write_file", "args": {"path": "a.txt", "content": "content"}})
    result = dispatcher({"action": "move_file", "args": {"src": "a.txt", "dst": "sub/b.txt"}})
    assert result["moved"] is True
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "read_file", "args": {"path": "a.txt"}})
    assert dispatcher({"action": "read_file", "args": {"path": "sub/b.txt"}})["content"] == "content"


def test_move_file_src_escape_is_refused(dispatcher, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "move_file", "args": {"src": str(outside), "dst": "b.txt"}})
    assert outside.read_text() == "secret"  # untouched


def test_move_file_dst_escape_is_refused(dispatcher, tmp_path):
    dispatcher({"action": "write_file", "args": {"path": "a.txt", "content": "content"}})
    outside = tmp_path / "outside.txt"
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "move_file", "args": {"src": "a.txt", "dst": str(outside)}})
    assert not outside.exists()
    # Real proof the move never partially happened: source is intact.
    assert dispatcher({"action": "read_file", "args": {"path": "a.txt"}})["content"] == "content"


def test_move_file_nonexistent_src_raises(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "move_file", "args": {"src": "nope.txt", "dst": "b.txt"}})


# ---------------------------------------------------------------------------
# C5-FS-1.0 contract review, F-C5-1: `os.replace()` (local_dispatcher.py
# move_file) always overwrites an existing destination, cross-platform, with
# no error and no warning. This was true of the implementation already; it
# had never been pinned as a named, deliberate test — landed here so a
# future change can't silently alter this behavior without a test noticing,
# and so the contract's replay-semantics claim ("move_file to an existing
# path silently overwrites it") is a demonstrated fact, not an assumption.
# ---------------------------------------------------------------------------


def test_move_file_silently_overwrites_existing_destination(dispatcher):
    dispatcher({"action": "write_file", "args": {"path": "src.txt", "content": "new"}})
    dispatcher({"action": "write_file", "args": {"path": "dst.txt", "content": "old"}})
    result = dispatcher({"action": "move_file", "args": {"src": "src.txt", "dst": "dst.txt"}})
    assert result["moved"] is True
    assert dispatcher({"action": "read_file", "args": {"path": "dst.txt"}})["content"] == "new"


def test_write_file_silently_overwrites_existing_file_same_as_move_file(dispatcher):
    """F-C5-2 resolution evidence: `write_file` (uncontested `risk_tier: 1`)
    has the exact same silent, irreversible-overwrite characteristic F-C5-1
    demonstrated for `move_file` — proof, not assertion, that singling out
    `move_file` for a Tier bump on this basis would be an inconsistent
    standard applied to one action and not an identically-risky sibling."""
    dispatcher({"action": "write_file", "args": {"path": "existing.txt", "content": "old"}})
    result = dispatcher({"action": "write_file", "args": {"path": "existing.txt", "content": "new"}})
    assert result["written"] is True
    assert dispatcher({"action": "read_file", "args": {"path": "existing.txt"}})["content"] == "new"


# ---------------------------------------------------------------------------
# F-C6-1 RESOLVED: research.fetch_and_extract() wired into LocalDispatcher
# as `web_fetch`, so it goes through the real MissionRunner gate sequence
# (see capabilities/tests/test_demo_harness.py for the MissionRunner-level
# Authorization/Audit evidence — these are dispatcher-level tests only).
# `allow_private_networks` is hardcoded False at the dispatcher and NOT
# exposed via Step args — every test here confirms that boundary holds.
# ---------------------------------------------------------------------------


def test_web_fetch_refuses_private_network_target(dispatcher):
    with pytest.raises(LocalDispatchError, match="SSRF protection"):
        dispatcher({"action": "web_fetch", "args": {"url": "http://127.0.0.1:1/"}})


def test_web_fetch_args_cannot_override_the_private_network_block(dispatcher):
    # A plan step declaring allow_private_networks in args must NOT be able
    # to disarm the SSRF default — the dispatcher never reads that key at
    # all, so this is a real test that the bypass attempt is a no-op, not
    # an assumption.
    with pytest.raises(LocalDispatchError, match="SSRF protection"):
        dispatcher({
            "action": "web_fetch",
            "args": {"url": "http://127.0.0.1:1/", "allow_private_networks": True},
        })


def test_web_fetch_requires_url(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "web_fetch", "args": {}})


def test_web_fetch_rejects_non_str_url(dispatcher, io_guard):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "web_fetch", "args": {"url": 12345}})


def test_web_fetch_rejects_invalid_timeout(dispatcher, io_guard):
    with pytest.raises(LocalDispatchError):
        dispatcher({
            "action": "web_fetch",
            "args": {"url": "http://example.com/", "timeout": -1},
        })


@pytest.mark.parametrize("max_excerpt", [-1, 0, True, 1.5, "2000", None])
def test_web_fetch_rejects_invalid_max_excerpt(dispatcher, max_excerpt, io_guard):
    with pytest.raises(LocalDispatchError, match=r"args\.max_excerpt must be a positive int"):
        dispatcher({
            "action": "web_fetch",
            "args": {"url": "http://example.com/", "max_excerpt": max_excerpt},
        })


@pytest.mark.parametrize("max_response_bytes", [-1, 0, True, 1.5, "1000", None])
def test_web_fetch_rejects_invalid_max_response_bytes(dispatcher, max_response_bytes, io_guard):
    with pytest.raises(LocalDispatchError, match=r"args\.max_response_bytes must be a positive int"):
        dispatcher({
            "action": "web_fetch",
            "args": {"url": "http://example.com/", "max_response_bytes": max_response_bytes},
        })


def test_web_fetch_rejects_url_exceeding_length_cap(dispatcher, io_guard):
    from capabilities.local_dispatcher import _MAX_FETCH_URL_CHARS

    prefix = "http://example.com/"
    url = prefix + "x" * (_MAX_FETCH_URL_CHARS + 1 - len(prefix))
    with pytest.raises(LocalDispatchError, match=rf"args\.url exceeds {_MAX_FETCH_URL_CHARS} characters"):
        dispatcher({"action": "web_fetch", "args": {"url": url}})


# ---------------------------------------------------------------------------
# F-C9-1 / C9 structural gap RESOLVED: scheduling.py wired into
# LocalDispatcher as schedule_task/unschedule_task/check_task_exists. Real
# Windows Task Scheduler calls, no mocking (with one deliberate exception --
# test_schedule_task_refuses_overwrite_owned_by_another_session below mocks
# task_exists()/create_one_shot_task() specifically to force the "owned by
# another session" branch without depending on real scheduler state, per
# F-071) — every task-creating test cleans up in a finally block, matching
# test_scheduling.py's own discipline.
# ---------------------------------------------------------------------------


def _unique_dispatch_task_name(label: str) -> str:
    import uuid
    return f"JarvisDispatchTest_{label}_{uuid.uuid4().hex[:8]}"


def _dispatch_future_hhmm(minutes_ahead: int = 120) -> str:
    import datetime
    now = datetime.datetime.now()
    when = now + datetime.timedelta(minutes=minutes_ahead)
    if when.date() != now.date():
        when = now.replace(hour=23, minute=59, second=0, microsecond=0)
    return when.strftime("%H:%M")


@pytest.mark.live
def test_schedule_task_creates_real_task_then_check_task_exists_reflects_it(dispatcher):
    name = _unique_dispatch_task_name("create_check")
    try:
        result = dispatcher({
            "action": "schedule_task",
            "args": {
                "task_name": name,
                "command": "cmd.exe /c exit",
                "start_time_hhmm": _dispatch_future_hhmm(),
            },
        })
        assert result["scheduled"] is True
        check = dispatcher({"action": "check_task_exists", "args": {"task_name": name}})
        assert check["exists"] is True
    finally:
        dispatcher({"action": "unschedule_task", "args": {"task_name": name}})


@pytest.mark.live
def test_unschedule_task_removes_real_task(dispatcher):
    name = _unique_dispatch_task_name("unschedule")
    dispatcher({
        "action": "schedule_task",
        "args": {
            "task_name": name,
            "command": "cmd.exe /c exit",
            "start_time_hhmm": _dispatch_future_hhmm(),
        },
    })
    result = dispatcher({"action": "unschedule_task", "args": {"task_name": name}})
    assert result["deleted"] is True
    check = dispatcher({"action": "check_task_exists", "args": {"task_name": name}})
    assert check["exists"] is False


@pytest.mark.live
def test_check_task_exists_false_for_task_never_created(dispatcher):
    name = _unique_dispatch_task_name("never_created")
    result = dispatcher({"action": "check_task_exists", "args": {"task_name": name}})
    assert result["exists"] is False


def test_schedule_task_requires_task_name(dispatcher, io_guard):
    with pytest.raises(LocalDispatchError):
        dispatcher({
            "action": "schedule_task",
            "args": {"command": "cmd.exe /c exit", "start_time_hhmm": _dispatch_future_hhmm()},
        })


def test_schedule_task_requires_command(dispatcher, io_guard):
    with pytest.raises(LocalDispatchError):
        dispatcher({
            "action": "schedule_task",
            "args": {
                "task_name": _unique_dispatch_task_name("missing_command"),
                "start_time_hhmm": _dispatch_future_hhmm(),
            },
        })


def test_schedule_task_requires_start_time_hhmm(dispatcher, io_guard):
    with pytest.raises(LocalDispatchError, match=r"schedule_task requires args\.start_time_hhmm"):
        dispatcher({
            "action": "schedule_task",
            "args": {
                "task_name": _unique_dispatch_task_name("missing_start_time"),
                "command": "cmd.exe /c exit",
            },
        })


@pytest.mark.parametrize("task_name", ["JarvisDispatchTest_*", "JarvisDispatchTest_?"])
def test_schedule_task_rejects_wildcard_task_name(dispatcher, task_name, io_guard):
    with pytest.raises(LocalDispatchError, match="wildcard task names are forbidden"):
        dispatcher({
            "action": "schedule_task",
            "args": {
                "task_name": task_name,
                "command": "cmd.exe /c exit",
                "start_time_hhmm": _dispatch_future_hhmm(),
            },
        })


def test_schedule_task_refuses_overwrite_owned_by_another_session(dispatcher, monkeypatch):
    import capabilities.local_dispatcher as ld_module
    from unittest.mock import Mock

    name = _unique_dispatch_task_name("other_session")
    exists = Mock(return_value=True)
    create = Mock()
    monkeypatch.setattr(ld_module, "task_exists", exists)
    monkeypatch.setattr(ld_module, "create_one_shot_task", create)
    assert name not in dispatcher._owned_tasks

    with pytest.raises(LocalDispatchError, match="refusing to overwrite a task owned by another session"):
        dispatcher({
            "action": "schedule_task",
            "args": {
                "task_name": name,
                "command": "cmd.exe /c exit",
                "start_time_hhmm": _dispatch_future_hhmm(),
            },
        })

    exists.assert_called_once_with(name)
    create.assert_not_called()
    assert name not in dispatcher._owned_tasks


@pytest.mark.live
def test_schedule_task_propagates_real_past_time_rejection(dispatcher):
    # Real evidence that F-05's original past-time protection (scheduling.py)
    # still holds through the dispatcher wiring, not just standalone.
    with pytest.raises(LocalDispatchError, match="not in the future"):
        dispatcher({
            "action": "schedule_task",
            "args": {
                "task_name": _unique_dispatch_task_name("past_time"),
                "command": "cmd.exe /c exit",
                "start_time_hhmm": "00:01",
            },
        })


def test_unschedule_task_requires_task_name(dispatcher, io_guard):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "unschedule_task", "args": {}})


def test_check_task_exists_requires_task_name(dispatcher, io_guard):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "check_task_exists", "args": {}})


# ---------------------------------------------------------------------------
# C11A/C12A structural gap RESOLVED: describe_image/analyze_video wired into
# LocalDispatcher, same _confine() containment every path-taking action uses.
# ---------------------------------------------------------------------------


def test_describe_image_analyzes_real_synthesized_image(dispatcher, tmp_path):
    pytest.importorskip("PIL", reason="requires Pillow (optional; capabilities/requirements.txt)")
    from capabilities.image_understanding import synthesize_test_image

    workdir = dispatcher.workdir
    img_path = os.path.join(workdir, "probe.png")
    synthesize_test_image(img_path)
    result = dispatcher({"action": "describe_image", "args": {"path": "probe.png"}})
    assert "non-background region" in result["description"]


def test_describe_image_refuses_path_outside_workdir(dispatcher, tmp_path):
    pytest.importorskip("PIL", reason="requires Pillow (optional; capabilities/requirements.txt)")
    outside = tmp_path / "outside.png"
    from capabilities.image_understanding import synthesize_test_image
    synthesize_test_image(str(outside))
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "describe_image", "args": {"path": str(outside)}})


def test_describe_image_requires_path(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "describe_image", "args": {}})


def test_describe_image_wraps_underlying_error(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "describe_image", "args": {"path": "does_not_exist.png"}})


def test_analyze_video_analyzes_real_synthesized_video(dispatcher):
    pytest.importorskip("cv2", reason="requires opencv-python-headless (optional; capabilities/requirements.txt)")
    pytest.importorskip("numpy", reason="requires numpy (optional; capabilities/requirements.txt)")
    from capabilities.video_understanding import synthesize_test_video

    workdir = dispatcher.workdir
    video_path = os.path.join(workdir, "probe.avi")
    synthesize_test_video(video_path, n_frames=15)
    result = dispatcher({"action": "analyze_video", "args": {"path": "probe.avi"}})
    assert result["frame_count"] == 15


def test_analyze_video_refuses_path_outside_workdir(dispatcher, tmp_path):
    pytest.importorskip("cv2", reason="requires opencv-python-headless (optional; capabilities/requirements.txt)")
    pytest.importorskip("numpy", reason="requires numpy (optional; capabilities/requirements.txt)")
    outside = tmp_path / "outside.avi"
    from capabilities.video_understanding import synthesize_test_video
    synthesize_test_video(str(outside), n_frames=5)
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "analyze_video", "args": {"path": str(outside)}})


def test_analyze_video_requires_path(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "analyze_video", "args": {}})


def test_analyze_video_wraps_underlying_error(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "analyze_video", "args": {"path": "does_not_exist.avi"}})


def test_describe_image_hardlink_to_external_file_is_blocked(dispatcher, tmp_path):
    """describe_image had the same _confine()-is-blind-to-hardlinks gap as
    read_file/write_file, but as a DISCLOSURE bug rather than a corruption
    one: without this check, a hardlink inside workdir aliasing a real
    image outside workdir would have its actual pixel content described
    back to the caller.

    Needs no optional package (REVIEW-wp00b finding 5): the refusal is
    raised on the link count before Pillow is used, so plain bytes stand in
    for the image and this security test runs on every host."""
    external = tmp_path / "app" / "external_secret.png"
    external.write_bytes(b"not a real image: the link count is checked first")

    link_path = os.path.join(str(dispatcher.workdir), "innocuous_looking_image.png")
    os.link(str(external), link_path)

    with pytest.raises(LocalDispatchError, match="multiply-linked"):
        dispatcher({"action": "describe_image", "args": {"path": "innocuous_looking_image.png"}})


def test_describe_image_ordinary_single_link_file_still_succeeds(dispatcher):
    pytest.importorskip("PIL", reason="requires Pillow (optional; capabilities/requirements.txt)")
    from capabilities.image_understanding import synthesize_test_image

    img_path = os.path.join(str(dispatcher.workdir), "ordinary_probe.png")
    synthesize_test_image(img_path)
    result = dispatcher({"action": "describe_image", "args": {"path": "ordinary_probe.png"}})
    assert "non-background region" in result["description"]


def test_analyze_video_hardlink_to_external_file_is_blocked(dispatcher, tmp_path):
    """Same disclosure-bug class as describe_image immediately above, and
    like it needs no optional package (the link count is checked before
    cv2/numpy are used)."""
    external = tmp_path / "app" / "external_secret.avi"
    external.write_bytes(b"not a real video: the link count is checked first")

    link_path = os.path.join(str(dispatcher.workdir), "innocuous_looking_video.avi")
    os.link(str(external), link_path)

    with pytest.raises(LocalDispatchError, match="multiply-linked"):
        dispatcher({"action": "analyze_video", "args": {"path": "innocuous_looking_video.avi"}})


def test_analyze_video_ordinary_single_link_file_still_succeeds(dispatcher):
    pytest.importorskip("cv2", reason="requires opencv-python-headless (optional; capabilities/requirements.txt)")
    pytest.importorskip("numpy", reason="requires numpy (optional; capabilities/requirements.txt)")
    from capabilities.video_understanding import synthesize_test_video

    video_path = os.path.join(str(dispatcher.workdir), "ordinary_probe.avi")
    synthesize_test_video(video_path, n_frames=7)
    result = dispatcher({"action": "analyze_video", "args": {"path": "ordinary_probe.avi"}})
    assert result["frame_count"] == 7


@pytest.mark.live
def test_web_fetch_real_fetch_dispatches_successfully(dispatcher):
    result = dispatcher({"action": "web_fetch", "args": {"url": "https://example.com"}})
    assert result["status"] == 200
    assert "Example Domain" in result["title"]
    assert result["byte_count"] > 0


def test_unsupported_action_refused(dispatcher):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "run_shell", "args": {}})


# ---------------------------------------------------------------------------
# Found while extending this campaign's mutation-testing coverage:
# write_file/read_file/list_dir/delete_file/move_file/run_python read
# `args.get(...)` directly rather than through `_action_args()` (which
# memory_write/memory_read/generate_document already use) — a non-Mapping
# `args` let a raw AttributeError leak instead of LocalDispatchError.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "action",
    [
        "write_file", "read_file", "list_dir", "delete_file", "move_file", "run_python",
        "describe_image", "analyze_video", "web_fetch", "schedule_task",
        "unschedule_task", "check_task_exists", "memory_write", "memory_read",
        "generate_document",
    ],
)
def test_non_mapping_args_raises_localdispatcherror_not_raw_attributeerror(dispatcher, action):
    with pytest.raises(LocalDispatchError, match=f"{action} requires args to be a mapping"):
        dispatcher({"action": action, "args": ["not", "a", "mapping"]})


def test_list_dir(dispatcher):
    dispatcher({"action": "write_file", "args": {"path": "a.txt", "content": ""}})
    result = dispatcher({"action": "list_dir", "args": {"path": "."}})
    assert "a.txt" in result["entries"]


def test_list_dir_rejects_non_str_path(dispatcher):
    # Found while extending this campaign's mutation-testing coverage:
    # list_dir was the one file-based action that didn't validate path's
    # type before _confine(), letting a raw AttributeError leak.
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "list_dir", "args": {"path": 123}})


def test_memory_write_read_persists_within_bound_namespace(dispatcher):
    assert dispatcher(
        {
            "action": "memory_write",
            "args": {"namespace": "mission-a", "key": "preference", "value": "tea"},
        }
    ) == {"written": True}
    assert dispatcher(
        {
            "action": "memory_read",
            "args": {"namespace": "mission-a", "key": "preference"},
        }
    ) == {"value": "tea"}
    assert dispatcher(
        {
            "action": "memory_read",
            "args": {"namespace": "mission-a", "key": "missing"},
        }
    ) == {"value": None}


@pytest.mark.parametrize("action", ["memory_read", "memory_write"])
def test_memory_step_cannot_override_construction_bound_namespace(dispatcher, action):
    args = {"namespace": "mission-b", "key": "preference"}
    if action == "memory_write":
        args["value"] = "coffee"

    with pytest.raises(LocalDispatchError, match="construction-bound scope"):
        dispatcher({"action": action, "args": args})


def test_memory_namespace_is_immutable_after_construction(dispatcher):
    with pytest.raises(FrozenInstanceError):
        dispatcher.memory_namespace = "mission-b"


def test_memory_db_path_cannot_equal_governance_db(tmp_path, monkeypatch):
    app = tmp_path / "app"
    workdir = app / "workspace"
    workdir.mkdir(parents=True)
    governance_db = tmp_path / "jarvis_audit.db"
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(governance_db))

    with pytest.raises(ValueError, match="separate from H0 governance"):
        LocalDispatcher(
            workdir=str(workdir),
            app_root=str(app),
            db_path=str(governance_db),
            memory_namespace="mission-a",
        )


@pytest.mark.parametrize(
    "action,args",
    [
        ("memory_write", None),
        ("memory_write", []),
        ("memory_write", {"key": "k", "value": "v"}),
        ("memory_write", {"namespace": "", "key": "k", "value": "v"}),
        ("memory_write", {"namespace": 1, "key": "k", "value": "v"}),
        ("memory_write", {"namespace": "n" * 129, "key": "k", "value": "v"}),
        # Landed from a real mutation-testing pass (C5-FS-1.0 contract
        # review): the six cases below previously used "namespace": "n",
        # which never matches the `dispatcher` fixture's bound
        # memory_namespace="mission-a" — so EVERY one of them was actually
        # being caught by _memory_args's "construction-bound scope"
        # mismatch check (which runs right after namespace validation,
        # before key/value are ever examined), not by the key/value
        # validation each case is supposed to exercise. Confirmed by direct
        # reproduction: disabling _bounded_string's length check entirely
        # did not make any of these 6 cases fail, because the mismatch
        # check caught them anyway for an unrelated reason. Fixed: use the
        # real bound namespace "mission-a" so namespace validation passes
        # and the actual field under test is what gets exercised.
        ("memory_write", {"namespace": "mission-a", "key": "", "value": "v"}),
        ("memory_write", {"namespace": "mission-a", "key": "k" * 513, "value": "v"}),
        ("memory_write", {"namespace": "mission-a", "key": "k"}),
        ("memory_write", {"namespace": "mission-a", "key": "k", "value": 1}),
        ("memory_write", {"namespace": "mission-a", "key": "k", "value": "v" * 65_537}),
        ("memory_read", {"namespace": "mission-a"}),
    ],
)
def test_memory_actions_reject_malformed_or_oversized_input(dispatcher, action, args):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": action, "args": args})


def test_generate_document_returns_only_validated_metadata(dispatcher):
    title = "Integration Evidence"
    lines = ["memory persisted", "governance traversed"]
    expected_pdf = generate_pdf(title, lines)
    object_count, page_count = validate_pdf(expected_pdf)

    result = dispatcher(
        {"action": "generate_document", "args": {"title": title, "lines": lines}}
    )

    assert result == {
        "byte_count": len(expected_pdf),
        "object_count": object_count,
        "page_count": page_count,
        "content_sha256": hashlib.sha256(expected_pdf).hexdigest(),
    }
    assert set(result) == {
        "byte_count",
        "object_count",
        "page_count",
        "content_sha256",
    }
    assert all(not isinstance(value, bytes) for value in result.values())


@pytest.mark.parametrize(
    "args",
    [
        None,
        [],
        {"lines": []},
        {"title": "", "lines": []},
        {"title": 1, "lines": []},
        {"title": "t" * 257, "lines": []},
        {"title": "t"},
        {"title": "t", "lines": ()},
        {"title": "t", "lines": [1]},
        {"title": "t", "lines": ["line"] * 41},
        {"title": "t", "lines": ["x" * 1_001]},
        {"title": "t", "lines": ["x" * 801] * 40},
    ],
)
def test_generate_document_rejects_malformed_or_oversized_input(dispatcher, args):
    with pytest.raises(LocalDispatchError):
        dispatcher({"action": "generate_document", "args": args})
