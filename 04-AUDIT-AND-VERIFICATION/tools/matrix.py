import json
import os

A = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
R = json.load(open(os.path.join(A, "index.json"), encoding="utf-8"))["records"]
NP = json.load(open(os.path.join(A, "graph.json"), encoding="utf-8"))["non_py_refs"]
HAND = open(r"C:\Users\<user>\Downloads\jarvis-h0\HANDOVER.md", encoding="utf-8").read()
stay = {"CLAUDE.md", "HANDOVER.md", "FINDINGS.md", "pytest.ini", ".gitignore"}
arch = {"ORCHESTRATION_BOUNDARY.md", "A5_CONTRACT.md", "GOVERNANCE_MAP.md"}
gov = {"REVIEW_INDEX.md", "REMEDIATION_STATE.md"}
rows = []
for p in sorted(x for x in R if "/" not in x):
    if p in stay:
        continue
    if p == "HARDWARE_RUNBOOK.md":
        dest, why, batch = "ops/HARDWARE_RUNBOOK.md", "operational runbook belongs with ops artifacts", 4
    elif p == "audit.sh":
        dest, why, batch = "ops/audit.sh", "operational tooling, not a root document", 4
    elif p in arch:
        dest, why, batch = f"docs/architecture/{p}", "current normative architecture contract", 3
    elif p in gov:
        dest, why, batch = f"governance/{p}", "governance status tracker", 3
    elif p.startswith("C") and "-1.0.md" in p:
        dest, why, batch = f"docs/specs/capabilities/{p}", "capability spec, possibly still normative", 2
    else:
        dest, why, batch = f"docs/history/{p}", "dated or historical record", 1
    refs = NP.get(p, [])
    hc = HAND.count(p)
    risk = "MEDIUM" if hc > 20 or len(refs) > 15 or p == "HARDWARE_RUNBOOK.md" else "LOW"
    govn = "GOVERNED record: path citations in HANDOVER/FINDINGS must stay resolvable" if hc else "none known"
    rows.append(f"| `{p}` | `{dest}` | {why} | - | {len(refs)} files name it (HANDOVER: {hc}) | none | none "
                f"| links in {len(refs)} files | {govn} | {risk} | Stage I batch {batch} | HIGH |")

cols = ("| Current path | Proposed future path | Reason | Dependencies | Consumers | Import changes | Tests affected "
        "| Documentation affected | Governance implications | Risk | Recommended order | Confidence |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|\n")
hdr = ("# Migration matrix (planning artifact only -- nothing performed)\n\n"
       "Baseline HEAD `3433984`. The columns follow the audit brief. \"Import changes\" is `none` for every Stage I row, "
       "because Stage I moves no Python module. A governance note applies to every row: `HANDOVER.md` is append-only and "
       "cites paths and lines, so moved documents need either a redirect stub or an index mapping old->new paths. "
       "Existing SS sections must NOT be edited.\n\n"
       "## Stage I -- root documents (one row per tracked root file that would move)\n\n" + cols)
