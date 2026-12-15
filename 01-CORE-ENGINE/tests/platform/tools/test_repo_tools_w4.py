"""JV-ARCH-601 (wave W4): the step-wise repo tools.

Ruling COUNCIL-fix1215-w4 item 3 (repo_list / repo_read, option (a)) and item 4 (repo_apply_patch,
option (b)); design DESIGN-ARCH-601-r2 sections 2.10 and 3.8.

The kernel tests run the real MissionRunner gates on a real Runtime. Nothing here starts a
process. POSIX-only tests (symlink, FIFO, hardlink, descriptor races, modes) skip on Windows: they
are FIXED-UNVERIFIED-ON-LINUX until they run in WSL2 (activation condition, ruling item 6).
"""
import hashlib
import os
import subprocess
import sys
import types
from dataclasses import dataclass

import pytest

from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.mission_runner import MissionRunner, StepStatus
from core.safety import SystemHalted
from jarvis_platform import task_wiring
from jarvis_platform.daemon import procs
from jarvis_platform.sandbox import inflight
from jarvis_platform.tools import _common, repo
from jarvis_platform.tools._common import ToolError
from jarvis_platform.tools.dispatcher import ToolDispatcher, daemon_principal
from jarvis_platform.tools.outcome import CheckedDispatcher
from jarvis_platform.workspace import isolation as iso
from jarvis_platform.workspace import safe_fs
from security.scope_guard import ScopeGuard

KEY = "77"
POSIX = os.name == "posix"
posix_only = pytest.mark.skipif(not POSIX, reason="POSIX-only (FIXED-UNVERIFIED-ON-LINUX: run in WSL2)")
windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows-only")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeKillSwitch:
    def __init__(self):
        self.halted = False
        self.calls = []

    def assert_running(self, context=""):
        self.calls.append(context)
        if self.halted:
            raise SystemHalted("halted (test)")


def activate(root, key=KEY):
    """TEST-ONLY: what isolation.task_scope and the engine's step boundary do for a real task."""
    token = iso._ACTIVE.set(iso.TaskWorkspace(task_id=key, path=str(root), branch="jarvis/night/" + key,
                                              base_commit="0" * 40, original_repo=str(root) + "-orig"))
    procs.set_current_task(key)
    return token


@pytest.fixture
def wt(tmp_path):
    """An active task worktree for task KEY (no step-wise binding yet)."""
    root = tmp_path / "data" / "task_worktrees" / KEY
    root.mkdir(parents=True)
    token = activate(root)
    yield root
    procs.set_current_task(None)
    iso._ACTIVE.reset(token)
    inflight.reset(KEY)


@pytest.fixture
def bound(wt):
    """The step-wise binding, entered the way run_stepwise will enter it."""
    ks = FakeKillSwitch()
    with repo.bound_task(KEY, str(wt), ScopeGuard(repo_root=str(wt)), ks) as b:
        yield types.SimpleNamespace(b=b, buf=b.buffer, ks=ks, root=wt)


def write(root, rel, data):
    p = root.joinpath(*rel.split("/"))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return p


def read1(path, **kw):
    out = repo.repo_read({"paths": [path], **kw})
    return out, out["files"][0]


@pytest.fixture
def no_io(monkeypatch):
    """Fails the test if the repo tools touch the file system at all."""
    def boom(*a, **k):
        raise AssertionError("file-system access attempted")
    monkeypatch.setattr(safe_fs, "open_dir", boom)


@pytest.fixture
def spawn_spy(monkeypatch):
    """Blocks (and records) every way of starting a process."""
    seen = []

    def spy(name):
        def f(*a, **k):
            seen.append(name)
            raise AssertionError("process start attempted: " + name)
        return f

    monkeypatch.setattr(subprocess, "Popen", spy("Popen"))
    monkeypatch.setattr(subprocess, "run", spy("subprocess.run"))
    monkeypatch.setattr(os, "system", spy("os.system"))
    monkeypatch.setattr(procs, "run", spy("procs.run"))
    monkeypatch.setattr(_common, "run_cmd", spy("run_cmd"))
    for name in ("spawnv", "spawnve", "execv", "execve", "startfile", "posix_spawn", "fork"):
        if hasattr(os, name):
            monkeypatch.setattr(os, name, spy("os." + name))
    return seen


