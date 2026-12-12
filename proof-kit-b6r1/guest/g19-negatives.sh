#!/bin/bash
# A19 negative controls (a)-(i). Each must fail closed; reverted where stated; none touches HALT.
source /opt/b6r1proof/lib.sh
J="/usr/bin/python3 -I -B $KIT/helpers.py jget"
AJ() { sudo -u jarvis /usr/bin/python3 -I -B "$PC" "$@"; }
HJ="/usr/bin/python3 -I -B $KIT/helpers.py"
# ---- (a) r5, Council COUNCIL-b6r1-a14-apparmor-r2 F-A19a (contract r2.9 7.2 A19(a)), exact text:
# "Record the original mode of /srv/jarvis/state/jarvis_autonomy.db, then set o+w under HALT. In the unchanged A17
#  confinement, verify that the file remains effectively nonwritable as jarvis. For the DAC negative control only, add
#  /srv/jarvis/state/jarvis_autonomy.db to ReadWritePaths in a separate disposable A17 transient unit. As jarvis, verify
#  effective writability without writing the file, require preflight to refuse with scope_guard_os_enforced = False
#  and scope guard is advisory, and record the exact file in ScopeGuard's writable_governance_targets. Restore and
#  verify the original mode even on failure. Rerun the unchanged A17 and require its HALT-only result."
F=/srv/jarvis/state/jarvis_autonomy.db
ORIG_MODE=$(stat -c '%a' "$F"); ORIG_ID=$(stat -c '%U:%G %a' "$F")
verdict A19a-orig RECORDED "original: $ORIG_ID $F"
restore_a19a() { chmod "$ORIG_MODE" "$F" || true; }
trap restore_a19a EXIT   # restore even if the script aborts inside (a)
halt_guard A19a-HALT-before
rec chmod o+w "$F"
verdict A19a-set RECORDED "after chmod o+w: $(stat -c '%U:%G %a' "$F")"
# unchanged A17 confinement: the o+w file stays effectively nonwritable (read-only mount of /srv/jarvis/state)
run_a17_unit '' /usr/bin/python3 -I -B "$KIT/helpers.py" writable "$F"
cp "$REC_O" "$OUT/A19a-a17-writable.json"
check A19a-a17-nonwritable "unchanged A17 confinement: $F not effectively writable as jarvis ($(head -c 200 "$REC_O" | tr -d '\n'))" \
  bash -c "[ '$REC_RC' = 0 ] && grep -Fq '\"$F\": false' '$REC_O'"
# separate disposable A17 transient unit, DAC negative control only: + $F in ReadWritePaths
run_a17_unit "$F" /usr/bin/python3 -I -B "$KIT/helpers.py" writable "$F"
cp "$REC_O" "$OUT/A19a-dac-writable.json"
check A19a-dac-writable "DAC variant: $F effectively writable as jarvis (os.access, nothing written) ($(head -c 200 "$REC_O" | tr -d '\n'))" \
  bash -c "[ '$REC_RC' = 0 ] && grep -Fq '\"$F\": true' '$REC_O'"
run_a17_unit "$F" "$VPY" -B -m core.bootstrap preflight
cp "$REC_O" "$OUT/A19a-dac-preflight.txt"
check A19a-dac-refuses "DAC variant preflight refuses (rc=$REC_RC) with scope_guard_os_enforced = False and blocker 'scope guard is advisory'" \
  bash -c "[ '$REC_RC' != 0 ] && grep -Eq '^  \[FAIL\] scope_guard_os_enforced = False$' '$REC_O' && grep -Eq '^  - scope guard is advisory' '$REC_O'"
run_a17_unit "$F" "$VPY" -B "$KIT/helpers.py" scope_report
cp "$REC_O" "$OUT/A19a-dac-scope-report.json"
wgt=$($HJ jget "$OUT/A19a-dac-scope-report.json" 'd["writable_governance_targets"]' 2>/dev/null || echo NONE)
verdict A19a-dac-targets RECORDED "ScopeGuard writable_governance_targets (DAC variant): $wgt"
check A19a-dac-names-file "writable_governance_targets contains exactly the path $F" \
  bash -c "$HJ jget '$OUT/A19a-dac-scope-report.json' '\"$F\" in d[\"writable_governance_targets\"]' 2>/dev/null | grep -qx true"
