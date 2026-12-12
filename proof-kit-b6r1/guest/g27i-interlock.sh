#!/bin/bash
# g27i-interlock.sh STEP CLONE - A27i interlock v2 proof steps (COUNCIL-b6r1-interlock-v2-r1 Condition 6 as amended by
# COUNCIL-b6r1-interlock-v2-r2 Conditions 2-7), run after all of A27 (including its enrollment re-runs) and before
# A28/A29 on Clone A, and as the rehearsal on a disposable diag clone (D-IL-* steps, Invoke-B6R1-Diag.ps1
# -InterlockRehearsal). HALT stays asserted and identical to H0, RESTART_BLOCK identical to IL-R0, through teardown:
# no step removes, replaces or edits either real flag (Clone A HALT lint). The interlock only creates flags if absent.
# Evidence: cursor-bounded journal captures judged by ilj.py (every helper run ends with one JARVIS-INTERLOCK-TERMINAL
# line), the root census (--status) for durable incident state, the Condition 2 inventory, live manager/job state;
# all captured before any reset-failed. No post-exit ExecMainPID/InvocationID is ever read.
# Production helpers for A27i-0/1/2/3h/3c; the reviewed admission-only fixture (r2 Condition 4; il-lib.sh
# il_fixture_setup / probe variant "fixture") ONLY for the admission-dependent rows A27i-3a/3b/3d, -4 .. -8 and
# D-IL-ARMED. Post-stop, alert, status, replay and writer are always the reviewed production bytes.
# Usage: g27i-interlock.sh <step> <clone name>   steps: A27i-0 A27i-1 A27i-2 A27i-3 A27i-3b A27i-4 A27i-5 A27i-6
#   A27i-6d-pre A27i-6d-post A27i-6e-pre A27i-6e-post A27i-7 A27i-8 A27i-9 D-IL-S12-stop D-IL-S12-residual
#   D-IL-S12-clean D-IL-V9 D-IL-ARMED
source /opt/b6r1proof/lib.sh
source /opt/b6r1proof/il-lib.sh
S=${1:-}; CLONE=${2:-}
IL_DC_REFUSE=1                 # death-check: refused with an incident opened, or a check error (EXIT_ERROR)
IL_H_NT_RESULT=failed          # handler unit result when the alert leg is NO_TRANSPORT (outcome INCOMPLETE, rc 1)
IL_MARKER_NAME=marker          # daemon marker entry name inside $IL_MARKDIR (core.interlock_marker MARKER)
HOLD=/run/b6r1-hold

[ -f "$OUT/H0" ] || { verdict "$S" FAIL "H0 not recorded (A1 not run): refusing"; finish; }
il_r0_record
halt_guard "$S-HALT-before"

act_none() { :; }
base_ok() { il_order_ok "$1" "HALT|$IL_PRE_RB|$IL_PRE_DC" && [ "$(grep -E '^ExecStart=.' "$1" | tail -1)" = 'ExecStart=/srv/jarvis/venv/bin/python -m jarvis_platform daemon --api' ]; }
act_stop() { rec timeout 200 systemctl stop "$PLAT"; IL_RC=$REC_RC; }     # blocking stop of the platform ALONE
act_kill() { rec systemctl kill --kill-whom=main -s KILL "$PLAT"; IL_RC=$REC_RC; }
act_stop_nb() { rec systemctl stop --no-block "$PLAT"; IL_RC=$REC_RC; }

