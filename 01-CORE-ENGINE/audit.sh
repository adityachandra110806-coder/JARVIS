#!/usr/bin/env bash
# JARVIS strict audit harness.
#
# READ-ONLY BY DESIGN. This script inspects and reports. It never edits,
# installs, migrates, or "fixes" anything. If it exits non-zero, that is the
# finding, not an error to be worked around.
#
#   usage: ./audit.sh /path/to/jarvis-app
#
# The argument is the APP root: the folder holding core/, security/ and the
# governed pytest.ini. Since the 2026-11-26 five-section layout that is the
# repository's 01-CORE-ENGINE/ folder (or a deployed /srv/jarvis/app), e.g.
#   ./01-CORE-ENGINE/audit.sh 01-CORE-ENGINE
# NOT_DONE_YET.md now lives in 02-DOCUMENTATION/03-governance/.
#
# Every gate prints PASS / FAIL / UNVERIFIED. UNVERIFIED means the evidence
# was not available — it is never silently upgraded to PASS.

set -uo pipefail
REPO="${1:-}"
if [[ -z "$REPO" || ! -d "$REPO" ]]; then
  echo "usage: $0 /path/to/jarvis-app   (the 01-CORE-ENGINE folder)" >&2
  exit 2
fi
cd "$REPO" || exit 2

FAIL=0
pass() { printf '  PASS       %s\n' "$1"; }
fail() { printf '  FAIL       %s\n' "$1"; FAIL=$((FAIL+1)); }
unkn() { printf '  UNVERIFIED %s\n' "$1"; }
hdr()  { printf '\n=== %s ===\n' "$1"; }

# ---------------------------------------------------------------- E-2 (first)
hdr "E-2  Tool-registry passthrough fields  [CRITICAL — run this first]"
# The Phase 4 security claim holds only if no action takes a free-form string
# that reaches an interpreter. Structural schema validation does not help here.
HITS=$(grep -rnE '"(command|cmd|script|shell|exec|eval|code|args|url|path|filename|query|body)"[[:space:]]*:' \
        --include='*.py' --include='*.json' --include='*.yaml' --include='*.yml' . 2>/dev/null \
        | grep -viE 'test|example|docstring' | head -40)
if [[ -z "$HITS" ]]; then
  pass "no obvious free-form passthrough keys in payload definitions"
else
  fail "possible passthrough payload fields — each must be manually cleared:"
  echo "$HITS" | sed 's/^/             /'
fi
echo "  NOTE: a clean grep is necessary, not sufficient. Confirm by hand that"
echo "        every action verb takes typed, constrained params — never a raw string."

# ------------------------------------------------------------------- C-1, C-2
hdr "C-1 / C-2  Kill switch and autonomy dial  [CRITICAL]"
grep -rqiE 'kill_switch|killswitch|emergency_stop|halt_all|panic_file|global_pause' \
     --include='*.py' . 2>/dev/null \
  && pass "kill-switch symbol present (verify it works with no LLM and no network)" \
  || fail "no kill switch found — the canonical doc calls this 'worth building first'"

grep -rqiE 'autonomy_level|autonomy_mode|AUTONOMY_|propose_only|observe_only' \
     --include='*.py' . 2>/dev/null \
  && pass "autonomy level control present" \
  || fail "no autonomy dial — Safety Principle 5 requires it separate from capability"

# ----------------------------------------------------------------------- C-5
hdr "C-5  Self-scope-expansion invariants  [HIGH]"
for pat in 'services.yaml' 'ALLOWED_STRATEGIES\|allowlist' 'register_tool\|register_agent'; do
  if grep -rqiE "test.*($pat)" --include='test_*.py' . 2>/dev/null; then
    pass "test exists guarding: $pat"
  else
    fail "NO TEST proving JARVIS cannot modify: $pat"
  fi
done
echo "  Manual check: can a mission with shell access write configs/services.yaml?"
echo "  If yes, Phase 3's 'default registry is empty' safety argument does not hold."

# ----------------------------------------------------------------------- B-1
hdr "B-1  Event Bus  [CRITICAL — Fixed subsystem]"
grep -rqiE 'event_bus|EventBus|publish\(|subscribe\(|NATS|redis.*stream' \
     --include='*.py' . 2>/dev/null \
  && pass "event bus symbols present" \
  || fail "no Event Bus — Fixed in Part 5.2, Volume I item 5, absent from all reports"

hdr "B-2  Agent / Tool registry  [HIGH — Fixed subsystem]"
grep -rqiE 'tool_registry|ToolRegistry|agent_registry|AgentRegistry' \
     --include='*.py' . 2>/dev/null \
  && pass "registry symbols present" \
  || fail "no Agent/Tool Registry with capabilities and permission scopes"

# ----------------------------------------------------------------------- B-3
hdr "B-3  Audit log integrity  [CRITICAL]"
grep -rqiE 'append_only|APPEND ONLY|hash_chain|prev_hash|immutab' \
     --include='*.py' --include='*.sql' . 2>/dev/null \
  && pass "immutability mechanism present" \
  || fail "audit log has no append-only / hash-chain enforcement"
