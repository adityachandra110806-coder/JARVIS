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

    def __init__(self, run_proc=None, ps_out=b"", image_rc=0, fail=False):
        self.calls, self.run_proc, self.ps_out = [], run_proc or FakeProc(), ps_out
        self.image_rc, self.fail = image_rc, fail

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
        raise AssertionError(f"unexpected engine call: {argv}")

    def verbs(self):
        return [c[1] for c in self.calls]


def make(launcher=None, **kw):
    kw.setdefault("user", "1000:1000")
    return DockerRunner(ENGINE, launcher=launcher or FakeLauncher(), **kw)


def opt(argv, flag):
    """All values given for `flag` in the engine part of the argv."""
    return [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == flag]


@pytest.fixture
def wd(tmp_path):
    d = tmp_path / "ws"
    d.mkdir()
    return str(d)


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
    assert opt(a, "--label") == ["jarvis.sandbox=1", "jarvis.task=task-1"]
    name = opt(a, "--name")
    assert len(name) == 1 and name[0].startswith("jarvis-sbx-task-1-")
    # the image, then the command, are the tail: nothing of the command is parsed as a flag
    assert a[-4:] == ["jarvis-sandbox:py312", "python", "-I", "x.py"]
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
    ps, kill = launcher.calls
    assert ps[:2] == [ENGINE, "ps"] and "-a" not in ps
    assert opt(ps, "--filter") == ["label=jarvis.sandbox=1", "label=jarvis.task=task-7"]
    assert kill == [ENGINE, "kill", ID1, ID2]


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


def test_startup_reap_without_engine_is_a_no_op(monkeypatch):
    monkeypatch.setattr(sandbox, "get_runner", lambda: None)
    assert sandbox.startup_reap() == 0


def test_startup_reap_never_raises(monkeypatch):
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
    launcher = FakeLauncher(image_rc=0)
    monkeypatch.setattr(sbx_docker, "detect_engine", lambda env=None, which=None: ("podman", ENGINE))
    monkeypatch.setattr(sbx_docker, "_default_launcher", launcher)
    monkeypatch.setenv("JARVIS_SANDBOX_IMAGE", "registry.local/jarvis/sbx:1")
    monkeypatch.setenv("JARVIS_SANDBOX_PIDS", "32")
    r = sandbox.get_runner()
    assert type(r) is DockerRunner and r.engine_kind == "podman"
    assert (r.image, r.pids_limit, r.allow_network) == ("registry.local/jarvis/sbx:1", 32, False)
    assert launcher.calls == [[ENGINE, "image", "inspect", "registry.local/jarvis/sbx:1"]]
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
    monkeypatch.setattr(routing, "get_runner", lambda: None)
    assert routing.route(["python", "x.py"], **kw) is None          # no engine: legacy path
    assert launcher.calls == []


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
    tail = a[a.index("jarvis-sandbox:py312") + 1:]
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
    tail = a[a.index("jarvis-sandbox:py312") + 1:]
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


def test_without_engine_code_run_keeps_the_best_effort_label(monkeypatch, task_ws):
    monkeypatch.setattr(routing, "get_runner", lambda: None)
    routing.register_task_workspace("t1", task_ws)
    res = code.run({"source": "print('legacy')"})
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
    with pytest.raises(ValueError):
        routing.register_task_workspace("", str(a))