# admission fixture on (r2 Condition 4): anchor + hash-pinned fixture + probe variant "fixture" (inert ExecStart
# revalidated by il_probe_on now and by the fixture itself before each admission).
fixture_on() {
  il_fixture_setup "$1" "$CLONE" || { verdict "$1-fixture" FAIL "admission fixture not set up: admission rows cannot run"; return 1; }
  il_probe_on "$1" fixture
}
# admitted START of the probe through the fixture. Sets IL_ADM_INV.
admitted_start() {
  local s=$1
  il_case "$s" job 60 il_act_start -- --start-job=done --main=yes --admit=ADMITTED --pre-exit=none --refusal=none \
    --handler-class=none --legs=none --trips=0
  IL_ADM_INV=$IL_INV
  il_record "$s" PENDING "$IL_ADM_INV"
  check "$s-markdir" "marker directory empty while running" il_markdir_empty
  il_flags "$s"
}
# expectations after an admitted abnormal outcome (judged in the stop window; admission/main in the start window).
# r2 Condition 5: the incident header may precede the flag attempts; HALT is the first safety action, RESTART_BLOCK the
# second, then TRIP and alert - and durable state is verified separately from journal order (il_incident_durable).
incident_args() { # incident_args TRIPLEG ALERTLEG HANDLERRESULT
  echo "--legs=ordered --trip-leg=$1 --alert-leg=$2 --poststop=incident --handler-class=incident --handler-result=$3 --admit=none"
}
# next start after an unresolved incident: refused at the start gate (new incident, one correlated TRIP), no main
refused_again() {
  local s=$1
  il_case "$s" job,handler 180 il_act_start -- --start-job=failed --admit=incident --poststop=incident --main=no \
    --refusal=none --pre-exit="$IL_DC_REFUSE" --legs=ordered --trip-leg=CONFIRMED --alert-leg=NO_TRANSPORT \
    --handler-class=incident --handler-result="$IL_H_NT_RESULT" --trips=1
  check "$s-rc" "start refused (rc=$IL_RC): no later admission crosses the unresolved record" test "$IL_RC" != 0
  il_incident_durable "$s" "$IL_INV" CONFIRMED NO_TRANSPORT 'INCOMPLETE'
  il_flags "$s"
  il_reset "$s" "$PLAT" "$PLAT_H"
}
# one admitted abnormal case: fixture RELEASED, mode, admitted start, ACTION, incident judged, durable state,
# authenticated read-back, refused again
abnormal() { # abnormal NAME MODE ACTION NEED DEADLINE TRIPS TRIPLEG ALERTLEG HRESULT JUDGE-EXTRA...
  local n=$1 mode=$2 act=$3 need=$4 dl=$5 trips=$6 tl=$7 al=$8 hr=$9; shift 9
  il_fix_release "$n-fix"
  il_probe_mode "$mode"
  admitted_start "$n-start"
  # shellcheck disable=SC2046
  il_case "$n" "$need" "$dl" "$act" -- --inv="$IL_ADM_INV" --trips="$trips" $(incident_args "$tl" "$al" "$hr") "$@"
  il_record "$n" '!CLEAN'
  il_incident_durable "$n" "$IL_ADM_INV" "$tl" "$al" 'COMPLETE|INCOMPLETE'
  [ "$tl" != CONFIRMED ] || il_tripped "$n-readback"
  il_flags "$n"
  il_reset "$n" "$PLAT" "$PLAT_H"
  refused_again "$n-again"
}
# start-gate incident from an unknown or unresolved record (A27i-3a/3b, D-IL-ARMED)
gate_incident() {
  local n=$1
  il_case "$n" job,handler 180 il_act_start -- --start-job=failed --pre-exit="$IL_DC_REFUSE" --admit=incident --poststop=incident \
    --main=no --refusal=none --legs=ordered --trip-leg=CONFIRMED --alert-leg=NO_TRANSPORT --handler-class=incident \
    --handler-result="$IL_H_NT_RESULT" --trips=1
  check "$n-rc" "start refused (rc=$IL_RC)" test "$IL_RC" != 0
  il_incident_durable "$n" "$IL_INV" CONFIRMED NO_TRANSPORT 'INCOMPLETE'
  il_tripped "$n-readback"
  il_flags "$n"
  il_reset "$n" "$PLAT" "$PLAT_H"
}
# the identified post-stop control process (live ControlPID whose cmdline is the death-check --post-stop)
poststop_pid() {
  local cp i
  for i in $(seq 1 120); do
    if [ "$(systemctl show -p SubState --value "$PLAT")" = stop-post ]; then
      cp=$(systemctl show -p ControlPID --value "$PLAT")
      if [ -n "$cp" ] && [ "$cp" != 0 ] && tr '\0' ' ' <"/proc/$cp/cmdline" 2>/dev/null | grep -q "$IL_DC --post-stop"; then echo "$cp"; return 0; fi
    fi
    sleep 0.5
  done
  echo 0; return 1
}

case "$S" in
# ---------------------------------------------------------------- A27i-0: Stage 9i under both flags
A27i-0)
  il_install A27i-0 && verdict A27i-0 PASS "Stage 9i: exact reviewed bytes under verified HALT + RESTART_BLOCK; merged configuration verified; nothing enabled or started" \
    || verdict A27i-0 FAIL "Stage 9i install not verified (see A27i-0-* rows)"
  ;;
# ---------------------------------------------------------------- A27i-1: real platform, production HALT exit 3
A27i-1)
  il_refusal_case A27i-1 3 halt
  check A27i-1-record-absent "root record still absent (no admission)" bash -c "[ ! -e '$IL_REC' ] && [ ! -L '$IL_REC' ]"
  il_flags A27i-1
  il_reset A27i-1 "$PLAT" "$PLAT_H"
  ;;
# ---------------------------------------------------------------- A27i-2: inert probe, restart-block exit 4
A27i-2)
  il_probe_on A27i-2 identical
  il_refusal_case A27i-2 4 rb
  check A27i-2-record-absent "root record still absent (no admission)" bash -c "[ ! -e '$IL_REC' ] && [ ! -L '$IL_REC' ]"
  il_flags A27i-2
  il_reset A27i-2 "$PLAT" "$PLAT_H"
  ;;
