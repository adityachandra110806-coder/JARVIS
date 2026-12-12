#!/bin/bash
# A4 pre-enrollment preflight as jarvis; A5 non-root refusals; A6 B0 inventory refusals.
source /opt/b6r1proof/lib.sh
# ---- A4: Stage 6 command with /usr/bin/python3 -B (no writer, no enrollment yet) ----
sh_rec "cd $APP && sudo -u jarvis bash -c 'set -euo pipefail; set -a; source /etc/jarvis/jarvis.env; set +a; exec \"\$@\"' bash /usr/bin/python3 -B -m core.bootstrap preflight"
check A4-rc "exit $REC_RC (expect 1)" test "$REC_RC" = 1
check A4-binding "safety binding verified: False" out_has 'safety binding verified: False'
check A4-blocker "a 'safety binding unavailable' blocker" out_re '^  - .*safety binding unavailable'

snap() { ls -la --time-style=+%s.%N /etc/jarvis /srv/jarvis/safety 2>&1; sudo ls -la --time-style=+%s.%N /srv/jarvis/state 2>&1; }
# ---- A5: every subcommand as jarvis -> exit 1 REFUSED: must run as root; nothing changes ----
before=$(snap)
for sub in "prepare --daemon-user jarvis-state --reader-user jarvis" \
           "commit --daemon-user jarvis-state --reader-user jarvis --manifest-sha256 $(printf '0%.0s' {1..64}) --intent-utc 2026-01-01T00:00:00Z --intent-sha256 $(printf '0%.0s' {1..64}) --custody-sha256 $(printf '0%.0s' {1..64}) --continuous-custody-confirmed --no-prior-install --custodian-confirmation-sha256 $(printf '0%.0s' {1..64}) --authorization A5-negative" \
           "verify --daemon-user jarvis-state --reader-user jarvis"; do
  name=${sub%% *}
  # shellcheck disable=SC2086
  rec sudo -u jarvis /usr/bin/python3 -I "$ENROLL" $sub
  if [ "$REC_RC" = 1 ] && both_has 'REFUSED: must run as root'; then verdict "A5-$name" PASS "exit 1 REFUSED: must run as root"
  else verdict "A5-$name" FAIL "rc=$REC_RC; refusal text missing"; fi
done
after=$(snap)
check A5-unchanged "ls -la of /etc/jarvis, safety, state unchanged" test "$before" = "$after"

# ---- A6: B0 writer inventory: a live jarvis-state / jarvis process makes prepare refuse ----
for acct in jarvis-state jarvis; do
  before=$(snap)
  sudo -u "$acct" sleep 300 & sp=$!
  sleep 1
  kid=$(pgrep -u "$acct" -x sleep | head -1 || true)
  rec /usr/bin/python3 -I "$ENROLL" prepare --daemon-user jarvis-state --reader-user jarvis
  kill "$sp" 2>/dev/null || true; [ -n "$kid" ] && kill "$kid" 2>/dev/null || true; wait "$sp" 2>/dev/null || true
  after=$(snap)
  if [ "$REC_RC" = 1 ] && [ -n "$kid" ] && both_has "$kid" && [ "$before" = "$after" ]; then
    verdict "A6-$acct" PASS "prepare exit 1 listing pid $kid; nothing written"
  else verdict "A6-$acct" FAIL "rc=$REC_RC pid=$kid listed=$(both_has "$kid" && echo yes || echo no) unchanged=$([ "$before" = "$after" ] && echo yes || echo no)"; fi
done
halt_guard A6-HALT
finish
