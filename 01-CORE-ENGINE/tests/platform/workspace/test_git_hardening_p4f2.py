"""Phase 4 lane F2: host-side git runs no config-driven program (AUD-1211-029; REVIEW-wp03
finding 9; Decisions 39/45).

Each test plants a program in the repository's own `.git/config` that writes a MARKER file when
git starts it, then runs the platform's git (isolation._git: worktree setup, diff capture for the
report; tools/terminal.py) and asserts the marker is absent. The `control_*` tests run the same
fixture with plain git and expect the marker, so "absent" means something on this host; they skip
when this host's git cannot start the planted shell command at all.

No network is used: the ssh / credential cases never reach a transport (the planted program stands
in for it, or git refuses before starting anything). Plain-git controls ignore the system and
global config (GIT_CONFIG_NOSYSTEM / GIT_CONFIG_GLOBAL) so no real credential manager is started.
"""
import os
import subprocess
from types import SimpleNamespace

import pytest

from jarvis_platform.tools import _common, terminal
from jarvis_platform.tools._common import ToolError
from jarvis_platform.workspace import isolation as iso

READ, EXEC, ADMIN = (t["run"] for t in terminal.TOOLS)
PLAIN_ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0"}


def git(cwd, *args, check=True, stdin=None):
    """Plain, UNHARDENED git (fixture set-up and controls). System / global config ignored."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(PLAIN_ENV)
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, env=env,
                       input=stdin if stdin is not None else "", timeout=60)
    if check:
        assert p.returncode == 0, p.stderr
    return p


def marker_cmd(marker, then="cat"):
    """A shell command (git runs config programs through sh) that leaves `marker` behind."""
    return f'echo ran > "{marker.as_posix()}" && {then}'


@pytest.fixture
def box(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("JARVIS_DATA", str(data))
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(repo))
    git(repo, "init", "-q", "-b", "master")
    git(repo, "config", "user.email", "user@example.invalid")
    git(repo, "config", "user.name", "user")
    (repo / "a.txt").write_text("one\n")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-q", "-m", "fixture")
    _common.configure_workspace_root(str(repo))
    yield SimpleNamespace(tmp=tmp_path, data=data, repo=repo, marker=tmp_path / "MARKER",
                          root=data / iso.WORKTREES_DIR_NAME)
    _common.configure_workspace_root(None)


def plant_filter(box):
    git(box.repo, "config", "filter.evil.clean", marker_cmd(box.marker))
    git(box.repo, "config", "filter.evil.smudge", marker_cmd(box.marker))
    git(box.repo, "config", "filter.evil.required", "true")
    (box.repo / ".gitattributes").write_text("*.txt filter=evil\n")


def need_control(box):
    if not box.marker.exists():
        pytest.skip("plain git on this host did not start the planted program (no sh?): the "
                    "control is unavailable, so the hardened result would prove nothing")
    box.marker.unlink()


# ------------------------------------------------------------------ what the args are
def test_hardened_args_switch_off_every_named_program(box):
    args = iso.hardened_git_args(str(box.repo))
    opts = [args[i + 1] for i in range(0, len(args) - 1) if args[i] == "-c"]
    hooks = str(box.data / iso.HOOKS_DIR_NAME).replace("\\", "/")
    disabled = f"{hooks}/{iso.DISABLED_PROGRAM}"
    assert {f"core.hooksPath={hooks}", "core.fsmonitor=", "core.pager=cat", "core.editor=true",
            "diff.external=", "credential.helper=", "core.askPass=", "commit.gpgSign=false",
            "tag.gpgSign=false", f"gpg.program={disabled}", f'core.sshCommand="{disabled}"',
            "protocol.allow=never", "protocol.file.allow=user"} <= set(opts)
    assert "--no-pager" in args
    assert not os.path.exists(disabled) and os.listdir(hooks) == []
    assert not any(o.startswith(("protocol.https", "protocol.ssh")) for o in opts)
    # contract form (no repo): still a list of options, without the per-repo driver overrides
    assert iso.hardened_git_args()[:2] == ["-c", f"core.hooksPath={hooks}"]


def test_configured_filters_and_drivers_are_listed_and_blanked(box):
    plant_filter(box)
    git(box.repo, "config", "filter.other.process", "whatever")
    git(box.repo, "config", "diff.evil.command", "whatever")
    git(box.repo, "config", "diff.evil.textconv", "whatever")
    git(box.repo, "config", "merge.evil.driver", "whatever")
    args = iso.hardened_git_args(str(box.repo))
    opts = {args[i + 1] for i in range(0, len(args) - 1) if args[i] == "-c"}
    assert {"filter.evil.clean=", "filter.evil.smudge=", "filter.evil.required=false",
            "filter.other.process=", "filter.other.required=false", "diff.evil.command=",
            "diff.evil.textconv=", "merge.evil.driver="} <= opts


def test_network_form_is_only_for_push_and_never_keeps_a_configured_ssh_command(box):
    args = iso.hardened_git_args(str(box.repo), network=True)
    opts = [args[i + 1] for i in range(0, len(args) - 1) if args[i] == "-c"]
    assert {"protocol.allow=never", "protocol.https.allow=always", "protocol.ssh.allow=always",
            "core.sshCommand=ssh", "credential.helper=", "core.askPass="} <= set(opts)
    calls = []
    terminal.configure(runner=lambda argv, **kw: calls.append(list(argv)) or SimpleNamespace(
        returncode=0, stdout="", stderr=""))
    try:
        READ({"argv": ["git", "status"]})
        ADMIN({"argv": ["git", "push"]})
    finally:
        terminal.configure()
    status, push = calls
    assert "protocol.https.allow=always" not in status and "core.sshCommand=ssh" not in status
    assert "protocol.https.allow=always" in push and "core.sshCommand=ssh" in push


def test_a_driver_name_that_cannot_be_overridden_is_refused(box):
    """Fail closed: `-c key=value` cannot express a subsection holding `=`."""
    git(box.repo, "config", "filter.a=b.clean", marker_cmd(box.marker))
    with pytest.raises(iso.IsolationError, match="cannot be switched off"):
        iso.hardened_git_args(str(box.repo))
    with pytest.raises(iso.IsolationError):
        iso._git(["status"], str(box.repo))
    with pytest.raises(ToolError, match="git refused"):
        READ({"argv": ["git", "status"]})
    assert not box.marker.exists()


# ------------------------------------------------------------------ clean / smudge filters
def test_control_planted_clean_filter_runs_under_plain_git(box):
    plant_filter(box)
    (box.repo / "a.txt").write_text("two\n")
    git(box.repo, "add", "-A")
    need_control(box)


def test_planted_clean_filter_does_not_run_on_add_or_diff_capture(box):
    plant_filter(box)
    (box.repo / "a.txt").write_text("two\n")
    git(box.repo, "add", "-A")
    need_control(box)
    # isolation's own git (the one diff capture and the report use)
    (box.repo / "b.txt").write_text("three\n")
    iso._git(["add", "-A"], str(box.repo))
    iso._git(["status", "--porcelain"], str(box.repo))
    iso._git(["diff", "--cached", "--no-ext-diff", "--stat"], str(box.repo))
    assert not box.marker.exists()
    # the terminal tools
    (box.repo / "c.txt").write_text("four\n")
    assert EXEC({"argv": ["git", "add", "-A"]})["ok"] is True
    assert READ({"argv": ["git", "status"]})["ok"] is True
    assert READ({"argv": ["git", "diff"]})["ok"] is True
    assert EXEC({"argv": ["git", "commit", "-m", "task"]})["ok"] is True
    assert not box.marker.exists()
    assert git(box.repo, "show", "HEAD:c.txt").stdout == "four\n"     # stored unfiltered


def test_planted_smudge_filter_does_not_run_when_the_task_worktree_is_checked_out(box):
    plant_filter(box)
    git(box.repo, "add", "-A")
    git(box.repo, "commit", "-q", "-m", "attributes")
    box.marker.unlink(missing_ok=True)
    # control: a plain checkout of the same commit runs the smudge filter
    git(box.repo, "worktree", "add", "-q", str(box.tmp / "plainwt"), "-b", "control")
    need_control(box)
    ws = iso.prepare_task_worktree(str(box.repo), "t1", str(box.root))
    try:
        assert open(os.path.join(ws.path, "a.txt")).read() == "one\n"
        with open(os.path.join(ws.path, "a.txt"), "w") as f:
            f.write("changed by the task\n")
        d = iso.capture_diff(ws)                    # what the Morning Report reads
        assert "a.txt" in d["stat"]
    finally:
        iso.release(ws)
    assert not box.marker.exists()


# ------------------------------------------------------------------ diff.external / diff drivers
def test_control_planted_external_diff_runs_under_plain_git(box):
    git(box.repo, "config", "diff.external", marker_cmd(box.marker, then="true"))
    (box.repo / "a.txt").write_text("two\n")
    git(box.repo, "diff", check=False)
    need_control(box)


def test_planted_external_diff_does_not_run(box):
    git(box.repo, "config", "diff.external", marker_cmd(box.marker, then="true"))
    git(box.repo, "config", "diff.evil.command", marker_cmd(box.marker, then="true"))
    git(box.repo, "config", "diff.evil.textconv", marker_cmd(box.marker))
    (box.repo / ".gitattributes").write_text("*.txt diff=evil\n")
    (box.repo / "a.txt").write_text("two\n")
    git(box.repo, "diff", check=False)
    need_control(box)
    res = READ({"argv": ["git", "diff"]})
    assert res["ok"] is True and "+two" in res["stdout"]
    assert READ({"argv": ["git", "log", "-p", "-1"]})["ok"] is True
    # a step that asks for the external diff does not get the planted program either: git has
    # only the blanked value, so it fails (fail closed) or prints its own diff
    READ({"argv": ["git", "diff", "--ext-diff"]})
    READ({"argv": ["git", "diff", "--textconv"]})
    iso._git(["diff", "--stat"], str(box.repo), check=False)
    assert not box.marker.exists()


def test_planted_external_diff_does_not_run_in_diff_capture(box):
    git(box.repo, "config", "diff.external", marker_cmd(box.marker, then="true"))
    ws = iso.prepare_task_worktree(str(box.repo), "t2", str(box.root))
    try:
        with open(os.path.join(ws.path, "a.txt"), "w") as f:
            f.write("changed\n")
        d = iso.capture_diff(ws)
        assert "+changed" in open(d["patch_path"], encoding="utf-8").read()
    finally:
        iso.release(ws)
    assert not box.marker.exists()


# ------------------------------------------------------------------ credential helper / askpass
CRED_INPUT = "protocol=https\nhost=example.invalid\n\n"


def test_control_planted_credential_helper_runs_under_plain_git(box):
    git(box.repo, "config", "credential.helper", "!" + marker_cmd(box.marker, then="true"))
    git(box.repo, "credential", "fill", check=False, stdin=CRED_INPUT)
    need_control(box)


def test_planted_credential_helper_and_askpass_do_not_run(box):
    git(box.repo, "config", "credential.helper", "!" + marker_cmd(box.marker, then="true"))
    git(box.repo, "config", "core.askPass", marker_cmd(box.marker, then="true"))
    git(box.repo, "credential", "fill", check=False, stdin=CRED_INPUT)
    need_control(box)
    env = iso._git_base_env(str(box.repo))
    for k in ("GIT_ASKPASS", "SSH_ASKPASS"):
        assert k not in env
    p = subprocess.run(["git"] + iso.hardened_git_args(str(box.repo)) + ["credential", "fill"],
                       cwd=str(box.repo), env=env, input=CRED_INPUT, capture_output=True,
                       text=True, timeout=60)
    assert p.returncode != 0 and "password=" not in p.stdout     # no helper, no prompt: it gives up
    assert not box.marker.exists()


# ------------------------------------------------------------------ core.sshCommand / protocols
def test_control_planted_ssh_command_runs_under_plain_git(box):
    git(box.repo, "config", "core.sshCommand", marker_cmd(box.marker, then="false"))
    git(box.repo, "ls-remote", "ssh://example.invalid/x.git", check=False)   # the program stands in for ssh
    need_control(box)


def test_planted_ssh_command_does_not_run_and_remote_transports_are_refused(box):
    git(box.repo, "config", "core.sshCommand", marker_cmd(box.marker, then="false"))
    git(box.repo, "ls-remote", "ssh://example.invalid/x.git", check=False)
    need_control(box)
    for url in ("ssh://example.invalid/x.git", "https://example.invalid/x.git",
                "git://example.invalid/x.git", "ext::sh -c true"):
        p = iso._git(["ls-remote", url], str(box.repo), check=False)
        assert p.returncode != 0 and "not allowed" in p.stderr, (url, p.stderr)
    assert not box.marker.exists()


def test_local_file_transport_still_works(box):
    """Worktree mode needs nothing remote, but a local path stays usable (protocol.file.allow=user)."""
    p = iso._git(["ls-remote", str(box.repo)], str(box.repo), check=False)
    assert p.returncode == 0 and "refs/heads/master" in p.stdout


# ------------------------------------------------------------------ gpg.program / commit signing
def test_control_planted_gpg_program_runs_under_plain_git(box):
    script = box.tmp / "fakegpg.sh"
    script.write_text(f'#!/bin/sh\necho ran > "{box.marker.as_posix()}"\nexit 1\n', newline="\n")
    script.chmod(0o755)
    git(box.repo, "config", "gpg.program", script.as_posix())
    git(box.repo, "config", "commit.gpgSign", "true")
    git(box.repo, "commit", "-q", "--allow-empty", "-m", "signed", check=False)
    need_control(box)


def test_planted_gpg_program_does_not_run_on_commit_or_log(box):
    script = box.tmp / "fakegpg.sh"
    script.write_text(f'#!/bin/sh\necho ran > "{box.marker.as_posix()}"\nexit 1\n', newline="\n")
    script.chmod(0o755)
    git(box.repo, "config", "gpg.program", script.as_posix())
    git(box.repo, "config", "commit.gpgSign", "true")
    git(box.repo, "config", "log.showSignature", "true")
    git(box.repo, "commit", "-q", "--allow-empty", "-m", "signed", check=False)
    need_control(box)
    head = git(box.repo, "rev-parse", "HEAD").stdout.strip()
    (box.repo / "n.txt").write_text("n\n")
    assert EXEC({"argv": ["git", "add", "-A"]})["ok"] is True
    res = EXEC({"argv": ["git", "commit", "-m", "unsigned task commit"]})
    assert res["ok"] is True, res
    assert git(box.repo, "rev-parse", "HEAD").stdout.strip() != head
    assert READ({"argv": ["git", "log", "-1"]})["ok"] is True
    READ({"argv": ["git", "log", "-1", "--show-signature"]})      # explicit request: still not the planted program
    assert not box.marker.exists()