# ---------------------------------------------------------------- A27i-3: 3h + 3c (stock helper), 3a + 3d (fixture)
A27i-3|D-IL-ARMED|A27i-3hc|A27i-3d)
  # diag splits A27i-3 (D-IL-ARMED must be the first incident on the untripped fixture): A27i-3hc = (h)+(c), A27i-3d = (d)
  if [ "$S" = A27i-3 ] || [ "$S" = A27i-3hc ]; then
    # (h) stock helper's initial HALT check: no unit HALT line, no restart-block pre-command -> admission flag refusal
    # (phase=initial, exit 3), journal only, no admission, no incident, no TRIP, inventory unchanged.
    il_probe_on A27i-3h norb
    il_transport absent
    il_probe_mode ""
    il_case A27i-3h job,handler 120 il_act_start -- --start-job=failed --unit-result=exit-code --pre-exit=3 --refusal=halt-dc \
      --admit=any --main=no --poststop=REFUSED_START --handler-class=REFUSED_START --handler-result=success \
      --legs=none --trips=0 --no-other-exits=1 --precommand=admission
    check A27i-3h-rc "start refused (rc=$IL_RC)" test "$IL_RC" != 0
    il_inv_compare A27i-3h A27i-3h-pre A27i-3h-post
    il_flags A27i-3h
    il_reset A27i-3h "$PLAT" "$PLAT_H"
    # (c) r2 Condition 7: a correlated helper CHECK ERROR while a flag is present must have a distinct outcome - never
    # REFUSED_START. Proof-only probe drop-in adds an injection variable (LD_B6R1_PROOF) the stock helper refuses.
    il_probe_on A27i-3c norb-env
    il_case A27i-3c job,handler 180 il_act_start -- --start-job=failed --admit=CHECK_ERROR --main=no --allow-check-error=1 \
      --handler-class=any --handler-result=any --trips=any \
      --forbid-line='^JARVIS-INTERLOCK-REFUSED-START ' --forbid-line='^JARVIS-INTERLOCK-CALLBACK .* class=REFUSED_START '
    check A27i-3c-rc "start refused (rc=$IL_RC)" test "$IL_RC" != 0
    il_flags A27i-3c
    il_reset A27i-3c "$PLAT" "$PLAT_H"
  fi
  [ "$S" != A27i-3hc ] || { il_flags "$S-end"; finish; }
  # (a) record missing (never released) -> admission refusal and the ordered incident path (admission fixture)
  fixture_on "$S" || { il_flags "$S-end"; finish; }
  il_transport absent
  il_probe_mode ""
  if [ "$S" != A27i-3d ]; then
  il_status "$S-before"
  if [ "$S" = D-IL-ARMED ]; then
    check D-IL-ARMED-armed-before "untripped fixture immediately before: db.switch=$IL_SW witness.state=$IL_WT writer_latched=$IL_WL (expect ARMED/ARMED/false)" \
      bash -c "[ '$IL_SW' = ARMED ] && [ '$IL_WT' = ARMED ] && [ '$IL_WL' = false ]"
  fi
  [ ! -e "$IL_REC" ] && [ ! -L "$IL_REC" ] || verdict "$S-a-precondition" FAIL "record present: case (a) needs it absent"
  gate_incident "$S-a"
  [ "$S" != D-IL-ARMED ] || check D-IL-ARMED-transition "first persisted transition ARMED -> TRIPPED by the real writer (one correlated STATE-WRITER-TRIP, authenticated read-back)" \
    bash -c "[ '$IL_SW' = TRIPPED ] && [ '$IL_WT' = TRIPPED ]"
  refused_again "$S-a-again"
  fi
  if [ "$S" = A27i-3 ] || [ "$S" = A27i-3d ]; then
    # (d) deterministic late flag: a fixture flag appears only at the final-boundary observation, after PENDING was
    # prepared -> final refusal, record restored, main never runs.
    il_fix_release A27i-3d-fix
    il_anchor_flag HALT.final present
    il_case A27i-3d job,handler 120 il_act_start -- --start-job=failed --pre-exit=3 --refusal=late-dc --admit=any --main=no \
      --legs=none --trips=0 --handler-class=any --handler-result=any --poststop=any
    il_anchor_flag HALT.final absent
    il_record A27i-3d RELEASED
    check A27i-3d-rc "start refused (rc=$IL_RC)" test "$IL_RC" != 0
    il_flags A27i-3d
    il_reset A27i-3d "$PLAT" "$PLAT_H"
  fi
  ;;
A27i-3b)
  fixture_on A27i-3b || { il_flags "$S-end"; finish; }
  il_transport absent
  il_fix_release A27i-3b-fix
  il_fixture A27i-3b PENDING "$PLAT" "$(il_nonce)" "$(il_bootu)"
  gate_incident A27i-3b
  refused_again A27i-3b-again
  ;;
# ---------------------------------------------------------------- A27i-4: two PENDING -> CLEAN cycles, zero TRIPs
A27i-4)
  fixture_on A27i-4 || { il_flags "$S-end"; finish; }
  il_fix_release A27i-4-fix
  for k in 1 2; do
    il_probe_mode ""
    admitted_start "A27i-4-c$k-start"
    inv=$IL_ADM_INV
    il_case "A27i-4-c$k-stop" stopped 120 act_stop -- --inv="$inv" --unit-result=none --main-exit=none --deactivated=1 \
      --legs=none --trips=0 --handler-class=none --poststop=CLEAN \
      --expect-line='^B6R1-PROBE-MARKER written by core\.interlock_marker stale=False$'
    il_record "A27i-4-c$k-clean" CLEAN "$inv"
    check "A27i-4-c$k-claimed" "marker claimed: marker directory empty after the clean receipt" il_markdir_empty
    il_flags "A27i-4-c$k"
  done
  ;;
# ---------------------------------------------------------------- A27i-5: abnormal outcomes against admitted runs
A27i-5)
  fixture_on A27i-5 || { il_flags "$S-end"; finish; }
  il_transport absent
  abnormal A27i-5a "--exit-after 4:1" act_none stopped,handler 180 1 CONFIRMED NO_TRANSPORT "$IL_H_NT_RESULT" --main-exit=exited:1 --unit-result=exit-code
  abnormal A27i-5b "" act_kill stopped,handler 180 1 CONFIRMED NO_TRANSPORT "$IL_H_NT_RESULT" --main-exit=killed:9 --unit-result=signal
  abnormal A27i-5c "--ignore-term" act_stop stopped,handler 300 1 CONFIRMED NO_TRANSPORT "$IL_H_NT_RESULT" --main-exit=any --unit-result=timeout
  abnormal A27i-5d "--no-marker" act_stop stopped,handler 180 1 CONFIRMED NO_TRANSPORT "$IL_H_NT_RESULT" --main-exit=none --unit-result=any
  abnormal A27i-5e "--exit-on-term 1" act_stop stopped,handler 180 1 CONFIRMED NO_TRANSPORT "$IL_H_NT_RESULT" --main-exit=exited:1 --unit-result=exit-code
  abnormal A27i-5f "--marker-now" act_kill stopped,handler 180 1 CONFIRMED NO_TRANSPORT "$IL_H_NT_RESULT" --main-exit=killed:9 --unit-result=signal
  abnormal A27i-5g "--stale-marker --exit-after 4:1" act_none stopped,handler 180 1 CONFIRMED NO_TRANSPORT "$IL_H_NT_RESULT" --main-exit=exited:1 --unit-result=exit-code
  ;;
