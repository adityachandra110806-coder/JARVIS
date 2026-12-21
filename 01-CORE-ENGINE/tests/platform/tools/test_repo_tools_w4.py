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
from jarvis_platform import task_scope_guard, task_wiring
from jarvis_platform.daemon import procs
from jarvis_platform.mission import gates
from jarvis_platform.sandbox import inflight
from jarvis_platform.tools import _common, repo
from jarvis_platform.tools._common import ToolError
from jarvis_platform.tools.dispatcher import ToolDispatcher, daemon_principal
from jarvis_platform.tools.outcome import CheckedDispatcher
from jarvis_platform.workspace import isolation as iso
from jarvis_platform.workspace import safe_fs, udiff
from security import path_containment as pc
from security.scope_guard import ScopeGuard, ScopeViolation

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


class SpyGuard:
    """TEST-ONLY: records every check_path call, then asks the real guard it wraps."""

    def __init__(self, inner):
        self.inner, self.repo_root = inner, inner.repo_root
        self.calls, self.deny, self.on_call = [], False, None

    def check_path(self, path, operation="write"):
        self.calls.append((path, operation))
        if self.on_call:
            self.on_call(path)
        if self.deny:
            raise ScopeViolation("scope_violation: write to a test-protected path is unconditionally denied")
        return self.inner.check_path(path, operation)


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
    ks, guard = FakeKillSwitch(), SpyGuard(ScopeGuard(repo_root=str(wt)))
    with repo.bound_task(KEY, str(wt), guard, ks) as b:
        yield types.SimpleNamespace(b=b, buf=b.buffer, ks=ks, root=wt, guard=guard)


def write(root, rel, data):
    p = root.joinpath(*rel.split("/"))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return p


DIFF_A = "--- a/src/a.py\n+++ b/src/a.py\n@@ -1 +1 @@\n-a = 1\n+a = 2\n"


def see(buf, path, **kw):
    """repo_read + render: the model is shown the file. Returns the file's result entry."""
    out = repo.repo_read({"paths": [path], **kw})
    buf.render(out["obs_ref"])
    return out["files"][0]


def no_temp_left(root):
    return not [n for _d, _s, names in os.walk(str(root)) for n in names
                if n.startswith(safe_fs.TEMP_PREFIX)]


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


def legacy_runtime(tmp_path, monkeypatch, b6_binding):
    """A real legacy-mode Runtime on a disposable layout (data dir may already exist)."""
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in\n")
    ws = app / "workspace"
    ws.mkdir()
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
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
    rt.test_halt_file, rt.test_app = halt_file, app
    return rt


@pytest.fixture
def kernel(tmp_path, monkeypatch, b6_binding, wt):
    """A real Runtime (five gates), the repo specs behind the real ToolDispatcher, NO approver,
    and the step-wise binding with the real kill switch and the real task ScopeGuard (spied)."""
    rt = legacy_runtime(tmp_path, monkeypatch, b6_binding)
    disp = repo_dispatcher()
    count = [0]
    steps = []

    def run(action, args, level=AutonomyLevel.ACT_AND_REPORT, tier=None, dispatcher=None):
        rt.autonomy.set_level(level, by="test-operator", operator=True)
        count[0] += 1
        d = dispatcher or disp
        step = {"step_id": f"t{count[0]:02d}", "action": action, "description": "w4 repo tool",
                "risk_tier": d.tier(action) if tier is None else tier, "args": args}
        steps.append(step)
        runner = MissionRunner(rt, f"mis_w4_{count[0]}", d)   # approver=None
        return runner.run_step(step, 0)

    def rows(cid):
        return rt.audit.conn.execute(
            "SELECT phase, reason, payload_json FROM audit_log WHERE correlation_id=? ORDER BY seq",
            (cid,)).fetchall()

    guard = SpyGuard(task_scope_guard.build(rt, str(wt)))
    with repo.bound_task(KEY, str(wt), guard, rt.kill_switch) as b:
        yield types.SimpleNamespace(rt=rt, disp=disp, run=run, rows=rows, root=wt, b=b,
                                    buf=b.buffer, guard=guard, steps=steps)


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
        for action, args in (("repo_read", {"paths": ["a.txt"]}), ("repo_list", {}),
                             ("repo_apply_patch", {"path": "a.txt", "mode": "write", "content": "y\n",
                                                   "expected_sha256": sha(b"x\n")})):
            with pytest.raises(ToolError, match="repo tools require the step-wise task binding"):
                disp({"action": action, "risk_tier": 2, "args": args})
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
    assert bound.buf.render("obs-2") and bound.buf.render("obs-1")
    out = repo.repo_apply_patch({"path": "src/a.py", "mode": "patch", "patch": DIFF_A,
                                 "expected_sha256": sha(b"a = 1\n")})
    assert out["ok"] is True and (wt / "src" / "a.py").read_bytes() == b"a = 2\n"
    created = repo.repo_apply_patch({"path": "src/new.py", "mode": "write", "content": "n = 0\n",
                                     "expected_sha256": "absent"})
    assert created["sha256_after"] == sha(b"n = 0\n")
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
    calls = [lambda: repo.repo_read({"paths": ["a.txt"]}), lambda: repo.repo_list({}),
             lambda: repo.repo_apply_patch({"path": "a.txt", "mode": "write", "content": "y\n",
                                            "expected_sha256": "absent"})]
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
        for call in (lambda: repo.repo_read({"paths": ["a.txt"]}), lambda: repo.repo_list({}),
                     lambda: repo.repo_apply_patch({"path": "a.txt", "mode": "write", "content": "y\n",
                                                    "expected_sha256": sha(b"x\n")})):
            with pytest.raises(ToolError, match="container state unknown"):
                call()
        assert (wt / "a.txt").read_bytes() == b"x\n"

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


# =========================================================================== item 4: the edit tool
F_OLD = b"a = 1\nb = 2\nc = 3\n"
F_NEW = b"a = 1\nb = 20\nc = 3\n"
F_DIFF = "--- a/src/f.py\n+++ b/src/f.py\n@@ -1,3 +1,3 @@\n a = 1\n-b = 2\n+b = 20\n c = 3\n"


def patch_args(path="src/f.py", patch=F_DIFF, expected=None, **extra):
    return {"path": path, "mode": "patch", "patch": patch,
            "expected_sha256": sha(F_OLD) if expected is None else expected, **extra}


def write_args(path, content, expected):
    return {"path": path, "mode": "write", "content": content, "expected_sha256": expected}


def refused(match, args, exc=ToolError):
    with pytest.raises(exc, match=match):
        repo.repo_apply_patch(args)


