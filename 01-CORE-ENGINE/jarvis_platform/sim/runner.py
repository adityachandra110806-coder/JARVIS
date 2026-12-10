"""Scenario runner and report writer. Every row is tagged SIMULATED."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import traceback
from typing import Dict, List, Optional

from . import TAG
from .harness import b6_binding_mode
from .scenarios import REGISTRY, Ctx

NOT_SIMULABLE = [
    "Real Claude / Gemini / Ollama planning and vision quality (planner, vision and answers are scripted).",
    "A real WhatsApp account or WhatsApp Web (a local HTML page with the same compose selector is used).",
    "A real Home Assistant install and physical devices (REST simulator only).",
    "Microphone, speakers, real speech recognition / synthesis (text-stub WAVs only).",
    "A physical webcam (generated frames) and a real phone (an HTTP peer stands in).",
    "FIDO2 touch approval and the F-102 broker socket (a scripted operator callback approves/declines).",
    "OS-enforced safety (root-owned HALT file, systemd, SO_PEERCRED): the daemon runs the REAL kernel "
    "preflight strictly, through a sim-only injected preflight that waives ONLY the host-OS blockers (kill switch "
    "advisory, scope guard advisory, executable identity) and keeps every other blocker; Linux evidence comes "
    "from the separate VM pass.",
    "Docker / Postgres / pgvector / Redis (SQLite + in-process bus used).",
    "Tauri desktop compile, signed installer, TLS to the API.",
    "Real SMTP delivery, systemd/docker restarts, cloud provisioning (recording fakes).",
    "pptx / xlsx output (python-pptx and openpyxl are not installed).",
    "Javed's merges and Aditya's decisions.",
]


def run_all(only: Optional[List[str]] = None, work_dir: Optional[str] = None) -> List[dict]:
    base = work_dir or tempfile.mkdtemp(prefix="jarvis-sim-")
    os.makedirs(base, exist_ok=True)
    results: List[dict] = []
    for sc in REGISTRY:
        if only and sc["id"] not in only:
            continue
        ctx = Ctx(base)
        t0 = time.time()
        err = ""
        try:
            sc["fn"](ctx)
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            ctx.evidence.append("EXCEPTION: " + traceback.format_exc(limit=4).replace("\n", " | ")[-600:])
        ok = not ctx.failed and not err
        results.append({
            "id": sc["id"], "name": sc["name"], "category": sc["category"], "tag": TAG,
            "mode": ctx.extra_mode and f"{sc['mode']}; {ctx.extra_mode}" or sc["mode"],
            "status": "PASS" if ok else "FAIL",
            "reason": "" if ok else (err or "; ".join(ctx.failed))[:400],
            "evidence": ctx.evidence, "seconds": round(time.time() - t0, 2)})
    if work_dir is None:
        shutil.rmtree(base, ignore_errors=True)
    return results


def summarize(results: List[dict]) -> Dict[str, int]:
    out = {"total": len(results), "pass": 0, "fail": 0, "safety_total": 0, "safety_pass": 0}
    for r in results:
        out["pass" if r["status"] == "PASS" else "fail"] += 1
        if r["category"] == "safety":
            out["safety_total"] += 1
            out["safety_pass"] += r["status"] == "PASS"
    return out


def render_markdown(results: List[dict]) -> str:
    s = summarize(results)
    L = ["# P7 simulation run-all report", "",
         f"**Every row below is {TAG}.** A PASS shows the platform parts work together (real daemon, "
         "MissionEngine, ToolDispatcher, MissionRunner kernel gates, HTTP API) against local stand-ins. "
         "It does not show that real WhatsApp, Claude, Home Assistant, a microphone or a phone work.", "",
         f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())} UTC. "
         f"Scenarios: {s['total']} ({s['pass']} PASS, {s['fail']} FAIL). "
         f"Safety scenarios: {s['safety_pass']}/{s['safety_total']} PASS.", "",
         f"Kill-switch binding: {b6_binding_mode()}. The production daemon on this host still halts at "
         "start when the B6 binding cannot be verified; the emulation exists only inside the sim.", "",
         "| ID | Scenario | Category | Tag | Result | Driven via | s |", "|---|---|---|---|---|---|---|"]
    for r in results:
        L.append(f"| {r['id']} | {r['name']} | {r['category']} | {r['tag']} | **{r['status']}** | "
                 f"{r['mode']} | {r['seconds']} |")
    L += ["", "## Details", ""]
    for r in results:
        L.append(f"### {r['id']} {r['name']} - {r['status']} ({r['tag']})")
        if r["reason"]:
            L.append(f"Reason: {r['reason']}")
        L += [f"- {e}" for e in r["evidence"]]
        L.append("")
    L += ["## Not simulable (stays open)", ""] + [f"- {x}" for x in NOT_SIMULABLE] + [""]
    return "\n".join(L)


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m jarvis_platform.sim")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ra = sub.add_parser("run-all", help="boot the real stack on temp dirs and run every scenario")
    ra.add_argument("--report", help="write a Markdown report here")
    ra.add_argument("--json", help="write a JSON report here")
    ra.add_argument("--only", help="comma-separated scenario ids")
    ra.add_argument("--workdir", help="keep world dirs here (default: temp, deleted)")
    a = ap.parse_args(argv)
    res = run_all(a.only.split(",") if a.only else None, a.workdir)
    md = render_markdown(res)
    if a.report:
        with open(a.report, "w", encoding="utf-8", newline="\n") as f:
            f.write(md)
    if a.json:
        with open(a.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"tag": TAG, "b6_binding": b6_binding_mode(), "summary": summarize(res),
                       "results": res}, f, indent=2)
    s = summarize(res)
    print(f"[{TAG}] kill-switch binding: {b6_binding_mode()}")
    for r in res:
        print(f"{r['id']} {r['status']:4} {r['name']}" + (f"  <- {r['reason']}" if r["reason"] else ""))
    print(f"[{TAG}] {s['pass']}/{s['total']} PASS; safety {s['safety_pass']}/{s['safety_total']}")
    return 0 if s["fail"] == 0 else 1
