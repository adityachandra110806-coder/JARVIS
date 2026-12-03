# Gate B VM (interim evidence): state capture for STAGE 13 test 5 (reboot persistence). Run before and after reboot.
echo "boot_id=$(cat /proc/sys/kernel/random/boot_id)"; uptime
echo "== markers =="; ls -l /etc/jarvis/; ls /etc/systemd/system/*.d/90-backup-inhibit.conf
echo "== core.bootstrap status (as jarvis, Stage 5 env) =="
cd /srv/jarvis/app
sudo -u jarvis bash -c 'set -a; source /etc/jarvis/jarvis.env; set +a; exec "$@"' bash \
  /srv/jarvis/venv/bin/python -m core.bootstrap status
echo "== units =="
for u in jarvis.service jarvis-reconciliation-sweep.service jarvis-reconciliation-sweep.timer; do
  echo "$u: $(systemctl is-active -- $u) / $(systemctl is-enabled -- $u)"
done
echo "== jarvis.service Started entries this boot =="
sudo journalctl -b -u jarvis.service --no-pager | grep -c Started || true
echo "== ufw =="; sudo ufw status | head -1
echo "== test 4 again =="; sudo -u jarvis rm /etc/jarvis/HALT; echo "rm-exit=$?"; sudo test -f /etc/jarvis/HALT && echo HALT-present
