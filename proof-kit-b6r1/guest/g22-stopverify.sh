#!/bin/bash
# A22 stop verification (O-5): positive (writer stopped -> exit 0) and negative (KillMode=none survivor -> exit 1).
# HALT is present, so jarvis-verify-stopped must leave it untouched (H0 unchanged).
# r5 (Council COUNCIL-b6r1-a14-apparmor-r2 F-A22, contract r2.9 7.2 A22 / 8.8), exact text:
# "Require a successful control-socket PING and capture the live, nonempty writer ControlGroup before stopping the
#  socket and service. Run both verifier controls as root via /usr/bin/python3 -I -B, passing the tested unit and its
#  captured cgroup. Require exit 0 for the positive control and exit 1 identifying the survivor for the negative
#  control. Verify H0 in both cases."
# Invocation (8.8): sudo /usr/bin/python3 -I -B /srv/jarvis/app/deploy/state/jarvis-verify-stopped <unit> "<cgroup>"
# - interpreter, script path, unit and cgroup are separate argv elements (this script already runs as root).
source /opt/b6r1proof/lib.sh
VSPY=/usr/bin/python3
VSS="$APP/deploy/state/jarvis-verify-stopped"
halt_guard A22-HALT-before
# ---- positive control ----
rec sudo -u jarvis /usr/bin/python3 -I -B "$PC" call --sock control --verb PING
cp "$REC_O" "$OUT/A22-ping.json"
pok=$(/usr/bin/python3 -I -B "$KIT/helpers.py" jget "$OUT/A22-ping.json" 'd["reply"]["ok"]' 2>/dev/null || echo NONE)
check A22-ping "control-socket PING ok=$pok before stop" test "$pok" = true
wpid=$(writer_pid)
rec systemctl show -p ControlGroup --value jarvis-state-writer.service; cg=$(tr -d '\n' <"$REC_O")
cgdir="/sys/fs/cgroup$cg"
procs=$( { cat "$cgdir/cgroup.procs" 2>/dev/null || true; } | tr '\n' ' ')
verdict A22-cgroup RECORDED "writer MainPID=$wpid ControlGroup=$cg cgroup.procs=[$procs]"
check A22-cgroup-live "captured ControlGroup is live and nonempty (MainPID $wpid in $cg)" \
  bash -c "[ '$wpid' != 0 ] && [ -n '$cg' ] && [ -n '$procs' ] && grep -qx '$wpid' '$cgdir/cgroup.procs'"
rec systemctl stop jarvis-state-writer.socket jarvis-state-writer.service
rec "$VSPY" -I -B "$VSS" jarvis-state-writer.service "$cg"
cp "$REC_O" "$OUT/A22-positive.out"; cp "$REC_E" "$OUT/A22-positive.err"
check A22-positive "verifier exit $REC_RC (expect 0) for jarvis-state-writer.service $cg" test "$REC_RC" = 0
halt_guard A22-positive-HALT
# ---- negative control ----
rec systemd-run --collect --quiet --unit=b6r1-a22-survivor.service --uid=jarvis-state -p KillMode=none sh -c 'sleep 600 & sleep 1'
sleep 1
rec systemctl show -p ControlGroup --value b6r1-a22-survivor.service; ncg=$(tr -d '\n' <"$REC_O")
ncg_fallback=no
[ -n "$ncg" ] || { ncg=/system.slice/b6r1-a22-survivor.service; ncg_fallback=yes; }
verdict A22-negative-cgroup-fallback RECORDED "hard-coded cgroup fallback used: $ncg_fallback (cgroup passed: $ncg)"
verdict A22-negative-cgroup RECORDED "survivor unit ControlGroup=$ncg"
sleep 2
rec systemctl stop b6r1-a22-survivor.service
surv=$( { pgrep -u jarvis-state -x sleep || true; } | tr '\n' ' ')
verdict A22-survivor RECORDED "survivor pid(s): $surv"
rec "$VSPY" -I -B "$VSS" b6r1-a22-survivor.service "$ncg"
cp "$REC_O" "$OUT/A22-negative.out"; cp "$REC_E" "$OUT/A22-negative.err"
pid_named() { grep -qw -- "$1" "$REC_O" "$REC_E"; }  # word-bounded PID match
if [ "$REC_RC" = 1 ] && [ -n "$surv" ] && pid_named "${surv%% *}"; then verdict A22-negative PASS "verifier exit 1 naming survivor ${surv%% *}"
else verdict A22-negative FAIL "rc=$REC_RC survivors=[$surv] named=$(pid_named "${surv%% *}" && echo yes || echo no)"; fi
halt_guard A22-negative-HALT
rec journalctl --no-pager -n 50 -t jarvis-verify-stopped
rec pkill -KILL -u jarvis-state -x sleep
sleep 1
check A22-killed "survivor killed" bash -c '! pgrep -u jarvis-state -x sleep >/dev/null'
rec systemctl reset-failed b6r1-a22-survivor.service
rec systemctl start jarvis-state-writer.socket
check A22-socket "writer socket restarted" systemctl is-active --quiet jarvis-state-writer.socket
halt_guard A22-HALT
finish
