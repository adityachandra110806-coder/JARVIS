#!/bin/bash
# A24 operator raise as jarvis-state (finding 10), then jarvis AUTONOMY_LOWER upward refused and OBSERVE restored.
source /opt/b6r1proof/lib.sh
J="/usr/bin/python3 -I -B $KIT/helpers.py jget"
AJ() { sudo -u jarvis /usr/bin/python3 -I -B "$PC" "$@"; }
rec runuser -u jarvis-state -- bash -c "umask 077; exec /usr/bin/python3 -I -B $KIT/helpers.py autonomy_raise"
check A24-raise "operator raise as jarvis-state -> PROPOSE ($(head -c 200 "$REC_O"))" out_has '"level_after": "PROPOSE"'
rec AJ call --sock state --verb AUTONOMY_CURRENT; cp "$REC_O" "$OUT/A24-current1.json"
check A24-current "AUTONOMY_CURRENT = PROPOSE" test "$($J "$OUT/A24-current1.json" 'd["reply"]["result"]["level"]')" = '"PROPOSE"'
rec AJ call --sock state --verb AUTONOMY_LOWER --args '{"level":"ACT_AND_REPORT","by":"proof"}'; cp "$REC_O" "$OUT/A24-up.json"
check A24-upward "AUTONOMY_LOWER to ACT_AND_REPORT -> ERR_AUTONOMY_RAISE" out_has '"error": "ERR_AUTONOMY_RAISE"'
rec AJ call --sock state --verb AUTONOMY_LOWER --args '{"level":"OBSERVE","by":"proof"}'; cp "$REC_O" "$OUT/A24-down.json"
rec AJ call --sock state --verb AUTONOMY_CURRENT; cp "$REC_O" "$OUT/A24-current2.json"
check A24-observe "OBSERVE restored" test "$($J "$OUT/A24-current2.json" 'd["reply"]["result"]["level"]')" = '"OBSERVE"'
sh_rec "find /srv/jarvis/state -mindepth 1 -printf '%u:%g %m %p\n'"
check A24-modes "state files still jarvis-state:jarvis-state 600" bash -c "! grep -v '^jarvis-state:jarvis-state 600 ' '$REC_O' | grep -q ."
halt_guard A24-HALT
finish
