#!/bin/bash
# DIAG ONLY (COUNCIL-b6r1-a14-apparmor-r1, step 1): complain-mode census of the jarvis-state profile on the
# disposable diagnostic clone. HALT is never touched. Usage: gd-census.sh LABEL app|cand
#   app  = profile from the installed app tree (/srv/jarvis/app/deploy/apparmor/jarvis-state)
#   cand = candidate profile sent by the controller (/home/jarvisadmin/b6r1/jarvis-state.candidate)
# The profile is loaded with `apparmor_parser -r -W -C` (C = force complain; aa-complain is NOT used).
# Units: the reviewed Stage 5c units from the app tree, installed exactly as g14-writer.sh does.
source /opt/b6r1proof/lib.sh
P=${1:?label}; SRC=${2:?app|cand}
J="/usr/bin/python3 -I -B $KIT/helpers.py jget"
AJ() { sudo -u jarvis /usr/bin/python3 -I -B "$PC" "$@"; }
case "$SRC" in
  app) PROF=$APP/deploy/apparmor/jarvis-state ;;
  cand) PROF=/home/jarvisadmin/b6r1/jarvis-state.candidate ;;
  *) verdict "D-$P" FAIL "bad source $SRC"; finish ;;
esac
rec cat /proc/sys/kernel/random/boot_id; verdict "D-$P-boot" RECORDED "boot_id=$(cat "$REC_O")"
rec sysctl kernel.printk_ratelimit kernel.printk_ratelimit_burst
verdict "D-$P-ratelimit-before" RECORDED "$(tr '\n' ';' <"$REC_O")"
# audit-loss avoidance: no auditd on the clone -> audit records reach the journal via printk (kauditd_printk_skb),
# rate-limited by printk_ratelimit; interval 0 disables that rate limit for this boot (disposable clone only).
rec sysctl -w kernel.printk_ratelimit=0
rec bash -c 'command -v auditctl || echo NO-auditctl; systemctl is-active auditd || true'
verdict "D-$P-auditd" RECORDED "$(tr '\n' ';' <"$REC_O")"
if command -v auditctl >/dev/null 2>&1; then rec auditctl -r 0; rec auditctl -b 8192; rec auditctl -s; verdict "D-$P-auditctl" RECORDED "$(tr '\n' ';' <"$REC_O")"; fi
rec systemctl stop jarvis-state-writer.socket jarvis-state-writer.service
install -d -o root -g root -m 0755 /usr/local/lib/systemd/system
for f in jarvis-state-writer.socket jarvis-state-writer.service; do
  rec install -o root -g root -m 0644 "$APP/deploy/state/$f" "/usr/local/lib/systemd/system/$f"
