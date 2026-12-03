# Gate B VM (interim evidence): RUNBOOK STAGE 9 + 9b (HARDWARE_RUNBOOK.md:516-690; directives verbatim, the 9b files' comment lines omitted), then Stage 13 test 4
set -u
echo "== STAGE 9: jarvis.service =="
sudo tee /etc/systemd/system/jarvis.service >/dev/null <<'EOF'
[Unit]
Description=JARVIS
After=network-online.target

[Service]
Type=simple
User=jarvis
Group=jarvis
EnvironmentFile=/etc/jarvis/jarvis.env
WorkingDirectory=/srv/jarvis/app

# Refuse to start if the halt file is present. Belt to the code's braces.
# The message and exit status 3 make the refusal attributable (Stage 13, test 1).
ExecStartPre=/bin/sh -c 'if test -f /etc/jarvis/HALT; then echo "JARVIS-HALT-REFUSAL: /etc/jarvis/HALT present" >&2; exit 3; fi'
ExecStart=/srv/jarvis/venv/bin/python -m main

Restart=on-failure
RestartSec=10

# --- OS-level confinement. These do the enforcing, not the Python. ---
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true
CapabilityBoundingSet=
MemoryMax=4G
CPUQuota=200%
TasksMax=256

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/jarvis.service; echo "verify-jarvis-exit=$?"

echo "== STAGE 9b: sweep service + timer =="
sudo tee /etc/systemd/system/jarvis-reconciliation-sweep.service >/dev/null <<'EOF'
[Unit]
Description=JARVIS reconciliation sweep (RecoveryGuard leg heartbeat)
After=network-online.target

[Service]
Type=oneshot
User=jarvis
Group=jarvis
EnvironmentFile=/etc/jarvis/jarvis.env
WorkingDirectory=/srv/jarvis/app

ExecStartPre=/bin/sh -c 'if test -f /etc/jarvis/HALT; then echo "JARVIS-HALT-REFUSAL: /etc/jarvis/HALT present" >&2; exit 3; fi'
ExecStart=/srv/jarvis/venv/bin/python -m core.reconciliation_sweep

NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/srv/jarvis/data
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true
CapabilityBoundingSet=
MemoryMax=512M
CPUQuota=50%
TasksMax=32
EOF
sudo tee /etc/systemd/system/jarvis-reconciliation-sweep.timer >/dev/null <<'EOF'
[Unit]
Description=Run the JARVIS reconciliation sweep every 5 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
EOF
( set -euo pipefail
sudo systemd-analyze verify /etc/systemd/system/jarvis-reconciliation-sweep.service \
  /etc/systemd/system/jarvis-reconciliation-sweep.timer
sudo systemctl daemon-reload
)
echo "stage9b-exit=$?"

echo "== STAGE 9/9b STOP-check: all inactive; disabled/disabled/static =="
for u in jarvis.service jarvis-reconciliation-sweep.service jarvis-reconciliation-sweep.timer; do
  printf '%s: ' "$u"; systemctl is-active -- "$u"; printf '%s: ' "$u"; systemctl is-enabled -- "$u"
done

echo "== STAGE 13 test 4: JARVIS cannot self-clear (expect Permission denied) =="
sudo -u jarvis rm /etc/jarvis/HALT; rc=$?
echo "test4-rm-exit=$rc"
if [ "$rc" -ne 0 ] && sudo test -f /etc/jarvis/HALT; then echo "PASS: test 4"; else echo "FAIL: test 4"; fi
echo "T2-DONE"
