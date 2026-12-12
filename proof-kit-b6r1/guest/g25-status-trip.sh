#!/bin/bash
# A25 HALT still asserted; A26 fresh SafetyReader status as jarvis; A27 trip via SafetyReader (LAST state change).
# The A27 enrollment re-runs (verify -> 4, commit -> 4) are host-streamed by the driver afterwards.
source /opt/b6r1proof/lib.sh
J="/usr/bin/python3 -I -B $KIT/helpers.py jget"
RJ() { sudo -u jarvis bash -c "set -a; source /etc/jarvis/jarvis.env; set +a; cd /srv/jarvis/app; exec $VPY -B $KIT/helpers.py reader $1"; }
# ---- A25 ----
check A25-mode "HALT root:root 644 1" test "$(stat -c '%U:%G %a %h' "$HALT")" = "root:root 644 1"
halt_guard A25
# ---- A26 ----
rec RJ status; cp "$REC_O" "$OUT/A26.json"
check A26 "sources == [halt_file] ($(head -c 300 "$REC_O"))" test "$($J "$OUT/A26.json" 'd["sources"]')" = '["halt_file"]'
# ---- A27 ----
t0=$(date +%s); sleep 1
rec RJ trip; cp "$REC_O" "$OUT/A27.json"
check A27-code "trip code TRIPPED" out_re '"code": "?(TRIPPED|TripCode.TRIPPED)'
sed -n 2p "$REC_O" >"$OUT/A27-after.json"
for s in database witness halt_file process_latch; do
  check "A27-source-$s" "post-trip sources include $s" grep -q "\"$s\"" "$OUT/A27-after.json"
done
rec sudo -u jarvis /usr/bin/python3 -I -B "$PC" call --sock control --verb SAFETY_STATUS --args "{\"nonce\":\"$(head -c16 /dev/urandom | od -An -tx1 | tr -d ' \n')\"}"
cp "$REC_O" "$OUT/A27-status.json"
check A27-confirmed "SAFETY_STATUS db.switch TRIPPED and witness.state TRIPPED" \
  bash -c "grep -q '\"switch\": \"TRIPPED\"' '$REC_O' && grep -q '\"state\": \"TRIPPED\"' '$REC_O'"
# DB updated_by, read as jarvis-state (umask 077). A-18 resolved: table safety_state(key, value, updated_at,
# updated_by) in core/safety.py:30-34 (b6r1/a-layout-v2); the writer trips with by="jarvis-peer:"+by (state_writer.py:662).
rec runuser -u jarvis-state -- bash -c "umask 077; exec /usr/bin/python3 -I -c \"import sqlite3;c=sqlite3.connect('file:/srv/jarvis/safety/jarvis_safety.db?mode=ro',uri=True);print([r for r in c.execute('select * from safety_state')])\""
check A27-updated_by "DB updated_by = jarvis-peer:proof" out_has 'jarvis-peer:proof'
sleep 1; jctl_since "$t0" -u jarvis-state-writer.service >"$OUT/A27-writer-journal.txt" 2>&1 || true
# K-4 / Council N-1 "writer journal records TRIP from uid jarvis": c5799d9 core/state_writer.py:731-744 writes exactly one
# STATE-WRITER-TRIP peer_uid=<u> peer_pid=<p> code=<C> epoch=<n|-> correlation_id=<32hex|-> reason_len=<n> reason_sha256=<64hex>
# over the normalized reason ("vm proof": 8 characters). Full-line regex on the message text.
wj_since "$t0" >"$OUT/A27-writer-journal.cat" 2>&1 || true
rs=$(printf '%s' 'vm proof' | sha256sum | cut -d' ' -f1); ju=$(jarvis_uid)
ntrip=$(grep -c '^STATE-WRITER-TRIP ' "$OUT/A27-writer-journal.cat" || true)
check A27-journal "exactly one STATE-WRITER-TRIP line (got $ntrip): peer_uid=$ju (jarvis) code=TRIPPED reason_len=8 reason_sha256=$rs" \
  bash -c "[ '$ntrip' = 1 ] && grep -Eqx 'STATE-WRITER-TRIP peer_uid=$ju peer_pid=[0-9]+ code=TRIPPED epoch=[0-9]+ correlation_id=[0-9a-f]{32} reason_len=8 reason_sha256=$rs' '$OUT/A27-writer-journal.cat'"
check A27-journal-no-refusal "no STATE-WRITER-REFUSAL verb=TRIP in the writer journal" bash -c "! grep -q 'STATE-WRITER-REFUSAL .*verb=TRIP' '$OUT/A27-writer-journal.txt'"
check A27-HALT-mode "HALT still root:root 644 1" test "$(stat -c '%U:%G %a %h' "$HALT")" = "root:root 644 1"
halt_guard A27-HALT
finish
