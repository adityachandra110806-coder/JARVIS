"""Audit 2026-12-10 fixes (P4 top-level tools)."""
import os
import subprocess
import sys
import types

import pytest

from jarvis_platform.tools import _common, code, memory_recall, security, terminal
from jarvis_platform.tools._common import ToolError

READ, EXEC, ADMIN = (t["run"] for t in terminal.TOOLS)


@pytest.fixture
def fake_runner():
    calls = []

    def runner(argv, **kw):
        calls.append((list(argv), kw))
        return types.SimpleNamespace(returncode=0, stdout="ok", stderr="")
    terminal.configure(runner=runner)
    yield calls
    terminal.configure()


# ---- item 9: python -m pip is not a tier-2 (or any python -m) command
def test_python_m_pip_refused_at_every_tier(fake_runner):
    for run in (READ, EXEC, ADMIN):
        with pytest.raises(ToolError) as ei:
            run({"argv": ["python", "-m", "pip", "install", "some-package"]})
        assert "only for pytest" not in str(ei.value)             # the old misleading message
    with pytest.raises(ToolError, match="python -m pip refused"):
        ADMIN({"argv": ["python", "-m", "pip", "install", "x"]})
    assert fake_runner == []
    assert ADMIN({"argv": ["pip", "install", "x"]})["ok"]         # tier 3 spelling still exists
    with pytest.raises(ToolError):
        EXEC({"argv": ["pip", "install", "x"]})


# ---- item 10: python -m pytest runs workspace code -> tier 3 only, scrubbed env, no cache
def test_python_m_pytest_refused_at_tier2_allowed_at_tier3(fake_runner, monkeypatch):
    monkeypatch.setenv("JARVIS_FAKE_API_KEY", "sk-should-not-leak")
    with pytest.raises(ToolError, match="tier 3"):
        EXEC({"argv": ["python", "-m", "pytest", "-q"]})
    assert fake_runner == []
    assert ADMIN({"argv": ["python", "-m", "pytest", "-q"]})["ok"]
    argv, kw = fake_runner[0]
    # P4 containment: same isolated pytest command, now started through the containment bootstrap.
    # JV-SEC-759: `-S` next to `-I` (no .pth / site customizer runs before the hook); every
    # downstream offset is one higher than in the legacy argv (pinned below as a strict xfail).
    assert argv[:3] == [sys.executable, "-I", "-S"] and argv[3].endswith("_containment_boot.py")
    assert argv[5:9] == ["-m", "pytest", "-p", "no:cacheprovider"]
    # REVIEW-FIX-P4-38f7479 #7: pytest never reads a config file above the working directory
    assert argv[9] == "--rootdir" and argv[11] == "-c" and argv[13] == "--confcutdir"
    assert argv[10] == argv[14] and argv[15:] == ["-q"]
    assert "JARVIS_FAKE_API_KEY" not in kw["env"] and "sk-should-not-leak" not in str(kw["env"])
    with pytest.raises(ToolError, match="pytest only"):
        ADMIN({"argv": ["python", "-m", "http.server"]})


@pytest.mark.xfail(strict=True, reason="JV-SEC-759: legacy argv pin (`-I` without `-S`, bootstrap "
                                       "at argv[2]); the launcher now passes `-I -S`")
def test_legacy_pytest_argv_without_dash_s_pin(fake_runner):
    """The pre-JV-SEC-759 positional assertions, split out unchanged (including the downstream
    offsets). They pin the old defect, so they must keep failing."""
    assert ADMIN({"argv": ["python", "-m", "pytest", "-q"]})["ok"]
    argv, _kw = fake_runner[0]
    assert argv[:2] == [sys.executable, "-I"] and argv[2].endswith("_containment_boot.py")
    assert argv[4:8] == ["-m", "pytest", "-p", "no:cacheprovider"]
    assert argv[8] == "--rootdir" and argv[10] == "-c" and argv[12] == "--confcutdir"
    assert argv[9] == argv[13] and argv[14:] == ["-q"]


