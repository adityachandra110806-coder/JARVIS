"""REVIEW-C2 M-1: the F-5 manifest-probe seam (01-CORE-ENGINE/conftest.py) is
active for capabilities/tests too, so the capability harnesses run in legacy
mode whatever the host's /etc/jarvis manifest or the shell's JARVIS_STATE say
(contract WP-C r2.1 F-5: the hermetic suite and A28 do not depend on the host).
"""

import os
import subprocess
import sys
from pathlib import Path

from capabilities.demo_harness import refuse_in_r1
from core import state_client

ENGINE = Path(__file__).resolve().parents[2]


def test_seam_is_active_for_capability_tests():
    assert state_client.MANIFEST_PROBE != "/etc/jarvis/safety-manifest.json"
    assert not os.path.exists(state_client.MANIFEST_PROBE)
    assert "JARVIS_STATE" not in os.environ
    assert state_client.r1_required() is False
    refuse_in_r1("seam check")            # legacy mode: no HarnessRefusedInR1


def _run_seam_check(tmp_path, label, *extra):
    env = dict(os.environ)
    env["JARVIS_STATE"] = str(tmp_path / "state")
    node = (Path(__file__).relative_to(ENGINE).as_posix()
            + "::test_seam_is_active_for_capability_tests")
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--basetemp", str(tmp_path / label), *extra, node],
        cwd=str(ENGINE), env=env, capture_output=True, text=True, timeout=300)


def test_jarvis_state_in_the_environment_does_not_flip_the_harness_to_r1(tmp_path):
    """A pytest run of the check above with JARVIS_STATE set in the process
    environment still passes: the seam removes it before the test body. The
    same run without any conftest fails, so the check is not vacuous."""
    proc = _run_seam_check(tmp_path, "bt-seam")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "1 passed" in proc.stdout
    bare = _run_seam_check(tmp_path, "bt-noconftest", "--noconftest")
    assert bare.returncode == 1 and "1 failed" in bare.stdout, bare.stdout + bare.stderr
