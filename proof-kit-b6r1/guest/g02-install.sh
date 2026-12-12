#!/bin/bash
# A2 (and V9-0): Stage 3 (app from the git-archive tar), Stage 4 replaced by section 7 intro (i) venv
# provisioning and (ii) proof wheels (Clone A only, CQ-11), Stage 5 env (section 8.2 template).
# Usage: g02-install.sh --wheels yes|no
source /opt/b6r1proof/lib.sh
WHEELS=${2:-no}
[ "${1:-}" = --wheels ] || { verdict A2 FAIL "usage: --wheels yes|no"; finish; }
UP=/home/jarvisadmin/b6r1
halt_matches_h0 || { verdict A2 FAIL "HALT not at H0 before A2"; finish; }

# ---- Stage 3 (archive is 01-CORE-ENGINE/ from the recorded commit; section 7.1 H3 hash already checked) ----
rec test ! -e "$APP"; check A2-fresh "no prior $APP" test "$REC_RC" = 0
sh_rec "install -d -o root -g root -m 0755 $APP && tar -x -C $APP --strip-components=1 --exclude='01-CORE-ENGINE/workspace' --exclude='01-CORE-ENGINE/workspace/*' -f $UP/app.tar"
check A2-extract "tar rc=$REC_RC" test "$REC_RC" = 0
rec test ! -e "$APP/workspace"
sh_rec "chown -R -h root:root $APP && chmod -R go-w $APP && install -d -o jarvis -g jarvis -m 0750 $APP/workspace"
check A2-ownership "chown -R root:root, chmod -R go-w, workspace jarvis:jarvis 0750" test "$(stat -c '%U:%G %a' $APP/workspace)" = "jarvis:jarvis 750"
sh_rec "find $APP -path $APP/workspace -prune -o \( ! -user root -o -perm /022 \) -print | head -20"
check A2-no-writable "no non-root or g/o-writable entry outside workspace" test ! -s "$REC_O"
for d in / /srv /srv/jarvis "$APP"; do
  if sudo -u jarvis test -w "$d"; then verdict A2-ancestors FAIL "jarvis can write $d"; fi
done
sh_rec "tar -tf $UP/app.tar | head -1; cat $UP/COMMIT"
printf '%s\n' "$(cat $UP/COMMIT)" >/srv/jarvis/app.source-commit; chmod 0644 /srv/jarvis/app.source-commit
verdict A2-receipt RECORDED "app.source-commit=$(cat /srv/jarvis/app.source-commit)"

# ---- section 7 intro (i): the exact interpreter of the real sweep/daemon units ----
rec /usr/bin/python3 -m venv --without-pip /srv/jarvis/venv
if [ "$REC_RC" != 0 ]; then verdict A2-venv FAIL "venv --without-pip failed: STOP (python3-venv would be a download outside Decision 11)"; finish; fi
sh_rec "chown -R root:root /srv/jarvis/venv && chmod -R go-w /srv/jarvis/venv"
rec "$VPY" -c 'import sys;print(sys.version)'
check A2-venv "venv python: $(head -1 "$REC_O")" out_re '^3\.12\.'
sh_rec "find /srv/jarvis/venv \( ! -user root -o \( ! -type l -perm /022 \) \) -print | head"
check A2-venv-owner "venv root-owned, go-w" test ! -s "$REC_O"