def test_every_terminal_command_gets_scrubbed_env(fake_runner, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret")
    monkeypatch.setenv("JARVIS_AUDIT_DB", "/srv/x.db")
    READ({"argv": ["git", "status"]})
    EXEC({"argv": ["git", "add", "a.txt"]})
    for _argv, kw in fake_runner:
        assert set(kw["env"]) <= set(terminal._ENV_KEEP) | {"PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE",
                                                           "GIT_TERMINAL_PROMPT",
                                                           # WP-03 hardened git (AUD-1211-029): fixed
                                                           # values, nothing inherited
                                                           "GIT_CONFIG_NOSYSTEM", "GIT_CEILING_DIRECTORIES"}
        assert "sk-ant-secret" not in str(kw["env"])


@pytest.mark.usefixtures("host_containment")   # W2-A: trusted host-path opt-in
def test_tier3_pytest_real_run_conftest_cannot_see_daemon_env(tmp_path, monkeypatch):
    """REAL subprocess: a workspace conftest.py runs (that is why this is tier 3), but the daemon's
    secret env var is not visible to it and no .pytest_cache is written."""
    pytest.importorskip("pytest")
    monkeypatch.setenv("JARVIS_FAKE_API_KEY", "sk-should-not-leak")
    (tmp_path / "conftest.py").write_text(
        "import os\nopen('seen.txt', 'w').write(repr(os.environ.get('JARVIS_FAKE_API_KEY')))\n")
    (tmp_path / "test_x.py").write_text("def test_x():\n    assert True\n")
    terminal.configure()
    r = ADMIN({"argv": ["python", "-m", "pytest", "-q"], "timeout": 100})
    if r["returncode"] != 0 and "No module named pytest" in r["stderr"]:
        pytest.skip("pytest not importable in isolated mode on this host")
    assert r["ok"], r
    assert (tmp_path / "seen.txt").read_text() == "None"
    assert not (tmp_path / ".pytest_cache").exists()


# ---- item 12: security_scan
SECRETS = 'AWS = "AKIAABCDEFGHIJKLMNOP"\npassword = "hunter2hunter2xx"\nGITHUB_TOKEN="ghp_abcdefghijklmnopqrstuvwxyz0123456789"\n'


def test_security_scan_single_file_and_prefixed_token(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "cfg.py").write_text(SECRETS)
    (root / "clean.py").write_text("x = 1\n")
    (root / "notes.conf").write_text('DB_PASSWORD = "correct-horse-battery"\n')
    security.configure([str(root)])
    whole = security.run({"path": str(root)})
    lines = {(f["path"], f["line"]) for f in whole["findings"]}
    assert {("cfg.py", 1), ("cfg.py", 2), ("cfg.py", 3)} <= lines     # the ghp_ line is found
    assert any(f["kind"] == "github_token" for f in whole["findings"])
    single = security.run({"path": str(root / "cfg.py")})            # used to report count 0
    assert single["count"] >= 3 and {f["line"] for f in single["findings"]} == {1, 2, 3}
    assert security.run({"path": str(root / "clean.py")})["count"] == 0
    assert security.run({"path": str(root / "notes.conf")})["count"] == 1   # explicit file, any extension
    assert all(set(f) == {"path", "line", "kind"} for f in whole["findings"])   # excerpts withheld


# ---- item 13: clean refusals for bad params
@pytest.mark.parametrize("timeout", ["5", -1, 0, 1000, True, None])
def test_terminal_bad_timeout_is_a_clean_refusal(fake_runner, timeout):
    with pytest.raises(ToolError, match="timeout"):
        READ({"argv": ["git", "status"], "timeout": timeout})
    assert fake_runner == []


@pytest.mark.parametrize("iters", ["abc", -1, 0, True, 1.5])
def test_code_fix_loop_bad_max_iterations_is_a_clean_refusal(iters):
    ran = []
    code.configure(runner=lambda argv, **k: ran.append(argv) or types.SimpleNamespace(
        returncode=0, stdout="", stderr=""))
    try:
        with pytest.raises(ToolError, match="max_iterations"):
            code.loop({"source": "print(1)", "max_iterations": iters})
        assert ran == []
    finally:
        code.configure()


@pytest.mark.parametrize("limit", ["abc", -3, 0, True, None])
def test_memory_recall_bad_limit_is_a_clean_refusal(limit):
    with pytest.raises(ToolError, match="limit"):
        memory_recall.run({"namespace": "n", "query": "q", "limit": limit})


def test_memory_recall_non_dict_params_is_a_clean_refusal():
    with pytest.raises(ToolError):
        memory_recall.run(None)


# ---- item 13: no shared-temp default workspace
def test_unset_workspace_refuses_instead_of_shared_temp(monkeypatch):
    _common.configure_workspace_root(None)
    monkeypatch.delenv("JARVIS_WORKSPACE", raising=False)
    with pytest.raises(ToolError, match="no workspace configured"):
        _common.workspace_root()
    with pytest.raises(ToolError, match="no workspace configured"):
        READ({"argv": ["git", "status"]})
    monkeypatch.setenv("JARVIS_WORKSPACE", "   ")
    with pytest.raises(ToolError):
        _common.workspace_root()


# ---- item 11: app_write_files reachable in production, tier 2
def test_app_write_files_registered_in_production_dispatcher(tmp_path):
    from jarvis_platform.__main__ import production_dispatcher
    d = production_dispatcher()
    assert "app_write_files" in d.actions and d.tier("app_write_files") == 2
    d({"action": "app_scaffold", "risk_tier": 1, "args": {"name": "demo_app", "description": "d"}})
    res = d({"action": "app_write_files", "risk_tier": 2,
             "args": {"name": "demo_app", "files": [{"path": "extra.py", "content": "X = 1\n"}]}})
    assert res["ok"] and os.path.isfile(os.path.join(str(tmp_path), "demo_app", "extra.py"))
    with pytest.raises(Exception):                                 # one folder: no escape
        d({"action": "app_write_files", "risk_tier": 2,
           "args": {"name": "demo_app", "files": [{"path": "../evil.py", "content": "x"}]}})
    assert not os.path.exists(os.path.join(str(tmp_path), "evil.py"))