restore_a19a
trap - EXIT
check A19a-restore "original mode restored and verified: $(stat -c '%U:%G %a' "$F") (orig $ORIG_ID)" test "$(stat -c '%U:%G %a' "$F")" = "$ORIG_ID"
run_a17_preflight; cp "$REC_O" "$OUT/A19a-a17-rerun.txt"
check_goready A19a-a17-rerun
halt_guard A19a-HALT
# ---- (b) r5, F-A19b exact text: "Stop jarvis-state-writer.socket and jarvis-state-writer.service. Require both socket
# entries to be absent and A17 preflight to refuse with a blocker containing state writer unavailable: SOCKET_PATH.
# Restart the socket unit and verify PING on both sockets."
rec systemctl stop jarvis-state-writer.socket jarvis-state-writer.service
check A19b-sockets-absent "both socket entries absent after stop (RemoveOnStop=yes)" \
  bash -c '! test -e /run/jarvis-state/control.sock && ! test -L /run/jarvis-state/control.sock && ! test -e /run/jarvis-state/state.sock && ! test -L /run/jarvis-state/state.sock'
run_a17_preflight; cp "$REC_O" "$OUT/A19b-preflight.txt"
check A19b "A17 preflight refuses (rc=$REC_RC) with a blocker containing 'state writer unavailable: SOCKET_PATH'" \
  bash -c "[ '$REC_RC' != 0 ] && grep -Eq '^  - .*state writer unavailable: SOCKET_PATH' '$REC_O'"
rec systemctl start jarvis-state-writer.socket
check A19b-restart "socket restarted" systemctl is-active --quiet jarvis-state-writer.socket
for s in control state; do
  rec sudo -u jarvis /usr/bin/python3 -I -B "$PC" call --sock "$s" --verb PING; cp "$REC_O" "$OUT/A19b-ping-$s.json"
  ok=$($HJ jget "$OUT/A19b-ping-$s.json" 'd["reply"]["ok"]' 2>/dev/null || echo NONE)
  check "A19b-ping-$s" "PING on $s.sock after restart ok=$ok" test "$ok" = true
done
# ---- (c) r5, F-A19c exact text: "For every existing state DB and the enrolled safety DB, as jarvis, require
# open(path, 'r+') to fail with PermissionError and errno=EACCES. Require sqlite3.connect(path) itself to fail with
# sqlite3.OperationalError and SQLITE_CANTOPEN (unable to open database file on the proof image). Check each path and
# each operation individually. A successful connection fails the control."
mapfile -t dbs < <(find /srv/jarvis/state -maxdepth 1 -type f -name '*.db' | sort; echo /srv/jarvis/safety/jarvis_safety.db)
rec sudo -u jarvis /usr/bin/python3 -I -B "$KIT/helpers.py" deny_open "${dbs[@]}"
cp "$REC_O" "$OUT/A19c.json"
check A19c-count "paths checked: ${#dbs[@]} (state DBs + enrolled safety DB)" test "${#dbs[@]}" -ge 2
for p in "${dbs[@]}"; do
  b=$(basename "$p")
  oo=$( { $HJ jget "$OUT/A19c.json" "d[\"$p\"][\"open_rplus\"]" 2>/dev/null || true; } | head -c 300)
  co=$( { $HJ jget "$OUT/A19c.json" "d[\"$p\"][\"connect\"]" 2>/dev/null || true; } | head -c 300)
  check "A19c-open-$b" "open('$p','r+') -> PermissionError EACCES: $oo" \
    bash -c "$HJ jget '$OUT/A19c.json' 'd[\"$p\"][\"open_ok\"]' 2>/dev/null | grep -qx true"
  check "A19c-connect-$b" "sqlite3.connect('$p') -> OperationalError SQLITE_CANTOPEN: $co" \
    bash -c "$HJ jget '$OUT/A19c.json' 'd[\"$p\"][\"connect_ok\"]' 2>/dev/null | grep -qx true"
