#!/bin/bash
# lib.sh - shared helpers for the CONTRACT-B6-R1 section 7 guest step scripts (r2.3; aligned to built WP code 2026-12-11).
# Sourced by every step script. Runs as root (the host driver starts each script with sudo).
# Every command is recorded (command line, stdout, stderr, exit code) under $OUT; verdict lines
# go to stdout (streamed to the Windows controller) and to $OUT/verdicts.tsv.
# Verdict line format (one line per check):  VERDICT|<step>|<PASS|FAIL|NOT-RUN|RECORDED|UNVERIFIED>|<evidence>
# Written LF, no BOM. Never edit /etc/jarvis/HALT from here: the only HALT writers in this kit are
# v9-03-release.sh (Clone B, Decision 50) and its trap.
set -euo pipefail
umask 022
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME || true
KIT=/opt/b6r1proof
OUT=/var/log/b6r1proof
APP=/srv/jarvis/app
VPY=/srv/jarvis/venv/bin/python
HALT=/etc/jarvis/HALT
STATE=/srv/jarvis/state
STORE=/srv/jarvis/safety
ENROLL=$APP/deploy/cp0708/jarvis-safety-enroll
HELPER=$APP/deploy/cp0708/jarvis-safety-maintenance
PC="$KIT/proofclient.py"
SCRIPT=$(basename "${0%.sh}")
install -d -o root -g root -m 0700 "$OUT"
LOG="$OUT/$SCRIPT.log"
RECN=0
FAILED=0
REC_RC=0; REC_O=/dev/null; REC_E=/dev/null
[ "$(id -u)" = 0 ] || { echo "VERDICT|$SCRIPT|FAIL|guest step must run as root"; exit 1; }
printf '=== %s start %s args=[%s]\n' "$SCRIPT" "$(date -u +%FT%TZ)" "$*" >>"$LOG"

# rec CMD... : run CMD, never abort; record cmd/stdout/stderr/rc. Sets REC_RC, REC_O, REC_E.
rec() {
  RECN=$((RECN + 1))
  REC_O="$OUT/$SCRIPT.$RECN.out"; REC_E="$OUT/$SCRIPT.$RECN.err"
  printf -- '--- cmd[%d] %s: %s\n' "$RECN" "$(date -u +%FT%TZ)" "$(printf '%q ' "$@")" >>"$LOG"
  set +e; "$@" >"$REC_O" 2>"$REC_E"; REC_RC=$?; set -e
  { echo "--- rc[$RECN]=$REC_RC"; echo "--- stdout[$RECN]:"; cat "$REC_O"; echo "--- stderr[$RECN]:"; cat "$REC_E"; } >>"$LOG"
  # echo a short copy to the controller stream too (full bytes stay in $OUT)
  echo "  cmd[$RECN] rc=$REC_RC: $(printf '%q ' "$@" | cut -c1-300)"
  head -c 4000 "$REC_O" | sed 's/^/    | /'
  head -c 2000 "$REC_E" | sed 's/^/    ! /'
  return 0
}
# sh_rec 'shell text' : rec under bash -c (for pipelines and redirects)
sh_rec() { rec bash -c "set -o pipefail; $1"; }

verdict() { # verdict STEP STATUS evidence...
  local step=$1 st=$2; shift 2
  local ev; ev=$(printf '%s' "$*" | tr '\n|' ' /' | cut -c1-900)
  echo "VERDICT|$step|$st|$ev"
  printf '%s\t%s\t%s\t%s\n' "$(date -u +%FT%TZ)" "$step" "$st" "$ev" >>"$OUT/verdicts.tsv"
  [ "$st" != FAIL ] || FAILED=1
}
check() { # check STEP "evidence" CONDITION-COMMAND... -> PASS if the command succeeds
  local step=$1 ev=$2; shift 2
  if "$@"; then verdict "$step" PASS "$ev"; else verdict "$step" FAIL "$ev"; fi
}
out_has()  { grep -Fq -- "$1" "${2:-$REC_O}"; }
out_re()   { grep -Eq -- "$1" "${2:-$REC_O}"; }
both_has() { grep -Fq -- "$1" "$REC_O" "$REC_E"; }

