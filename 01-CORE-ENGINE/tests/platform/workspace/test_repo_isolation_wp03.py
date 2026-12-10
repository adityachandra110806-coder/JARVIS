"""WP-03 repo isolation (AUD-1211-005, AUD-1211-029; vision AC3 / L2 / NS4).

The AC3 acceptance test runs on the objects build_daemon() really builds (real Runtime, real
MissionRunner gates, real ToolDispatcher + CheckedDispatcher, real git); only the planner is a
FakeProvider with a fixed plan. The Runtime uses the TEST-ONLY emulated B6 binding (b6_binding
fixture, tests/platform/_b6_test_binding.py); that is a test waiver, not production evidence.
"""
import os
import subprocess
from types import SimpleNamespace

import pytest

from core.autonomy import AutonomyLevel
from jarvis_platform import __main__ as M
from jarvis_platform.mission import MissionState
from jarvis_platform.planner.providers import FakeProvider
from jarvis_platform.tools import _common, terminal
from jarvis_platform.tools._common import ToolError
from jarvis_platform.workspace import isolation as iso

READ, EXEC, _ADMIN = (t["run"] for t in terminal.TOOLS)
HOOKS = ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit", "post-checkout")


def git(cwd, *args, check=True):
    """Plain, UNHARDENED git: the fixture's and the assertions' own view of a repository."""
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    if check:
        assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def make_repo(path, marker):
    """A user repository: one commit on master, and hooks that append to `marker` when they run."""
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "master")
    git(path, "config", "user.email", "user@example.invalid")
    git(path, "config", "user.name", "user")
    (path / "orig.txt").write_text("original\n")
    git(path, "add", "orig.txt")
    git(path, "commit", "-q", "-m", "fixture")
    for name in HOOKS:      # installed AFTER the fixture commit
        hook = path / ".git" / "hooks" / name
        hook.write_text(f"#!/bin/sh\necho {name} >> '{marker.as_posix()}'\n", newline="\n")
        hook.chmod(0o755)
    return path


@pytest.fixture
def env(tmp_path, monkeypatch, b6_binding):
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"
    b6_binding(data / "jarvis_safety.db", halt_file)  # TEST-ONLY emulated B6 binding; no-op without B6
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": halt_file,
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    return SimpleNamespace(tmp=tmp_path, data=data, workspace=app / "workspace",
                           marker=tmp_path / "hook_marker.txt")


@pytest.fixture
def data_env(tmp_path, monkeypatch):
    """Unit tests of the isolation module: only JARVIS_DATA is needed."""
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("JARVIS_DATA", str(data))
    return SimpleNamespace(tmp=tmp_path, data=data, root=tmp_path / "wt",
                           marker=tmp_path / "hook_marker.txt")


def daemon_with_plan(steps):
    d = M.build_daemon()
    d.engine.planner.provider = FakeProvider(plan={"goal": "night shift", "steps": steps})
    d.rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    return d


COMMIT_PLAN = [
    {"step_id": "s0", "action": "app_scaffold", "args": {"name": "nightapp", "description": "x"}},
    {"step_id": "s1", "action": "terminal_exec", "args": {"argv": ["git", "add", "-A"]}},
    {"step_id": "s2", "action": "terminal_exec",
     "args": {"argv": ["git", "commit", "-m", "jarvis wrote this"]}},
]


# ------------------------------------------------------------------ control for the hook fixture
def test_control_fixture_hooks_fire_without_hardening(tmp_path):
    """The marker assertions below mean something only if this host's git really runs the hooks."""
    marker = tmp_path / "hook_marker.txt"
    repo = make_repo(tmp_path / "repo", marker)
    git(repo, "commit", "-q", "--allow-empty", "-m", "unhardened")
    if not marker.exists():
        pytest.skip("git on this host does not execute the fixture hooks (no sh?): control unavailable")
    assert "pre-commit" in marker.read_text()


