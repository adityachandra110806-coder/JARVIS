"""WP-04 container sandbox: hermetic unit tests (no container engine needed).

What is tested here is the argv the runner builds, its refusals, the timeout/stop/reap handling
against a TEST-ONLY fake *process launcher* (the engine CLI is never started), engine detection,
and the run_cmd routing hook. Whether the flags really confine code on a host is the job of
tests/test_sandbox_validation_docker.py (requires_docker).
"""
from __future__ import annotations

import io
import os
import subprocess

import pytest

import jarvis_platform.sandbox as sandbox
from jarvis_platform.sandbox import (SANDBOX_LABEL, SandboxRefused, SandboxResult, SandboxRunner,
                                     SandboxUnavailable)
from jarvis_platform.sandbox import docker as sbx_docker
from jarvis_platform.sandbox import routing
from jarvis_platform.sandbox.docker import DockerRunner, detect_engine
from jarvis_platform.tools import _common, code, terminal

ENGINE = "/usr/bin/docker"


# ---------------------------------------------------------------- test-only fake process launcher
class FakeProc:
    def __init__(self, rc=0, out=b"", err=b"", hang=False):
        self.stdout, self.stderr = io.BytesIO(out), io.BytesIO(err)
        self._rc, self.returncode, self.hang, self.killed = rc, None, hang, False

    def release(self, rc):
        self.hang, self._rc = False, rc

    def wait(self, timeout=None):
        if self.hang:
            raise subprocess.TimeoutExpired("engine", timeout)
        self.returncode = self._rc
        return self._rc

    def kill(self):
        self.killed = True
        self.release(-9)


class FakeLauncher:
    """Stands in for subprocess.Popen on the ENGINE CLI only. Records every argv."""

    def __init__(self, run_proc=None, ps_out=b"", image_rc=0, fail=False, info_out=b"", info_rc=0):
        self.calls, self.run_proc, self.ps_out = [], run_proc or FakeProc(), ps_out
        self.image_rc, self.fail = image_rc, fail
        self.info_out, self.info_rc = info_out, info_rc

    def __call__(self, argv):
        self.calls.append(list(argv))
        if self.fail:
            raise FileNotFoundError(argv[0])
        verb = argv[1]
        if verb == "run":
            return self.run_proc
        if verb == "kill":
            self.run_proc.release(137)          # the engine killed the container
            return FakeProc(out=("\n".join(argv[2:]) + "\n").encode())
        if verb == "rm":
            return FakeProc(out=("\n".join(argv[3:]) + "\n").encode())
        if verb == "ps":
            return FakeProc(out=self.ps_out)
        if verb == "image":
            return FakeProc(rc=self.image_rc)
        if verb == "info":
            return FakeProc(rc=self.info_rc, out=self.info_out)
        raise AssertionError(f"unexpected engine call: {argv}")

    def verbs(self):
        return [c[1] for c in self.calls]


def make(launcher=None, **kw):
    kw.setdefault("user", "1000:1000")
    kw.setdefault("sleeper", lambda s: None)             # cleanup waits are not slept in tests
    return DockerRunner(ENGINE, launcher=launcher or FakeLauncher(), **kw)


def opt(argv, flag):
    """All values given for `flag` in the engine part of the argv."""
    return [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == flag]


@pytest.fixture
def wd(tmp_path):
    d = tmp_path / "ws"
    d.mkdir()
    return str(d)


