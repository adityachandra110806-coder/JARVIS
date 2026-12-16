"""Phase 4 lane F2: approved-repo registry + always-deny list (Decisions 39/45; REVIEW-wp02 F2 =
REVIEW-wp03 finding 2).

Checked at three places, each tested here: CLI `submit`, POST /api/tasks, and
isolation.prepare_task_worktree. The CLI test Runtime uses the TEST-ONLY emulated B6 binding
(b6_binding fixture); that is a test waiver, not production evidence.
"""
import json
import os
import subprocess
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.autonomy import AutonomyDial
from core.safety import KillSwitch
from jarvis_platform import __main__ as M
from jarvis_platform.api import ApiContext, make_server
from jarvis_platform.daemon import MissionQueue
from jarvis_platform.workspace import approved_repos as ar
from jarvis_platform.workspace import isolation as iso
from tests._hermetic_git import hermetic_git_env

TOK = "t" * 43


@pytest.fixture
def env(tmp_path, monkeypatch, b6_binding):
    """A full JARVIS layout under tmp_path/j, and candidate repositories OUTSIDE it."""
    j = tmp_path / "j"
    home, app, data, halt_dir, etc = j / "home", j / "app", j / "data", j / "halt", j / "etc"
    for d in (home, app / "core", app / "workspace", data, halt_dir, etc):
        d.mkdir(parents=True)
    for k, v in {"JARVIS_HOME": home, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": halt_dir / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", "")
    monkeypatch.setattr(ar, "ETC_DIR", str(etc))      # /etc/jarvis stand-in (same rule, tmp path)
    for k in ("JARVIS_APPROVAL_SOCKET", "JARVIS_APPROVAL_OPERATOR_SOCKET", "JARVIS_API_BIND_LAN"):
        monkeypatch.delenv(k, raising=False)
    b6_binding(data / "jarvis_safety.db", halt_dir / "HALT")  # TEST-ONLY; no-op without B6
    repo = tmp_path / "repos" / "good"
    (repo / ".git").mkdir(parents=True)
    return SimpleNamespace(tmp=tmp_path, j=j, home=home, app=app, data=data, halt_dir=halt_dir,
                           etc=etc, repo=repo, qdb=str(data / "platform_queue.db"),
                           audit_db=str(data / "jarvis_audit.db"))


def approve(monkeypatch, *paths):
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", os.pathsep.join(str(p) for p in paths))


def audit_rows(db):
    return AuditLog(db).conn.execute(
        "SELECT actor, decision, reason FROM audit_log ORDER BY seq").fetchall()


def mkdir(p):
    p.mkdir(parents=True, exist_ok=True)
    return p


def without_standin_trust_problem(env, problems):
    """On POSIX the S4 trust check walks every directory above the /etc/jarvis stand-in, which
    lives under the test temp dir (not root-owned / world-writable /tmp), so it reports the
    stand-in registry file as unsafe even when the file is absent. That is the correct
    fail-closed behaviour, not this test's subject: require at most that one exact line on POSIX
    (none on Windows) and return the remaining problems."""
    if not ar.POSIX:
        return list(problems)
    prefix = f"registry file {os.path.join(str(env.etc), ar.REGISTRY_FILE)} is unsafe ("
    standin = [p for p in problems if p.startswith(prefix) and p.endswith("): ignored, it approves nothing")]
    assert len(standin) <= 1, problems
    return [p for p in problems if p not in standin]


# ------------------------------------------------------------------ the registry (allow path)
def test_no_registry_approves_nothing(env):
    with pytest.raises(ar.RepoRefused) as e:
        ar.check(str(env.repo))
    assert e.value.code == ar.NOT_APPROVED
    assert "not in the approved-repo registry" in str(e.value) and "Absence is not consent" in str(e.value)
    entries, problems = ar.approved_entries()
    assert entries == [] and without_standin_trust_problem(env, problems) == []


def test_env_entry_approves_exactly_that_directory(env, monkeypatch):
    approve(monkeypatch, env.repo)
    assert ar.check(str(env.repo)) == os.path.realpath(str(env.repo))
    assert ar.refusal(str(env.repo)) is None
    child, sibling = mkdir(env.repo / "sub"), mkdir(env.repo.parent / "other")
    for p in (child, sibling, env.repo.parent):
        with pytest.raises(ar.RepoRefused) as e:
            ar.check(str(p))
        assert e.value.code == ar.NOT_APPROVED


