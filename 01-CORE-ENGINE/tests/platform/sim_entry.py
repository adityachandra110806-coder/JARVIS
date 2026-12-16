"""TEST / SIM SUPPORT ONLY (not product code): the [SIMULATED] sim entry point.

JV-ARCH-2261 (COUNCIL-fix1215-w3 item 9): jarvis_platform/sim/harness.py takes its TEST-ONLY B6
emulation by injection. This non-deployed wiring injects tests/platform/_b6_test_binding.py and
then runs the unchanged sim CLI:

    python -m tests.platform.sim_entry run-all [--report out.md] [--json out.json]
"""
from __future__ import annotations

import sys

from jarvis_platform.sim import harness
from jarvis_platform.sim.runner import main as sim_main
from tests.platform import _b6_test_binding


def main(argv=None) -> int:
    harness.install_sim_binding(_b6_test_binding)
    try:
        return sim_main(argv)
    finally:
        harness.install_sim_binding(None)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
