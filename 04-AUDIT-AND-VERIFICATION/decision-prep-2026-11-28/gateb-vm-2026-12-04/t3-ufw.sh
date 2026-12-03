# Gate B VM (interim evidence): RUNBOOK STAGE 11 (HARDWARE_RUNBOOK.md:921-929)
# Accepted deviation (Aditya 2026-12-01): extra rule allowing SSH from 10.0.2.2 (VirtualBox NAT host).
# Safety net: a transient timer disables UFW after 10 min unless the laptop cancels it after confirming SSH still works.
set -u
sudo systemd-run --unit=gateb-ufw-safety --on-active=600 /usr/sbin/ufw disable
sudo ufw default deny incoming
sudo ufw default deny outgoing
sudo ufw allow in from 192.168.0.0/16 to any port 22    # your LAN only
sudo ufw allow in from 10.0.2.2 to any port 22          # DEVIATION: VirtualBox NAT host (accepted 2026-12-01)
sudo ufw allow out 53                                    # DNS
sudo ufw allow out 80
sudo ufw allow out 443
sudo ufw logging low                                     # needed for the test 15 [UFW BLOCK] evidence
sudo ufw --force enable
sudo ufw status verbose
echo "T3-DONE"
