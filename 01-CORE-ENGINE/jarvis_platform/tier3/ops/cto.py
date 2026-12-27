"""Personal CTO report: repo health, costs, open missions, risks and roadmap as Markdown."""
from __future__ import annotations

import json
import os
import time
from typing import Any, Callable, Dict, List, Optional

from jarvis_platform.tools.batch2._common import ok, safe, tool

_OPEN_STATES = ("created", "planned", "running", "revising")


class CtoReport:
    def __init__(self, repo_root: str = ".", costs: Optional[Dict[str, float]] = None,
                 roadmap: Optional[List[str]] = None, mission_store: Any = None,
                 test_summary: Optional[Callable[[], Dict[str, Any]]] = None,
                 scanner_output: Optional[str] = None, clock=time.time) -> None:
        self.repo_root, self.costs, self.roadmap = repo_root, dict(costs or {}), list(roadmap or [])
        self.store, self.test_summary, self.scanner_output, self.clock = \
            mission_store, test_summary, scanner_output, clock

    # ---- collectors (each degrades to an honest "unknown")
    def tests(self) -> Dict[str, Any]:
        if self.test_summary is None:
            return {"known": False}
        try:
            return {"known": True, **self.test_summary()}
        except Exception as exc:
            return {"known": False, "error": type(exc).__name__}

    def scanner(self) -> Dict[str, Any]:
        p = self.scanner_output
        if not p or not os.path.isfile(p):
            return {"known": False}
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            findings = data.get("findings", data) if isinstance(data, dict) else data
            return {"known": True, "count": len(findings),
                    "critical": sum(1 for x in findings if str(x.get("severity", "")).upper() == "CRITICAL")}
        except Exception as exc:
            return {"known": False, "error": type(exc).__name__}

    def open_missions(self) -> List[Dict[str, str]]:
        if self.store is None:
            return []
        out = []
        for mid in self.store.list():
            rec = self.store.get(mid)
            if rec and rec.state.value in _OPEN_STATES:
                out.append({"id": mid, "goal": rec.goal[:80], "state": rec.state.value})
        return out

    def risks(self, tests: Dict[str, Any], scan: Dict[str, Any], missions: List[Any]) -> List[str]:
        r: List[str] = []
        if not tests.get("known"):
            r.append("Test status unknown: no test summary provider configured.")
        elif tests.get("failed", 0):
            r.append(f"{tests['failed']} failing test(s).")
        if not scan.get("known"):
            r.append("No scanner output present: security posture unmeasured.")
        elif scan.get("critical", 0):
            r.append(f"{scan['critical']} CRITICAL scanner finding(s).")
        if len(missions) > 5:
            r.append(f"{len(missions)} open missions: backlog is growing.")
        if self.costs and sum(self.costs.values()) <= 0:
            r.append("Cost figures are all zero: probably unconfigured.")
        return r

    def build(self) -> str:
        tests, scan, missions = self.tests(), self.scanner(), self.open_missions()
        risks = self.risks(tests, scan, missions)
        L = ["# Personal CTO report", "", f"Generated: {time.strftime('%Y-%m-%d %H:%M', time.gmtime(self.clock()))} UTC", "",
             "## Repository health", ""]
        if tests.get("known"):
            L.append(f"- Tests: {tests.get('passed', 0)} passed, {tests.get('failed', 0)} failed, "
                     f"{tests.get('skipped', 0)} skipped")
        else:
            L.append("- Tests: unknown")
        L.append(f"- Scanner: {scan['count']} finding(s), {scan['critical']} critical"
                 if scan.get("known") else "- Scanner: no output available")
        L += ["", "## Costs (configured figures, not measured)", ""]
        if self.costs:
            L += [f"- {k}: {v:.2f}" for k, v in sorted(self.costs.items())]
            L.append(f"- **Total: {sum(self.costs.values()):.2f}**")
        else:
            L.append("- none configured")
        L += ["", "## Open missions", ""]
        L += [f"- {m['id']} [{m['state']}] {m['goal']}" for m in missions] or ["- none"]
        L += ["", "## Risks", ""] + ([f"- {x}" for x in risks] or ["- none identified"])
        L += ["", "## Roadmap", ""] + ([f"{i}. {x}" for i, x in enumerate(self.roadmap, 1)] or ["- none configured"])
        return "\n".join(L) + "\n"


_R: Optional[CtoReport] = None


def configure(report: Optional[CtoReport]) -> None:
    global _R
    _R = report


@safe
def _report(p: dict) -> dict:
    if _R is None:
        raise RuntimeError("cto report not configured")
    return ok(markdown=_R.build())


TOOLS = [tool("cto.report", 1, ["cto.read"], _report, "Personal CTO Markdown report (read-only).")]