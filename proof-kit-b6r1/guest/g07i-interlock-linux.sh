#!/bin/bash
# g07i-interlock-linux.sh lr|l [STEP] - COUNCIL-b6r1-interlock-v2-r2 Condition 8, the Linux interlock gates.
#   lr : the three test_lr_ interlock tests AS ROOT with JARVIS_INTERLOCK_LR=1 (Clone A A7, before A8; and the
#        authorized diag VM), exact command from the ruling, run from the engine tree /srv/jarvis/app:
#          python -B -m pytest -s -p no:cacheprovider -q -rA tests/test_cp0708_interlock_v2_linux.py -k test_lr_
#        with the existing command-scoped test environment (PYTHONPATH=/srv/jarvis/prooftools/site, CQ-11 wheels)
#        and the A7 complete app-tree scans before and after (no .pytest_cache / __pycache__).
#   l  : the named non-root Linux interlock cases (every test_l_ node incl. parameter variants) as jarvisadmin on a
#        private copy of the app tree (A28 pattern; diag clone only).
# Each required node must show PASSED; a skip, missing result, failed capture or failure is a FAIL (stops the gate).
# IL_L_CASES / IL_LR_CASES: the number of distinct named test functions the ruling requires (12 / 3). LF, no BOM.
source /opt/b6r1proof/lib.sh
MODE=${1:-}; S=${2:-A7i-$MODE}
IL_L_CASES=12
IL_LR_CASES=3
T=tests/test_cp0708_interlock_v2_linux.py
if [ ! -f "$OUT/WHEELS_OK" ]; then verdict "$S" FAIL "wheels not verified (CQ-11): the Linux interlock gate cannot run -> STOP"; finish; fi
judge_nodes() { # judge_nodes FILE PREFIX WANT_FUNCS
  local f=$1 pre=$2 want=$3 passed funcs bad
  passed=$(grep -E "^PASSED $T::$pre" "$f" | wc -l)
  funcs=$(grep -E "^PASSED $T::$pre" "$f" | sed -E "s/^PASSED $T::([A-Za-z0-9_]+).*/\1/" | sort -u | wc -l)
  bad=$(grep -E "^(SKIPPED|FAILED|ERROR|XFAIL|XPASS)" "$f" | head -5 | tr '\n' ';')
  verdict "$S-nodes" RECORDED "PASSED nodes $passed, distinct $pre* functions $funcs; $(tail -1 "$f")"
  if [ "$REC_RC" = 0 ] && [ "$funcs" = "$want" ] && [ -z "$bad" ] && ! tail -1 "$f" | grep -Eq '(failed|error|skipped|xfail|no tests ran)'; then
    verdict "$S" PASS "every collected $pre* node PASSED ($passed nodes, $funcs named tests == $want required): $(tail -1 "$f")"
  else verdict "$S" FAIL "rc=$REC_RC, $funcs named $pre* tests PASSED (need $want), non-pass lines [$bad], $(tail -1 "$f") -> STOP"; fi
}
case "$MODE" in
lr)
  scan() { rec find "$APP" -printf '%y %u:%g %#m %p\n'; cp "$REC_O" "$OUT/$S-app-inventory-$1.txt"
           if [ "$REC_RC" = 0 ] && [ ! -s "$REC_E" ] && [ -s "$REC_O" ]; then eval "SC_$1=1"; else eval "SC_$1=0"; fi
           grep -E '/(\.pytest_cache|__pycache__)$' "$REC_O" >"$OUT/$S-app-cache-$1.txt" || true; }
  scan pre
  sh_rec "cd $APP && JARVIS_INTERLOCK_LR=1 PYTHONPATH=/srv/jarvis/prooftools/site timeout 1800 $VPY -B -m pytest -s -p no:cacheprovider -q -rA $T -k test_lr_"
  cp "$REC_O" "$OUT/$S-pytest.txt"; RC=$REC_RC; O=$REC_O; E=$REC_E
  scan post
  REC_RC=$RC; REC_O=$O; REC_E=$E
  judge_nodes "$OUT/$S-pytest.txt" test_lr_ "$IL_LR_CASES"
  check "$S-no-cache" "app-tree scans ok before/after, no .pytest_cache/__pycache__" \
    bash -c "[ '$SC_pre' = 1 ] && [ '$SC_post' = 1 ] && [ ! -s '$OUT/$S-app-cache-pre.txt' ] && [ ! -s '$OUT/$S-app-cache-post.txt' ]"
  ;;
