#!/bin/bash
# DIAG ONLY (COUNCIL-b6r1-a14-apparmor-r1, steps 3-4). HALT is never touched.
# Usage:
#   gd-enforce.sh retest LABEL   install the candidate profile into the app tree (diag clone only), stop the writer,
#                                run g14-writer.sh (A14-A16 verbatim, profile loaded ENFORCE by Stage 5c), then
#                                SAFETY_STATUS + both PINGs, and scan the window: zero jarvis-state DENIED, zero loss.
#   gd-enforce.sh mark LABEL     record a window start (epoch) for LABEL
#   gd-enforce.sh scan LABEL     census.py over the kernel/audit journal since the LABEL mark: zero jarvis-state DENIED
#                                (except the intentional A23 exec denial when LABEL contains a23) and zero loss notices
#   gd-enforce.sh ratelimit default|off   set kernel.printk_ratelimit 5|0 (recorded)
#   r5 (COUNCIL-b6r1-a14-apparmor-r2 condition 6, second diagnostic pass on the exact integrated candidate):
#   gd-enforce.sh probe LABEL     PING both sockets (reply creds + SO_PEERCRED), SAFETY_STATUS, A15 facts; no restart
#   gd-enforce.sh coldstart LABEL stop socket + service, start the socket, then probe (a further cold writer start)
#   gd-enforce.sh boot LABEL      record boot id, loaded profile mode, profile/unit hashes, whole-boot loss notices
#   scan is strict: invalid capture -> FAIL; a23 windows require exactly one intentional exec denial record
source /opt/b6r1proof/lib.sh
mode=${1:?mode}; L=${2:-x}
J="/usr/bin/python3 -I -B $KIT/helpers.py jget"
AJ() { sudo -u jarvis /usr/bin/python3 -I -B "$PC" "$@"; }
scan() { # scan LABEL SINCE
  # r5 (COUNCIL-b6r1-a14-apparmor-r2 condition 6): zero jarvis-state DENIED records across the captured window except
  # the single intentional A23 exec denial (exactly one record, only in the a23 window); audit loss, suppression or an
  # invalid capture (journalctl error, unreadable/unparseable census input, no SUMMARY) invalidates the window (FAIL).
  local l=$1 s=$2 u jrc crc
  sleep 2; u=$(date +%s)
  set +e
  journalctl -o json --no-pager -q --since "@$s" --until "@$u" _TRANSPORT=kernel + _TRANSPORT=audit >"$OUT/E-$l-kjournal.json" 2>"$OUT/E-$l-kjournal.err"; jrc=$?
  if [ -r "$KIT/census.py" ]; then /usr/bin/python3 -I -B "$KIT/census.py" --strict <"$OUT/E-$l-kjournal.json" >"$OUT/E-$l-census.tsv" 2>"$OUT/E-$l-census.err"; crc=$?; else crc=99; : >"$OUT/E-$l-census.tsv"; fi
  set -e
  sed 's/^/CENSUS|/' "$OUT/E-$l-census.tsv"
  verdict "E-$l-window" RECORDED "since @$s until @$u ($(date -u -d "@$s" +%FT%TZ) .. $(date -u -d "@$u" +%FT%TZ)); boot_id $(cat /proc/sys/kernel/random/boot_id); $(grep '^BOUNDS' "$OUT/E-$l-census.tsv" | tr '\t' ' ')"
  verdict "E-$l-summary" RECORDED "$(grep '^SUMMARY' "$OUT/E-$l-census.tsv" | tr '\t' ' ')"
  check "E-$l-capture" "capture valid: journalctl rc=$jrc, census --strict rc=$crc, SUMMARY present" \
    bash -c "[ '$jrc' = 0 ] && [ '$crc' = 0 ] && grep -q '^SUMMARY' '$OUT/E-$l-census.tsv'"
  local nd nx
  nd=$( { grep -P '^ROW\t' "$OUT/E-$l-census.tsv" || true; } | awk -F'\t' '$3=="DENIED" && !($4=="exec" && ($6=="/usr/bin/true" || $6=="/bin/true")) {n+=$2} END{print n+0}')
  nx=$( { grep -P '^ROW\t' "$OUT/E-$l-census.tsv" || true; } | awk -F'\t' '$3=="DENIED" && $4=="exec" && ($6=="/usr/bin/true" || $6=="/bin/true") {n+=$2} END{print n+0}')
  if [[ "$l" == *a23* ]]; then
    check "E-$l-no-denied" "jarvis-state DENIED records in window other than the intentional A23 exec: $nd; intentional exec denial records: $nx (expect exactly 1)" \
      bash -c "[ '$nd' = 0 ] && [ '$nx' = 1 ]"
  else
    check "E-$l-no-denied" "jarvis-state DENIED records in window: $((nd + nx)) (expect 0)" test "$((nd + nx))" = 0
  fi
  check "E-$l-no-loss" "no audit-loss/rate-limit/suppression notice in window" bash -c "! grep -q '^LOSS' '$OUT/E-$l-census.tsv'"
}
probe() { # probe LABEL : writer serving check without restart: PING both sockets with reply credentials, SAFETY_STATUS,
  # A15 confinement facts (label, NoNewPrivs, caps, uid/gid, state files) and A16 SO_PEERCRED.
  local L=$1 pid s cr ok want
  rec AJ call --sock control --verb PING; cp "$REC_O" "$OUT/E-$L-ping0.json"
  sleep 1; pid=$(writer_pid); verdict "E-$L-MainPID" RECORDED "MainPID=$pid"
  rec cat "/proc/$pid/attr/current"
  check "E-$L-label" "writer label $(tr -d '\n' <"$REC_O")" out_has 'jarvis-state (enforce)'
  rec cat "/proc/$pid/status"; cp "$REC_O" "$OUT/E-$L-status.txt"
  check "E-$L-nnp" "NoNewPrivs 1" out_re '^NoNewPrivs:[[:space:]]+1$'
  for c in CapEff CapPrm CapBnd; do check "E-$L-$c" "$c 0" out_re "^$c:[[:space:]]+0+$"; done
  check "E-$L-uid" "Uid all jarvis-state" out_re "^Uid:[[:space:]]+$(state_uid)[[:space:]]+$(state_uid)[[:space:]]+$(state_uid)[[:space:]]+$(state_uid)$"
  check "E-$L-gid" "Gid all jarvis-state" out_re "^Gid:[[:space:]]+$(state_gid)[[:space:]]+$(state_gid)[[:space:]]+$(state_gid)[[:space:]]+$(state_gid)$"
  sh_rec "find /srv/jarvis/state -mindepth 1 -printf '%u:%g %m %y %p\n'"
  check "E-$L-statefiles" "every state file jarvis-state:jarvis-state 600" bash -c "[ -s '$REC_O' ] && ! grep -v '^jarvis-state:jarvis-state 600 f ' '$REC_O' | grep -q ."
  rec AJ call --sock control --verb SAFETY_STATUS --args "{\"nonce\":\"$(head -c16 /dev/urandom | od -An -tx1 | tr -d ' \n')\"}"
  cp "$REC_O" "$OUT/E-$L-safety-status.json"
  check "E-$L-safety-status" "SAFETY_STATUS ok ($(head -c 400 "$REC_O" | tr -d '\n'))" test "$($J "$OUT/E-$L-safety-status.json" 'd["reply"]["ok"]' 2>/dev/null)" = true
  for s in control state; do
    rec AJ call --sock "$s" --verb PING; cp "$REC_O" "$OUT/E-$L-ping-$s.json"
    cr=$($J "$OUT/E-$L-ping-$s.json" 'd["creds"]' 2>/dev/null || echo NONE)
    ok=$($J "$OUT/E-$L-ping-$s.json" 'd["reply"]["ok"]' 2>/dev/null || echo NONE)
    pc=$($J "$OUT/E-$L-ping-$s.json" '[d["so_peercred"]["pid"], d["so_peercred"]["uid"]]' 2>/dev/null || echo NONE)
    want="[{\"gid\": $(state_gid), \"pid\": $pid, \"uid\": $(state_uid)}]"
    check "E-$L-ping-$s" "PING $s ok=$ok, reply creds=$cr (MainPID $pid), SO_PEERCRED=$pc" test "$ok/$cr/$pc" = "true/$want/[1, 0]"
  done
  rec systemctl show -p NRestarts,ActiveState,MainPID,ExecMainStartTimestamp jarvis-state-writer.service
  verdict "E-$L-unit" RECORDED "$(tr '\n' ';' <"$REC_O")"
}
case "$mode" in
retest)
  C=/home/jarvisadmin/b6r1/jarvis-state.candidate
  rec install -o root -g root -m 0644 "$C" "$APP/deploy/apparmor/jarvis-state"
  rec sha256sum "$C" "$APP/deploy/apparmor/jarvis-state"
  verdict "E-$L-candidate" RECORDED "candidate installed into the DIAG app tree: $(tr '\n' ';' <"$REC_O")"
  rec systemctl stop jarvis-state-writer.socket jarvis-state-writer.service
  rec sysctl kernel.printk_ratelimit kernel.printk_ratelimit_burst
  verdict "E-$L-ratelimit" RECORDED "$(tr '\n' ';' <"$REC_O")"
  t0=$(date +%s); sleep 1
  set +e; bash "$KIT/g14-writer.sh"; g14=$?; set -e
  check "E-$L-g14" "g14-writer.sh (A14-A16 verbatim) exit $g14" test "$g14" = 0
  rec grep '^jarvis-state ' /sys/kernel/security/apparmor/profiles
  check "E-$L-enforce" "loaded mode: $(cat "$REC_O")" out_has 'jarvis-state (enforce)'
  rec sha256sum /etc/apparmor.d/jarvis-state
  verdict "E-$L-installed-sha256" RECORDED "$(cat "$REC_O")"
  pid=$(writer_pid)
  rec cat "/proc/$pid/attr/current"
  check "E-$L-label" "writer label $(tr -d '\n' <"$REC_O")" out_has 'jarvis-state (enforce)'
  rec AJ call --sock control --verb SAFETY_STATUS --args "{\"nonce\":\"$(head -c16 /dev/urandom | od -An -tx1 | tr -d ' \n')\"}"
  cp "$REC_O" "$OUT/E-$L-safety-status.json"
  check "E-$L-safety-status" "SAFETY_STATUS ok ($(head -c 400 "$REC_O" | tr -d '\n'))" test "$($J "$OUT/E-$L-safety-status.json" 'd["reply"]["ok"]' 2>/dev/null)" = true
  for s in control state; do
    rec AJ call --sock "$s" --verb PING; cp "$REC_O" "$OUT/E-$L-ping-$s.json"
    cr=$($J "$OUT/E-$L-ping-$s.json" 'd["creds"]' 2>/dev/null || echo NONE)
    ok=$($J "$OUT/E-$L-ping-$s.json" 'd["reply"]["ok"]' 2>/dev/null || echo NONE)
    want="[{\"gid\": $(state_gid), \"pid\": $pid, \"uid\": $(state_uid)}]"
    check "E-$L-ping-$s" "PING $s ok=$ok, creds=$cr (MainPID $pid)" test "$ok/$cr" = "true/$want"
  done
  rec systemctl show -p NRestarts,ActiveState,MainPID jarvis-state-writer.service
  verdict "E-$L-unit" RECORDED "$(tr '\n' ';' <"$REC_O")"
  scan "$L" "$t0"
  halt_guard "E-$L-HALT" ;;