def test_data_file_entry_approves(env, monkeypatch):
    monkeypatch.setattr(ar, "POSIX", False)   # the Windows (ADVISORY) data-file behaviour
    (env.data / ar.REGISTRY_FILE).write_text(json.dumps({"repos": [str(env.repo)]}))
    assert ar.check(str(env.repo)) == os.path.realpath(str(env.repo))
    assert ar.approved_entries() == ([(os.path.realpath(str(env.repo)), "file")], [])


@pytest.mark.parametrize("content", ["{not json", '["a"]', '{"repos": "x"}', '{"repos": [7]}', "null"])
def test_a_malformed_data_file_approves_nothing_and_is_named(env, monkeypatch, content):
    monkeypatch.setattr(ar, "POSIX", False)   # the Windows (ADVISORY) data-file behaviour
    (env.data / ar.REGISTRY_FILE).write_text(content)
    entries, problems = ar.approved_entries()
    assert entries == [] and len(problems) == 1
    with pytest.raises(ar.RepoRefused, match="registry problem"):
        ar.check(str(env.repo))


def test_a_data_file_that_is_a_link_is_ignored(env, monkeypatch):
    monkeypatch.setattr(ar, "POSIX", False)   # the Windows (ADVISORY) data-file behaviour
    real = env.tmp / "elsewhere.json"
    real.write_text(json.dumps({"repos": [str(env.repo)]}))
    try:
        os.symlink(real, env.data / ar.REGISTRY_FILE)
    except OSError:
        pytest.skip("this host cannot create a symlink: not testable here")
    entries, problems = ar.approved_entries()
    assert entries == [] and "link" in problems[0]
    assert ar.refusal(str(env.repo)) is not None


def test_relative_entries_are_ignored(env, monkeypatch):
    monkeypatch.chdir(env.repo.parent)
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", "good")
    entries, problems = ar.approved_entries()
    rest = without_standin_trust_problem(env, problems)
    assert entries == [] and len(rest) == 1 and "not an absolute path" in rest[0]
    assert ar.refusal(str(env.repo)) is not None


def test_a_missing_or_bad_path_is_invalid(env):
    for bad in (str(env.tmp / "nope"), "", "  ", 7, None, "a\x00b"):
        with pytest.raises(ar.RepoRefused) as e:
            ar.check(bad)
        assert e.value.code == ar.INVALID


# ------------------------------------------------------------------ always denied, even if listed
PROTECTED = ("app", "home", "data", "halt_dir", "etc")


@pytest.mark.parametrize("which", PROTECTED)
def test_each_jarvis_tree_is_denied_even_when_listed(env, monkeypatch, which):
    """JARVIS_APP, JARVIS_HOME, JARVIS_DATA, the HALT directory and /etc/jarvis (stand-in): the
    tree itself, a directory inside it and a directory containing it."""
    tree = getattr(env, which)
    inside = mkdir(tree / "proj")
    approve(monkeypatch, tree, inside, env.j, env.repo)
    for p, word in ((tree, "it is "), (inside, "lies inside"), (env.j, "contains")):
        with pytest.raises(ar.RepoRefused) as e:
            ar.check(str(p))
        assert e.value.code == ar.DENIED, (which, p)
        assert word in str(e.value) and "even when listed" in str(e.value)
    assert ar.check(str(env.repo))                   # the control: a listed outside repo is fine


def test_explicit_state_db_directories_are_denied(env, monkeypatch):
    for var in ("JARVIS_SAFETY_DB", "JARVIS_AUTONOMY_DB", "JARVIS_AUDIT_DB"):
        d = mkdir(env.tmp / ("state_" + var))
        monkeypatch.setenv(var, str(d / "x.db"))
        approve(monkeypatch, d)
        with pytest.raises(ar.RepoRefused) as e:
            ar.check(str(d))
        assert e.value.code == ar.DENIED and var in str(e.value)


def test_the_running_code_directory_is_denied(env, monkeypatch):
    code = ar._code_dir()
    assert os.path.isdir(os.path.join(code, "jarvis_platform"))
    for p in (code, os.path.join(code, "jarvis_platform"), os.path.dirname(code)):
        approve(monkeypatch, p)
        with pytest.raises(ar.RepoRefused) as e:
            ar.check(p)
        assert e.value.code == ar.DENIED and "running JARVIS code" in str(e.value)