l)
  H=/var/tmp/b6r1-il-linux
  rec rm -rf -- "$H"
  rec install -d -o jarvisadmin -g jarvisadmin -m 0755 "$H"
  rec runuser -u jarvisadmin -- tar -x -C "$H" -f /home/jarvisadmin/b6r1/app.tar
  sh_rec "cd $H/01-CORE-ENGINE && runuser -u jarvisadmin -- env -i PATH=/usr/bin:/bin HOME=/home/jarvisadmin PYTHONPATH=/srv/jarvis/prooftools/site timeout 1800 $VPY -B -m pytest -s -p no:cacheprovider -q -rA $T -k 'not test_lr_'"
  cp "$REC_O" "$OUT/$S-pytest.txt"
  rec stat -fc %T /sys/fs/cgroup; verdict "$S-cgroup" RECORDED "cgroup fs: $(cat "$REC_O") (unified v2 required: cgroup2fs); $(systemctl --version | head -1)"
  check "$S-cgroup-v2" "unified cgroup v2" grep -qx cgroup2fs "$REC_O"
  sh_rec "cat $OUT/$S-pytest.txt"; REC_RC=$(grep -q . "$OUT/$S-pytest.txt" && tail -1 "$OUT/$S-pytest.txt" | grep -Eq ' passed' && echo 0 || echo 1)
  nsrc=$(grep -c '^def test_l_' "$APP/$T" || true)
  verdict "$S-named" RECORDED "named test_l_ functions in the candidate file: $nsrc (ruling r2 C8 text says 12; IL_L_CASES=$IL_L_CASES) - every one must PASS"
  judge_nodes "$OUT/$S-pytest.txt" test_l_ "$nsrc"
  ;;
ti)
  # r2 Condition 1 Linux-root integration test (code's tests/test_cp0708_interlock_v2_integration.py) on the enrolled
  # diag clone, as root from the engine tree, with the fixture's KNOWN census computed here from the record directory.
  RECDIR=/var/lib/jarvis-interlock
  n_inc=$(find "$RECDIR" -mindepth 1 -maxdepth 1 -name 'incident-*' | wc -l)
  n_res=$(find "$RECDIR" -mindepth 1 -maxdepth 1 ! -name last-invocation ! -name .lock ! -name .handler.lock ! -name archive ! -name 'incident-*' | wc -l)
  st=ABSENT; [ ! -e "$RECDIR/last-invocation" ] || st=$(/usr/bin/python3 -I -B "$KIT/ilfix.py" parse "$RECDIR/last-invocation" | sed -n 's/^state=\([A-Z]*\) .*/\1/p')
  rc_want=2; [ "$n_inc" = 0 ] && [ "$n_res" = 0 ] && { [ "$st" = RELEASED ] || [ "$st" = CLEAN ]; } && rc_want=0
  fl=""; [ -f /etc/jarvis/HALT ] && fl=HALT; [ -f /etc/jarvis/RESTART_BLOCK ] && fl="${fl:+$fl,}RESTART_BLOCK"
  verdict "$S-census" RECORDED "known census: record=$st incidents=$n_inc residue=$n_res -> expect --status rc $rc_want; flags present: $fl"
  TI=tests/test_cp0708_interlock_v2_integration.py
  sh_rec "cd $APP && JARVIS_INTERLOCK_INTEGRATION=1 JARVIS_INTERLOCK_INTEGRATION_TRIP=1 JARVIS_INTERLOCK_INTEGRATION_START=1 JARVIS_INTERLOCK_EXPECT_STATUS_RC=$rc_want JARVIS_INTERLOCK_EXPECT_INCIDENTS=$n_inc JARVIS_INTERLOCK_EXPECT_FLAGS=$fl PYTHONPATH=/srv/jarvis/prooftools/site timeout 1800 $VPY -B -m pytest -s -p no:cacheprovider -q -rA $TI"
  cp "$REC_O" "$OUT/$S-pytest.txt"
  T=$TI; judge_nodes "$OUT/$S-pytest.txt" test_integration_ "${IL_TI_CASES:-5}"
  ;;
*) verdict g07i FAIL "usage: g07i-interlock-linux.sh lr|l|ti [STEP]" ;;
esac
halt_guard "$S-HALT"
finish