def repo_dispatcher():
    return CheckedDispatcher(ToolDispatcher(list(repo.SPECS), principal=daemon_principal()))


@pytest.fixture
def kernel(tmp_path, monkeypatch, b6_binding, wt):
    """A real Runtime (five gates), the repo specs behind the real ToolDispatcher, NO approver,
    and the step-wise binding with the real kill switch."""
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in\n")
    ws = app / "workspace"
    ws.mkdir()
    data = tmp_path / "data"
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"
    b6_binding(data / "jarvis_safety.db", halt_file)  # TEST-ONLY emulated B6 binding
    for name, value in (("JARVIS_HOME", tmp_path), ("JARVIS_APP", app), ("JARVIS_WORKSPACE", ws),
                        ("JARVIS_DATA", data), ("JARVIS_HALT_FILE", halt_file),
                        ("JARVIS_SAFETY_DB", data / "jarvis_safety.db"),
                        ("JARVIS_AUTONOMY_DB", data / "jarvis_autonomy.db"),
                        ("JARVIS_AUDIT_DB", data / "jarvis_audit.db")):
        monkeypatch.setenv(name, str(value))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    rt = Runtime()
    disp = repo_dispatcher()
    count = [0]

    def run(action, args, level=AutonomyLevel.ACT_AND_REPORT, tier=None, dispatcher=None):
        rt.autonomy.set_level(level, by="test-operator", operator=True)
        count[0] += 1
        d = dispatcher or disp
        step = {"step_id": f"t{count[0]:02d}", "action": action, "description": "w4 repo tool",
                "risk_tier": d.tier(action) if tier is None else tier, "args": args}
        runner = MissionRunner(rt, f"mis_w4_{count[0]}", d)   # approver=None
        return runner.run_step(step, 0)

    def rows(cid):
        return rt.audit.conn.execute(
            "SELECT phase, reason, payload_json FROM audit_log WHERE correlation_id=? ORDER BY seq",
            (cid,)).fetchall()

    with repo.bound_task(KEY, str(wt), ScopeGuard(repo_root=str(wt)), rt.kill_switch) as b:
        yield types.SimpleNamespace(rt=rt, disp=disp, run=run, rows=rows, root=wt, b=b,
                                    buf=b.buffer, halt_file=halt_file, ws=ws)


# =========================================================================== item 3: inspection
def test_read_returns_hash_and_buffer_not_audit(kernel):
    secret = "sk-" + "A1b2C3d4" * 3
    body = f"MARKER_TEXT_0451 = 1\nkey = '{secret}'\n".encode()
    write(kernel.root, "pkg/mod.py", body)
    out = kernel.run("repo_read", {"paths": ["pkg/mod.py"]}, level=AutonomyLevel.APPROVE_TO_ACT)
    assert out.status is StepStatus.DISPATCHED, out
    (f,) = out.result["files"]
    assert f["sha256"] == sha(body) and f["size"] == len(body) and f["redacted"] is True
    stored = kernel.rows(out.correlation_id)
    assert [r[0] for r in stored] == ["intent", "authorization", "outcome"]
    everything = repr(stored) + repr(out.result)
    assert sha(body) in stored[-1][2]
    assert "MARKER_TEXT_0451" not in everything and secret not in everything   # no file text
    text = kernel.buf.render(out.result["obs_ref"])
    assert "MARKER_TEXT_0451 = 1" in text and "[REDACTED]" in text and secret not in text
    # tier 0 is still gated: blocked at PROPOSE, nothing dispatched
    low = kernel.run("repo_read", {"paths": ["pkg/mod.py"]}, level=AutonomyLevel.PROPOSE)
    assert low.status is StepStatus.BLOCKED and low.result is None


def test_refuses_without_task_worktree(tmp_path, monkeypatch, no_io):
    ws = tmp_path / "global_ws"
    ws.mkdir()
    (ws / "a.txt").write_text("global workspace file\n")
    monkeypatch.setenv("JARVIS_WORKSPACE", str(ws))
    procs.set_current_task(KEY)
    try:
        assert iso.active_task_root() is None
        with repo.bound_task(KEY, str(ws), ScopeGuard(repo_root=str(ws)), FakeKillSwitch()):
            for call in (lambda: repo.repo_read({"paths": ["a.txt"]}), lambda: repo.repo_list({})):
                with pytest.raises(ToolError, match="no task worktree is active"):
                    call()
    finally:
        procs.set_current_task(None)


