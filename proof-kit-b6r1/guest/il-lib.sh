#!/bin/bash
# il-lib.sh - interlock v2 proof helpers (COUNCIL-b6r1-interlock-v2-r1, Conditions 1-6). Sourced AFTER lib.sh by
# g27i-interlock.sh (Clone A A27i, diag rehearsal), v9-01i-interlock.sh (V9-1) and v9-03-release.sh (V9-3-interlock,
# V9-8). Written LF, no BOM. This file never removes or replaces /etc/jarvis/HALT or /etc/jarvis/RESTART_BLOCK (the
# only HALT removal in the kit stays in v9-03-release.sh under its trap); it passes the Clone A HALT lint.
# Evidence rules (ruling Condition 6): every observation is captured BEFORE any reset-failed; evidence comes from
# cursor-bounded journal captures (start + end window markers read back, journalctl rc 0), live manager/job state and
# files - never from post-exit ExecMainPID/InvocationID, timestamp-only windows or a failed journal query.

# ------------------------------------------------------------------ ALIGN-TO-CODE (one place; see ilj.py PATTERNS)
IL_RB=/usr/local/libexec/jarvis-restart-block-check
IL_DC=/usr/local/libexec/jarvis-death-check
IL_UNITDIR=/etc/systemd/system
IL_ALERT_T="$IL_UNITDIR/jarvis-halt-alert@.service"
IL_DROPIN_NAME=10-cp0708-interlock.conf
IL_RECDIR=/var/lib/jarvis-interlock
IL_REC="$IL_RECDIR/last-invocation"
IL_MARKDIR=/var/lib/jarvis-clean-exit
IL_TRANSPORT=/etc/jarvis/alert-transport
IL_LOCK="$IL_RECDIR/.lock"   # the code's record-directory lock (jarvis-death-check LOCK; LOCK_TIMEOUT 10 s)
IL_REPLAY="$IL_DC --replay"   # operator replay of unfinished legs by incident ID (= the failed invocation ID)
IL_KEEP_RE='^(last-invocation|\.lock|\.handler\.lock)$'   # record-dir entries the code accepts (record_residue); all else is residue
RB=/etc/jarvis/RESTART_BLOCK
PLAT=jarvis-platform.service
PLAT_H=jarvis-halt-alert@jarvis-platform.service.service
PLAT_DDIR="$IL_UNITDIR/$PLAT.d"
# Proof-only inert probe: a drop-in on the guarded unit itself (the code binds the helpers and the alert instance to
# the literal unit jarvis-platform.service, Condition 1). Removed at A27i-9; never on Clone B.
PROBE_DROPIN="$PLAT_DDIR/20-b6r1-probe.conf"
PROBE_MODE=/run/b6r1-probe-mode
PROBE_EXEC="/srv/jarvis/venv/bin/python -B $KIT/probe_daemon.py --mode-file $PROBE_MODE"
# r13 (COUNCIL-b6r1-interlock-v2-r2 Condition 4): reviewed, hash-pinned admission-only fixture (admission rows only,
# Clone A / diag only; outside the production install set) and its fixed root-private flag-observation anchor.
IL_FIXTURE="$KIT/jarvis-death-check-admit-fixture"
IL_ANCHOR=/var/lib/b6r1-proof-anchor
IL_PRE_FIX="ExecStartPre=+$IL_FIXTURE"
# Source files (repo-relative under 01-CORE-ENGINE) -> installed path, owner:group mode. Stage 9i (ruling Condition 5).
IL_FILES=(
  "MAINT|/usr/local/libexec/jarvis-safety-maintenance|root:root|755"
  "deploy/cp0708/jarvis-restart-block-check|$IL_RB|root:root|755"
  "deploy/cp0708/jarvis-death-check|$IL_DC|root:root|755"
  "deploy/cp0708/jarvis-halt-alert@.service|$IL_ALERT_T|root:root|644"
  "deploy/cp0708/$IL_DROPIN_NAME|$PLAT_DDIR/$IL_DROPIN_NAME|root:root|644"
)
# Exact drop-in lines that must appear, in this order, after the unit's HALT line (ruling Condition 1).
IL_PRE_RB="ExecStartPre=+$IL_RB"
IL_PRE_DC="ExecStartPre=+$IL_DC"
IL_POST_DC="ExecStopPost=+$IL_DC --post-stop"
# Environment names reserved by the interlock or usable for loader/interpreter injection (Condition 1): none may be
# assigned in either environment file of the platform unit.
IL_ENV_FORBIDDEN='^[[:space:]]*(export[[:space:]]+)?(JARVIS_CLEAN_EXIT_DIR|MONITOR_[A-Z_]*|INVOCATION_ID|SERVICE_RESULT|EXIT_CODE|EXIT_STATUS|LD_[A-Z_]*|PYTHON[A-Z_]*|GLIBC_TUNABLES|GCONV_PATH|LOCPATH|NLSPATH|BASH_ENV|MALLOC_[A-Z_]*)[[:space:]]*='
ILJ="/usr/bin/python3 -I -B $KIT/ilj.py"
ILFIX="/usr/bin/python3 -I -B $KIT/ilfix.py"
UP=/home/jarvisadmin/b6r1
IL_REVIEWED="$UP/interlock.reviewed.sha256"   # sent by the driver (-ReviewedInterlockSums); sha256sum format

