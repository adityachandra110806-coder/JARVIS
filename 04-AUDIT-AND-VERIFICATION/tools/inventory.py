"""Generate FILE_INVENTORY.md + coverage numbers. Read-only against the repo."""
import json
import os

A = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = r"C:\Users\<user>\Downloads\jarvis-h0"
idx = json.load(open(os.path.join(A, "index.json"), encoding="utf-8"))
R = idx["records"]
g = json.load(open(os.path.join(A, "graph.json"), encoding="utf-8"))
G, NONPY = g["py"], g["non_py_refs"]
reach = json.load(open(os.path.join(A, "reach.json")))["reach"]
FIND = open(os.path.join(REPO, "FINDINGS.md"), encoding="utf-8").read()
HAND = open(os.path.join(REPO, "HANDOVER.md"), encoding="utf-8").read()

A0A5 = {"core/decision_ledger.py", "core/objective_selector.py", "core/a5_gate.py", "core/planner.py",
        "core/executor.py", "core/coordinator.py", "core/campaign_state.py", "core/campaign_registration.py",
        "core/reconciliation_sweep.py", "core/eligibility_streak.py", "core/persistent_recovery_authorizer.py",
        "core/continuous_cycle.py", "core/objection.py", "core/event_taxonomy_checker.py",
        "core/event_ingress.py", "core/event_instance.py", "core/evidence.py",
        "core/observation_sources.py", "core/resource_kind_constraint.py"}
H0_GATES = {"core/safety.py", "core/autonomy.py", "security/scope_guard.py", "core/audit_log.py",
            "core/recovery_authorization.py", "infrastructure/guards.py", "core/mission_runner.py",
            "core/route_entrypoint.py", "core/bootstrap.py", "security/path_containment.py",
            "security/protected_state_registry.py", "core/tool_registry.py", "core/identity.py",
            "core/plan_safety.py", "core/idempotency.py", "core/recovery_executor.py",
            "core/codex_cli_dispatcher.py", "infrastructure/persistent_guards.py"}
GOV_DOCS = {"CLAUDE.md", "FINDINGS.md", "HANDOVER.md", "GOVERNANCE_MAP.md", "A5_CONTRACT.md",
            "ORCHESTRATION_BOUNDARY.md", "HARDWARE_RUNBOOK.md", "REVIEW_INDEX.md", "REMEDIATION_STATE.md",
            "pytest.ini", "configs/objectives.json", "configs/operational_event_taxonomy.json"}


def classify(p, r):
    ext = r["ext"]
    if p.endswith(".py"):
        v = G[p]
        if p.startswith("campaigns/"):
            return "HISTORICAL", 3, "campaign repro/probe script (main-guarded, run by hand)"
        if v["kind"] == "test":
            return "TEST-ONLY", 2, "test / test worker"
        rc = reach.get(p)
        if p in H0_GATES or rc == "PROD":
            return "ACTIVE; GOVERNED", 1, f"production-reachable ({rc})"
        if p in A0A5:
            return "GOVERNED", 1, f"A0-A5 pipeline, built+reviewed, NOT activated ({rc})"
        if p.endswith("__init__.py"):
            return "SUPPORTING", 2, f"package marker ({rc})"
        if p.startswith("tools/"):
            return "TOOLING", 2, f"developer tool ({rc})"
        if p.startswith("capabilities/"):
            if rc == "TEST-ONLY":
                return "SUPPORTING; UNCERTAIN", 2, "product capability with no non-test caller (disclosed-gap module)"
            return "SUPPORTING", 2, f"product capability layer ({rc})"
        return "UNCERTAIN", 2, f"({rc})"
    if p in GOV_DOCS:
        return "ACTIVE; GOVERNED", 1 if p.endswith((".json", ".ini")) else 2, "governance / operational record"
    if p.startswith((".campaign/", "campaigns/")):
        return "HISTORICAL; GOVERNED", 3, "campaign governance record/evidence"
    if p.startswith("council-requests/"):
        return "HISTORICAL; GOVERNED", 3, "Council request package"
    if "/" not in p and ext == ".md":
        return "HISTORICAL", 3, "dated root-level report/handoff/spec"
    if p in (".gitignore", "audit.sh"):
        return "TOOLING", 2, "repo tooling"
    if p == "capabilities/requirements.txt":
        return "SUPPORTING", 2, "capabilities-only pip requirements"
    return "UNCERTAIN", 3, ""


def purpose(p, r):
    if r.get("docstring"):
        return r["docstring"]
    if r.get("headings"):
        return r["headings"][0].lstrip("# ")[:160]
    return ""


rows, cov = [], {"total": len(R), "inventoried": 0, "excluded": 0, "uncertain": 0}
status_counts = {}
for p in sorted(R):
    r = R[p]
    st, tier, why = classify(p, r)
    cov["inventoried"] += 1
    if "UNCERTAIN" in st:
        cov["uncertain"] += 1
    status_counts[st] = status_counts.get(st, 0) + 1
    fcount, hcount = FIND.count(p), HAND.count(p)
    if p.endswith(".py"):
        v = G[p]
        cons = (f"src:{len(v['imported_by_src'])} test:{len(v['imported_by_test'])} -m:{len(v['dashm_by'])} "
                f"docref:{len(v['path_ref_by'])} strmod:{len(v['strmod_by'])}")
        deps = ", ".join(x.replace(".py", "") for x in v["imports_local"][:8]) + (" ..." if len(v["imports_local"]) > 8 else "")
        syms = ", ".join((v["classes"] or [])[:4] + (v["defs"] or [])[:4])
        entry = "main-guard" if v["main_guard"] else ""
    else:
        cons = f"docref:{len(NONPY.get(p, []))}"
        deps, syms, entry = "", "", ""
    rows.append(f"| `{p}` | {st} | T{tier} | {purpose(p, r).replace('|', '/')} | {syms} | {deps} | {cons} | {entry} | F:{fcount} H:{hcount} | {why} |")

hdr = ("# FILE_INVENTORY\n\nBaseline HEAD `3433984`. One row per `git ls-files` entry (319). "
       "Consumers: src/test = static importers; -m = `python -m` references; docref = files naming the path; "
       "strmod = string module references. Governance = mention counts in FINDINGS.md (F) / HANDOVER.md (H). "
       "Status is evidence-based and advisory; GOVERNED items are INVESTIGATE-FIRST at most. "
       "Confidence: HIGH for import/reference counts (static, exhaustive over tracked files); "
       "MEDIUM for status labels (dynamic/external use cannot be fully excluded).\n\n"
       "| Path | Status | Tier | Purpose (docstring / first heading) | Primary symbols | Local deps | Consumers | Entry | Governance | Basis |\n"
       "|---|---|---|---|---|---|---|---|---|---|\n")
open(os.path.join(A, "FILE_INVENTORY.md"), "w", encoding="utf-8").write(hdr + "\n".join(rows) + "\n")
json.dump({"coverage": cov, "status_counts": status_counts}, open(os.path.join(A, "coverage.json"), "w"), indent=1)
print(cov)
for k, v in sorted(status_counts.items(), key=lambda x: -x[1]):
    print(f"  {v:4}  {k}")
