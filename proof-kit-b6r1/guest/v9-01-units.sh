#!/bin/bash
# V9-1: install the Stage 9b sweep service + timer (timer NOT enabled, NOT started); systemd-analyze verify clean.
source /opt/b6r1proof/lib.sh
for f in jarvis-reconciliation-sweep.service jarvis-reconciliation-sweep.timer; do
  rec install -o root -g root -m 0644 "$APP/deploy/systemd/$f" "/etc/systemd/system/$f"
done
rec systemctl daemon-reload
rec systemd-analyze verify /etc/systemd/system/jarvis-reconciliation-sweep.service /etc/systemd/system/jarvis-reconciliation-sweep.timer
grep -i jarvis "$REC_E" >"$OUT/V9-1-verify-jarvis-lines.txt" || true
check V9-1-verify "systemd-analyze verify rc=$REC_RC, no warning naming a jarvis unit [ASSUMPTION A-12]" bash -c "[ $REC_RC = 0 ] && ! test -s '$OUT/V9-1-verify-jarvis-lines.txt'"
rec systemctl is-enabled jarvis-reconciliation-sweep.timer
check V9-1-timer "timer not enabled ($(cat "$REC_O"))" test "$(cat "$REC_O")" != enabled
rec systemctl is-active jarvis-reconciliation-sweep.timer
check V9-1-timer-inactive "timer not active ($(cat "$REC_O"))" test "$(cat "$REC_O")" != active
rec sha256sum /etc/systemd/system/jarvis-reconciliation-sweep.service /etc/systemd/system/jarvis-reconciliation-sweep.timer
halt_guard V9-1-HALT
finish