def test_filesystem_roots_are_denied(env, monkeypatch):
    root = os.path.abspath(os.sep)
    approve(monkeypatch, root)
    with pytest.raises(ar.RepoRefused) as e:
        ar.check(root)
    assert e.value.code == ar.DENIED
    assert ar.deny_reason(root) == "it is a filesystem root"
    if os.name == "nt":
        drive = os.path.splitdrive(str(env.tmp))[0] + "\\"
        assert ar.deny_reason(drive) == "it is a filesystem root"


def test_user_home_roots_are_denied_but_a_listed_repo_inside_home_is_allowed(env, monkeypatch):
    homes = mkdir(env.tmp / "homes")
    me, other = mkdir(homes / "me"), mkdir(homes / "other")
    monkeypatch.setenv("HOME", str(me))
    monkeypatch.setenv("USERPROFILE", str(me))
    monkeypatch.setattr(ar, "_HOME_CONTAINERS", (str(homes),))
    proj = mkdir(me / "src" / "proj")
    approve(monkeypatch, me, other, homes, proj)
    assert "home" in ar.deny_reason(str(me))                 # the daemon user's home
    assert "home" in ar.deny_reason(str(other))              # another user's home root
    assert "home" in ar.deny_reason(str(homes))              # the directory holding the homes
    for p in (me, other, homes):
        with pytest.raises(ar.RepoRefused) as e:
            ar.check(str(p))
        assert e.value.code == ar.DENIED
    assert ar.check(str(proj)) == os.path.realpath(str(proj))  # a project inside a home: allowed


def test_the_real_home_directory_is_denied(env):
    real = os.path.realpath(os.path.expanduser("~"))
    if not os.path.isdir(real):
        pytest.skip("no home directory on this host")
    assert ar.deny_reason(real) is not None


def test_a_link_to_a_protected_tree_is_denied(env, monkeypatch):
    link = env.tmp / "repos" / "innocent"
    try:
        os.symlink(env.data, link, target_is_directory=True)
    except OSError:
        pytest.skip("this host cannot create a directory symlink: not testable here")
    approve(monkeypatch, link)
    with pytest.raises(ar.RepoRefused) as e:
        ar.check(str(link))
    assert e.value.code == ar.DENIED and "JARVIS_DATA" in str(e.value)


# ------------------------------------------------------------------ CLI submit
def submit(capsys, *args):
    capsys.readouterr()
    code = M.main(["submit", *args])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_submit_refuses_an_unknown_repo_and_audits_it(env, capsys):
    code, out, _ = submit(capsys, "goal", "--repo", str(env.repo))
    assert code == 2 and "not in the approved-repo registry" in out and "Task not queued" in out
    assert MissionQueue(env.qdb).list() == []
    rows = audit_rows(env.audit_db)
    assert len(rows) == 1 and rows[0][0].startswith("cli:") and rows[0][1] == "deny"
    assert "task.submit refused" in rows[0][2] and "good" in rows[0][2]


def test_cli_submit_refuses_a_listed_jarvis_tree_and_audits_it(env, capsys, monkeypatch):
    target = mkdir(env.app / "core")
    approve(monkeypatch, target, env.data)
    for path in (target, env.data):
        code, out, _ = submit(capsys, "goal", "--repo", str(path))
        assert code == 2 and "can never be a task repository" in out
    assert MissionQueue(env.qdb).list() == []
    assert [r[1] for r in audit_rows(env.audit_db)] == ["deny", "deny"]


def test_cli_submit_accepts_an_approved_repo(env, capsys, monkeypatch):
    approve(monkeypatch, env.repo)
    code, out, _ = submit(capsys, "goal", "--repo", str(env.repo))
    assert code == 0
    item = MissionQueue(env.qdb).get(int(out.strip()))
    assert item.repo == os.path.realpath(str(env.repo))
    assert [r[1] for r in audit_rows(env.audit_db)] == ["allow", "info"]


