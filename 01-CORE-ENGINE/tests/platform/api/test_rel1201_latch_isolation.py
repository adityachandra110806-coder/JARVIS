"""JV-REL-1201 (COUNCIL-fix1215-w6c item 4): two API tests built a kernel KillSwitch with no
safety binding, which sets core.safety's set-once process latch for the rest of the pytest
process, so every later test in that process saw a halted system (order dependence).

Each affected test is run with an affected neighbour (a test that needs the latch unset) in a
fresh pytest process, in both orders; both orders must give the same, passing result.
"""
import os
import subprocess
import sys

import pytest

ORDER_CHECK = "JARVIS_TEST_REL1201_ORDER_CHECK"
AFFECTED = (
    "tests/platform/api/test_api_halt_autonomy_aud1211.py::"
    "test_real_kill_switch_unprovisioned_host_halt_is_200_not_500",
    "tests/platform/api/test_api_preflight_gate_fix.py::"
    "test_api_reports_broker_unavailable_instead_of_empty_list",
)
NEIGHBOUR = "tests/platform/api/test_rel1201_latch_isolation.py::test_neighbour_sees_no_process_latch"


def test_neighbour_sees_no_process_latch():
    """The affected neighbour: only meaningful inside the order check below."""
    if os.environ.get(ORDER_CHECK) != "1":
        pytest.skip("JV-REL-1201 neighbour: runs only inside the order check")
    from core import safety
    assert safety.process_latch_reason() is None


def _run(request, tmp_path, tag, nodes):
    env = dict(os.environ, **{ORDER_CHECK: "1"})
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                        "--basetemp", str(tmp_path / tag), *nodes],
                       cwd=str(request.config.rootpath), env=env, capture_output=True, text=True,
                       timeout=600, stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout[-3000:] + p.stderr[-2000:]


@pytest.mark.parametrize("affected", AFFECTED)
def test_affected_test_and_neighbour_pass_in_both_orders(request, tmp_path, affected):
    first = _run(request, tmp_path, "a", [affected, NEIGHBOUR])
    second = _run(request, tmp_path, "b", [NEIGHBOUR, affected])
    assert first[0] == 0 and "2 passed" in first[1], first
    assert second[0] == 0 and "2 passed" in second[1], second