# HALT identity (H0) helpers. H0 is recorded once by g01-stage2.sh.
halt_id() { stat -c '%U:%G %a %h %i %s %F' "$HALT" 2>/dev/null; sha256sum "$HALT" 2>/dev/null | cut -d' ' -f1; }
halt_matches_h0() { [ -f "$OUT/H0" ] && [ "$(halt_id)" = "$(cat "$OUT/H0")" ]; }
halt_guard() { # halt_guard STEP : every Clone A script ends with this
  if halt_matches_h0; then verdict "$1" PASS "HALT identity+sha256 == H0 ($(tr '\n' ' ' <"$OUT/H0"))"
  else verdict "$1" FAIL "HALT differs from H0: now=[$(halt_id | tr '\n' ' ')] H0=[$(tr '\n' ' ' <"$OUT/H0" 2>/dev/null)]"; fi
}
writer_pid() { systemctl show -p MainPID --value jarvis-state-writer.service; }
jarvis_uid() { id -u jarvis; }
state_uid() { id -u jarvis-state; }
state_gid() { getent group jarvis-state | cut -d: -f3; }
jctl_since() { journalctl --no-pager -o short-iso-precise --since "@$1" "${@:2}"; }

# Stage 6 preflight inside the A17 confinement (r2.1: -/var/lib/jarvis-interlock).
A17_RWP="/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups -/var/lib/jarvis-interlock"
# run_a17_unit EXTRA_RWP CMD... : CMD as jarvis in a transient unit with the A17 confinement. EXTRA_RWP '' = the
# unchanged A17 confinement; non-empty = a separate disposable variant (r5: A19a DAC negative control only).
run_a17_unit() {
  local extra=$1; shift
  rec systemd-run --wait --pipe --collect --quiet --uid=jarvis --gid=jarvis \
    -p NoNewPrivileges=yes -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes \
    -p "ReadWritePaths=$A17_RWP${extra:+ $extra}" \
    -p EnvironmentFile=/etc/jarvis/jarvis.env -p WorkingDirectory=/srv/jarvis/app \
    "$@"
}
run_a17_preflight() { run_a17_unit '' "$VPY" -B -m core.bootstrap preflight; }
# jcap STEP FILE SINCE UNIT : r5 (COUNCIL-b6r1-a14-apparmor-r2 condition 5) capture UNIT's journal since @SINCE into
# FILE and prove the capture worked: journalctl exit 0 AND a marker logged at the end of the window is readable back.
# Sets JCAP_OK=1 on success (verdict STEP PASS), else JCAP_OK=0 (verdict STEP FAIL). Never aborts the script.
JCAP_OK=0
jcap() {
  local step=$1 f=$2 since=$3 unit=$4 mk rc1 rc2
  mk="B6R1-JCAP-$1-$$-$RANDOM"
  logger -t b6r1proof "$mk" || true
  sleep 1
  set +e
  journalctl --no-pager -o short-iso-precise --since "@$since" -u "$unit" >"$f" 2>"$f.err"; rc1=$?
  journalctl --no-pager -o cat --since "@$since" -t b6r1proof 2>/dev/null | grep -Fqx -- "$mk"; rc2=$?
  set -e
  if [ "$rc1" = 0 ] && [ "$rc2" = 0 ]; then JCAP_OK=1; verdict "$step" PASS "journal capture ok: journalctl rc 0, window marker $mk read back ($(wc -l <"$f") lines)"
  else JCAP_OK=0; verdict "$step" FAIL "journal capture failed: journalctl rc=$rc1, marker read-back rc=$rc2, $(head -c 200 "$f.err" | tr '\n' ' ')"; fi
}
# Writer journal message text only (no timestamp/host/unit prefix), for full-line regex checks of the
# STATE-WRITER-TRIP / STATE-WRITER-SWEEP formats (c5799d9 core/state_writer.py:741-744, 915-917; RESULT-B "Journal formats").
wj_since() { journalctl --no-pager -o cat --since "@$1" -u jarvis-state-writer.service; }
SWEEP_CG='0::/system.slice/jarvis-reconciliation-sweep.service'
blocker_count() { awk '/^BLOCKERS:/{b=1;next} b&&/^  - /{n++} b&&/^$/{if(n)b=0} END{print n+0}' "$REC_O"; }
fail_marks() { grep -c '^  \[FAIL\]' "$REC_O" || true; }
# check_goready STEP : the A17 GO-READY shape (exit 1, exactly the HALT blocker)
check_goready() {
  local s=$1 ok=1 why=""
  [ "$REC_RC" = 1 ] || { ok=0; why+="rc=$REC_RC; "; }
  out_re '^halted:[[:space:]]+True$' || { ok=0; why+="no halted True; "; }
  out_has 'safety binding verified: True' || { ok=0; why+="binding not verified; "; }
  out_has 'restart block: PRESENT (service enforcement unverified)' || { ok=0; why+="restart block line; "; }
  out_has 'codex dispatch: DISABLED (every Codex dispatch path refuses)' || { ok=0; why+="codex line missing; "; }
  [ "$(fail_marks)" = 0 ] || { ok=0; why+="FAIL marks=$(fail_marks); "; }
  for c in scope_guard_os_enforced kill_switch_os_enforced audit_chain_intact executable_identity_bound; do
    out_re "^  \[ok  \] $c = True$" || { ok=0; why+="$c not ok; "; }
  done
  [ "$(blocker_count)" = 1 ] || { ok=0; why+="blockers=$(blocker_count); "; }
  out_has '  - kill switch halted: halt file present: /etc/jarvis/HALT; halt file present: /etc/jarvis/HALT' || { ok=0; why+="HALT blocker text; "; }
  if [ $ok = 1 ]; then verdict "$s" PASS "GO-READY shape (rc 1, one HALT blocker, all checks ok)"; else verdict "$s" FAIL "not GO-READY: $why"; fi
}
check_go() { # V9-4: exit 0, all ok, no blockers
  local s=$1 ok=1 why=""
  [ "$REC_RC" = 0 ] || { ok=0; why+="rc=$REC_RC; "; }
  out_has 'Preflight passed. All known protected paths passed writability checks.' || { ok=0; why+="no pass line; "; }
  [ "$(fail_marks)" = 0 ] || { ok=0; why+="FAIL marks; "; }
  out_has 'BLOCKERS:' && { ok=0; why+="blockers present; "; }
  if [ $ok = 1 ]; then verdict "$s" PASS "preflight GO (rc 0, every check ok, no blockers)"; else verdict "$s" FAIL "not GO: $why"; fi
}
# state DB snapshot (A19d / A20b / V9-5): sha256 of state + safety DB files, as root, no SQLite open.
db_hashes() { find "$STATE" "$STORE" -maxdepth 1 -type f -name '*.db*' -print0 | sort -z | xargs -0 -r sha256sum; }
# heartbeat rows read as jarvis-state (umask 077 so a sidecar it might create keeps 0600)
hb_snapshot() { runuser -u jarvis-state -- bash -c 'umask 077; exec /usr/bin/python3 -I -B "$0"' "$KIT/hbstate.py"; }
finish() {
  printf '=== %s end %s failed=%s\n' "$SCRIPT" "$(date -u +%FT%TZ)" "$FAILED" >>"$LOG"
  [ "$FAILED" = 0 ] && echo "STEPGROUP|$SCRIPT|OK" || echo "STEPGROUP|$SCRIPT|FAILED"
  exit "$FAILED"
}