# ---------------------------------------------------------------- A27i-6: marker tampering, interrupted resolution
A27i-6)
  fixture_on A27i-6 || { il_flags "$S-end"; finish; }
  il_transport absent
  m="$IL_MARKDIR/$IL_MARKER_NAME"
  act_replace() { # stop; once the probe wrote the marker, the same UID replaces it (stale content), then release
    rm -f -- "$HOLD"; act_stop_nb
    for i in $(seq 1 30); do [ -e "$m" ] && break; sleep 1; done
    rec sudo -u jarvis /usr/bin/python3 -I -B -c "import os,sys; p=sys.argv[1]; b=open(p,'rb').read(); t=os.path.join(os.path.dirname(p),'.b6r1-replace'); open(t,'wb').write(b.replace(b'\"invocation_id\":\"', b'\"invocation_id\":\"b').replace(b'\"invocation_id\": \"', b'\"invocation_id\": \"b')); os.replace(t,p)" "$m"
    verdict A27i-6a-tamper RECORDED "marker replaced (rename over) by uid jarvis (rc=$REC_RC)"
    touch "$HOLD"
  }
  act_inplace() { # same, but an in-place byte change of the existing inode (same size)
    rm -f -- "$HOLD"; act_stop_nb
    for i in $(seq 1 30); do [ -e "$m" ] && break; sleep 1; done
    rec sudo -u jarvis /usr/bin/python3 -I -B -c "import sys; f=open(sys.argv[1],'r+b'); b=f.read(); i=b.find(b'\"boot_id\"'); j=b.find(b'\"',i+10)+1; f.seek(j); c=b[j:j+1]; f.write(b'0' if c!=b'0' else b'1'); f.flush()" "$m"
    verdict A27i-6b-tamper RECORDED "marker changed in place by uid jarvis (rc=$REC_RC)"
    touch "$HOLD"
  }
  abnormal A27i-6a "--hold-file $HOLD" act_replace stopped,handler 180 1 CONFIRMED NO_TRANSPORT "$IL_H_NT_RESULT" --main-exit=none --unit-result=any
  abnormal A27i-6b "--hold-file $HOLD" act_inplace stopped,handler 180 1 CONFIRMED NO_TRANSPORT "$IL_H_NT_RESULT" --main-exit=none --unit-result=any
  rm -f -- "$HOLD"
  # (c1) r2 Condition 6, first interruption: kill the IDENTIFIED post-stop control process while it waits for the
  # record lock (held by the kit). Live control PID + manager state recorded; matching PENDING, no CLEAN, next refused.
  il_fix_release A27i-6c1-fix
  il_probe_mode ""
  admitted_start A27i-6c1-start
  inv=$IL_ADM_INV
  act_interrupt_lock() {
    local cp
    il_hold_lock 60 || verdict A27i-6c1-lock FAIL "cannot hold $IL_LOCK (absent or not root:root 600)"
    act_stop_nb
    cp=$(poststop_pid || true)
    rec systemctl show -p ActiveState -p SubState -p ControlPID "$PLAT"
    verdict A27i-6c1-live RECORDED "live manager state while post-stop waits for the lock: $(tr '\n' ' ' <"$REC_O"); identified post-stop PID $cp: $(tr '\0' ' ' <"/proc/$cp/cmdline" 2>/dev/null)"
    check A27i-6c1-identified "post-stop control process identified live (PID $cp)" test "$cp" != 0
    [ "$cp" = 0 ] || rec kill -KILL "$cp"
    il_release_lock
  }
  il_case A27i-6c1 stopped,handler 240 act_interrupt_lock -- --inv="$inv" --main-exit=none --unit-result=any --trips=any \
    --handler-class=any --handler-result=any --allow-check-error=1 --forbid-line='^JARVIS-INTERLOCK-CLEAN '
  il_record A27i-6c1 PENDING "$inv"
  il_flags A27i-6c1
  il_reset A27i-6c1 "$PLAT" "$PLAT_H"
  refused_again A27i-6c1-again
  # (c2) r2 Condition 6, second interruption (Linux-root fault harness, strace syscall injection): the post-stop is
  # held at the lock, attached, released; its 1st rename(2)-family call (the real marker rename into the private claim)
  # runs, its 2nd (the CLEAN record publication) is suppressed and the process is SIGKILLed at that syscall entry.
  il_fix_release A27i-6c2-fix
  il_probe_mode ""
  admitted_start A27i-6c2-start
  inv=$IL_ADM_INV
  act_interrupt_claim() {
    local cp
    il_hold_lock 60 || verdict A27i-6c2-lock FAIL "cannot hold $IL_LOCK"
    act_stop_nb
    cp=$(poststop_pid || true)
    check A27i-6c2-identified "post-stop control process identified live (PID $cp)" test "$cp" != 0
    if [ "$cp" != 0 ]; then il_fault_attach "$cp" "$OUT/A27i-6c2.strace" || verdict A27i-6c2-harness FAIL "strace not installed: claim-point fault harness cannot run"; fi
    il_release_lock
    for i in $(seq 1 60); do case "$(systemctl show -p ActiveState --value "$PLAT")" in inactive|failed) break ;; esac; sleep 1; done
    il_fault_detach
  }
  il_case A27i-6c2 stopped,handler 240 act_interrupt_claim -- --inv="$inv" --main-exit=none --unit-result=any --trips=any \
    --handler-class=any --handler-result=any --allow-check-error=1 --forbid-line='^JARVIS-INTERLOCK-CLEAN '
  check A27i-6c2-claim-ran "strace: 1st rename moved the real marker into a private claim-<invocation>-* name (returned 0)" il_fault_claim_ran "$OUT/A27i-6c2.strace" "$inv"
  check A27i-6c2-publish-killed "strace: 2nd rename (record publication to last-invocation) suppressed and SIGKILLed" il_fault_publish_killed "$OUT/A27i-6c2.strace"
  check A27i-6c2-claim-preserved "the claimed marker is preserved in the root record directory (no CLEAN)" \
    bash -c "ls -A '$IL_RECDIR' | grep -q '^claim-$inv-'"
  il_record A27i-6c2 PENDING "$inv"
  il_flags A27i-6c2
  il_reset A27i-6c2 "$PLAT" "$PLAT_H"
  refused_again A27i-6c2-again
  verdict A27i-6c-points RECORDED "interruption points covered: (1) post-stop killed while waiting for the record lock (before claim) = A27i-6c1; (2) after the real marker claim, before CLEAN publication = A27i-6c2; (3) exception at CLEAN publication after claim = hermetic I2-T22 (regression)"
  ;;