# ------------------------------------------------------------------ small facts
il_boot() { tr -d '-' </proc/sys/kernel/random/boot_id; }          # journal _BOOT_ID form
il_bootu() { tr -d '\n' </proc/sys/kernel/random/boot_id; }        # record/marker boot_id form (UUID)
rb_sha() { sha256sum "$RB" 2>/dev/null | cut -d' ' -f1; }
rb_id() { stat -c '%U:%G %a %h %i %s %F' "$RB" 2>/dev/null; rb_sha; }
il_r0_record() { [ -f "$OUT/IL-R0" ] || rb_id >"$OUT/IL-R0"; }
rb_matches_r0() { [ -f "$OUT/IL-R0" ] && [ "$(rb_id)" = "$(cat "$OUT/IL-R0")" ]; }
il_rand() { head -c8 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
il_nonce() { head -c16 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

# il_flags STEP : HALT identity == H0 (lib.sh) and RESTART_BLOCK identity == IL-R0, as verdicts (every step)
il_flags() {
  halt_guard "$1-HALT"
  if rb_matches_r0; then verdict "$1-RB" PASS "RESTART_BLOCK identity+sha256 == IL-R0 ($(tr '\n' ' ' <"$OUT/IL-R0"))"
  else verdict "$1-RB" FAIL "RESTART_BLOCK differs from IL-R0: now=[$(rb_id | tr '\n' ' ')] R0=[$(tr '\n' ' ' <"$OUT/IL-R0" 2>/dev/null)]"; fi
}

# il_inventory NAME : r13 (COUNCIL-b6r1-interlock-v2-r2 Condition 2) no-follow inventory of the root record dir and the
# marker dir as JSON ($OUT/IL-inv-NAME.json, ilj.py inv-scan: parent identity/custody, every entry incl. regular-file
# sha256 and ACL names, the two lock names separately; any scan/stat/xattr/hash failure is recorded as an error), plus
# the human-readable listing $OUT/IL-inv-NAME.txt. Never reads through a symlink.
il_inventory() {
  $ILJ inv-scan "$OUT/IL-inv-$1.json" "$IL_RECDIR" "$IL_MARKDIR" >"$OUT/IL-inv-$1.scan" 2>&1 || true
  [ ! -f /root/jarvis-il/inventory.py ] || /usr/bin/python3 -I -B /root/jarvis-il/inventory.py snap "$OUT/IL-inv-$1.rb.json" >"$OUT/IL-inv-$1.rb.scan" 2>&1 || true
  il_inventory_txt "$1"
}
# il_inv_compare STEP A B : unchanged-inventory proof between two captures (Condition 2): locks by the lazy-lock rule,
# every other record/marker entry exact, parents by identity+custody (size/times excluded); a failed scan FAILs.
il_inv_compare() {
  local s=$1 tag name st ev n=0
  $ILJ inv-compare "$OUT/IL-inv-$2.json" "$OUT/IL-inv-$3.json" "$IL_RECDIR" >"$OUT/IL-inv-$2-vs-$3.cmp" 2>&1 || true
  while IFS='|' read -r tag name st ev; do [ "$tag" = CHECK ] || continue; n=$((n + 1)); verdict "$s-inv-$name" "$st" "$ev"; done <"$OUT/IL-inv-$2-vs-$3.cmp"
  [ "$n" -gt 0 ] || verdict "$s-inv" FAIL "inventory comparison produced no result ($(head -c 200 "$OUT/IL-inv-$2-vs-$3.cmp" | tr '\n' ' '))"
  if [ -f "$OUT/IL-inv-$2.rb.json" ] && [ -f "$OUT/IL-inv-$3.rb.json" ]; then   # the runbook's own tool, same rule
    set +e; /usr/bin/python3 -I -B /root/jarvis-il/inventory.py compare "$OUT/IL-inv-$2.rb.json" "$OUT/IL-inv-$3.rb.json" >"$OUT/IL-inv-$2-vs-$3.rb.cmp" 2>&1; n=$?; set -e
    check "$s-inv-runbook-tool" "runbook inventory tool compare exit $n (expect 0; lock census in IL-inv-$2-vs-$3.rb.cmp)" test "$n" = 0
  fi
}
il_inventory_txt() {
  local f="$OUT/IL-inv-$1.txt" d
  {
    for d in "$IL_RECDIR" "$IL_MARKDIR"; do
      echo "## $d"
      if [ -e "$d" ] || [ -L "$d" ]; then
        find -P "$d" -xdev -printf '%y %u:%g %m %n %s %i %p\n' 2>&1 | sort -k7 || true
        find -P "$d" -xdev -type f -print0 2>/dev/null | sort -z | xargs -0 -r sha256sum || true
        getfacl -P -R -s -p "$d" 2>/dev/null | sed 's/^/acl /' || true
      else echo "absent"; fi
    done
  } >"$f" 2>&1
}

il_markdir_empty() { [ -d "$IL_MARKDIR" ] && [ ! -L "$IL_MARKDIR" ] && [ -z "$(ls -A "$IL_MARKDIR" 2>/dev/null)" ]; }

# ------------------------------------------------------------------ cursor-bounded journal windows
# il_mark MSG : log MSG under tag b6r1proof and wait (bounded 15 s) until it is readable back; sets IL_CUR to its
# cursor. Returns 1 (IL_CUR empty) if the marker cannot be read back: the window is then invalid.
IL_CUR=
il_mark() {
  local msg=$1 i f="$OUT/IL-mark.$$.json"
  IL_CUR=
  logger -t b6r1proof -- "$msg" || return 1
  for i in $(seq 1 15); do
    if journalctl --no-pager -o json -t b6r1proof -n 200 >"$f" 2>/dev/null; then
      IL_CUR=$($ILJ cursor-of "$f" "$msg" 2>/dev/null) || IL_CUR=
      case "$IL_CUR" in s=*) rm -f -- "$f"; return 0 ;; *) IL_CUR= ;; esac
    fi
    sleep 1
  done
  rm -f -- "$f"
  return 1
}
# il_open STEP : open a window. Sets IL_WS (start marker), IL_WC (start cursor), IL_WB (boot id); saves them to
# $OUT/STEP.window so a later boot can capture the same window (reboot/reset cases). Verdict on failure.
il_open() {
  IL_WS="B6R1-IL-OPEN-$1-$$-$(il_rand)"; IL_WB=$(il_boot)
  if il_mark "$IL_WS"; then
    IL_WC=$IL_CUR
    printf '%s\n%s\n%s\n%s\n' "$IL_WS" "$IL_WC" "$IL_WB" "$(il_bootu)" >"$OUT/$1.window"
    verdict "$1-window" RECORDED "boot $IL_WB cursor $IL_WC start marker $IL_WS"; return 0
  fi
  IL_WC=; verdict "$1-window" FAIL "start marker $IL_WS not readable back: window invalid"; return 1
}
# il_reopen STEP : restore a window saved by il_open (after a reboot); IL_WB keeps the ORIGINAL boot id.
il_reopen() {
  if [ -f "$OUT/$1.window" ]; then
    IL_WS=$(sed -n 1p "$OUT/$1.window"); IL_WC=$(sed -n 2p "$OUT/$1.window"); IL_WB=$(sed -n 3p "$OUT/$1.window"); IL_WBU=$(sed -n 4p "$OUT/$1.window")
    verdict "$1-window-reopen" RECORDED "boot then $IL_WB, now $(il_boot); cursor $IL_WC"; return 0
  fi
  IL_WC=; verdict "$1-window-reopen" FAIL "no saved window $OUT/$1.window"; return 1
}
# il_capture STEP FILE : end marker (read back), then journalctl -o json --cursor=<start> > FILE. Sets IL_WE.
# PASS only if journalctl exits 0 and both markers are present; the judge re-checks both markers in FILE.
il_capture() {
  local step=$1 f=$2 rc
  IL_WE="B6R1-IL-CLOSE-$1-$$-$(il_rand)"
  if [ -z "${IL_WC:-}" ]; then verdict "$step-capture" FAIL "no valid window start"; : >"$f"; return 1; fi
  if ! il_mark "$IL_WE"; then verdict "$step-capture" FAIL "end marker $IL_WE not readable back"; : >"$f"; return 1; fi
  set +e; journalctl --no-pager -o json --cursor="$IL_WC" >"$f" 2>"$f.err"; rc=$?; set -e
  if [ "$rc" = 0 ] && grep -Fq "\"$IL_WS\"" "$f" && grep -Fq "\"$IL_WE\"" "$f"; then
    verdict "$step-capture" PASS "cursor-bounded capture rc 0, start+end markers present ($(wc -l <"$f") entries) -> $(basename "$f")"; return 0
  fi
  verdict "$step-capture" FAIL "capture rc=$rc start=$(grep -Fc "\"$IL_WS\"" "$f" || true) end=$(grep -Fc "\"$IL_WE\"" "$f" || true) $(head -c 200 "$f.err" | tr '\n' ' ')"
  return 1
}
# il_wait STEP DEADLINE_S ILJ-READY-ARGS... : poll (1 s) a cursor-bounded capture until `ilj.py ready` says READY or
# the deadline passes. PASS/FAIL verdict; never aborts.
il_wait() {
  local step=$1 dl=$2 t0 why="" f="$OUT/$1.wait.json"; shift 2
  t0=$(date +%s)
  while :; do
    if journalctl --no-pager -o json --cursor="$IL_WC" >"$f" 2>/dev/null; then
      why=$($ILJ ready "$f" "$@" 2>&1) && { verdict "$step-wait" PASS "$why after $(( $(date +%s) - t0 )) s (deadline $dl s)"; return 0; }
    else why="journalctl failed"; fi
    [ $(( $(date +%s) - t0 )) -lt "$dl" ] || break
    sleep 1
  done
  verdict "$step-wait" FAIL "bounded wait expired after $dl s: $why"
  return 1
}
# il_judge STEP FILE ILJ-JUDGE-ARGS... : run the judge; every CHECK line becomes verdict STEP-<name>. A judge crash
# or empty output is a FAIL. Sets IL_INV to the window's single invocation id (or None).
IL_INV=None
il_judge() {
  local step=$1 f=$2 jf="$2.judge" rc tag name st ev n=0; shift 2
  set +e; $ILJ judge "$f" --mark-start="$IL_WS" --mark-end="$IL_WE" --boot="$IL_WB" --summary-out="$f.summary.json" "$@" >"$jf" 2>"$jf.err"; rc=$?; set -e
  IL_INV=None
  while IFS='|' read -r tag name st ev; do
    case "$tag" in
      CHECK) n=$((n + 1)); verdict "$step-$name" "$st" "$ev" ;;
      INV) IL_INV=$name ;;
    esac
  done <"$jf"
  if [ "$rc" != 0 ] || [ "$n" = 0 ]; then verdict "$step-judge" FAIL "judge rc=$rc checks=$n $(head -c 300 "$jf.err" | tr '\n' ' ')"; fi
  return 0
}
# il_live STEP UNIT : live manager state of UNIT (BEFORE reset-failed) and no pending job.
il_live() {
  rec systemctl show -p ActiveState -p SubState -p Result -p NRestarts "$2"
  cp "$REC_O" "$OUT/$1.live.txt"
  verdict "$1-live" RECORDED "$2: $(tr '\n' ' ' <"$REC_O")"
  rec systemctl list-jobs --no-legend --no-pager
  cp "$REC_O" "$OUT/$1.jobs.txt"
  check "$1-no-jobs" "no pending systemd job for a jarvis or b6r1 unit ($(wc -l <"$REC_O") jobs total)" \
    bash -c "! grep -Eq '(jarvis-|b6r1-)' '$REC_O'"
}
# il_reset STEP UNITS... : only after capture + judge + live state.
il_reset() { local s=$1 u; shift; for u in "$@"; do rec systemctl reset-failed "$u"; done; verdict "$s-reset" RECORDED "reset-failed after capture: $*"; }

