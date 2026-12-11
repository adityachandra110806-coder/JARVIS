"""Council COUNCIL-m1-safety-r1 S4 (AMEND): on POSIX the approved-repo file is the root-controlled
`/etc/jarvis/approved_repos.json`; the daemon cannot add or replace an approval. Environment
approvals (JARVIS_APPROVED_REPOS, root-managed service environment) still work. Windows keeps the
data-directory file, labelled ADVISORY.

`ar.ETC_DIR` is pointed at a tmp stand-in (same rule, tmp path). The trust check's owner/group
expectations are parameters (production: root, uid/gid 0); the acceptance test passes the test
user's ids, because a test cannot create a root-owned file.
"""
import json
import os
import subprocess
import sys

import pytest

from jarvis_platform.workspace import approved_repos as ar

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="POSIX ownership/mode checks")


@pytest.fixture
def env(tmp_path, monkeypatch):
    data, etc = tmp_path / "j" / "data", tmp_path / "j" / "etc"
    data.mkdir(parents=True)
    etc.mkdir(parents=True)
    for k, v in {"JARVIS_HOME": tmp_path / "j" / "home", "JARVIS_APP": tmp_path / "j" / "app",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "j" / "halt" / "HALT",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    for k in ("JARVIS_SAFETY_DB", "JARVIS_AUTONOMY_DB"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", "")
    monkeypatch.setattr(ar, "ETC_DIR", str(etc))
    repo = tmp_path / "repos" / "good"
    (repo / ".git").mkdir(parents=True)
    return type("E", (), {"data": data, "etc": etc, "repo": repo, "tmp": tmp_path})


def test_posix_daemon_written_data_file_approves_nothing(env, monkeypatch):
    monkeypatch.setattr(ar, "POSIX", True)
    (env.data / ar.REGISTRY_FILE).write_text(json.dumps({"repos": [str(env.repo)]}))
    entries, problems = ar.approved_entries()
    assert entries == []
    assert any("ignored on POSIX" in p for p in problems)
    with pytest.raises(ar.RepoRefused) as e:
        ar.check(str(env.repo))
    assert e.value.code == ar.NOT_APPROVED and "root-owned file" in str(e.value)


def test_posix_add_and_remove_helpers_refuse_and_write_nothing(env, monkeypatch, capsys):
    monkeypatch.setattr(ar, "POSIX", True)
    for verb in ("add", "remove"):
        assert ar.main([verb, str(env.repo)]) == ar.EXIT_REFUSED
        assert "operator-only" in capsys.readouterr().out
    assert not (env.etc / ar.REGISTRY_FILE).exists() and not (env.data / ar.REGISTRY_FILE).exists()
    assert ar.refusal(str(env.repo)) is not None


def test_posix_env_approvals_still_work(env, monkeypatch, capsys):
    monkeypatch.setattr(ar, "POSIX", True)
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(env.repo))
    assert ar.check(str(env.repo)) == os.path.realpath(str(env.repo))
    assert ar.main(["check", str(env.repo)]) == ar.EXIT_OK
    assert capsys.readouterr().out.strip() == f"approved: {os.path.realpath(str(env.repo))}"
    # the always-deny list still wins over an env approval
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(env.data))
    with pytest.raises(ar.RepoRefused) as e:
        ar.check(str(env.data))
    assert e.value.code == ar.DENIED