# ---------------------------------------------------------------- A27i-6d/6e: orderly reboot, abrupt reset (driver acts)
A27i-6d-pre|A27i-6e-pre)
  n=${S%-pre}
  fixture_on "$n" || { il_flags "$S-end"; finish; }
  il_transport absent
  rm -f -- "$OUT/$n.inv"
  il_fix_release "$n-fix"
  il_probe_mode ""
  admitted_start "$n-start"
  printf '%s\n' "$IL_ADM_INV" >"$OUT/$n.inv"
  il_open "$n" || true
  journalctl --sync || true
  sync
  verdict "$n-ready" RECORDED "the driver now performs $([ "$n" = A27i-6d ] && echo 'an orderly reboot' || echo 'an abrupt VM reset') (probe invocation $(cat "$OUT/$n.inv" 2>/dev/null || echo NONE))"
  ;;
A27i-6d-post|A27i-6e-post)
  n=${S%-post}
  rec systemctl start jarvis-state-writer.socket
  il_status "$n-writer"
  # after each boot: revalidate the inert ExecStart and the fixture (r2 Condition 4)
  rec systemctl cat "$PLAT"; cp "$REC_O" "$OUT/$n-post.probe.cat"
  check "$n-inert-revalidated" "after boot: effective ExecStart is still the inert probe, admission pre-command the fixture" \
    bash -c "il=\$(grep -E '^ExecStart=.' '$OUT/$n-post.probe.cat' | tail -1); [ \"\$il\" = 'ExecStart=$PROBE_EXEC' ] && grep -qxF '$IL_PRE_FIX' '$OUT/$n-post.probe.cat'"
  il_fixture_setup "$n-post" "$CLONE" || true
  if [ -f "$OUT/$n.inv" ]; then
    inv=$(cat "$OUT/$n.inv")
    il_reopen "$n" || true
    prevboot=$IL_WB; prevbootu=${IL_WBU:-}
    check "$n-newboot" "boot changed: was $prevboot, now $(il_boot)" test "$prevboot" != "$(il_boot)"
    il_capture "$n" "$OUT/$n.journal.json" || true
    if [ "$n" = A27i-6d ]; then
      # orderly reboot: the manager stopped the probe; marker + post-stop clean receipt; no incident, no TRIP
      il_judge "$n" "$OUT/$n.journal.json" --unit="$PLAT" --handler="$PLAT_H" --inv="$inv" --boot="$prevboot" --unit-result=none \
        --main-exit=none --legs=none --trips=0 --handler-class=none --poststop=CLEAN
      il_record "$n" CLEAN "$inv" "$prevbootu"
      check "$n-claimed" "marker claimed before shutdown" il_markdir_empty
      # a verified clean receipt from a previous boot is admissible (Condition 2)
      admitted_start "$n-nextboot"
      il_case "$n-nextboot-stop" stopped 120 act_stop -- --inv="$IL_ADM_INV" --unit-result=none --deactivated=1 --legs=none --trips=0 \
        --handler-class=none --poststop=CLEAN
      il_record "$n-nextboot-stop" CLEAN "$IL_ADM_INV"
    else
      # abrupt reset: no stop ran; the previous-boot PENDING record survives and refuses the next start (incident path)
      il_record "$n" PENDING "$inv" "$prevbootu"
      gate_incident "$n-next"
      refused_again "$n-again"
    fi
  else verdict "$n-post" FAIL "no admitted invocation recorded before the $n boot"; fi
  il_flags "$n"
  ;;
# ---------------------------------------------------------------- A27i-7: writer controls -> TRIP UNCONFIRMED, flags held
A27i-7)
  fixture_on A27i-7 || { il_flags "$S-end"; finish; }
  il_transport absent
  for k in stopped masked refusing; do
    n="A27i-7-$k"
    il_fix_release "$n-fix"
    il_probe_mode ""
    admitted_start "$n-start"
    il_writer_fault "$k"
    # shellcheck disable=SC2046
    il_case "$n" stopped,handler 240 act_kill -- --inv="$IL_ADM_INV" --trips=0 $(incident_args UNCONFIRMED NO_TRANSPORT failed) \
      --main-exit=killed:9 --unit-result=signal
    il_record "$n" '!CLEAN'
    il_incident_durable "$n" "$IL_ADM_INV" UNCONFIRMED NO_TRANSPORT INCOMPLETE
    il_flags "$n"
    il_reset "$n" "$PLAT" "$PLAT_H"
    il_writer_fault restore
    il_status "$n-restored"
    refused_again "$n-again"
  done
  ;;