# ---- section 7 intro (ii): proof wheels (Clone A only; CQ-11 exact conditions) ----
rm -f "$OUT/WHEELS_OK"
if [ "$WHEELS" = yes ]; then
  ok=1
  [ -s "$UP/wheels.expected" ] || ok=0
  if [ $ok = 1 ]; then
    rec bash -c "cd $UP/wheels && sha256sum -c --strict ../wheels.expected"
    [ "$REC_RC" = 0 ] || ok=0
    n=$(wc -l <"$UP/wheels.expected"); [ "$n" = 5 ] || ok=0
  fi
  if [ $ok = 1 ]; then
    sh_rec "install -d -o root -g root -m 0755 /srv/jarvis/prooftools /srv/jarvis/prooftools/wheels /srv/jarvis/prooftools/site &&
            install -o root -g root -m 0644 $UP/wheels/*.whl /srv/jarvis/prooftools/wheels/ &&
            cd /srv/jarvis/prooftools/wheels && sha256sum -c --strict $UP/wheels.expected"
    [ "$REC_RC" = 0 ] || ok=0
  fi
  if [ $ok = 1 ]; then
    for w in /srv/jarvis/prooftools/wheels/*.whl; do rec /usr/bin/python3 -I -m zipfile -e "$w" /srv/jarvis/prooftools/site; [ "$REC_RC" = 0 ] || ok=0; done
    sh_rec "chown -R root:root /srv/jarvis/prooftools && chmod -R go-w /srv/jarvis/prooftools && find /srv/jarvis/prooftools \( ! -user root -o -perm /022 \) -print | head"
    [ -s "$REC_O" ] && ok=0
    for a in jarvis jarvis-state; do sudo -u "$a" test -w /srv/jarvis/prooftools/site && ok=0; done
    sh_rec "cd / && PYTHONPATH=/srv/jarvis/prooftools/site $VPY -B -c 'import pytest,pluggy,iniconfig,packaging,pygments;print(pytest.__version__,pluggy.__version__,packaging.__version__)'"
    out_has '9.2.0 1.7.0 26.4' || ok=0
  fi
  if [ $ok = 1 ]; then touch "$OUT/WHEELS_OK"; verdict A2-wheels PASS "5 wheels re-verified on the guest vs lock 45430f1, extracted with zipfile to root-owned /srv/jarvis/prooftools/site, import ok"
  else verdict A2-wheels NOT-RUN "a wheel is missing/unverified/incompatible: A7 and A28 NOT RUN; SQLite sidecar and interruption checks UNVERIFIED (CQ-11)"; fi
else
  verdict A2-wheels NOT-RUN "no wheels on this clone (Clone B / -NoWheels): CQ-11 keeps them off Clone B"
fi

# ---- Stage 5 env (section 8.2 template, from the reviewed app tree) ----
rec install -o root -g root -m 0644 "$APP/deploy/env/jarvis.env.template" /etc/jarvis/jarvis.env
rec cat /etc/jarvis/jarvis.env
ok=1
for l in 'JARVIS_STATE=/srv/jarvis/state' 'JARVIS_SAFETY_DB=/srv/jarvis/safety/jarvis_safety.db' \
         'JARVIS_AUTONOMY_DB=/srv/jarvis/state/jarvis_autonomy.db' 'JARVIS_AUDIT_DB=/srv/jarvis/state/jarvis_audit.db' \
         'JARVIS_CODEX_BIN=disabled' 'JARVIS_SYSTEMCTL_BIN=/usr/bin/systemctl' 'JARVIS_AUTORECOVER_SERVICES=' \
         'JARVIS_DATA=/srv/jarvis/data' 'JARVIS_HALT_FILE=/etc/jarvis/HALT'; do
  grep -qx -- "$l" /etc/jarvis/jarvis.env || { ok=0; verdict A2-env FAIL "missing exact line: $l"; }
done
[ $ok = 1 ] && verdict A2-env PASS "env = section 8.2 template (key lines exact), root:root 0644"
# WP-D (e62e78f, RESULT-D notes 4-5, D-4): the enrollment command refuses any active line that mentions
# JARVIS_DATA or JARVIS_STATE other than exactly these two default lines, and needs root:root 0644.
sh_rec "grep -nE '(JARVIS_DATA|JARVIS_STATE)' /etc/jarvis/jarvis.env | grep -vE '^[0-9]+:[[:space:]]*[#;]' || true"
check A2-env-enroll-compat "only the two exact JARVIS_DATA/JARVIS_STATE default lines are active: $(tr '\n' ';' <"$REC_O")" \
  bash -c "[ \"\$(grep -cE '(JARVIS_DATA|JARVIS_STATE)' '$REC_O')\" = 2 ] && grep -qE '^[0-9]+:JARVIS_DATA=/srv/jarvis/data\$' '$REC_O' && grep -qE '^[0-9]+:JARVIS_STATE=/srv/jarvis/state\$' '$REC_O'"
check A2-env-mode "jarvis.env root:root 644 ($(stat -c '%U:%G %a' /etc/jarvis/jarvis.env))" test "$(stat -c '%U:%G %a' /etc/jarvis/jarvis.env)" = "root:root 644"
halt_guard A2-HALT
finish
