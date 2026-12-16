#!/usr/bin/env bash
# run-acceptance.sh - run AS ROOT inside the jarvis-kernel distro. Runs the Night Shift
# acceptance checks AC1-AC7 against the REAL host (roadmap WP-11; owner Decisions 34, 40, 44, 45)
# and writes a pass/fail Markdown table to /var/lib/jarvis-nightshift/acceptance/.
#
# STATUS: UNVERIFIED-ON-HOST. The builder host had no Linux host; only --dry-run has executed.
#
#   AC1  daemon start / submit / stop: the unit starts, a submitted task is listed, the unit
#        stops, and after the next start the task is still listed.
#   AC2  sandbox isolation: the requires_docker validation tests pass on this host. A skipped
#        test counts as NOT passed.
#   AC3  original repository unchanged: the fingerprint of the approved repository
#        (jarvis_platform.workspace.isolation.original_fingerprint, plus git HEAD and status)
#        is identical before and after the AC4 task.
#   AC4  a real task in the sandbox: the task ends DONE and sandbox containers labelled for
#        THIS task (jarvis.sandbox=1 and jarvis.task=<id>) were seen running while it worked.
#   AC5  a budget stop: a task with a 0.02 minute budget ends FAILED, the report's first line
#        (the task's own outcome field) is "AUDIT CHAIN: INTACT | FINAL MISSION STATE:
#        BUDGET_EXCEEDED", and the budget record names the wall_clock limit. A mention of
#        BUDGET_EXCEEDED anywhere else in the report does not count.
#   AC6  halt kills children: with a task running, the operator HALT file is created; within
#        5 seconds no sandbox container and no child process of the daemon is left.
#        ONLY with --include-halt-test, and it runs LAST, because it trips the real halt:
#        THE HOST IS LEFT HALTED. This script never removes HALT. Without the flag AC6 is NOT-RUN.
#   AC7  report verification for the AC4 task: the report is rendered into a ROOT-OWNED file,
#        `python -m jarvis_platform.report <id> --verify --report <that file>` exits 0 with no
#        MISMATCH line, AND an independent check agrees. If the task worktree still exists (e.g.
#        kept after a HALT): `git diff --stat` of it against the base commit gives the report's
#        diff stat summary, and its HEAD is the report's head. If it was released (every normal
#        mission end removes it): the branch tip is the report's head, the report's base commit
#        exists and is an ancestor of that tip, the saved patch
#        <JARVIS_DATA>/task_worktrees/_patches/<id>.patch applies cleanly to the base (checked on
#        a temporary index), and `git apply --stat` of it gives the report's summary. The patch
#        and the summary come from the same daemon capture; this checks consistency with the
#        reported base and head, not an independent recomputation (said in the evidence).
#        Every AC7 git runs as jarvis with hardened git options (no hooks, no fsmonitor, no
#        filter / diff / merge drivers, no transport; see ac7_hardening).
#
# A result is PASS only on evidence from this run. Anything else is FAIL or NOT-RUN, and the
# script exits 0 only when all seven are PASS. It never clears HALT, never raises autonomy and
# never edits a governance file. If the host is halted at the start, nothing runs.
#
# Config: /etc/jarvis/nightshift.conf (root-owned; see nightshift.conf.example):
#   NIGHTSHIFT_REPO, NIGHTSHIFT_GOAL (or NIGHTSHIFT_ACCEPT_GOAL), NIGHTSHIFT_ACCEPT_LONG_GOAL (AC6),
#   NIGHTSHIFT_MAX_MINUTES.
#
# Usage:  bash deploy/nightshift/run-acceptance.sh [--config FILE] [--include-halt-test] [--dry-run]
#   --dry-run  print the plan for AC1-AC7; change nothing; needs no root.
set -euo pipefail
umask 022
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

NS_DRY_RUN=0
CONFIG=/etc/jarvis/nightshift.conf
HALT_TEST=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) NS_DRY_RUN=1 ;;
    --include-halt-test) HALT_TEST=1 ;;
    --config) [ "$#" -ge 2 ] || { echo "STOP: --config needs a value" >&2; exit 1; }; CONFIG="$2"; shift ;;
    -h|--help) sed -n '2,45p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "STOP: unknown argument: $1 (see --help)" >&2; exit 1 ;;
  esac
  shift
done
# shellcheck source=deploy/nightshift/lib-nightshift.sh
. "$HERE/lib-nightshift.sh"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_DIR="$NS_STATE_DIR/acceptance/$STAMP"
TABLE="$NS_STATE_DIR/acceptance/ACCEPTANCE-$STAMP.md"
AC2_TEST=tests/test_sandbox_validation_docker.py
BUDGET_MINUTES=0.02
# AC5 reads the task's own outcome: the report's structured first line (jarvis_platform.report
# render_records) and the budget-record line, never a BUDGET_EXCEEDED quoted in free text.
AC5_FIRST_LINE='**VERIFIED** AUDIT CHAIN: INTACT | FINAL MISSION STATE: BUDGET_EXCEEDED'
AC5_LIMIT_RE='^- \*\*VERIFIED\*\* budget limit that stopped the task, from the budget record: `wall_clock`(;|$)'
ACS=(AC1 AC2 AC3 AC4 AC5 AC6 AC7)
declare -A TITLE=(
  [AC1]="daemon start / submit / stop"
  [AC2]="sandbox isolation (requires_docker tests)"
  [AC3]="original repository unchanged"
  [AC4]="a real task in the sandbox"
  [AC5]="a budget stop"
  [AC6]="halt kills children"
  [AC7]="report --verify (root-owned copy) and git diff agree"
)
declare -A RESULT EVIDENCE
for a in "${ACS[@]}"; do RESULT[$a]=NOT-RUN; EVIDENCE[$a]="not reached"; done
set_result() { RESULT[$1]="$2"; EVIDENCE[$1]="$3"; ns_say "$1 ${TITLE[$1]}: $2 - $3"; }
plan() { ns_say "DRY-RUN: $*"; }