def test_a_failing_registry_check_is_a_refusal(env, capsys, monkeypatch):
    """Fail closed: if the check itself breaks, nothing is queued."""
    approve(monkeypatch, env.repo)
    monkeypatch.setattr(ar, "refusal", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    code, out, _ = submit(capsys, "goal", "--repo", str(env.repo))
    assert code == 2 and "could not be made" in out
    assert MissionQueue(env.qdb).list() == []


# ------------------------------------------------------------------ POST /api/tasks
@pytest.fixture
def api(env):
    rt = SimpleNamespace(
        kill_switch=KillSwitch(os.environ["JARVIS_SAFETY_DB"], os.environ["JARVIS_HALT_FILE"]),
        autonomy=AutonomyDial(os.environ["JARVIS_AUTONOMY_DB"]),
        audit=AuditLog(env.audit_db))
    queue = MissionQueue(env.qdb)
    ctx = ApiContext(rt=rt, token=TOK, queue=queue, executive=SimpleNamespace(handle=lambda m: None))
    srv = make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield SimpleNamespace(rt=rt, queue=queue, base=f"http://127.0.0.1:{srv.server_address[1]}")
    srv.shutdown()
    srv.server_close()


def post_task(api, repo):
    req = urllib.request.Request(api.base + "/api/tasks", method="POST",
                                 data=json.dumps({"goal": "g", "repo": str(repo)}).encode(),
                                 headers={"X-Jarvis-Token": TOK})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def api_rows(api):
    return api.rt.audit.conn.execute(
        "SELECT actor, decision, reason FROM audit_log ORDER BY seq").fetchall()


def test_api_refuses_an_unknown_repo_with_403_and_audits_it(env, api):
    code, b = post_task(api, env.repo)
    assert code == 403 and "not in the approved-repo registry" in b["error"]
    assert api.queue.list() == []
    rows = api_rows(api)
    assert len(rows) == 1 and rows[0][:2] == ("api", "deny") and "task.submit refused" in rows[0][2]


@pytest.mark.parametrize("which", PROTECTED)
def test_api_refuses_each_listed_jarvis_tree(env, api, monkeypatch, which):
    tree = getattr(env, which)
    approve(monkeypatch, tree)
    code, b = post_task(api, tree)
    assert code == 403 and "can never be a task repository" in b["error"]
    assert api.queue.list() == [] and [r[1] for r in api_rows(api)] == ["deny"]


def test_api_accepts_an_approved_repo(env, api, monkeypatch):
    approve(monkeypatch, env.repo)
    code, b = post_task(api, env.repo)
    assert code == 201 and b["task"]["repo"] == os.path.realpath(str(env.repo))
    assert [r[1] for r in api_rows(api)] == ["allow", "info"]


# ------------------------------------------------------------------ isolation (defence in depth)
def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                       env=hermetic_git_env())
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def make_repo(path):
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "master")
    git(path, "config", "user.email", "user@example.invalid")
    git(path, "config", "user.name", "user")
    (path / "orig.txt").write_text("original\n")
    git(path, "add", "orig.txt")
    git(path, "commit", "-q", "-m", "fixture")
    return path


def test_prepare_refuses_an_unknown_repo_and_creates_nothing(env):
    repo = make_repo(env.tmp / "repos" / "real")
    root = env.data / iso.WORKTREES_DIR_NAME
    with pytest.raises(iso.IsolationError, match="not in the approved-repo registry"):
        iso.prepare_task_worktree(str(repo), "t1", str(root))
    assert not os.path.exists(root / "t1")
    assert git(repo, "branch", "--list", "jarvis/night/*") == ""
    assert len(git(repo, "worktree", "list").splitlines()) == 1


def test_prepare_refuses_a_listed_jarvis_tree(env, monkeypatch):
    """Even a queue row written before the registry existed (or by hand) cannot start a task on
    JARVIS's own trees: the check is made again at start."""
    own = make_repo(env.app / "selfrepo")
    approve(monkeypatch, own)
    with pytest.raises(iso.IsolationError, match="can never be a task repository"):
        iso.prepare_task_worktree(str(own), "t1", str(env.tmp / "wt"))
    assert not os.path.exists(env.tmp / "wt" / "t1")
    assert git(own, "branch", "--list", "jarvis/night/*") == ""


def test_task_scope_refuses_an_unknown_repo(env):
    repo = make_repo(env.tmp / "repos" / "real")
    with pytest.raises(iso.IsolationError, match="not in the approved-repo registry"):
        with iso.task_scope({"task": {"id": "t2", "repo": str(repo)}}):
            raise AssertionError("the block must not run")
    assert iso.active_workspace() is None


def test_prepare_accepts_an_approved_repo(env, monkeypatch):
    repo = make_repo(env.tmp / "repos" / "real")
    approve(monkeypatch, repo)
    ws = iso.prepare_task_worktree(str(repo), "t1", str(env.data / iso.WORKTREES_DIR_NAME))
    try:
        assert ws.branch == "jarvis/night/t1" and os.path.isfile(os.path.join(ws.path, "orig.txt"))
    finally:
        iso.release(ws)


