#!/bin/bash
# A20 F-094 under HALT (real sweep unit -> exit 3; Stage 9b confinement minus ExecStartPre -> exit 2, role-scoped
# preflight); A21 inside that confinement: PING state.sock ok, workspace EROFS, data writable.
source /opt/b6r1proof/lib.sh
U=jarvis-reconciliation-sweep.service
CONF=(-p NoNewPrivileges=yes -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes -p ReadWritePaths=/srv/jarvis/data
      -p ProtectKernelTunables=yes -p ProtectKernelModules=yes -p ProtectControlGroups=yes -p RestrictSUIDSGID=yes
      -p LockPersonality=yes -p CapabilityBoundingSet= -p MemoryMax=512M -p CPUQuota=50% -p TasksMax=32
      -p EnvironmentFile=/etc/jarvis/jarvis.env -p WorkingDirectory=/srv/jarvis/app)
t0=$(date +%s); sleep 1
rec systemctl start "$U"; st=$REC_RC
rec systemctl show -p ExecStartPre -p Result "$U"
check A20-real-unit "real sweep unit start fails (rc=$st), ExecStartPre status=3" bash -c "[ $st != 0 ] && grep -Eq 'status=3(/|[^0-9]|$)' '$REC_O'"
rec systemd-run --wait --pipe --collect --quiet --uid=jarvis --gid=jarvis "${CONF[@]}" "$VPY" -B -m core.reconciliation_sweep
cp "$REC_O" "$OUT/A20-sweep.txt"
check A20-rc "exit $REC_RC (expect 2)" test "$REC_RC" = 2
# Field paths resolved against b1/p1-sweep-preflight 2613c27: sweep main prints {"preflight": <report>, "swept": false}
# (core/reconciliation_sweep.py:145,207-208); report keys role/blockers/checks (core/bootstrap.py:356,433-434).
J="/usr/bin/python3 -I -B $KIT/helpers.py jget"
check A20-role "preflight.role == reconciliation_sweep" test "$($J "$REC_O" 'd["preflight"]["role"]' 2>/dev/null)" = '"reconciliation_sweep"'
check A20-ws "preflight.checks.workspace_writable == false" test "$($J "$REC_O" 'd["preflight"]["checks"]["workspace_writable"]' 2>/dev/null)" = false
check A20-swept "swept == false" test "$($J "$REC_O" 'd["swept"]' 2>/dev/null)" = false
check A20-no-ws-blocker "no 'workspace not writable' blocker" bash -c "! grep -q 'workspace not writable' '$REC_O'"
nb=$(/usr/bin/python3 -I -B "$KIT/helpers.py" jget "$REC_O" 'd["preflight"]["blockers"]' 2>/dev/null || echo '?')
check A20-only-halt "exactly the HALT blocker: $nb [ASSUMPTION A-14: JSON has preflight.blockers]" \
  test "$nb" = '["kill switch halted: halt file present: /etc/jarvis/HALT; halt file present: /etc/jarvis/HALT"]'
sleep 1
# r5 (COUNCIL-b6r1-a14-apparmor-r2 condition 5, exact text): "Require successful journal capture and absence of both
# SWEEP_PASS and STATE-WRITER-SWEEP in the applicable negative window." Window = t0 .. now (A20 real unit + transient run).
jcap A20-journal-capture "$OUT/A20-writer-journal.txt" "$t0" jarvis-state-writer.service
check A20-no-sweep-pass "journal captured and the writer journal has no SWEEP_PASS and no STATE-WRITER-SWEEP" bash -c "[ '$JCAP_OK' = 1 ] && ! grep -Eq 'SWEEP_PASS|STATE-WRITER-SWEEP' '$OUT/A20-writer-journal.txt'"
# ---- A21 ----
rec systemd-run --wait --pipe --collect --quiet --uid=jarvis --gid=jarvis "${CONF[@]}" "$VPY" -B "$KIT/helpers.py" confined_probe
cp "$REC_O" "$OUT/A21.json"
check A21-ping "PING on state.sock ok inside the confinement" grep -q '\\"ok\\": true' "$REC_O"
check A21-workspace "workspace write -> EROFS" out_has '"workspace": {"errname": "EROFS"'
check A21-data "data write ok" out_has '"data": "WRITE_OK"'
halt_guard A21-HALT
finish