def link_dir(target, link):
    """A directory symlink, or on Windows without the symlink privilege a junction. Skips the
    test when neither can be made."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    try:
        import _winapi
        _winapi.CreateJunction(target, link)
    except (ImportError, AttributeError, OSError):
        pytest.skip("cannot create a symlink or junction on this host")


@pytest.fixture(autouse=True)
def _clean_state():
    sandbox.reset_runner_cache()
    yield
    sandbox.reset_runner_cache()
    with routing._lock:
        routing._workspaces.clear()
    _common.configure_workspace_root(None)


# ---------------------------------------------------------------- contract
def test_contract_shapes():
    assert SANDBOX_LABEL == "sandbox-enforced (tested config)"
    r = SandboxResult(ok=True, returncode=0, stdout="", stderr="", timed_out=False,
                      sandboxed=True, label=SANDBOX_LABEL)
    with pytest.raises(Exception):
        r.ok = False                                     # frozen
    assert isinstance(make(), SandboxRunner)
    assert list(SandboxResult.__dataclass_fields__) == [
        "ok", "returncode", "stdout", "stderr", "timed_out", "sandboxed", "label"]


# ---------------------------------------------------------------- argv: every flag
def test_run_argv_has_every_hardening_flag(wd):
    r = make(pids_limit=64, memory="512m", cpus="0.5", image="jarvis-sandbox:py312")
    a = r.build_run_argv(["python", "-I", "x.py"], workdir=wd, task_id="task-1")
    real = os.path.realpath(wd)
    assert a[:2] == [ENGINE, "run"]
    assert "--rm" in a
    assert opt(a, "--pull") == ["never"]
    assert opt(a, "--network") == ["none"]
    assert "--read-only" in a
    assert opt(a, "--tmpfs") == ["/tmp:rw,noexec,nosuid,nodev,size=64m"]
    assert opt(a, "--user") == ["1000:1000"]
    assert opt(a, "--cap-drop") == ["ALL"]
    assert opt(a, "--security-opt") == ["no-new-privileges"]
    assert opt(a, "--pids-limit") == ["64"]
    assert opt(a, "--memory") == ["512m"] and opt(a, "--memory-swap") == ["512m"]
    assert opt(a, "--cpus") == ["0.5"]
    assert opt(a, "--workdir") == ["/work"]
    assert opt(a, "--label") == ["jarvis.sandbox=1", "jarvis.task=task-1",
                                 f"jarvis.controller={sandbox.controller_id()}"]   # Council S1
    # F7: the engine-side log is bounded (a print loop must not fill the host disk)
    assert opt(a, "--log-driver") == ["json-file"]
    assert opt(a, "--log-opt") == ["max-size=1m", "max-file=1"]
    name = opt(a, "--name")
    assert len(name) == 1 and name[0].startswith("jarvis-sbx-task-1-")
    # the image, then the command, are the tail: nothing of the command is parsed as a flag
    assert a[-8:] == ["jarvis-sandbox:py312", "/usr/bin/timeout", "-s", "KILL", "3605",
                      "python", "-I", "x.py"]
    # exactly one mount, the workdir at /work, read-write
    mounts = opt(a, "--mount")
    assert len(mounts) == 1
    assert mounts[0].startswith("type=bind,source=") and mounts[0].endswith(",target=/work")
    assert os.path.normcase(mounts[0][len("type=bind,source="):-len(",target=/work")]) \
        == os.path.normcase(real)
    assert "readonly" not in mounts[0] and ",ro" not in mounts[0]


def test_run_argv_has_no_dangerous_flag_and_no_engine_socket(wd):
    a = make().build_run_argv(["python", "-c", "pass"], workdir=wd, task_id="t1")
    engine_part = a[:a.index("jarvis-sandbox:py312")]
    for bad in ("--privileged", "-v", "--volume", "--volumes-from", "--cap-add", "--device",
                "--pid", "--ipc", "--uts", "--userns", "--env-file", "--add-host", "-p",
                "--publish", "-P", "--detach", "-d", "--restart"):
        assert bad not in engine_part, bad
    assert not any("docker.sock" in x or "podman.sock" in x for x in a)
    assert sum(1 for x in engine_part if x in ("--mount", "--tmpfs")) == 2


def test_names_are_unique_per_run(wd):
    r = make()
    n1 = opt(r.build_run_argv(["a"], workdir=wd, task_id="t"), "--name")
    n2 = opt(r.build_run_argv(["a"], workdir=wd, task_id="t"), "--name")
    assert n1 != n2


def test_no_task_id_gets_reserved_label(wd):
    a = make().build_run_argv(["a"], workdir=wd)
    assert "jarvis.task=_none" in opt(a, "--label")
    with pytest.raises(SandboxRefused):
        make().build_run_argv(["a"], workdir=wd, task_id="_none")   # not a valid real id


@pytest.mark.parametrize("bad", ["", "a b", "x;y", "--rm", "a/b", "é", "a" * 65, 7])
def test_bad_task_id_refused(wd, bad):
    with pytest.raises(SandboxRefused):
        make().build_run_argv(["a"], workdir=wd, task_id=bad)


# ---------------------------------------------------------------- network
def test_network_true_refused_without_constructor_flag(wd):
    launcher = FakeLauncher()
    r = make(launcher)
    with pytest.raises(SandboxRefused, match="network"):
        r.run(["python", "x.py"], workdir=wd, timeout_s=5, network=True)
    assert launcher.calls == []                          # nothing was started


@pytest.mark.parametrize("truthy", [1, "yes", "true", object()])
def test_allow_network_needs_the_literal_true(wd, truthy):
    r = make(allow_network=truthy)
    assert r.allow_network is False
    with pytest.raises(SandboxRefused):
        r.build_run_argv(["a"], workdir=wd, network=True)


def test_network_value_must_be_bool(wd):
    with pytest.raises(SandboxRefused):
        make(allow_network=True).build_run_argv(["a"], workdir=wd, network="none")


def test_network_allowed_only_with_both_flags(wd):
    r = make(allow_network=True)
    assert opt(r.build_run_argv(["a"], workdir=wd), "--network") == ["none"]    # still off by default
    assert opt(r.build_run_argv(["a"], workdir=wd, network=True), "--network") == ["bridge"]
    assert "host" not in opt(r.build_run_argv(["a"], workdir=wd, network=True), "--network")


def test_get_runner_never_enables_network(monkeypatch):
    monkeypatch.setattr(sbx_docker, "detect_engine", lambda env=None, which=None: ("docker", ENGINE))
    monkeypatch.setattr(DockerRunner, "usable", lambda self: True)
    r = sandbox._build_runner({"JARVIS_SANDBOX_ALLOW_NETWORK": "1", "JARVIS_SANDBOX_NETWORK": "1"})
    assert isinstance(r, DockerRunner) and r.allow_network is False


# ---------------------------------------------------------------- env allowlist
def test_env_is_allowlist_only(wd):
    env = {"LANG": "C.UTF-8", "TZ": "UTC", "ANTHROPIC_API_KEY": "sk-secret", "PATH": "C:\\py",
           "JARVIS_AUDIT_DB": "/srv/x.db", "HOME": "C:\\Users\\someone", "TMPDIR": "/host/tmp",
           "HTTP_PROXY": "http://127.0.0.1:9", "PYTHONPATH": "/evil", "LD_PRELOAD": "/x.so"}
    a = make().build_run_argv(["a"], workdir=wd, env=env)
    got = dict(e.split("=", 1) for e in opt(a, "-e"))
    assert got == {"LANG": "C.UTF-8", "TZ": "UTC", "HOME": "/tmp", "TMPDIR": "/tmp",
                   "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}
    assert not any("sk-secret" in x for x in a)
    assert "--env-file" not in a and "--env" not in a


def test_daemon_environment_is_not_forwarded(wd, monkeypatch):
    monkeypatch.setenv("JARVIS_TEST_SECRET_TOKEN", "do-not-leak")
    monkeypatch.setenv("LANG", "xx_XX")                  # allowlisted key, but not passed by the caller
    a = make().build_run_argv(["a"], workdir=wd, env=None)
    assert not any("do-not-leak" in x or "xx_XX" in x for x in a)
    # only KEY=VALUE forms: a bare `-e KEY` would make the engine copy the daemon's value
    assert all("=" in e for e in opt(a, "-e"))


def test_custom_env_allowlist_and_bad_values(wd):
    r = make(env_allowlist=("FOO",))
    got = dict(e.split("=", 1) for e in opt(
        r.build_run_argv(["a"], workdir=wd, env={"FOO": "1", "LANG": "C"}), "-e"))
    assert got["FOO"] == "1" and "LANG" not in got
    with pytest.raises(SandboxRefused):
        r.build_run_argv(["a"], workdir=wd, env={"FOO": "a\nb"})
    with pytest.raises(SandboxRefused):
        r.build_run_argv(["a"], workdir=wd, env={"FOO": 5})
    with pytest.raises(ValueError):
        make(env_allowlist=("BAD=KEY",))


# ---------------------------------------------------------------- workdir / cwd / argv refusals
def test_workdir_must_be_real_non_root_directory(tmp_path, wd):
    r = make()
    with pytest.raises(SandboxRefused):
        r.build_run_argv(["a"], workdir=str(tmp_path / "missing"))
    f = tmp_path / "file.txt"
    f.write_text("x")
    with pytest.raises(SandboxRefused):
        r.build_run_argv(["a"], workdir=str(f))
    with pytest.raises(SandboxRefused):
        r.build_run_argv(["a"], workdir=os.path.abspath(os.sep))
    with pytest.raises(SandboxRefused):
        r.build_run_argv(["a"], workdir="")
    comma = tmp_path / "a,b"
    comma.mkdir()
    with pytest.raises(SandboxRefused):                  # would inject a second mount option
        r.build_run_argv(["a"], workdir=str(comma))


def test_workdir_holding_an_engine_socket_is_refused(wd):
    open(os.path.join(wd, "docker.sock"), "w").close()
    with pytest.raises(SandboxRefused, match="socket"):
        make().build_run_argv(["a"], workdir=wd)


def test_cwd_maps_inside_work_and_cannot_escape(tmp_path, wd):
    sub = os.path.join(wd, "pkg", "tests")
    os.makedirs(sub)
    r = make()
    assert opt(r.build_run_argv(["a"], workdir=wd, cwd=sub), "--workdir") == ["/work/pkg/tests"]
    assert opt(r.build_run_argv(["a"], workdir=wd, cwd=wd), "--workdir") == ["/work"]
    with pytest.raises(SandboxRefused):
        r.build_run_argv(["a"], workdir=wd, cwd=str(tmp_path))
    with pytest.raises(SandboxRefused):
        r.build_run_argv(["a"], workdir=wd, cwd=os.path.join(wd, "..", ".."))
    assert len(opt(r.build_run_argv(["a"], workdir=wd, cwd=sub), "--mount")) == 1


@pytest.mark.parametrize("bad", [[], "python x.py", ["python", 3], ["a\x00b"], [""], None])
def test_bad_argv_refused(wd, bad):
    with pytest.raises(SandboxRefused):
        make().build_run_argv(bad, workdir=wd)


@pytest.mark.parametrize("kw", [
    {"user": "0"}, {"user": "0:0"}, {"user": "root"}, {"user": "1000:1000 --privileged"},
    {"image": "--privileged"}, {"image": "img name"}, {"image": ""},
    {"pids_limit": 0}, {"pids_limit": True}, {"pids_limit": "64"}, {"pids_limit": 100000},
    {"memory": "-1"}, {"memory": "lots"}, {"memory": "0"}, {"cpus": "0"}, {"cpus": "all"},
    {"engine_kind": "nerdctl"}, {"output_cap": 0}])
def test_constructor_refuses_bad_configuration(kw):
    with pytest.raises(ValueError):
        make(**kw)


def test_engine_path_is_bound_at_construction(wd):
    r = make()
    a = r.build_run_argv(["docker", "run", "--privileged"], workdir=wd)
    assert a[0] == ENGINE                                # a step's argv is only the container command
    assert a[-3:] == ["docker", "run", "--privileged"]
    assert a.index("--privileged") > a.index(r.image)


def test_default_user_is_never_root():
    u = sbx_docker.default_user()
    assert sbx_docker._USER_RE.match(u) and int(u.split(":")[0]) != 0


# ---------------------------------------------------------------- run / timeout / stop / reap
def test_run_success_result_is_labelled(wd):
    launcher = FakeLauncher(FakeProc(rc=0, out=b"hello\n", err=b"warn\n"))
    res = make(launcher).run(["python", "x.py"], workdir=wd, timeout_s=5, task_id="t1")
    assert res == SandboxResult(ok=True, returncode=0, stdout="hello\n", stderr="warn\n",
                                timed_out=False, sandboxed=True, label=SANDBOX_LABEL)
    assert launcher.verbs() == ["run"]


def test_run_failure_returncode_passes_through(wd):
    res = make(FakeLauncher(FakeProc(rc=3, err=b"boom"))).run(["a"], workdir=wd, timeout_s=5)
    assert (res.ok, res.returncode, res.stderr, res.sandboxed) == (False, 3, "boom", True)
    assert res.label == SANDBOX_LABEL


def test_output_is_capped_to_the_tail(wd):
    r = make(FakeLauncher(FakeProc(out=b"A" * 5000 + b"END")), output_cap=10)
    res = r.run(["a"], workdir=wd, timeout_s=5)
    assert res.stdout == "A" * 7 + "END"


def test_timeout_kills_the_container_by_name(wd):
    proc = FakeProc(hang=True, out=b"partial")
    launcher = FakeLauncher(proc)
    res = make(launcher).run(["python", "loop.py"], workdir=wd, timeout_s=0.01, task_id="t9")
    assert res.timed_out is True and res.ok is False and res.sandboxed is True
    assert res.label == SANDBOX_LABEL and res.stderr.startswith("timeout")
    assert res.returncode == 137 and res.stdout == "partial"
    assert launcher.verbs() == ["run", "kill"]
    name = opt(launcher.calls[0], "--name")[0]
    assert launcher.calls[1] == [ENGINE, "kill", name]


def test_timeout_with_stuck_engine_client_kills_the_client_too(wd):
    proc = FakeProc(hang=True)

    class StuckKill(FakeLauncher):
        def __call__(self, argv):
            self.calls.append(list(argv))
            return proc if argv[1] == "run" else FakeProc(rc=1)   # kill "fails": run stays hung

    res = make(StuckKill(proc)).run(["a"], workdir=wd, timeout_s=0.01)
    assert res.timed_out is True and proc.killed is True and res.ok is False


@pytest.mark.parametrize("bad", [0, -1, True, "5", None, 10 ** 9])
def test_bad_timeout_refused(wd, bad):
    launcher = FakeLauncher()
    with pytest.raises(SandboxRefused):
        make(launcher).run(["a"], workdir=wd, timeout_s=bad)
    assert launcher.calls == []


def test_engine_that_cannot_start_raises_unavailable(wd):
    with pytest.raises(SandboxUnavailable):
        make(FakeLauncher(fail=True)).run(["a"], workdir=wd, timeout_s=5)


def test_controller_interrupt_kills_the_container(wd):
    class Interrupted(FakeProc):
        def wait(self, timeout=None):
            if not self.killed:
                raise KeyboardInterrupt
            return super().wait(timeout)

    launcher = FakeLauncher(Interrupted())
    with pytest.raises(KeyboardInterrupt):
        make(launcher).run(["a"], workdir=wd, timeout_s=5, task_id="t1")
    assert launcher.verbs() == ["run", "kill"]


ID1, ID2 = "a" * 64, "b" * 64


def test_stop_task_kills_by_label():
    launcher = FakeLauncher(ps_out=f"{ID1}\n{ID2}\n".encode())
    assert make(launcher).stop_task("task-7") == 2
    ps = launcher.calls[0]
    assert ps[:2] == [ENGINE, "ps"]
    assert opt(ps, "--filter") == ["label=jarvis.sandbox=1", "label=jarvis.task=task-7"]
    assert [ENGINE, "kill", ID1, ID2] in launcher.calls


@pytest.mark.xfail(strict=True, reason="JV-REL-207: stop_task now lists containers in every "
                                       "state (ps -a), not only running ones")
def test_stop_task_lists_running_containers_only():
    launcher = FakeLauncher(ps_out=f"{ID1}\n{ID2}\n".encode())
    make(launcher).stop_task("task-7")
    assert "-a" not in launcher.calls[0]


def test_stop_task_with_nothing_running_and_bad_ids():
    launcher = FakeLauncher(ps_out=b"")
    assert make(launcher).stop_task("task-7") == 0
    assert launcher.verbs() == ["ps"]
    for bad in ("", "a b", "x=y", "--all", None):
        with pytest.raises(ValueError):
            make().stop_task(bad)


def test_stop_task_ignores_garbage_engine_output():
    launcher = FakeLauncher(ps_out=b"--force\n$(x)\n")
    assert make(launcher).stop_task("t") == 0
    assert launcher.verbs() == ["ps"]


def test_reap_orphans_removes_every_sandbox_container():
    launcher = FakeLauncher(ps_out=f"{ID1}\n".encode())
    assert make(launcher).reap_orphans() == 1
    ps, rm = launcher.calls
    assert "-a" in ps and opt(ps, "--filter") == ["label=jarvis.sandbox=1"]
    assert rm == [ENGINE, "rm", "-f", ID1]


@pytest.fixture
def quiet_engine_report(monkeypatch):
    monkeypatch.setattr(sandbox, "engine_enforcement_report",
                        lambda env=None, in_docker_group=None: {"advisory": False, "verdict": ""})


def test_startup_reap_without_engine_is_a_no_op(monkeypatch, quiet_engine_report):
    monkeypatch.setattr(sandbox, "get_runner", lambda: None)
    assert sandbox.startup_reap() == 0


def test_startup_reap_never_raises(monkeypatch, quiet_engine_report):
    class Boom:
        def reap_orphans(self):
            raise RuntimeError("engine gone")
    monkeypatch.setattr(sandbox, "get_runner", lambda: Boom())
    assert sandbox.startup_reap() == 0


# ---------------------------------------------------------------- detection / get_runner
def test_detect_engine_preferences():
    both = {"docker": "/usr/bin/docker", "podman": "/usr/bin/podman"}.get
    assert detect_engine({}, both)[0] == "docker"
    assert detect_engine({"JARVIS_SANDBOX_ENGINE": "auto"}, both)[0] == "docker"
    assert detect_engine({"JARVIS_SANDBOX_ENGINE": "Podman "}, both)[0] == "podman"
    only_podman = {"podman": "/usr/bin/podman"}.get
    assert detect_engine({}, only_podman)[0] == "podman"
    assert detect_engine({"JARVIS_SANDBOX_ENGINE": "docker"}, only_podman) is None   # no silent swap
    for off in ("none", "off", "nerdctl", "/usr/bin/docker", "docker --host x"):
        assert detect_engine({"JARVIS_SANDBOX_ENGINE": off}, both) is None
    kind, path = detect_engine({}, both)
    assert os.path.isabs(path)


def test_get_runner_is_none_when_no_engine(monkeypatch):
    monkeypatch.setattr(sbx_docker.shutil, "which", lambda name: None)
    assert sandbox.get_runner() is None
    assert sandbox.get_runner() is None                  # cached negative, still None


def test_get_runner_is_none_when_engine_disabled_by_config(monkeypatch):
    monkeypatch.setenv("JARVIS_SANDBOX_ENGINE", "none")
    monkeypatch.setattr(sbx_docker.shutil, "which", lambda name: "/usr/bin/" + name)
    assert sandbox.get_runner() is None


def test_get_runner_is_none_when_image_missing_or_engine_down(monkeypatch):
    monkeypatch.setattr(sbx_docker, "detect_engine", lambda env=None, which=None: ("docker", ENGINE))
    monkeypatch.setattr(sbx_docker, "_default_launcher", FakeLauncher(image_rc=1))
    assert sandbox.get_runner() is None
    sandbox.reset_runner_cache()
    monkeypatch.setattr(sbx_docker, "_default_launcher", FakeLauncher(fail=True))
    assert sandbox.get_runner() is None


def test_get_runner_is_none_on_bad_configuration(monkeypatch):
    monkeypatch.setattr(sbx_docker, "detect_engine", lambda env=None, which=None: ("docker", ENGINE))
    monkeypatch.setattr(DockerRunner, "usable", lambda self: True)
    assert sandbox._build_runner({"JARVIS_SANDBOX_PIDS": "many"}) is None
    assert sandbox._build_runner({"JARVIS_SANDBOX_IMAGE": "--privileged"}) is None
    assert sandbox._build_runner({"JARVIS_SANDBOX_MEMORY": "-1"}) is None


def test_get_runner_returns_a_real_docker_runner_when_usable(monkeypatch):
    launcher = FakeLauncher(image_rc=0, info_out=b"false\n")
    monkeypatch.setattr(sbx_docker, "detect_engine", lambda env=None, which=None: ("podman", ENGINE))
    monkeypatch.setattr(sbx_docker, "_default_launcher", launcher)
    monkeypatch.setenv("JARVIS_SANDBOX_IMAGE", "registry.local/jarvis/sbx:1")
    monkeypatch.setenv("JARVIS_SANDBOX_PIDS", "32")
    r = sandbox.get_runner()
    assert type(r) is DockerRunner and r.engine_kind == "podman"
    assert (r.image, r.pids_limit, r.allow_network) == ("registry.local/jarvis/sbx:1", 32, False)
    assert launcher.calls == [[ENGINE, "info", "--format", "{{.Host.Security.Rootless}}"],
                              [ENGINE, "image", "inspect", "registry.local/jarvis/sbx:1"]]
    assert r.userns_keep_id is False                     # podman did not report rootless
    assert sandbox.get_runner() is r                     # cached


def test_production_package_has_no_fake_runner():
    names = [n for n in dir(sandbox) + dir(sbx_docker) + dir(routing)
             if any(w in n.lower() for w in ("fake", "mock", "stub", "dummy", "noop"))]
    assert names == []


# ---------------------------------------------------------------- run_cmd routing hook
@pytest.fixture
def task_ws(tmp_path):
    ws = tmp_path / "task-ws"
    ws.mkdir()
    _common.configure_workspace_root(str(ws))
    return str(ws)


def use_runner(monkeypatch, launcher):
    r = make(launcher)
    monkeypatch.setattr(routing, "get_runner", lambda: r)
    return r


def test_route_is_none_without_task_workspace_or_runner(monkeypatch, task_ws):
    launcher = FakeLauncher()
    use_runner(monkeypatch, launcher)
    kw = dict(cwd=task_ws, timeout=5, env=None)
    assert routing.route(["python", "x.py"], **kw) is None          # workspace not registered
    routing.register_task_workspace("t1", task_ws)
    assert routing.route(None, **kw) is None                         # caller gave no container form
    assert routing.route(["python", "x.py"], cwd=None, timeout=5) is None
    assert launcher.calls == []


def test_registered_workspace_without_engine_is_refused_not_run_on_the_host(monkeypatch, task_ws):
    """REVIEW-wp04 F1: no engine + registered task workspace = refusal ("absence is not
    consent"), never the best-effort host path."""
    monkeypatch.setattr(routing, "get_runner", lambda: None)
    routing.register_task_workspace("t1", task_ws)
    res = routing.route(["python", "x.py"], cwd=task_ws, timeout=5)
    assert res is not None and res["ok"] is False and "nothing was run" in res["stderr"]
    assert "no usable sandbox engine" in res["stderr"]
    assert res["sandboxed"] is False and res["sandbox_refused"] is True
    assert routing.was_sandboxed(res) is False
    # through the real tools: the host interpreter is never started
    ran = []
    monkeypatch.setattr(_common.subprocess, "run", lambda *a, **k: ran.append(a))
    from jarvis_platform.tools import containment as cm
    monkeypatch.setattr(cm, "run", lambda *a, **k: ran.append(a))
    marker = os.path.join(task_ws, "host_ran.txt")
    res = code.run({"source": f"open({marker!r}, 'w').write('x')"})
    assert res["ok"] is False and "nothing was run" in res["stderr"]
    assert res["sandboxed"] is False and res["containment"] == SANDBOX_LABEL
    assert ran == [] and not os.path.exists(marker)
    proj = os.path.join(task_ws, "proj")
    os.makedirs(proj)
    tool = [t for t in terminal.TOOLS if t["action"] == "terminal_admin"][0]["run"]
    res = tool({"argv": ["python", "-m", "pytest", "-q"], "workspace": "proj"})
    assert res["ok"] is False and "nothing was run" in res["stderr"] and ran == []


def test_code_run_in_task_workspace_goes_through_the_sandbox(monkeypatch, task_ws):
    launcher = FakeLauncher(FakeProc(rc=0, out=b"42\n"))
    use_runner(monkeypatch, launcher)
    routing.register_task_workspace("task-1", task_ws)
    res = code.run({"source": "print(42)"})
    assert res["ok"] is True and res["stdout"] == "42\n" and res["returncode"] == 0
    assert res["containment"] == SANDBOX_LABEL and res["sandboxed"] is True
    assert res["sandbox_task"] == "task-1"
    (a,) = launcher.calls
    assert opt(a, "--network") == ["none"]
    assert "jarvis.task=task-1" in opt(a, "--label")
    assert len(opt(a, "--mount")) == 1 and opt(a, "--mount")[0].endswith(",target=/work")
    assert deadline_prefix(a)[:3] == ["/usr/bin/timeout", "-s", "KILL"]
    tail = a[a.index("jarvis-sandbox:py312") + 5:]
    assert tail[:2] == ["python", "-I"]
    assert tail[2].startswith("/work/.jarvis_runs/jarvis_code_") and tail[2].endswith("/main.py")
    assert opt(a, "--workdir")[0].startswith("/work/.jarvis_runs/jarvis_code_")
    # the host-side scrubbed env (host HOME/PATH/proxy values) is not carried into the container
    got = dict(e.split("=", 1) for e in opt(a, "-e"))
    assert got["HOME"] == "/tmp" and "PATH" not in got and "HTTP_PROXY" not in got
    # no host interpreter path and no host-side containment bootstrap in the container command
    assert not any("_containment_boot" in x for x in a)


def test_pytest_step_in_task_workspace_goes_through_the_sandbox(monkeypatch, task_ws):
    launcher = FakeLauncher(FakeProc(rc=0, out=b"1 passed\n"))
    use_runner(monkeypatch, launcher)
    routing.register_task_workspace("task-2", task_ws)
    proj = os.path.join(task_ws, "proj")
    os.makedirs(proj)
    with open(os.path.join(proj, "pytest.ini"), "w") as f:
        f.write("[pytest]\n")
    tool = [t for t in terminal.TOOLS if t["action"] == "terminal_admin"][0]["run"]
    res = tool({"argv": ["python", "-m", "pytest", "-q"], "workspace": "proj"})
    assert res["containment"] == SANDBOX_LABEL and res["ok"] is True
    (a,) = launcher.calls
    assert deadline_prefix(a)[:3] == ["/usr/bin/timeout", "-s", "KILL"]
    tail = a[a.index("jarvis-sandbox:py312") + 5:]
    assert tail == ["python", "-I", "-m", "pytest", "-p", "no:cacheprovider", "--rootdir",
                    "/work/proj", "-c", "/work/proj/pytest.ini", "--confcutdir", "/work/proj", "-q"]
    assert opt(a, "--workdir") == ["/work/proj"]
    assert opt(a, "--network") == ["none"]


def test_sandbox_call_never_falls_back_when_refused(monkeypatch, task_ws, tmp_path):
    launcher = FakeLauncher()
    use_runner(monkeypatch, launcher)
    routing.register_task_workspace("t1", task_ws)
    outside = str(tmp_path / "outside.py")
    res = routing.route(["python", outside], cwd=task_ws, timeout=5)
    assert res["ok"] is False and "nothing was run" in res["stderr"]
    assert res["containment"] == SANDBOX_LABEL and launcher.calls == []
    assert res["sandboxed"] is False and res["sandbox_refused"] is True   # no container ran
    assert routing.was_sandboxed(res) is False
    res = routing.route(["python", "--rootdir=" + outside], cwd=task_ws, timeout=5)
    assert res["ok"] is False and launcher.calls == []


def test_sandbox_engine_failure_is_a_refusal_not_a_fallback(monkeypatch, task_ws):
    use_runner(monkeypatch, FakeLauncher(fail=True))
    routing.register_task_workspace("t1", task_ws)
    res = _common.run_cmd(["never-run-on-host"], cwd=task_ws, timeout=5, isolate=True,
                          sandbox_argv=["python", "-c", "pass"])
    assert res["ok"] is False and "nothing was run" in res["stderr"]
    assert res["containment"] == SANDBOX_LABEL


def test_route_timeout_shape_matches_run_cmd(monkeypatch, task_ws):
    use_runner(monkeypatch, FakeLauncher(FakeProc(hang=True)))
    routing.register_task_workspace("t1", task_ws)
    res = routing.route(["python", "x.py"], cwd=task_ws, timeout=0.01)
    assert res["timed_out"] is True and res["returncode"] is None and res["ok"] is False


def test_trusted_wiring_overrides_do_not_reach_the_sandbox(monkeypatch, task_ws):
    launcher = FakeLauncher()
    use_runner(monkeypatch, launcher)
    routing.register_task_workspace("t1", task_ws)
    seen = []

    def injected(argv, **kw):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, "ok", "")

    res = _common.run_cmd(["x"], cwd=task_ws, timeout=5, runner=injected, isolate=True,
                          sandbox_argv=["python", "x.py"])
    assert seen == [["x"]] and launcher.calls == []
    assert res["containment"] == "best-effort, NOT a security sandbox"
    res = _common.run_cmd(["x"], cwd=task_ws, timeout=5, runner=injected,
                          sandbox_argv=["python", "x.py"])           # not isolate: not a code run
    assert launcher.calls == [] and "containment" not in res


