#!/usr/bin/env python3
"""Run `python -m core.bootstrap preflight` and `status`; summarize ENFORCED / ADVISORY.

Standard library only. Exit 0 = ENFORCED and preflight ok, 1 = ADVISORY or blockers, 2 = could not run.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from typing import List, Tuple


def run_bootstrap(engine: str, sub: str, python: str = sys.executable) -> Tuple[int, str]:
    try:
        p = subprocess.run([python, "-m", "core.bootstrap", sub], cwd=engine,
                           capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 2, f"could not run: {exc}"
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def summarize(pre_rc: int, pre_out: str, st_rc: int, st_out: str) -> Tuple[str, List[str]]:
    """Return (verdict, blockers). Fail-closed: anything unclear is ADVISORY."""
    text = pre_out + "\n" + st_out
    blockers: List[str] = []
    if pre_rc == 2 and "could not run" in pre_out:
        return "UNKNOWN", [pre_out.strip()]
    if pre_rc != 0:
        blockers.append(f"preflight exit code {pre_rc}")
    for line in text.splitlines():
        if re.search(r"\b(ADVISORY|HALT|HALTED|DENIED|FAIL(ED)?|BLOCK(ED|ER)?|MISSING)\b", line):
            blockers.append(line.strip())
    has_enforced = re.search(r"\bENFORCED\b", text) is not None
    if st_rc != 0:
        blockers.append(f"status exit code {st_rc}")
    if has_enforced and not blockers:
        return "ENFORCED", []
    return "ADVISORY", blockers or ["no ENFORCED marker in bootstrap output"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True, help="path to 01-CORE-ENGINE")
    ns = ap.parse_args(argv)
    pre_rc, pre = run_bootstrap(ns.engine, "preflight")
    st_rc, st = run_bootstrap(ns.engine, "status")
    print("=== preflight ===\n" + pre.strip() + "\n=== status ===\n" + st.strip())
    verdict, blockers = summarize(pre_rc, pre, st_rc, st)
    print("\n=== SUMMARY ===\nVERDICT: " + verdict)
    for b in dict.fromkeys(blockers):
        print("  blocker: " + b)
    return {"ENFORCED": 0, "ADVISORY": 1}.get(verdict, 2)


if __name__ == "__main__":
    sys.exit(main())