# ------------------------------------------------------------------ AC3 acceptance
def test_ac3_task_commit_leaves_original_repo_untouched(env):
    repo = make_repo(env.tmp / "userrepo", env.marker)
    master0 = git(repo, "rev-parse", "master")
    before = iso.original_fingerprint(str(repo))

    d = daemon_with_plan(COMMIT_PLAN)
    rec = d.engine.run(d.engine.create("add an app and commit it"),
                       {"task": {"id": "t1", "repo": str(repo)}})

    assert rec.state is MissionState.DONE, rec.reason
    assert len(d.engine.store.steps(rec.mission_id)) == 3
    # the user's HEAD, branch refs, index, tracked files, status and hooks are byte-identical
    after = iso.original_fingerprint(str(repo))
    assert after == before
    assert git(repo, "rev-parse", "master") == master0 == git(repo, "rev-parse", "HEAD")
    assert git(repo, "symbolic-ref", "HEAD") == "refs/heads/master"
    assert sorted(os.listdir(repo)) == [".git", "orig.txt"]
    # the commit exists, and only on jarvis/night/t1
    tip = git(repo, "rev-parse", "jarvis/night/t1")
    assert tip != master0 and git(repo, "rev-parse", tip + "^") == master0
    assert git(repo, "log", "-1", "--format=%s", tip) == "jarvis wrote this"
    assert "app.py" in git(repo, "ls-tree", "-r", "--name-only", tip)
    containing = [b.strip("* ").strip() for b in git(repo, "branch", "-a", "--contains", tip).splitlines()]
    assert containing == ["jarvis/night/t1"]
    # no repository hook executed (worktree add, add, commit)
    assert not env.marker.exists()
    # nothing landed in the global workspace either
    assert os.listdir(env.workspace) == []
    # diff captured, worktree released, branch kept
    res = iso.last_result("t1")
    assert res["released"] is True and res["head"] == tip and res["branch"] == "jarvis/night/t1"
    assert "app.py" in res["stat"]
    with open(res["patch_path"], encoding="utf-8") as f:
        assert "app.py" in f.read()
    assert not os.path.exists(res["path"])
    assert len(git(repo, "worktree", "list").splitlines()) == 1
    assert iso.active_workspace() is None


def test_isolation_setup_failure_fails_the_mission_and_runs_nothing(env):
    repo = make_repo(env.tmp / "userrepo", env.marker)
    before = iso.original_fingerprint(str(repo))
    d = daemon_with_plan(COMMIT_PLAN)
    rec = d.engine.run(d.engine.create("goal"), {"task": {"id": "t1", "repo": str(env.tmp / "nope")}})
    assert rec.state is MissionState.FAILED and rec.reason.startswith("repo isolation failed")
    assert d.engine.store.steps(rec.mission_id) == []
    rec = d.engine.run(d.engine.create("goal"), {"task": {"id": "t1", "repo": 7}})
    assert rec.state is MissionState.FAILED and rec.reason.startswith("repo isolation failed")
    assert os.listdir(env.workspace) == [] and iso.original_fingerprint(str(repo)) == before


# ------------------------------------------------------------------ workspace resolution hook
def test_task_scope_confines_tools_to_the_worktree_and_restores_old_behaviour(data_env, monkeypatch):
    repo = make_repo(data_env.tmp / "userrepo", data_env.marker)
    ws_dir = data_env.tmp / "global_ws"
    ws_dir.mkdir()
    monkeypatch.setenv("JARVIS_WORKSPACE", str(ws_dir))
    old_root = _common.workspace_root()
    with iso.task_scope({"task": {"id": "t9", "repo": str(repo)}}) as ws:
        root = _common.workspace_root()
        assert root == ws.path and root != old_root
        assert os.path.dirname(root) == os.path.join(str(data_env.data), iso.WORKTREES_DIR_NAME)
        assert ws.branch == "jarvis/night/t9" and ws.original_repo == str(repo)
        for outside in (str(repo), str(repo / "orig.txt"), str(ws_dir), ".."):
            with pytest.raises(ToolError):
                _common.contained(root, outside)
            with pytest.raises(ToolError):
                READ({"argv": ["cat", outside]})
        with pytest.raises(ToolError):
            _common.workspace({"workspace": str(repo)})
        with pytest.raises(iso.IsolationError):       # no nesting
            with iso.task_scope({"task": {"id": "t10", "repo": str(repo)}}):
                pass
    assert _common.workspace_root() == old_root and iso.active_workspace() is None
    # no task repo -> no-op
    for ctx in (None, {}, {"task": {}}, {"task": {"repo": ""}}, {"task": None}):
        with iso.task_scope(ctx) as none:
            assert none is None and _common.workspace_root() == old_root
    assert not data_env.marker.exists()