probe)  # r5 pass 2: serving checks on the current writer (cold start 1 = right after g14-writer.sh)
  probe "$L"
  halt_guard "E-$L-HALT" ;;
coldstart)  # r5 pass 2: a further cold writer start (stop socket + service, start the socket only), then probe
  rec systemctl stop jarvis-state-writer.socket jarvis-state-writer.service
  sleep 1
  check "E-$L-stopped" "writer stopped before the cold start (MainPID $(writer_pid))" test "$(writer_pid)" = 0
  rec systemctl start jarvis-state-writer.socket
  check "E-$L-socket" "socket started (not enabled)" systemctl is-active --quiet jarvis-state-writer.socket
  probe "$L"
  halt_guard "E-$L-HALT" ;;
boot)  # r5 pass 2: record boot id, loaded profile mode, installed profile/unit hashes and whole-boot loss notices
  rec cat /proc/sys/kernel/random/boot_id; verdict "E-$L-boot" RECORDED "boot_id=$(tr -d '\n' <"$REC_O")"
  rec grep '^jarvis-state ' /sys/kernel/security/apparmor/profiles; verdict "E-$L-profile-mode" RECORDED "$(tr -d '\n' <"$REC_O")"
  rec sha256sum /etc/apparmor.d/jarvis-state "$APP/deploy/apparmor/jarvis-state" /usr/local/lib/systemd/system/jarvis-state-writer.socket /usr/local/lib/systemd/system/jarvis-state-writer.service
  verdict "E-$L-hashes" RECORDED "$(tr '\n' ';' <"$REC_O")"
  set +e; journalctl -o json --no-pager -q -b _TRANSPORT=kernel + _TRANSPORT=audit >"$OUT/E-$L-boot-kjournal.json" 2>/dev/null
  /usr/bin/python3 -I -B "$KIT/census.py" --strict <"$OUT/E-$L-boot-kjournal.json" >"$OUT/E-$L-boot-census.tsv" 2>&1; set -e
  verdict "E-$L-boot-loss" RECORDED "whole boot (separately bounded early-boot notices included): $(grep -E '^(LOSS|SUMMARY)' "$OUT/E-$L-boot-census.tsv" | tr '\n\t' '; ' | cut -c1-800)" ;;