def test_module_check_command_exit_codes(env, monkeypatch):
    """`python -m jarvis_platform.workspace.approved_repos check <path>`: 0 + `approved: <path>`
    when approved, non-zero with the reason otherwise (documented by the host runbook)."""
    run_env = dict(os.environ, JARVIS_APPROVED_REPOS=str(env.repo))
    cwd = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    p = subprocess.run([sys.executable, "-m", "jarvis_platform.workspace.approved_repos", "check",
                        str(env.repo)], cwd=cwd, env=run_env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and p.stdout.strip() == f"approved: {os.path.realpath(str(env.repo))}"
    run_env["JARVIS_APPROVED_REPOS"] = ""
    p = subprocess.run([sys.executable, "-m", "jarvis_platform.workspace.approved_repos", "check",
                        str(env.repo)], cwd=cwd, env=run_env, capture_output=True, text=True, timeout=60)
    assert p.returncode == ar.EXIT_REFUSED and "not in the approved-repo registry" in p.stdout


def test_windows_data_file_is_labelled_advisory(env, monkeypatch, capsys):
    monkeypatch.setattr(ar, "POSIX", False)
    assert ar.registry_label().startswith("ADVISORY")
    assert ar.main(["list"]) == ar.EXIT_OK
    assert "registry: ADVISORY" in capsys.readouterr().out


# ---- POSIX trust check of /etc/jarvis/approved_repos.json -------------------------------------
def _write_registry(env, mode=0o644):
    f = env.etc / ar.REGISTRY_FILE
    f.write_text(json.dumps({"repos": [str(env.repo)]}))
    os.chmod(f, mode)
    return f


def _trust(env):
    return {"trusted_uid": os.getuid(), "trusted_gid": os.getgid(), "stop_at": str(env.etc)}


@POSIX_ONLY
def test_posix_a_file_not_owned_by_root_is_ignored_and_reported(env, monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("running as root: the test file would be root-owned")
    monkeypatch.setattr(ar, "POSIX", True)
    _write_registry(env)
    entries, problems = ar.approved_entries()
    assert entries == [] and any("unsafe" in p for p in problems)
    assert ar.refusal(str(env.repo)) is not None


@POSIX_ONLY
def test_posix_a_symlinked_registry_file_is_rejected(env):
    real = env.tmp / "elsewhere.json"
    real.write_text(json.dumps({"repos": [str(env.repo)]}))
    os.symlink(real, env.etc / ar.REGISTRY_FILE)
    why = ar.trusted_file_problem(str(env.etc / ar.REGISTRY_FILE), **_trust(env))
    assert why is not None and "link" in why


@POSIX_ONLY
def test_posix_trusted_file_accepted_only_when_not_daemon_replaceable(env, monkeypatch):
    os.chmod(env.etc, 0o755)
    f = _write_registry(env)
    monkeypatch.setattr(ar, "_writable_by_daemon", lambda p: False)   # stand-in for "owned by root"
    entries, problems = ar._read_trusted_posix(str(f), **_trust(env))
    assert entries == [str(env.repo)] and problems == []
    # wrong mode on the file
    os.chmod(f, 0o664)
    assert "mode" in ar.trusted_file_problem(str(f), **_trust(env))
    os.chmod(f, 0o644)
    # a directory the daemon (or its group) can write lets the file be replaced
    os.chmod(env.etc, 0o775)
    assert "group-writable" in ar.trusted_file_problem(str(f), **_trust(env))
    os.chmod(env.etc, 0o757)
    assert "world-writable" in ar.trusted_file_problem(str(f), **_trust(env))
    os.chmod(env.etc, 0o755)
    # a second hard link
    os.link(f, env.etc / "copy.json")
    assert "hard link" in ar.trusted_file_problem(str(f), **_trust(env))
    os.remove(env.etc / "copy.json")
    # access(2) says the daemon can write it (supplementary group / ACL): rejected
    monkeypatch.setattr(ar, "_writable_by_daemon", lambda p: os.path.basename(p) == ar.REGISTRY_FILE)
    assert "writable by the daemon" in ar.trusted_file_problem(str(f), **_trust(env))
    # an extended ACL (or ACLs that cannot be checked) is rejected
    monkeypatch.setattr(ar, "_writable_by_daemon", lambda p: False)
    monkeypatch.setattr(ar, "_has_acl", lambda p: True)
    assert "ACL" in ar.trusted_file_problem(str(f), **_trust(env))
    monkeypatch.setattr(ar, "_has_acl", lambda p: None)
    assert "ACL" in ar.trusted_file_problem(str(f), **_trust(env))


@POSIX_ONLY
def test_posix_invalid_trusted_file_contributes_zero_approvals(env, monkeypatch):
    os.chmod(env.etc, 0o755)
    f = env.etc / ar.REGISTRY_FILE
    f.write_text("{not json")
    os.chmod(f, 0o644)
    monkeypatch.setattr(ar, "_writable_by_daemon", lambda p: False)
    entries, problems = ar._read_trusted_posix(str(f), **_trust(env))
    assert entries == [] and "not valid JSON" in problems[0]
    assert ar._read_trusted_posix(str(env.etc / "absent.json"), **_trust(env)) == ([], [])
