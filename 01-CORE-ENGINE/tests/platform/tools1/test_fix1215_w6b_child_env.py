"""fix1215 W6b round 3: JV-SEC-210 (COUNCIL-fix1215-w6b-RULING item 9, platform sites).

A sentinel ANTHROPIC_API_KEY is put in the daemon environment; every platform launch boundary
must keep it out of the child while the variables the command needs stay (positive controls).
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from jarvis_platform.tier3.ops import infrastructure
from jarvis_platform.tools import _common, deploy

SENTINEL = "sk-ant-SENTINEL-w6b-sec210"
DUMP = [sys.executable, "-c", "import json, os; print(json.dumps(dict(os.environ)))"]


@pytest.fixture
def secret_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", SENTINEL)
    monkeypatch.setenv("JARVIS_W6B_OTHER_TOKEN", SENTINEL)
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.setenv("DOCKER_HOST", "unix:///run/user/1000/docker.sock")


def _child_env(stdout: str) -> dict:
    return {k.upper(): v for k, v in json.loads(stdout.strip().splitlines()[-1]).items()}


def test_sec210_helper_keeps_only_allowlisted_names(secret_env):
    env = _common.child_env()
    assert SENTINEL not in env.values()
    assert "PATH" in {k.upper() for k in env}
    assert "SSH_AUTH_SOCK" not in env
    assert _common.child_env(_common.CHILD_ENV_SSH)["SSH_AUTH_SOCK"] == "/tmp/agent.sock"


def test_sec210_run_cmd_host_child_does_not_inherit_the_api_key(secret_env):
    res = _common.run_cmd(DUMP, timeout=60)
    assert res["ok"], res
    env = _child_env(res["stdout"])
    assert SENTINEL not in res["stdout"] and "ANTHROPIC_API_KEY" not in env
    assert "PATH" in env                                     # positive control


def test_sec210_contained_run_cmd_child_does_not_inherit_the_api_key(secret_env):
    res = _common.run_cmd(DUMP, timeout=60, isolate=True)
    assert res["ok"], res
    assert SENTINEL not in res["stdout"]
    assert "PATH" in _child_env(res["stdout"])               # positive control


def test_sec210_deploy_ssh_passes_only_the_ssh_agent_extra(secret_env, tmp_path):
    root = tmp_path / "root"
    (root / "site").mkdir(parents=True)
    (root / "site" / "i.html").write_text("x")
    seen = {}

    def runner(argv, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(argv, 0, "ok", "")

    _common.configure_workspace_root(str(root))
    deploy.configure(runner=runner)
    try:
        r = deploy.ssh({"target": "u@h.example", "remote_path": "/srv/x", "source_dir": "site"})
    finally:
        deploy.configure(runner=None)
        _common.configure_workspace_root(None)
    assert r["ok"], r
    env = seen["env"]
    assert SENTINEL not in env.values()
    assert env["SSH_AUTH_SOCK"] == "/tmp/agent.sock"         # positive control: agent login
    assert "PATH" in {k.upper() for k in env}


def test_sec210_infrastructure_default_runner_child(secret_env):
    p = infrastructure._default_runner(DUMP)
    assert p.returncode == 0, p.stderr
    env = _child_env(p.stdout)
    assert SENTINEL not in p.stdout and "ANTHROPIC_API_KEY" not in env
    assert env["DOCKER_HOST"] == "unix:///run/user/1000/docker.sock"   # positive control
    assert "PATH" in env