@pytest.mark.usefixtures("host_containment")   # W2-A: trusted host-path opt-in
def test_without_registered_workspace_code_run_keeps_the_best_effort_label(monkeypatch, task_ws):
    monkeypatch.setattr(routing, "get_runner", lambda: None)
    res = code.run({"source": "print('legacy')"})        # no task workspace registered: old path
    assert res["containment"] == "best-effort, NOT a security sandbox"
    assert "sandboxed" not in res
    assert res["ok"] is True and "legacy" in res["stdout"]


def test_task_workspace_registry(tmp_path):
    a, b = tmp_path / "a", tmp_path / "a" / "b"
    b.mkdir(parents=True)
    routing.register_task_workspace("outer", str(a))
    routing.register_task_workspace("inner", str(b))
    assert routing.task_for_path(str(b / "x"))[0] == "inner"
    assert routing.task_for_path(str(a / "y"))[0] == "outer"
    assert routing.task_for_path(str(tmp_path)) is None
    assert routing.task_for_path(str(tmp_path / "ab")) is None       # sibling prefix is not inside
    routing.unregister_task_workspace("inner")
    assert routing.task_for_path(str(b / "x"))[0] == "outer"
    with pytest.raises(ValueError):
        routing.register_task_workspace("t", str(tmp_path / "missing"))
    for bad in ("", "a b", "--rm", "x;y", "a/b", "_none", "a" * 65, None):   # F10: same rule as
        with pytest.raises(ValueError):                                      # the runner's
            routing.register_task_workspace(bad, str(a))