def test_repo_tools_refused_without_stepwise_binding(wt, no_io):
    """A one-shot task scope (task_runtime, no step-wise binding): direct dispatch is refused."""
    write(wt, "a.txt", "x\n")
    disp = repo_dispatcher()
    with task_wiring.task_runtime(types.SimpleNamespace(path=str(wt)), KEY):
        for action, args in (("repo_read", {"paths": ["a.txt"]}), ("repo_list", {})):
            with pytest.raises(ToolError, match="repo tools require the step-wise task binding"):
                disp({"action": action, "risk_tier": 0, "args": args})
    assert (wt / "a.txt").read_text() == "x\n"


def test_binding_is_for_the_current_task_only(bound, wt, tmp_path):
    write(wt, "a.txt", "x\n")
    assert read1("a.txt")[1]["sha256"] == sha(b"x\n")
    procs.set_current_task("78")                       # another task became current
    with pytest.raises(ToolError, match="step-wise task binding"):
        repo.repo_read({"paths": ["a.txt"]})
    procs.set_current_task(KEY)
    with pytest.raises(ToolError, match="no nesting"):
        with repo.bound_task(KEY, str(wt), ScopeGuard(repo_root=str(wt)), FakeKillSwitch()):
            pass
    other = tmp_path / "other"
    other.mkdir()
    token = iso._ACTIVE.set(iso.TaskWorkspace(KEY, str(other), "b", "0" * 40, str(other)))
    try:                                               # the active worktree is not the bound one
        with pytest.raises(ToolError, match="bound to another worktree"):
            repo.repo_read({"paths": ["a.txt"]})
    finally:
        iso._ACTIVE.reset(token)


def test_binding_refuses_a_guard_not_rooted_at_the_worktree(wt, tmp_path):
    with pytest.raises(ToolError, match="not rooted at the task worktree"):
        with repo.bound_task(KEY, str(wt), ScopeGuard(repo_root=str(tmp_path)), FakeKillSwitch()):
            pass
    with pytest.raises(ToolError, match="ScopeGuard is required"):
        with repo.bound_task(KEY, str(wt), None, FakeKillSwitch()):
            pass
    with pytest.raises(ToolError, match="kill switch is required"):
        with repo.bound_task(KEY, str(wt), ScopeGuard(repo_root=str(wt)), None):
            pass


def test_halt_is_checked_at_tool_time(bound, no_io):
    bound.ks.halted = True
    with pytest.raises(SystemHalted):
        repo.repo_read({"paths": ["a.txt"]})
    with pytest.raises(SystemHalted):
        repo.repo_list({})
    assert bound.ks.calls == ["repo_read", "repo_list"]


BAD_PATHS = [
    "..", "a/../b", "./a", "a//b", "a/", "", "/etc/passwd", "C:\\x", "C:/x", "\\\\?\\C:\\x",
    "\\\\server\\share\\x", "a\\b", ".git/config", ".GIT/HEAD", "x/.git./y", "x/.git /y", "a:b",
    "a.txt::$DATA", "GIT~1/x", "a\x00b", "a\nb", "a\x1b[31mb", "a\u202eb", "a\u200bb", "a\ud800b",
    "x" * 256, "a/" * 40 + "b", "a" * 1025, "a./b", "a /b", "NUL", "con.txt",
]


@pytest.mark.parametrize("path", BAD_PATHS, ids=[f"bad{i}" for i in range(len(BAD_PATHS))])
def test_path_rules(bound, no_io, path):
    with pytest.raises(ToolError, match="repo_read refused: paths\\[0\\]: path_rule:") as e:
        repo.repo_read({"paths": [path]})
    if path:
        assert path not in str(e.value)                # the offending text is never echoed
    if path:                                           # '' as a prefix means the root
        with pytest.raises(ToolError, match="repo_list refused: prefix: path_rule:"):
            repo.repo_list({"prefix": path})


