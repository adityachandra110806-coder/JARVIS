"""fix1215 W6b round 3: sandbox rows (COUNCIL-fix1215-w6b-RULING items 6, 7, 8).

Hermetic: a test-only fake container ENGINE stands in for the docker / podman CLI process.
No container engine is started.
"""
from __future__ import annotations

import io
import json
import subprocess

import pytest

from jarvis_platform.sandbox.docker import DockerRunner

ENGINE = "/usr/bin/docker"
C_CREATED, C_RUNNING, C_OTHER = "c" * 64, "d" * 64, "e" * 64


class _Proc:
    def __init__(self, rc=0, out=b""):
        self.stdout, self.stderr = io.BytesIO(out), io.BytesIO(b"")
        self.returncode, self._rc = None, rc

    def wait(self, timeout=None):
        self.returncode = self._rc
        return self._rc

    def kill(self):
        pass


class FakeEngine:
    """Containers: id -> (state, labels). `ps` honours -a and label filters; `kill` only kills
    running containers; `rm -f` removes (and kills) any state unless the id is in `rm_fails`."""

    def __init__(self, containers, rm_fails=(), info=None, image_ids=None):
        self.containers = dict(containers)
        self.rm_fails = set(rm_fails)
        self.info = info or {}
        self.image_ids = dict(image_ids or {})
        self.calls = []

    def __call__(self, argv):
        self.calls.append(list(argv))
        verb = argv[1]
        if verb == "ps":
            all_states = "-a" in argv
            want = [argv[i + 1][len("label="):] for i, a in enumerate(argv) if a == "--filter"]
            ids = [cid for cid, (state, labels) in self.containers.items()
                   if (all_states or state == "running") and all(w in labels for w in want)]
            return _Proc(out=("\n".join(ids) + "\n").encode())
        if verb == "kill":
            killed = [i for i in argv[2:] if self.containers.get(i, ("",))[0] == "running"]
            for i in killed:
                self.containers[i] = ("exited", self.containers[i][1])
            return _Proc(rc=0 if len(killed) == len(argv[2:]) else 1,
                         out=("\n".join(killed) + "\n").encode())
        if verb == "rm":
            gone = [i for i in argv[3:] if i in self.containers and i not in self.rm_fails]
            for i in gone:
                del self.containers[i]
            return _Proc(rc=0 if len(gone) == len(argv[3:]) else 1,
                         out=("\n".join(gone) + "\n").encode())
        if verb == "info":
            key = argv[3]
            rc, out = self.info.get(key, (1, b""))
            return _Proc(rc=rc, out=out)
        if verb == "image":
            ref = argv[-1]
            if "--format" in argv:
                if ref in self.image_ids:
                    return _Proc(out=(self.image_ids[ref] + "\n").encode())
                return _Proc(rc=1)
            return _Proc(rc=0 if (ref in self.image_ids or ref in self.image_ids.values()) else 1)
        raise AssertionError(f"unexpected engine call: {argv}")


def make(engine, **kw):
    kw.setdefault("user", "1000:1000")
    kw.setdefault("sleeper", lambda s: None)
    return DockerRunner(ENGINE, launcher=engine, **kw)


TASK = {"jarvis.sandbox=1", "jarvis.task=task-7"}


# ---------------------------------------------------------------- JV-REL-207 (item 6)
def test_rel207_stop_task_removes_created_and_running_containers_only_of_that_task():
    eng = FakeEngine({C_CREATED: ("created", TASK), C_RUNNING: ("running", TASK),
                      C_OTHER: ("running", {"jarvis.sandbox=1", "jarvis.task=other"})})
    assert make(eng).stop_task("task-7") == 2
    assert set(eng.containers) == {C_OTHER}              # the unrelated container is untouched
    assert eng.containers[C_OTHER][0] == "running"
    ps = eng.calls[0]
    assert "-a" in ps
    assert "label=jarvis.task=task-7" in ps and "label=jarvis.sandbox=1" in ps


def test_rel207_a_failed_removal_is_not_counted():
    eng = FakeEngine({C_CREATED: ("created", TASK), C_RUNNING: ("running", TASK)},
                     rm_fails={C_CREATED})
    assert make(eng).stop_task("task-7") == 1
    assert C_CREATED in eng.containers and C_RUNNING not in eng.containers


# ---------------------------------------------------------------- JV-SEC-209 (item 8)
DOCKER_Q, PODMAN_ROOTLESS_Q, PODMAN_SEC_Q = ("{{json .SecurityOptions}}",
                                             "{{.Host.Security.Rootless}}",
                                             "{{json .Host.Security}}")


def _docker_opts(*opts):
    return {DOCKER_Q: (0, json.dumps(["name=rootless", *opts]).encode())}


def _podman_sec(sec, rc=0):
    raw = sec if isinstance(sec, bytes) else json.dumps(sec).encode()
    return {PODMAN_ROOTLESS_Q: (0, b"true\n"), PODMAN_SEC_Q: (rc, raw)}