# ================================================================ REVIEW-wp04 fixes (Decision 45)
# ---------------------------------------------------------------- F1: require_sandbox / was_sandboxed
def test_require_sandbox_refuses_whatever_would_not_run_in_a_container(monkeypatch, task_ws, tmp_path):
    launcher = FakeLauncher(FakeProc(rc=0, out=b"ok\n"))
    use_runner(monkeypatch, launcher)
    ran = []
    from jarvis_platform.tools import containment as cm
    monkeypatch.setattr(cm, "run", lambda *a, **k: ran.append(a))
    kw = dict(timeout=5, isolate=True, sandbox_argv=["python", "-c", "pass"], require_sandbox=True)
    # workspace not registered: without require this is the host path; with it, a refusal
    res = _common.run_cmd(["host-prog"], cwd=task_ws, **kw)
    assert res["ok"] is False and "nothing was run" in res["stderr"] and res["sandboxed"] is False
    assert routing.was_sandboxed(res) is False
    routing.register_task_workspace("t1", task_ws)
    # no container form
    res = _common.run_cmd(["host-prog"], cwd=task_ws, timeout=5, isolate=True, require_sandbox=True)
    assert res["ok"] is False and "nothing was run" in res["stderr"]
    # overrides that bypass the hook are refused outright
    with pytest.raises(_common.ToolError, match="sandbox required"):
        _common.run_cmd(["x"], cwd=task_ws, runner=lambda *a, **k: ran.append(a), **kw)
    with pytest.raises(_common.ToolError, match="sandbox required"):
        _common.run_cmd(["x"], cwd=task_ws, containment=False, **kw)
    with pytest.raises(_common.ToolError, match="sandbox required"):
        _common.run_cmd(["x"], cwd=task_ws, timeout=5, sandbox_argv=["python"], require_sandbox=True)
    with pytest.raises(_common.ToolError, match="sandbox required"):     # truthy, not only True
        _common.run_cmd(["x"], cwd=task_ws, timeout=5, sandbox_argv=["python"], require_sandbox=1)
    assert ran == [] and launcher.calls == []
    # the real thing: routed, and the result says so
    res = _common.run_cmd(["host-prog"], cwd=task_ws, **kw)
    assert res["ok"] is True and res["sandboxed"] is True and routing.was_sandboxed(res) is True
    assert launcher.verbs() == ["run"] and ran == []