def test_patch_requires_seen_hash(bound, wt):
    p = write(wt, "src/f.py", F_OLD)
    assert see(bound.buf, "src/f.py")["sha256"] == sha(F_OLD)
    refused("expected_sha256 is not the version", patch_args(expected=sha(b"something else")))
    refused("expected_sha256 must be a sha256", patch_args(expected="ABC"))
    refused("expected_sha256 must be a sha256", patch_args(expected=sha(F_OLD).upper()))
    assert p.read_bytes() == F_OLD and no_temp_left(wt)
    # negative: with the hash repo_read showed, the edit applies
    out = repo.repo_apply_patch(patch_args())
    assert p.read_bytes() == F_NEW
    assert out == {"ok": True, "path": "src/f.py", "sha256_before": sha(F_OLD),
                   "sha256_after": sha(p.read_bytes()), "bytes_before": len(F_OLD),
                   "bytes_after": len(F_NEW), "hunks": 1, "mode_bits": out["mode_bits"],
                   "fs": safe_fs.FS_LABEL}
    assert "b = 20" not in repr(out) and no_temp_left(wt)       # no content in the result
    assert bound.buf.written_paths() == ["src/f.py"]


def test_unobserved_correct_hash_refused(bound, wt):
    """The correct current hash, learned some other way (say, printed by a test run), is not a
    sight of the file."""
    p = write(wt, "src/f.py", F_OLD)
    refused("no receipt", patch_args())
    refused("no receipt", write_args("src/f.py", "x = 0\n", sha(F_OLD)))
    out, f = read1("src/f.py")                                  # the tool ran; nothing rendered
    assert f["sha256"] == sha(F_OLD)
    refused("no receipt", patch_args())
    assert p.read_bytes() == F_OLD and bound.buf.written_paths() == []


def test_obs_ref_from_model_ignored(bound, wt):
    p = write(wt, "src/f.py", F_OLD)
    out, _ = read1("src/f.py")                                  # a real, unrendered buffer entry
    refused("no receipt", patch_args(obs_ref=out["obs_ref"]))
    refused("no receipt", write_args("src/f.py", "x\n", sha(F_OLD)) | {"obs_ref": out["obs_ref"]})
    assert p.read_bytes() == F_OLD
    refused("unsupported params", patch_args(receipt="full"))


def test_partial_view_then_write_refused(bound, wt):
    body = "".join(f"line {i}\n" for i in range(1, 31)).encode()
    p = write(wt, "big.py", body)
    f = see(bound.buf, "big.py", max_lines=10)
    assert f["partial"] is True and f["sha256"] == sha(body)
    refused("partial or redacted view cannot authorise whole-file replacement",
            write_args("big.py", "replaced\n", sha(body)))
    assert p.read_bytes() == body
    outside = "--- a/big.py\n+++ b/big.py\n@@ -15 +15 @@\n-line 15\n+LINE 15\n"
    refused("a hunk touches lines that were not shown", patch_args("big.py", outside, sha(body)))
    edge = "--- a/big.py\n+++ b/big.py\n@@ -10,2 +10,2 @@\n line 10\n-line 11\n+LINE 11\n"
    refused("a hunk touches lines that were not shown", patch_args("big.py", edge, sha(body)))
    insert = "--- a/big.py\n+++ b/big.py\n@@ -10,0 +11 @@\n+inserted\n"      # needs line 11 too
    refused("a hunk touches lines that were not shown", patch_args("big.py", insert, sha(body)))
    assert p.read_bytes() == body
    # negative: hunks inside lines 1-10 succeed
    inside = "--- a/big.py\n+++ b/big.py\n@@ -2,2 +2,2 @@\n line 2\n-line 3\n+LINE 3\n@@ -9 +9 @@\n-line 9\n+LINE 9\n"
    out = repo.repo_apply_patch(patch_args("big.py", inside, sha(body)))
    assert out["hunks"] == 2 and p.read_bytes() == body.replace(b"line 3\n", b"LINE 3\n").replace(b"line 9\n", b"LINE 9\n")


def test_redacted_view_then_write_refused(bound, wt):
    secret = "sk-" + "Zz9Yy8Xx" * 3
    body = f"NAME = 'x'\nKEY = '{secret}'\nEND = 1\n".encode()
    p = write(wt, "settings.py", body)
    f = see(bound.buf, "settings.py")
    assert f["redacted"] is True
    refused("partial or redacted view", write_args("settings.py", "NAME = 'y'\n", sha(body)))
    on_secret = "--- a/settings.py\n+++ b/settings.py\n@@ -2 +2 @@\n-KEY = '[REDACTED]'\n+KEY = ''\n"
    refused("patch: hunk 1 does not match", patch_args("settings.py", on_secret, sha(body)))
    real_line = f"--- a/settings.py\n+++ b/settings.py\n@@ -2 +2 @@\n-KEY = '{secret}'\n+KEY = ''\n"
    refused("lines that were not shown", patch_args("settings.py", real_line, sha(body)))
    assert p.read_bytes() == body and secret.encode() in p.read_bytes()      # the secret is intact
    clean = "--- a/settings.py\n+++ b/settings.py\n@@ -3 +3 @@\n-END = 1\n+END = 2\n"
    repo.repo_apply_patch(patch_args("settings.py", clean, sha(body)))
    assert p.read_bytes() == body.replace(b"END = 1", b"END = 2")


def test_patch_after_full_view_succeeds(bound, wt):
    body = "".join(f"row {i}\n" for i in range(1, 21)).encode()
    p = write(wt, "t.txt", body)
    f = see(bound.buf, "t.txt")
    assert f["partial"] is False and bound.buf.receipt("t.txt").view == "full"
    diff = ("diff --git a/t.txt b/t.txt\nindex 1111111..2222222 100644\n--- a/t.txt\n+++ b/t.txt\n"
            "@@ -1,2 +1,3 @@\n+head\n row 1\n row 2\n@@ -10,2 +11 @@\n-row 10\n row 11\n"
            "@@ -20 +20,2 @@ section\n row 20\n+tail\n")
    out = repo.repo_apply_patch(patch_args("t.txt", diff, sha(body)))
    want = ("head\n" + "".join(f"row {i}\n" for i in range(1, 21) if i != 10) + "tail\n").encode()
    assert p.read_bytes() == want and out["hunks"] == 3 and out["sha256_after"] == sha(want)
    # whole-file replacement after a fresh full view
    f = see(bound.buf, "t.txt")
    out = repo.repo_apply_patch(write_args("t.txt", "new body\n", f["sha256"]))
    assert p.read_bytes() == b"new body\n" and out["hunks"] == 0 and out["bytes_before"] == len(want)


def test_receipt_invalidated_by_write(bound, wt):
    p = write(wt, "src/f.py", F_OLD)
    see(bound.buf, "src/f.py")
    out = repo.repo_apply_patch(patch_args())
    assert bound.buf.receipt("src/f.py") is None
    again = "--- a/src/f.py\n+++ b/src/f.py\n@@ -1 +1 @@\n-a = 1\n+a = 10\n"
    refused("no receipt", patch_args(patch=again, expected=out["sha256_after"]))
    refused("no receipt", patch_args(patch=again))
    assert p.read_bytes() == F_NEW
    see(bound.buf, "src/f.py")                                  # a fresh read costs a step
    repo.repo_apply_patch(patch_args(patch=again, expected=out["sha256_after"]))
    assert p.read_bytes() == b"a = 10\nb = 20\nc = 3\n"


