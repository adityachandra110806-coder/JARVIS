"""Shared fixtures for tests/platform (AUD-1211-036, Decision 39/42).

Contained children run as `<python> -I <bootstrap> ...`. Isolated mode (-I) ignores PYTHONPATH and
the user site, so a contained `python -m pytest` (app_test, the approved terminal pytest, the build
pipeline's test stage) works only when pytest is installed in the interpreter's OWN site-packages:
a venv (the deployment layout, HARDWARE_RUNBOOK Stage 4) or the system packages. On a host where
pytest is reachable only through PYTHONPATH or the user site, those tests cannot run; they skip
with the reason below instead of failing (or, worse, passing for the wrong reason)."""
import subprocess
import sys

import pytest

ISOLATED_PYTEST_REASON = ("pytest is not importable by `python -I` on this host (it is installed "
                          "only on PYTHONPATH or the user site): a contained `python -m pytest` "
                          "needs pytest in the interpreter's own site-packages (venv or system)")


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