def test_was_sandboxed_is_false_for_host_and_malformed_results():
    for bad in (None, {}, {"sandboxed": True}, {"sandboxed": 1, "containment": SANDBOX_LABEL},
                {"sandboxed": True, "containment": "best-effort, NOT a security sandbox"},
                {"sandboxed": True, "containment": SANDBOX_LABEL, "sandbox_refused": True}):
        assert routing.was_sandboxed(bad) is False
    assert routing.was_sandboxed({"sandboxed": True, "containment": SANDBOX_LABEL, "ok": False})


def test_runner_that_does_not_attest_is_not_reported_as_sandboxed(monkeypatch, task_ws):
    class Unattested:
        def run(self, argv, **kw):
            return SandboxResult(ok=True, returncode=0, stdout="x", stderr="", timed_out=False,
                                 sandboxed=False, label="something else")
    monkeypatch.setattr(routing, "get_runner", lambda: Unattested())
    routing.register_task_workspace("t1", task_ws)
    res = routing.route(["python", "x.py"], cwd=task_ws, timeout=5)
    assert res["ok"] is False and res["sandboxed"] is False and "discarded" in res["stderr"]


# ---------------------------------------------------------------- F9: engine error is not "tests failed"
def test_engine_exit_125_is_flagged_and_the_runner_is_reprobed(monkeypatch, task_ws):
    use_runner(monkeypatch, FakeLauncher(FakeProc(rc=125, err=b"Cannot connect to the daemon")))
    resets = []
    monkeypatch.setattr(routing, "reset_runner_cache", lambda: resets.append(1))
    routing.register_task_workspace("t1", task_ws)
    res = routing.route(["python", "-m", "pytest"], cwd=task_ws, timeout=5)
    assert res["ok"] is False and res["engine_error"] is True and res["returncode"] == 125
    assert res["stderr"].startswith("sandbox engine error") and resets == [1]
    use_runner(monkeypatch, FakeLauncher(FakeProc(rc=1, err=b"1 failed")))
    res = routing.route(["python", "-m", "pytest"], cwd=task_ws, timeout=5)
    assert "engine_error" not in res and res["returncode"] == 1 and resets == [1]


# ---------------------------------------------------------------- F2: run dirs inside the task worktree
@pytest.fixture
def nested_ws(tmp_path):
    """The WP-03 shape the review names: the task worktree is a SUBDIRECTORY of the tools' root."""
    root = tmp_path / "root"
    ws = root / "night" / "t1"
    ws.mkdir(parents=True)
    _common.configure_workspace_root(str(root))
    routing.register_task_workspace("t1", str(ws))
    return str(root), str(ws)


def test_code_run_dir_is_inside_the_task_worktree_when_it_is_a_subdirectory(monkeypatch, nested_ws):
    root, ws = nested_ws
    launcher = FakeLauncher(FakeProc(rc=0, out=b"42\n"))
    use_runner(monkeypatch, launcher)
    seen = []
    real_run_dir = _common.run_dir
    monkeypatch.setattr(code, "run_dir", lambda *a, **k: seen.append(real_run_dir(*a, **k)) or seen[-1])
    with routing.active_task("t1"):
        res = code.run({"source": "print(42)"})
    assert routing.was_sandboxed(res) and res["sandbox_task"] == "t1" and res["ok"] is True
    assert os.path.normcase(os.path.dirname(os.path.dirname(seen[0]))) \
        == os.path.normcase(os.path.realpath(ws))
    assert not os.path.exists(os.path.join(root, ".jarvis_runs"))     # nothing outside the worktree
    (a,) = launcher.calls
    assert deadline_prefix(a)[:3] == ["/usr/bin/timeout", "-s", "KILL"]
    tail = a[a.index("jarvis-sandbox:py312") + 5:]
    assert tail[2].startswith("/work/.jarvis_runs/jarvis_code_") and tail[2].endswith("/main.py")
    with pytest.raises(ValueError):
        with routing.active_task("unknown-task"):
            pass