# ------------------------------------------------------------------ authenticated writer status (CQ-4 shape)
# il_status STEP : SAFETY_STATUS over control.sock as jarvis; the reply must carry exactly one SCM_CREDENTIALS record
# == the live writer MainPID with uid/gid jarvis-state. Sets IL_SW (db switch), IL_WT (witness state), IL_WL
# (writer_latched), IL_WP (writer pid).
il_status() {
  local J="/usr/bin/python3 -I -B $KIT/helpers.py jget" cr
  rec sudo -u jarvis /usr/bin/python3 -I -B "$PC" call --sock control --verb SAFETY_STATUS --args "{\"nonce\":\"$(il_nonce)\"}"
  cp "$REC_O" "$OUT/$1.status.json"
  IL_WP=$(writer_pid)
  cr=$($J "$OUT/$1.status.json" 'd["creds"]' 2>/dev/null || echo NONE)
  check "$1-auth" "reply creds $cr == one record pid=$IL_WP (live MainPID) uid/gid jarvis-state" \
    test "$cr" = "[{\"gid\": $(state_gid), \"pid\": $IL_WP, \"uid\": $(state_uid)}]"
  IL_SW=$($J "$OUT/$1.status.json" 'd["reply"]["result"]["db"]["switch"]' 2>/dev/null | tr -d '"' || echo NONE)
  IL_WT=$($J "$OUT/$1.status.json" 'd["reply"]["result"]["witness"]["state"]' 2>/dev/null | tr -d '"' || echo NONE)
  IL_WL=$($J "$OUT/$1.status.json" 'd["reply"]["result"]["writer_latched"]' 2>/dev/null || echo NONE)
  verdict "$1-state" RECORDED "db.switch=$IL_SW witness.state=$IL_WT writer_latched=$IL_WL writer pid=$IL_WP"
}
# il_tripped STEP : authenticated DB/witness read-back after a persisted TRIP
il_tripped() {
  il_status "$1"
  check "$1-tripped" "authenticated read-back: db.switch=$IL_SW witness.state=$IL_WT (expect TRIPPED/TRIPPED)" \
    bash -c "[ '$IL_SW' = TRIPPED ] && [ '$IL_WT' = TRIPPED ]"
}

# ------------------------------------------------------------------ Stage 9i install / Stage 12 uninstall
# il_require_quiescent STEP : platform inactive or failed, no pending jarvis job, no running alert instance.
il_require_quiescent() {
  local ok=1 u a
  a=$(systemctl show -p ActiveState --value "$PLAT" 2>/dev/null || echo unknown)
  case "$a" in inactive|failed) ;; *) ok=0 ;; esac
  systemctl list-jobs --no-legend --no-pager 2>/dev/null | grep -Eq '(jarvis-|b6r1-)' && ok=0
  for u in $(systemctl list-units --all --plain --no-legend --full -- 'jarvis-halt-alert@*' 2>/dev/null | awk '{print $1}'); do
    a=$(systemctl show -p ActiveState --value "$u" 2>/dev/null || echo unknown)
    case "$a" in inactive|failed) ;; *) ok=0 ;; esac
  done
  check "$1-quiescent" "platform and alert instances inactive or failed, no pending jarvis job" test "$ok" = 1
}
# il_no_symlink_path PATH : PATH and every parent are not symlinks
il_no_symlink_path() { local p=$1; while [ "$p" != / ] && [ -n "$p" ]; do [ -L "$p" ] && return 1; p=$(dirname "$p"); done; return 0; }
# il_reviewed REL : reviewed sha256 for REL from the review record sent by the driver (empty if absent)
il_reviewed() { awk -v r="$1" '$2==r || $2==("01-CORE-ENGINE/" r) {print $1}' "$IL_REVIEWED" 2>/dev/null | head -1; }
# il_order_ok CATFILE PRE_LIST : the effective ExecStartPre lines (systemctl cat order) equal PRE_LIST (lines separated
# by '|', 'HALT' = the unit's HALT line) and ExecStopPost is exactly the reviewed post-stop line. Pure text check.
il_order_ok() {
  awk -v want="$2" -v post="$IL_POST_DC" '
    /^ExecStartPre=/ { if ($0 == "ExecStartPre=") { np = 0 } else { pre[++np] = $0 } }
    /^ExecStopPost=/ { if ($0 == "ExecStopPost=") { ns = 0 } else { sp[++ns] = $0 } }
    END {
      n = split(want, w, "|"); ok = (np == n && ns == 1 && sp[1] == post)
      for (i = 1; i <= n && ok; i++) {
        if (w[i] == "HALT") ok = (index(pre[i], "ExecStartPre=/bin/sh -c '\''if test -f /etc/jarvis/HALT; then ") == 1)
        else ok = (pre[i] == w[i])
      }
      exit ok ? 0 : 1 }' "$1"
}

