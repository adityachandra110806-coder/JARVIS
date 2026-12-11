#!/usr/bin/env bash
# nightshift-nightly.sh - run AS ROOT inside the jarvis-kernel distro, normally by
# jarvis-nightshift.timer. One Night Shift night (roadmap WP-11, acceptance AC8; owner
# Decisions 34, 40, 44, 45):
#   1. reads the approved task (repository + goal) from /etc/jarvis/nightshift.conf (root-owned);
#   2. submits it to the running daemon (as the jarvis account);
#   3. waits for it, with a timeout;
#   4. renders the Morning Report and verifies it against the records;
#   5. appends ONE row to /var/lib/jarvis-nightshift/NIGHTS-LOG.md with an "Owner verdict"
#      column left PENDING. The owner writes USEFUL or NOT-USEFUL there by hand.
#      AC8 = 7 consecutive nights with verdict USEFUL and a verified report.
#
# STATUS: UNVERIFIED-ON-HOST. Only --dry-run and --streak have executed.
#
# What it never does: it NEVER removes /etc/jarvis/HALT, never raises autonomy, never starts
# the daemon, and never writes the owner's verdict. If the host is halted, the daemon is not
# running, or the sandbox is not as recorded, the night is logged as not run and nothing is
# submitted. On a timeout it asks for a cancel (which only removes a task that has not
# started); stopping running work is the budget guard's and the operator's job.
# The log and the reports are root-owned, so the daemon account cannot edit them.
#
# Usage:
#   bash nightshift-nightly.sh [--config FILE] [--dry-run]     one night
#   bash nightshift-nightly.sh --streak [--log FILE]           read-only: the AC8 count
#   bash nightshift-nightly.sh --install-timer [--dry-run]     copy this script, the library
#        and the units into place (root). The timer is NOT enabled: the owner enables it.
#   --dry-run  print every step; change nothing; needs no root.
#
# Exit codes: 0 task DONE and report verified; 1 the night ran but did not end that way;
#   3 halted, not run; 4 daemon not running, not run; 5 sandbox not ready, not run;
#   6 submit refused.
set -euo pipefail
umask 022
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

NS_DRY_RUN=0
MODE=night
CONFIG=/etc/jarvis/nightshift.conf
LOG=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) NS_DRY_RUN=1 ;;
    --streak) MODE=streak ;;
    --install-timer) MODE=install ;;
    --config) [ "$#" -ge 2 ] || { echo "STOP: --config needs a value" >&2; exit 1; }; CONFIG="$2"; shift ;;
    --log) [ "$#" -ge 2 ] || { echo "STOP: --log needs a value" >&2; exit 1; }; LOG="$2"; shift ;;
    -h|--help) sed -n '2,31p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "STOP: unknown argument: $1 (see --help)" >&2; exit 1 ;;
  esac
  shift
done
# shellcheck source=deploy/nightshift/lib-nightshift.sh
. "$HERE/lib-nightshift.sh"
[ -n "$LOG" ] || LOG="$NS_STATE_DIR/NIGHTS-LOG.md"
REPORT_DIR="$NS_STATE_DIR/reports"
INSTALL_DIR=/usr/local/lib/jarvis-nightshift
NEEDED=7

