#!/usr/bin/env python3
"""Run `python -m core.bootstrap preflight` and `status`; summarize ENFORCED / ADVISORY.

Standard library only. Exit 0 = ENFORCED and preflight ok, 1 = ADVISORY or blockers, 2 = could not run.

core.bootstrap has no JSON output, so this parses the text its main() really prints
(01-CORE-ENGINE/core/bootstrap.py):

    preflight:  halted:   False
                autonomy: OBSERVE
                  [ok  ] kill_switch_os_enforced = True      (one line per check; [FAIL] when bad)
                BLOCKERS:                                     (only when there are blockers)
                  - kill switch is advisory: ...
                Preflight passed. ...                         (only when there are none; exit 0)
    status:     halted:   False  (<detail>)
                autonomy: OBSERVE
                audit:    {'intact': True, ...}

Fail closed: ENFORCED needs every positive marker below. Anything missing, unparseable or
contradictory is ADVISORY. The word "ENFORCED" in the output is never trusted by itself.

Host boundary (COUNCIL-fix1215-w13 item 5): on WSL2, or a Linux host whose kernel data could not
be read, bootstrap prints a marker line `host boundary: <kind> (enforced against: ...)`. The
displayed ENFORCED verdict is then qualified (ENFORCED against the Linux service accounts only).
Display only: the verdict classification, the blockers and the exit codes do not change.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from typing import Dict, List, Tuple

# Checks that must be present AND marked ok for an ENFORCED verdict.
REQUIRED_OK = ("kill_switch_os_enforced", "scope_guard_os_enforced", "audit_chain_intact",
               "workspace_writable", "data_writable", "executable_identity_bound")
PASS_LINE = "Preflight passed."
_CHECK = re.compile(r"^\s*\[(ok  |FAIL)\] (\w+) = (True|False)\s*$")
_HOST_MARKER = re.compile(r"^host boundary: (\S+) \(enforced against: [^)]*\)\s*$")
# Same kinds as security/path_containment.py (HOST_WSL2, HOST_UNVERIFIED); plain Linux prints none.
HOST_QUALIFIERS = {
    "wsl2-windows-user": (
        "HOST BOUNDARY (WSL2): ENFORCED against the Linux service accounts only; ADVISORY against "
        "the Windows user, because any process of that user can become root in this distro with "
        "'wsl -u root'"),
    "unverified-linux-host": (
        "HOST BOUNDARY UNVERIFIED: ENFORCED against the Linux service accounts only; ADVISORY "
        "against any user of an outer host"),
}
_HALTED = re.compile(r"^halted:\s+(True|False)\b")


def run_bootstrap(engine: str, sub: str, python: str = sys.executable) -> Tuple[int, str]:
    try:
        p = subprocess.run([python, "-m", "core.bootstrap", sub], cwd=engine,
                           capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 2, f"could not run: {exc}"
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def parse_checks(pre_out: str) -> Dict[str, Tuple[bool, str]]:
    """{check name: (marked ok, printed value)} from the preflight check lines."""
    out: Dict[str, Tuple[bool, str]] = {}
    for line in pre_out.splitlines():
        m = _CHECK.match(line)
        if m:
            out[m.group(2)] = (m.group(1) == "ok  ", m.group(3))
    return out


def parse_blockers(pre_out: str) -> List[str]:
    """The '  - ...' lines of the BLOCKERS: section."""
    out: List[str] = []
    inside = False
    for line in pre_out.splitlines():
        if line.strip() == "BLOCKERS:":
            inside = True
        elif inside and line.startswith("  - "):
            out.append(line[4:].strip())
        elif inside and line.strip() and not line.startswith(" "):
            inside = False
    return out


def _halted(text: str):
    """True/False from the first 'halted:' line, None when there is none."""
    for line in text.splitlines():
        m = _HALTED.match(line)
        if m:
            return m.group(1) == "True"
    return None


def summarize(pre_rc: int, pre_out: str, st_rc: int, st_out: str) -> Tuple[str, List[str]]:
    """Return (verdict, blockers). Fail-closed: anything unclear is ADVISORY."""
    if pre_rc == 2 and "could not run" in pre_out:
        return "UNKNOWN", [pre_out.strip()]
    if st_rc == 2 and "could not run" in st_out:
        return "UNKNOWN", [st_out.strip()]
    blockers: List[str] = list(parse_blockers(pre_out))
    if "BLOCKERS:" in pre_out and not blockers:
        blockers.append("preflight printed BLOCKERS: but none could be read")
    if pre_rc != 0:
        blockers.append(f"preflight exit code {pre_rc}")
    checks = parse_checks(pre_out)
    for name, (ok, value) in checks.items():
        if not ok:
            blockers.append(f"check failed: {name} = {value}")
    for name in REQUIRED_OK:
        if name not in checks:
            blockers.append(f"check missing from preflight output: {name}")
        elif checks[name] != (True, "True"):
            b = f"check failed: {name} = {checks[name][1]}"
            if b not in blockers:
                blockers.append(b)
    # JV-MNT-959: a preflight that prints no running_as_root line proves nothing about root, so
    # it blocks (the old default read a missing line as "not root": fail open).
    root = checks.get("running_as_root")
    if root is None:
        blockers.append("running_as_root not reported")
    elif root != (True, "False"):
        blockers.append("running as root")
    if not any(line.startswith(PASS_LINE) for line in pre_out.splitlines()):
        blockers.append("preflight did not print 'Preflight passed.'")
    for label, text in (("preflight", pre_out), ("status", st_out)):
        h = _halted(text)
        if h is None:
            blockers.append(f"{label}: no 'halted:' line")
        elif h:
            blockers.append(f"{label}: halted")
    if st_rc != 0:
        blockers.append(f"status exit code {st_rc}")
    audit = [line for line in st_out.splitlines() if line.startswith("audit:")]
    if not audit or "'intact': True" not in audit[0]:
        blockers.append("status: audit chain not reported intact")
    if blockers:
        return "ADVISORY", blockers
    return "ENFORCED", []


def host_boundary(*texts: str):
    """The host kind from bootstrap's first 'host boundary:' marker line, None when none is printed."""
    for text in texts:
        for line in text.splitlines():
            m = _HOST_MARKER.match(line)
            if m:
                return m.group(1)
    return None


def display_verdict(verdict: str, pre_out: str, st_out: str) -> str:
    """The verdict as displayed. Only ENFORCED is ever qualified; an unknown marker kind is
    qualified too (never shown as a bare ENFORCED)."""
    if verdict != "ENFORCED":
        return verdict
    kind = host_boundary(pre_out, st_out)
    if kind is None:
        return verdict
    qualifier = HOST_QUALIFIERS.get(kind, (
        f"HOST BOUNDARY ({kind}): not a plain Linux host; ENFORCED against the Linux service "
        "accounts only"))
    return f"{verdict} | {qualifier}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True, help="path to 01-CORE-ENGINE")
    ns = ap.parse_args(argv)
    pre_rc, pre = run_bootstrap(ns.engine, "preflight")
    st_rc, st = run_bootstrap(ns.engine, "status")
    print("=== preflight ===\n" + pre.strip() + "\n=== status ===\n" + st.strip())
    verdict, blockers = summarize(pre_rc, pre, st_rc, st)
    print("\n=== SUMMARY ===\nVERDICT: " + display_verdict(verdict, pre, st))
    for b in dict.fromkeys(blockers):
        print("  blocker: " + b)
    return {"ENFORCED": 0, "ADVISORY": 1}.get(verdict, 2)


if __name__ == "__main__":
    sys.exit(main())