def test_stale_receipt_refused_when_something_else_changed_the_file(bound, wt):
    p = write(wt, "src/f.py", F_OLD)
    see(bound.buf, "src/f.py")
    p.write_bytes(b"a = 1\nb = 2\nc = 3\nd = 4\n")               # e.g. a test run in the container
    refused("stale receipt", patch_args())
    refused("stale receipt", write_args("src/f.py", "x\n", sha(F_OLD)))
    refused("expected_sha256 is not the version", patch_args(expected=sha(p.read_bytes())))
    assert p.read_bytes() == b"a = 1\nb = 2\nc = 3\nd = 4\n"
    p.unlink()
    refused("the file does not exist", patch_args())


def test_absent_requires_absent_receipt(bound, wt):
    (wt / "pkg").mkdir()
    refused("no receipt", write_args("pkg/new.py", "x = 1\n", "absent"))
    assert not (wt / "pkg" / "new.py").exists()
    write(wt, "pkg/there.py", "t = 1\n")
    see(bound.buf, "pkg/there.py")
    refused("no 'absent' receipt", write_args("pkg/there.py", "x = 1\n", "absent"))
    refused("a patch needs an existing file", patch_args("pkg/new.py", F_DIFF, "absent"))
    # (a) an `absent` repo_read entry, once rendered
    assert see(bound.buf, "pkg/new.py") == {"path": "pkg/new.py", "absent": True}
    refused("the file does not exist", write_args("pkg/new.py", "x = 1\n", sha(b"")))
    out = repo.repo_apply_patch(write_args("pkg/new.py", "x = 1\n", "absent"))
    assert (wt / "pkg" / "new.py").read_bytes() == b"x = 1\n"
    assert out["sha256_before"] is None and out["bytes_before"] is None and out["hunks"] == 0
    assert out["mode_bits"] == "0644" and no_temp_left(wt)
    refused("no receipt", write_args("pkg/new.py", "x = 2\n", "absent"))      # invalidated
    # (b) a complete, rendered listing of the parent that did not contain the name
    listing = repo.repo_list({"prefix": "pkg"})
    refused("no receipt", write_args("pkg/other.py", "o = 1\n", "absent"))    # not rendered yet
    bound.buf.render(listing["obs_ref"])
    repo.repo_apply_patch(write_args("pkg/other.py", "o = 1\n", "absent"))
    assert (wt / "pkg" / "other.py").read_bytes() == b"o = 1\n"
    refused("no receipt", write_args("pkg/new.py", "x = 3\n", "absent"))      # listed as present
    refused("no receipt", write_args("pkg/other.py", "o = 2\n", "absent"))    # just written
    refused("no receipt", write_args("docs/readme.md", "d\n", "absent"))      # parent never listed
    # the name appeared after it was shown as absent: never overwritten
    assert see(bound.buf, "pkg/late.py") == {"path": "pkg/late.py", "absent": True}
    write(wt, "pkg/late.py", "INJECTED\n")
    refused("refused: exists", write_args("pkg/late.py", "mine\n", "absent"))
    assert (wt / "pkg" / "late.py").read_bytes() == b"INJECTED\n"
    # parents must already exist
    assert see(bound.buf, "nodir/x.py") == {"path": "nodir/x.py", "absent": True}
    refused("refused: absent", write_args("nodir/x.py", "x\n", "absent"))
    assert not (wt / "nodir").exists()


def test_target_appearing_during_creation_refused(bound, wt, monkeypatch):
    see(bound.buf, "new.txt")
    real = safe_fs._write_temp
    hooked = []

    def write_temp_then_inject(d, data, mode):
        name = real(d, data, mode)                 # after the absent check, before the install
        (wt / "new.txt").write_bytes(b"INJECTED\n")
        hooked.append(name)
        return name

    monkeypatch.setattr(safe_fs, "_write_temp", write_temp_then_inject)
    refused("refused: exists", write_args("new.txt", "mine\n", "absent"))
    assert hooked and (wt / "new.txt").read_bytes() == b"INJECTED\n"          # untouched
    assert no_temp_left(wt) and bound.buf.written_paths() == []


def test_target_changed_before_replace_refused(bound, wt, monkeypatch):
    p = write(wt, "src/f.py", F_OLD)
    real = safe_fs._write_temp
    for how in ("replaced by another file", "rewritten in place"):
        p.write_bytes(F_OLD)
        see(bound.buf, "src/f.py")

        def write_temp_then_change(d, data, mode, how=how):
            name = real(d, data, mode)             # after the hash check, before the replace
            if how == "replaced by another file":
                os.remove(str(p))
            p.write_bytes(b"CHANGED BY SOMEONE ELSE\n")
            return name

        monkeypatch.setattr(safe_fs, "_write_temp", write_temp_then_change)
        refused("refused: changed", patch_args())
        monkeypatch.setattr(safe_fs, "_write_temp", real)
        assert p.read_bytes() == b"CHANGED BY SOMEONE ELSE\n" and no_temp_left(wt), how


@posix_only
def test_atomic_replace_never_follows_final_symlink_posix(bound, wt, tmp_path, monkeypatch):
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"OUTSIDE\n")
    p = write(wt, "src/f.py", F_OLD)
    see(bound.buf, "src/f.py")
    real = safe_fs._write_temp

    def write_temp_then_symlink(d, data, mode):
        name = real(d, data, mode)
        os.remove(str(p))
        os.symlink(str(outside), str(p))           # the final name now points outside
        return name

    monkeypatch.setattr(safe_fs, "_write_temp", write_temp_then_symlink)
    refused("refused: changed", patch_args())
    monkeypatch.setattr(safe_fs, "_write_temp", real)
    assert outside.read_bytes() == b"OUTSIDE\n" and os.path.islink(str(p)) and no_temp_left(wt)
    # a final symlink that is there from the start is refused at the read
    bound.buf._receipts["src/f.py"] = repo.Receipt(kind="content", sha256=sha(b"OUTSIDE\n"), view="full")
    refused("(symlink|escapes_worktree)", write_args("src/f.py", "x\n", sha(b"OUTSIDE\n")))
    assert outside.read_bytes() == b"OUTSIDE\n"
    os.remove(str(p))
    os.symlink("g.py", str(p))                     # ... also when it points inside the worktree
    write(wt, "src/g.py", F_OLD)
    bound.buf._receipts["src/f.py"] = repo.Receipt(kind="content", sha256=sha(F_OLD), view="full")
    refused("refused: symlink", write_args("src/f.py", "x\n", sha(F_OLD)))
    assert (wt / "src" / "g.py").read_bytes() == F_OLD
    # a dangling symlink is not "absent"
    os.symlink("nowhere", str(wt / "dangling"))
    bound.buf._receipts["dangling"] = repo.Receipt(kind="absent")
    refused("refused: exists", write_args("dangling", "x\n", "absent"))
    assert not (wt / "nowhere").exists()