def test_pytest_step_without_a_config_is_routed_not_refused(monkeypatch, nested_ws):
    """Before F2 the generated pytest.ini lay in <root>/.jarvis_runs, outside the mount."""
    root, ws = nested_ws
    launcher = FakeLauncher(FakeProc(rc=0, out=b"1 passed\n"))
    use_runner(monkeypatch, launcher)
    os.makedirs(os.path.join(ws, "proj"))
    tool = [t for t in terminal.TOOLS if t["action"] == "terminal_admin"][0]["run"]
    res = tool({"argv": ["python", "-m", "pytest", "-q"], "workspace": "night/t1/proj"})
    assert routing.was_sandboxed(res) and res["ok"] is True, res
    (a,) = launcher.calls
    assert deadline_prefix(a)[:3] == ["/usr/bin/timeout", "-s", "KILL"]
    tail = a[a.index("jarvis-sandbox:py312") + 5:]
    cfg = tail[tail.index("-c") + 1]
    assert cfg.startswith("/work/.jarvis_runs/jarvis_pytest_") and cfg.endswith("/pytest.ini")
    assert tail[tail.index("--rootdir") + 1] == "/work/proj" and opt(a, "--workdir") == ["/work/proj"]


def test_run_dir_link_out_of_the_task_worktree_is_refused(monkeypatch, nested_ws):
    root, ws = nested_ws
    other = os.path.join(root, "elsewhere")
    os.makedirs(other)
    link_dir(other, os.path.join(ws, ".jarvis_runs"))
    with pytest.raises(_common.ToolError, match="outside the task workspace"):
        _common.run_dir("jarvis_code_", near=ws)
    assert os.listdir(other) == []


# ---------------------------------------------------------------- F3: .git is read-only in the container
@pytest.mark.parametrize("kind", ["file", "dir"])
def test_git_metadata_is_mounted_read_only(wd, kind):
    git = os.path.join(wd, ".git")
    if kind == "file":                                   # a linked worktree: `.git` is a FILE
        with open(git, "w") as f:
            f.write("gitdir: /host/repo/.git/worktrees/t1\n")
    else:
        os.makedirs(git)
    a = make().build_run_argv(["python", "x.py"], workdir=wd, task_id="t1")
    mounts = opt(a, "--mount")
    real = os.path.realpath(wd)
    assert len(mounts) == 2                              # the worktree (rw) + its .git (ro), no more
    assert mounts[0] == f"type=bind,source={real},target=/work" or \
        os.path.normcase(mounts[0]) == os.path.normcase(f"type=bind,source={real},target=/work")
    assert mounts[1].endswith(",target=/work/.git,readonly")
    src = mounts[1][len("type=bind,source="):-len(",target=/work/.git,readonly")]
    assert os.path.normcase(src) == os.path.normcase(os.path.join(real, ".git"))
    assert "readonly" not in mounts[0]
    assert not any(x in a for x in ("-v", "--volume", "--volumes-from"))


def test_git_symlink_in_workdir_is_refused(wd, tmp_path):
    target = tmp_path / "elsewhere.git"
    target.mkdir()
    link_dir(str(target), os.path.join(wd, ".git"))
    launcher = FakeLauncher()
    with pytest.raises(SandboxRefused, match=r"\.git"):
        make(launcher).run(["a"], workdir=wd, timeout_s=5)
    assert launcher.calls == []


# ---------------------------------------------------------------- F4: rootful engine = ADVISORY
DOCKER_ROOTFUL = b'["name=apparmor","name=seccomp,profile=builtin","name=cgroupns"]\n'
DOCKER_ROOTLESS = b'["name=seccomp,profile=builtin","name=rootless","name=cgroupns"]\n'


@pytest.mark.parametrize("kind,out,rc,expect", [
    ("docker", DOCKER_ROOTFUL, 0, False), ("docker", DOCKER_ROOTLESS, 0, True),
    ("docker", b"", 1, None), ("docker", b"null\n", 0, None), ("docker", b"not json", 0, None),
    ("docker", b'["name=rootlesskit-lookalike"]', 0, False),
    ("podman", b"true\n", 0, True), ("podman", b"false\n", 0, False),
    ("podman", b"", 125, None), ("podman", b"maybe\n", 0, None)])
def test_engine_security_detects_rootless(kind, out, rc, expect):
    launcher = FakeLauncher(info_out=out, info_rc=rc)
    r = make(launcher, engine_kind=kind)
    assert r.engine_security()["rootless"] is expect
    assert launcher.verbs() == ["info"]                  # read-only query, no container


def _report(monkeypatch, kind, info_out=b"", info_rc=0, group=False):
    monkeypatch.setattr(sbx_docker, "detect_engine",
                        lambda env=None, which=None: (kind, ENGINE) if kind else None)
    launcher = FakeLauncher(info_out=info_out, info_rc=info_rc)
    monkeypatch.setattr(sbx_docker, "_default_launcher", launcher)
    return sandbox.engine_enforcement_report({}, in_docker_group=lambda: group), launcher


def test_rootful_engine_is_reported_advisory_with_the_label(monkeypatch):
    assert sandbox.ROOTFUL_ENGINE_LABEL == "rootful engine: docker group is root-equivalent"
    rep, launcher = _report(monkeypatch, "docker", DOCKER_ROOTFUL)
    assert rep["status"] == "ADVISORY" and rep["advisory"] is True and rep["rootless"] is False
    assert rep["label"] == sandbox.ROOTFUL_ENGINE_LABEL and rep["label"] in rep["verdict"]
    assert rep["verdict"].startswith("ADVISORY")
    assert rep["downgrades"] == ["kill_switch_os_enforced", "scope_guard_os_enforced"]
    assert launcher.verbs() == ["info"]                  # works without the sandbox image


def test_rootless_engine_and_no_engine_are_not_advisory(monkeypatch):
    rep, _ = _report(monkeypatch, "docker", DOCKER_ROOTLESS)
    assert (rep["status"], rep["advisory"], rep["label"], rep["downgrades"]) == ("ROOTLESS", False, "", [])
    rep, _ = _report(monkeypatch, "podman", b"true\n")
    assert rep["status"] == "ROOTLESS" and rep["engine"] == "podman"
    rep, launcher = _report(monkeypatch, None)
    assert rep["status"] == "NO_ENGINE" and rep["advisory"] is False and launcher.calls == []


def test_unverifiable_engine_and_docker_group_fail_closed_to_advisory(monkeypatch):
    rep, _ = _report(monkeypatch, "docker", b"", info_rc=1)          # engine does not answer
    assert rep["status"] == "UNVERIFIED" and rep["advisory"] is True
    assert sandbox.ROOTFUL_ENGINE_LABEL in rep["verdict"]
    # docker group membership grants the rootful socket whatever the sandbox is configured to use
    rep, _ = _report(monkeypatch, None, group=True)
    assert rep["status"] == "ADVISORY" and rep["docker_group"] is True
    rep, _ = _report(monkeypatch, "podman", b"true\n", group=True)
    assert rep["status"] == "ADVISORY"

    def boom():
        raise RuntimeError("x")
    monkeypatch.setattr(sbx_docker, "detect_engine", lambda env=None, which=None: None)
    rep = sandbox.engine_enforcement_report({}, in_docker_group=boom)   # never raises
    assert rep["status"] == "NO_ENGINE" and rep["docker_group"] is None


def test_startup_logs_the_rootful_advisory(monkeypatch, caplog):
    monkeypatch.setattr(sandbox, "get_runner", lambda: None)
    monkeypatch.setattr(sandbox, "engine_enforcement_report", lambda env=None, in_docker_group=None: {
        "advisory": True, "verdict": "ADVISORY - " + sandbox.ROOTFUL_ENGINE_LABEL})
    with caplog.at_level("WARNING", logger="jarvis.sandbox"):
        assert sandbox.startup_reap() == 0
    assert sandbox.ROOTFUL_ENGINE_LABEL in caplog.text