# il_block NAME START_ERE OUT [MARK_ERE] : extract, verbatim, the first ```bash block after the first line matching
# START_ERE (r13: the first such block containing a line matching MARK_ERE, when given) in
# the commit's runbook ($UP/HARDWARE_RUNBOOK.md, H3-hashed payload) into OUT. It must be a "( set -euo pipefail ... )"
# subshell block. A runtime HALT lint (the Clone A rule) refuses any block line that would remove, rename, move or
# truncate HALT. Returns 1 (FAIL verdict) on any mismatch; nothing is run then.
il_block() {
  local s=$1 re=$2 out=$3 mark=${4:-.} bad
  RE="$re" MK="$mark" awk 'BEGIN { re = ENVIRON["RE"]; mk = ENVIRON["MK"] }
    f == 0 && $0 ~ re { f = 1; next }
    f == 1 && $0 == "```bash" { f = 2; n = 0; hit = 0; next }
    f == 2 && $0 == "```" { if (hit) { for (i = 1; i <= n; i++) print b[i]; exit } f = 1; next }
    f == 2 { b[++n] = $0; if ($0 ~ mk) hit = 1 }' "$UP/HARDWARE_RUNBOOK.md" >"$out" 2>/dev/null || true
  if [ "$(head -1 "$out" 2>/dev/null)" != "( set -euo pipefail" ] || [ "$(tail -1 "$out" 2>/dev/null)" != ")" ]; then
    verdict "$s-block" FAIL "runbook block after /$re/ not found or not a '( set -euo pipefail ... )' block"; return 1; fi
  local word=HALT   # the flag word; kept off the pattern line so this file passes the static lint itself
  bad=$(grep -vE '^[[:space:]]*#' "$out" | grep -F "$word" | grep -E '(\brm\b|\bmv\b|\bunlink\b|\brename\b|\btruncate\b|\bshred\b|os\.remove|os\.unlink|os\.replace|os\.rename|>[[:space:]]*"?/etc/jarvis/)' || true)
  if [ -n "$bad" ]; then verdict "$s-block-lint" FAIL "runbook block touches HALT: $(printf '%s' "$bad" | head -3 | tr '\n' ' ')"; return 1; fi
  verdict "$s-block" RECORDED "runbook block after /$re/: $(wc -l <"$out") lines, sha256 $(sha256sum "$out" | cut -d' ' -f1); runbook sha256 $(sha256sum "$UP/HARDWARE_RUNBOOK.md" | cut -d' ' -f1); HALT lint PASS"
}
# il_install STEP : runbook Stage 9i (Condition 5 "install only the exact reviewed bytes ..."), VERBATIM from the
# commit's runbook with its four REPLACE_WITH_REVIEWED_SHA256 lines filled from the interlock review record (the only
# edit; recorded), run as root under verified HALT + RESTART_BLOCK. Then the kit's own independent checks: installed
# custody and hashes, merged configuration (systemctl cat order), alert-instance confinement, env files, flags.
il_install() {
  local s=$1 ok=1 e rel dst og md want blk="$OUT/$1.stage9i.sh" n var
  il_r0_record
  il_flags "$s-pre"
  check "$s-review-record" "interlock review record present ($IL_REVIEWED, $(wc -l <"$IL_REVIEWED" 2>/dev/null || echo 0) lines)" test -s "$IL_REVIEWED"
  check "$s-no-probe" "no proof-only probe drop-in present" bash -c "[ ! -e '$PROBE_DROPIN' ] && [ ! -L '$PROBE_DROPIN' ]"
  # r13: the runbook's Condition 2 inventory tool (written once as root; Stage 13 test 1 and unchanged-inventory checks)
  if il_block "$s-invtool" '^## STAGE 9i ' "$OUT/$s.invtool.sh" 'inventory\.py written'; then
    rec bash "$OUT/$s.invtool.sh"
    check "$s-invtool" "runbook Condition 2 inventory tool written (rc=$REC_RC)" bash -c "[ $REC_RC = 0 ] && [ -f /root/jarvis-il/inventory.py ]"
  fi
  il_block "$s" '^## STAGE 9i ' "$blk" '^SHA_RBC=REPLACE_WITH_REVIEWED_SHA256$' || ok=0
  for e in "deploy/cp0708/jarvis-restart-block-check|SHA_RBC" "deploy/cp0708/jarvis-death-check|SHA_DC" \
           "deploy/cp0708/jarvis-halt-alert@.service|SHA_ALERT" "deploy/cp0708/10-cp0708-interlock.conf|SHA_DROPIN"; do
    rel=${e%%|*}; var=${e##*|}; want=$(il_reviewed "$rel")
    n=$(grep -cx "$var=REPLACE_WITH_REVIEWED_SHA256" "$blk" || true)
    if [[ "$want" =~ ^[0-9a-f]{64}$ ]] && [ "$n" = 1 ]; then sed -i "s/^$var=REPLACE_WITH_REVIEWED_SHA256\$/$var=$want/" "$blk"
    else ok=0; verdict "$s-fill-$var" FAIL "cannot fill $var (reviewed '$want', placeholder lines $n)"; fi
  done
  check "$s-filled" "every reviewed SHA-256 placeholder filled exactly once from the review record" bash -c "! grep -q REPLACE_WITH '$blk'"
  if [ "$FAILED" != 0 ] || [ "$ok" != 1 ]; then verdict "$s" FAIL "STOP: Stage 9i not run (preconditions)"; return 1; fi
  verdict "$s-block-filled" RECORDED "filled Stage 9i block sha256 $(sha256sum "$blk" | cut -d' ' -f1)"
  rec bash "$blk"
  cp "$REC_O" "$OUT/$s.stage9i.out"; cp "$REC_E" "$OUT/$s.stage9i.err"
  check "$s-stage9i" "runbook Stage 9i block rc=$REC_RC, last line 'OK: Stage 9i interlock installed under HALT and RESTART_BLOCK; nothing enabled or started' ($(tail -c 200 "$REC_E" | tr '\n' ' '))" \
    bash -c "[ $REC_RC = 0 ] && [ \"\$(tail -1 '$REC_O')\" = 'OK: Stage 9i interlock installed under HALT and RESTART_BLOCK; nothing enabled or started' ]"
  [ "$REC_RC" = 0 ] || { verdict "$s" FAIL "STOP: Stage 9i block failed; partial installation stays for evidence (runbook: Stage 12 uninstall with IN_STAGE12=no)"; il_flags "$s-post"; return 1; }
  for e in "${IL_FILES[@]}"; do IFS='|' read -r rel dst og md <<<"$e"
    if [ "$rel" = MAINT ]; then want=$(sed -n 's/^SHA_MAINT=//p' "$blk"); else want=$(il_reviewed "$rel"); fi
    check "$s-inst-$(basename "$dst")" "$dst $og $md nlink 1 regular, sha256 == reviewed ($want)" \
      bash -c "[ -f '$dst' ] && [ ! -L '$dst' ] && [ \"\$(stat -c '%U:%G %a %h' '$dst')\" = '$og $md 1' ] && [ \"\$(sha256sum '$dst' | cut -d' ' -f1)\" = '$want' ]"
    il_no_symlink_path "$dst" || verdict "$s-path-$(basename "$dst")" FAIL "symlink in the path of $dst"
  done
  check "$s-markdir" "$IL_MARKDIR jarvis:jarvis 700 directory, empty" \
    bash -c "[ -d '$IL_MARKDIR' ] && [ ! -L '$IL_MARKDIR' ] && [ \"\$(stat -c '%U:%G %a' '$IL_MARKDIR')\" = 'jarvis:jarvis 700' ] && [ -z \"\$(ls -A '$IL_MARKDIR')\" ]"
  check "$s-recdir" "$IL_RECDIR root:root 700 directory, empty (no release record)" \
    bash -c "[ -d '$IL_RECDIR' ] && [ ! -L '$IL_RECDIR' ] && [ \"\$(stat -c '%U:%G %a' '$IL_RECDIR')\" = 'root:root 700' ] && [ -z \"\$(ls -A '$IL_RECDIR')\" ]"
  il_effective "$s"
  il_require_quiescent "$s-post"
  il_inventory "$s-installed"
  il_flags "$s-post"
  [ "$FAILED" = 0 ] && [ "$ok" = 1 ]
}
# il_effective STEP : merged configuration of the platform unit and the alert instance (Condition 1).
il_effective() {
  local s=$1 want_r ef
  rec systemd-analyze verify "$PLAT" "$PLAT_H"
  grep -i -E 'jarvis|cp0708' "$REC_E" >"$OUT/$s-verify-jarvis-lines.txt" || true
  check "$s-analyze" "systemd-analyze verify rc=$REC_RC, no warning naming a jarvis unit" bash -c "[ $REC_RC = 0 ] && ! test -s '$OUT/$s-verify-jarvis-lines.txt'"
  rec systemctl cat "$PLAT"; cp "$REC_O" "$OUT/$s.platform.cat"
  check "$s-order" "effective ExecStartPre: unit HALT line, then '$IL_PRE_RB', then '$IL_PRE_DC'; ExecStopPost exactly '$IL_POST_DC'" \
    il_order_ok "$OUT/$s.platform.cat" "HALT|$IL_PRE_RB|$IL_PRE_DC"
  rec systemctl show -p OnFailure -p Restart -p DropInPaths -p EnvironmentFiles -p Environment -p ReadWritePaths -p ExecStartPre -p ExecStopPost "$PLAT"
  cp "$REC_O" "$OUT/$s.platform.show"
  check "$s-onfailure" "OnFailure=$PLAT_H" grep -qx "OnFailure=$PLAT_H" "$OUT/$s.platform.show"
  check "$s-dropins" "DropInPaths exactly the reviewed drop-in" grep -qx "DropInPaths=$PLAT_DDIR/$IL_DROPIN_NAME" "$OUT/$s.platform.show"
  want_r=$(sed -n 's/^Restart=//p' "$PLAT_DDIR/$IL_DROPIN_NAME" | tail -1)
  verdict "$s-restart" RECORDED "effective $(grep '^Restart=' "$OUT/$s.platform.show"); drop-in sets '${want_r:-<unset>}' (Q-12 owner decision governs)"
  [ -z "$want_r" ] || check "$s-restart-eq" "effective Restart == drop-in Restart=$want_r" grep -qx "Restart=$want_r" "$OUT/$s.platform.show"
  for ef in /etc/jarvis/jarvis.env /etc/jarvis/jarvis-platform.env; do
    if [ -e "$ef" ] || [ -L "$ef" ]; then
      check "$s-env-$(basename "$ef")" "$ef: regular, root-owned, not group/other-writable, no reserved/injection assignment" \
        bash -c "[ -f '$ef' ] && [ ! -L '$ef' ] && [ \"\$(stat -c '%u' '$ef')\" = 0 ] && [ \$(( 0\$(stat -c '%a' '$ef') & 022 )) = 0 ] && ! grep -Eq '$IL_ENV_FORBIDDEN' '$ef'"
    else verdict "$s-env-$(basename "$ef")" RECORDED "$ef absent"; fi
  done
  rec systemctl cat "$PLAT_H"; cp "$REC_O" "$OUT/$s.alert.cat"
  il_alert_props "$s"
}
# il_alert_props STEP : r13 (COUNCIL-b6r1-interlock-v2-r2 Condition 1) effective alert-instance properties: ProtectSystem
# no, ReadWritePaths empty (no mount boundary for the protected pins), the ruled hardening present, no drop-in, and no
# writer activation dependency of any kind.
il_alert_props() {
  local s=$1 f="$OUT/$1.alert.show" k
  rec systemctl show -p DropInPaths -p ExecStart -p User -p Type -p TimeoutStartUSec -p WorkingDirectory -p UMask \
    -p NoNewPrivileges -p RestrictAddressFamilies -p ProtectSystem -p ReadWritePaths -p ReadOnlyPaths -p InaccessiblePaths \
    -p ProtectHome -p PrivateTmp -p PrivateDevices -p ProtectKernelTunables -p ProtectKernelModules -p ProtectControlGroups \
    -p LockPersonality -p RestrictSUIDSGID -p Wants -p Requires -p Requisite -p BindsTo -p PartOf -p Upholds -p After "$PLAT_H"
  cp "$REC_O" "$f"
  check "$s-alert-dropins" "alert instance has no drop-in" grep -qx 'DropInPaths=' "$f"
  check "$s-alert-nsfree" "alert instance ProtectSystem=no, ReadWritePaths/ReadOnlyPaths/InaccessiblePaths empty (Condition 1)" \
    bash -c "grep -qx 'ProtectSystem=no' '$f' && grep -qx 'ReadWritePaths=' '$f' && grep -qx 'ReadOnlyPaths=' '$f' && grep -qx 'InaccessiblePaths=' '$f'"
  for k in 'Type=oneshot' 'User=' 'WorkingDirectory=/' 'UMask=0077' 'NoNewPrivileges=yes' 'RestrictAddressFamilies=AF_UNIX' \
           'ProtectHome=yes' 'PrivateTmp=yes' 'PrivateDevices=yes' 'ProtectKernelTunables=yes' 'ProtectKernelModules=yes' \
           'ProtectControlGroups=yes' 'LockPersonality=yes' 'RestrictSUIDSGID=yes'; do
    grep -qx -- "$k" "$f" || verdict "$s-alert-prop" FAIL "alert instance lacks the ruled setting '$k'"
  done
  verdict "$s-alert-props" RECORDED "$(tr '\n' ' ' <"$f" | cut -c1-700)"
  check "$s-alert-nowriterdep" "alert instance: no Wants/Requires/Requisite/BindsTo/PartOf/Upholds on the writer socket or service (Condition 1/4)" \
    bash -c "! grep -E '^(Wants|Requires|Requisite|BindsTo|PartOf|Upholds)=' '$f' | grep -q 'jarvis-state-writer'"
}
# il_uninstall STEP IN_STAGE12 : runbook Stage 12 interlock uninstall block (Condition 5), VERBATIM from the commit's
# runbook, run as root with IN_STAGE12=<yes|no> (yes needs the Stage 12 maintenance inhibit /etc/jarvis/BACKUP_IN_PROGRESS;
# no = the runbook's partial-install removal path, used for retiring on the proof clone). It drains, archives record and
# marker entries to /var/lib/jarvis-interlock-archive (collision-safe), removes the interlock files, reloads and
# confirms absence. Then the kit's own no-follow C8 check and both flag identities.
il_uninstall() {
  local s=$1 mode=${2:-no} blk="$OUT/$1.stage12-uninstall.sh"
  il_flags "$s-pre"
  rec systemctl stop "$PLAT"
  il_require_quiescent "$s"
  if il_block "$s" '^\*\*Restart interlock during a restore' "$blk" '^IN_STAGE12=\$\{IN_STAGE12:-yes\}$'; then
    rec env IN_STAGE12="$mode" bash "$blk"
    cp "$REC_O" "$OUT/$s.stage12.out"; cp "$REC_E" "$OUT/$s.stage12.err"
    check "$s-stage12" "runbook Stage 12 uninstall block (IN_STAGE12=$mode) rc=$REC_RC, last line 'OK: interlock removed; evidence in ...' ($(tail -c 200 "$REC_E" | tr '\n' ' '))" \
      bash -c "[ $REC_RC = 0 ] && tail -1 '$REC_O' | grep -q '^OK: interlock removed; evidence in /var/lib/jarvis-interlock-archive/'"
  fi
  il_inventory "$s-uninstalled"
  il_c8_absent "$s"
  il_flags "$s-post"
}
# il_c8_absent STEP : no-follow absence of C8(d)'s exact paths and of any *.d/10-cp0708-interlock.conf in the unit dirs
# enrollment inspects (jarvis-safety-enroll INTERLOCK_FILES, UNIT_DIRS), plus the alert template and the probe drop-in.
il_c8_absent() {
  local s=$1 p left="" b
  for p in "$IL_DC" "$IL_RB" "$IL_REC" "$IL_ALERT_T" "$PROBE_DROPIN" /usr/local/libexec/jarvis-safety-maintenance; do
    if [ -e "$p" ] || [ -L "$p" ]; then left+="$p "; fi
  done
  for b in /etc/systemd/system /usr/local/lib/systemd/system /run/systemd/system; do
    for p in "$b"/*.d/"$IL_DROPIN_NAME"; do if [ -e "$p" ] || [ -L "$p" ]; then left+="$p "; fi; done
  done
  check "$s-c8-absent" "C8(d) exact paths and drop-in search locations clear (left: ${left:-none})" test -z "$left"
}

# ------------------------------------------------------------------ proof-only inert probe (Condition 6)
# il_probe_on STEP identical|norb MODE... : install the proof-only drop-in 20-b6r1-probe.conf on the guarded unit:
# it resets ExecStartPre (removing ONLY the unit's HALT line), re-adds the reviewed drop-in's ExecStartPre lines
# verbatim (variant norb: minus exactly the restart-block line - only the probe may use it), and replaces ExecStart
# with the probe. ExecStopPost, OnFailure, Restart, environment and confinement stay the reviewed ones. MODE is
# written to the root-owned mode file the probe reads, so each variant's drop-in hash is constant across cases.
il_probe_on() {
  local s=$1 v=$2 src="$PLAT_DDIR/$IL_DROPIN_NAME" tmp="$OUT/probe-dropin-$2.conf" want; shift 2
  printf '%s\n' "$*" >"$PROBE_MODE.tmp"; chmod 0644 "$PROBE_MODE.tmp"; mv -T -- "$PROBE_MODE.tmp" "$PROBE_MODE"
  {
    echo "# PROOF-ONLY inert probe drop-in, variant $v (COUNCIL-b6r1-interlock-v2-r1 Condition 6). Removed at A27i-9."
    echo "[Service]"
    echo "ExecStartPre="
    if [ "$v" = norb ] || [ "$v" = norb-env ]; then grep -E '^ExecStartPre=' "$src" | grep -vFx -- "$IL_PRE_RB" || true
      [ "$v" != norb-env ] || echo 'Environment=LD_B6R1_PROOF=1'   # r13 A27i-3c check-error control (proof-only)
    elif [ "$v" = fixture ]; then echo "$IL_PRE_FIX"
    else grep -E '^ExecStartPre=' "$src" || true; fi
    echo "ExecStart="
    echo "ExecStart=$PROBE_EXEC"
  } >"$tmp"
  rec install -o root -g root -m 0644 "$tmp" "$PROBE_DROPIN"
  rec systemctl daemon-reload
  rec systemctl cat "$PLAT"; cp "$REC_O" "$OUT/$s.probe.cat"
  case "$v" in norb|norb-env) want="$IL_PRE_DC" ;; fixture) want="$IL_PRE_FIX" ;; *) want="$IL_PRE_RB|$IL_PRE_DC" ;; esac
  check "$s-probe-order" "probe ($v): effective ExecStartPre exactly '${want//|/, }' (unit HALT line removed), ExecStopPost reviewed" \
    il_order_ok "$OUT/$s.probe.cat" "$want"
  check "$s-probe-exec" "probe: effective ExecStart is the inert probe only" \
    bash -c "[ \"\$(grep -E '^ExecStart=.' '$OUT/$s.probe.cat' | tail -1)\" = 'ExecStart=$PROBE_EXEC' ]"
  verdict "$s-probe-dropin" RECORDED "variant=$v sha256 $(sha256sum "$PROBE_DROPIN" | cut -d' ' -f1); mode file: $*"
}
# il_fixture_setup STEP CLONE : r13 Condition 4. Fixed root-private anchor (root:root 0700) with the clone name and the
# REVIEWED candidate death-check hash; the fixture executable made root:root 0755 and checked against its reviewed hash
# (review record line kit/jarvis-death-check-admit-fixture). No fixture flag is present after setup.
il_fixture_setup() {
  local s=$1 clone=${2:-} want_fix want_dc
  want_fix=$(il_reviewed kit/jarvis-death-check-admit-fixture); want_dc=$(il_reviewed deploy/cp0708/jarvis-death-check)
  [[ "$clone" =~ ^jarvis-b6r1-(a|diag)-[0-9]{6}[a-z]?$ ]] || { verdict "$s-fixture-setup" FAIL "clone name '$clone' is not a named Clone A / diag clone"; return 1; }
  [ ! -e /var/lib/b6r1-v9 ] || { verdict "$s-fixture-setup" FAIL "V9 marker present: the admission fixture never runs on Clone B"; return 1; }
  [ -d "$IL_ANCHOR" ] || rec install -d -o root -g root -m 0700 "$IL_ANCHOR"
  ( umask 077; printf '%s\n' "$clone" >"$IL_ANCHOR/CLONE_NAME"; printf '%s\n' "$want_dc" >"$IL_ANCHOR/CANDIDATE_SHA256" )
  chmod 0600 "$IL_ANCHOR/CLONE_NAME" "$IL_ANCHOR/CANDIDATE_SHA256"
  find "$IL_ANCHOR" -mindepth 1 -maxdepth 1 ! -name CLONE_NAME ! -name CANDIDATE_SHA256 -delete   # fixture flags only
  rec chmod 0755 "$IL_FIXTURE"
  check "$s-fixture-custody" "fixture $IL_FIXTURE root:root 755 1 regular, sha256 == reviewed ($want_fix); anchor root:root 700" \
    bash -c "[[ '$want_fix' =~ ^[0-9a-f]{64}\$ ]] && [ \"\$(stat -c '%U:%G %a %h %F' '$IL_FIXTURE')\" = 'root:root 755 1 regular file' ] && [ \"\$(sha256sum '$IL_FIXTURE' | cut -d' ' -f1)\" = '$want_fix' ] && [ \"\$(stat -c '%U:%G %a %F' '$IL_ANCHOR')\" = 'root:root 700 directory' ]"
  check "$s-fixture-candidate" "anchor pins the reviewed candidate death-check sha256 == installed ($want_dc)" \
    bash -c "[[ '$want_dc' =~ ^[0-9a-f]{64}\$ ]] && [ \"\$(sha256sum '$IL_DC' | cut -d' ' -f1)\" = '$want_dc' ]"
}
# il_anchor_flag NAME present|absent : a fixture flag in the anchor (HALT, RESTART_BLOCK, HALT.final, RESTART_BLOCK.final)
il_anchor_flag() {
  if [ "$2" = present ]; then ( umask 077; : >"$IL_ANCHOR/$1" ); chmod 0600 "$IL_ANCHOR/$1"; else rm -f -- "$IL_ANCHOR/$1"; fi
  verdict "anchor-$1" RECORDED "fixture flag $1 $2 (real /etc/jarvis flags untouched)"
}
# il_incident_durable STEP INV TRIP ALERT HANDLER : r13 Condition 5 - durable incident state from the root census
# (jarvis-death-check --status), independent of journal order: HALT and RESTART_BLOCK legs CONFIRMED, TRIP/alert/handler
# as given (ERE).
il_incident_durable() {
  local s=$1 inv=$2 tr=$3 al=$4 hd=$5
  rec timeout 60 "$IL_DC" --status
  cat "$REC_O" "$REC_E" >"$OUT/$s.census.txt"
  check "$s-durable" "census: incident $inv halt=CONFIRMED restart_block=CONFIRMED trip=$tr alert=$al handler=$hd ($(grep -h "STATUS-INCIDENT id=$inv" "$OUT/$s.census.txt" | head -1 | cut -c1-200))" \
    grep -Eq "JARVIS-INTERLOCK-STATUS-INCIDENT id=$inv class=[^ ]+ halt=CONFIRMED restart_block=CONFIRMED trip=($tr) alert=($al) handler=($hd)\$" "$OUT/$s.census.txt"
}
il_probe_mode() { printf '%s\n' "$*" >"$PROBE_MODE.tmp"; chmod 0644 "$PROBE_MODE.tmp"; mv -T -- "$PROBE_MODE.tmp" "$PROBE_MODE"; verdict "probe-mode" RECORDED "$*"; }
il_probe_off() {
  rec systemctl stop "$PLAT"
  rec rm -f -- "$PROBE_DROPIN" "$PROBE_MODE"
  rec systemctl daemon-reload
  rec systemctl reset-failed "$PLAT" "$PLAT_H"
}

# ------------------------------------------------------------------ proof-only fixtures (root records)
# il_fixture STEP STATE [unit inv boot] : write a proof-only root record (0600, same directory, rename).
il_fixture() {
  local s=$1 tmp="$IL_RECDIR/.b6r1-fixture.$$"; shift
  ( umask 077; $ILFIX encode "$@" >"$tmp" ) || { rm -f -- "$tmp"; verdict "$s-fixture" FAIL "encode $* failed"; return 0; }
  chown root:root "$tmp"; chmod 0600 "$tmp"; mv -T -- "$tmp" "$IL_REC"; sync
  verdict "$s-fixture" RECORDED "proof-only record fixture $* sha256 $(sha256sum "$IL_REC" | cut -d' ' -f1)"
}
# il_fix_release STEP : proof-only stand-in for authorized recovery between cases (HALT and RESTART_BLOCK untouched;
# no HP release command exists, Condition 5): quiescent; record the census (--status), then archive the record, every
# incident-*/claim-* or other residue entry and the marker dir contents (collision-safe, never interpreted or
# traversed); RELEASED fixture; the marker directory must be empty before the next admission.
il_fix_release() {
  local s=$1 ts arch d n
  il_require_quiescent "$s"
  rec timeout 60 "$IL_DC" --status
  cp "$REC_E" "$OUT/$s.census.txt"
  verdict "$s-census" RECORDED "jarvis-death-check --status rc=$REC_RC: $(grep -h 'JARVIS-INTERLOCK-STATUS record=' "$REC_O" "$REC_E" | head -1)"
  ts=$(date -u +%Y%m%dT%H%M%SZ)-$(il_rand); arch="/var/lib/jarvis-interlock-archive/b6r1-fixture-$ts"
  [ -d /var/lib/jarvis-interlock-archive ] || rec install -d -o root -g root -m 0700 /var/lib/jarvis-interlock-archive
  rec install -d -o root -g root -m 0700 "$arch"
  if [ -e "$IL_REC" ] || [ -L "$IL_REC" ]; then rec mv -n -T -- "$IL_REC" "$arch/last-invocation"; fi
  for d in "$IL_RECDIR"/* "$IL_RECDIR"/.[!.]*; do
    [ -e "$d" ] || [ -L "$d" ] || continue
    n=$(basename "$d"); printf '%s\n' "$n" | grep -Eq "$IL_KEEP_RE" && continue
    rec mv -n -T -- "$d" "$arch/$n"
  done
  for d in "$IL_MARKDIR"/* "$IL_MARKDIR"/.[!.]*; do [ -e "$d" ] || [ -L "$d" ] || continue; rec mv -n -T -- "$d" "$arch/marker.$(basename "$d")"; done
  il_fixture "$s" RELEASED
  check "$s-markdir-empty" "marker directory empty before the next admission" il_markdir_empty
  rec timeout 60 "$IL_DC" --status
  check "$s-census-clean" "jarvis-death-check --status: record RELEASED, no incident, no residue (rc $REC_RC, expect 0)" test "$REC_RC" = 0
}
# il_record STEP STATE [INV [BOOT]] : the root record parses as STATE (and is bound to INV and BOOT - default this
# boot - when INV is given). STATE may be an ERE alternation, e.g. 'PENDING|INCIDENT'; '!CLEAN' = anything but CLEAN.
il_record() {
  local s=$1 st=$2 inv=${3:-} boot=${4:-$(il_bootu)} got
  got=$($ILFIX parse "$IL_REC" 2>&1 || true)
  printf '%s\n' "$got" >"$OUT/$s.record.txt"
  if [ "$st" = '!CLEAN' ]; then
    check "$s-record" "record: $got (expect present and not CLEAN: no clean receipt)" \
      bash -c "[ -e '$IL_REC' ] && ! grep -Eq '(^| )state=CLEAN( |$)' '$OUT/$s.record.txt'"
  elif [ -n "$inv" ]; then
    check "$s-record" "record: $got (expect state=$st invocation=$inv boot=$boot)" \
      bash -c "grep -Eq '(^| )state=($st)( |$)' '$OUT/$s.record.txt' && grep -q ' invocation=$inv ' '$OUT/$s.record.txt' && grep -q ' boot=$boot\$' '$OUT/$s.record.txt'"
  else
    check "$s-record" "record: $got (expect state=$st)" bash -c "grep -Eq '(^| )state=($st)( |$)' '$OUT/$s.record.txt'"
  fi
}
# il_refusal_case STEP STATUS KIND : one start of the guarded unit that must be refused before main by the unit's HALT
# line (STATUS 3, KIND halt) or the restart-block check (STATUS 4, KIND rb) - the exact V9-3-interlock / V9-8 /
# A27i-1 / A27i-2 judge. Requires: failed start job, exactly one failing ExecStartPre exited/STATUS, the exact
# refusal line from the attributable pre-command, no death-check admission, no main execution, one correlated
# journal-only handler record, no incident legs, no writer TRIP, root record + marker inventory unchanged.
il_act_start() { rec timeout 120 systemctl start "$PLAT"; IL_RC=$REC_RC; }
il_refusal_case() {
  local s=$1 st=$2 kind=$3 pc
  case "$kind" in rb) pc=restart-block-check ;; halt) pc=unit-halt-line ;; *) pc=admission ;; esac
  il_case "$s" job,handler 120 il_act_start -- --start-job=failed --unit-result=exit-code --pre-exit="$st" --refusal="$kind" \
    --admit=none --poststop=REFUSED_START --main=no --handler-class=REFUSED_START --handler-result=success --legs=none \
    --trips=0 --no-other-exits=1 --precommand="$pc"
  check "$s-rc" "systemctl start refused (rc=$IL_RC)" test "$IL_RC" != 0
  il_inv_compare "$s" "$s-pre" "$s-post"
}
# il_replay STEP INCIDENT_ID : run the code's bounded replay (only unfinished legs) as a transient root unit so its
# output is in the journal under a known unit; judge: unfinished legs once, TRIP correlated.
il_replay() {
  local s=$1 id=$2 u="b6r1-il-replay-$1.service"
  if [ -z "$IL_REPLAY" ]; then verdict "$s" FAIL "replay command not aligned to the code (RESULT interface need 6)"; return 0; fi
  il_open "$s" || return 0
  rec timeout 300 systemd-run --wait --collect --quiet --unit="$u" -p TimeoutStartSec=240s $IL_REPLAY "$id"
  verdict "$s-replay-rc" RECORDED "replay rc=$REC_RC"
  il_capture "$s" "$OUT/$s.journal.json" || true
  il_judge "$s" "$OUT/$s.journal.json" --unit="$u" --jarvis-uid="$(jarvis_uid)" "${@:3}"
}

# ------------------------------------------------------------------ fault fixtures (proof-only, removed at A27i-9)
# il_hold_lock SECONDS : hold the code's serialization lock (root) in the background; sets IL_LOCK_PID.
il_hold_lock() {
  IL_LOCK_PID=
  [ -n "$IL_LOCK" ] || return 1
  [ -f "$IL_LOCK" ] && [ "$(stat -c '%U:%G %a %h' "$IL_LOCK")" = "root:root 600 1" ] || return 1
  ( umask 077; exec flock -x "$IL_LOCK" sleep "$1" ) & IL_LOCK_PID=$!
  sleep 1
}
il_release_lock() { [ -z "${IL_LOCK_PID:-}" ] || { kill "$IL_LOCK_PID" 2>/dev/null || true; wait "$IL_LOCK_PID" 2>/dev/null || true; }; IL_LOCK_PID=; }
# il_transport KIND : proof-only alert transport fixture at the reviewed path: absent|badmode|fail|timeout|ok
il_transport() {
  local tmp="$OUT/transport.$$"
  rm -f -- "$IL_TRANSPORT"
  case "$1" in
    absent) verdict transport RECORDED "alert transport absent (NO_TRANSPORT)"; return 0 ;;
    ok) printf '#!/bin/sh\nh=$(sha256sum | cut -d" " -f1)\necho "B6R1-TRANSPORT-RECEIPT sha256=$h"\nexit 0\n' >"$tmp" ;;
    fail) printf '#!/bin/sh\ncat >/dev/null\necho "B6R1-TRANSPORT-INVALID"\nexit 1\n' >"$tmp" ;;
    timeout) printf '#!/bin/sh\ncat >/dev/null\necho "B6R1-TRANSPORT-SLOW"\nexec sleep 300\n' >"$tmp" ;;
    badmode) printf '#!/bin/sh\necho "B6R1-TRANSPORT-SHOULD-NOT-RUN"\nexit 0\n' >"$tmp" ;;
  esac
  install -o root -g root -m 0700 "$tmp" "$IL_TRANSPORT"
  [ "$1" != badmode ] || chmod 0755 "$IL_TRANSPORT"
  rm -f -- "$tmp"
  verdict transport RECORDED "proof-only alert transport '$1': $(stat -c '%U:%G %a %h' "$IL_TRANSPORT") sha256 $(sha256sum "$IL_TRANSPORT" | cut -d' ' -f1)"
}
# il_writer_fault KIND : stopped|masked|refusing|restore (runtime only; never touches the store)
IL_WFAULT_DIR=/run/systemd/system/jarvis-state-writer.service.d
il_writer_fault() {
  case "$1" in
    stopped) rec systemctl stop jarvis-state-writer.socket jarvis-state-writer.service ;;
    masked) rec systemctl stop jarvis-state-writer.socket jarvis-state-writer.service
            rec systemctl mask --runtime jarvis-state-writer.socket jarvis-state-writer.service ;;
    refusing) rec install -d -o root -g root -m 0755 "$IL_WFAULT_DIR"
              printf '[Service]\nExecStartPre=/bin/sh -c "echo B6R1-WRITER-STARTUP-REFUSED; exit 1"\n' >"$IL_WFAULT_DIR/90-b6r1-refuse.conf"
              rec systemctl daemon-reload
              rec systemctl stop jarvis-state-writer.service
              rec systemctl start jarvis-state-writer.socket ;;
    restore) rec systemctl unmask --runtime jarvis-state-writer.socket jarvis-state-writer.service
             rec rm -f -- "$IL_WFAULT_DIR/90-b6r1-refuse.conf"
             [ -d "$IL_WFAULT_DIR" ] && rec rmdir --ignore-fail-on-non-empty "$IL_WFAULT_DIR"
             rec systemctl daemon-reload
             rec systemctl reset-failed jarvis-state-writer.service jarvis-state-writer.socket
             rec systemctl start jarvis-state-writer.socket ;;
  esac
  rec systemctl show -p ActiveState -p LoadState -p UnitFileState jarvis-state-writer.socket jarvis-state-writer.service
  verdict "writer-fault-$1" RECORDED "$(tr '\n' ' ' <"$REC_O")"
}
# il_handler_fault KIND : entry|none - proof-only runtime drop-in making the alert instance fail before its entry point
IL_HFAULT_DIR="/run/systemd/system/$PLAT_H.d"
il_handler_fault() {
  if [ "$1" = entry ]; then
    rec install -d -o root -g root -m 0755 "$IL_HFAULT_DIR"
    printf '[Service]\nExecStart=\nExecStart=/nonexistent/b6r1-fault-before-entry\n' >"$IL_HFAULT_DIR/90-b6r1-fault.conf"
  else
    rec rm -f -- "$IL_HFAULT_DIR/90-b6r1-fault.conf"
    [ -d "$IL_HFAULT_DIR" ] && rec rmdir --ignore-fail-on-non-empty "$IL_HFAULT_DIR"
  fi
  rec systemctl daemon-reload
  rec systemctl show -p DropInPaths -p ExecStart "$PLAT_H"
  verdict "handler-fault-$1" RECORDED "$(tr '\n' ' ' <"$REC_O" | cut -c1-300)"
}

# ------------------------------------------------------------------ one observed case
# il_case STEP NEED DEADLINE ACTION -- JUDGE-ARGS... : inventory, window, ACTION (a shell function), bounded wait,
# live state, capture, judge, inventory, flags. reset-failed is left to the caller (after any further checks).
il_case() {
  local s=$1 need=$2 dl=$3 act=$4; shift 4; [ "${1:-}" = -- ] && shift
  il_inventory "$s-pre"
  il_open "$s" || { verdict "$s" FAIL "window not opened; case not run"; return 0; }
  "$act"
  il_wait "$s" "$dl" --unit="$PLAT" --handler="$PLAT_H" --need="$need" || true
  il_live "$s" "$PLAT"
  il_capture "$s" "$OUT/$s.journal.json" || true
  il_judge "$s" "$OUT/$s.journal.json" --unit="$PLAT" --handler="$PLAT_H" --jarvis-uid="$(jarvis_uid)" "$@"
  il_inventory "$s-post"
}

# ------------------------------------------------------------------ r13 claim-point fault harness (r2 Condition 6)
# il_fault_attach PID LOG : attach strace to the identified post-stop process: its 1st rename(2)-family syscall runs
# (the real marker rename into the private claim), the 2nd (CLEAN record publication) is suppressed with EIO and the
# process is SIGKILLed at that syscall entry. Sets IL_FAULT_PID. Returns 1 if strace is absent.
il_fault_attach() {
  IL_FAULT_PID=
  command -v strace >/dev/null || return 1
  strace -qq -o "$2" -e trace=rename,renameat,renameat2 \
    -e inject=rename,renameat,renameat2:error=EIO:signal=SIGKILL:when=2 -p "$1" & IL_FAULT_PID=$!
  sleep 2
}
il_fault_detach() { [ -z "${IL_FAULT_PID:-}" ] || { kill "$IL_FAULT_PID" 2>/dev/null || true; wait "$IL_FAULT_PID" 2>/dev/null || true; }; IL_FAULT_PID=; }
# il_fault_claim_ran LOG INV : the 1st rename moved "marker" into "claim-<INV>-<hex>" and returned 0
il_fault_claim_ran() { grep -Eq "rename(at2?)?\(.*\"marker\".*\"claim-$2-[0-9a-f]+\".*\) = 0" "$1"; }
# il_fault_publish_killed LOG : the 2nd rename (to last-invocation) was injected and the process killed by SIGKILL
il_fault_publish_killed() { grep -E 'last-invocation' "$1" | grep -q 'INJECTED' && grep -q 'killed by SIGKILL' "$1"; }