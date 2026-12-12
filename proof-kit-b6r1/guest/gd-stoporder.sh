#!/bin/bash
# gd-stoporder.sh [TRIALS] - COUNCIL-b6r1-interlock-v2-r2 Condition 3, the corrected stop-order proof (replaces the
# flawed sdprobe 5a/5b stimulus "systemctl stop wr pl", which submits one manager call per unit). Stand-ins only: no
# JARVIS unit, flag or state is touched. Runs on the authorized diag clone (rehearsal) and on the throwaway live-test
# clone (Test-InterlockKit-1212.ps1). LF, no BOM.
#   sdprobe-wr.service  writer stand-in: records WR-TERM (CLOCK_MONOTONIC ns) on SIGTERM
#   sdprobe-pl.service  platform stand-in: After=sdprobe-wr.service (the ordering edge under test), records PL-TERM,
#                       ExecStopPost records PL-POST-START, sleeps 3 s, records PL-POST-END (the delayed post-stop)
#   sdprobe-stop.target the ruled test-only target: Conflicts= and After= both stand-ins
# Each trial: both stand-ins confirmed live, the target inactive; ONE `systemctl start sdprobe-stop.target` (one
# transaction); the transaction's jobs captured; monotonic events judged.
#   with the edge:     PL-POST-END < WR-TERM   (platform stop incl. ExecStopPost completes before the writer's TERM)
#   negative control:  the edge removed ONLY (same delayed post-stop): WR-TERM < PL-POST-END (writer stopped while the
#                      platform stop is still outstanding)
source /opt/b6r1proof/lib.sh
source /opt/b6r1proof/il-lib.sh
N=${1:-3}
D=/run/b6r1-sdo; E=$D/events
U=/etc/systemd/system
install -d -m 0755 "$D"
cat >"$D/standin.py" <<'PY'
import os, signal, sys, time
E = "/run/b6r1-sdo/events"
role = sys.argv[1]
def ev(tag):
    with open(E, "a") as fh:
        fh.write(f"{tag} {time.clock_gettime_ns(time.CLOCK_MONOTONIC)} {os.environ.get('INVOCATION_ID', '-')}\n")
        fh.flush(); os.fsync(fh.fileno())
if role == "post":
    ev("PL-POST-START"); time.sleep(3); ev("PL-POST-END"); sys.exit(0)
tag = "WR-TERM" if role == "wr" else "PL-TERM"
signal.signal(signal.SIGTERM, lambda *_: (ev(tag), os._exit(0)))
ev(("WR" if role == "wr" else "PL") + "-START")
while True:
    time.sleep(3600)
PY
mkunits() { # mkunits with|without
  cat >"$U/sdprobe-wr.service" <<EOF
[Unit]
Description=b6r1 stop-order writer stand-in
[Service]
ExecStart=/usr/bin/python3 -I $D/standin.py wr
EOF
  { echo "[Unit]"; echo "Description=b6r1 stop-order platform stand-in"; [ "$1" = with ] && echo "After=sdprobe-wr.service"
    echo "[Service]"; echo "ExecStart=/usr/bin/python3 -I $D/standin.py pl"; echo "ExecStopPost=/usr/bin/python3 -I $D/standin.py post"; } >"$U/sdprobe-pl.service"
  printf '%s\n' '[Unit]' 'Description=Stop both systemd ordering proof stand-ins' 'Conflicts=sdprobe-pl.service sdprobe-wr.service' 'After=sdprobe-pl.service sdprobe-wr.service' >"$U/sdprobe-stop.target"
  rec systemctl daemon-reload
  rec systemctl show -p After sdprobe-pl.service
  verdict "SO-$1-units" RECORDED "sdprobe-pl After: $(cat "$REC_O" | tr '\n' ' ' | cut -c1-200)"
}
ev() { awk -v t="$1" '$1 == t {print $2; exit}' "$E"; }
trial() { # trial with|without K
  local m=$1 k=$2 s="SO-$1-$2" wt pe ok=1
  rec systemctl stop sdprobe-stop.target; rec systemctl reset-failed sdprobe-pl.service sdprobe-wr.service sdprobe-stop.target
  : >"$E"
  rec systemctl start sdprobe-wr.service sdprobe-pl.service
  for i in $(seq 1 20); do systemctl is-active --quiet sdprobe-wr.service && systemctl is-active --quiet sdprobe-pl.service && grep -q PL-START "$E" && grep -q WR-START "$E" && break; sleep 0.5; done
  check "$s-live" "both stand-ins live, target inactive before the stimulus" \
    bash -c "systemctl is-active --quiet sdprobe-wr.service && systemctl is-active --quiet sdprobe-pl.service && ! systemctl is-active --quiet sdprobe-stop.target"
  il_open "$s" || true
  rec systemctl start --no-block sdprobe-stop.target
  rec systemctl list-jobs --no-legend --no-pager
  cp "$REC_O" "$OUT/$s.jobs.txt"
  verdict "$s-jobs" RECORDED "one transaction's jobs: $(tr '\n' ';' <"$OUT/$s.jobs.txt" | cut -c1-400)"
  for i in $(seq 1 60); do
    systemctl is-active --quiet sdprobe-pl.service || systemctl is-active --quiet sdprobe-wr.service || { grep -q PL-POST-END "$E" && break; }
    sleep 0.5
  done
  il_capture "$s" "$OUT/$s.journal.json" || true
  cp "$E" "$OUT/$s.events"
  wt=$(ev WR-TERM); pe=$(ev PL-POST-END)
  [ -n "$wt" ] && [ -n "$pe" ] || ok=0
  if [ "$m" = with ]; then
    check "$s" "edge present: platform post-stop end ($pe) before writer TERM ($wt) [delta $(( ${wt:-0} - ${pe:-0} )) ns]" bash -c "[ $ok = 1 ] && [ $pe -lt $wt ]"
  else
    check "$s" "edge removed (negative control): writer TERM ($wt) while the platform stop is outstanding (post-stop end $pe) [delta $(( ${pe:-0} - ${wt:-0} )) ns]" bash -c "[ $ok = 1 ] && [ $wt -lt $pe ]"
  fi
}
for m in with without; do
  mkunits "$m"
  for k in $(seq 1 "$N"); do trial "$m" "$k"; done
done
rec systemctl stop sdprobe-stop.target sdprobe-pl.service sdprobe-wr.service
rec rm -f -- "$U/sdprobe-wr.service" "$U/sdprobe-pl.service" "$U/sdprobe-stop.target"
rec systemctl daemon-reload
rec systemctl reset-failed sdprobe-pl.service sdprobe-wr.service sdprobe-stop.target
check SO-cleanup "stand-in units removed" bash -c "[ ! -e '$U/sdprobe-pl.service' ] && [ ! -e '$U/sdprobe-wr.service' ] && [ ! -e '$U/sdprobe-stop.target' ]"
[ ! -f "$OUT/H0" ] || halt_guard SO-HALT
finish