mark)
  date +%s >"$OUT/E-mark-$L"; verdict "E-$L-mark" RECORDED "window start @$(cat "$OUT/E-mark-$L") boot_id $(cat /proc/sys/kernel/random/boot_id)" ;;
scan)
  scan "$L" "$(cat "$OUT/E-mark-$L")"
  halt_guard "E-$L-scan-HALT" ;;
ratelimit)
  case "$L" in default) v=5 ;; off) v=0 ;; *) verdict E-ratelimit FAIL "bad value $L"; finish ;; esac
  rec sysctl -w "kernel.printk_ratelimit=$v"
  verdict "E-ratelimit-$L" RECORDED "$(cat "$REC_O")" ;;
nssprobe)  # which call creates the unix stream socket? confined throwaway probes, each in its own window
  for p in "import grp; grp.getgrnam('jarvis-stateread')" "import pwd; pwd.getpwnam('jarvis')" "import socket" "pass"; do
    s=$(date +%s); sleep 1
    rec systemd-run --wait --pipe --collect --quiet -p AppArmorProfile=jarvis-state --uid=jarvis-state /usr/bin/python3 -I -B -c "$p"
    sleep 2; u=$(date +%s)
    n=$(journalctl -o cat --no-pager -q --since "@$s" --until "@$u" _TRANSPORT=kernel + _TRANSPORT=audit | grep -c 'profile="jarvis-state".*sock_type="stream"' || true)
    verdict "E-nss-$(printf '%s' "$p" | tr -c 'A-Za-z0-9' '_' | cut -c1-40)" RECORDED "probe [$p] rc=$REC_RC: unix stream create denials in window: $n"
  done
  rec bash -c 'grep -E "^(passwd|group):" /etc/nsswitch.conf; ls -l /var/run/nscd/socket /run/systemd/userdb 2>&1 || true'
  verdict E-nss-config RECORDED "$(tr '\n' ';' <"$REC_O")" ;;
show)  # show NAME: print the last 120 lines of $OUT/NAME (diag evidence read-back; name restricted)
  [[ "$L" =~ ^[A-Za-z0-9._-]+$ ]] || { verdict E-show FAIL "bad name"; finish; }
  tail -n 120 "$OUT/$L" | sed 's/^/SHOW|/' ;;
*) verdict gd-enforce FAIL "bad mode $mode" ;;
esac
finish
