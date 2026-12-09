from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional

from jarvis_platform.planner.factory import PlanRefused, PROVIDERS, plan_and_validate

SUITE_PATH = os.path.join(os.path.dirname(__file__), "suites.json")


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
                   "steps": 0, "latency_s": 0.0, "error": None}
            try:
                plan = plan_and_validate(prov, task["goal"], {"tools": tools})
                actions = [s["action"] for s in plan["steps"]]
                row.update(valid=True, steps=len(actions),
                           tool_correct=all(e in actions for e in task["expected_tools"]))
            except PlanRefused as exc:
                row["error"] = f"refused: {exc}"
            except Exception as exc:
                row["error"] = f"{type(exc).__name__}: {exc}"[:200]
            row["latency_s"] = round(time.perf_counter() - t0, 4)
            rows.append(row)
        n = len(rows) or 1
        results[pname] = {"rows": rows,
                          "validity": sum(r["valid"] for r in rows) / n,
                          "tool_correctness": sum(r["tool_correct"] for r in rows) / n,
                          "mean_steps": sum(r["steps"] for r in rows) / n,
                          "mean_latency_s": sum(r["latency_s"] for r in rows) / n}
    return {"providers": results}


def to_markdown(report: dict) -> str:
    out = ["# Planner evaluation", "", "| provider | validity | tool correctness | mean steps | mean latency s |",
           "|---|---|---|---|---|"]
    for p, r in report["providers"].items():
        out.append(f"| {p} | {r['validity']:.2f} | {r['tool_correctness']:.2f} | "
                   f"{r['mean_steps']:.1f} | {r['mean_latency_s']:.3f} |")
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
    ap = argparse.ArgumentParser(prog="jarvis_platform.eval")
    ap.add_argument("--providers", default="fake")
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
    return 0