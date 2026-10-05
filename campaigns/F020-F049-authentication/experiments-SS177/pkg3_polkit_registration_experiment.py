#!/usr/bin/env python3
"""
Council-authorized (HANDOVER.md SS177) experimental artifact for Package "Finding 3:
identity and trusted registration" of the JARVIS H0 controller-service G0 design.

Disposable research script. Talks to the REAL, locally-installed polkitd (a test-only
instance in this isolated WSL2 dev environment, not connected to any JARVIS deployment
or real production system) over the real system D-Bus, using only registration
operations for a synthetic Subject (this script's own PID). Does not install any policy,
grant any privilege, or modify host configuration -- UnregisterAuthenticationAgent is
called at the end to clean up.

Claims under test (Council ruling SS176, finding 3, citing polkit 124's
polkitbackend/polkitbackendinteractiveauthority.c):
  "Polkit 124's registration code checks caller and Subject identities, permits root to
   register across identities, and rejects an existing registration for the same Subject."

This experiment directly calls the real RegisterAuthenticationAgent method twice for the
SAME Subject and confirms the second call is rejected -- settling, empirically, whether
this document's finding-3 fix ("polkit's own duplicate-registration rejection structurally
blocks a competing same-Subject registration") is a real, load-bearing property or not.
"""
import os
import sys

import gi
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

BUS = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
AUTHORITY_NAME = "org.freedesktop.PolicyKit1"
AUTHORITY_PATH = "/org/freedesktop/PolicyKit1/Authority"
AUTHORITY_IFACE = "org.freedesktop.PolicyKit1.Authority"

MY_PID = os.getpid()
# Real start-time for this process, read the same way polkit itself does (from
# /proc/<pid>/stat field 22), so the Subject we register is realistic, not synthetic
# garbage that might be rejected purely on malformed-input grounds.
with open(f"/proc/{MY_PID}/stat") as f:
    fields = f.read().split()
    START_TIME = int(fields[21])

def subject_tuple():
    return ("unix-process", {
        "pid": GLib.Variant("u", MY_PID),
        "start-time": GLib.Variant("t", START_TIME),
    })


DUMMY_OBJECT_PATH = "/org/example/G0Experiment/FakeAgent"


def call_register(locale="en_US", object_path=DUMMY_OBJECT_PATH):
    args = GLib.Variant("((sa{sv})ss)", (subject_tuple(), locale, object_path))
    return BUS.call_sync(
        AUTHORITY_NAME, AUTHORITY_PATH, AUTHORITY_IFACE, "RegisterAuthenticationAgent",
        args, None, Gio.DBusCallFlags.NONE, -1, None,
    )


def call_unregister(object_path=DUMMY_OBJECT_PATH):
    try:
        args = GLib.Variant("((sa{sv})s)", (subject_tuple(), object_path))
        BUS.call_sync(
            AUTHORITY_NAME, AUTHORITY_PATH, AUTHORITY_IFACE, "UnregisterAuthenticationAgent",
            args, None, Gio.DBusCallFlags.NONE, -1, None,
        )
        return True
    except GLib.Error as e:
        print(f"  (cleanup) UnregisterAuthenticationAgent failed: {e}")
        return False


def main():
    print("=== Package (Finding 3): polkit agent registration experiment ===")
    print(f"Subject under test: unix-process pid={MY_PID}, start-time={START_TIME} (this script's own PID)")
    print(f"Talking to REAL polkitd over the system bus (test-only instance in this isolated WSL2 environment)")
    print()

    print("--- Attempt 1: register a (fake, unreachable) agent for this Subject ---")
    try:
        call_register()
        print("  Registration 1: SUCCEEDED")
        reg1_ok = True
    except GLib.Error as e:
        print(f"  Registration 1: FAILED -- {e}")
        reg1_ok = False

    print()
    print("--- Attempt 2: register a SECOND (different object path) agent for the SAME Subject ---")
    try:
        call_register(locale="en_US", object_path=DUMMY_OBJECT_PATH + "2")
        print("  Registration 2 (same Subject, different path): SUCCEEDED")
        reg2_ok = True
    except GLib.Error as e:
        print(f"  Registration 2 (same Subject, different path): REJECTED -- {e}")
        reg2_ok = False

    print()
    print("=== RESULT ===")
    if reg1_ok and not reg2_ok:
        print("CONFIRMED (real polkitd, not documentation alone): a SECOND registration attempt")
        print("for the SAME Subject is REJECTED while the first remains active. This is the exact,")
        print("load-bearing property the design document's finding-3 correction depends on --")
        print("now experimentally observed against a real, running polkitd, not merely asserted")
        print("from reading source code.")
    elif reg1_ok and reg2_ok:
        print("CONTRADICTS the design's assumption: a second same-Subject registration SUCCEEDED.")
        print("This would mean the finding-3 mechanism as designed does NOT structurally block a")
        print("competing registration -- a genuine, empirically-discovered defect requiring the")
        print("design to be revised, not carried forward as if settled.")
    else:
        print(f"INCONCLUSIVE: first registration itself did not succeed (reg1_ok={reg1_ok}) -- cannot")
        print("test the duplicate-rejection claim from this starting state. Reported as an empirical")
        print("blocker, not assumed either way.")

    print()
    print("--- Cleanup: unregistering both attempted agents ---")
    call_unregister(DUMMY_OBJECT_PATH)
    call_unregister(DUMMY_OBJECT_PATH + "2")


if __name__ == "__main__":
    main()