done
# ---- (d) forged requests; database, witness and lock hashes unchanged; WAL/SHM evidence (writer idle) ----
# r5, condition 5 exact text: "Require unchanged database, witness, and lock hashes. Record before and after WAL and SHM
# evidence. SHM churn and creation or removal of an empty WAL are admissible. A new or changed nonempty WAL must be
# shown to contain no new committed changes before the control passes."
snap_d() { # snap_d TAG : every regular file of the state dir and the store, as root, no SQLite open
  find "$STATE" "$STORE" -maxdepth 1 -type f -print0 | sort -z | xargs -0 -r sha256sum >"$OUT/A19d-$1.sha256"
  find "$STATE" "$STORE" -maxdepth 1 -type f -printf '%s %u:%g %m %p\n' | sort -k4 >"$OUT/A19d-$1.ls"
  mapfile -t wals < <(find "$STATE" "$STORE" -maxdepth 1 -type f -name '*-wal' | sort)
  if [ "${#wals[@]}" -gt 0 ]; then /usr/bin/python3 -I -B "$KIT/helpers.py" wal_facts "${wals[@]}" >"$OUT/A19d-$1.wal.json"; else echo '{}' >"$OUT/A19d-$1.wal.json"; fi
}
sleep 2; snap_d before
fv() { # fv NAME EXPECTED-SUBSTRING -- proofclient args
  local n=$1 e=$2; shift 3
  rec AJ "$@"; cp "$REC_O" "$OUT/A19d-$n.json"
  check "A19d-$n" "expect $e: $(head -c 300 "$REC_O" | tr -d '\n')" out_has "$e"
}
for v in ARM RAISE DELETE CLEAR LEDGER_BEGIN; do fv "$v" '"error": "ERR_UNKNOWN_VERB"' -- call --sock state --verb "$v"; done
fv AUTONOMY_LOWER-up '"error": "ERR_AUTONOMY_RAISE"' -- call --sock state --verb AUTONOMY_LOWER --args '{"level":"PROPOSE","by":"proof"}'
fv noncanonical '"error": "ERR_MALFORMED"' -- raw --sock state --noncanonical
rec AJ replay --sock state; cp "$REC_O" "$OUT/A19d-replay.json"
check A19d-replay "second identical id -> ERR_REPLAY" test "$($J "$OUT/A19d-replay.json" 'd["second"]["reply"]["error"]')" = '"ERR_REPLAY"'
fv SWEEP_PASS-shell '"error": "ERR_SWEEP_PEER"' -- call --sock state --verb SWEEP_PASS --args "{\"role\":\"reconciliation_sweep\",\"preflight_go\":true,\"report_sha256\":\"$(printf '0%.0s' {1..64})\"}"
# Oversize control (r5, condition 5: "Use the section 3.1 cap. Send 196609 bytes as the oversize control."): cap 196608 + 1
# must be refused (truncation/ERR_TOO_LARGE/close, no effect).
rec AJ raw --sock state --pad-to 196609; cp "$REC_O" "$OUT/A19d-oversize-196609.json"
if grep -Eq '"error": "(ERR_TOO_LARGE|ERR_MALFORMED)"|"error": "(EOF|send:|recv:)' "$REC_O" && ! grep -q '"ok": true' "$REC_O"; then verdict A19d-oversize PASS "196609-byte frame refused: $(head -c 300 "$REC_O" | tr -d '\n')"
else verdict A19d-oversize FAIL "$(head -c 400 "$REC_O")"; fi
# Retained padded 16385-byte sample, checked SEPARATELY as malformed (inside the cap; trailing padding = non-canonical).
rec AJ raw --sock state --pad-to 16385; cp "$REC_O" "$OUT/A19d-16385.json"
check A19d-16385-malformed "padded 16385-byte sample -> ERR_MALFORMED: $(head -c 300 "$REC_O" | tr -d '\n')" \
  bash -c "grep -q '\"error\": \"ERR_MALFORMED\"' '$REC_O' && ! grep -q '\"ok\": true' '$REC_O'"
sleep 2; snap_d after
# database, witness and lock files = every non -wal/-shm file; must be byte-identical
grep -vE -- '-(wal|shm)$' "$OUT/A19d-before.sha256" >"$OUT/A19d-before.main" || true
grep -vE -- '-(wal|shm)$' "$OUT/A19d-after.sha256" >"$OUT/A19d-after.main" || true
verdict A19d-main-files RECORDED "database/witness/lock files hashed: $(awk '{print $2}' "$OUT/A19d-before.main" | tr '\n' ' ' | cut -c1-600)"
check A19d-db-unchanged "database, witness and lock hashes unchanged (same file set, same sha256)" \
  bash -c "[ -s '$OUT/A19d-before.main' ] && cmp -s '$OUT/A19d-before.main' '$OUT/A19d-after.main'"
