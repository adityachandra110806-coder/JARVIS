#!/usr/bin/env bash
# JARVIS strict audit harness.
#
# WHAT THIS SCRIPT ACTUALLY DOES (JV-MNT-1009, Council fix1215-w6c item 91):
#   * It does not edit source files, install packages or migrate anything.
#   * It EXECUTES code in the app root: the interpreter tracer (tools.interpreter_trace, JSON
#     mode), `pytest --collect-only`, the hermetic pytest suite, the live-marked pytest suite
#     (which may reach the network and external services) and, when pytest-cov is installed,
#     a coverage run. Those runs write what pytest and the tests write: __pycache__, temporary
#     directories, .coverage, and anything the tests themselves create.
#     Run it on a disposable copy if the app root must stay untouched.
#   * It keeps the tracer's JSON and the pytest output in temporary files (removed on exit).
#
#   usage: ./audit.sh /path/to/jarvis-app
#
# The argument is the APP root: the folder holding core/, security/ and the
# governed pytest.ini. Since the 2026-11-26 five-section layout that is the
# repository's 01-CORE-ENGINE/ folder (or a deployed /srv/jarvis/app), e.g.
#   ./01-CORE-ENGINE/audit.sh 01-CORE-ENGINE
# NOT_DONE_YET.md now lives in 02-DOCUMENTATION/03-governance/.
#
# Two kinds of line:
#   PASS / FAIL / UNVERIFIED  an EXECUTABLE check (interpreter tracer, pytest, file presence),
#                             derived from the command's own exit status, never from a pipeline's
#                             last stage. UNVERIFIED means the evidence was not available (for
#                             example a timeout); it is never silently upgraded to PASS.
#   INVENTORY                 a keyword (grep) match. It records what text is present or absent;
#                             it is not evidence that a control works or is missing, and it never
#                             counts as PASS or FAIL.
# Exit status: 1 when any executable check FAILED, otherwise 0 (UNVERIFIED lines are counted and
# reported; 0 is still not a clean bill of health).

set -uo pipefail
REPO="${1:-}"
if [[ -z "$REPO" || ! -d "$REPO" ]]; then
  echo "usage: $0 /path/to/jarvis-app   (the 01-CORE-ENGINE folder)" >&2
  exit 2
fi
cd "$REPO" || exit 2

TMPD=$(mktemp -d) || { echo "cannot create a temporary directory" >&2; exit 2; }
trap 'rm -rf "$TMPD"' EXIT

FAIL=0
UNVERIFIED=0
pass() { printf '  PASS       %s\n' "$1"; }
fail() { printf '  FAIL       %s\n' "$1"; FAIL=$((FAIL+1)); }
unkn() { printf '  UNVERIFIED %s\n' "$1"; UNVERIFIED=$((UNVERIFIED+1)); }
inv()  { printf '  INVENTORY  %s\n' "$1"; }
info() { printf '             %s\n' "$1"; }
hdr()  { printf '\n=== %s ===\n' "$1"; }

# kw LABEL ERE [grep options...]: keyword inventory over the app root. grep's own exit status
# decides: 0 = match, 1 = no match, anything else = grep failed (reported, never read as "absent").
kw() {
  local label=$1 re=$2 rc
  shift 2
  grep -rqiE "$re" "$@" . 2>/dev/null
  rc=$?
  case $rc in
    0) inv "$label: keyword present (not evidence that it works)" ;;
    1) inv "$label: keyword absent (not proof that the control is missing)" ;;
    *) unkn "$label: keyword search failed (grep exit $rc)" ;;
  esac
}

# run_capped LOG SECONDS CMD...: runs CMD with a time cap, output to LOG; returns CMD's own exit
# status (124 = timed out). No pipeline, so the status is the command's, not a filter's.
run_capped() {
  local log=$1 secs=$2
  shift 2
  timeout "$secs" "$@" >"$log" 2>&1
}

show_tail() {  # show_tail LOG N
  tail -n "$2" "$1" | sed 's/^/             /'
}

