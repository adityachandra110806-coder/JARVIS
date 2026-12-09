"""P7 integration: the sim keeps preflight STRICT; only host-OS blockers are waived, in-process only."""
import inspect

import pytest

from jarvis_platform import __main__ as M
from jarvis_platform.daemon import DaemonRefused, JarvisDaemon
from jarvis_platform.sim.harness import HOST_OS_BLOCKER_PREFIXES, sim_preflight


class _Rt:
    def __init__(self, blockers):
        self.blockers = blockers

    def preflight(self):
        return {"go": not self.blockers, "blockers": list(self.blockers)}


def test_sim_preflight_waives_only_host_os_blockers():
    rt = _Rt(["kill switch is advisory: x", "scope guard is advisory: y", "executable configuration: z",
              "kill switch halted: by test", "audit chain: broken", "running as root: no",
              "workspace not nested under app: w"])
    waived = []
    rep = sim_preflight(rt, waived)
    assert len(waived) == 3 and all(w.startswith(HOST_OS_BLOCKER_PREFIXES) for w in waived)
    assert rep["blockers"] == ["kill switch halted: by test", "audit chain: broken", "running as root: no",
                               "workspace not nested under app: w"]
    assert rep["go"] is False


def test_sim_preflight_clean_host_goes():
    rep = sim_preflight(_Rt(["kill switch is advisory: x"]))
    assert rep["go"] is True and rep["blockers"] == []


def test_no_cli_or_env_path_to_preflight_injection():
    # build_daemon takes no preflight / strict argument; the CLI refuses unknown flags.
    params = inspect.signature(M.build_daemon).parameters
    assert set(params) == {"dispatcher"}
    assert "strict_preflight" not in inspect.signature(JarvisDaemon).parameters
    src = inspect.getsource(M)
    assert "sim_preflight" not in src and "JARVIS_SKIP" not in src


def test_booted_sim_runs_real_preflight_and_waives_only_host_os(tmp_path):
    from jarvis_platform.sim.harness import Sim
    with Sim(str(tmp_path)) as s:
        rep = sim_preflight(s.daemon.rt)
        assert rep["go"] is True
        assert "checks" in rep                      # the real kernel report, not a stub
        assert all(str(b).startswith(HOST_OS_BLOCKER_PREFIXES) for b in rep["sim_waived_blockers"])
        assert s.daemon.state.preflight_blockers == []


def test_injected_preflight_blocker_refuses_real_daemon(tmp_path):
    from jarvis_platform.sim.harness import Sim
    with Sim(str(tmp_path)) as s:
        d = s.daemon
        d._preflight = lambda: {"blockers": ["audit chain: broken"]}
        with pytest.raises(DaemonRefused):
            d.start()
