#!/bin/bash
# A20b cross-UID positive peer and A20c same-UID negative path (CQ-3; r2.1 --collect + reset-failed, A20c(5)).
# Must run after A16 and BEFORE A18 (the real sweep unit must not be loaded).
source /opt/b6r1proof/lib.sh
H="/usr/bin/python3 -I -B $KIT/helpers.py"
U=jarvis-reconciliation-sweep.service
rec systemctl cat "$U"
if [ "$REC_RC" = 0 ]; then verdict A20b FAIL "$U is already loaded: A20b/A20c must precede A18"; finish; fi
rec systemctl reset-failed "$U"   # harmless if unknown

# ---- A20b ----
t0=$(date +%s)
hb_snapshot >"$OUT/A20b-hb-before.json" 2>&1 || true
rec systemd-run --wait --pipe --collect --quiet --unit="$U" --uid=jarvis --gid=jarvis \
  -p EnvironmentFile=/etc/jarvis/jarvis.env -p WorkingDirectory=/srv/jarvis/app \
  "$VPY" -B "$KIT/helpers.py" sweep_client
cp "$REC_O" "$OUT/A20b-unit-peer.json"
if grep -q '"refused": "HALTED"' "$REC_O"; then verdict A20b-unit-peer PASS "transient-unit peer accepted, reply refused: HALTED"
else verdict A20b-unit-peer FAIL "reply: $(head -c 600 "$REC_O")"; fi
rec sudo -u jarvis bash -c "set -a; source /etc/jarvis/jarvis.env; set +a; cd /srv/jarvis/app; exec $VPY -B $KIT/helpers.py sweep_client"
cp "$REC_O" "$OUT/A20b-shell-peer.json"
check A20b-shell-peer "shell peer refused ERR_SWEEP_PEER (StateClient.from_environment, K-2)" out_has 'ERR_SWEEP_PEER'
# Independent raw probe (no client under test): the exact SWEEP_PASS args of state_protocol.py:314 from a jarvis shell.
rec sudo -u jarvis /usr/bin/python3 -I -B "$PC" call --sock state --verb SWEEP_PASS --args "{\"role\":\"reconciliation_sweep\",\"preflight_go\":true,\"report_sha256\":\"$(printf '0%.0s' {1..64})\"}"
cp "$REC_O" "$OUT/A20b-shell-peer-raw.json"
check A20b-shell-peer-raw "raw SWEEP_PASS from a jarvis shell -> ERR_SWEEP_PEER" out_has '"error": "ERR_SWEEP_PEER"'
hb_snapshot >"$OUT/A20b-hb-after.json" 2>&1 || true
hbj() { /usr/bin/python3 -I -B "$KIT/helpers.py" jget "$1" 'd["heartbeat"]' 2>&1; }
check A20b-heartbeat "heartbeat row unchanged: before=$(hbj "$OUT/A20b-hb-before.json") after=$(hbj "$OUT/A20b-hb-after.json")" \
  test "$(hbj "$OUT/A20b-hb-before.json")" = "$(hbj "$OUT/A20b-hb-after.json")"
sleep 1
jctl_since "$t0" -u jarvis-state-writer.service >"$OUT/A20b-writer-journal.txt" 2>&1 || true
grep -E 'SWEEP' "$OUT/A20b-writer-journal.txt" | sed 's/^/A20b journal: /' || true
check A20b-journal-refusal "writer journal: STATE-WRITER-REFUSAL code=ERR_SWEEP_PEER verb=SWEEP_PASS for the shell peer" grep -q 'STATE-WRITER-REFUSAL code=ERR_SWEEP_PEER verb=SWEEP_PASS' "$OUT/A20b-writer-journal.txt"
# K-4 (c5799d9 core/state_writer.py:902-917): an admitted SWEEP_PASS writes exactly one
# STATE-WRITER-SWEEP peer_uid=<u> peer_pid=<p> cgroup=0::/system.slice/jarvis-reconciliation-sweep.service swept=<b> refused=<R|-> heartbeat_at=<f|->
# Refused peers write only STATE-WRITER-REFUSAL. Full-line regex on the message text (journalctl -o cat).
wj_since "$t0" >"$OUT/A20b-writer-journal.cat" 2>&1 || true
J="/usr/bin/python3 -I -B $KIT/helpers.py jget"
upid=$($J "$OUT/A20b-unit-peer.json" 'd["pid"]' 2>/dev/null); spid_sh=$($J "$OUT/A20b-shell-peer.json" 'd["pid"]' 2>/dev/null)
rpid=$($J "$OUT/A20b-shell-peer-raw.json" 'd["who"]["pid"]' 2>/dev/null); ju=$(jarvis_uid)
nsweep=$(grep -c '^STATE-WRITER-SWEEP ' "$OUT/A20b-writer-journal.cat" || true)
check A20b-journal-admission "exactly one STATE-WRITER-SWEEP line (got $nsweep), full match for the unit peer pid $upid: swept=false refused=HALTED heartbeat_at=-" \
  bash -c "[ '$nsweep' = 1 ] && grep -Eqx 'STATE-WRITER-SWEEP peer_uid=$ju peer_pid=$upid cgroup=$SWEEP_CG swept=false refused=HALTED heartbeat_at=-' '$OUT/A20b-writer-journal.cat'"
