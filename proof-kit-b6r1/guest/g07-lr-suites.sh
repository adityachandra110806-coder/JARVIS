#!/bin/bash
# A7: LR suites as root with the CQ-11 wheels (command-scoped PYTHONPATH, -p no:cacheprovider).
# NOT RUN if g02 did not verify the wheels. Any failure -> STOP and revise the contract (4.7 rule).
source /opt/b6r1proof/lib.sh
if [ ! -f "$OUT/WHEELS_OK" ]; then
  verdict A7 NOT-RUN "wheels not verified (CQ-11): SQLite sidecar and interruption checks UNVERIFIED"; finish
fi
# Contract r2.2 A7 command (adds -s; Council D-1). -rA is added so every test's outcome line is in the output.
rec uname -r; rec "$VPY" -c 'import sys,sqlite3;print(sys.version);print(sqlite3.sqlite_version)'
verdict A7-versions RECORDED "commit $(cat /srv/jarvis/app.source-commit 2>/dev/null); $(tr '\n' ' ' <"$REC_O")"
# Council COUNCIL-b6r1-a7-pycache-r1 (contract r2.8 A7): complete recursive inventory of $APP immediately
# before and after the A7 pytest run (type, owner:group, mode, path; no truncation). Both scans are kept in
# $OUT (collected off-host by A29 g29-collect.sh, sha256-verified on the controller) and their sha256 is
# streamed to the controller now. A7-no-cache PASSes only if both scans succeed (rc 0, empty stderr) and
# neither lists an entry named .pytest_cache or __pycache__; otherwise FAIL -> step group fails -> STOP before A8.
a7_scan() { # a7_scan pre|post
  rec find "$APP" -printf '%y %u:%g %#m %p\n'
  cp "$REC_O" "$OUT/A7-app-inventory-$1.txt"; cp "$REC_E" "$OUT/A7-app-inventory-$1.err"
  if [ "$REC_RC" = 0 ] && [ ! -s "$REC_E" ] && [ -s "$REC_O" ]; then eval "A7_SCAN_${1}_OK=1"; else eval "A7_SCAN_${1}_OK=0"; fi
  grep -E '/(\.pytest_cache|__pycache__)$' "$REC_O" >"$OUT/A7-app-cache-$1.txt" || true
  verdict "A7-scan-$1" RECORDED "rc=$REC_RC; $(wc -l <"$REC_O") entries; stderr $(wc -c <"$REC_E") bytes; cache entries $(wc -l <"$OUT/A7-app-cache-$1.txt"); sha256 $(sha256sum "$OUT/A7-app-inventory-$1.txt" | cut -d' ' -f1) (A7-app-inventory-$1.txt)"
}
a7_scan pre
sh_rec "cd $APP && PYTHONPATH=/srv/jarvis/prooftools/site timeout 5400 $VPY -B -m pytest -s -p no:cacheprovider -q -rA tests/test_cp0708_enroll_linux.py tests/test_safety_layout_v2.py tests/test_state_writer_linux.py tests/test_r1_linux.py tests/test_codex_disabled.py"
cp "$REC_O" "$OUT/A7-pytest.txt"
A7_RC=$REC_RC; A7_O=$REC_O; A7_E=$REC_E
a7_scan post
REC_RC=$A7_RC; REC_O=$A7_O; REC_E=$A7_E
tail -3 "$REC_O" | sed 's/^/A7 summary: /'
# Skips are expected as root: non-root-only L tests (test_cp0708_enroll_linux.py:34 `nonroot`, test_state_writer_linux.py:38
# `linux_nonroot`) and the clone-only tests that need an enrolled host with a running writer (test_state_writer_linux.py:43-45,
# covered by A20b/A20c/A27). They are recorded, not hidden (F-ALIGN-6). The LR tests below MUST pass, never skip.
grep -E '^SKIPPED' "$REC_O" >"$OUT/A7-skipped.txt" || true
verdict A7-skipped RECORDED "$(wc -l <"$OUT/A7-skipped.txt") skipped; reasons in A7-skipped.txt (non-root L tests run in A28 as jarvisadmin)"
miss=""
for t in "tests/test_cp0708_enroll_linux.py::test_d_t17_real_child_identity" \
         "tests/test_cp0708_enroll_linux.py::test_d_t22_anchor_lock_held_refuses" \
         "tests/test_cp0708_enroll_linux.py::test_sidecar_facts_after_wal_switch" \
         "tests/test_cp0708_enroll_linux.py::test_real_enrollment_verify_and_access" \
         "tests/test_cp0708_enroll_linux.py::test_d_t23_real_sigkill_resume" \
         "tests/test_cp0708_enroll_linux.py::test_d_t23_hot_journal_stops" \
         "tests/test_state_writer_linux.py::test_b_t5_real_setresuid_peers" \
         "tests/test_state_writer_linux.py::test_b_t24_reply_credentials_identify_the_responder" \
         "tests/test_codex_disabled.py::test_x_t1_disabled_preflight_real_systemctl_binding_linux"; do
  grep -qF -- "PASSED $t" "$REC_O" || miss+="$t (not PASSED); "
  grep -qF -- "SKIPPED" "$OUT/A7-skipped.txt" && grep -F -- "${t##*::}" "$OUT/A7-skipped.txt" >/dev/null && miss+="$t (SKIPPED); "
done
if [ "$REC_RC" = 0 ] && ! tail -1 "$REC_O" | grep -Eq '(failed|error|xfail|deselected)' && [ -z "$miss" ]; then
  verdict A7 PASS "LR suites: no failure/error, every required LR test PASSED: $(tail -1 "$REC_O")"
else verdict A7 FAIL "rc=$REC_RC: $(tail -1 "$REC_O"); $miss -> STOP: revise the contract (4.7 resolution rule; no weaker fallback)"; fi
for t in D-T17 D-T22 D-T23 D-T28 A-T5 B-T5 B-T11 B-T12 B-T24 B-T26 C-T9; do
  grep -q -- "$t" "$REC_O" "$REC_E" && verdict "A7-$t" RECORDED "named in output" || verdict "A7-$t" RECORDED "id not printed by pytest; map by test name in A7-pytest.txt"
done
grep -A40 'test_sidecar_facts_after_wal_switch' "$REC_O" | head -60 >"$OUT/A7-sidecar-facts.txt" || true
verdict A7-sidecars RECORDED "sidecar facts printed under -s by test_sidecar_facts_after_wal_switch (WP-D e62e78f tests/test_cp0708_enroll_linux.py:239): A7-sidecar-facts.txt; D-T23 kill matrix: A7-pytest.txt"
if [ "$A7_SCAN_pre_OK" = 1 ] && [ "$A7_SCAN_post_OK" = 1 ] && [ ! -s "$OUT/A7-app-cache-pre.txt" ] && [ ! -s "$OUT/A7-app-cache-post.txt" ]; then
  verdict A7-no-cache PASS "both complete app-tree scans succeeded; no .pytest_cache/__pycache__ entry before or after A7"
else
  verdict A7-no-cache FAIL "scan_ok pre=$A7_SCAN_pre_OK post=$A7_SCAN_post_OK; cache entries pre=[$(tr '\n' ' ' <"$OUT/A7-app-cache-pre.txt" | cut -c1-300)] post=[$(tr '\n' ' ' <"$OUT/A7-app-cache-post.txt" | cut -c1-300)]; evidence A7-app-inventory-{pre,post}.txt/.err preserved -> STOP before A8"
fi
halt_guard A7-HALT
finish