def test_caps(bound, wt):
    write(wt, "ok.txt", "fine\n")
    write(wt, "big.bin", b"a" * (repo.MAX_FILE_BYTES + 1))
    write(wt, "edge.txt", b"a" * repo.MAX_FILE_BYTES)
    write(wt, "zero.txt", b"abc\x00def\n")
    write(wt, "latin.txt", b"caf\xe9\n")
    write(wt, ".env", "A=1\n")
    write(wt, "keys/id_rsa", "k\n")
    write(wt, "long.txt", "y" * (repo.MAX_LINE_CHARS + 50) + "\nshort\n")
    write(wt, "many.txt", "".join(f"line {i}\n" for i in range(1, 451)))

    def refused(path):
        files = repo.repo_read({"paths": ["ok.txt", path]})["files"]
        assert files[0]["sha256"] == sha(b"fine\n")    # the step stays ok for the other file
        return files[1]

    assert refused("big.bin") == {"path": "big.bin", "refused": "too_large"}
    assert refused("zero.txt")["refused"] == "binary"
    assert refused("latin.txt")["refused"] == "binary"
    assert refused(".env")["refused"] == "secret_name"
    assert refused("keys/id_rsa")["refused"] == "secret_name"
    assert refused("nope.txt") == {"path": "nope.txt", "absent": True}
    assert refused("keys") == {"path": "keys", "refused": "not_a_file"}
    with pytest.raises(ToolError, match="every path was refused \\(secret_name, too_large\\)"):
        repo.repo_read({"paths": ["big.bin", ".env"]})
    # sixth path, 401 lines, bad types, unknown params, duplicates
    for bad in ({"paths": ["ok.txt"] * 6}, {"paths": []}, {"paths": "ok.txt"}, {"paths": [1]},
                {"paths": ["ok.txt"], "max_lines": 401}, {"paths": ["ok.txt"], "max_lines": 0},
                {"paths": ["ok.txt"], "max_lines": True}, {"paths": ["ok.txt"], "start_line": 0},
                {"paths": ["ok.txt"], "workspace": "/"}, {"paths": ["ok.txt", "ok.txt"]}):
        with pytest.raises(ToolError, match="repo_read refused"):
            repo.repo_read(bad)
    for bad in ({"max_entries": 501}, {"max_entries": 0}, {"root": "/"}, {"prefix": 3}):
        with pytest.raises(ToolError, match="repo_list refused"):
            repo.repo_list(bad)
    # 400 lines at most, lines cut at 2,000 characters: both are partial views
    out, f = read1("many.txt")
    assert f["total_lines"] == 450 and f["n_lines"] == 400 and f["partial"] is True
    out, f = read1("long.txt")
    assert f["partial"] is True
    text = bound.buf.render(out["obs_ref"])
    assert "y" * repo.MAX_LINE_CHARS + repo.LINE_CUT_MARK in text and "y" * (repo.MAX_LINE_CHARS + 1) not in text
    assert bound.buf.receipt("long.txt").ranges == ((2, 2),)      # the cut line was not "seen"
    # a file exactly at the cap is read (one over-long line: cut, so partial)
    out, f = read1("edge.txt")
    assert f["size"] == repo.MAX_FILE_BYTES and f["partial"] is True
    # mission budget: 1 MiB of file bytes, then the next read is refused as a whole
    bound.buf.read_bytes = repo.MAX_READ_BYTES - len(b"fine\n")
    assert read1("ok.txt")[1]["size"] == 5
    with pytest.raises(ToolError, match="inspection budget exhausted"):
        repo.repo_read({"paths": ["ok.txt"]})
    bound.buf.walked = repo.MAX_WALK_ENTRIES
    with pytest.raises(ToolError, match="inspection budget exhausted"):
        repo.repo_list({})


def test_step_text_cap_refuses_later_files(bound, wt):
    line = "z" * 1023 + "\n"
    for name in ("a.txt", "b.txt", "c.txt"):
        write(wt, name, line * 60)                     # 60 KiB each: the second file gets the last 4 KiB
    files = repo.repo_read({"paths": ["a.txt", "b.txt", "c.txt"]})["files"]
    assert files[0]["partial"] is False and files[0]["n_lines"] == 60
    assert files[1]["partial"] is True and 0 < files[1]["n_lines"] < 60
    assert files[2] == {"path": "c.txt", "refused": "step_text_cap"}


