"""DEPRECATED (owner decision 8, Aditya 2026-12-10): use jarvis_platform.tools.batch2.smarthome instead.

This old capabilities/ module is kept only for reference and its existing tests;
production code (jarvis_platform) must not import it. Importing it emits a
DeprecationWarning. Deletion is a separate, later owner decision.

Smart-home control — Capability #13 MMI.

No hub or device is available in this environment (confirmed by the scan
below, not assumed). Rather than fabricate a fake device integration, this
establishes the real integration boundary: a genuine SSDP (Simple Service
Discovery Protocol, UDP multicast 239.255.255.250:1900) discovery scan —
the real, standard local-network mechanism most smart-home hubs (Hue,
Chromecast, many UPnP devices) announce themselves over. If a real device
answers, its raw SSDP response is captured (read-only discovery, no control
action) so a future session has a real target to integrate against, never
a synthetic one. If nothing answers within the timeout, that is itself the
recorded real-environment finding: no discoverable smart-home hub/device on
this network, which is the actual missing dependency for this capability.

Direct SSDP scans run outside the H0 gate sequence. The H0 kill switch does
not govern these scans, and H0 writes no audit rows for them. This module is
for discovery-only demo/dev use in an isolated environment. Device control
requires a separate scope decision and S review.
"""

from __future__ import annotations

import warnings as _warnings

_warnings.warn(
    "capabilities.smart_home is DEPRECATED (owner decision 8, 2026-12-10); "
    "use jarvis_platform.tools.batch2.smarthome instead",
    DeprecationWarning, stacklevel=2)

import socket
from dataclasses import dataclass
from typing import List

_SSDP_ADDR = "239.255.255.250"
_SSDP_PORT = 1900
_SSDP_MSEARCH = (
    "M-SEARCH * HTTP/1.1\r\n"
    f"HOST: {_SSDP_ADDR}:{_SSDP_PORT}\r\n"
    'MAN: "ssdp:discover"\r\n'
    "MX: 2\r\n"
    "ST: ssdp:all\r\n"
    "\r\n"
).encode("utf-8")


@dataclass
class DiscoveredDevice:
    address: str
    raw_response: str


def scan_for_devices(timeout: float = 3.0) -> List[DiscoveredDevice]:
    """A real, bounded, read-only UDP multicast discovery scan. No control
    action is ever sent to anything this finds."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.settimeout(timeout)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    found: List[DiscoveredDevice] = []
    try:
        sock.sendto(_SSDP_MSEARCH, (_SSDP_ADDR, _SSDP_PORT))
        while True:
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                break
            found.append(
                DiscoveredDevice(
                    address=addr[0], raw_response=data.decode("utf-8", errors="replace")
                )
            )
    finally:
        sock.close()
    return found