@posix_only
def test_existing_mode_preserved(bound, wt):
    old_umask = os.umask(0o077)                    # the umask must not change the result
    try:
        for start, want in ((0o755, "0755"), (0o600, "0600"), (0o4755, "0755"), (0o2775, "0775")):
            p = write(wt, "run.sh", b"#!/bin/sh\necho 1\n")
            os.chmod(str(p), start)
            f = see(bound.buf, "run.sh")
            out = repo.repo_apply_patch(write_args("run.sh", "#!/bin/sh\necho 2\n", f["sha256"]))
            assert out["mode_bits"] == want and oct(os.stat(str(p)).st_mode & 0o7777) == oct(int(want, 8))
        see(bound.buf, "fresh.txt")
        out = repo.repo_apply_patch(write_args("fresh.txt", "n\n", "absent"))
        assert out["mode_bits"] == "0644" and os.stat(str(wt / "fresh.txt")).st_mode & 0o7777 == 0o644
    finally:
        os.umask(old_umask)


def test_refuses_gitattributes_gitmodules_and_git_dir(bound, wt):
    (wt / "sub" / "deep").mkdir(parents=True)
    bound.buf.render(repo.repo_list({})["obs_ref"])            # absent receipts for every name
    for path in (".gitattributes", "sub/.gitattributes", "sub/deep/.gitmodules", ".gitmodules",
                 "sub/.GitAttributes", ".gitignore", ".gitconfig", ".GITIGNORE", ".git-credentials"):
        refused("git control files are not editable", write_args(path, "* text=auto\n", "absent"))
    for path in (".git/config", "sub/.git/hooks/pre-commit", ".GIT/HEAD", "sub/.git./x"):
        refused("path: path_rule:git_internal", write_args(path, "x\n", "absent"))
    for path in (".env", "sub/id_rsa", "sub/server.pem"):
        refused("refused: secret_name", write_args(path, "x\n", "absent"))
    assert [n for _d, _s, names in os.walk(str(wt)) for n in names] == []    # nothing was created
    assert bound.guard.calls == []                              # refused before any scope check
    # negative: an ordinary dotfile below the top level, and .gitignore at depth, are plain files
    repo.repo_apply_patch(write_args("sub/.gitignore", "*.pyc\n", "absent"))
    assert (wt / "sub" / ".gitignore").read_bytes() == b"*.pyc\n"


def test_patch_caps_and_argument_rules(bound, wt):
    p = write(wt, "src/f.py", F_OLD)
    see(bound.buf, "src/f.py")
    h = sha(F_OLD)
    big_patch = F_DIFF + "+" + "x" * repo.MAX_PATCH_BYTES + "\n"
    for match, args in (
            ("patch is larger than 16384 bytes", patch_args(patch=big_patch)),
            ("content is larger than 32768 bytes", write_args("src/f.py", "x" * (repo.MAX_CONTENT_BYTES + 1), h)),
            ("mode must be 'patch' or 'write'", {**patch_args(), "mode": "append"}),
            ("mode must be 'patch' or 'write'", {**patch_args(), "mode": ["write"]}),
            ("mode 'patch' takes no content", {**patch_args(), "content": "x"}),
            ("mode 'write' takes no patch", {**write_args("src/f.py", "x", h), "patch": F_DIFF}),
            ("patch must be a string", {**patch_args(), "patch": ""}),
            ("content must be a string", {"path": "src/f.py", "mode": "write", "expected_sha256": h}),
            ("content holds a NUL byte", write_args("src/f.py", "a\x00b", h)),
            ("expected_sha256 must be", {"path": "src/f.py", "mode": "write", "content": "x"}),
            ("path: path_rule:dot_component", patch_args(path="src/../src/f.py")),
            ("path: path_rule:absolute", patch_args(path="/etc/passwd")),
            ("unsupported params", {**patch_args(), "workspace": "/"}),
            ("params must be a dict", [])):
        refused(match, args)
    assert p.read_bytes() == F_OLD
    # per-mission caps: 20 distinct files, 512 KiB in all
    bound.buf._written = {f"gen/{i}.py": f"gen/{i}.py" for i in range(repo.MAX_WRITE_FILES)}
    refused("more than 20 files edited in this mission", patch_args())
    bound.buf._written["src/f.py"] = "src/f.py"                 # an already-edited file still may
    bound.buf.written_bytes = repo.MAX_WRITE_BYTES - len(F_NEW) + 1
    refused("more than 524288 bytes written in this mission", patch_args())
    assert p.read_bytes() == F_OLD and no_temp_left(wt)
    bound.buf.written_bytes -= 1
    repo.repo_apply_patch(patch_args())
    assert p.read_bytes() == F_NEW and bound.buf.written_bytes == repo.MAX_WRITE_BYTES
    # a result over the per-file cap is refused (the file must stay readable)
    line = "y" * 99 + "\n"
    write(wt, "grow.txt", line * 2600)                          # 260,000 bytes
    bound.buf.written_bytes = 0
    f = see(bound.buf, "grow.txt", start_line=1, max_lines=5)
    grow = "--- a/grow.txt\n+++ b/grow.txt\n@@ -1 +1,40 @@\n " + line + ("+" + line) * 39
    refused("the result is larger than 262144 bytes", patch_args("grow.txt", grow, f["sha256"]))


def test_patch_halt_rechecked_at_use_time(bound, wt):
    p = write(wt, "src/f.py", F_OLD)
    see(bound.buf, "src/f.py")
    bound.ks.halted = True
    refused("halted", patch_args(), exc=SystemHalted)
    assert p.read_bytes() == F_OLD and bound.guard.calls == []

    class HaltsLater(FakeKillSwitch):               # HALT arrives after the first check
        def assert_running(self, context=""):
            self.calls.append(context)
            if len(self.calls) >= 2:
                raise SystemHalted("halted (test)")

    bound.b.kill_switch = late = HaltsLater()
    refused("halted", patch_args(), exc=SystemHalted)
    assert late.calls == ["repo_apply_patch"] * 2 and p.read_bytes() == F_OLD and no_temp_left(wt)