# ---------------------------------------------------------------- A27i-8: alert faults, delivery, replay, overlap
A27i-8)
  fixture_on A27i-8 || { il_flags "$S-end"; finish; }
  il_transport absent
  # (a) handler fails before its entry point: synchronous legs done, TRIP + alert pending, visible failure, replay
  il_handler_fault entry
  il_fix_release A27i-8a-fix; il_probe_mode ""; admitted_start A27i-8a-start
  inv=$IL_ADM_INV
  il_case A27i-8a stopped 180 act_kill -- --inv="$inv" --legs=sync --poststop=incident --trips=0 --handler-class=entryfail \
    --main-exit=killed:9 --unit-result=signal
  il_live A27i-8a-handler "$PLAT_H"
  check A27i-8a-visible "alert instance visibly failed" bash -c "[ \"\$(systemctl show -p ActiveState --value '$PLAT_H')\" = failed ]"
  il_incident_durable A27i-8a "$inv" PENDING PENDING NONE
  il_handler_fault none
  il_replay A27i-8a-replay1 "$inv" --legs=replay --trip-leg=CONFIRMED --trips=1 --alert-leg=NO_TRANSPORT
  il_replay A27i-8a-replay2 "$inv" --trips=0 --forbid-line='^JARVIS-INTERLOCK-(TRIP|HALT|RESTART-BLOCK) '
  il_incident_durable A27i-8a-after "$inv" CONFIRMED NO_TRANSPORT INCOMPLETE
  il_tripped A27i-8a-readback
  il_reset A27i-8a "$PLAT" "$PLAT_H"
  refused_again A27i-8a-again
  # (b) handler killed during execution: the writer is frozen so the TRIP child blocks inside the running handler;
  # its effective credentials are read live from /proc first (Condition 4), then the handler is killed.
  il_fix_release A27i-8b-fix; il_probe_mode ""; admitted_start A27i-8b-start
  inv=$IL_ADM_INV
  rec sudo -u jarvis /usr/bin/python3 -I -B "$PC" call --sock control --verb PING
  rec systemctl freeze jarvis-state-writer.service
  act_kill_handler() {
    local cg pid found=0
    act_kill
    for i in $(seq 1 60); do [ "$(systemctl show -p ActiveState --value "$PLAT_H")" = activating ] && break; sleep 1; done
    for i in $(seq 1 20); do
      cg=$(systemctl show -p ControlGroup --value "$PLAT_H")
      for pid in $(cat "/sys/fs/cgroup$cg/cgroup.procs" 2>/dev/null); do
        if tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null | grep -q '^/usr/bin/python3 -I -B -S -c '; then
          { grep -E '^(Uid|Gid|Groups|CapEff|CapPrm|CapAmb|NoNewPrivs):' "/proc/$pid/status"; ls -l "/proc/$pid/fd" | tail -n +2; } >"$OUT/A27i-8b.child-status.txt" 2>&1 && found=1
        fi
      done
      [ "$found" = 1 ] && break; sleep 1
    done
    verdict A27i-8b-child RECORDED "TRIP child live status: $(tr '\n' ' ' <"$OUT/A27i-8b.child-status.txt" 2>/dev/null | cut -c1-600)"
    rec systemctl kill -s KILL "$PLAT_H"
    rec systemctl thaw jarvis-state-writer.service
  }
  il_case A27i-8b stopped 240 act_kill_handler -- --inv="$inv" --trips=0 --main-exit=killed:9 --unit-result=signal --poststop=incident
  rec systemctl thaw jarvis-state-writer.service
  ju=$(jarvis_uid); jg=$(id -g jarvis)
  check A27i-8b-child-creds "TRIP child: Uid/Gid all jarvis ($ju/$jg), no supplementary groups, CapEff/CapPrm/CapAmb 0, NoNewPrivs 1 (live /proc)" \
    bash -c "f='$OUT/A27i-8b.child-status.txt'; grep -Eq '^Uid:[[:space:]]+$ju[[:space:]]+$ju[[:space:]]+$ju[[:space:]]+$ju\$' \$f && grep -Eq '^Gid:[[:space:]]+$jg[[:space:]]+$jg[[:space:]]+$jg[[:space:]]+$jg\$' \$f && grep -Eq '^Groups:[[:space:]]*\$' \$f && grep -Eq '^CapEff:[[:space:]]+0+\$' \$f && grep -Eq '^CapPrm:[[:space:]]+0+\$' \$f && grep -Eq '^CapAmb:[[:space:]]+0+\$' \$f && grep -Eq '^NoNewPrivs:[[:space:]]+1\$' \$f"
  il_live A27i-8b-handler "$PLAT_H"
  check A27i-8b-visible "alert instance visibly failed after the kill" bash -c "[ \"\$(systemctl show -p ActiveState --value '$PLAT_H')\" = failed ]"
  il_replay A27i-8b-replay1 "$inv" --trips=any --alert-leg=NO_TRANSPORT
  il_replay A27i-8b-replay2 "$inv" --trips=0 --forbid-line='^JARVIS-INTERLOCK-(TRIP CONFIRMED|HALT|RESTART-BLOCK) '
  il_reset A27i-8b "$PLAT" "$PLAT_H"
  refused_again A27i-8b-again
  # (c) delivery outcomes: invalid (wrong mode, failing), timing-out, successful
  for k in badmode fail timeout ok; do
    n="A27i-8c-$k"
    il_transport "$k"
    case "$k" in ok) al=DELIVERED; hr=success; hd=COMPLETE ;; *) al=UNDELIVERED; hr=failed; hd=INCOMPLETE ;; esac
    il_fix_release "$n-fix"; il_probe_mode ""; admitted_start "$n-start"
    extra=""; [ "$k" != badmode ] || extra="--forbid-line=^B6R1-TRANSPORT-SHOULD-NOT-RUN"
    # shellcheck disable=SC2046
    il_case "$n" stopped,handler 330 act_kill -- --inv="$IL_ADM_INV" --trips=1 $(incident_args CONFIRMED "$al" "$hr") \
      --main-exit=killed:9 --unit-result=signal $extra
    il_incident_durable "$n" "$IL_ADM_INV" CONFIRMED "$al" "$hd"
    il_tripped "$n-readback"
    il_flags "$n"
    il_reset "$n" "$PLAT" "$PLAT_H"
  done
  il_transport absent
  # (d) r2 Condition 7 overlap: the first callback is still running (TRIP blocked: writer frozen) when a second failure
  # of the guarded unit arrives (a refused start). Distinct durable incidents, bounded discovery of an unhandled one by
  # --status, replay of only unfinished legs, and no replay of a durably confirmed TRIP.
  il_fix_release A27i-8d-fix; il_probe_mode ""; admitted_start A27i-8d-start
  inv1=$IL_ADM_INV
  rec sudo -u jarvis /usr/bin/python3 -I -B "$PC" call --sock control --verb PING
  rec systemctl freeze jarvis-state-writer.service
  il_open A27i-8d || true
  act_kill
  for i in $(seq 1 60); do [ "$(systemctl show -p ActiveState --value "$PLAT_H")" = activating ] && break; sleep 1; done
  rec systemctl show -p ActiveState -p InvocationID "$PLAT_H"; verdict A27i-8d-handler1-live RECORDED "first callback live: $(tr '\n' ' ' <"$REC_O")"
  rec systemctl reset-failed "$PLAT"
  il_act_start
  check A27i-8d-second-refused "second start refused while the first callback runs (rc=$IL_RC)" test "$IL_RC" != 0
  sleep 3
  rec timeout 60 "$IL_DC" --status; cat "$REC_O" "$REC_E" >"$OUT/A27i-8d.census1.txt"
  verdict A27i-8d-census1 RECORDED "bounded census while callback 1 runs (rc=$REC_RC): $(grep -h 'JARVIS-INTERLOCK-STATUS' "$OUT/A27i-8d.census1.txt" | tr '\n' ' ' | cut -c1-600)"
  rec systemctl thaw jarvis-state-writer.service
  for i in $(seq 1 120); do case "$(systemctl show -p ActiveState --value "$PLAT_H")" in inactive|failed) break ;; esac; sleep 1; done
  il_capture A27i-8d "$OUT/A27i-8d.journal.json" || true
  rec timeout 60 "$IL_DC" --status; cat "$REC_O" "$REC_E" >"$OUT/A27i-8d.census2.txt"
  ids=$(grep -oE 'STATUS-INCIDENT id=[0-9a-f]{32}' "$OUT/A27i-8d.census2.txt" | cut -d= -f2 | sort -u | tr '\n' ' ')
  inv2=$(printf '%s\n' $ids | grep -vx "$inv1" | tail -1)
  check A27i-8d-distinct "distinct durable incidents for both failures (first $inv1, second ${inv2:-NONE}; all: $ids)" \
    bash -c "grep -q 'STATUS-INCIDENT id=$inv1 ' '$OUT/A27i-8d.census2.txt' && [ -n '$inv2' ]"
  check A27i-8d-first-confirmed "first incident durably TRIP CONFIRMED after the thaw" grep -Eq "STATUS-INCIDENT id=$inv1 .* trip=CONFIRMED " "$OUT/A27i-8d.census2.txt"
  if grep -Eq "STATUS-INCIDENT id=${inv2:-NONE} .*handler=NONE" "$OUT/A27i-8d.census2.txt"; then
    verdict A27i-8d-unhandled PASS "the coalesced second callback left incident $inv2 without a handler terminal record; --status discovers it (unhandled count: $(grep -o 'unhandled=[0-9]*' "$OUT/A27i-8d.census2.txt" | tail -1))"
    il_replay A27i-8d-replay2 "$inv2" --legs=replay --trip-leg=CONFIRMED --trips=1 --alert-leg=NO_TRANSPORT
  else verdict A27i-8d-unhandled RECORDED "systemd ran a handler for incident ${inv2:-NONE} as well (not coalesced): $(grep -h "id=${inv2:-NONE}" "$OUT/A27i-8d.census2.txt" | head -1)"; fi
  il_replay A27i-8d-replay1 "$inv1" --trips=0 --forbid-line='^JARVIS-INTERLOCK-(TRIP|HALT|RESTART-BLOCK) '
  il_tripped A27i-8d-readback
  il_flags A27i-8d
  il_reset A27i-8d "$PLAT" "$PLAT_H"
  ;;