stage1b = """
## Stage I -- directories and ops artifacts

""" + cols + """| `campaigns/` (14 tracked folders) | `governance/campaigns/` | one governance home | campaign repro scripts use relative repo paths | HANDOVER/FINDINGS cite `campaigns/...` paths heavily | none (repro scripts are not imported) | none | HANDOVER, FINDINGS, CLAUDE.md, REVIEW_INDEX | GOVERNED: the highest citation density in the repo; needs an old->new index | MEDIUM | Stage I batch 5 (last) | HIGH |
| `.campaign/` (27 files) | `governance/evidence/` | un-hide it; one governance home | none | HANDOVER cites `.campaign/evidence/...` | none | none | HANDOVER | GOVERNED evidence; preserve byte-identical | LOW | batch 5 | MEDIUM (may still be an active sink, LEGACY-007) |
| `council-requests/` (untracked) | `governance/council-requests/` | track it and co-locate it | none | HANDOVER SS201-SS210 cite `council-requests/CR-*.md` | none | none | HANDOVER | must first be TRACKED (GX-001), a Human Principal decision | LOW | after GX-001 | HIGH |
| `campaigns/H0-recovery-privilege/policy/50-jarvis-recovery.rules` + `policy.test.cjs` | `ops/polkit/` | a deployment artifact, not history | the test reads the rule by relative path | F-046 records, runbook | none | the `.cjs` test path | F-046 campaign docs, runbook | GOVERNED (F-046); keep a pointer in the campaign folder | MEDIUM | batch 4 | HIGH |
| systemd units (inline text in runbook stages 9/9b) | `ops/systemd/*.service`, `*.timer` | real files can be diffed and reviewed | runbook | operators | none | none | runbook | the runbook's confinement directives must be copied verbatim | LOW | batch 4 | HIGH |
| `pytest.ini` (no `testpaths`) | same path, add `testpaths = tests capabilities/tests` | a bare `pytest` currently collects scratch dirs | none | every test run | none | collection scope only | CLAUDE.md commands | `pytest.ini` is in FORBIDDEN_RELATIVE, so this is a governed edit | LOW | Stage I step 1 | HIGH |
| (new) `README.md` | `README.md` | onboarding entry point | none | humans | none | none | none | none | LOW | Stage I step 1 | HIGH |

## Stage II -- code (import-changing; Council-governed; OPTIONAL)

""" + cols.replace("Import changes", "Import changes likely required") + """| 6 MMI capability modules (DEAD-002) | `capabilities/experimental/` | separate unwired modules from wired ones | core, via MissionRunner | tests only | imports in 6 test files | 6-8 test files | C-specs, Product Tier-1 reports | Product Tier-1 campaign records | LOW | Stage II step 1 | HIGH |
| A0-A5 pipeline (19 `core/` modules) | `jarvis/pipeline/` (or `core/pipeline/`) | make "not activated" visible in the layout | decision_ledger, campaign_state, planner, ... | tests, own CLIs, and `capabilities/reflection.py` -> `core/evidence.py` (B-3) | every pipeline import (~60 edges) + test imports + worker scripts' imports | ~25 test files + 7 workers | every A* campaign G0/G1 doc cites `core/<name>.py` | GOVERNED per module (campaigns/A*); the A2 import-allowlist test pins `core` | HIGH | Stage II step 2 | HIGH |
| H0 gates (`core/safety.py`, `core/autonomy.py`, `core/audit_log.py`, `core/recovery_authorization.py`, `security/scope_guard.py`, `security/path_containment.py`, `infrastructure/guards.py`) | `jarvis/kernel/gates/` | one home for the five gates | each other + bootstrap | production (all entry points) | kernel-wide | most of `tests/` | CLAUDE.md, runbook, HANDOVER line citations | **FORBIDDEN_RELATIVE + protected_state_registry + root ownership must move in lockstep; OS Layer 1 must be redone** | VERY HIGH | Stage II last | HIGH |
| orchestration (`core/mission_runner.py`, `route_entrypoint.py`, `bootstrap.py`, `plan_safety.py`, `tool_registry.py`, `identity.py`) | `jarvis/kernel/orchestration/` | cohesion around the chokepoint | gates, persistence, effectors | the `/route` skill (`python -m core.route_entrypoint`), the operator CLI (`-m core.bootstrap`) | kernel-wide + skill + runbook commands | most of `tests/` | CLAUDE.md commands, route skill | protected files; the external `/route` skill contract changes | VERY HIGH | Stage II last | HIGH |
| persistence (`core/idempotency.py`, `campaign_state.py`, `persistent_recovery_authorizer.py`, `infrastructure/persistent_guards.py`, `reconciliation_sweep.py`) | `jarvis/kernel/persistence/` | storage cohesion (+ the DUP-002 helper) | sqlite | production | kernel-wide | many | runbook `ExecStart=-m core.reconciliation_sweep` | DB filenames are registered in protected_state_registry; the systemd unit changes | HIGH | Stage II, after the gates plan is approved | HIGH |
| `security/protected_state_registry.py` | `jarvis/kernel/policy/` | decouple it from mission_runner (B-2) | currently imports mission_runner and others for constants | bootstrap, lockstep test | registry + bootstrap + test | lockstep test | CLAUDE.md | protected; the registry must guard itself | HIGH | with the gates | MEDIUM |
| `tests/_*_worker.py` (9) | `tests/workers/` | separate executables from test modules | spawned by path | the `WORKER = ...` constants in 9 test files | path constants (not imports) | 9 | none | none | LOW | any time after testpaths | HIGH |
"""
open(os.path.join(A, "migration-matrix.md"), "w", encoding="utf-8").write(hdr + "\n".join(rows) + "\n" + stage1b)
print(len(rows), "root-file rows")