done
rec install -o root -g root -m 0644 "$PROF" /etc/apparmor.d/jarvis-state
rec sha256sum "$PROF" /etc/apparmor.d/jarvis-state /usr/local/lib/systemd/system/jarvis-state-writer.socket /usr/local/lib/systemd/system/jarvis-state-writer.service
verdict "D-$P-hashes" RECORDED "$(tr '\n' ';' <"$REC_O")"
rec apparmor_parser -r -W -C /etc/apparmor.d/jarvis-state
check "D-$P-load" "apparmor_parser -r -W -C rc=$REC_RC" test "$REC_RC" = 0
rec grep '^jarvis-state ' /sys/kernel/security/apparmor/profiles
check "D-$P-complain" "loaded mode: $(cat "$REC_O")" out_has 'jarvis-state (complain)'
rec systemctl daemon-reload
t0=$(date +%s); sleep 1
exercise() { # exercise ROUND
  local r=$1 pid cr
  rec systemctl start jarvis-state-writer.socket
  rec AJ call --sock control --verb PING; cp "$REC_O" "$OUT/D-$P-$r-ping-control.json"
  check "D-$P-$r-ping-control" "PING control ok" test "$($J "$OUT/D-$P-$r-ping-control.json" 'd["reply"]["ok"]' 2>/dev/null)" = true
  sleep 1; pid=$(writer_pid); verdict "D-$P-$r-MainPID" RECORDED "MainPID=$pid"
  rec AJ call --sock state --verb PING; cp "$REC_O" "$OUT/D-$P-$r-ping-state.json"
  check "D-$P-$r-ping-state" "PING state ok" test "$($J "$OUT/D-$P-$r-ping-state.json" 'd["reply"]["ok"]' 2>/dev/null)" = true
  rec AJ call --sock control --verb SAFETY_STATUS --args "{\"nonce\":\"$(head -c16 /dev/urandom | od -An -tx1 | tr -d ' \n')\"}"
  cp "$REC_O" "$OUT/D-$P-$r-safety-status.json"
  check "D-$P-$r-safety-status" "SAFETY_STATUS ok ($(head -c 400 "$REC_O" | tr -d '\n'))" test "$($J "$OUT/D-$P-$r-safety-status.json" 'd["reply"]["ok"]' 2>/dev/null)" = true
  rec cat "/proc/$pid/attr/current"; verdict "D-$P-$r-label" RECORDED "$(tr -d '\n' <"$REC_O")"
  rec cat "/proc/$pid/status"; cp "$REC_O" "$OUT/D-$P-$r-status.txt"
  verdict "D-$P-$r-status" RECORDED "$(grep -E '^(Uid|Gid|NoNewPrivs|CapEff|CapPrm|CapBnd):' "$REC_O" | tr '\n\t' '; ')"
  sh_rec "find /srv/jarvis/state -mindepth 1 -printf '%u:%g %m %y %p\n'"
  verdict "D-$P-$r-statefiles" RECORDED "$(tr '\n' ';' <"$REC_O")"
  for s in control state; do
    rec AJ call --sock "$s" --verb PING; cp "$REC_O" "$OUT/D-$P-$r-a16-$s.json"
    cr=$($J "$OUT/D-$P-$r-a16-$s.json" 'd["creds"]' 2>/dev/null || echo NONE)
    check "D-$P-$r-a16-$s" "reply creds=$cr (MainPID $pid)" test "$cr" = "[{\"gid\": $(state_gid), \"pid\": $pid, \"uid\": $(state_uid)}]"
  done
  rec systemctl show -p NRestarts,ExecMainStartTimestamp,ActiveState jarvis-state-writer.service
  verdict "D-$P-$r-unit" RECORDED "$(tr '\n' ';' <"$REC_O")"
}
exercise r1
rec systemctl stop jarvis-state-writer.socket jarvis-state-writer.service
sleep 1
exercise r2
sleep 2
rec systemctl stop jarvis-state-writer.socket jarvis-state-writer.service
sleep 2; t1=$(date +%s)
verdict "D-$P-window" RECORDED "since @$t0 until @$t1 ($(date -u -d "@$t0" +%FT%TZ) .. $(date -u -d "@$t1" +%FT%TZ))"
journalctl -o json --no-pager -q --since "@$t0" --until "@$t1" _TRANSPORT=kernel + _TRANSPORT=audit >"$OUT/D-$P-kjournal.json" 2>"$OUT/D-$P-kjournal.err" || true
/usr/bin/python3 -I -B "$KIT/census.py" <"$OUT/D-$P-kjournal.json" >"$OUT/D-$P-census.tsv"
sed 's/^/CENSUS|/' "$OUT/D-$P-census.tsv"
verdict "D-$P-summary" RECORDED "$(grep '^SUMMARY' "$OUT/D-$P-census.tsv")"
check "D-$P-no-loss" "no audit-loss/rate-limit notice in the capture window" bash -c "! grep -q '^LOSS' '$OUT/D-$P-census.tsv'"
journalctl -o json --no-pager -q -b _TRANSPORT=kernel + _TRANSPORT=audit | /usr/bin/python3 -I -B "$KIT/census.py" | grep -E '^(LOSS|SUMMARY)' >"$OUT/D-$P-boot-loss.txt" || true
verdict "D-$P-boot-loss" RECORDED "whole boot: $(tr '\n\t' '; ' <"$OUT/D-$P-boot-loss.txt" | cut -c1-700)"
jctl_since "$t0" -u jarvis-state-writer.service >"$OUT/D-$P-writer-journal.txt" 2>&1 || true
verdict "D-$P-writer-journal" RECORDED "$(grep -cE 'Fatal|Error|REFUSED|FATAL' "$OUT/D-$P-writer-journal.txt" || true) error-like lines"
halt_guard "D-$P-HALT"
finish