# ---------------------------------------------------------------- A27i-9: drain, remove every proof artifact, uninstall
A27i-9)
  il_transport absent
  rm -f -- "$HOLD"
  il_handler_fault none
  [ ! -e "$IL_WFAULT_DIR/90-b6r1-refuse.conf" ] || il_writer_fault restore
  rec systemctl thaw jarvis-state-writer.service
  il_probe_off
  rec rm -rf -- "$IL_ANCHOR"
  rec chmod 0644 "$IL_FIXTURE"
  il_require_quiescent A27i-9-drained
  # base production command confirmed before uninstall (r2 Condition 4 A27i-9)
  rec systemctl cat "$PLAT"; cp "$REC_O" "$OUT/A27i-9.base.cat"
  check A27i-9-base-command "base production command: unit HALT line, restart-block check, death-check; ExecStart the platform daemon" base_ok "$OUT/A27i-9.base.cat"
  check A27i-9-proof-gone "probe drop-in, mode file, anchor, transport and fault drop-ins removed; fixture not executable" \
    bash -c "[ ! -e '$PROBE_DROPIN' ] && [ ! -e '$PROBE_MODE' ] && [ ! -e '$IL_ANCHOR' ] && [ ! -e '$IL_TRANSPORT' ] && [ ! -e '$IL_HFAULT_DIR/90-b6r1-fault.conf' ] && [ ! -e '$IL_WFAULT_DIR/90-b6r1-refuse.conf' ] && [ ! -x '$IL_FIXTURE' ]"
  # r2 Condition 4: IN_STAGE12=no is permitted for the reviewed A27i-9 teardown on the named disposable Clone A
  il_uninstall A27i-9 no
  rec systemctl show -p DropInPaths "$PLAT"
  check A27i-9-dropins "platform unit has no drop-in left ($(cat "$REC_O"))" grep -qx 'DropInPaths=' "$REC_O"
  il_inventory A27i-9-final
  verdict A27i-9-archive RECORDED "record/incident/marker archive (/var/lib/jarvis-interlock-archive) and every A27i capture stay for A29 (g29-collect)"
  ;;