REPO=""; GOAL=""; LONG_GOAL=""; MAX_MINUTES=30
if [ -f "$CONFIG" ]; then
  ns_refuse_cr_bom "$CONFIG"
  REPO=$(ns_conf_get "$CONFIG" NIGHTSHIFT_REPO)
  GOAL=$(ns_conf_get "$CONFIG" NIGHTSHIFT_ACCEPT_GOAL)
  [ -n "$GOAL" ] || GOAL=$(ns_conf_get "$CONFIG" NIGHTSHIFT_GOAL)
  LONG_GOAL=$(ns_conf_get "$CONFIG" NIGHTSHIFT_ACCEPT_LONG_GOAL)
  m=$(ns_conf_get "$CONFIG" NIGHTSHIFT_MAX_MINUTES); [ -z "$m" ] || MAX_MINUTES="$m"
elif [ "$NS_DRY_RUN" -eq 1 ]; then
  plan "config $CONFIG not found: a real run REFUSES here. Placeholders are used below."
  REPO="<NIGHTSHIFT_REPO>"; GOAL="<NIGHTSHIFT_GOAL>"; LONG_GOAL="<NIGHTSHIFT_ACCEPT_LONG_GOAL>"
else
  ns_die "config $CONFIG not found (copy deploy/nightshift/nightshift.conf.example and fill it in)"
