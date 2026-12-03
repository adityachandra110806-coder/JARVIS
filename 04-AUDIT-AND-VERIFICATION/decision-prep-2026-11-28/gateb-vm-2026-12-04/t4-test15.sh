# Gate B VM (interim evidence): STAGE 13 test 15 (HARDWARE_RUNBOOK.md:1377-1399)
# Peer = the laptop (accepted deviation 2026-12-01), reached from the guest at the VirtualBox NAT address 10.0.2.2.
set -u
since=$(date '+%Y-%m-%d %H:%M:%S')
( set -euo pipefail
PEER=10.0.2.2
sudo -u jarvis curl --noproxy '*' --fail --max-time 5 "http://$PEER:80/health"
probe_rc=0
sudo -u jarvis curl --noproxy '*' --fail --max-time 5 "http://$PEER:8080/health" || probe_rc=$?
echo "blocked-probe-exit=$probe_rc"
case "$probe_rc" in
  7|28) ;;  # Connection failure or timeout. Confirm the UFW denial below.
  *) echo "FAIL: unexpected blocked-probe exit $probe_rc" >&2; exit 1 ;;
esac
)
echo "test15-block-exit=$?"
echo "== UFW denial evidence (outbound to 10.0.2.2:8080) =="
sleep 2
sudo journalctl -k --since "$since" --no-pager | grep 'UFW BLOCK' | grep 'DST=10.0.2.2' | grep 'DPT=8080' | tail -3
n=$(sudo journalctl -k --since "$since" --no-pager | grep 'UFW BLOCK' | grep 'DST=10.0.2.2' | grep -c 'DPT=8080')
echo "ufw-block-lines-8080=$n"
echo "T4-DONE"