def test_requeued_task_gets_a_new_branch_and_never_reuses_the_old_one(data_env):
    repo = make_repo(data_env.tmp / "userrepo", data_env.marker)
    ctx = {"task": {"id": 7, "repo": str(repo)}}
    with iso.task_scope(ctx) as a:
        assert a.branch == "jarvis/night/7"
    with iso.task_scope(ctx) as b:
        assert b.branch == "jarvis/night/7-r2"
    assert {"jarvis/night/7", "jarvis/night/7-r2"} <= set(
        git(repo, "branch", "--format=%(refname:short)").splitlines())


def test_active_task_with_missing_worktree_fails_closed(data_env, monkeypatch):
    repo = make_repo(data_env.tmp / "userrepo", data_env.marker)
    ws_dir = data_env.tmp / "global_ws"
    ws_dir.mkdir()
    monkeypatch.setenv("JARVIS_WORKSPACE", str(ws_dir))
    with iso.task_scope({"task": {"id": "gone", "repo": str(repo)}}) as ws:
        iso._rmtree(ws.path)
        with pytest.raises(iso.IsolationError):
            _common.workspace_root()


# ------------------------------------------------------------------ hardened git in terminal tools
def test_terminal_git_is_hardened_without_a_task_repo(data_env):
    """Old behaviour kept (the global workspace is used) but hooks do not run (AUD-1211-029)."""
    repo = make_repo(data_env.tmp / "ws", data_env.marker)
    git(repo, "config", "core.pager", "this-pager-does-not-exist")
    git(repo, "config", "core.fsmonitor", "this-fsmonitor-does-not-exist")
    _common.configure_workspace_root(str(repo))
    try:
        head0 = git(repo, "rev-parse", "HEAD")
        assert READ({"argv": ["git", "status"]})["ok"]
        assert READ({"argv": ["git", "log", "--oneline"]})["ok"]
        res = EXEC({"argv": ["git", "commit", "--allow-empty", "-m", "legacy workspace commit"]})
        assert res["ok"], res
        assert git(repo, "rev-parse", "HEAD^") == head0
    finally:
        _common.configure_workspace_root(None)
    assert not data_env.marker.exists()
    assert os.listdir(data_env.data / iso.HOOKS_DIR_NAME) == []


def test_terminal_git_argv_and_env(data_env, monkeypatch):
    calls = []

    def runner(argv, **kw):
        calls.append((list(argv), kw))
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    ws_dir = data_env.tmp / "ws"
    ws_dir.mkdir()
    _common.configure_workspace_root(str(ws_dir))
    terminal.configure(runner=runner)
    try:
        READ({"argv": ["git", "status"]})
        READ({"argv": ["ls"]})
    finally:
        terminal.configure()
        _common.configure_workspace_root(None)
    (argv, kw), (ls_argv, ls_kw) = calls
    hooks = str(data_env.data / iso.HOOKS_DIR_NAME).replace("\\", "/")
    assert argv[0] == "git" and argv[-1] == "status"
    opts = [argv[i + 1] for i in range(1, len(argv) - 1, 2) if argv[i] == "-c"]
    assert {f"core.hooksPath={hooks}", "core.fsmonitor=", "core.pager=cat",
            "protocol.file.allow=user"} <= set(opts)
    assert kw["env"]["GIT_CONFIG_NOSYSTEM"] == "1"
    assert os.path.normcase(kw["env"]["GIT_CEILING_DIRECTORIES"]) == os.path.normcase(str(data_env.tmp))
    assert ls_argv == ["ls"] and "GIT_CEILING_DIRECTORIES" not in ls_kw["env"]