SECCOMP_CASES = [
    # engine, info answers, expected engine_seccomp()["seccomp"]
    ("docker", _docker_opts("name=seccomp,profile=builtin"), True),           # enabled
    ("docker", _docker_opts("name=seccomp,profile=default"), True),           # enabled (older)
    ("docker", _docker_opts("name=seccomp,profile=unconfined"), False),       # disabled
    ("docker", _docker_opts("name=cgroupns"), False),                         # absent
    ("docker", {DOCKER_Q: (0, b"not json")}, None),                           # unreadable
    ("docker", {DOCKER_Q: (1, b"")}, None),                                   # unreadable
    ("podman", _podman_sec({"seccompEnabled": True,
                            "seccompProfilePath": "/usr/share/containers/seccomp.json",
                            "rootless": True}), True),                        # enabled
    ("podman", _podman_sec({"seccompEnabled": False, "seccompProfilePath": "",
                            "rootless": True}), False),                       # disabled
    ("podman", _podman_sec({"seccompEnabled": True, "seccompProfilePath": "",
                            "rootless": True}), False),                       # no active profile
    ("podman", _podman_sec({"rootless": True}), False),                       # absent
    ("podman", _podman_sec(b"", rc=125), None),                               # unreadable
    ("podman", _podman_sec(b"garbage"), None),                                # unreadable
]


@pytest.mark.parametrize("kind,info,expect", SECCOMP_CASES)
def test_sec209_engine_seccomp_needs_affirmative_evidence(kind, info, expect):
    eng = FakeEngine({}, info=info)
    r = make(eng, engine_kind=kind)
    assert r.engine_seccomp()["seccomp"] is expect
    assert [c[1] for c in eng.calls] == ["info"]                     # read-only, no container


@pytest.mark.parametrize("kind,info,expect", SECCOMP_CASES)
def test_sec209_sandbox_gate_admits_only_rootless_with_seccomp(kind, info, expect, monkeypatch):
    import jarvis_platform.sandbox as sb
    monkeypatch.setattr(sb, "_verified", {})
    r = make(FakeEngine({}, info=info), engine_kind=kind)
    rep = sb.verify_runner_rootless(r, env={}, in_docker_group=lambda: False)
    assert rep["ok"] is (expect is True)
    assert rep["status"] == ("ROOTLESS" if expect is True else "UNVERIFIED")


def test_sec209_rootless_check_is_preserved(monkeypatch):
    import jarvis_platform.sandbox as sb
    monkeypatch.setattr(sb, "_verified", {})
    info = {DOCKER_Q: (0, json.dumps(["name=seccomp,profile=builtin"]).encode())}  # rootful
    rep = sb.verify_runner_rootless(make(FakeEngine({}, info=info)), env={},
                                    in_docker_group=lambda: False)
    assert rep["status"] == "ADVISORY" and rep["ok"] is False


def test_sec209_a_runner_without_a_seccomp_probe_is_refused(monkeypatch):
    import jarvis_platform.sandbox as sb
    monkeypatch.setattr(sb, "_verified", {})

    class OnlyRootless:
        engine_kind, engine_path = "podman", "/usr/bin/podman"

        def engine_security(self):
            return {"rootless": True, "detail": "rootless"}

    rep = sb.verify_runner_rootless(OnlyRootless(), env={}, in_docker_group=lambda: False)
    assert rep["ok"] is False and rep["status"] == "UNVERIFIED"

# ---------------------------------------------------------------- JV-SEC-208 (item 7)
TAG = "jarvis-sandbox:py312"
ID_A, ID_B = "sha256:" + "1" * 64, "sha256:" + "2" * 64


def _build(monkeypatch, env, image_ids):
    import jarvis_platform.sandbox as sb
    from jarvis_platform.sandbox import docker as sbx_docker
    eng = FakeEngine({}, image_ids=image_ids)
    monkeypatch.setattr(sbx_docker, "detect_engine", lambda env=None, which=None: ("docker", ENGINE))
    monkeypatch.setattr(sbx_docker, "_default_launcher", eng)
    return sb._build_runner(env), eng


@pytest.mark.parametrize("env", [
    {"JARVIS_SANDBOX_REQUIRE_PIN": "1"},                                    # missing pin
    {"JARVIS_SANDBOX_REQUIRE_PIN": "1", "JARVIS_SANDBOX_IMAGE_ID": ""},     # empty pin
    {"JARVIS_SANDBOX_IMAGE_ID": "sha256:XYZ"},                              # malformed pin
    {"JARVIS_SANDBOX_IMAGE_ID": "1" * 64},                                  # malformed pin
    {"JARVIS_SANDBOX_IMAGE": TAG, "JARVIS_SANDBOX_IMAGE_ID": ID_B},         # mismatched pin
    {"JARVIS_SANDBOX_BASE_IMAGE": "python:3.12", "JARVIS_SANDBOX_IMAGE": TAG},  # record w/o id
])
def test_sec208_night_shift_refuses_missing_malformed_or_mismatched_pins(monkeypatch, env):
    runner, eng = _build(monkeypatch, env, {TAG: ID_A})
    assert runner is None
    assert not any(c[1] == "run" for c in eng.calls)


def test_sec208_matching_pin_launches_by_the_verified_id_even_if_the_tag_moves(monkeypatch, tmp_path):
    env = {"JARVIS_SANDBOX_REQUIRE_PIN": "1", "JARVIS_SANDBOX_IMAGE": TAG,
           "JARVIS_SANDBOX_IMAGE_ID": ID_A}
    runner, eng = _build(monkeypatch, env, {TAG: ID_A})
    assert runner is not None and runner.image == ID_A
    eng.image_ids[TAG] = ID_B                         # the tag moves to another image
    argv = runner.build_run_argv(["python", "-V"], workdir=str(tmp_path))
    assert ID_A in argv and TAG not in argv
    assert argv[argv.index(ID_A) + 1:] == ["python", "-V"]


def test_sec208_outside_night_shift_the_configured_tag_is_still_used(monkeypatch):
    runner, _ = _build(monkeypatch, {"JARVIS_SANDBOX_IMAGE": TAG}, {TAG: ID_A})
    assert runner is not None and runner.image == TAG