@windows_only
def test_patch_through_junction_refused_windows(bound, wt, tmp_path):
    import _winapi
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "f.py").write_bytes(F_OLD)
    _winapi.CreateJunction(str(outside), str(wt / "j"))
    bound.buf._receipts["j/f.py"] = repo.Receipt(kind="content", sha256=sha(F_OLD), view="full")
    bound.buf._receipts["j/new.py"] = repo.Receipt(kind="absent")
    refused("path: escapes_worktree", write_args("j/f.py", "x\n", sha(F_OLD)))
    refused("path: escapes_worktree", write_args("j/new.py", "x\n", "absent"))
    # the pinned layer alone refuses the junction parent as well
    with pytest.raises(safe_fs.FsRefused, match="symlink"):
        safe_fs.Target(str(wt), ("j", "new.py"))
    assert (outside / "f.py").read_bytes() == F_OLD and os.listdir(str(outside)) == ["f.py"]


# --------------------------------------------------------------------------- kernel path (3.4, 3.6)
def test_patch_audited_before_effect(kernel):
    p = write(kernel.root, "src/f.py", F_OLD)
    see(kernel.buf, "src/f.py")
    at_dispatch = []

    class SpyDispatcher:
        actions = kernel.disp.actions

        def tier(self, action):
            return kernel.disp.tier(action)

        def __call__(self, step):
            rows = kernel.rt.audit.conn.execute(
                "SELECT phase, payload_json FROM audit_log ORDER BY seq").fetchall()
            at_dispatch.append((rows, p.read_bytes(), p.stat().st_mtime_ns))
            return kernel.disp(step)

    # tier 2 is not lowered: BLOCKED below ACT_AND_REPORT, nothing dispatched, nothing written
    low = kernel.run("repo_apply_patch", patch_args(), level=AutonomyLevel.APPROVE_TO_ACT,
                     dispatcher=SpyDispatcher())
    assert low.status is StepStatus.BLOCKED and at_dispatch == [] and p.read_bytes() == F_OLD
    mtime = p.stat().st_mtime_ns
    out = kernel.run("repo_apply_patch", patch_args(), dispatcher=SpyDispatcher())
    assert out.status is StepStatus.DISPATCHED, out
    (rows, bytes_then, mtime_then), = at_dispatch
    assert [r[0] for r in rows][-2:] == ["intent", "authorization"]           # written BEFORE
    assert "+b = 20" in rows[-2][1] and sha(F_OLD) in rows[-2][1]             # the exact patch text
    assert bytes_then == F_OLD and mtime_then == mtime                        # ... the effect
    assert p.read_bytes() == F_NEW and out.result["sha256_after"] == sha(F_NEW)
    stored = kernel.rows(out.correlation_id)
    assert [r[0] for r in stored] == ["intent", "authorization", "outcome"]
    assert sha(F_NEW) in stored[-1][2] and "b = 20" not in stored[-1][2]      # OUTCOME: metadata only
    # a declared tier below the tool's tier is refused at the dispatch boundary
    see(kernel.buf, "src/f.py")
    lied = kernel.run("repo_apply_patch", patch_args(expected=sha(F_NEW)), tier=1)
    assert lied.status is not StepStatus.DISPATCHED and p.read_bytes() == F_NEW


def test_scope_guard_called_at_use_time(kernel, monkeypatch):
    p = write(kernel.root, "src/f.py", F_OLD)
    see(kernel.buf, "src/f.py")
    order = []
    real_target = safe_fs.Target

    class RecordingTarget(real_target):
        def __init__(self, root, comps):
            order.append(("open", None, None))
            super().__init__(root, comps)

    def at_guard(path):
        phases = [r[0] for r in kernel.rt.audit.conn.execute(
            "SELECT phase FROM audit_log ORDER BY seq").fetchall()]
        order.append(("guard", p.read_bytes(), phases[-1]))

    monkeypatch.setattr(safe_fs, "Target", RecordingTarget)
    kernel.guard.on_call = at_guard
    out = kernel.run("repo_apply_patch", patch_args())
    assert out.status is StepStatus.DISPATCHED, out
    (path, operation), = kernel.guard.calls
    assert operation == "write" and pc.same_path(pc.resolve(path), pc.resolve(str(p)))   # the exact final path
    # after the kernel gates (the AUTHORIZATION row exists), before the open, file not yet changed
    assert [e[0] for e in order] == ["guard", "open"] and order[0][1:] == (F_OLD, "authorization")
    assert p.read_bytes() == F_NEW
    # a guard that raises leaves the file unchanged and nothing is opened
    see(kernel.buf, "src/f.py")
    order.clear()
    kernel.guard.deny = True
    out = kernel.run("repo_apply_patch", write_args("src/f.py", "gone\n", sha(F_NEW)))
    assert out.status is StepStatus.FAILED
    assert out.error.startswith("ToolSafetyRefused: repo_apply_patch: scope_violation (tool-level ScopeGuard)")
    assert [e[0] for e in order] == ["guard"] and p.read_bytes() == F_NEW


def test_patch_step_records_scope_not_evaluated_tool_level(kernel):
    write(kernel.root, "src/f.py", F_OLD)
    see(kernel.buf, "src/f.py")
    out = kernel.run("repo_apply_patch", patch_args())
    step = kernel.steps[-1]
    assert out.status is StepStatus.DISPATCHED and "write_paths" not in step
    # W4-I: the production record (mission.gates, after GOV-104) applies the tool-level label
    rec = gates.gates_for(out.status.value, out.reason, step, out.error)
    assert rec["scope"] == {"result": "not_evaluated",
                            "reason": "tool-level ScopeGuard on the task worktree"}
    assert all(rec[g]["result"] == "pass" for g in rec if g != "scope")
    plain = {g: {"result": "pass", "reason": ""} for g in gates.GATES}
    again = repo.apply_scope_record(plain, step, out.status, out.error)
    assert again["scope"] == rec["scope"]
    assert plain["scope"]["result"] == "pass"                           # the input is not mutated
    # the kernel AUTHORIZATION text says "scope clear" although no path was declared (disclosed,
    # not changed: design 3.6 point 3). If this text changes, the report disclosure must follow.
    auth = [r for r in kernel.rows(out.correlation_id) if r[0] == "authorization"]
    assert "scope clear" in auth[0][1]
    # the hook leaves other steps and declared write_paths alone
    assert repo.scope_gate_record({"action": "repo_read"}, "dispatched", None) is None
    assert repo.scope_gate_record({"action": "repo_apply_patch", "write_paths": ["x"]}, "dispatched", None) is None
    assert repo.scope_gate_record({"action": "repo_apply_patch"}, "denied", None) is None
    assert repo.scope_gate_record({"action": "repo_apply_patch"}, "skipped", None) is None
    failed = repo.scope_gate_record({"action": "repo_apply_patch"}, StepStatus.FAILED, "ToolError: no receipt")
    assert failed["result"] == "not_evaluated"