# ---------------------------------------------------------------- E-2 (first)
hdr "E-2  Interpreter paths  [CRITICAL -- run this first]"
# Executable check: the AST taint tracer, JSON mode. Its exit status is the verdict
# (0 = complete scan, no CRITICAL; 1 = CRITICAL finding; 3 = incomplete scan; other = did not run),
# and the JSON must parse and agree with it.
python3 -m tools.interpreter_trace . --json >"$TMPD/trace.json" 2>"$TMPD/trace.err"
TRC=$?
COUNTS=$(python3 -c '
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert isinstance(d, list)
sev = [f.get("severity") for f in d]
print(sev.count("CRITICAL"), sev.count("HIGH"), len(sev))
' "$TMPD/trace.json" 2>/dev/null)
CRC=$?
if [[ $CRC -ne 0 || -z "$COUNTS" ]]; then
  fail "interpreter tracer produced no usable JSON (tracer exit $TRC)"
  show_tail "$TMPD/trace.err" 5
else
  read -r NCRIT NHIGH NALL <<<"$COUNTS"
  case "$TRC" in
    0) if [[ "$NCRIT" -eq 0 ]]; then
         pass "interpreter tracer: complete scan, 0 CRITICAL ($NHIGH HIGH, $NALL total; evidence, not proof)"
       else
         fail "interpreter tracer: exit 0 but $NCRIT CRITICAL finding(s) in its JSON"
       fi ;;
    1) fail "interpreter tracer: $NCRIT CRITICAL finding(s) ($NHIGH HIGH, $NALL total)" ;;
    3) unkn "interpreter tracer: INCOMPLETE scan ($NCRIT CRITICAL, $NHIGH HIGH)"
       show_tail "$TMPD/trace.err" 5 ;;
    *) fail "interpreter tracer did not run cleanly (exit $TRC)"
       show_tail "$TMPD/trace.err" 5 ;;
  esac
fi

# Inventory: payload keys that look free-form. Every hit must be cleared by hand.
RAW=$(grep -rnE '"(command|cmd|script|shell|exec|eval|code|args|url|path|filename|query|body)"[[:space:]]*:' \
        --include='*.py' --include='*.json' --include='*.yaml' --include='*.yml' . 2>/dev/null)
GRC=$?
if [[ $GRC -gt 1 ]]; then
  unkn "passthrough-key search failed (grep exit $GRC)"
else
  HITS=$(printf '%s\n' "$RAW" | grep -viE 'test|example|docstring')
  if [[ -z "$HITS" ]]; then
    inv "no free-form-looking payload keys found by keyword search"
  else
    inv "payload keys that look free-form (first 40; each must be cleared by hand):"
    printf '%s\n' "$HITS" | sed -n '1,40p' | sed 's/^/             /'
  fi
fi

# ------------------------------------------------------------------- C-1, C-2
hdr "C-1 / C-2  Kill switch and autonomy dial  [CRITICAL]"
kw "kill-switch symbol" 'kill_switch|killswitch|emergency_stop|halt_all|panic_file|global_pause' --include='*.py'
kw "autonomy level symbol" 'autonomy_level|autonomy_mode|AUTONOMY_|propose_only|observe_only' --include='*.py'

# ----------------------------------------------------------------------- C-5
hdr "C-5  Self-scope-expansion invariants  [HIGH]"
for pat in 'services\.yaml' 'ALLOWED_STRATEGIES|allowlist' 'register_tool|register_agent'; do
  kw "test mentioning ($pat)" "test.*($pat)" --include='test_*.py'
done
echo "  Manual check: can a mission with shell access write configs/services.yaml?"
echo "  If yes, Phase 3's 'default registry is empty' safety argument does not hold."

# ----------------------------------------------------------------------- B-1
hdr "B-1  Event Bus  [CRITICAL -- Fixed subsystem]"
kw "event bus symbol" 'event_bus|EventBus|publish\(|subscribe\(|NATS|redis.*stream' --include='*.py'

hdr "B-2  Agent / Tool registry  [HIGH -- Fixed subsystem]"
kw "registry symbol" 'tool_registry|ToolRegistry|agent_registry|AgentRegistry' --include='*.py'

# ----------------------------------------------------------------------- B-3
hdr "B-3  Audit log integrity  [CRITICAL]"
kw "append-only / hash-chain symbol" 'append_only|APPEND ONLY|hash_chain|prev_hash|immutab' \
   --include='*.py' --include='*.sql'
kw "direct audit/approval mutation text" 'DELETE FROM (audit|approval)|UPDATE (audit|approval)' --include='*.py'

# ----------------------------------------------------------------------- D-1
hdr "D-1 / D-2  Honest full-suite baseline  [HIGH]"
if [[ -f pytest.ini || -f setup.cfg || -f pyproject.toml ]]; then
  CFGS=()
  for c in pytest.ini setup.cfg pyproject.toml; do [[ -f "$c" ]] && CFGS+=("$c"); done
  grep -qE 'markers[[:space:]]*=' "${CFGS[@]}" 2>/dev/null
  case $? in
    0) inv "pytest markers line present" ;;
    1) inv "no pytest markers line (live tests may not be separable)" ;;
    *) unkn "pytest config search failed" ;;
  esac
else
  fail "no pytest config file at all"
fi

echo "  Collecting (300s cap):"
run_capped "$TMPD/collect.log" 300 python3 -m pytest --collect-only -q -p no:cacheprovider
RC=$?
show_tail "$TMPD/collect.log" 1
case "$RC" in
  0)   pass "test collection succeeded" ;;
  124) unkn "test collection TIMED OUT" ;;
  5)   unkn "no tests collected" ;;
  *)   fail "test collection failed (exit $RC)" ;;
