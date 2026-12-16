"""Shared tests/platform fixtures.

``b6_binding`` is TEST-ONLY (see tests/platform/_b6_test_binding.py): it gives a test a verified,
emulated B6 safety binding for one disposable (db, halt) layout, exactly as #83's own tests do via
tests/_cp0708_service_worker.enroll_runtime. Without B6 code in the tree it is a no-op.

Isolated-pytest fixtures (AUD-1211-036, Decision 39/42):
Contained children run as `<python> -I <bootstrap> ...`. Isolated mode (-I) ignores PYTHONPATH and
the user site, so a contained `python -m pytest` (app_test, the approved terminal pytest, the build
pipeline's test stage) works only when pytest is installed in the interpreter's OWN site-packages:
a venv (the deployment layout, HARDWARE_RUNBOOK Stage 4) or the system packages. On a host where
pytest is reachable only through PYTHONPATH or the user site, those tests cannot run; they skip
with the reason below instead of failing (or, worse, passing for the wrong reason).
"""
import subprocess
import sys

import pytest

from tests.platform._b6_test_binding import enroll_test_binding

ISOLATED_PYTEST_REASON = ("pytest is not importable by `python -I` on this host (it is installed "
                          "only on PYTHONPATH or the user site): a contained `python -m pytest` "
                          "needs pytest in the interpreter's own site-packages (venv or system)")


@pytest.fixture(scope="session", autouse=True)
def _inject_sim_binding():
    """JV-ARCH-2261: the [SIMULATED] sim harness no longer imports tests/; this non-deployed
    wiring injects the TEST-ONLY emulation for every platform test that boots a Sim world."""
    from jarvis_platform.sim import harness
    from tests.platform import _b6_test_binding
    harness.install_sim_binding(_b6_test_binding)
    yield
    harness.install_sim_binding(None)


@pytest.fixture
def b6_binding(monkeypatch):
    """TEST-ONLY: call ``b6_binding(db, halt)`` before building a Runtime/KillSwitch on those paths."""
    return lambda db, halt: enroll_test_binding(db, halt, monkeypatch)


@pytest.fixture(scope="session")
def isolated_pytest_ok():
    """True when `<this python> -I -c "import pytest"` works (what a contained child can see)."""
    try:
        p = subprocess.run([sys.executable, "-I", "-c", "import pytest"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0


@pytest.fixture
def needs_isolated_pytest(isolated_pytest_ok):
    if not isolated_pytest_ok:
        pytest.skip(ISOLATED_PYTEST_REASON)

@pytest.fixture(autouse=True)
def _no_leftover_call_meter():
    """JV-REL-103: build_daemon() sets a PROCESS-WIDE call meter that carries the daemon's kill
    switch. One process is one daemon in production; in a test process the meter of a daemon
    built by an earlier test would outlive it, and its kill switch (bound to that test's temp
    dir) correctly reads as halted afterwards, refusing later tests' vision / tier-3 model
    calls. Each test therefore ends with no active meter."""
    yield
    try:
        from jarvis_platform.budget.usage import set_active_meter
    except ImportError:
        return
    set_active_meter(None)



@pytest.fixture
def host_containment():
    """COUNCIL-fix1215-w2 item 1 (owner Decision 71): production REFUSES to run model-written
    code on the host; it runs only in the container sandbox. A test that drives a REAL child
    through a tool on the best-effort host path must say so by using this fixture: it switches on
    the trusted, default-off opt-in (tools/_common.configure_host_containment) for that test only
    and switches it off afterwards. A deliberate, labelled gate, not a weakened assertion."""
    from jarvis_platform.tools import _common
    _common.configure_host_containment(True)
    yield
    _common.configure_host_containment(False)