def test_positive_hash_check(bound, wt):
    body = b"def f():\n    return 1\n"
    write(wt, "src/f.py", body)
    out, f = read1("src/f.py")
    assert f == {"path": "src/f.py", "sha256": sha((wt / "src" / "f.py").read_bytes()),
                 "size": len(body), "total_lines": 2, "start_line": 1, "n_lines": 2,
                 "partial": False, "redacted": False}
    assert out["ok"] is True and out["fs"] == safe_fs.FS_LABEL
    assert ("Windows" in out["fs"]) == (os.name == "nt")          # N7: never presented as POSIX
    assert "content" not in repr(out) and "return 1" not in repr(out)
    assert "2:     return 1" in bound.buf.render(out["obs_ref"])
    empty = write(wt, "empty.txt", b"")
    out, f = read1("empty.txt")
    assert f["sha256"] == sha(b"") and f["total_lines"] == 0 and f["partial"] is False
    assert empty.read_bytes() == b""


def test_listing_is_pruned_sorted_and_metadata_only(bound, wt):
    write(wt, "README.md", "hello\n")
    write(wt, "src/a.py", "a = 1\n")
    write(wt, "src/deep/b.py", "b = 2\n")
    for pruned in (".git/config", "node_modules/x/index.js", "__pycache__/a.pyc", "build/out.txt",
                   ".jarvis_runs/r/log", "_patches/p.diff", "src/.venv/pyvenv.cfg"):
        write(wt, pruned, "PRUNED_CONTENT\n")
    write(wt, ".env.local", "SECRET=1\n")
    write(wt, "src/server.pem", "k\n")
    out = repo.repo_list({})
    assert out["entries"] == [
        {"path": "README.md", "kind": "file", "size": 6},
        {"path": "src", "kind": "dir", "size": 0},
        {"path": "src/a.py", "kind": "file", "size": 6},
        {"path": "src/deep", "kind": "dir", "size": 0},
        {"path": "src/deep/b.py", "kind": "file", "size": 6}]
    assert out["truncated"] is False
    assert out["skipped"] == {"symlink": 0, "special": 0, "denied": 2, "pruned": 7}
    assert "PRUNED_CONTENT" not in repr(out) and ".env" not in repr(out)
    sub = repo.repo_list({"prefix": "src/deep"})
    assert [e["path"] for e in sub["entries"]] == ["src/deep/b.py"]
    with pytest.raises(ToolError, match="prefix: absent"):
        repo.repo_list({"prefix": "nope"})
    with pytest.raises(ToolError, match="prefix: not_a_directory"):
        repo.repo_list({"prefix": "README.md"})
    for pruned in (".git", "src/.git"):
        with pytest.raises(ToolError, match="path_rule:git_internal"):
            repo.repo_list({"prefix": pruned})


def test_no_process_started(bound, wt, spawn_spy):
    write(wt, "src/a.py", "a = 1\n")
    assert repo.repo_list({})["entries"]
    assert read1("src/a.py")[1]["sha256"] == sha(b"a = 1\n")
    assert bound.buf.render("obs-2")
    assert spawn_spy == []


@windows_only
def test_junction_refused_windows(bound, wt, tmp_path):
    import _winapi
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("OUTSIDE_SECRET\n")
    write(wt, "in.txt", "inside\n")
    _winapi.CreateJunction(str(outside), str(wt / "j"))
    assert (wt / "j" / "secret.txt").read_text() == "OUTSIDE_SECRET\n"      # the junction works
    out = repo.repo_list({})
    assert [e["path"] for e in out["entries"]] == ["in.txt"]
    assert out["skipped"]["symlink"] == 1
    files = repo.repo_read({"paths": ["in.txt", "j/secret.txt"]})["files"]
    assert files[1]["path"] == "j/secret.txt" and files[1]["refused"] in ("escapes_worktree", "symlink")
    with pytest.raises(ToolError, match="prefix: (escapes_worktree|symlink)"):
        repo.repo_list({"prefix": "j"})
    # the pinned layer alone (without the containment pre-check) refuses the junction too
    with pytest.raises(safe_fs.FsRefused, match="symlink"):
        safe_fs.read_file(str(wt), ("j", "secret.txt"), 1000)
    with pytest.raises(safe_fs.FsRefused, match="symlink"):
        safe_fs.walk(str(wt), ("j",), max_entries=10, max_walk=10, max_text=1000)
    assert "OUTSIDE_SECRET" not in bound.buf.render("obs-1") + bound.buf.render("obs-2")