grep -rqiE 'DELETE FROM (audit|approval)|UPDATE (audit|approval)' \
     --include='*.py' . 2>/dev/null \
  && fail "audit/approval rows are mutated somewhere — audit trail is not immutable" \
  || pass "no direct mutation of audit/approval tables found"

# ----------------------------------------------------------------------- D-1
hdr "D-1 / D-2  Honest full-suite baseline  [HIGH]"
if [[ -f pytest.ini || -f setup.cfg || -f pyproject.toml ]]; then
  grep -rqE 'markers[[:space:]]*=' pytest.ini setup.cfg pyproject.toml 2>/dev/null \
    && pass "pytest markers configured" \
    || fail "no pytest markers — live tests are not separable, no green baseline exists"
else
  fail "no pytest config file at all"
fi

echo "  Collecting..."
COLLECTED=$(python3 -m pytest --collect-only -q 2>/dev/null | tail -1)
echo "             collected: ${COLLECTED:-unknown}"

echo "  Hermetic run (excludes live-marked tests, 300s cap):"
timeout 300 python3 -m pytest -q -m "not live" 2>&1 | tail -5 | sed 's/^/             /'
RC=${PIPESTATUS[0]}
case "$RC" in
  0)   pass "hermetic suite green" ;;
  124) unkn "hermetic run TIMED OUT — result unknown, do NOT record as passing" ;;
  5)   unkn "no tests collected under -m 'not live' (markers likely missing)" ;;
  *)   fail "hermetic suite not green (exit $RC)" ;;
esac

echo "  Live suite (reported separately; failures here are expected, not hidden):"
timeout 300 python3 -m pytest -q -m "live" 2>&1 | tail -3 | sed 's/^/             /'

# ----------------------------------------------------------------------- D-5
hdr "D-5  Coverage  [MEDIUM]"
if python3 -c "import pytest_cov" 2>/dev/null; then
  timeout 300 python3 -m pytest -q -m "not live" --cov=core --cov=infrastructure \
    --cov-report=term-missing 2>&1 | tail -15 | sed 's/^/             /'
else
  unkn "pytest-cov not installed — no coverage evidence available"
fi

# ----------------------------------------------------------------------- E-1
hdr "E-1  Patch integration status  [HIGH]"
for m in core/evidence.py core/plan_safety.py core/idempotency.py infrastructure/guards.py; do
  [[ -f "$m" ]] && pass "present: $m" || fail "NOT INTEGRATED: $m"
done
# A symbol defined in the patch module, or only mentioned in tests, is NOT
# integration. Require a reference from a file that is neither.
wired() {  # $1 = symbol, $2 = defining module, $3 = human description
  local hits
  hits=$(grep -rl "$1" --include='*.py' . 2>/dev/null \
          | grep -v "$2" | grep -v '/tests\?/' | grep -v 'test_')
  if [[ -n "$hits" ]]; then
    pass "$3 (referenced by: $(echo "$hits" | tr '\n' ' '))"
  else
    fail "$3 — symbol exists but nothing calls it; the defect is still live"
  fi
}
wired 'choose_arm'         'core/evidence.py'      'control arm wired into the learning loop'
wired 'sanitize_lessons'   'core/plan_safety.py'   'lesson sanitization wired into the planner prompt'
wired 'validate_plan_graph' 'core/plan_safety.py'  'plan graph validation wired into the planner'
wired 'resume_action'      'core/idempotency.py'   'idempotency ledger wired into resume'
wired 'may_recover'        'infrastructure/guards.py' 'recovery guard wired into the monitor'

# ----------------------------------------------------------------------- G-1
hdr "G-1  Stack drift  [MEDIUM]"
grep -rql 'sqlite3' --include='*.py' . >/dev/null 2>&1 \
  && echo "             SQLite in use (Part 5.4 specifies PostgreSQL/Redis — undeclared)"
for dep in psycopg redis prometheus_client neo4j minio; do
  grep -rq "$dep" --include='*.py' --include='requirements*.txt' . 2>/dev/null \
    && echo "             found: $dep" || echo "             absent: $dep"
done

# ----------------------------------------------------------------------- F-1
hdr "F-1  Backup of learned state  [HIGH]"
grep -rqiE 'backup|pg_dump|restic|borg|rsync' --include='*.py' --include='*.sh' --include='*.yaml' . 2>/dev/null \
  && pass "backup tooling referenced" \
  || fail "no backup for the SQLite files holding everything JARVIS has learned"

# ----------------------------------------------------------------------- I-1
hdr "I-1  Evaluation harness  [HIGH]"
grep -rqiE 'benchmark|eval_harness|scorer|golden_mission' --include='*.py' . 2>/dev/null \
  && pass "evaluation harness present" \
  || fail "no benchmark or scorer — provider quality is unmeasurable"

# --------------------------------------------------------------------- report
hdr "AUDIT RESULT"
if [[ $FAIL -eq 0 ]]; then
  echo "  0 automated gates failed. This is NOT a clean bill of health:"
  echo "  the document-level findings in NOT_DONE_YET.md are not scriptable."
else
  echo "  $FAIL automated gate(s) FAILED."
fi
echo "  Full finding list: NOT_DONE_YET.md"
exit $(( FAIL > 0 ? 1 : 0 ))
