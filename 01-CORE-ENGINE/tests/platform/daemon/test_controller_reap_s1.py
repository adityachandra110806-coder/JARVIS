"""Council COUNCIL-m1-safety-r1 S1: container reaping and the daemon's process ledger belong to the
queue-owning JarvisDaemon.start(); a standalone `api` (build_daemon + authorize_missions) touches
neither, keeps its in-memory halt watcher, and leaves the daemon's processes and containers alone.
No container engine is used: the runner is a recording fake; the engine argv is built, not run.
"""
import os

import pytest

from jarvis_platform import __main__ as M
from jarvis_platform import sandbox
from jarvis_platform.daemon import procs
from jarvis_platform.sandbox.docker import DockerRunner


class RecordingRunner:
    def __init__(self):
        self.reaped = []

    def reap_orphans(self, controller=None):
        self.reaped.append(controller)
        return 0

    def stop_task(self, task_id):
        return 0


@pytest.fixture
def world(tmp_path, monkeypatch, b6_binding):
    app, data = tmp_path / "app", tmp_path / "data"
    (app / "workspace").mkdir(parents=True)
    data.mkdir()
    (tmp_path / "halt").mkdir()
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")
    runner = RecordingRunner()
    monkeypatch.setattr(sandbox, "get_runner", lambda: runner)
    leftovers = []
    monkeypatch.setattr(procs, "reap_leftovers", lambda: (leftovers.append(procs._ledger_path), 0)[1])
    procs.configure_ledger(None)
    # The controller id is process-global: any earlier test that ran JarvisDaemon.start() in this
    # process leaves it at DAEMON_CONTROLLER. Start every test from the module's own default
    # (`proc-<pid>`, what a fresh standalone process has) and restore the prior value afterwards.
    monkeypatch.setattr(sandbox, "_controller", f"proc-{os.getpid()}")
    assert sandbox.controller_id() != sandbox.DAEMON_CONTROLLER
    yield type("W", (), {"data": data, "runner": runner, "leftovers": leftovers})
    procs.configure_ledger(None)


def test_standalone_api_construction_and_authorization_reap_nothing(world, monkeypatch):
    from jarvis_platform.api import server as S
    monkeypatch.setattr(S, "build_api_context", lambda d: object())
    d, _ctx, _refusal = S.standalone_context()
    assert world.runner.reaped == []                    # no container reaper
    assert world.leftovers == []                        # no leftover-process reaper
    assert procs._ledger_path is None                   # the daemon's ledger is not opened
    assert sandbox.controller_id() != sandbox.DAEMON_CONTROLLER
    assert d.halt_watcher is not None                   # its own in-memory watcher stays


def test_daemon_start_reaps_only_its_own_containers_and_owns_the_ledger(world):
    d = M.build_daemon(dispatcher=lambda step: None)
    assert world.runner.reaped == [] and procs._ledger_path is None   # construction: nothing
    d._take_controller_role()
    assert world.runner.reaped == [sandbox.DAEMON_CONTROLLER]          # scoped by controller label
    assert procs._ledger_path == str(world.data / "tracked_procs.jsonl")
    assert sandbox.controller_id() == sandbox.DAEMON_CONTROLLER


def test_containers_carry_the_controller_label_and_the_reaper_filters_on_it(tmp_path, monkeypatch):
    seen = []

    class P:
        returncode, stdout, stderr = 0, None, None

        def wait(self, timeout=None):
            return 0

    def launcher(argv):
        seen.append(argv)
        return P()
    r = DockerRunner("/usr/bin/docker", launcher=launcher, user="1000:1000")
    monkeypatch.setattr(sandbox, "_controller", "proc-4242")             # e.g. a standalone api
    argv = r.build_run_argv(["true"], workdir=str(tmp_path), task_id="t1")
    assert "jarvis.controller=proc-4242" in argv
    r.reap_orphans(controller="daemon")
    ps = seen[-1]
    assert "label=jarvis.controller=daemon" in ps and "label=jarvis.sandbox=1" in ps
    with pytest.raises(ValueError):
        r.reap_orphans(controller="bad id")
