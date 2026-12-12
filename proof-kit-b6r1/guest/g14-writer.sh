#!/bin/bash
# A14 Stage 5c (section 8.4 block, verbatim; socket started, never enabled), A15 first connection and writer
# confinement, A16 socket-activation authentication (CQ-2).
source /opt/b6r1proof/lib.sh
J="/usr/bin/python3 -I -B $KIT/helpers.py jget"
# ---- A14 ----
cat >"$OUT/stage5c.sh" <<'S5C'
( set -euo pipefail
for f in jarvis-state-writer.socket jarvis-state-writer.service; do
  sudo install -o root -g root -m 0644 "/srv/jarvis/app/deploy/state/$f" "/usr/local/lib/systemd/system/$f"
done
sudo install -o root -g root -m 0644 /srv/jarvis/app/deploy/apparmor/jarvis-state /etc/apparmor.d/jarvis-state
if [ "$(cat /sys/module/apparmor/parameters/enabled 2>/dev/null)" = Y ]; then
  sudo apparmor_parser -r -W /etc/apparmor.d/jarvis-state
else
  echo 'AppArmor ABSENT on this kernel: record it; arming needs a separately approved configuration (Council O-5)'
fi
sudo systemctl daemon-reload
sudo systemd-analyze verify /usr/local/lib/systemd/system/jarvis-state-writer.socket /usr/local/lib/systemd/system/jarvis-state-writer.service
sudo systemctl start jarvis-state-writer.socket
stat -c '%U:%G %a %F %n' /run/jarvis-state /run/jarvis-state/control.sock /run/jarvis-state/state.sock
# Expect root:root 755 directory; jarvis-state:jarvis 660 socket (both).
)
S5C
install -d -o root -g root -m 0755 /usr/local/lib/systemd/system
rec bash "$OUT/stage5c.sh"
check A14-block "Stage 5c block rc=$REC_RC" test "$REC_RC" = 0
[ "$REC_RC" = 0 ] || finish
grep -i jarvis "$REC_E" >"$OUT/A14-verify-jarvis-lines.txt" || true
check A14-verify-clean "systemd-analyze verify: no warning naming a jarvis unit [ASSUMPTION A-12]" test ! -s "$OUT/A14-verify-jarvis-lines.txt"
check A14-rundir "/run/jarvis-state root:root 755 directory" out_has 'root:root 755 directory /run/jarvis-state'
check A14-control "control.sock jarvis-state:jarvis 660 socket" out_has 'jarvis-state:jarvis 660 socket /run/jarvis-state/control.sock'
check A14-state "state.sock jarvis-state:jarvis 660 socket" out_has 'jarvis-state:jarvis 660 socket /run/jarvis-state/state.sock'
rec ls -l /run/jarvis-state
rec systemctl is-enabled jarvis-state-writer.socket
check A14-not-enabled "socket not enabled ($(cat "$REC_O"))" test "$(cat "$REC_O")" != enabled
rec sha256sum /etc/apparmor.d/jarvis-state /usr/local/lib/systemd/system/jarvis-state-writer.socket /usr/local/lib/systemd/system/jarvis-state-writer.service /etc/ssl/openssl.cnf
verdict A14-hashes RECORDED "$(tr '\n' ';' <"$REC_O")"

# ---- A15 ----
rec sudo -u jarvis /usr/bin/python3 -I -B "$PC" call --sock control --verb PING
cp "$REC_O" "$OUT/A15-ping.json"
check A15-ping "PING ok from jarvis" test "$($J "$OUT/A15-ping.json" 'd["reply"]["ok"]' 2>/dev/null)" = true
sleep 1
pid=$(writer_pid); verdict A15-MainPID RECORDED "MainPID=$pid"
rec cat "/proc/$pid/attr/current"
if [ "$(cat /sys/module/apparmor/parameters/enabled 2>/dev/null)" = Y ]; then
  check A15-label "label $(tr -d '\n' <"$REC_O") == jarvis-state (enforce)" out_has 'jarvis-state (enforce)'
else verdict A15-label NOT-RUN "AppArmor absent"; fi
rec cat "/proc/$pid/status"; cp "$REC_O" "$OUT/A15-status.txt"
check A15-nnp "NoNewPrivs 1" out_re '^NoNewPrivs:[[:space:]]+1$'
for c in CapEff CapPrm CapBnd; do check "A15-$c" "$c 0" out_re "^$c:[[:space:]]+0+$"; done
check A15-uid "Uid all jarvis-state ($(state_uid))" out_re "^Uid:[[:space:]]+$(state_uid)[[:space:]]+$(state_uid)[[:space:]]+$(state_uid)[[:space:]]+$(state_uid)$"
check A15-gid "Gid all jarvis-state ($(state_gid))" out_re "^Gid:[[:space:]]+$(state_gid)[[:space:]]+$(state_gid)[[:space:]]+$(state_gid)[[:space:]]+$(state_gid)$"
sh_rec "find /srv/jarvis/state -mindepth 1 -printf '%u:%g %m %y %p\n'"
cp "$REC_O" "$OUT/A15-state-files.txt"
if [ -s "$REC_O" ] && ! grep -v '^jarvis-state:jarvis-state 600 f ' "$REC_O" | grep -q .; then verdict A15-statefiles PASS "every state file jarvis-state:jarvis-state 600"
else verdict A15-statefiles FAIL "state entries: $(tr '\n' ';' <"$REC_O")"; fi
rec systemctl show -p ControlGroup,NRestarts,ExecMainStartTimestamp jarvis-state-writer.service

# ---- A16 (CQ-2): SO_PEERCRED of the client socket vs SCM_CREDENTIALS of the reply ----
rec sudo -u jarvis /usr/bin/python3 -I -B "$PC" call --sock control --verb PING
cp "$REC_O" "$OUT/A16-auth.json"
pid=$(writer_pid)
pc=$($J "$OUT/A16-auth.json" '[d["so_peercred"]["pid"], d["so_peercred"]["uid"]]')
cr=$($J "$OUT/A16-auth.json" 'd["creds"]')
check A16-SO_PEERCRED "SO_PEERCRED [pid,uid]=$pc (expect [1, 0]: review finding 2 reproduced)" test "$pc" = "[1, 0]"
check A16-SCM_CREDENTIALS "reply creds=$cr == one record uid/gid jarvis-state pid MainPID $pid" \
  test "$cr" = "[{\"gid\": $(state_gid), \"pid\": $pid, \"uid\": $(state_uid)}]"
rec sudo -u jarvis /usr/bin/python3 -I -B "$PC" call --sock state --verb PING
cp "$REC_O" "$OUT/A16-auth-state.json"
cr2=$($J "$OUT/A16-auth-state.json" 'd["creds"]')
check A16-state-sock "state.sock reply creds=$cr2" test "$cr2" = "[{\"gid\": $(state_gid), \"pid\": $pid, \"uid\": $(state_uid)}]"
halt_guard A16-HALT
finish
