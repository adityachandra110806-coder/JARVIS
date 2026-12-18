"""Test-run detection and pytest summary parsing for step evidence (WP-07). Stdlib only."""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_COUNT = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|deselected|warnings?|rerun)\b")
# "3 passed, 1 failed in 0.12s", "==== 1 failed, 2 passed, 1 warning in 1.20s (0:00:01) ====",
# "no tests ran in 0.01s"
_SUMMARY = re.compile(
    r"^\s*(?:=+\s*)?((?:\d+ [a-z]+(?:, )?)+|no tests ran) in [\d.]+\s?s(?:econds)?(?: \([^)]*\))?(?:\s*=+)?\s*$")
_FAIL_LINE = re.compile(r"^(FAILED|ERROR) (\S+)")
MAX_IDS = 50
_KEYS = {"passed": "passed", "failed": "failed", "error": "errors", "errors": "errors",
         "skipped": "skipped", "xfailed": "xfailed", "xpassed": "xpassed",
         "deselected": "deselected", "warning": "warnings", "warnings": "warnings", "rerun": "rerun"}
_OTHER_TEST_PREFIXES = (("npm", "test"), ("npm", "run", "test"), ("go", "test"), ("cargo", "test"))


def _base(arg: str) -> str:
    b = os.path.basename(arg.replace("\\", "/")).lower()
    return b[:-4] if b.endswith(".exe") else b


def test_framework(action: Any, argv: Any) -> Optional[str]:
    """'pytest', 'other' (a known test command whose output is not parsed) or None (not a test run)."""
    args = [a for a in argv if isinstance(a, str)] if isinstance(argv, (list, tuple)) else []
    if args:
        bases = [_base(a) for a in args]
        if bases[0] in ("pytest", "py.test"):
            return "pytest"
        for i in range(len(bases) - 1):
            if bases[i] == "-m" and bases[i + 1] in ("pytest", "py.test"):
                return "pytest"
        for pre in _OTHER_TEST_PREFIXES:
            if tuple(bases[:len(pre)]) == pre:
                return "other"
    if isinstance(action, str) and re.search(r"(?i)(^|[_.\-])tests?($|[_.\-])", action):
        return "pytest_or_other"
    return None


test_framework.__test__ = False  # not a pytest test, despite the name


def parse_pytest(text: Any) -> Optional[Dict[str, Any]]:
    """Counts and failing test ids from pytest output; None when no pytest summary line is found."""
    if not isinstance(text, str) or not text:
        return None
    lines = _ANSI.sub("", text).splitlines()
    summary = None
    for line in reversed(lines):
        if _SUMMARY.match(line):
            summary = line.strip().strip("=").strip()
            break
    if summary is None:
        return None
    out: Dict[str, Any] = {"framework": "pytest", "passed": 0, "failed": 0, "errors": 0, "skipped": 0,
                           "summary_line": summary[:300]}
    for num, word in _COUNT.findall(summary):
        out[_KEYS[word]] = int(num)
    ids: List[str] = []
    for line in lines:
        m = _FAIL_LINE.match(line)
        if m and "::" in m.group(2) and m.group(2) not in ids:
            ids.append(m.group(2)[:300])
    out["failed_ids_total"] = len(ids)
    out["failed_ids"] = ids[:MAX_IDS]
    return out


def test_evidence(action: Any, argv: Any, stdout: Any, stderr: Any = None) -> Optional[Dict[str, Any]]:
    """Evidence dict for a test-run step, or None when the step is not a test run."""
    fw = test_framework(action, argv)
    if fw is None:
        return None
    parsed = parse_pytest(stdout) or parse_pytest(stderr)
    if parsed is not None:
        parsed["parsed"] = True
        return parsed
    if fw == "pytest_or_other":
        return None            # only the action name hinted at a test and no summary was found
    return {"framework": fw, "parsed": False,
            "note": "test command ran but no pytest summary line was found in the captured output"}


test_evidence.__test__ = False