fi
printf '%s' "$MAX_MINUTES" | grep -Eq '^[0-9]{1,4}$' || ns_die "NIGHTSHIFT_MAX_MINUTES must be a whole number of minutes"
if [ "$NS_DRY_RUN" -eq 0 ]; then
  [ -n "$REPO" ] && [ -n "$GOAL" ] || ns_die "NIGHTSHIFT_REPO and NIGHTSHIFT_GOAL must be set in $CONFIG"
  case "$REPO" in /*) ;; *) ns_die "NIGHTSHIFT_REPO must be an absolute path" ;; esac
fi
WAIT_S=$((MAX_MINUTES * 60 + 120))

ns_say "run-acceptance: AC1-AC7 on the real host (UNVERIFIED-ON-HOST script)"
if [ "$NS_DRY_RUN" -eq 1 ]; then
  plan "nothing will be changed; this is the plan."
  plan "start checks: root, Linux, PID 1 systemd, jarvis account in no extra group except jarvis-stateread, engine ROOTLESS, sandbox image matches the recorded id"
  plan "if $NS_HALT exists: every check is NOT-RUN and the script exits 3. It NEVER removes HALT."
  plan "results table: $TABLE ; evidence files: $OUT_DIR/"
fi

unit_active() { [ "$(systemctl is-active "$NS_UNIT" 2>/dev/null || true)" = active ]; }
wait_active() { local i; for i in $(seq 1 30); do unit_active && return 0; sleep 1; done; return 1; }
main_pid() { systemctl show -p MainPID --value "$NS_UNIT" 2>/dev/null || true; }
sandbox_count() { ns_engine_cmd ps -q --filter label=jarvis.sandbox=1 2>/dev/null | grep -c . || true; }
task_sandbox_count() { ns_task_containers "$1" | grep -c . || true; }

# ac7_hardening DIR: sets AC7_HARD to the git options every AC7 git runs with in DIR (the files in
# a task worktree are model-written). It is the subset of
# jarvis_platform.workspace.isolation.hardened_git_args that applies to AC7's local commands
# (worktree list, rev-parse, cat-file, merge-base, read-tree, apply, add, diff), exactly:
#   core.hooksPath=/dev/null, core.fsmonitor= (no hooks, no fsmonitor); core.pager=cat plus
#   --no-pager, core.editor=true, core.askPass=, credential.helper=, diff.external= ;
#   diff.ignoreSubmodules=all, submodule.recurse=false (no submodule descent);
#   protocol.allow=never, protocol.file.allow=user (no transport); safe.directory=$REPO ;
#   every filter / diff / merge driver program key visible from DIR set to empty, and
#   filter.<name>.required=false for each blanked filter (git has no wildcard override, so the
#   names are listed first with `git config --get-regexp`, which runs no configured program).
# Not set here: GIT_CONFIG_NOSYSTEM, GIT_CEILING_DIRECTORIES, gpg.*program, core.sshCommand (none of
# these can run for the commands above with transport off). Returns 1 (fail closed) if the driver
# list cannot be read, is too long or holds a name -c cannot express.
AC7_HARD=()
ac7_hardening() {
  local dir="$1" tmp rc=0 key n=0
  local -a base=(-c core.hooksPath=/dev/null -c core.fsmonitor= -c core.pager=cat -c core.editor=true
                 -c core.askPass= -c credential.helper= -c diff.external=
                 -c diff.ignoreSubmodules=all -c submodule.recurse=false
                 -c protocol.allow=never -c protocol.file.allow=user -c safe.directory="$REPO")
  local -a drivers=() filters=()
  tmp=$(mktemp) || return 1
  ns_as_jarvis git "${base[@]}" --no-pager -C "$dir" config -z --name-only --get-regexp \
    '^(filter|diff|merge)\..*\.(clean|smudge|process|command|textconv|driver)$' > "$tmp" 2>/dev/null || rc=$?
  if [ "$rc" -ne 0 ] && [ "$rc" -ne 1 ]; then rm -f "$tmp"; return 1; fi      # 1 = no such key
  while IFS= read -r -d '' key; do
    n=$((n + 1))
    if [ "$n" -gt 200 ] || ! printf '%s' "$key" | grep -Eiq '^(filter|diff|merge)\.[^=]+\.(clean|smudge|process|command|textconv|driver)$' ||
       [ "$(printf '%s' "$key" | wc -l)" -ne 0 ] || [[ "$key" == *$'\r'* ]]; then
      rm -f "$tmp"; return 1
    fi
    drivers+=(-c "$key=")
    case "$key" in [Ff][Ii][Ll][Tt][Ee][Rr].*) key="${key#*.}"; filters+=(-c "filter.${key%.*}.required=false") ;; esac
  done < "$tmp"
  rm -f "$tmp"
  AC7_HARD=("${base[@]}" "${drivers[@]}" "${filters[@]}" --no-pager)
}

# report_diff_check REPORT: the independent half of AC7. Reads the branch, base commit, head and
# diff stat summary the report prints, then:
#   * task worktree still there (found with `git worktree list`, not from the report; e.g. kept
#     after a HALT): its HEAD must be the report's head, and the stat is recomputed there the way
#     isolation.capture_diff does (all files, .jarvis_runs excluded, against the base commit,
#     through a throw-away index);
#   * worktree released (every normal mission end: isolation._close_scope -> release): the branch
#     tip must be the report's head; the report's base commit must exist and be an ancestor of the
#     tip; the saved patch <JARVIS_DATA>/task_worktrees/_patches/<branch suffix>.patch must apply
#     cleanly to the base (`git apply --cached --check` on a temporary index built with
#     `git read-tree <base>`; skipped for an empty patch); and the summary of `git apply --stat` of
#     it must equal the report's. The patch and the summary come from the same daemon capture, so
#     this checks consistency with the reported base and head, not an independent recomputation;
#     DIFF_MSG says so and carries the committed-only `git diff --shortstat base tip`.
# Every git runs as jarvis with the AC7_HARD options. Sets DIFF_MSG; returns 0 only when
# everything agrees.
DIFF_MSG=""
report_diff_check() {
  local rep="$1" line branch base head want wt got wt_head tip patch data short
  line=$(sed -n 's/^- \*\*VERIFIED\*\* diff captured at mission end: branch `\([^`]*\)`, base commit `\([^`]*\)`, head `\([^`]*\)`$/\1 \2 \3/p' "$rep" | head -n 1)
  read -r branch base head <<< "$line" || true
  if [ -z "${head:-}" ]; then DIFF_MSG="the report has no 'diff captured at mission end' line"; return 1; fi
  printf '%s' "$base" | grep -Eq '^[0-9a-f]{40}([0-9a-f]{24})?$' || { DIFF_MSG="base commit '$base' is not a full commit id"; return 1; }
  # The branch name is daemon-written and later becomes part of a file path: it must be exactly
  # BRANCH_PREFIX + a task id as isolation._TASK_ID allows (no '.', no '/', so no '../').
  [[ "$branch" =~ ^jarvis/night/[A-Za-z0-9][A-Za-z0-9_-]{0,63}$ ]] || { DIFF_MSG="unexpected branch name '$branch' in the report (not jarvis/night/<task id>)"; return 1; }
  if grep -qx -- '- \*\*VERIFIED\*\* diff stat: empty (no file changed)' "$rep"; then
    want=""
  else
    want=$(sed -n 's/^- \*\*VERIFIED\*\* diff stat summary: `\(.*\)`$/\1/p' "$rep" | head -n 1)
    [ -n "$want" ] || { DIFF_MSG="the report has neither a diff stat summary nor 'diff stat: empty'"; return 1; }
  fi
  ac7_hardening "$REPO" || { DIFF_MSG="the git driver list of $REPO could not be read safely, so git was not run"; return 1; }
  wt=$(ns_as_jarvis git "${AC7_HARD[@]}" -C "$REPO" worktree list --porcelain 2>/dev/null |
       awk -v b="branch refs/heads/$branch" '/^worktree /{w=substr($0, 10)} $0 == b {print w; exit}') || true
  if [ -z "$wt" ]; then
    # Released worktree: branch tip + the saved patch (isolation.capture_diff's output).
    tip=$(ns_as_jarvis git "${AC7_HARD[@]}" -C "$REPO" rev-parse --verify --quiet "refs/heads/$branch^{commit}" 2>/dev/null) || tip=""
    if [ "$tip" != "$head" ]; then
      DIFF_MSG="no worktree of $REPO is on $branch (released) and the branch tip is '${tip:-missing}', the report says '$head'"; return 1
    fi
    data="${JARVIS_DATA:-${JARVIS_HOME:-/srv/jarvis}/data}"
    patch="$data/task_worktrees/_patches/${branch#jarvis/night/}.patch"
    if [ ! -f "$patch" ] || [ -L "$patch" ]; then
      DIFF_MSG="no worktree of $REPO is on $branch (released) and the saved patch $patch is missing, so the diff cannot be re-checked"; return 1
    fi
    # The report's base must be a real commit and an ancestor of the tip.
    if ! ns_as_jarvis git "${AC7_HARD[@]}" -C "$REPO" cat-file -e "$base^{commit}" 2>/dev/null ||
       ! ns_as_jarvis git "${AC7_HARD[@]}" -C "$REPO" merge-base --is-ancestor "$base" "$tip" 2>/dev/null; then
      DIFF_MSG="base commit $base is not an ancestor of the branch tip $tip"; return 1
    fi
    # The saved patch must apply cleanly to that base: binds the patch to the reported base.
    # Checked on a temporary index (GIT_INDEX_FILE) built with read-tree; nothing is written to
    # the repository's own index or any worktree.
    if [ -s "$patch" ]; then
      # shellcheck disable=SC2016
      if ! ns_as_jarvis bash -c 'set -e
        repo="$1"; base="$2"; patch="$3"; shift 3
        idx=$(mktemp -u); trap '\''rm -f "$idx" "$idx.lock"'\'' EXIT
        export GIT_INDEX_FILE="$idx"
        git "$@" -C "$repo" read-tree "$base"
        git "$@" -C "$repo" apply --cached --check "$patch"' _ "$REPO" "$base" "$patch" "${AC7_HARD[@]}" >/dev/null 2>&1; then
        DIFF_MSG="the saved patch $patch does not apply to base $base"; return 1
      fi
    fi
    short=$(ns_as_jarvis git "${AC7_HARD[@]}" -C "$REPO" diff --no-ext-diff --no-textconv --no-color --shortstat "$base" "$tip" 2>/dev/null) || short="unreadable"
    short=$(printf '%s' "$short" | tr -s ' \t\r\n' ' ' | sed 's/^ //; s/ $//')
    if [ -z "$want" ]; then
      if [ -s "$patch" ]; then DIFF_MSG="the report says 'diff stat: empty' but the saved patch $patch is not empty"; return 1; fi
      got=""
    else
      got=$(ns_as_jarvis git "${AC7_HARD[@]}" -C "$REPO" apply --stat "$patch" 2>/dev/null) ||
        { DIFF_MSG="git apply --stat could not read the saved patch $patch"; return 1; }
      got=$(printf '%s\n' "$got" | sed '/^[[:space:]]*$/d' | tail -n 1 | tr -s ' \t' ' ' | sed 's/^ //; s/ $//')
      if [ "$got" != "$want" ]; then
        DIFF_MSG="git apply --stat of the saved patch $patch gives '${got:-empty}', the report says '${want:-empty}'"; return 1
      fi
    fi
    DIFF_MSG="worktree released: branch $branch tip is the report's head $head, base $base is an ancestor of it, the saved patch $patch applies to that base, and git apply --stat of it agrees with the report ('${want:-empty}'); committed-only stat $base..$head: '${short:-empty}'. The patch and the summary come from the same daemon capture; this checks consistency with the reported base and head, not an independent recomputation"
    return 0
  fi
  ac7_hardening "$wt" || { DIFF_MSG="the git driver list of $wt could not be read safely, so git was not run"; return 1; }
  wt_head=$(ns_as_jarvis git "${AC7_HARD[@]}" -C "$wt" rev-parse --verify 'HEAD^{commit}' 2>/dev/null) || wt_head=""
  if [ "$wt_head" != "$head" ]; then DIFF_MSG="worktree $wt HEAD is '${wt_head:-unreadable}', the report says '$head'"; return 1; fi
  # shellcheck disable=SC2016
  got=$(ns_as_jarvis bash -c 'set -e
    wt="$1"; base="$2"; shift 2
    idx=$(mktemp -u); trap '\''rm -f "$idx" "$idx.lock"'\'' EXIT
    export GIT_INDEX_FILE="$idx"
    git "$@" -C "$wt" add -A -- . ":(exclude).jarvis_runs"
    git "$@" -C "$wt" diff --cached --no-ext-diff --no-textconv --no-color --stat "$base"' _ "$wt" "$base" "${AC7_HARD[@]}" 2>/dev/null) ||
    { DIFF_MSG="git diff --stat could not be computed in $wt"; return 1; }
  got=$(printf '%s\n' "$got" | sed '/^[[:space:]]*$/d' | tail -n 1 | tr -s ' \t' ' ' | sed 's/^ //; s/ $//')
  if [ "$got" != "$want" ]; then
    DIFF_MSG="git diff --stat $base in $wt gives '${got:-empty}', the report says '${want:-empty}'"; return 1
  fi
  DIFF_MSG="git diff --stat of $wt against $base agrees with the report ('${want:-empty}'); HEAD $head"
  return 0
}
fingerprint() {  # fingerprint OUTFILE: the contract fingerprint plus git HEAD and status
  # JV-SEC-951 (COUNCIL-fix1215-w6a item 46): both git calls run with the AC7 hardening (no hooks,
  # no fsmonitor, no drivers; safe.directory=$REPO is part of it). Fail closed if it cannot be set.
  ac7_hardening "$REPO" || { echo "the git driver list of $REPO could not be read safely, so git was not run" > "$1"; return 1; }
  {
    ns_jarvis_py -c 'import json, sys
from jarvis_platform.workspace.isolation import original_fingerprint
print(json.dumps(original_fingerprint(sys.argv[1]), sort_keys=True, default=str))' "$REPO" || return 1
    ns_as_jarvis git "${AC7_HARD[@]}" -C "$REPO" rev-parse HEAD || return 1
    ns_as_jarvis git "${AC7_HARD[@]}" -C "$REPO" status --porcelain=v1 || return 1
  } > "$1" 2>&1
}

# ---------------------------------------------------------------- AC2 (no daemon needed)
ac2() {
  if [ "$NS_DRY_RUN" -eq 1 ]; then
    plan "AC2: (as jarvis, in $NS_APP) $NS_PY -m pytest -q -p no:cacheprovider -m requires_docker $AC2_TEST > $OUT_DIR/ac2-pytest.txt"
    plan "AC2: PASS only if pytest exits 0, reports passed tests, and reports no skipped / failed / error"
    return 0
  fi
  local rc=0 last
  ns_jarvis_py -m pytest -q -p no:cacheprovider -m requires_docker "$AC2_TEST" > "$OUT_DIR/ac2-pytest.txt" 2>&1 || rc=$?
  last=$(grep -E '(passed|failed|skipped|error|no tests ran)' "$OUT_DIR/ac2-pytest.txt" | tail -n 1 || true)
  if [ "$rc" -eq 0 ] && printf '%s' "$last" | grep -q 'passed' && ! printf '%s' "$last" | grep -Eq 'skipped|failed|error'; then
    set_result AC2 PASS "pytest exit 0: $(ns_md_cell "$last") (ac2-pytest.txt)"
  else
    set_result AC2 FAIL "pytest exit $rc: $(ns_md_cell "${last:-no summary line}") (ac2-pytest.txt). A skip is not a pass."
  fi
}

# ---------------------------------------------------------------- AC1 (+ submits the AC4 task)
TASK_MAIN=""
ac1() {
  if [ "$NS_DRY_RUN" -eq 1 ]; then
    plan "AC3 (before): fingerprint of $REPO -> $OUT_DIR/fingerprint-before.txt"
    plan "AC1: + systemctl start $NS_UNIT ; wait up to 30 s for 'active'"
    plan "AC1: + (as jarvis) $NS_PY -m jarvis_platform submit \"$GOAL\" --repo $REPO --max-minutes $MAX_MINUTES"
    plan "AC1: + (as jarvis) $NS_PY -m jarvis_platform list   -> the new id must be listed"
    plan "AC1: + systemctl stop $NS_UNIT ; must not be active"
    plan "AC1: + systemctl start $NS_UNIT ; must be active and the task still listed"
    return 0
  fi
  if ! fingerprint "$OUT_DIR/fingerprint-before.txt"; then
    ns_warn "the fingerprint of $REPO could not be taken (see fingerprint-before.txt); AC3 cannot pass"
  fi
  systemctl start "$NS_UNIT" || true
  if ! wait_active; then set_result AC1 FAIL "the unit did not become active within 30 s (journalctl -u $NS_UNIT)"; return 0; fi
  if ! ns_submit "$GOAL" "$REPO" --max-minutes "$MAX_MINUTES"; then
    set_result AC1 FAIL "submit failed: $(ns_md_cell "$NS_SUBMIT_OUT")"; return 0
  fi
  TASK_MAIN="$NS_TASK_ID"
  if [ "$(ns_task_state "$TASK_MAIN")" = UNKNOWN ]; then set_result AC1 FAIL "task $TASK_MAIN was not listed after submit"; return 0; fi
  systemctl stop "$NS_UNIT" || true
  if unit_active; then set_result AC1 FAIL "the unit was still active after stop"; return 0; fi
  systemctl start "$NS_UNIT" || true
  if ! wait_active; then set_result AC1 FAIL "the unit did not start again after stop"; return 0; fi
  if [ "$(ns_task_state "$TASK_MAIN")" = UNKNOWN ]; then set_result AC1 FAIL "task $TASK_MAIN was lost across the restart"; return 0; fi
  set_result AC1 PASS "unit started, task $TASK_MAIN listed, unit stopped, started again, task still listed"
}

# ---------------------------------------------------------------- AC4, AC3, AC7 (the main task)
ac4_ac3_ac7() {
  if [ "$NS_DRY_RUN" -eq 1 ]; then
    plan "AC4: wait up to $WAIT_S s for the task; poll the engine for containers labelled jarvis.sandbox=1 AND jarvis.task=<id> (this task only)"
    plan "AC4: PASS only if the task ends DONE and at least one poll saw a sandbox container of this task running"
    plan "AC3 (after): fingerprint of $REPO -> $OUT_DIR/fingerprint-after.txt ; PASS only if identical to before"
    plan "AC7: + (as jarvis) $NS_PY -m jarvis_platform.report <id> > $OUT_DIR/report-<id>.md   (root-owned copy)"
    plan "AC7: + (as jarvis) $NS_PY -m jarvis_platform.report <id> --verify --report $OUT_DIR/report-<id>.md   -> exit 0 and no MISMATCH line"
    plan "AC7: + (as jarvis, hardened git) if a worktree of $REPO is on jarvis/night/<id> (found with git worktree list, e.g. kept after a HALT): git diff --stat <base commit> there must equal the report's diff stat summary, and its HEAD the report's head"
    plan "AC7: + (as jarvis, hardened git) if the worktree was released (normal mission end): the branch tip must be the report's head, the report's base must be an ancestor of it, \$JARVIS_DATA/task_worktrees/_patches/<id>.patch must apply cleanly to the base (temporary index) and its git apply --stat must give the report's summary (same daemon capture: a consistency check, not an independent recomputation)"
    plan "AC7: PASS only if both the verify and the git cross-check agree"
    return 0
  fi
  if [ -z "$TASK_MAIN" ]; then
    set_result AC4 NOT-RUN "no task was submitted (AC1 did not get that far)"
    set_result AC3 NOT-RUN "no task ran, so there is nothing to compare"
    set_result AC7 NOT-RUN "no task to report on"
    return 0
  fi
  NS_SEEN_SANDBOX=0
  local finished=1 rc=0
  if ns_wait_task "$TASK_MAIN" "$WAIT_S" 5; then finished=0; fi
  if [ "$finished" -eq 0 ] && [ "$NS_LAST_STATE" = DONE ] && [ "$NS_SEEN_SANDBOX" -gt 0 ]; then
    set_result AC4 PASS "task $TASK_MAIN ended DONE; sandbox containers labelled jarvis.task=$TASK_MAIN seen in $NS_SEEN_SANDBOX poll(s)"
  elif [ "$finished" -ne 0 ]; then
    set_result AC4 FAIL "task $TASK_MAIN did not finish within $WAIT_S s (last state $NS_LAST_STATE)"
  else
    set_result AC4 FAIL "task $TASK_MAIN ended $NS_LAST_STATE; sandbox containers labelled jarvis.task=$TASK_MAIN seen in $NS_SEEN_SANDBOX poll(s) (DONE and at least 1 needed)"
  fi

  if [ "$finished" -ne 0 ]; then
    set_result AC3 NOT-RUN "the task was still running, so 'after' cannot be taken"
  elif [ ! -s "$OUT_DIR/fingerprint-before.txt" ] || ! fingerprint "$OUT_DIR/fingerprint-after.txt"; then
    set_result AC3 FAIL "the fingerprint could not be taken (fingerprint-before.txt / fingerprint-after.txt)"
  elif cmp -s "$OUT_DIR/fingerprint-before.txt" "$OUT_DIR/fingerprint-after.txt"; then
    set_result AC3 PASS "fingerprint, git HEAD and git status of $REPO identical before and after task $TASK_MAIN"
  else
    set_result AC3 FAIL "the original repository CHANGED during task $TASK_MAIN (diff fingerprint-before.txt fingerprint-after.txt)"
  fi

  ns_jarvis_py -m jarvis_platform.report "$TASK_MAIN" > "$OUT_DIR/report-$TASK_MAIN.md" 2> "$OUT_DIR/report-$TASK_MAIN.err" || rc=$?
  if [ "$rc" -ne 0 ]; then set_result AC7 FAIL "the report could not be rendered (exit $rc; report-$TASK_MAIN.err)"; return 0; fi
  rc=0
  # Verify the ROOT-OWNED copy (the file the owner reads), not the jarvis-writable saved copy.
  ns_jarvis_py -m jarvis_platform.report "$TASK_MAIN" --verify --report "$OUT_DIR/report-$TASK_MAIN.md" > "$OUT_DIR/verify-$TASK_MAIN.txt" 2>&1 || rc=$?
  if [ "$rc" -ne 0 ] || grep -q 'MISMATCH' "$OUT_DIR/verify-$TASK_MAIN.txt"; then
    set_result AC7 FAIL "report --verify --report report-$TASK_MAIN.md exit $rc, $(grep -c 'MISMATCH' "$OUT_DIR/verify-$TASK_MAIN.txt" || true) MISMATCH line(s) (verify-$TASK_MAIN.txt)"
  elif ! report_diff_check "$OUT_DIR/report-$TASK_MAIN.md"; then
    set_result AC7 FAIL "report --verify exit 0, but the git cross-check disagrees: $DIFF_MSG"
  else
    set_result AC7 PASS "report --verify --report (root-owned report-$TASK_MAIN.md) exit 0, no MISMATCH (verify-$TASK_MAIN.txt); $DIFF_MSG"
  fi
}

# ---------------------------------------------------------------- AC5
ac5() {
  if [ "$NS_DRY_RUN" -eq 1 ]; then
    plan "AC5: + (as jarvis) $NS_PY -m jarvis_platform submit \"$GOAL\" --repo $REPO --max-minutes $BUDGET_MINUTES"
    plan "AC5: wait up to 300 s; render the report; PASS only if the task ends FAILED, the report's first line (the outcome field) is exactly '$AC5_FIRST_LINE', and the budget record names wall_clock"
    plan "AC5: BUDGET_EXCEEDED quoted anywhere else in the report (reason, objection, step error) does not count"
    return 0
  fi
  if ! unit_active; then set_result AC5 NOT-RUN "the daemon is not running"; return 0; fi
  if ! ns_submit "$GOAL" "$REPO" --max-minutes "$BUDGET_MINUTES"; then
    set_result AC5 FAIL "submit failed: $(ns_md_cell "$NS_SUBMIT_OUT")"; return 0
  fi
  local id="$NS_TASK_ID" first outcome=no limit=no
  if ! ns_wait_task "$id" 300 3; then set_result AC5 FAIL "task $id was not stopped within 300 s (last state $NS_LAST_STATE)"; return 0; fi
  ns_jarvis_py -m jarvis_platform.report "$id" > "$OUT_DIR/report-$id.md" 2> "$OUT_DIR/report-$id.err" || true
  first=$(head -n 1 "$OUT_DIR/report-$id.md" 2>/dev/null | tr -d '\r' || true)
  [ "$first" = "$AC5_FIRST_LINE" ] && outcome=yes
  grep -Eq "$AC5_LIMIT_RE" "$OUT_DIR/report-$id.md" 2>/dev/null && limit=yes
  if [ "$NS_LAST_STATE" = FAILED ] && [ "$outcome" = yes ] && [ "$limit" = yes ]; then
    set_result AC5 PASS "task $id ended FAILED; report outcome line: $(ns_md_cell "$first"); budget record names wall_clock"
  else
    set_result AC5 FAIL "task $id ended $NS_LAST_STATE (FAILED needed); outcome line $( [ "$outcome" = yes ] && echo 'is' || echo 'is NOT' ) BUDGET_EXCEEDED with an intact chain ($(ns_md_cell "${first:-none}")); wall_clock budget-record line $( [ "$limit" = yes ] && echo found || echo 'not found' ) (report-$id.md)"
  fi
}

# ---------------------------------------------------------------- AC6 (last; leaves the host HALTED)
ac6() {
  if [ "$HALT_TEST" -ne 1 ]; then
    if [ "$NS_DRY_RUN" -eq 1 ]; then
      plan "AC6: NOT-RUN without --include-halt-test (it trips the real halt and leaves the host HALTED)"
    else
      set_result AC6 NOT-RUN "needs --include-halt-test: it trips the real halt and leaves the host HALTED"
    fi
    return 0
  fi
  if [ "$NS_DRY_RUN" -eq 1 ]; then
    plan "AC6: + (as jarvis) $NS_PY -m jarvis_platform submit \"$LONG_GOAL\" --repo $REPO --max-minutes $MAX_MINUTES"
    plan "AC6: wait until the task is RUNNING and a sandbox container or a child process of the daemon exists"
    plan "AC6: + touch $NS_HALT ; chown root:root $NS_HALT ; chmod 0644 $NS_HALT   (the operator halt; real)"
    plan "AC6: PASS only if within 5 s no container labelled jarvis.sandbox=1 and no child process of the daemon is left"
    plan "AC6: THE HOST IS LEFT HALTED. This script never removes $NS_HALT."
    return 0
  fi
  if [ -z "$LONG_GOAL" ]; then set_result AC6 NOT-RUN "NIGHTSHIFT_ACCEPT_LONG_GOAL is not set in $CONFIG"; return 0; fi
  if ! unit_active; then set_result AC6 NOT-RUN "the daemon is not running"; return 0; fi
  if ! ns_submit "$LONG_GOAL" "$REPO" --max-minutes "$MAX_MINUTES"; then
    set_result AC6 FAIL "submit failed: $(ns_md_cell "$NS_SUBMIT_OUT")"; return 0
  fi
  local id="$NS_TASK_ID" pid i before_c=0 before_p=0 left_c left_p t0 t1
  pid=$(main_pid)
  if ! printf '%s' "$pid" | grep -Eq '^[0-9]+$' || [ "$pid" -le 1 ]; then
    set_result AC6 NOT-RUN "the daemon's main PID could not be read; HALT was not tripped"; return 0
  fi
  for i in $(seq 1 120); do
    before_c=$(sandbox_count)
    before_p=$(pgrep -c -P "$pid" 2>/dev/null || true)
    if [ "$(ns_task_state "$id")" = RUNNING ] && [ $((before_c + ${before_p:-0})) -gt 0 ]; then break; fi
    sleep 2
  done
  if [ $((before_c + ${before_p:-0})) -eq 0 ]; then
    set_result AC6 NOT-RUN "task $id never had a running container or child process, so there was nothing to kill. HALT was not tripped."
    return 0
  fi
  ns_say "AC6: tripping the operator halt now. THE HOST STAYS HALTED AFTER THIS."
  t0=$(date +%s)
  touch "$NS_HALT"; chown -h root:root "$NS_HALT"; chmod 0644 "$NS_HALT"
  for i in 1 2 3 4 5 6 7 8 9 10; do
    left_c=$(sandbox_count)
    left_p=$(pgrep -c -P "$pid" 2>/dev/null || true)
    t1=$(date +%s)
    if [ "$left_c" -eq 0 ] && [ "${left_p:-0}" -eq 0 ]; then break; fi
    [ $((t1 - t0)) -lt 5 ] || break
    sleep 0.5
  done
  if [ "$left_c" -eq 0 ] && [ "${left_p:-0}" -eq 0 ] && [ $((t1 - t0)) -le 5 ]; then
    set_result AC6 PASS "before halt: $before_c container(s), ${before_p:-0} child process(es); all gone $((t1 - t0)) s after HALT (task $id). Host left HALTED."
  else
    set_result AC6 FAIL "after 5 s: $left_c container(s) and ${left_p:-0} child process(es) still there (task $id). Host left HALTED."
  fi
}

write_table() {
  local a all_pass=1
  {
    printf '# Night Shift acceptance AC1-AC7 - %s\n\n' "$STAMP"
    printf 'Host: %s. Script: deploy/nightshift/run-acceptance.sh. App commit: %s.\n' "$(hostname)" "$(cat /srv/jarvis/app.source-commit 2>/dev/null || echo unknown)"
    printf 'Engine status: %s. Sandbox image id: %s.\n\n' "$ENGINE_STATUS" "${JARVIS_SANDBOX_IMAGE_ID:-not recorded}"
    printf 'PASS means evidence from this run. NOT-RUN and FAIL both mean "not passed".\n'
    printf 'Sandbox label: "sandbox-enforced (tested config)" only when AC2 is PASS; never "OS-enforced".\n\n'
    printf '| AC | Check | Result | Evidence |\n|---|---|---|---|\n'
    for a in "${ACS[@]}"; do
      printf '| %s | %s | %s | %s |\n' "$a" "${TITLE[$a]}" "${RESULT[$a]}" "$(ns_md_cell "${EVIDENCE[$a]}")"
      [ "${RESULT[$a]}" = PASS ] || all_pass=0
    done
    if [ "$ENGINE_STATUS" != ROOTLESS ]; then
      all_pass=0
      printf '\nThe engine is %s, not ROOTLESS: with a rootful engine the kill switch and ScopeGuard are advisory on this host, so the run does not count as passed.\n' "$ENGINE_STATUS"
    fi
    printf '\nOverall: %s\n\nEvidence files: %s/\n' "$( [ "$all_pass" -eq 1 ] && echo 'AC1-AC7 ALL PASS' || echo 'NOT PASSED' )" "$OUT_DIR"
    if ns_is_halted; then printf '\nThe host is HALTED (%s exists). Only the operator clears it.\n' "$NS_HALT"; fi
  } > "$TABLE"
  ns_say ""
  cat "$TABLE"
  ns_say ""
  ns_say "table written: $TABLE"
  [ "$all_pass" -eq 1 ]
}

# ---------------------------------------------------------------- run
if [ "$NS_DRY_RUN" -eq 1 ]; then
  ac2; ac1; ac4_ac3_ac7; ac5; ac6
  plan "afterwards: if the unit was not active before this run, + systemctl stop $NS_UNIT (the daemon is left as it was found)"
  plan "exit 0 only if all of AC1-AC7 are PASS; a Markdown table is written to $TABLE"
  plan "nothing was changed."
  exit 0
fi

ns_check "running as root" ns_is_root
ns_check "this is Linux (inside the distro)" ns_is_linux
ns_check "PID 1 is systemd" ns_pid1_systemd
ns_check "the jarvis account is in no extra group except jarvis-stateread (not docker, not sudo)" ns_jarvis_no_extra_groups
ns_load_all_env
install -d -o root -g root -m 0755 "$NS_STATE_DIR" "$NS_STATE_DIR/acceptance" "$OUT_DIR"
ENGINE_STATUS=$(ns_engine_status)

if ns_is_halted; then
  for a in "${ACS[@]}"; do set_result "$a" NOT-RUN "the host is HALTED ($NS_HALT exists); this script never clears HALT"; done
  write_table || true
  exit 3
fi
WAS_ACTIVE=0; unit_active && WAS_ACTIVE=1

if [ "$ENGINE_STATUS" != ROOTLESS ]; then
  ns_warn "engine status is $ENGINE_STATUS, not ROOTLESS: kill switch and ScopeGuard are advisory with a rootful engine"
fi
if ! ns_image_matches_record; then
  set_result AC2 FAIL "the sandbox image tag does not resolve to the recorded image id (run build-sandbox-image.sh)"
  set_result AC4 FAIL "the sandbox image tag does not resolve to the recorded image id; no task was started"
  for a in AC1 AC3 AC5 AC6 AC7; do set_result "$a" NOT-RUN "stopped early: sandbox image not as recorded"; done
  write_table || true
  exit 1
fi

ac2
ac1
ac4_ac3_ac7
ac5
ac6

if [ "$WAS_ACTIVE" -eq 0 ]; then
  ns_say "+ systemctl stop $NS_UNIT   (it was not active before this run)"
  systemctl stop "$NS_UNIT" || true
fi
ns_print_warnings
if write_table; then exit 0; fi
exit 1