esac

echo "  Hermetic run (excludes live-marked tests, 300s cap):"
run_capped "$TMPD/hermetic.log" 300 python3 -m pytest -q -p no:cacheprovider -m "not live"
RC=$?
show_tail "$TMPD/hermetic.log" 5
case "$RC" in
  0)   pass "hermetic suite green" ;;
  124) unkn "hermetic run TIMED OUT -- result unknown, do NOT record as passing" ;;
  5)   unkn "no tests collected under -m 'not live' (markers likely missing)" ;;
  *)   fail "hermetic suite not green (exit $RC)" ;;
esac

echo "  Live suite (reported separately; failures here are expected, not hidden; may use the network):"
run_capped "$TMPD/live.log" 300 python3 -m pytest -q -p no:cacheprovider -m "live"
RC=$?
show_tail "$TMPD/live.log" 3
case "$RC" in
  124) info "live suite TIMED OUT (not gating)" ;;
  *)   info "live suite exit $RC (not gating)" ;;
esac

# ----------------------------------------------------------------------- D-5
hdr "D-5  Coverage  [MEDIUM]"
if python3 -c "import pytest_cov" >/dev/null 2>&1; then
  run_capped "$TMPD/cov.log" 300 python3 -m pytest -q -p no:cacheprovider -m "not live" \
    --cov=core --cov=infrastructure --cov-report=term-missing
  RC=$?
  show_tail "$TMPD/cov.log" 15
  case "$RC" in
    0)   pass "coverage run completed" ;;
    124) unkn "coverage run TIMED OUT" ;;
    *)   fail "coverage run failed (exit $RC)" ;;
  esac
else
  unkn "pytest-cov not installed -- no coverage evidence available"
fi

# ----------------------------------------------------------------------- E-1
hdr "E-1  Patch integration status  [HIGH]"
for m in core/evidence.py core/plan_safety.py core/idempotency.py infrastructure/guards.py; do
  if [[ -f "$m" ]]; then pass "present: $m"; else fail "NOT INTEGRATED: $m"; fi
done
# Inventory: a symbol mentioned outside its defining module and outside tests. A mention is not
# integration; confirm the call path by hand.
wired() {  # $1 = symbol, $2 = defining module, $3 = human description
  local all rc hits
  all=$(grep -rlF "$1" --include='*.py' . 2>/dev/null)
  rc=$?
  if [[ $rc -gt 1 ]]; then
    unkn "$3: search failed (grep exit $rc)"
    return
  fi
  hits=$(printf '%s\n' "$all" | grep -vF "$2" | grep -vE '/tests?/|test_')
  if [[ -n "$hits" ]]; then
    inv "$3: mentioned by $(printf '%s' "$hits" | tr '\n' ' ')"
  else
    inv "$3: no mention outside the defining module and tests"
  fi
}
wired 'choose_arm'          'core/evidence.py'         'control arm in the learning loop'
wired 'sanitize_lessons'    'core/plan_safety.py'      'lesson sanitization in the planner prompt'
wired 'validate_plan_graph' 'core/plan_safety.py'      'plan graph validation in the planner'
wired 'resume_action'       'core/idempotency.py'      'idempotency ledger in resume'
wired 'may_recover'         'infrastructure/guards.py' 'recovery guard in the monitor'

# ----------------------------------------------------------------------- G-1
hdr "G-1  Stack drift  [MEDIUM]"
kw "sqlite3 (Part 5.4 specifies PostgreSQL/Redis)" 'sqlite3' --include='*.py'
for dep in psycopg redis prometheus_client neo4j minio; do
  kw "dependency $dep" "$dep" --include='*.py' --include='requirements*.txt'
done

# ----------------------------------------------------------------------- F-1
hdr "F-1  Backup of learned state  [HIGH]"
kw "backup tooling" 'backup|pg_dump|restic|borg|rsync' --include='*.py' --include='*.sh' --include='*.yaml'

# ----------------------------------------------------------------------- I-1
hdr "I-1  Evaluation harness  [HIGH]"
kw "benchmark / scorer" 'benchmark|eval_harness|scorer|golden_mission' --include='*.py'

# --------------------------------------------------------------------- report
hdr "AUDIT RESULT"
if [[ $FAIL -eq 0 ]]; then
  echo "  0 executable checks failed; $UNVERIFIED UNVERIFIED. This is NOT a clean bill of health:"
  echo "  INVENTORY lines are keyword matches, and the document-level findings in"
  echo "  NOT_DONE_YET.md are not scriptable."
else
  echo "  $FAIL executable check(s) FAILED; $UNVERIFIED UNVERIFIED."
fi
echo "  Full finding list: NOT_DONE_YET.md"
exit $(( FAIL > 0 ? 1 : 0 ))