# ---------------------------------------------------------------- diag only: Stage 12 on an untripped quiescent fixture
D-IL-S12-stop)
  # Stage 12 order: maintenance inhibit (diag fixture: the BACKUP_IN_PROGRESS file; created, never removed), C8
  # quiescence (writer stopped socket-then-service with the cgroup check), then the runbook's uninstall (IN_STAGE12=yes).
  [ -e /etc/jarvis/BACKUP_IN_PROGRESS ] || { rec install -o root -g root -m 0644 /dev/null /etc/jarvis/BACKUP_IN_PROGRESS; }
  verdict D-IL-S12-inhibit RECORDED "maintenance inhibit file: $(stat -c '%U:%G %a %h %n' /etc/jarvis/BACKUP_IN_PROGRESS 2>&1) (diag fixture)"
  rec systemctl show -p ControlGroup --value jarvis-state-writer.service; cg=$(tr -d '\n' <"$REC_O")
  rec systemctl stop jarvis-state-writer.socket
  rec systemctl stop jarvis-state-writer.service
  rec /usr/bin/python3 -I -B "$APP/deploy/state/jarvis-verify-stopped" jarvis-state-writer.service "$cg"
  check D-IL-S12-stopped "writer stopped (socket, then service) and verified (jarvis-verify-stopped exit $REC_RC)" test "$REC_RC" = 0
  il_uninstall D-IL-S12 yes
  il_require_quiescent D-IL-S12-quiescent
  il_c8_absent D-IL-S12-pre-verify
  ;;
D-IL-S12-residual)
  rec install -o root -g root -m 0755 "$APP/deploy/cp0708/jarvis-restart-block-check" "$IL_RB"
  verdict D-IL-S12-residual RECORDED "residual interlock file planted for the detection control: $IL_RB"
  ;;
D-IL-S12-clean)
  rec rm -f -- "$IL_RB"
  il_c8_absent D-IL-S12-clean
  rec systemctl start jarvis-state-writer.socket
  il_status D-IL-S12-writer
  il_install D-IL-S12-reinstall && verdict D-IL-S12-reinstall PASS "Stage 12 reinstall under HALT: same reviewed bytes, empty verified marker directory, no release record" \
    || verdict D-IL-S12-reinstall FAIL "reinstall not verified"
  ;;
# ---------------------------------------------------------------- diag only: V9-3-interlock rehearsal + positive control
D-IL-V9)
  il_probe_on D-IL-V9 identical
  il_refusal_case D-IL-V9-rb 4 rb
  il_flags D-IL-V9-rb
  il_reset D-IL-V9-rb "$PLAT" "$PLAT_H"
  il_probe_off
  il_refusal_case D-IL-V9-halt 3 halt
  il_flags D-IL-V9-halt
  il_reset D-IL-V9-halt "$PLAT" "$PLAT_H"
  # positive control: the same capture + judge must SEE an ExecStart execution (inert probe in a transient unit)
  il_probe_mode "--exit-after 3:0"
  pc=b6r1-exec-control.service
  act_pc() { rec timeout 60 systemd-run --unit="$pc" --uid=jarvis --gid=jarvis -p WorkingDirectory=/srv/jarvis/app $PROBE_EXEC; }
  il_open D-IL-V9-pc || true
  act_pc
  il_wait D-IL-V9-pc 60 --unit="$pc" --need=job,stopped || true
  il_capture D-IL-V9-pc "$OUT/D-IL-V9-pc.journal.json" || true
  il_judge D-IL-V9-pc-yes "$OUT/D-IL-V9-pc.journal.json" --unit="$pc" --main=yes --start-job=done
  set +e; $ILJ judge "$OUT/D-IL-V9-pc.journal.json" --mark-start="$IL_WS" --mark-end="$IL_WE" --boot="$IL_WB" --unit="$pc" --main=no >"$OUT/D-IL-V9-pc.neg.judge" 2>&1; set -e
  check D-IL-V9-positive-control "the V9 'no-main-execution' check FAILS on a capture where ExecStart ran (it can see execution)" \
    grep -q '^CHECK|no-main-execution|FAIL|' "$OUT/D-IL-V9-pc.neg.judge"
  rec systemctl reset-failed "$pc"
  rm -f -- "$PROBE_MODE"
  ;;
*) verdict g27i FAIL "unknown step '$S'" ;;
esac
il_flags "$S-end"
finish