@windows_only
def test_hardlink_refused_windows_best_effort(bound, wt, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("OUTSIDE\n")
    os.link(str(outside), str(wt / "link.txt"))
    write(wt, "ok.txt", "fine\n")
    files = repo.repo_read({"paths": ["ok.txt", "link.txt"]})["files"]
    assert files[1] == {"path": "link.txt", "refused": "hardlink"}


@posix_only
def test_symlink_component_refused_posix(bound, wt, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("OUTSIDE_SECRET\n")
    write(wt, "real/in.txt", "inside\n")
    os.symlink(str(outside), str(wt / "ln"))                     # a directory symlink, to outside
    os.symlink("real", str(wt / "inner"))                        # ... and one that stays inside
    os.symlink("real/in.txt", str(wt / "file_ln"))               # a final-component symlink
    out = repo.repo_list({})
    assert [e["path"] for e in out["entries"]] == ["real", "real/in.txt"]
    assert out["skipped"]["symlink"] == 3
    files = repo.repo_read({"paths": ["real/in.txt", "ln/secret.txt", "inner/in.txt", "file_ln"]})["files"]
    assert files[0]["sha256"] == sha(b"inside\n")
    assert files[1]["refused"] == "escapes_worktree"
    assert files[2]["refused"] == "symlink" and files[3]["refused"] == "symlink"
    for comps in (("ln", "secret.txt"), ("inner", "in.txt"), ("file_ln",)):
        with pytest.raises(safe_fs.FsRefused, match="symlink"):  # the pinned no-follow layer alone
            safe_fs.read_file(str(wt), comps, 1000)
    with pytest.raises(ToolError, match="prefix: symlink"):
        repo.repo_list({"prefix": "inner"})


@posix_only
def test_fifo_refused_posix(bound, wt):
    write(wt, "ok.txt", "fine\n")
    os.mkfifo(str(wt / "pipe"))
    out = repo.repo_list({})
    assert [e["path"] for e in out["entries"]] == ["ok.txt"] and out["skipped"]["special"] == 1
    files = repo.repo_read({"paths": ["ok.txt", "pipe"]})["files"]       # must not block
    assert files[1] == {"path": "pipe", "refused": "special"}


@posix_only
def test_hardlink_refused_posix(bound, wt, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("OUTSIDE\n")
    os.link(str(outside), str(wt / "link.txt"))
    write(wt, "ok.txt", "fine\n")
    files = repo.repo_read({"paths": ["ok.txt", "link.txt"]})["files"]
    assert files[1] == {"path": "link.txt", "refused": "hardlink"}


@posix_only
def test_listing_dir_swapped_for_symlink_posix(bound, wt, tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("OUTSIDE_SECRET\n")
    write(wt, "sub/in.txt", "inside\n")
    real_scan = safe_fs._scan
    swapped = []

    def scan_then_swap(d, limit):
        rows = real_scan(d, limit)
        if not swapped:                                   # after the root scan, before the descent
            swapped.append(1)
            os.rename(str(wt / "sub"), str(wt.parent / "moved"))
            os.symlink(str(outside), str(wt / "sub"))
        return rows

    monkeypatch.setattr(safe_fs, "_scan", scan_then_swap)
    out = repo.repo_list({})
    assert out["entries"] == [] and out["skipped"]["symlink"] == 1
    assert "secret" not in repr(out) and "secret" not in bound.buf.render(out["obs_ref"])


@posix_only
def test_listing_name_with_newline_or_ansi_posix(bound, wt):
    write(wt, "ok.txt", "fine\n")
    for name in ("evil\nname.txt", "evil\x1b[31mred.txt", "back\\slash.txt", "co:lon.txt"):
        (wt / name).write_text("x\n")
    os.close(os.open(os.fsencode(str(wt)) + b"/bad\xff.txt", os.O_CREAT | os.O_WRONLY, 0o644))
    out = repo.repo_list({})
    assert [e["path"] for e in out["entries"]] == ["ok.txt"] and out["skipped"]["denied"] == 5
    shown = repr(out) + bound.buf.render(out["obs_ref"])
    assert "evil" not in shown and "slash" not in shown and "lon" not in shown and "bad" not in shown


def test_listing_name_with_bidi_windows(bound, wt):
    """Runs on every OS (NTFS accepts these names without privilege)."""
    write(wt, "ok.txt", "fine\n")
    for name in ("evil\u202etxt.exe", "zero\u200bwidth.txt", "x~1.txt"):
        (wt / name).write_text("x\n")
    out = repo.repo_list({})
    assert [e["path"] for e in out["entries"]] == ["ok.txt"] and out["skipped"]["denied"] == 3
    shown = repr(out) + bound.buf.render(out["obs_ref"])
    assert "evil" not in shown and "zero" not in shown and "\u202e" not in shown and "x~1" not in shown
    # the names exist, so the complete listing gives no "absent" sight of them either
    assert bound.buf.receipt("x~1.txt") is None and bound.buf.receipt("new.txt").kind == "absent"


def test_truncated_flags_reach_observation_and_report(bound, wt):
    for i in range(5):
        write(wt, f"f{i}.txt", "one\ntwo\nthree\n")
    out = repo.repo_list({"max_entries": 2})
    assert out["truncated"] is True and len(out["entries"]) == 2       # what the report reads
    assert "truncated=true" in bound.buf.render(out["obs_ref"])        # what the model reads
    assert bound.buf.receipt("new.txt") is None                        # truncated: no "absent" sight
    full = repo.repo_list({})
    assert full["truncated"] is False and "truncated=false" in bound.buf.render(full["obs_ref"])
    out, f = read1("f0.txt", max_lines=2)
    assert f["partial"] is True and f["n_lines"] == 2 and f["total_lines"] == 3
    text = bound.buf.render(out["obs_ref"])
    assert "lines 1-2 of 3 partial=true" in text and "three" not in text
    # a walk stopped by the per-mission walk budget is truncated too
    bound.buf.walked = repo.MAX_WALK_ENTRIES - 2
    cut = repo.repo_list({})
    assert cut["truncated"] is True and len(cut["entries"]) == 2


# --------------------------------------------------------------------------- receipts (3.2)
def test_receipt_is_recorded_at_render_not_at_tool_time(bound, wt):
    body = b"a\nb\nc\n"
    write(wt, "a.txt", body)
    out, f = read1("a.txt")
    assert bound.buf.receipt("a.txt") is None                   # the tool ran; nothing was shown
    bound.buf.render(out["obs_ref"])
    r = bound.buf.receipt("a.txt")
    assert (r.kind, r.sha256, r.view, r.ranges, r.redacted) == ("content", sha(body), "full", ((1, 3),), False)
    with pytest.raises(ToolError, match="unknown observation"):
        bound.buf.render("obs-999")
    out, _ = read1("missing.txt")
    assert bound.buf.receipt("missing.txt") is None
    assert "missing.txt: absent" in bound.buf.render(out["obs_ref"])
    assert bound.buf.receipt("missing.txt").kind == "absent"


def test_receipt_covers_only_what_the_render_showed(bound, wt):
    write(wt, "big.txt", "".join(f"line number {i:04d}\n" for i in range(1, 301)))
    out, f = read1("big.txt")
    assert f["partial"] is False and f["n_lines"] == 300
    text = bound.buf.render(out["obs_ref"], max_chars=600)       # the loop cut the observation
    assert len(text) <= 600 and text.endswith(repo.RENDER_CUT_MARK)
    r = bound.buf.receipt("big.txt")
    last = r.ranges[0][1]
    assert r.view == "partial" and r.ranges == ((1, last),) and 1 < last < 300
    assert f"{last}: line number {last:04d}" in text and f"line number {last + 1:04d}" not in text
    # a window is a partial view even when it happens to cover the file; two windows add up
    write(wt, "w.txt", "1\n2\n3\n4\n")
    out, f = read1("w.txt", start_line=3, max_lines=2)
    bound.buf.render(out["obs_ref"])
    assert bound.buf.receipt("w.txt").ranges == ((3, 4),)
    out, f = read1("w.txt", max_lines=2)
    bound.buf.render(out["obs_ref"])
    r = bound.buf.receipt("w.txt")
    assert r.view == "partial" and r.ranges == ((1, 4),)
    # a new version of the file replaces the receipt
    write(wt, "w.txt", "1\n2\n")
    out, f = read1("w.txt")
    bound.buf.render(out["obs_ref"])
    r = bound.buf.receipt("w.txt")
    assert r.view == "full" and r.ranges == ((1, 2),) and r.sha256 == sha(b"1\n2\n")


def test_redacted_lines_are_not_seen(bound, wt):
    token = "ghp_" + "a1B2" * 6
    write(wt, "cfg.py", f"A = 1\nGH = '{token}'\nB = 2\n")
    out, f = read1("cfg.py")
    assert f["redacted"] is True and f["partial"] is True
    text = bound.buf.render(out["obs_ref"])
    assert token not in text and "redacted=true" in text
    r = bound.buf.receipt("cfg.py")
    assert r.redacted is True and r.view == "partial" and r.ranges == ((1, 1), (3, 3))


# --------------------------------------------------------------------------- in-flight (2.7)
@dataclass(frozen=True)
class FakeResult:
    timed_out: bool = False
    ok: bool = True
    returncode: int = 0


class InsideRunner:
    """TEST-ONLY sandbox runner double: calls the repo tools from inside run(), as a tool racing
    a live container would."""

    def __init__(self, calls, result=None, raises=None):
        self.calls, self.result, self.raises, self.seen = calls, result or FakeResult(), raises, []

    def run(self, argv, **kw):
        self.seen.append(inflight.state(KEY))
        for call in self.calls:
            with pytest.raises(ToolError, match="a sandbox run of this task is in flight"):
                call()
        if self.raises:
            raise self.raises
        return self.result


def test_refused_while_task_container_running(bound, wt, no_io):
    calls = [lambda: repo.repo_read({"paths": ["a.txt"]}), lambda: repo.repo_list({})]
    runner = InsideRunner(calls)
    res = inflight.run_tracked(KEY, lambda: runner.run(["pytest"]))
    assert res.timed_out is False and runner.seen == [{"count": 1, "unknown": False}]
    assert inflight.state(KEY) == {"count": 0, "unknown": False} and inflight.blocked(KEY) == ""
    # nested runs: still refused until the last one ends
    with inflight.track(KEY) as outer:
        inflight.run_tracked(KEY, lambda: runner.run(["pytest"]))
        assert inflight.state(KEY)["count"] == 1 and inflight.blocked(KEY)
        outer.done(FakeResult())
    assert inflight.blocked(KEY) == ""
    # another task's run does not block this one; a run without a task id blocks every task
    with inflight.track("other-task") as t:
        assert inflight.blocked(KEY) == ""
        t.done(FakeResult())
    with inflight.track(None) as t:
        assert inflight.blocked(KEY)
        t.done(FakeResult())
    inflight.reset(None)


def test_refused_after_unconfirmed_cleanup(wt, monkeypatch):
    write(wt, "a.txt", "x\n")
    guard, ks = ScopeGuard(repo_root=str(wt)), FakeKillSwitch()

    def blocked_now():
        for call in (lambda: repo.repo_read({"paths": ["a.txt"]}), lambda: repo.repo_list({})):
            with pytest.raises(ToolError, match="container state unknown"):
                call()

    for kind in ("timeout", "exception", "no result reported", "timed_out missing"):
        with repo.bound_task(KEY, str(wt), guard, ks):
            assert read1("a.txt")[1]["size"] == 2
            if kind == "timeout":
                inflight.run_tracked(KEY, lambda: FakeResult(timed_out=True))
            elif kind == "exception":
                with pytest.raises(RuntimeError):
                    inflight.run_tracked(KEY, lambda: (_ for _ in ()).throw(RuntimeError("engine died")))
            elif kind == "no result reported":
                with inflight.track(KEY):
                    pass
            else:
                inflight.run_tracked(KEY, lambda: object())
            assert inflight.state(KEY) == {"count": 0, "unknown": True}, kind
            blocked_now()
            inflight.run_tracked(KEY, lambda: FakeResult())      # a later clean run does not clear it
            blocked_now()
        # the scope closed: `unknown` is forgotten (R2-N4: the bound_task exit)
        assert inflight.state(KEY) == {"count": 0, "unknown": False}, kind
    with inflight.track(KEY):
        assert inflight.reset(KEY) is False                      # never while a run is in flight


def test_inflight_tracker_unavailable_refuses(bound, no_io, monkeypatch):
    monkeypatch.setattr(repo, "_inflight_mod", None)
    monkeypatch.setitem(sys.modules, "jarvis_platform.sandbox.inflight", None)
    with pytest.raises(ToolError, match="in-flight sandbox tracker is unavailable"):
        repo.repo_read({"paths": ["a.txt"]})
