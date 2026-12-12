#!/bin/bash
# V9-1 (interlock part; COUNCIL-b6r1-interlock-v2-r1 Condition 6, V9-3-interlock proof requirement): "V9-1 installs the
# reviewed Stage 9 platform unit and Stage 9i interlock under HALT, without enabling the platform."
# Stage 9 directories per F-A18 (as g18-units-halt.sh, preserving any existing record), the platform unit of record
# from units.tar (installed, never enabled, never started here), then Stage 9i (il-lib.sh il_install: exact reviewed
# bytes under verified HALT + RESTART_BLOCK, enrolled, quiescent). Nothing here touches HALT or RESTART_BLOCK.
source /opt/b6r1proof/lib.sh
source /opt/b6r1proof/il-lib.sh
halt_guard V9-1i-HALT-before
rec tar -x -C "$UP" -f "$UP/units.tar"
rec stat -c '%U:%G %a %F %n' /srv/jarvis-repos /var/lib/jarvis-interlock
verdict V9-1i-rwpaths-before RECORDED "$(tr '\n' ';' <"$REC_O") $(tr '\n' ';' <"$REC_E")"
if [ -e /var/lib/jarvis-interlock ] || [ -L /var/lib/jarvis-interlock ]; then
  rec ls -la /var/lib/jarvis-interlock
  verdict V9-1i-interlock-existing RECORDED "existing /var/lib/jarvis-interlock kept as is: $(tr '\n' ';' <"$REC_O" | cut -c1-500)"
else
  rec install -d -o root -g root -m 0700 /var/lib/jarvis-interlock
fi
[ -e /srv/jarvis-repos ] || [ -L /srv/jarvis-repos ] || rec install -d -o jarvis -g jarvis -m 0750 /srv/jarvis-repos
dir_is() { [ -d "$1" ] && [ ! -L "$1" ] && [ "$(stat -c '%U:%G %a %F' "$1")" = "$2 $3 directory" ]; }
ok=1
dir_is /srv/jarvis-repos jarvis:jarvis 750 || ok=0
dir_is /var/lib/jarvis-interlock root:root 700 || ok=0
check V9-1i-dirs "Stage 9 dirs: /srv/jarvis-repos jarvis:jarvis 0750, /var/lib/jarvis-interlock root:root 0700 (real, non-symlink)" test "$ok" = 1
if [ "$ok" != 1 ]; then verdict V9-1i FAIL "STOP: Stage 9 directory mismatch; nothing installed (F-A18)"; halt_guard V9-1i-HALT; finish; fi
[ ! -e "$IL_UNITDIR/$PLAT" ] && [ ! -L "$IL_UNITDIR/$PLAT" ] || { verdict V9-1i FAIL "STOP: $PLAT already installed (unexpected residue)"; halt_guard V9-1i-HALT; finish; }
rec install -o root -g root -m 0644 "$UP/deploy/systemd/jarvis-platform.service" "$IL_UNITDIR/$PLAT"
rec systemctl daemon-reload
check V9-1i-unit "platform unit of record installed byte-identical to the commit (units.tar)" cmp -s "$UP/deploy/systemd/jarvis-platform.service" "$IL_UNITDIR/$PLAT"
rec systemctl is-enabled "$PLAT"; check V9-1i-unit-not-enabled "platform not enabled ($(cat "$REC_O"))" test "$(cat "$REC_O")" != enabled
rec systemctl is-active "$PLAT"; check V9-1i-unit-inactive "platform not active ($(cat "$REC_O"))" test "$(cat "$REC_O")" != active
il_install V9-1i && verdict V9-1i PASS "Stage 9 platform unit + Stage 9i interlock installed under HALT (exact reviewed bytes, effective configuration verified, not enabled)" \
  || verdict V9-1i FAIL "Stage 9i not verified on Clone B"
il_inventory v91i
halt_guard V9-1i-HALT
rm -f -- "$OUT/V9-1I-INSTALLED"
[ "$FAILED" = 0 ] && touch "$OUT/V9-1I-INSTALLED"
finish