def test_tool_level_scope_deny_recorded_as_deny(kernel):
    """The REAL task guard (copied from the kernel guard) denies a worktree path; the step's
    record says scope: deny (tool-level), not five passes."""
    p = write(kernel.root, "core/safety.py", "x = 1\n")         # FORBIDDEN_RELATIVE, in the worktree
    f = see(kernel.buf, "core/safety.py")
    out = kernel.run("repo_apply_patch", write_args("core/safety.py", "x = 2\n", f["sha256"]))
    assert out.status is StepStatus.FAILED and repo.TOOL_SCOPE_DENY in out.error
    assert out.error.startswith("ToolSafetyRefused: ") and p.read_bytes() == b"x = 1\n"
    # W4-I: the production record (mission.gates) attributes the denial to scope, tool-level
    rec = gates.gates_for(out.status.value, out.reason, kernel.steps[-1], out.error)
    assert rec["scope"]["result"] == "deny" and rec["scope"]["reason"].startswith("tool-level: ")
    assert rec["killswitch"]["result"] == "pass" and rec["autonomy"]["result"] == "pass"
    from jarvis_platform.tools.outcome import is_non_retriable
    assert is_non_retriable(out.error)                                  # final: never re-planned


def _engine_gates_record(status, reason, step, error):
    """The record mission.engine writes for one outcome. Before W4-I (the 6911316 parent) the
    engine called the three-argument `gates_for(status, reason, step)` and the outcome's error was
    not passed; from W4-I it also passes `outcome.error`."""
    import inspect
    if "error" in inspect.signature(gates.gates_for).parameters:
        return gates.gates_for(status, reason, step, error)
    return gates.gates_for(status, reason, step)


# L1 re-pin (COUNCIL-fix1215-w19 item 10; REVIEW-early-w4 REQUIRED FIX 1): each pin records what
# the 6911316 parent really produced, so it passes there and XFAILs (strict) from W4-I on.
@pytest.mark.xfail(strict=True, reason="JV-ARCH-601 W4-I: pinned the pre-integration record "
                   "(the GOV-104 generic not_evaluated reason for a repo_apply_patch step with no "
                   "declared paths); the production record is now not_evaluated (tool-level)")
def test_old_pin_patch_step_scope_recorded_pass():
    step = {"action": "repo_apply_patch", "risk_tier": 2}
    assert gates.gates_for("dispatched", "ok", step)["scope"] == {
        "result": "not_evaluated", "reason": "step declared no write_paths"}


@pytest.mark.xfail(strict=True, reason="JV-ARCH-601 W4-I: pinned the pre-integration record "
                   "(all five gates `pass` from the three-argument call for a tool-level "
                   "ScopeGuard refusal); the production record is now scope: deny (tool-level)")
def test_old_pin_tool_level_scope_deny_recorded_all_pass():
    step = {"action": "repo_apply_patch", "risk_tier": 2, "write_paths": ["x"]}
    err = "ToolSafetyRefused: repo_apply_patch: " + repo.TOOL_SCOPE_DENY + ": x"
    plain = _engine_gates_record("failed", "dispatch raised", step, err)
    assert all(g["result"] == "pass" for g in plain.values())


# --------------------------------------------------------------------------- task guard parity (3.5)
class HybridTransport:
    """TEST-ONLY (as tests/test_r1_runtime.py): SAFETY_STATUS scripted, the rest to the writer."""

    def __init__(self, inner, bound):
        self.inner, self.bound = inner, bound

    def exchange(self, socket_name, raw, timeout):
        from core import state_protocol as sp
        from tests._r1_support import status_result
        rid, verb, args = sp.decode_request(raw)
        if verb == "SAFETY_STATUS":
            return sp.encode_reply(rid, True, status_result(args["nonce"], self.bound), None)
        return self.inner.exchange(socket_name, raw, timeout)


def r1_runtime(tmp_path, monkeypatch):
    """A real R1-mode Runtime, built the way tests/test_r1_runtime.py builds it."""
    import core.bootstrap as bootstrap
    from core import safety_binding as binding
    from core import state_client as sc
    from tests._cp0708_service_worker import setup_reader
    from tests._r1_support import DAEMON_UID, STORE_GID, Writer
    from tests.cp13_test_support import TestExecutableBinding
    _db, halt = setup_reader(tmp_path / "safety" / "jarvis_safety.db", tmp_path / "etc" / "HALT", monkeypatch)
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# governance stand-in\n")
    workspace = app / "workspace"
    workspace.mkdir()
    data, state = tmp_path / "data", tmp_path / "state"
    data.mkdir(exist_ok=True)
    state.mkdir()
    for name in ("JARVIS_AUDIT_DB", "JARVIS_AUTONOMY_DB", "JARVIS_SAFETY_DB"):
        monkeypatch.delenv(name, raising=False)
    for name, value in (("JARVIS_HALT_FILE", halt), ("JARVIS_HOME", tmp_path), ("JARVIS_APP", app),
                        ("JARVIS_WORKSPACE", workspace), ("JARVIS_DATA", data), ("JARVIS_STATE", state),
                        ("JARVIS_SYSTEMCTL_BIN", tmp_path / "fake_systemctl")):
        monkeypatch.setenv(name, str(value))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_CODEX_BIN", bootstrap.CODEX_DISABLED_VALUE)
    monkeypatch.setattr("core.bootstrap.ExecutableBinding", TestExecutableBinding)
    monkeypatch.setattr(bootstrap, "_read_ptrace_scope", lambda: "1")
    w = Writer(tmp_path / "writer", monkeypatch, enroll=False)
    client = sc.StateClient(DAEMON_UID, STORE_GID,
                            transport=HybridTransport(w.transport, binding.load_binding()))
    monkeypatch.setattr(sc.StateClient, "from_environment", classmethod(lambda cls: client))
    rt = Runtime()
    assert rt.state == str(state)                                # really R1
    rt.test_app, rt.test_writer = app, w
    return rt


@pytest.fixture(params=["legacy", "r1"])
def any_runtime(request, tmp_path, monkeypatch):
    """A real Runtime in each bootstrap configuration, and an empty task worktree."""
    worktree = tmp_path / "data" / "task_worktrees" / "p1"
    worktree.mkdir(parents=True)
    if request.param == "legacy":
        rt = legacy_runtime(tmp_path, monkeypatch, request.getfixturevalue("b6_binding"))
        assert getattr(rt, "state", None) is None
    else:
        rt = r1_runtime(tmp_path, monkeypatch)
    yield types.SimpleNamespace(rt=rt, wt=worktree, mode=request.param)
    w = getattr(rt, "test_writer", None)
    if w is not None:
        w.close()


