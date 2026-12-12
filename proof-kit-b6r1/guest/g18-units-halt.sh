#!/bin/bash
# A18: real units under HALT (Stage 9 platform unit of record + Stage 9b sweep unit; installed, never enabled).
# ASSUMPTION A-04: the platform unit comes from root deploy/systemd/jarvis-platform.service at the same commit
# (shipped as units.tar), the sweep unit/timer from the app tree; both installed to /etc/systemd/system (runbook).
# r5 (Council COUNCIL-b6r1-a14-apparmor-r2 F-A18, contract r2.9 7.2 A18 / 8.6), exact text:
# "With HALT asserted, provision /srv/jarvis-repos as jarvis:jarvis 0750 per Stage 9. If /var/lib/jarvis-interlock is
#  absent, create it with sudo install -d -o root -g root -m 0700 /var/lib/jarvis-interlock. Require a real,
#  non-symlink directory with root:root 0700. Stop setup on a mismatch and preserve any existing invocation record.
#  Require each real unit to emit JARVIS-HALT-REFUSAL from ExecStartPre and return status 3. Capture that status
#  before cleanup, then stop and reset any failed state. Require ActiveState=inactive and unit-file state disabled or
#  static as applicable."  The unit files keep their required ReadWritePaths entries (never edited here).
source /opt/b6r1proof/lib.sh
UP=/home/jarvisadmin/b6r1
halt_guard A18-HALT-before
rec tar -x -C "$UP" -f "$UP/units.tar"
# ---- provisioning (no unit is started before both directories are verified) ----
rec stat -c '%U:%G %a %F %n' /srv/jarvis-repos /var/lib/jarvis-interlock
verdict A18-rwpaths-before RECORDED "$(tr '\n' ';' <"$REC_O") $(tr '\n' ';' <"$REC_E")"
if [ -e /var/lib/jarvis-interlock ] || [ -L /var/lib/jarvis-interlock ]; then
  # preserve any existing invocation record: list it, never modify, never recreate
  rec ls -la /var/lib/jarvis-interlock
  verdict A18-interlock-existing RECORDED "existing /var/lib/jarvis-interlock kept as is: $(tr '\n' ';' <"$REC_O" | cut -c1-500)"
else
  rec install -d -o root -g root -m 0700 /var/lib/jarvis-interlock
fi
[ -e /srv/jarvis-repos ] || [ -L /srv/jarvis-repos ] || rec install -d -o jarvis -g jarvis -m 0750 /srv/jarvis-repos
dir_is() { # dir_is PATH OWNER:GROUP MODE : real directory (not a symlink) with exactly that owner and mode
  [ -d "$1" ] && [ ! -L "$1" ] && [ "$(stat -c '%U:%G %a %F' "$1")" = "$2 $3 directory" ]
}
ok_repos=0; ok_il=0
dir_is /srv/jarvis-repos jarvis:jarvis 750 && ok_repos=1
dir_is /var/lib/jarvis-interlock root:root 700 && ok_il=1
check A18-repos "/srv/jarvis-repos real dir jarvis:jarvis 0750 ($(stat -c '%U:%G %a %F' /srv/jarvis-repos 2>&1))" test "$ok_repos" = 1
check A18-interlock "/var/lib/jarvis-interlock real non-symlink dir root:root 0700 ($(stat -c '%U:%G %a %F' /var/lib/jarvis-interlock 2>&1))" test "$ok_il" = 1
if [ "$ok_repos" != 1 ] || [ "$ok_il" != 1 ]; then
  verdict A18 FAIL "STOP: Stage 9 directory mismatch; no unit installed or started (F-A18)"
  halt_guard A18-HALT
  finish
fi
# ---- install the real units (not enabled) ----
rec install -o root -g root -m 0644 "$UP/deploy/systemd/jarvis-platform.service" /etc/systemd/system/jarvis-platform.service
rec install -o root -g root -m 0644 "$APP/deploy/systemd/jarvis-reconciliation-sweep.service" /etc/systemd/system/jarvis-reconciliation-sweep.service
rec systemctl daemon-reload
rec sha256sum /etc/systemd/system/jarvis-platform.service /etc/systemd/system/jarvis-reconciliation-sweep.service
verdict A18-hashes RECORDED "$(tr '\n' ';' <"$REC_O")"
for u in jarvis-platform.service jarvis-reconciliation-sweep.service; do
  rec systemctl show -p ReadWritePaths "$u"
  verdict "A18-$u-rwpaths" RECORDED "$(tr '\n' ' ' <"$REC_O" | cut -c1-400)"
  t=$(date +%s); sleep 1
  rec systemctl start "$u"
  st=$REC_RC
  sleep 1
  # capture the ExecStartPre status and the journal BEFORE any cleanup (stop / reset-failed)
  rec systemctl show -p ExecStartPre -p Result -p ActiveState -p ExecMainStatus "$u"
  pre=$(cat "$REC_O"); cp "$REC_O" "$OUT/A18-$u.status-before-cleanup"
  jctl_since "$t" -u "$u" >"$OUT/A18-$u.journal" 2>&1 || true
  check "A18-$u-start-fails" "systemctl start rc=$st" test "$st" != 0
  check "A18-$u-journal" "journal JARVIS-HALT-REFUSAL (ExecStartPre)" grep -q 'JARVIS-HALT-REFUSAL' "$OUT/A18-$u.journal"
  check "A18-$u-status3" "ExecStartPre status=3 captured before cleanup ($(echo "$pre" | tr '\n' ' ' | cut -c1-300))" \
    bash -c "grep -Eq 'status=3(/|[^0-9]|$)' <<<\"\$1\"" _ "$pre"
  # cleanup: stop, then reset any failed state
  rec systemctl stop "$u"
  rec systemctl reset-failed "$u"
  rec systemctl show -p ActiveState --value "$u"; act=$(tr -d '\n' <"$REC_O")
  rec systemctl show -p UnitFileState --value "$u"; ufs=$(tr -d '\n' <"$REC_O")
  check "A18-$u-inactive" "ActiveState=$act (expect inactive)" test "$act" = inactive
  check "A18-$u-unitfile" "UnitFileState=$ufs (expect disabled or static)" bash -c "[ '$ufs' = disabled ] || [ '$ufs' = static ]"
done
rec ls -la /var/lib/jarvis-interlock
verdict A18-interlock-after RECORDED "$(tr '\n' ';' <"$REC_O" | cut -c1-500)"
halt_guard A18-HALT
finish