def test_rootless_podman_gets_keep_id_and_nothing_else_does(monkeypatch, wd):
    monkeypatch.setattr(sbx_docker, "detect_engine", lambda env=None, which=None: ("podman", ENGINE))
    monkeypatch.setattr(sbx_docker, "_default_launcher", FakeLauncher(info_out=b"true\n"))
    r = sandbox._build_runner({})
    assert r.userns_keep_id is True
    a = r.build_run_argv(["a"], workdir=wd)
    assert opt(a, "--userns") == ["keep-id"]
    assert opt(a, "--log-driver") == ["k8s-file"] and opt(a, "--log-opt") == ["max-size=1mb"]
    # docker never gets a userns flag, even if wiring asked; only the literal True counts
    assert make(userns_keep_id=True).userns_keep_id is False
    assert make(engine_kind="podman", userns_keep_id=1).userns_keep_id is False
    assert "--userns" not in make().build_run_argv(["a"], workdir=wd)


# ---------------------------------------------------------------- F6: timeout during container start
def test_timeout_while_the_container_is_still_starting_leaves_no_container(wd):
    proc, cid = FakeProc(hang=True), "c" * 64

    class SlowStart(FakeLauncher):
        answers = [b"", cid.encode() + b"\n", b"", b"", b""]   # created only after the first look

        def __call__(self, argv):
            self.calls.append(list(argv))
            verb = argv[1]
            if verb == "run":
                return proc
            if verb == "kill":
                return FakeProc(rc=1, err=b"No such container")    # not created yet
            if verb == "ps":
                return FakeProc(out=self.answers.pop(0))
            if verb == "rm":
                return FakeProc(out=("\n".join(argv[3:]) + "\n").encode())
            raise AssertionError(argv)

    launcher = SlowStart(proc)
    slept = []
    res = make(launcher, sleeper=slept.append).run(["a"], workdir=wd, timeout_s=0.01, task_id="t1")
    assert res.timed_out is True and res.ok is False and proc.killed is True
    name = opt(launcher.calls[0], "--name")[0]
    assert launcher.verbs() == ["run", "kill", "ps", "ps", "rm", "ps", "ps", "ps"]
    for c in launcher.calls:
        if c[1] == "ps":
            assert "-a" in c and opt(c, "--filter") == [f"name={name}"]
    assert [ENGINE, "rm", "-f", cid] in launcher.calls
    assert 0 < sum(slept) <= 12


def test_clean_timeout_does_no_extra_cleanup_and_unconfirmed_cleanup_is_bounded(wd):
    launcher = FakeLauncher(FakeProc(hang=True))
    make(launcher).run(["a"], workdir=wd, timeout_s=0.01)
    assert launcher.verbs() == ["run", "kill"]           # kill worked: --rm removes the container
    proc = FakeProc(hang=True)

    class EngineGone(FakeLauncher):
        def __call__(self, argv):
            self.calls.append(list(argv))
            return proc if argv[1] == "run" else FakeProc(rc=1)

    launcher, slept = EngineGone(proc), []
    res = make(launcher, sleeper=slept.append).run(["a"], workdir=wd, timeout_s=0.01)
    assert res.timed_out and proc.killed
    assert launcher.verbs().count("ps") == len(sbx_docker.CLEANUP_DELAYS_S)   # bounded, then gives up
    assert sum(slept) == pytest.approx(10.0)


# ---------------------------------------------------------------- F12: base image pin
DOCKERFILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                          "deploy", "sandbox", "Dockerfile")


def test_dockerfile_base_image_is_pinned_or_visibly_pin_pending():
    """Hermetic half: the base image is digest-pinned, or the file still carries the PIN-PENDING
    marker (so the marker cannot be dropped without pinning). The requires_docker half
    (tests/test_sandbox_validation_docker.py) FAILS while it is unpinned on a host with an engine."""
    if not os.path.isfile(DOCKERFILE):
        pytest.skip("deploy/sandbox/Dockerfile is not part of this checkout (deployed app tree)")
    text = open(DOCKERFILE, encoding="utf-8").read()
    froms = [ln.split()[1] for ln in text.splitlines() if ln.strip().upper().startswith("FROM ")]
    assert len(froms) == 1
    import re
    pinned = re.search(r"@sha256:[a-f0-9]{64}$", froms[0]) is not None
    assert pinned != ("PIN-PENDING" in text), \
        "pin the base image by digest and remove PIN-PENDING together (never one without the other)"


# ---------------------------------------------------------------- JV-REL-201: in-container deadline
# Council fix1215-w1 item 1(a): the run argv carries its own runtime deadline, so a container
# whose controller died still ends. The real-container proof is requires_docker
# (tests/test_sandbox_validation_docker.py::test_container_ends_by_its_own_deadline_after_controller_sigkill).
def deadline_prefix(a, image="jarvis-sandbox:py312"):
    return a[a.index(image) + 1:a.index(image) + 5]


def test_build_run_argv_wraps_command_in_runtime_deadline(wd):
    r = make()
    a = r.build_run_argv(["python", "-I", "x.py"], workdir=wd, task_id="t1", timeout_s=30)
    assert a[a.index(r.image) + 1:] == ["/usr/bin/timeout", "-s", "KILL", "35",
                                         "python", "-I", "x.py"]
    assert sbx_docker.CONTAINER_TIMEOUT_BIN == "/usr/bin/timeout"
    assert sbx_docker.RUNTIME_GRACE_S == 5
    # a fractional deadline is rounded UP, never down
    assert deadline_prefix(r.build_run_argv(["a"], workdir=wd, timeout_s=0.2))[-1] == "6"
    assert deadline_prefix(r.build_run_argv(["a"], workdir=wd, timeout_s=3600))[-1] == "3605"
    # no deadline given: the runner's own maximum, never "no deadline"
    assert deadline_prefix(make(max_timeout_s=120).build_run_argv(["a"], workdir=wd)) == [
        "/usr/bin/timeout", "-s", "KILL", "125"]


@pytest.mark.parametrize("bad", [0, -1, 3600.5, 10 ** 9, float("inf"), float("nan"),
                                 True, "30", [30], b"30"])
def test_build_run_argv_rejects_nonfinite_or_oversize_timeout(wd, bad):
    with pytest.raises(SandboxRefused, match="timeout_s"):
        make().build_run_argv(["a"], workdir=wd, timeout_s=bad)


def test_build_run_argv_refuses_when_the_runner_maximum_is_not_finite(wd):
    with pytest.raises(SandboxRefused, match="timeout_s"):
        make(max_timeout_s=float("inf")).build_run_argv(["a"], workdir=wd, timeout_s=30)
    with pytest.raises(SandboxRefused, match="timeout_s"):
        make(max_timeout_s=float("inf")).build_run_argv(["a"], workdir=wd)


def test_run_passes_its_timeout_into_the_container_deadline(wd):
    launcher = FakeLauncher(FakeProc(rc=0, out=b"ok\n"))
    res = make(launcher).run(["python", "-c", "pass"], workdir=wd, timeout_s=42, task_id="t1")
    assert res.ok is True
    (a,) = launcher.calls
    assert deadline_prefix(a) == ["/usr/bin/timeout", "-s", "KILL", "47"]
    assert a[a.index("jarvis-sandbox:py312") + 5:] == ["python", "-c", "pass"]


@pytest.mark.parametrize("bad", [0, -5, 3601, float("inf"), float("nan"), True, None, "9"])
def test_run_refuses_a_bad_timeout_before_starting_anything(wd, bad):
    launcher = FakeLauncher()
    with pytest.raises(SandboxRefused, match="timeout_s"):
        make(launcher).run(["a"], workdir=wd, timeout_s=bad)
    assert launcher.calls == []


def test_daemon_side_timeout_and_kill_are_kept_with_the_container_deadline(wd):
    launcher = FakeLauncher(FakeProc(hang=True))
    res = make(launcher).run(["sleep", "600"], workdir=wd, timeout_s=1, task_id="t1")
    assert res.timed_out is True and res.ok is False
    assert launcher.verbs()[:2] == ["run", "kill"]
    assert deadline_prefix(launcher.calls[0]) == ["/usr/bin/timeout", "-s", "KILL", "6"]


