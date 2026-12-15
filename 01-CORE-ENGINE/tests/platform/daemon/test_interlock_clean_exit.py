"""cp0708 interlock v2 daemon side (COUNCIL-b6r1-interlock-v2-r1 Condition 2; Owner Decision 59, Q-6).

I2-T17: `python -m jarvis_platform daemon` writes the clean-exit marker only after an orderly stop
request, completed shutdown including the API, a run that never observed a halt and a final
fail-closed safety check; otherwise (and on a write error) it exits 1. Without the interlock setting
nothing changes. The halt observation is tracked apart from the latch that resume() clears.
"""
from types import SimpleNamespace

import pytest

from core import interlock_marker
from jarvis_platform import __main__ as M
from jarvis_platform.bus import InMemoryBus
from jarvis_platform.daemon import JarvisDaemon, MissionQueue

MARKER_DIR = "/var/lib/jarvis-interlock-v2/clean-exit"   # Council COUNCIL-b6r1-interlock-v2-r6
LEGACY_MARKER_DIR = "/var/lib/jarvis-clean-exit"


class StubDaemon:
    def __init__(self, *, stop=True, halt_seen=False, final=True, run_error=None):
        self.stopping, self.halt_observed, self.final, self.run_error = stop, halt_seen, final, run_error
        self._stopped = False
        self.final_checks = 0

    def run(self, hold_on_halt=False):
        if self.run_error:
            raise self.run_error
        self._stopped = True

    def final_safety_check(self):
        self.final_checks += 1
        if isinstance(self.final, Exception):
            raise self.final
        return self.final


@pytest.fixture
def harness(monkeypatch):
    state = SimpleNamespace(daemon=StubDaemon(), writes=[], write_error=None, built=0)

    def build():
        state.built += 1
        return state.daemon

    def write():
        if state.write_error:
            raise state.write_error
        state.writes.append(True)
        return b""

    monkeypatch.setattr(M, "planner_config_error", lambda env=None: None)
    monkeypatch.setattr(M, "r1_refusal", lambda: None)
    monkeypatch.setattr(M, "build_daemon", build)
    monkeypatch.setattr(interlock_marker, "write_clean_exit_marker", write)
    monkeypatch.setenv("JARVIS_CLEAN_EXIT_DIR", MARKER_DIR)
    return state


def test_orderly_stop_writes_the_marker(harness, capsys):
    assert M.main(["daemon"]) == 0
    assert harness.writes == [True] and harness.daemon.final_checks == 1
    assert "JARVIS-CLEAN-EXIT-MARKER: written" in capsys.readouterr().out


@pytest.mark.parametrize("daemon,reason", [
    (StubDaemon(stop=False), "no orderly stop request"),
    (StubDaemon(halt_seen=True), "this run observed a halt"),
    (StubDaemon(final=False), "final safety check"),
    (StubDaemon(final=RuntimeError("writer unreachable")), "final safety check"),
])
def test_no_marker_and_exit_1(harness, capsys, daemon, reason):
    harness.daemon = daemon
    assert M.main(["daemon"]) == 1
    assert harness.writes == []
    assert f"JARVIS-CLEAN-EXIT-MARKER: not written ({reason}" in capsys.readouterr().out


def test_incomplete_shutdown_writes_no_marker(harness):
    harness.daemon.run = lambda hold_on_halt=False: None      # returned without stop() completing
    assert M.main(["daemon"]) == 1 and harness.writes == []


def test_write_error_exits_1(harness, capsys):
    harness.write_error = interlock_marker.MarkerError("marker directory is not empty")
    assert M.main(["daemon"]) == 1
    assert "JARVIS-CLEAN-EXIT-MARKER: write failed: MarkerError" in capsys.readouterr().out


def test_run_failure_writes_no_marker(harness):
    harness.daemon = StubDaemon(run_error=RuntimeError("boom"))
    assert M.main(["daemon"]) == 1 and harness.writes == []


