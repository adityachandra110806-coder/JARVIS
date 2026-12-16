"""fix1215 W6b round 3: JV-SEC-1607 (COUNCIL-fix1215-w6b-RULING item 46).

Address-only fixtures (no DNS, no network). The explicit deny-network list must hold whatever
the interpreter's ipaddress tables say: the "blind" fixture makes every ipaddress classifier
report a public, global address, so only the explicit list can deny.
"""
from __future__ import annotations

import ipaddress
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from capabilities import research

ENGINE_ROOT = Path(__file__).resolve().parents[1]

# (address, blocked by the explicit list) at both edges of the two ruled ranges
BOUNDARIES = [
    ("fec0::", True), ("fec0::1", True), ("feff:ffff:ffff:ffff:ffff:ffff:ffff:ffff", True),
    ("febf:ffff:ffff:ffff:ffff:ffff:ffff:ffff", True),   # below: fe80::/10 link-local
    ("3fff::", True), ("3fff::1", True), ("3fff:fff:ffff:ffff:ffff:ffff:ffff:ffff", True),
    ("3fff:1000::", False), ("3ffe:ffff:ffff:ffff:ffff:ffff:ffff:ffff", False),
    ("::ffff:10.0.0.1", True), ("::ffff:8.8.8.8", False),   # IPv4-mapped normalisation
    ("192.0.0.8", True), ("192.0.0.9", False), ("192.0.0.10", False), ("192.0.0.11", True),
    ("10.0.0.1", True), ("8.8.8.8", False),
]


@pytest.fixture
def blind_ipaddress(monkeypatch):
    for cls in (ipaddress.IPv4Address, ipaddress.IPv6Address):
        for name in ("is_private", "is_loopback", "is_link_local", "is_reserved",
                     "is_multicast", "is_unspecified"):
            monkeypatch.setattr(cls, name, property(lambda ip: False))
        monkeypatch.setattr(cls, "is_global", property(lambda ip: True))


@pytest.mark.parametrize("address,blocked", BOUNDARIES)
def test_sec1607_explicit_list_boundaries_without_ipaddress_classification(
        blind_ipaddress, address, blocked):
    assert research._is_blocked_ip(ipaddress.ip_address(address)) is blocked


@pytest.mark.parametrize("address", ["fec0::1", "fec0::", "feff::1", "3fff::1", "3fff::",
                                     "3fff:fff::1"])
def test_sec1607_ruled_ranges_are_blocked_on_this_interpreter(address):
    assert research._is_blocked_ip(ipaddress.ip_address(address)) is True


def test_sec1607_no_listed_network_is_wider_than_its_class():
    # 192.88.99.0/24 stays a documented limitation (F-040); 192.0.0.9/.10 stay reachable
    for a in ("192.88.99.1", "192.0.0.9", "192.0.0.10"):
        ip = ipaddress.ip_address(a)
        assert not any(ip in n for n in research._DENY_NETWORKS[4])


_UBUNTU_PY = "/usr/bin/python3"


@pytest.mark.skipif(os.name != "posix" or shutil.which(_UBUNTU_PY) is None,
                    reason="Ubuntu target-Python leg: POSIX host with /usr/bin/python3 only "
                           "(FIXED-UNVERIFIED-ON-LINUX until run there)")
def test_sec1607_ubuntu_target_python_blocks_both_ranges_and_edges():
    code = ("import ipaddress, json, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from capabilities import research\n"
            "cases = json.loads(sys.argv[2])\n"
            "bad = [a for a, want in cases if research._is_blocked_ip("
            "ipaddress.ip_address(a)) is not want]\n"
            "print(sys.version.split()[0], bad)\n"
            "sys.exit(1 if bad else 0)\n")
    import json
    cases = [(a, b) for a, b in BOUNDARIES if b] + [("8.8.8.8", False),
                                                     ("2606:4700:4700::1111", False)]
    p = subprocess.run([_UBUNTU_PY, "-I", "-c", code, str(ENGINE_ROOT), json.dumps(cases)],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
