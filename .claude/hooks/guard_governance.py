"""PreToolUse hook (matcher: Edit|Write). Asks for confirmation before edits to governance/frozen paths (ScopeGuard FORBIDDEN_RELATIVE
plus HANDOVER.md and campaigns/). Emits a permissionDecision 'ask' JSON on stdout; never blocks outright."""
import json, os, sys

PROTECTED = ("configs/permissions.yaml", "configs/risk_tiers.yaml", "configs/services.yaml", "configs/objectives.json", "core/autonomy.py", "core/safety.py",
             "core/identity.py", "core/audit_log.py", "core/bootstrap.py", "core/recovery_authorization.py", "core/tool_registry.py", "core/mission_runner.py",
             "security/", "agents/registry.py", "pytest.ini", "HANDOVER.md", "campaigns/")
# 2026-11-26 five-section layout: the same governed paths now live under 01-CORE-ENGINE/ (code) and
# 02-DOCUMENTATION/ (HANDOVER.md). The old root-relative entries above are kept for older checkouts.
PROTECTED = PROTECTED + tuple("01-CORE-ENGINE/" + p for p in PROTECTED if p != "HANDOVER.md") + (
    "02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md",)
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)
path = ((data.get("tool_input") or {}).get("file_path") or "").replace("\\", "/")
root = (os.environ.get("CLAUDE_PROJECT_DIR") or "").replace("\\", "/").rstrip("/")
rel = path[len(root) + 1:] if root and path.lower().startswith(root.lower() + "/") else None
if rel and any(rel.lower() == p.lower() or (p.endswith("/") and rel.lower().startswith(p.lower())) for p in PROTECTED):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                             "permissionDecisionReason": "governance/frozen path %s: needs a Council ruling or HP go" % rel}}))
sys.exit(0)