def test_api_shutdown_failure_writes_no_marker(harness, monkeypatch):
    class Srv:
        def shutdown(self):
            raise OSError("API shutdown failed")

        def server_close(self):
            pass

    import jarvis_platform.api.server as server
    monkeypatch.setattr(server, "start_api_in_daemon", lambda d: Srv())
    with pytest.raises(OSError):
        M.main(["daemon", "--api"])
    assert harness.writes == []


def test_api_shut_down_before_the_marker(harness, monkeypatch):
    order = []

    class Srv:
        def shutdown(self):
            order.append("shutdown")

        def server_close(self):
            order.append("close")

    import jarvis_platform.api.server as server
    monkeypatch.setattr(server, "start_api_in_daemon", lambda d: Srv())
    monkeypatch.setattr(interlock_marker, "write_clean_exit_marker",
                        lambda: order.append("marker"))
    assert M.main(["daemon", "--api"]) == 0
    assert order == ["shutdown", "close", "marker"]


def test_without_the_interlock_nothing_changes(harness, monkeypatch):
    monkeypatch.delenv("JARVIS_CLEAN_EXIT_DIR")
    harness.daemon = StubDaemon(stop=False, halt_seen=True)
    assert M.main(["daemon"]) == 0
    assert harness.writes == [] and harness.daemon.final_checks == 0


def test_wrong_marker_setting_refuses_before_building(harness, monkeypatch):
    monkeypatch.setenv("JARVIS_CLEAN_EXIT_DIR", "/tmp/elsewhere")
    assert M.main(["daemon"]) == M.EXIT_CONFIG
    assert harness.built == 0 and harness.writes == []


@pytest.mark.parametrize("name, value", [
    ("JARVIS_CLEAN_EXIT_DIR", LEGACY_MARKER_DIR),          # Council r6: the legacy value
    ("JARVIS_CLEAN_EXIT_PATH", MARKER_DIR),               # Council r6: an alias setting
])
def test_r6_legacy_or_alias_marker_setting_refuses_before_building(harness, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    assert M.main(["daemon"]) == M.EXIT_CONFIG
    assert harness.built == 0 and harness.writes == []


# ------------------------------------------------------------ daemon halt observation

class Rt:
    def __init__(self):
        self.halted = False
        self.kill_switch = self
        self.data = None

    def status(self):
        if self.halted == "error":
            raise RuntimeError("unreadable")
        return SimpleNamespace(halted=self.halted, detail="")

    def preflight(self):
        return {"blockers": []}


class Engine:
    def create(self, goal):
        return "m"

    def run(self, mid):
        return SimpleNamespace(state=SimpleNamespace(value="DONE"), reason="")


def daemon(rt, **kw):
    return JarvisDaemon(rt=rt, engine=Engine(), queue=MissionQueue(), bus=InMemoryBus(),
                        sleep=lambda s: None, **kw)


def test_halt_observation_survives_resume():
    rt = Rt()
    d = daemon(rt)
    d.start()
    assert d.halt_observed is False and d.final_safety_check() is True
    rt.halted = True
    assert d.tick()["halted"] and d._latched
    rt.halted = False
    d.resume(operator=True)
    assert d._latched is False                 # the latch is cleared ...
    assert d.halt_observed is True             # ... the observation is not
    assert d.final_safety_check() is False


def test_unreadable_kill_switch_counts_as_observed():
    rt = Rt()
    d = daemon(rt)
    rt.halted = "error"
    assert d.final_safety_check() is False and d.halt_observed is True


def test_halt_watcher_observation_counts():
    watcher = SimpleNamespace(halts=1, running=lambda: True)
    d = daemon(Rt(), halt_watcher=watcher)
    assert d.halt_observed is True
    d2 = daemon(Rt(), halt_watcher=SimpleNamespace(halts=SimpleNamespace()))
    assert d2.halt_observed is False           # a non-int double is not evidence either way
