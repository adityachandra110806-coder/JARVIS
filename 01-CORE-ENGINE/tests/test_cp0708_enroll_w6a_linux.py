"""COUNCIL-fix1215-w6a K1, Linux legs (FIXED-UNVERIFIED-ON-LINUX until run on the Ubuntu host).

Any uid; no root. The hermetic legs are in tests/test_cp0708_enroll_w6a.py."""

import json
import subprocess
import sys

import pytest

if sys.platform != "linux":
    pytest.skip("Linux-only W6a K1 tests (lead's Ubuntu run)", allow_module_level=True)

from tests.test_cp0708_enroll import ENGINE, ENROLL, MAINTENANCE  # noqa: E402

# --------------------------------------------------------------------------- item 7: JV-SEC-700

LOAD_PROBE = r"""
import json, sys, types
from pathlib import Path
engine, enroll = sys.argv[1], sys.argv[2]
sys.path.insert(0, engine)          # -I -S: neither the script dir nor site-packages is on sys.path
E = types.ModuleType("enroll_under_test")
E.__file__ = enroll
exec(compile(open(enroll, "rb").read(), enroll, "exec"), E.__dict__)
# The checkout is not root-owned: only the custody checks are stubbed; the flag check, the
# script-path check, the no-follow read and the reviewed-hash comparison are the real ones.
E._require_protected = lambda *a, **k: None
E._cp0708 = lambda: Path(enroll).parent
E._check_load_paths()
raw = E._read_helper(E._cp0708() / E.HELPER_NAME)
ok = E._sha256(raw) == E.HELPER_SHA256
ns = {"__name__": "_cp0708_helper_under_test", "__file__": str(E._cp0708() / E.HELPER_NAME)}
exec(compile(raw, ns["__file__"], "exec"), ns)
print(json.dumps({"hash_ok": ok, "isolated": sys.flags.isolated, "no_site": sys.flags.no_site,
                  "loaded": callable(ns.get("assert_flag")) and callable(ns.get("record_intent"))}))
"""


def test_sec700_reviewed_helper_loads_under_isolated_no_site_python():
    done = subprocess.run([sys.executable, "-I", "-S", "-c", LOAD_PROBE, str(ENGINE), str(ENROLL)],
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result == {"hash_ok": True, "isolated": 1, "no_site": 1, "loaded": True}, result


def test_sec700_enroll_refuses_under_isolated_python_with_site():
    done = subprocess.run([sys.executable, "-I", "-c", LOAD_PROBE, str(ENGINE), str(ENROLL)],
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert done.returncode != 0
    assert "must run as /usr/bin/python3 -IS" in done.stderr, done.stderr


def test_sec700_maintenance_shebang_runs_under_both_flags():
    assert MAINTENANCE.read_bytes().startswith(b"#!/usr/bin/python3 -IS\n")
