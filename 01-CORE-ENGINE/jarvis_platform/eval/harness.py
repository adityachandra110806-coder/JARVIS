"""Planner evaluation harness (`python -m jarvis_platform.eval`): an OPERATOR tool.

NOT BUDGET-METERED (JV-SEC-412): the providers named with --providers are called DIRECTLY, outside
the daemon. No BudgetGuard check runs before a call, no usage is recorded in the budget store and
no per-task or daily spend ceiling applies. Every call to a paid provider made here is unmetered
operator usage, billed to the operator's own provider account. The daemon never runs this module.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional

from jarvis_platform.planner.factory import PlanRefused, PROVIDERS, plan_and_validate
from jarvis_platform.planner.providers import ProviderUnavailable

SCORED, PARTIAL, UNAVAILABLE = "SCORED", "PARTIAL", "UNAVAILABLE"
EXIT_NOT_SCORED = 3   # a requested provider could not be (fully) scored

SUITE_PATH = os.path.join(os.path.dirname(__file__), "suites.json")
# JV-SEC-412: shown in the module docstring (above) and in the CLI help.
UNMETERED_NOTICE = ("NOT BUDGET-METERED: this operator tool calls the named providers directly. "
                    "No budget check, usage record or spend ceiling applies; calls to a paid "
                    "provider are unmetered operator usage on the operator's own account.")


def load_suite(path: str = SUITE_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run_eval(providers: Dict[str, Any], suite: Optional[dict] = None) -> dict:
    suite = suite or load_suite()
    tools = suite["tools"]
    results: Dict[str, Any] = {}
    for pname, prov in providers.items():
        rows: List[dict] = []
        for task in suite["tasks"]:
            t0 = time.perf_counter()
            row = {"task": task["id"], "valid": False, "tool_correct": False,
                   "steps": 0, "latency_s": 0.0, "error": None, "unavailable": False}
            try:
                plan = plan_and_validate(prov, task["goal"], {"tools": tools})
                actions = [s["action"] for s in plan["steps"]]
                row.update(valid=True, steps=len(actions),
                           tool_correct=all(e in actions for e in task["expected_tools"]))
            except PlanRefused as exc:
                row["error"] = f"refused: {exc}"
            except ProviderUnavailable as exc:   # no answer at all: NOT a score of zero
                row["unavailable"] = True
                row["error"] = f"unavailable: {exc}"[:200]
            except Exception as exc:
                row["error"] = f"{type(exc).__name__}: {exc}"[:200]
            row["latency_s"] = round(time.perf_counter() - t0, 4)
            rows.append(row)
        scored = [r for r in rows if not r["unavailable"]]
        n = len(scored)
        status = SCORED if n == len(rows) and rows else (PARTIAL if n else UNAVAILABLE)
        # Scores cover only the tasks the provider actually answered; None when it answered none.
        results[pname] = {"rows": rows, "status": status, "tasks_scored": n, "tasks_total": len(rows),
                          "validity": sum(r["valid"] for r in scored) / n if n else None,
                          "tool_correctness": sum(r["tool_correct"] for r in scored) / n if n else None,
                          "mean_steps": sum(r["steps"] for r in scored) / n if n else None,
                          "mean_latency_s": sum(r["latency_s"] for r in scored) / n if n else None}
    return {"providers": results}


def not_scored(report: dict) -> List[str]:
    """Providers that were requested but not fully scored (UNAVAILABLE or PARTIAL)."""
    return [p for p, r in report["providers"].items() if r.get("status") != SCORED]


def _num(v: Any, fmt: str) -> str:
    return "n/a" if v is None else format(v, fmt)


def to_markdown(report: dict) -> str:
    out = ["# Planner evaluation", "",
           "| provider | status | tasks scored | validity | tool correctness | mean steps | mean latency s |",
           "|---|---|---|---|---|---|---|"]
    for p, r in report["providers"].items():
        out.append(f"| {p} | {r['status']} | {r['tasks_scored']}/{r['tasks_total']} | "
                   f"{_num(r['validity'], '.2f')} | {_num(r['tool_correctness'], '.2f')} | "
                   f"{_num(r['mean_steps'], '.1f')} | {_num(r['mean_latency_s'], '.3f')} |")
    missing = not_scored(report)
    if missing:
        out += ["", "NOT SCORED (provider unavailable; this is not a score of zero): " + ", ".join(missing)]
        for p in missing:
            errs = sorted({r["error"] for r in report["providers"][p]["rows"] if r["unavailable"]})
            out.append(f"- {p}: {'; '.join(errs)}")
    return "\n".join(out) + "\n"


def write_report(report: dict, out_dir: str) -> tuple:
    os.makedirs(out_dir, exist_ok=True)
    j, m = os.path.join(out_dir, "eval-report.json"), os.path.join(out_dir, "eval-report.md")
    with open(j, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    with open(m, "w", encoding="utf-8") as f:
        f.write(to_markdown(report))
    return j, m


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="jarvis_platform.eval", description=UNMETERED_NOTICE)
    ap.add_argument("--providers", default="fake",
                    help="comma-separated provider names (default: fake). A paid provider named "
                         "here is called directly and is not budget-metered.")
    ap.add_argument("--out", default="eval-out")
    ap.add_argument("--suite", default=SUITE_PATH)
    a = ap.parse_args(argv)
    provs = {}
    for name in [x.strip() for x in a.providers.split(",") if x.strip()]:
        if name not in PROVIDERS:
            print(f"unknown provider {name!r}")
            return 2
        provs[name] = PROVIDERS[name]()
    report = run_eval(provs, load_suite(a.suite))
    j, m = write_report(report, a.out)
    print(f"wrote {j} and {m}")
    missing = not_scored(report)
    if missing:
        for p in missing:
            print(f"NOT SCORED: {p} is {report['providers'][p]['status']}")
        return EXIT_NOT_SCORED
    return 0