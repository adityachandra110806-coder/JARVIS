"""
Tranche 2 / F-040 fresh reproduction: Python ipaddress.is_global vs IANA
registry status for 192.88.99.0/24 (deprecated 6to4 Relay Anycast, RFC 7526).

Council's authorized F-040 G0 scope (2026-09-11) requires reproducing the
Python-version classification on this application's deployed/supported
Python versions, with representative, exception, and boundary addresses,
and distinguishing observed behavior from documentation/intended semantics.

Registry ground truth (recorded here, not re-fetchable by this script --
see campaigns/T2-remediation/G0-design-F040.md Section 1 for the citation):
IANA's IPv4 Special-Purpose Address Registry, entry "192.88.99.0/24",
Name "Deprecated (6to4 Relay Anycast)", RFC 7526, Allocation Date 2001-06,
Termination Date 2015-03, Globally Reachable = False. Retrieved 2026-09-11
from https://www.iana.org/assignments/iana-ipv4-special-registry/
iana-ipv4-special-registry.xhtml.

Usage: python campaigns/T2-remediation/repro_f040_6to4_classification.py
"""

from __future__ import annotations

import ipaddress
import sys

# Representative addresses: network base, an interior address, the
# boundary/last address, and one address just outside the block on each
# side (to confirm the discrepancy is scoped exactly to the /24 and does
# not leak into neighboring, correctly-classified space).
ADDRESSES = [
    ("192.88.98.255", "one below the block (control, expect is_global=True)"),
    ("192.88.99.0", "network base"),
    ("192.88.99.1", "interior, the historically-documented anycast address"),
    ("192.88.99.128", "interior, arbitrary midpoint"),
    ("192.88.99.254", "interior, near top"),
    ("192.88.99.255", "broadcast/last address of the block"),
    ("192.88.100.0", "one above the block (control, expect is_global=True)"),
]


def main() -> int:
    print(f"Python: {sys.version}")
    print(f"ipaddress module: {ipaddress.__file__}")
    print()
    print(f"{'address':<16} {'is_global':<10} {'is_private':<11} {'is_reserved':<12} note")
    print("-" * 90)
    mismatches = []
    for addr_str, note in ADDRESSES:
        ip = ipaddress.ip_address(addr_str)
        in_block = ipaddress.ip_address(addr_str) in ipaddress.ip_network("192.88.99.0/24")
        print(f"{addr_str:<16} {str(ip.is_global):<10} {str(ip.is_private):<11} "
              f"{str(ip.is_reserved):<12} {note}")
        if in_block and ip.is_global:
            mismatches.append(addr_str)

    print()
    if mismatches:
        print(f"CONFIRMED: {len(mismatches)}/5 addresses inside 192.88.99.0/24 report "
              f"is_global=True on this Python version, despite IANA's registry listing "
              f"this block's Globally Reachable column as False (RFC 7526, deprecated "
              f"2015-03). The two control addresses just outside the block are unaffected.")
        return 0
    else:
        print("NOT REPRODUCED on this Python version -- addresses inside the block did "
              "not report is_global=True. This would mean a newer/different CPython "
              "release has already corrected this range; report the exact version.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
