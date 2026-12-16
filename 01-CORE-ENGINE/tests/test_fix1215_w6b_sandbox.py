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