def test_app_run_lifetime_reaches_the_container_as_its_deadline(monkeypatch, tmp_path):
    """The sandboxed app_run server goes through run_cmd -> routing.route -> runner.run with
    timeout=SANDBOX_SERVER_LIFETIME_S (900 s): the same runner path, so the same deadline."""
    from jarvis_platform.tools import app_builder
    assert app_builder.SANDBOX_SERVER_LIFETIME_S == 900.0
    ws = tmp_path / "task-ws"
    (ws / "run").mkdir(parents=True)
    launcher = FakeLauncher(FakeProc(rc=0))
    runner = make(launcher)
    monkeypatch.setattr(routing, "get_runner", lambda: runner)
    routing.register_task_workspace("task-9", str(ws))
    box_argv = ["python", "-I", "app.py", "9099"]
    res = routing.route(box_argv, cwd=str(ws / "run"),
                        timeout=app_builder.SANDBOX_SERVER_LIFETIME_S, require=True)
    assert res["sandboxed"] is True
    (a,) = launcher.calls
    assert a[a.index("jarvis-sandbox:py312") + 1:] == [
        "/usr/bin/timeout", "-s", "KILL", "905", "python", "-I", "app.py", "9099"]


# ---------------------------------------------------------------- JV-REL-203: free-space floor
# Council fix1215-w3 item 27(a), interim polling control. Real-container proof: requires_docker
# (tests/test_sandbox_validation_docker.py::test_container_is_killed_when_the_disk_floor_is_crossed).
import types as _types

GIB = 1024 ** 3


def disk(*frees):
    """A shutil.disk_usage stand-in giving the listed free values in turn (the last repeats);
    an exception instance in the list is raised instead."""
    seq, seen = list(frees), []

    def usage(path):
        seen.append(path)
        v = seq.pop(0) if len(seq) > 1 else seq[0]
        if isinstance(v, BaseException):
            raise v
        return _types.SimpleNamespace(total=100 * GIB, used=0, free=v)
    usage.seen = seen
    return usage


def test_disk_floor_is_two_gib_and_not_configurable():
    assert sbx_docker.MIN_FREE_BYTES == 2 * GIB
    with pytest.raises(TypeError):
        DockerRunner(ENGINE, min_free_bytes=1)


@pytest.mark.parametrize("free", [0, 2 * GIB - 1, OSError("stat failed"), -5, None, 1.5, True])
def test_sandbox_refuses_below_free_space_floor(wd, free):
    launcher = FakeLauncher()
    usage = disk(free)
    with pytest.raises(SandboxRefused, match="sandbox disk floor"):
        make(launcher, disk_usage=usage).run(["a"], workdir=wd, timeout_s=5)
    assert launcher.calls == []                         # nothing was started
    assert [os.path.normcase(p) for p in usage.seen] == [os.path.normcase(os.path.realpath(wd))]


def test_sandbox_dispatches_at_or_above_the_floor(wd):
    launcher = FakeLauncher(FakeProc(rc=0, out=b"ok\n"))
    res = make(launcher, disk_usage=disk(2 * GIB)).run(["a"], workdir=wd, timeout_s=5)
    assert res.ok is True and res.stdout == "ok\n" and launcher.verbs() == ["run"]


@pytest.mark.parametrize("later", [GIB, OSError("gone"), None])
def test_running_container_is_killed_when_the_floor_is_crossed_or_unmeasurable(wd, later):
    launcher = FakeLauncher(FakeProc(hang=True))
    usage = disk(50 * GIB, 50 * GIB, later)             # admission, first poll, second poll
    res = make(launcher, disk_usage=usage).run(["sleep", "600"], workdir=wd, timeout_s=600,
                                               task_id="t1")
    assert launcher.verbs()[:2] == ["run", "kill"]
    assert launcher.calls[1][2].startswith("jarvis-sbx-t1-")      # killed BY NAME
    assert res.ok is False and res.timed_out is False and res.returncode == 137
    assert res.stderr.startswith("sandbox disk floor: ") and "container killed" in res.stderr
    assert len(usage.seen) == 3


def test_a_plain_timeout_is_still_reported_as_a_timeout_with_enough_disk(wd):
    launcher = FakeLauncher(FakeProc(hang=True))
    usage = disk(50 * GIB)
    res = make(launcher, disk_usage=usage).run(["sleep", "600"], workdir=wd, timeout_s=5)
    assert res.timed_out is True and res.stderr.startswith("timeout\n")
    assert launcher.verbs()[:2] == ["run", "kill"]
    assert len(usage.seen) == 1 + 2                     # admission + polls at 2 s and 4 s of 5 s


# ---------------------------------------------------------------- JV-REL-203a (review fix)
# Council fix1215-w10 item 3(v): the disk-floor marker stays at the START of the capped
# diagnostic, also when the child wrote more stderr than the cap.
@pytest.mark.parametrize("cap", [200, 8000, 20])
def test_disk_floor_marker_survives_child_stderr_longer_than_the_cap(wd, cap):
    noise = ("child-noise-line\n" * 4000).encode() + b"LAST-LINE\n"       # far longer than the cap
    launcher = FakeLauncher(FakeProc(hang=True, err=noise))
    usage = disk(50 * GIB, 50 * GIB, GIB)               # admission, first poll, second poll
    res = make(launcher, disk_usage=usage, output_cap=cap).run(
        ["sleep", "600"], workdir=wd, timeout_s=600, task_id="t1")
    assert res.ok is False and res.timed_out is False
    assert res.stderr.startswith(sbx_docker.DISK_FLOOR_MARK[:cap])        # the prefix is kept
    assert len(res.stderr) <= cap                                         # the bound holds
    if cap >= 200:
        assert res.stderr.startswith("sandbox disk floor: ") and "container killed\n" in res.stderr
        assert res.stderr.endswith("LAST-LINE\n")       # the room left holds the child's TAIL


# ---------------------------------------------------------------- JV-SEC-204 runner query
# Council fix1215-w3 item 28 / w10 item 3(i): running_containers(task_id) tells "none" (0) from
# "unknown" (raises). Unit tests only; sandbox/routing.py (W2 lane) wires it.
def test_running_containers_counts_the_tasks_running_sandbox_containers():
    launcher = FakeLauncher(ps_out=f"{ID1}\n{ID2}\n{ID1}\n".encode())
    assert make(launcher).running_containers("task-7") == 2          # distinct ids
    (ps,) = launcher.calls                                           # read-only: one ps
    assert ps[:2] == [ENGINE, "ps"] and "-a" not in ps               # running ones only
    assert opt(ps, "--filter") == ["label=jarvis.sandbox=1", "label=jarvis.task=task-7"]


def test_running_containers_none_is_zero_not_an_error():
    launcher = FakeLauncher(ps_out=b"\n")
    n = make(launcher).running_containers("task-7")
    assert n == 0 and type(n) is int and launcher.verbs() == ["ps"]


class _PsLauncher(FakeLauncher):
    """ps answers with the given process (rc / output / hang)."""
    def __init__(self, ps_proc):
        super().__init__()
        self.ps_proc = ps_proc

    def __call__(self, argv):
        if argv[1] == "ps":
            self.calls.append(list(argv))
            return self.ps_proc
        return super().__call__(argv)


@pytest.mark.parametrize("launcher", [
    FakeLauncher(fail=True),                                         # engine cannot be started
    _PsLauncher(FakeProc(rc=1, err=b"Cannot connect to the Docker daemon")),
    _PsLauncher(FakeProc(rc=125, out=f"{ID1}\n".encode())),          # ids, but a failed command
    _PsLauncher(FakeProc(hang=True)),                                # no answer in time
    FakeLauncher(ps_out=b"--force\n$(x)\n"),                         # output not understood
    FakeLauncher(ps_out=f"{ID1}\nWARNING: something\n".encode()),
], ids=["no-engine", "rc1", "rc125-with-ids", "timeout", "garbage", "ids-plus-garbage"])
def test_running_containers_engine_failure_is_unknown_never_zero(launcher):
    with pytest.raises(SandboxUnavailable, match="container occupancy unknown"):
        make(launcher).running_containers("task-7")
    assert "kill" not in launcher.verbs() and "rm" not in launcher.verbs()


def test_running_containers_refuses_a_bad_task_id_without_asking_the_engine():
    launcher = FakeLauncher()
    for bad in ("", "a b", "x=y", "--all", None, 7):
        with pytest.raises(ValueError):
            make(launcher).running_containers(bad)
    assert launcher.calls == []


@pytest.fixture
def host_containment():
    """COUNCIL-fix1215-w2 item 1: the trusted, default-off host-path opt-in, for one test (the
    same fixture as tests/platform/conftest.py, which this module does not see)."""
    from jarvis_platform.tools import _common
    _common.configure_host_containment(True)
    yield
    _common.configure_host_containment(False)
