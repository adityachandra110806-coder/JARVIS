#!/bin/bash
# A11 store listing (root) and A12 Stage 5b Step 5 non-mutating access block (section 8.3 r2 text) + CQ-1.
# Usage: g11-store.sh [--a11-only]
source /opt/b6r1proof/lib.sh
# ---- A11 ----
sh_rec "stat -c '%U:%G %a %h %n' /srv/jarvis/safety /srv/jarvis/safety/* /srv/jarvis/safety/.[!.]* 2>/dev/null || true"
cp "$REC_O" "$OUT/A11-listing.txt"
ok=1; why=""
while read -r og mode nl name; do
  case "$name" in
    /srv/jarvis/safety) [ "$og $mode" = "root:jarvis-state 1771" ] || { ok=0; why+="store $og $mode; "; } ;;
    /srv/jarvis/safety/jarvis_safety.db) [ "$og $mode $nl" = "root:jarvis-state 660 1" ] || { ok=0; why+="db $og $mode $nl; "; } ;;
    /srv/jarvis/safety/jarvis_safety.db.witness) [ "$og $mode $nl" = "jarvis-state:jarvis-state 640 1" ] || { ok=0; why+="witness $og $mode $nl; "; } ;;
    /srv/jarvis/safety/jarvis_safety.db-wal|/srv/jarvis/safety/jarvis_safety.db-shm)
      [ "$og $mode $nl" = "jarvis-state:jarvis-state 660 1" ] || { ok=0; why+="$name $og $mode $nl; "; } ;;
    *) ok=0; why+="unexpected entry $name; " ;;
  esac
done <"$REC_O"
for need in /srv/jarvis/safety/jarvis_safety.db /srv/jarvis/safety/jarvis_safety.db.witness; do grep -q " $need\$" "$REC_O" || { ok=0; why+="missing $need; "; }; done
[ $ok = 1 ] && verdict A11 PASS "store root:jarvis-state 1771; db root:jarvis-state 660 1; witness jarvis-state:jarvis-state 640 1; sidecars ok; nothing else" || verdict A11 FAIL "$why"
verdict A11-sidecars RECORDED "$(grep -E -- '-(wal|shm)$' "$REC_O" | tr '\n' ';' || echo 'no -wal/-shm present')"
if [ "${1:-}" = --a11-only ]; then halt_guard A11-HALT; finish; fi

# ---- A12: the section 8.3 Step 5 block, verbatim ----
cat >"$OUT/stage5b-step5.sh" <<'S5'
( set -euo pipefail
sudo sh -c "stat -c '%U:%G %a %h %n' /srv/jarvis/safety /srv/jarvis/safety/* /srv/jarvis/safety/.[!.]* 2>/dev/null || true"
# Expect: store root:jarvis-state 1771; jarvis_safety.db root:jarvis-state 660 1;
# jarvis_safety.db.witness jarvis-state:jarvis-state 640 1; any -wal/-shm jarvis-state:jarvis-state 660 1; nothing else.
for p in /srv/jarvis/safety /srv/jarvis/safety/jarvis_safety.db /srv/jarvis/safety/jarvis_safety.db.witness \
         /etc/jarvis /etc/jarvis/safety-manifest.json /etc/jarvis/RESTART_BLOCK /etc/jarvis/INSTALLED /etc/jarvis/HALT; do
  if sudo -u jarvis test -w "$p"; then echo "STOP: jarvis can write $p" >&2; exit 1; fi
done
for p in /etc/jarvis /etc/jarvis/safety-manifest.json /etc/jarvis/RESTART_BLOCK /etc/jarvis/INSTALLED /etc/jarvis/HALT; do
  if sudo -u jarvis-state test -w "$p"; then echo "STOP: jarvis-state can write $p" >&2; exit 1; fi
done
for p in /srv/jarvis/safety/jarvis_safety.db /srv/jarvis/safety/jarvis_safety.db.witness \
         /srv/jarvis/safety/jarvis_safety.db-wal /srv/jarvis/safety/jarvis_safety.db-shm; do
  sudo test -e "$p" || continue          # sidecars are optional
  if sudo -u jarvis test -r "$p"; then echo "STOP: jarvis can read $p" >&2; exit 1; fi
  if sudo -u jarvis test -w "$p"; then echo "STOP: jarvis can write $p" >&2; exit 1; fi
  sudo -u jarvis stat -c %n "$p" >/dev/null || { echo "STOP: jarvis cannot stat $p (ScopeGuard needs it)" >&2; exit 1; }
  sudo -u jarvis-state test -w "$p" || { echo "STOP: jarvis-state lost its intended write on $p" >&2; exit 1; }
done
sudo -u jarvis-state test -w /srv/jarvis/safety || { echo 'STOP: jarvis-state cannot create files in the store' >&2; exit 1; }
if sudo -u jarvis ls /srv/jarvis/safety >/dev/null 2>&1; then echo 'STOP: jarvis can list the store' >&2; exit 1; fi
echo 'PASS: jarvis cannot read or write the protected store; jarvis and jarvis-state are both denied writes to the protected anchor and flags; jarvis-state keeps its intended store writes'
)
S5
rec bash "$OUT/stage5b-step5.sh"
check A12 "Stage 5b Step 5 block printed the CQ-10 PASS line (rc=$REC_RC)" out_has 'PASS: jarvis cannot read or write the protected store; jarvis and jarvis-state are both denied writes to the protected anchor and flags; jarvis-state keeps its intended store writes'
# ---- CQ-1 conditions, explicit ----
for p in /srv/jarvis/safety/jarvis_safety.db /srv/jarvis/safety/jarvis_safety.db.witness /srv/jarvis/safety/jarvis_safety.db-wal /srv/jarvis/safety/jarvis_safety.db-shm; do
  [ -e "$p" ] || continue
  rec sudo -u jarvis stat -c '%n %s' "$p"; check "A12-CQ1-stat-$(basename "$p")" "jarvis stat succeeds" test "$REC_RC" = 0
  rec sudo -u jarvis head -c1 "$p";        check "A12-CQ1-read-$(basename "$p")" "jarvis read fails (rc=$REC_RC)" test "$REC_RC" != 0
done
rec sudo -u jarvis ls /srv/jarvis/safety; check A12-CQ1-list "jarvis ls of the store fails (rc=$REC_RC)" test "$REC_RC" != 0
verdict A12-CQ1-disclosure RECORDED "local users can stat known names in the 01771 store (CQ-1 disclosure)"
halt_guard A12-HALT
finish