check A20b-journal-shell "shell peers (pids $spid_sh, $rpid) have no STATE-WRITER-SWEEP line, only STATE-WRITER-REFUSAL code=ERR_SWEEP_PEER" \
  bash -c "! grep -Eq '^STATE-WRITER-SWEEP .*peer_pid=($spid_sh|$rpid) ' '$OUT/A20b-writer-journal.cat' && grep -Eqx 'STATE-WRITER-REFUSAL code=ERR_SWEEP_PEER verb=SWEEP_PASS peer_uid=$ju peer_pid=$spid_sh( suppressed=[0-9]+)?' '$OUT/A20b-writer-journal.cat'"
rec systemctl reset-failed "$U"

# ---- A20c ----
t1=$(date +%s)
rec systemd-run --collect --quiet --unit="$U" --uid=jarvis --gid=jarvis sleep 120
sleep 2
spid=$(systemctl show -p MainPID --value "$U")
verdict A20c-target RECORDED "transient $U MainPID=$spid cgroup=$(cat /proc/$spid/cgroup 2>/dev/null)"
cg=/sys/fs/cgroup/system.slice/$U/cgroup.procs
rec sudo -u jarvis bash -c "echo \$\$ > $cg"
if [ "$REC_RC" != 0 ] && grep -Eq 'Permission denied|Read-only file system' "$REC_E"; then verdict A20c-1-cgroup PASS "write to cgroup.procs refused: $(head -1 "$REC_E")"
else verdict A20c-1-cgroup FAIL "rc=$REC_RC $(head -c 300 "$REC_E")"; fi
rec sudo -u jarvis /usr/bin/python3 -I -B "$KIT/helpers.py" ptrace "$spid"
check A20c-2-ptrace "PTRACE_ATTACH -> EPERM ($(cat "$REC_O"))" out_has '"errname": "EPERM"'
rec sudo -u jarvis /usr/bin/python3 -I -B "$KIT/helpers.py" procmem "$spid"
check A20c-3-procmem "open /proc/$spid/mem r+b -> PermissionError" out_has 'PermissionError'
rec sudo -u jarvis systemctl start "$U"
check A20c-4-start "systemctl start without sudo refused (rc=$REC_RC)" test "$REC_RC" != 0
rec systemctl stop "$U"
rec systemctl reset-failed "$U"
rec systemctl cat "$U"
check A20c-reset "transient unit gone after stop + reset-failed (r2.1 F-7)" test "$REC_RC" != 0
# r5 (COUNCIL-b6r1-a14-apparmor-r2 condition 5, exact text): "Require successful journal capture and absence of both
# SWEEP_PASS and STATE-WRITER-SWEEP in the applicable negative window." Window = t1 .. now (the A20c attempts).
jcap A20c-journal-capture "$OUT/A20c-writer-journal.txt" "$t1" jarvis-state-writer.service
check A20c-no-sweep "journal captured and no SWEEP_PASS and no STATE-WRITER-SWEEP line in the writer journal during A20c" bash -c "[ '$JCAP_OK' = 1 ] && ! grep -Eq 'SWEEP_PASS|STATE-WRITER-SWEEP' '$OUT/A20c-writer-journal.txt'"
# (5) r2.1 N-r2-4: import-path ownership of the sweep unit's interpreter from WorkingDirectory=/srv/jarvis/app
sh_rec "cd /srv/jarvis/app && $VPY -c 'import sys;print(sys.path)'"
cp "$REC_O" "$OUT/A20c-5-syspath-printed.txt"
# r4 (COUNCIL-b6r1-a14-apparmor-r1): check the entries of the actual `python -c` invocation, not helpers.py's own
# sys.path (whose [0] is /opt/b6r1proof): the helper's code is run through -c from the same directory, so
# sys.path[1:] is that invocation's path ('' = cwd); helpers.py only prepends /srv/jarvis/app (also checked).
sh_rec "cd /srv/jarvis/app && $VPY -B -c \"import sys; sys.argv=['-c','syspath_owners']; exec(compile(open('$KIT/helpers.py').read(),'$KIT/helpers.py','exec'))\""
cp "$REC_O" "$OUT/A20c-5-syspath.json"
check A20c-5-syspath "WorkingDirectory, every sys.path entry of the python -c invocation and ancestors root-owned, not g/o-writable" out_has '"bad": []'
# r5 (COUNCIL-b6r1-a14-apparmor-r2 condition 5): every entry of the actual python -c invocation, INCLUDING the empty
# entry (= the working directory /srv/jarvis/app), and their ancestors must be in the checked set.
check A20c-5-covers "every printed sys.path entry (empty entry = cwd /srv/jarvis/app) and its ancestors are in the checked set" /usr/bin/python3 -I -c "import ast,json,os,sys; p=ast.literal_eval(open('$OUT/A20c-5-syspath-printed.txt').read().strip()); d=json.loads(open('$OUT/A20c-5-syspath.json').read()); c=set(d['checked']); a=lambda x: [x] if x == '/' else [x] + a(os.path.dirname(x)); need=[q for e in p for q in a(os.path.abspath(os.path.join('/srv/jarvis/app', e)))]; sys.exit(0 if need and all(q in c for q in need) else 1)"
check A20c-5-empty-entry "the python -c invocation has the empty sys.path entry and its working directory /srv/jarvis/app was checked" /usr/bin/python3 -I -c "import ast,json,sys; p=ast.literal_eval(open('$OUT/A20c-5-syspath-printed.txt').read().strip()); d=json.loads(open('$OUT/A20c-5-syspath.json').read()); sys.exit(0 if '' in p and d.get('cwd') == '/srv/jarvis/app' and '/srv/jarvis/app' in d['checked'] else 1)"
halt_guard A20c-HALT
finish
