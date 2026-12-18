"""Security assistant — Capability #15 MMI: bounded, authorized DEFENSIVE
analysis only, over this repository. No offensive action of any kind.

Two real tools:
  1. `run_interpreter_trace()` — a thin wrapper around the existing, real
     `tools/interpreter_trace.py` (H0-era, reused not reimplemented) so it
     can be invoked programmatically and its findings captured as data.
  2. `scan_for_hardcoded_secrets()` — new this campaign: a small,
     regex-based scanner for common hardcoded-credential patterns (API key
     assignments, AWS keys, private key blocks, generic high-entropy
     "...token/secret/password = '...'" assignments). Defensive only:
     it finds and reports, it does not exfiltrate, transmit, or act on
     anything it finds.

Direct secret scans and interpreter trace runs execute outside the H0 gate
sequence. The H0 kill switch does not govern these operations, and H0
writes no audit rows for them. This tool is for defensive repository
development only. Keep it out of daemon workflows.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import List

_SECRET_PATTERNS = [
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    (
        "generic_assigned_secret",
        re.compile(
            r"(?i)\b(api[_-]?key|secret|password|passwd|token)\b\s*[:=]\s*"
            r"['\"][A-Za-z0-9_\-/+=]{12,}['\"]"
        ),
    ),
]

_SKIP_DIR_PREFIXES = (".git", ".venv", "__pycache__", ".pytest_cache")
_SKIP_DIR_NAMES = {"node_modules"}


@dataclass
class SecretFinding:
    path: str
    line: int
    kind: str
    excerpt: str


def scan_for_hardcoded_secrets(root: str) -> List[SecretFinding]:
    findings: List[SecretFinding] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if not d.startswith(_SKIP_DIR_PREFIXES) and d not in _SKIP_DIR_NAMES
            and not d.startswith(".pytest_tmp")
        ]
        for name in filenames:
            if not name.endswith((".py", ".env", ".yaml", ".yml", ".json", ".md", ".txt")):
                continue
            full = os.path.join(dirpath, name)
            try:
                with open(full, "r", encoding="utf-8", errors="ignore") as f:
                    for lineno, line in enumerate(f, start=1):
                        for kind, pattern in _SECRET_PATTERNS:
                            if pattern.search(line):
                                findings.append(
                                    SecretFinding(
                                        path=os.path.relpath(full, root),
                                        line=lineno,
                                        kind=kind,
                                        excerpt=line.strip()[:120],
                                    )
                                )
            except OSError:
                continue
    return findings


def run_interpreter_trace(root: str) -> str:
    """Run the interpreter tracer and return its stdout report only.

    This wrapper is for reporting. A caller that needs to gate on the scan
    should invoke the CLI directly and inspect its exit status and stderr.
    """
    proc = subprocess.run(
        [sys.executable, "-m", "tools.interpreter_trace", root],
        capture_output=True, text=True, timeout=60, cwd=root, shell=False,
    )
    return proc.stdout