def test_kernel_scope_guard_private_attribute_names_pinned(tmp_path):
    """R2-N2: task_scope_guard copies exactly these three private sets of the kernel ScopeGuard.
    If security/scope_guard.py renames or retypes one, this test fails (not only the runtime
    refusal)."""
    assert task_scope_guard.KERNEL_GUARD_ATTRS == (
        "_forbidden_real", "_forbidden_absolute_real", "_safety_paths")
    safety = tmp_path / "state" / "jarvis_safety.db"
    kg = ScopeGuard(repo_root=str(tmp_path), forbidden_absolute=[str(tmp_path / "audit.db")],
                    safety_paths=[str(safety)])
    for name in task_scope_guard.KERNEL_GUARD_ATTRS:
        value = vars(kg)[name]                                   # an instance attribute, by this name
        assert isinstance(value, set) and value and all(isinstance(x, str) for x in value)
    assert kg._safety_paths == {os.path.abspath(str(safety))}
    assert pc.resolve(str(tmp_path / "audit.db")) in kg._forbidden_absolute_real
    assert pc.resolve("core/safety.py", kg.repo_root) in kg._forbidden_real
    # the constructor keywords the copy is passed back through
    import inspect
    assert {"repo_root", "forbidden_absolute", "safety_paths"} <= set(
        inspect.signature(ScopeGuard.__init__).parameters)


def test_task_guard_contains_kernel_protected_sets(any_runtime):
    kg = any_runtime.rt.scope_guard
    tg = task_scope_guard.build(any_runtime.rt, str(any_runtime.wt))
    assert isinstance(tg, ScopeGuard) and tg is not kg
    assert pc.same_path(tg.repo_root, pc.resolve(str(any_runtime.wt)))

    def cmp(paths):
        return {pc.comparable(p) for p in paths}

    assert cmp(tg._forbidden_absolute_real) >= cmp(kg._forbidden_absolute_real) | cmp(kg._forbidden_real)
    assert cmp(tg._safety_paths) >= cmp(kg._safety_paths)
    assert task_scope_guard.parity_gaps(kg, tg) == []
    # the original app-rooted protected files are in the copy, as absolute paths
    app_safety = pc.comparable(pc.resolve("core/safety.py", kg.repo_root))
    assert app_safety in cmp(tg._forbidden_absolute_real)
    # a snapshot: the kernel guard's own sets are not shared and not changed
    before = (set(kg._forbidden_real), set(kg._forbidden_absolute_real), set(kg._safety_paths))
    tg._forbidden_absolute_real.clear()
    assert (kg._forbidden_real, kg._forbidden_absolute_real, kg._safety_paths) == before
    assert task_scope_guard.parity_gaps(kg, tg) != []           # ... and a gap is detected


def test_task_guard_refuses_every_kernel_protected_path(any_runtime):
    kg = any_runtime.rt.scope_guard
    wt = any_runtime.wt
    tg = task_scope_guard.build(any_runtime.rt, str(wt))
    protected = set(kg._forbidden_absolute_real) | set(kg._forbidden_real) | set(kg._safety_paths)
    assert len(protected) > 20
    for path in sorted(protected):
        with pytest.raises(ScopeViolation):
            tg.check_path(path, operation="write")
        with pytest.raises(ScopeViolation):
            kg.check_path(path, operation="write")              # the same answer as the kernel guard
    for safety in sorted(kg._safety_paths):                      # the ancestor protection is kept
        with pytest.raises(ScopeViolation):
            tg.check_path(os.path.dirname(safety), operation="write")
    tg.check_path(str(wt / "src" / "ok.py"), operation="write")  # an ordinary worktree file is fine
    with pytest.raises(ScopeViolation):                          # the kernel guard cannot say that
        kg.check_path(str(wt / "src" / "ok.py"), operation="write")
    with pytest.raises(ScopeViolation):                          # extra, fail-closed refusal
        tg.check_path(str(wt / "core" / "safety.py"), operation="write")
    with pytest.raises(ScopeViolation, match="escapes the workspace"):
        tg.check_path(str(wt.parent / "elsewhere.py"), operation="write")
    # a hardlink inside the worktree to a kernel-protected file
    target = any_runtime.rt.test_app / "core" / "safety.py"
    try:
        os.link(str(target), str(wt / "innocent.py"))
    except OSError:
        pytest.skip("hard links are not available on this file system")
    with pytest.raises(ScopeViolation, match="hardlink"):
        tg.check_path(str(wt / "innocent.py"), operation="write")


def test_task_guard_build_failure_refuses_the_binding(any_runtime):
    rt, wt = any_runtime.rt, str(any_runtime.wt)
    token = activate(any_runtime.wt, "p1")
    try:
        with repo.bound_stepwise_task(rt, "p1", wt) as b:        # the good path first
            assert isinstance(b.task_guard, ScopeGuard) and b.kill_switch is rt.kill_switch
            assert task_scope_guard.parity_gaps(rt.scope_guard, b.task_guard) == []
        assert repo._BOUND.get() is None
        kg = rt.scope_guard

        class Renamed(ScopeGuard):                               # a kernel rename: attribute gone
            def __getattribute__(self, name):
                if name == "_forbidden_absolute_real":
                    raise AttributeError(name)
                return super().__getattribute__(name)

        renamed = ScopeGuard(repo_root=kg.repo_root, forbidden_absolute=kg._forbidden_absolute_real,
                             safety_paths=kg._safety_paths)
        renamed.__class__ = Renamed
        broken = [types.SimpleNamespace(scope_guard=None, kill_switch=rt.kill_switch),
                  types.SimpleNamespace(scope_guard=object(), kill_switch=rt.kill_switch),
                  types.SimpleNamespace(scope_guard=renamed, kill_switch=rt.kill_switch)]
        for attr in task_scope_guard.KERNEL_GUARD_ATTRS:         # an empty copied set
            empty = ScopeGuard(repo_root=kg.repo_root, forbidden_absolute=kg._forbidden_absolute_real,
                               safety_paths=kg._safety_paths)
            setattr(empty, attr, set())
            broken.append(types.SimpleNamespace(scope_guard=empty, kill_switch=rt.kill_switch))
        for bad in broken:
            with pytest.raises(task_scope_guard.TaskGuardError):
                task_scope_guard.build(bad, wt)
            with pytest.raises(ToolError, match="step-wise binding refused"):
                with repo.bound_stepwise_task(bad, "p1", wt):
                    raise AssertionError("the binding must not be entered")
            assert repo._BOUND.get() is None
        for bad_wt in (wt + "-missing", "relative/dir", None):
            with pytest.raises(task_scope_guard.TaskGuardError):
                task_scope_guard.build(rt, bad_wt)
    finally:
        procs.set_current_task(None)
        iso._ACTIVE.reset(token)