# ------------------------------------------------------------------ copy cap (non-git directory)
def plain_dir(env, monkeypatch, n_files, size):
    src = mkdir(env.tmp / "repos" / "plain")
    for i in range(n_files):
        (src / f"f{i}.bin").write_bytes(b"x" * size)
    approve(monkeypatch, src)
    return src


def test_copy_mode_refuses_more_files_than_the_cap(env, monkeypatch):
    src = plain_dir(env, monkeypatch, 6, 10)
    monkeypatch.setattr(iso, "COPY_MAX_FILES", 5)
    root = env.data / iso.WORKTREES_DIR_NAME
    with pytest.raises(iso.IsolationError, match="larger than the copy cap"):
        iso.prepare_task_worktree(str(src), "c1", str(root))
    assert not os.path.exists(root / "c1")            # refused BEFORE anything was copied


def test_copy_mode_refuses_more_bytes_than_the_cap(env, monkeypatch):
    src = plain_dir(env, monkeypatch, 3, 1000)
    monkeypatch.setattr(iso, "COPY_MAX_BYTES", 2500)
    root = env.data / iso.WORKTREES_DIR_NAME
    with pytest.raises(iso.IsolationError, match="larger than the copy cap"):
        iso.prepare_task_worktree(str(src), "c2", str(root))
    assert not os.path.exists(root / "c2")


def test_copy_mode_at_the_cap_is_copied(env, monkeypatch):
    src = plain_dir(env, monkeypatch, 5, 100)
    monkeypatch.setattr(iso, "COPY_MAX_FILES", 5)
    monkeypatch.setattr(iso, "COPY_MAX_BYTES", 500)
    ws = iso.prepare_task_worktree(str(src), "c3", str(env.data / iso.WORKTREES_DIR_NAME))
    try:
        assert sorted(n for n in os.listdir(ws.path) if n != ".git") == [f"f{i}.bin" for i in range(5)]
    finally:
        iso.release(ws)


def test_the_cap_does_not_apply_to_a_git_repository(env, monkeypatch):
    repo = make_repo(env.tmp / "repos" / "real")
    approve(monkeypatch, repo)
    monkeypatch.setattr(iso, "COPY_MAX_FILES", 0)
    monkeypatch.setattr(iso, "COPY_MAX_BYTES", 0)
    ws = iso.prepare_task_worktree(str(repo), "g1", str(env.data / iso.WORKTREES_DIR_NAME))
    iso.release(ws)


# ------------------------------------------------------------------ operator CLI (own module)
def run_cli(capsys, *args):
    capsys.readouterr()
    code = ar.main(list(args))
    return code, capsys.readouterr().out


def test_operator_cli_add_list_check_remove_with_audit(env, monkeypatch, capsys):
    monkeypatch.setattr(ar, "POSIX", False)   # the Windows (ADVISORY) data-file behaviour
    assert run_cli(capsys, "check", str(env.repo))[0] == ar.EXIT_REFUSED
    code, out = run_cli(capsys, "add", str(env.repo))
    assert code == ar.EXIT_OK and "approved" in out
    assert json.loads((env.data / ar.REGISTRY_FILE).read_text())["repos"] == [os.path.realpath(str(env.repo))]
    assert run_cli(capsys, "check", str(env.repo))[0] == ar.EXIT_OK
    code, out = run_cli(capsys, "list")
    assert code == ar.EXIT_OK and "file\t" in out and "good" in out
    assert run_cli(capsys, "add", str(env.repo)) == (ar.EXIT_OK, f"already approved: {os.path.realpath(str(env.repo))}\n")
    assert run_cli(capsys, "remove", str(env.repo))[0] == ar.EXIT_OK
    assert run_cli(capsys, "check", str(env.repo))[0] == ar.EXIT_REFUSED
    rows = audit_rows(env.audit_db)
    assert [r[1] for r in rows] == ["allow", "allow"]
    assert "approved_repos.add" in rows[0][2] and "approved_repos.remove" in rows[1][2]


def test_operator_cli_never_adds_a_denied_or_missing_path(env, capsys):
    for bad in (env.data, env.app, env.tmp / "nope"):
        code, out = run_cli(capsys, "add", str(bad))
        assert code == ar.EXIT_REFUSED and "refused" in out
    assert not (env.data / ar.REGISTRY_FILE).exists()
    assert audit_rows(env.audit_db) == [] if os.path.exists(env.audit_db) else True
    assert run_cli(capsys, "bogus")[0] == ar.EXIT_USAGE
    assert run_cli(capsys)[0] == ar.EXIT_USAGE