# ---------------------------------------------------------------- --streak (read-only)
# Data rows look like: | night | date | task | state | report | verify | verdict | notes |
# Rows at the end whose verdict is still PENDING are reported and skipped. Going back from
# there, a night counts only with verdict USEFUL and Verify OK; the first other row ends the count.
streak() {
  [ -f "$LOG" ] || { ns_say "AC8 streak: 0 of $NEEDED (no log at $LOG)"; ns_say "AC8: NOT MET"; return 0; }
  awk -F'|' -v need="$NEEDED" '
    function trim(s) { gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
    /^\|[ \t]*[0-9]+[ \t]*\|/ { n++; verify[n] = trim($7); verdict[n] = trim($8) }
    END {
      i = n; pending = 0
      while (i > 0 && verdict[i] == "PENDING") { pending++; i-- }
      streak = 0
      while (i > 0 && verdict[i] == "USEFUL" && verify[i] == "OK") { streak++; i-- }
      if (i > 0 && verdict[i] == "USEFUL" && verify[i] != "OK")
        printf "NOTE: night row %d is marked USEFUL but its report was not verified (%s): it does not count.\n", i, verify[i]
      printf "nights logged: %d ; verdicts still PENDING at the end: %d\n", n, pending
      printf "AC8 streak: %d of %d consecutive useful nights\n", streak, need
      if (streak >= need) print "AC8: MET (on the owner verdicts in the log)"; else print "AC8: NOT MET"
    }' "$LOG"
}
if [ "$MODE" = streak ]; then streak; exit 0; fi

# ---------------------------------------------------------------- --install-timer
if [ "$MODE" = install ]; then
  ns_say "nightshift-nightly --install-timer (UNVERIFIED-ON-HOST)"
  [ "$NS_DRY_RUN" -eq 1 ] && ns_say "DRY-RUN: nothing will be changed; every step is printed."
  for f in nightshift-nightly.sh lib-nightshift.sh jarvis-nightshift.service jarvis-nightshift.timer; do
    [ -f "$HERE/$f" ] || ns_die "missing $HERE/$f"
    ns_refuse_cr_bom "$HERE/$f"
  done
  ns_check "running as root" ns_is_root
  ns_check "PID 1 is systemd" ns_pid1_systemd
  ns_run install -d -o root -g root -m 0755 "$INSTALL_DIR" "$NS_STATE_DIR" "$REPORT_DIR"
  ns_run install -o root -g root -m 0755 "$HERE/nightshift-nightly.sh" "$INSTALL_DIR/nightshift-nightly.sh"
  ns_run install -o root -g root -m 0644 "$HERE/lib-nightshift.sh" "$INSTALL_DIR/lib-nightshift.sh"
  ns_run install -o root -g root -m 0644 "$HERE/jarvis-nightshift.service" /etc/systemd/system/jarvis-nightshift.service
  ns_run install -o root -g root -m 0644 "$HERE/jarvis-nightshift.timer" /etc/systemd/system/jarvis-nightshift.timer
  ns_run systemctl daemon-reload
  ns_say "NOT DONE, ON PURPOSE: the timer is not enabled. The owner enables it after AC1-AC7 pass:"
  ns_say "    systemctl enable --now jarvis-nightshift.timer"
  [ "$NS_DRY_RUN" -eq 0 ] || ns_say "DRY-RUN: nothing was changed."
  exit 0
fi

# ---------------------------------------------------------------- one night
REPO=""; GOAL=""; MAX_MINUTES=45; MAX_COST=""; WAIT_MIN=""
if [ -f "$CONFIG" ]; then
  ns_refuse_cr_bom "$CONFIG"
  REPO=$(ns_conf_get "$CONFIG" NIGHTSHIFT_REPO)
  GOAL=$(ns_conf_get "$CONFIG" NIGHTSHIFT_GOAL)
  v=$(ns_conf_get "$CONFIG" NIGHTSHIFT_MAX_MINUTES); [ -z "$v" ] || MAX_MINUTES="$v"
  MAX_COST=$(ns_conf_get "$CONFIG" NIGHTSHIFT_MAX_COST_USD)
  WAIT_MIN=$(ns_conf_get "$CONFIG" NIGHTSHIFT_WAIT_TIMEOUT_MIN)
elif [ "$NS_DRY_RUN" -eq 1 ]; then
  ns_say "DRY-RUN: config $CONFIG not found: a real run REFUSES here. Placeholders are used below."
  REPO="<NIGHTSHIFT_REPO>"; GOAL="<NIGHTSHIFT_GOAL>"
else
  ns_die "config $CONFIG not found (copy deploy/nightshift/nightshift.conf.example and fill it in)"
fi
printf '%s' "$MAX_MINUTES" | grep -Eq '^[0-9]{1,4}$' || ns_die "NIGHTSHIFT_MAX_MINUTES must be a whole number of minutes"
[ -n "$WAIT_MIN" ] || WAIT_MIN=$((MAX_MINUTES + 15))
printf '%s' "$WAIT_MIN" | grep -Eq '^[0-9]{1,4}$' || ns_die "NIGHTSHIFT_WAIT_TIMEOUT_MIN must be a whole number of minutes"
[ -z "$MAX_COST" ] || printf '%s' "$MAX_COST" | grep -Eq '^[0-9]{1,5}(\.[0-9]{1,2})?$' || ns_die "NIGHTSHIFT_MAX_COST_USD must be a number like 2 or 2.50"
if [ "$NS_DRY_RUN" -eq 0 ]; then
  [ -n "$REPO" ] && [ -n "$GOAL" ] || ns_die "NIGHTSHIFT_REPO and NIGHTSHIFT_GOAL must be set in $CONFIG"
  case "$REPO" in /*) ;; *) ns_die "NIGHTSHIFT_REPO must be an absolute path" ;; esac
fi
SUBMIT_FLAGS=(--max-minutes "$MAX_MINUTES")
[ -z "$MAX_COST" ] || SUBMIT_FLAGS+=(--max-cost "$MAX_COST")
TODAY="$(date -u +%Y-%m-%d)"

ensure_log() {
  install -d -o root -g root -m 0755 "$NS_STATE_DIR" "$REPORT_DIR"
  [ -f "$LOG" ] && return 0
  {
    printf '# NIGHTS-LOG - JARVIS Night Shift (AC8: 7 consecutive useful nights)\n\n'
    printf 'One row per night, appended by deploy/nightshift/nightshift-nightly.sh. Root-owned.\n'
    printf 'OWNER: read the report, check it against the records, then replace PENDING in the\n'
    printf '"Owner verdict" column with USEFUL or NOT-USEFUL (exactly) and add a note.\n'
    printf 'A night counts only with verdict USEFUL and Verify OK. A night that did not run, failed,\n'
    printf 'or has no useful result does not count and ends the run of consecutive nights.\n'
    printf 'Count: nightshift-nightly.sh --streak\n\n'
    printf '| Night | Date (UTC) | Task id | Final state | Report | Verify | Owner verdict | Owner notes |\n'
    printf '|---|---|---|---|---|---|---|---|\n'
  } > "$LOG"
  chown root:root "$LOG"; chmod 0644 "$LOG"
}
add_row() {  # add_row TASK STATE REPORT VERIFY
  local n
  ensure_log
  n=$(grep -Ec '^\|[[:space:]]*[0-9]+[[:space:]]*\|' "$LOG" || true)
  printf '| %s | %s | %s | %s | %s | %s | PENDING | |\n' "$((n + 1))" "$TODAY" \
    "$(ns_md_cell "$1")" "$(ns_md_cell "$2")" "$(ns_md_cell "$3")" "$(ns_md_cell "$4")" >> "$LOG"
  ns_say "logged night $((n + 1)): task=$1 state=$2 verify=$4 (verdict PENDING, for the owner)"
}
unit_active() { [ "$(systemctl is-active "$NS_UNIT" 2>/dev/null || true)" = active ]; }

ns_say "nightshift-nightly: one night, $TODAY (UNVERIFIED-ON-HOST script)"
if [ "$NS_DRY_RUN" -eq 1 ]; then
  ns_say "DRY-RUN: nothing will be changed; this is the plan."
  ns_say "DRY-RUN: check: running as root, Linux"
  ns_say "DRY-RUN: check: $NS_HALT absent. If present: log 'HALTED-NOT-RUN', exit 3. It NEVER removes HALT."
  ns_say "DRY-RUN: check: $NS_UNIT is active. If not: log 'DAEMON-NOT-RUNNING', exit 4. It never starts the daemon."
  ns_say "DRY-RUN: check: engine ROOTLESS and the sandbox image tag resolves to the recorded id. If not: log 'SANDBOX-NOT-READY', exit 5."
  ns_say "DRY-RUN: + (as jarvis) $NS_PY -m jarvis_platform submit \"$GOAL\" --repo $REPO ${SUBMIT_FLAGS[*]}"
  ns_say "DRY-RUN: wait up to $WAIT_MIN minute(s) for the task (poll every 30 s)"
  ns_say "DRY-RUN: on timeout: + (as jarvis) $NS_PY -m jarvis_platform cancel <id>   (removes it only if it never started)"
  ns_say "DRY-RUN: + (as jarvis) $NS_PY -m jarvis_platform.report <id> > $REPORT_DIR/$TODAY-task-<id>.md"
  ns_say "DRY-RUN: + (as jarvis) $NS_PY -m jarvis_platform.report <id> --verify --report $REPORT_DIR/$TODAY-task-<id>.md   (the root-owned copy) -> Verify column: OK or the number of MISMATCH lines"
  ns_say "DRY-RUN: + append one row to $LOG : | night | $TODAY | <id> | <state> | <report file> | <verify> | PENDING | |"
  ns_say "DRY-RUN: the Owner verdict column is left PENDING: only the owner writes USEFUL / NOT-USEFUL."
  ns_say "DRY-RUN: nothing was changed."
  exit 0
fi

ns_check "running as root" ns_is_root
ns_check "this is Linux (inside the distro)" ns_is_linux
if ns_is_halted; then
  add_row "-" "HALTED-NOT-RUN" "-" "-"
  ns_say "The host is HALTED ($NS_HALT exists). Nothing was submitted. Only the operator clears HALT."
  exit 3
fi
if ! unit_active; then
  add_row "-" "DAEMON-NOT-RUNNING" "-" "-"
  ns_say "$NS_UNIT is not active. Nothing was submitted. This script does not start the daemon."
  exit 4
fi
ns_load_all_env
ENGINE_STATUS=$(ns_engine_status)
if [ "$ENGINE_STATUS" != ROOTLESS ] || ! ns_image_matches_record; then
  add_row "-" "SANDBOX-NOT-READY" "-" "engine $ENGINE_STATUS"
  ns_say "The sandbox is not ready (engine $ENGINE_STATUS, or the image tag does not match the recorded id). Nothing was submitted."
  exit 5
fi
if ! ns_submit "$GOAL" "$REPO" "${SUBMIT_FLAGS[@]}"; then
  add_row "-" "SUBMIT-REFUSED" "-" "$NS_SUBMIT_OUT"
  ns_say "submit was refused: $NS_SUBMIT_OUT"
  exit 6
fi
ID="$NS_TASK_ID"
ns_say "submitted task $ID; waiting up to $WAIT_MIN minute(s)"
STATE=""
if ns_wait_task "$ID" $((WAIT_MIN * 60)) 30; then
  STATE="$NS_LAST_STATE"
else
  STATE="TIMED-OUT (last state $NS_LAST_STATE)"
  ns_say "timeout: asking for a cancel (it only removes a task that has not started)"
  ns_jarvis_py -m jarvis_platform cancel "$ID" 2>&1 || true
fi

REPORT="$REPORT_DIR/$TODAY-task-$ID.md"
VERIFY="NOT-RENDERED"
ensure_log
if ns_jarvis_py -m jarvis_platform.report "$ID" > "$REPORT" 2> "$REPORT.err"; then
  rc=0
  # Verify the root-owned copy the owner reads, not the jarvis-writable saved copy (review S6).
  ns_jarvis_py -m jarvis_platform.report "$ID" --verify --report "$REPORT" > "$REPORT.verify.txt" 2>&1 || rc=$?
  n=$(grep -c 'MISMATCH' "$REPORT.verify.txt" || true)
  if [ "$rc" -eq 0 ] && [ "$n" -eq 0 ]; then VERIFY=OK; else VERIFY="$n MISMATCH (exit $rc)"; fi
else
  REPORT="-"
fi
add_row "$ID" "$STATE" "$REPORT" "$VERIFY"
if [ "$STATE" = DONE ] && [ "$VERIFY" = OK ]; then exit 0; fi
exit 1