def test_git_does_not_climb_out_of_a_non_repo_workspace(data_env):
    """GIT_CEILING_DIRECTORIES: a workspace folder inside somebody's repository is not that repo."""
    outer = make_repo(data_env.tmp / "outer", data_env.marker)
    inner = outer / "ws"
    inner.mkdir()
    _common.configure_workspace_root(str(inner))
    try:
        res = READ({"argv": ["git", "status"]})
    finally:
        _common.configure_workspace_root(None)
    assert res["ok"] is False and "not a git repository" in res["stderr"].lower()


def test_planted_hook_in_the_empty_hooks_dir_is_refused(data_env):
    ws_dir = data_env.tmp / "ws"
    ws_dir.mkdir()
    hooks = data_env.data / iso.HOOKS_DIR_NAME
    hooks.mkdir()
    (hooks / "pre-commit").write_text("#!/bin/sh\n")
    with pytest.raises(iso.IsolationError, match="not empty"):
        iso.hardened_git_args()
    _common.configure_workspace_root(str(ws_dir))
    try:
        with pytest.raises(ToolError, match="hardening"):
            READ({"argv": ["git", "status"]})
    finally:
        _common.configure_workspace_root(None)


# ------------------------------------------------------------------ unit: worktree / copy / diff / release
def test_prepare_capture_release_git_worktree(data_env):
    repo = make_repo(data_env.tmp / "userrepo", data_env.marker)
    before = iso.original_fingerprint(str(repo))
    ws = iso.prepare_task_worktree(str(repo), "u1", str(data_env.root))
    assert ws.path == str(data_env.root / "u1") and ws.branch == "jarvis/night/u1"
    assert ws.base_commit == git(repo, "rev-parse", "HEAD") and ws.original_repo == str(repo)
    assert os.path.isfile(os.path.join(ws.path, ".git"))            # a linked worktree
    assert git(ws.path, "symbolic-ref", "HEAD") == "refs/heads/jarvis/night/u1"

    # committed change + uncommitted edit + untracked file + a private run dir (excluded)
    with open(os.path.join(ws.path, "committed.txt"), "w") as f:
        f.write("c\n")
    iso._git(["add", "committed.txt"], ws.path)
    iso._git(["commit", "-q", "-m", "task commit"], ws.path)
    with open(os.path.join(ws.path, "orig.txt"), "a") as f:
        f.write("edited\n")
    with open(os.path.join(ws.path, "untracked.txt"), "w") as f:
        f.write("u\n")
    os.makedirs(os.path.join(ws.path, ".jarvis_runs", "x"))
    with open(os.path.join(ws.path, ".jarvis_runs", "x", "junk.txt"), "w") as f:
        f.write("junk\n")
    index_before = iso._sha_file(iso._git(["rev-parse", "--path-format=absolute", "--git-path", "index"],
                                          ws.path).stdout.strip())
    d = iso.capture_diff(ws)
    assert d["head"] == git(ws.path, "rev-parse", "HEAD") != ws.base_commit
    for name in ("committed.txt", "orig.txt", "untracked.txt"):
        assert name in d["stat"]
    assert "junk.txt" not in d["stat"]
    patch = open(d["patch_path"], encoding="utf-8").read()
    assert "+edited" in patch and "untracked.txt" in patch and "junk.txt" not in patch
    assert os.path.dirname(d["patch_path"]) == str(data_env.root / iso.PATCH_DIR)
    assert index_before == iso._sha_file(iso._git(
        ["rev-parse", "--path-format=absolute", "--git-path", "index"], ws.path).stdout.strip())
    assert iso.original_fingerprint(str(repo)) == before

    iso.release(ws)
    assert not os.path.exists(ws.path) and os.path.exists(d["patch_path"])
    assert git(repo, "rev-parse", "jarvis/night/u1") == d["head"]      # branch kept
    assert len(git(repo, "worktree", "list").splitlines()) == 1
    assert iso.original_fingerprint(str(repo)) == before
    assert not data_env.marker.exists()
    iso.release(ws)                                                     # idempotent