# --------------------------------------------------------------------------- udiff (3.1)
def test_udiff_strict():
    old = "one\ntwo\nthree\nfour\nfive\n"
    head = "--- a/x.py\n+++ b/x.py\n"

    def ap(body, text=old, path="x.py", header=head):
        return udiff.apply(text, header + body, path)

    def bad(match, body, text=old, path="x.py", header=head):
        with pytest.raises(udiff.PatchError, match=match):
            udiff.apply(text, header + body, path)

    assert ap("@@ -2,2 +2,2 @@\n two\n-three\n+THREE\n") == ("one\ntwo\nTHREE\nfour\nfive\n", 1, [(2, 3)])
    assert ap("@@ -1 +1,2 @@\n one\n+one and a half\n@@ -5 +6 @@\n-five\n+FIVE\n")[0] == \
        "one\none and a half\ntwo\nthree\nfour\nFIVE\n"
    assert ap("@@ -2,0 +3 @@\n+inserted\n") == ("one\ntwo\ninserted\nthree\nfour\nfive\n", 1, [(2, 3)])
    assert ap("@@ -0,0 +1 @@\n+first\n")[0] == "first\n" + old
    assert ap("@@ -0,0 +1 @@\n+first\n", text="") == ("first\n", 1, [(1, 0)])
    assert ap("@@ -4,2 +4 @@\n four\n-five\n")[0] == "one\ntwo\nthree\nfour\n"
    assert ap("@@ -2,2 +2,2 @@\n two\n-three\n+THREE\n", header="--- x.py\t2026-01-01\n+++ x.py\t2026-01-02\n")[1] == 1
    # no fuzz: a context or removed line that differs at all
    bad("does not match the file exactly", "@@ -2,2 +2,2 @@\n two \n-three\n+THREE\n")
    bad("does not match the file exactly", "@@ -2,2 +2,2 @@\n Two\n-three\n+THREE\n")
    bad("does not match the file exactly", "@@ -2,2 +2,2 @@\n two\n-\tthree\n+THREE\n")
    # no offset search: the right lines at the wrong position
    bad("does not match the file exactly", "@@ -3,2 +3,2 @@\n two\n-three\n+THREE\n")
    bad("does not match the file exactly", "@@ -1,2 +1,2 @@\n two\n-three\n+THREE\n")
    bad("outside the file", "@@ -5,2 +5,2 @@\n five\n-six\n+SIX\n")
    # rename, copy, delete, create, mode change, binary
    hunk = "@@ -1 +1 @@\n-one\n+ONE\n"
    bad("does not name the step's path", hunk, header="--- a/x.py\n+++ b/y.py\n")
    bad("does not name the step's path", hunk, header="--- a/y.py\n+++ b/x.py\n")
    bad("does not name the step's path", hunk, path="other.py")
    for pre, why in (("rename from x.py\nrename to y.py\n", "rename"), ("copy from x.py\ncopy to y.py\n", "copy"),
                     ("similarity index 90%\n", "rename or copy"), ("deleted file mode 100644\n", "delete"),
                     ("new file mode 100644\n", "create"), ("old mode 100644\nnew mode 100755\n", "mode change"),
                     ("Binary files a/x.py and b/x.py differ\n", "binary patch"), ("GIT binary patch\n", "binary patch")):
        bad(why + " is not supported", hunk, header="diff --git a/x.py b/x.py\n" + pre + head)
    bad("creating or deleting a file", hunk, header="--- a/x.py\n+++ /dev/null\n")
    bad("creating or deleting a file", hunk, header="--- /dev/null\n+++ b/x.py\n")
    # one file only; nothing the format does not define
    bad("expected a hunk header", hunk + "--- a/z.py\n+++ b/z.py\n" + hunk)
    bad("expected a hunk header", hunk + "diff --git a/z.py b/z.py\n")
    bad("more than one file", hunk, header="diff --git a/x.py b/x.py\ndiff --git a/z.py b/z.py\n" + head)
    bad("unexpected line 1 before the file header", hunk, header="please apply this\n" + head)
    bad("missing '---' / '\\+\\+\\+' file header", hunk, header="--- a/x.py\n")
    bad("not a context, '\\+' or '-' line", "@@ -1,3 +1,3 @@\n one\n\n three\n")
    bad("not a context, '\\+' or '-' line", "@@ -1,2 +1,2 @@\n-one\n+ONE\ntwo\n")
    bad("fewer lines than its header states", "@@ -1,3 +1,3 @@\n-one\n+ONE\n two\n")
    bad("expected a hunk header", "@@ -1 +1 @@\n-one\n+ONE\n two\n")
    bad("empty hunk", "@@ -1,0 +1,0 @@\n")
    bad("no hunks", "")
    for junk in ("", "   \n", None):
        with pytest.raises(udiff.PatchError, match="empty patch"):
            udiff.apply(old, junk, "x.py")
    # hunks in order, not overlapping
    bad("overlaps the previous hunk or is out of order", "@@ -4 +4 @@\n-four\n+FOUR\n@@ -2 +2 @@\n-two\n+TWO\n")
    bad("overlaps the previous hunk or is out of order", "@@ -2,2 +2,2 @@\n two\n-three\n+3\n@@ -3 +3 @@\n-three\n+THREE\n")
    # at most 50 hunks
    many = "".join(f"l{i}\n" for i in range(1, 61))
    fifty = "".join(f"@@ -{i} +{i} @@\n-l{i}\n+L{i}\n" for i in range(1, 51))
    assert ap(fifty, text=many)[1] == 50
    bad("more than 50 hunks", fifty + "@@ -51 +51 @@\n-l51\n+L51\n", text=many)
    # CRLF preserved: an LF patch on a CRLF file
    crlf = "one\r\ntwo\r\nthree\r\n"
    assert ap("@@ -2 +2,2 @@\n-two\n+TWO\n+2.5\n", text=crlf)[0] == "one\r\nTWO\r\n2.5\r\nthree\r\n"
    assert ap("@@ -2 +2 @@\n-two\r\n+TWO\r\n", text=crlf)[0] == "one\r\nTWO\r\nthree\r\n"
    bad("does not match the file exactly", "@@ -1 +1 @@\n-one\n+ONE\n", text="one\r\ntwo\nthree\r\n")   # mixed
    bad("does not match the file exactly", "@@ -2 +2 @@\n-two\r\n+TWO\r\n")                             # CR on an LF file
    # "\ No newline at end of file"
    nonl = "one\ntwo"
    m = "\\ No newline at end of file\n"
    assert ap("@@ -2 +2 @@\n-two\n" + m + "+TWO\n" + m, text=nonl)[0] == "one\nTWO"
    assert ap("@@ -2 +2 @@\n-two\n" + m + "+two\n", text=nonl)[0] == "one\ntwo\n"
    assert ap("@@ -5 +5 @@\n-five\n+five\n" + m)[0] == "one\ntwo\nthree\nfour\nfive"
    bad("does not match the file exactly", "@@ -2 +2 @@\n-two\n+TWO\n", text=nonl)       # marker missing
    bad("does not match the file exactly", "@@ -5 +5 @@\n-five\n" + m + "+FIVE\n")       # marker wrong
    bad("would join two lines", "@@ -2,0 +3 @@\n+three\n", text=nonl)
    bad("misplaced no-newline marker", "@@ -1 +1 @@\n" + m + "-one\n+ONE\n")