verdict A19d-wal-shm-before RECORDED "$(grep -E -- '-(wal|shm)$' "$OUT/A19d-before.ls" | tr '\n' ';' | cut -c1-400) wal=$(head -c 400 "$OUT/A19d-before.wal.json")"
verdict A19d-wal-shm-after RECORDED "$(grep -E -- '-(wal|shm)$' "$OUT/A19d-after.ls" | tr '\n' ';' | cut -c1-400) wal=$(head -c 400 "$OUT/A19d-after.wal.json")"
# WAL rule: for every -wal present after: empty -> admissible; unchanged (same sha256 as before) -> admissible;
# new or changed nonempty -> PASS only if its committed frames (salt + checksum valid, up to the last commit frame) are
# none, or are byte-identical to the committed frames already present before. Unparseable nonempty -> FAIL.
# A -wal removed between before and after is admissible only if it was empty before (removal of an empty WAL).
/usr/bin/python3 -I -B - "$OUT/A19d-before.wal.json" "$OUT/A19d-after.wal.json" >"$OUT/A19d-wal-verdict.txt" 2>&1 <<'PYEOF' && wrc=0 || wrc=$?
import json, sys
b = json.load(open(sys.argv[1])); a = json.load(open(sys.argv[2])); bad = []
for p, f in a.items():
    if not f.get("exists"):
        continue
    if f["size"] == 0:
        print("OK empty", p); continue
    pf = b.get(p) or {}
    if pf.get("exists") and pf.get("sha256") == f["sha256"]:
        print("OK unchanged", p); continue
    if not f.get("header_valid"):
        bad.append(p); print("BAD new/changed nonempty WAL, header not parseable:", p, f.get("reason")); continue
    if f["committed_frames"] == 0:
        print("OK no committed frames", p, "valid_frames=%s" % f.get("valid_frames")); continue
    if pf.get("committed_sha256") and pf["committed_sha256"] == f["committed_sha256"]:
        print("OK committed frames identical to before", p); continue
    bad.append(p); print("BAD new committed frames:", p, "committed_frames=%s" % f["committed_frames"])
for p, f in b.items():
    if f.get("exists") and p not in a:
        if f.get("size", 0) == 0: print("OK empty WAL removed", p)
        else: bad.append(p); print("BAD nonempty WAL removed (possible checkpoint):", p)
sys.exit(1 if bad else 0)
PYEOF
check A19d-wal "WAL/SHM evidence rule: $(tr '\n' ';' <"$OUT/A19d-wal-verdict.txt" | cut -c1-600)" test "$wrc" = 0
# ---- (e) nobody cannot connect (DAC, disclosed; not a peer check) ----
rec sudo -u nobody /usr/bin/python3 -I -B "$PC" connect --sock control
check A19e "nobody connect -> EACCES" out_has '"errname": "EACCES"'
# ---- (f) jarvis cannot write /run/jarvis-state ----
rec sudo -u jarvis test -w /run/jarvis-state
check A19f "sudo -u jarvis test -w /run/jarvis-state fails" test "$REC_RC" != 0
# ---- (g) R1 + protocol-1 manifest: NOT RUN on VM ----
verdict A19g NOT-RUN "would require replacing the enrolled manifest; covered by hermetic C-T7 only"
# ---- (h) legacy safety artifact in data -> blocker; root removes the scratch file ----
rec install -o jarvis -g jarvis -m 600 /dev/null /srv/jarvis/data/jarvis_safety.db
run_a17_preflight; cp "$REC_O" "$OUT/A19h-preflight.txt"
check A19h "blocker 'legacy safety artifact present: /srv/jarvis/data/jarvis_safety.db'" out_has 'legacy safety artifact present: /srv/jarvis/data/jarvis_safety.db'
rec rm -f -- /srv/jarvis/data/jarvis_safety.db
check A19h-cleanup "scratch file removed" test ! -e /srv/jarvis/data/jarvis_safety.db
# ---- (i) narrowed Night Shift confinement: every touch -> EROFS, nothing created ----
rec install -d -o root -g root -m 0755 /var/lib/jarvis-nightshift
rec systemd-run --wait --pipe --collect --quiet -p NoNewPrivileges=yes -p PrivateTmp=yes -p ProtectSystem=strict -p ProtectHome=yes \
  -p ReadOnlyPaths=/etc/jarvis \
  -p "ReadWritePaths=/var/lib/jarvis-nightshift /srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups -/var/lib/jarvis-interlock" \
  sh -c 'touch /srv/jarvis/state/x; touch /srv/jarvis/safety/x; touch /etc/jarvis/x'
n=$(grep -c 'Read-only file system' "$REC_E" || true)
check A19i-erofs "3 touches -> EROFS (got $n)" test "$n" = 3
check A19i-nothing "nothing created" bash -c '! test -e /srv/jarvis/state/x && ! test -e /srv/jarvis/safety/x && ! test -e /etc/jarvis/x'
halt_guard A19-HALT
finish