def test_non_git_directory_is_copied_and_original_untouched(data_env):
    src = data_env.tmp / "plain"
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_text("a\n")
    (src / "sub" / "b.txt").write_text("b\n")
    before = iso.original_fingerprint(str(src))
    assert before["git"] is False and set(before["files"]) == {"a.txt", "sub/b.txt"}

    ws = iso.prepare_task_worktree(str(src), "c1", str(data_env.root))
    assert os.path.isdir(os.path.join(ws.path, ".git")) and ws.branch == "jarvis/night/c1"
    assert open(os.path.join(ws.path, "sub", "b.txt")).read() == "b\n"
    assert git(ws.path, "symbolic-ref", "HEAD") == "refs/heads/jarvis/night/c1"
    assert ws.base_commit == git(ws.path, "rev-parse", "HEAD")
    with open(os.path.join(ws.path, "a.txt"), "w") as f:
        f.write("changed\n")
    with open(os.path.join(ws.path, "new.txt"), "w") as f:
        f.write("n\n")
    d = iso.capture_diff(ws)
    assert "a.txt" in d["stat"] and "new.txt" in d["stat"] and "b.txt" not in d["stat"]
    assert iso.original_fingerprint(str(src)) == before
    assert not (src / ".git").exists() and not (src / "new.txt").exists()

    os.remove(d["patch_path"])
    iso.release(ws)                                    # copy mode: the patch is written again first
    assert not os.path.exists(ws.path)
    assert "+changed" in open(d["patch_path"], encoding="utf-8").read()
    assert iso.original_fingerprint(str(src)) == before


def test_fingerprint_detects_every_kind_of_change(data_env):
    repo = make_repo(data_env.tmp / "userrepo", data_env.marker)
    base = iso.original_fingerprint(str(repo))
    assert iso.original_fingerprint(str(repo)) == base

    (repo / "untracked.txt").write_text("x")
    assert iso.original_fingerprint(str(repo))["digest"] != base["digest"]
    os.remove(repo / "untracked.txt")
    (repo / "orig.txt").write_text("edited\n")
    assert iso.original_fingerprint(str(repo))["files"] != base["files"]
    (repo / "orig.txt").write_text("original\n")
    (repo / "staged.txt").write_text("s")
    git(repo, "add", "staged.txt")
    assert iso.original_fingerprint(str(repo))["index"] != base["index"]
    git(repo, "rm", "-q", "--cached", "staged.txt")
    os.remove(repo / "staged.txt")
    (repo / ".git" / "hooks" / "pre-push").write_text("#!/bin/sh\n")
    assert iso.original_fingerprint(str(repo))["hooks"] != base["hooks"]
    os.remove(repo / ".git" / "hooks" / "pre-push")
    git(repo, "branch", "other")
    assert iso.original_fingerprint(str(repo))["refs"] != base["refs"]
    git(repo, "branch", "-q", "-D", "other")
    git(repo, "-c", "core.hooksPath=", "commit", "-q", "--allow-empty", "--no-verify", "-m", "moved")
    assert iso.original_fingerprint(str(repo))["head"] != base["head"]


def test_prepare_refusals(data_env):
    repo = make_repo(data_env.tmp / "userrepo", data_env.marker)
    root = str(data_env.root)
    for bad in ("", "..", "a/b", "a b", ".hidden", "x" * 65, "-opt", None, 3):
        with pytest.raises(iso.IsolationError):
            iso.prepare_task_worktree(str(repo), bad, root)
    with pytest.raises(iso.IsolationError):                       # root inside the user's repo
        iso.prepare_task_worktree(str(repo), "t", str(repo / "wt"))
    with pytest.raises(iso.IsolationError):                       # repo inside the root
        iso.prepare_task_worktree(str(repo), "t", str(data_env.tmp))
    with pytest.raises(iso.IsolationError):
        iso.prepare_task_worktree(str(data_env.tmp / "missing"), "t", root)
    ws = iso.prepare_task_worktree(str(repo), "t", root)
    with pytest.raises(iso.IsolationError):                       # never reuse a task id
        iso.prepare_task_worktree(str(repo), "t", root)
    iso.release(ws)
    with pytest.raises(iso.IsolationError):                       # branch from the earlier run is kept
        iso.prepare_task_worktree(str(repo), "t", root)
    assert sorted(os.listdir(repo)) == [".git", "orig.txt"] and not data_env.marker.exists()
