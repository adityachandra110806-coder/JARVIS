#!/bin/bash
# V9-3 .. V9-8 on Clone B ONLY (Owner Decision 50, Council CQ-4). THE ONLY HALT REMOVAL IN THIS KIT.
# One script so a single trap covers every step after the release: on ANY exit (success, failure, error,
# SIGHUP from a dropped SSH session, SIGINT, SIGTERM) HALT is re-asserted (touch, chown root:root,
# chmod 0644, sync) before the script ends. The host driver then re-checks HALT independently and the
# clone is deleted on completion or failure.
# Usage: v9-03-release.sh <exact clone name> <R0 = sha256 of /etc/jarvis/RESTART_BLOCK recorded at V9-0>
source /opt/b6r1proof/lib.sh
# r12: interlock v2 helpers (COUNCIL-b6r1-interlock-v2-r1 Condition 6): cursor-bounded capture + judge for
# V9-3-interlock and V9-8. il-lib.sh never touches HALT or RESTART_BLOCK; HALT removal stays below, under the trap.
source /opt/b6r1proof/il-lib.sh
NAME=${1:-}; R0=${2:-}
J="/usr/bin/python3 -I -B $KIT/helpers.py jget"
AJ() { sudo -u jarvis /usr/bin/python3 -I -B "$PC" "$@"; }
JENV() { sudo -u jarvis bash -c "set -a; source /etc/jarvis/jarvis.env; set +a; cd /srv/jarvis/app; exec \"\$@\"" bash "$@"; }
rb_sha() { sha256sum /etc/jarvis/RESTART_BLOCK 2>/dev/null | cut -d' ' -f1; }
nonce() { head -c16 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

# ---------- preconditions (nothing removed yet) ----------
[[ "$NAME" =~ ^jarvis-b6r1-v9-[0-9]{6}$ ]] || { verdict V9-3 FAIL "bad clone name '$NAME'"; finish; }
[ "$(cat /var/lib/b6r1-v9/CLONE_NAME 2>/dev/null)" = "$NAME" ] || { verdict V9-3 FAIL "guest marker != $NAME: refusing (V9-pre)"; finish; }
[ -f "$OUT/V9-PREFLIGHT-GOREADY" ] || { verdict V9-3 FAIL "V9-2 GO-READY not recorded: refusing"; finish; }
halt_matches_h0 || { verdict V9-3 FAIL "HALT not at H0 before release: refusing"; finish; }
[ -n "$R0" ] && [ "$(rb_sha)" = "$R0" ] || { verdict V9-3 FAIL "RESTART_BLOCK sha256 $(rb_sha) != R0 $R0: refusing"; finish; }
systemctl is-enabled --quiet jarvis-reconciliation-sweep.timer && { verdict V9-3 FAIL "sweep timer enabled: refusing"; finish; }
# r12: V9-1 must have installed the Stage 9 platform unit + Stage 9i interlock (v9-01i-interlock.sh PASS) and the
# guarded unit must be quiescent, before anything is released.
[ -f "$OUT/V9-1I-INSTALLED" ] || { verdict V9-3 FAIL "V9-1 interlock install not recorded: refusing"; finish; }
[ -f "$PLAT_DDIR/$IL_DROPIN_NAME" ] && [ -f "$IL_RB" ] && [ -f "$IL_DC" ] && [ -f "$IL_ALERT_T" ] || { verdict V9-3 FAIL "interlock files not installed: refusing"; finish; }
[ ! -e "$PROBE_DROPIN" ] && [ ! -L "$PROBE_DROPIN" ] || { verdict V9-3 FAIL "proof-only probe drop-in present on Clone B: refusing"; finish; }
case "$(systemctl show -p ActiveState --value "$PLAT")" in inactive|failed) ;; *) verdict V9-3 FAIL "$PLAT not quiescent: refusing"; finish ;; esac

# ---------- the trap (installed BEFORE the release) ----------
reassert_halt() {
  local rc=$?
  trap - EXIT HUP INT TERM
  set +e
  [ -e "$HALT" ] || touch "$HALT"
  chown root:root "$HALT"; chmod 0644 "$HALT"; sync
  echo "TRAP|HALT re-asserted: $(stat -c '%U:%G %a %h %F' "$HALT" 2>&1) (exit status was $rc)"
  printf '%s\tTRAP\tHALT re-asserted: %s\n' "$(date -u +%FT%TZ)" "$(stat -c '%U:%G %a %h' "$HALT" 2>&1)" >>"$OUT/verdicts.tsv"
  exit "$rc"
}
trap reassert_halt EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
stop_now() { verdict "$1" FAIL "$2 -> stopping; trap re-asserts HALT"; FAILED=1; echo "STEPGROUP|$SCRIPT|FAILED"; exit 1; }

# ---------- V9-3 release ----------
oldpid=$(writer_pid)
verdict V9-3-auth RECORDED "Decision 50 release on $NAME (HP record names this clone); old writer MainPID=$oldpid"
rec rm -- "$HALT"
[ ! -e "$HALT" ] || stop_now V9-3-rm "HALT still present after rm"
verdict V9-3-halt-absent PASS "HALT removed by the proof script (Decision 50)"
rec systemctl restart jarvis-state-writer.service
[ "$REC_RC" = 0 ] || stop_now V9-3-restart "writer restart rc=$REC_RC"
sleep 2
newpid=$(writer_pid)
[ -n "$newpid" ] && [ "$newpid" != 0 ] && [ "$newpid" != "$oldpid" ] || stop_now V9-3-newpid "MainPID old=$oldpid new=$newpid"
rec AJ call --sock control --verb SAFETY_STATUS --args "{\"nonce\":\"$(nonce)\"}"
cp "$REC_O" "$OUT/V9-3-status.json"
cr=$($J "$OUT/V9-3-status.json" 'd["creds"]')
[ "$cr" = "[{\"gid\": $(state_gid), \"pid\": $newpid, \"uid\": $(state_uid)}]" ] || stop_now V9-3-auth "reply creds $cr != new writer pid $newpid uid/gid jarvis-state"
verdict V9-3-auth PASS "reply authenticated: one SCM_CREDENTIALS record pid=$newpid (new MainPID) uid/gid jarvis-state"
wl=$($J "$OUT/V9-3-status.json" 'd["reply"]["result"]["writer_latched"]')
[ "$wl" = false ] || stop_now V9-3-latched "writer_latched=$wl"
verdict V9-3-writer_latched PASS "writer_latched false from the authenticated fresh writer"
[ "$(rb_sha)" = "$R0" ] || stop_now V9-3-RESTART_BLOCK "RESTART_BLOCK $(rb_sha) != R0"
verdict V9-3-RESTART_BLOCK PASS "RESTART_BLOCK present, sha256 == R0 (CQ-4)"

# ---------- V9-3-interlock (r12; COUNCIL-b6r1-interlock-v2-r1 Condition 6, exact proof requirement) ----------
# In this trap window, after the fresh authenticated writer and R0: record boot id + journal cursor (il_open, inside
# il_case), start the production unit ONCE, wait within a bounded deadline for the manager result and a unique
# handler terminal record, then judge the cursor-bounded capture (start + end markers read back, journalctl rc 0):
# failed start; exactly one failing ExecStartPre exited/4; the exact JARVIS-RESTART-BLOCK-REFUSAL line from the
# restart-block pre-command of this invocation (trusted _SYSTEMD_UNIT/_SYSTEMD_INVOCATION_ID/_BOOT_ID + manager
# UNIT/INVOCATION_ID from _PID 1); no death-check admission; no ExecStart execution (no main-process line, no
# ExecStart exit, no Started job message - the same check FAILS on the diag positive control D-IL-V9-pc); no
# HALT-refusal line; one correlated journal-only handler record; no incident leg; no writer TRIP; root record and
# marker inventory unchanged. Then HALT absent, R0 unchanged, the same authenticated fresh writer with
# writer_latched=false. Any missing, ambiguous or invalid observation stops here, inside the trap, before V9-4.
# Every observation is taken before reset-failed; nothing relies on post-exit ExecMainPID or InvocationID.
il_refusal_case V9-3-interlock 4 rb
check V9-3-interlock-halt-absent "HALT still absent (a refused start asserts no flag)" bash -c "[ ! -e '$HALT' ] && [ ! -L '$HALT' ]"
check V9-3-interlock-R0 "RESTART_BLOCK sha256 == R0 after the refused start" test "$(rb_sha)" = "$R0"
il_status V9-3-interlock-writer
check V9-3-interlock-writer-same "writer MainPID $IL_WP == the fresh writer $newpid" test "$IL_WP" = "$newpid"
check V9-3-interlock-writer_latched "authenticated writer still reports writer_latched=false" test "$IL_WL" = false
[ "$FAILED" = 0 ] || stop_now V9-3-interlock "production-unit restart-block refusal not proven"
il_reset V9-3-interlock "$PLAT" "$PLAT_H"
verdict V9-3-interlock PASS "RESTART_BLOCK refused jarvis-platform.service after release: ExecStartPre status 4 + exact line, no death-check admission, no ExecStart, no TRIP; HALT absent; R0; writer_latched=false"

# ---------- V9-4 preflight GO ----------
run_a17_preflight; cp "$REC_O" "$OUT/V9-4-preflight.txt"
check_go V9-4
[ "$FAILED" = 0 ] || stop_now V9-4 "preflight not GO"

# ---------- V9-5 one real sweep pass ----------
hb_snapshot >"$OUT/V9-5-hb-before.json" 2>&1 || true
t5=$(date +%s); sleep 1
rec systemctl start jarvis-reconciliation-sweep.service; s5=$REC_RC
sleep 1
jctl_since "$t5" -u jarvis-reconciliation-sweep.service >"$OUT/V9-5-sweep-journal.txt" 2>&1 || true
jctl_since "$t5" -u jarvis-state-writer.service >"$OUT/V9-5-writer-journal.txt" 2>&1 || true
check V9-5-rc "sweep unit start rc=$s5 (expect 0)" test "$s5" = 0
check V9-5-swept 'sweep JSON "swept": true' grep -q '"swept": true' "$OUT/V9-5-sweep-journal.txt"
# F-ALIGN-3: the built writer logs no line for an accepted SWEEP_PASS (core/state_writer.py a7ffec2 prints only
# STATE-WRITER-REFUSAL/-INTERNAL/-STARTUP-REFUSED/-FATAL: :245,601,1133,1138,1166). The contract's journal clause
# ("SWEEP_PASS accepted from uid jarvis, cgroup ...") is therefore UNVERIFIED here; substitute evidence below:
# swept:true from the unit (only reachable after admission (a) and publication (g), state_writer.py:812-880),
# no writer refusal/internal line in the window, and the heartbeat row written at the pass-start writer clock.
# K-4 supersedes the F-ALIGN-3 note above: c5799d9 core/state_writer.py:902-917 logs the accepted pass.
wj_since "$t5" >"$OUT/V9-5-writer-journal.cat" 2>&1 || true
# r10 (director 2026-12-12): systemd clears both ExecMainPID and InvocationID once a Type=oneshot unit deactivates
# (runs ...20261212T013507Z and ...20261212T041221Z). Take the sweep's PID from its own captured output instead:
# V9-5-sweep-journal.txt (journalctl -u jarvis-reconciliation-sweep.service, this pass's window) must hold exactly one
# '"swept": true' line, tagged python[PID]/python3[PID]; exactly one distinct PID -> swpid, anything else -> NONE -> FAIL.
swpid=$(grep -F '"swept": true' "$OUT/V9-5-sweep-journal.txt" 2>/dev/null | grep -oE ' python3?\[[0-9]+\]: ' | grep -oE '[0-9]+' | sort -u || true)
case "$swpid" in ''|*[!0-9]*) swpid=NONE ;; esac
verdict V9-5-sweep-pid RECORDED "sweep PID from the unit's own swept:true line: _PID=$swpid (ExecMainPID after exit: $(systemctl show -p ExecMainPID --value jarvis-reconciliation-sweep.service))"
check V9-5-journal "exactly one full-match STATE-WRITER-SWEEP peer_uid=$(jarvis_uid) peer_pid=$swpid (sweep PID from its swept:true line) cgroup=$SWEEP_CG swept=true refused=- heartbeat_at=<float>" \
  bash -c "[ \"\$(grep -c '^STATE-WRITER-SWEEP ' '$OUT/V9-5-writer-journal.cat')\" = 1 ] && grep -Eqx 'STATE-WRITER-SWEEP peer_uid=$(jarvis_uid) peer_pid=$swpid cgroup=$SWEEP_CG swept=true refused=- heartbeat_at=[0-9]+(\.[0-9]+)?(e[+-]?[0-9]+)?' '$OUT/V9-5-writer-journal.cat'"
hbj5=$(grep -Eo 'heartbeat_at=[0-9.e+-]+$' "$OUT/V9-5-writer-journal.cat" | head -1 | cut -d= -f2)
check V9-5-no-writer-refusal "no STATE-WRITER-REFUSAL/INTERNAL/FATAL line during the pass" \
  bash -c "! grep -Eq 'STATE-WRITER-(REFUSAL|INTERNAL|FATAL)' '$OUT/V9-5-writer-journal.txt'"
t5e=$(date +%s)
hb_snapshot >"$OUT/V9-5-hb-after.json" 2>&1 || true
# A-08 resolved (hbstate.py header): row resource_state['recovery_sweep_heartbeat']; first write -> generation 0,
# later writes -> generation+1 (F-ALIGN-5); payload.last_swept_at = writer clock at pass start (3.8 (e)).
HJ="/usr/bin/python3 -I -B $KIT/helpers.py jget"
g0=$($HJ "$OUT/V9-5-hb-before.json" 'd["heartbeat"]["generation"] if d["heartbeat"] else None' 2>&1)
g1=$($HJ "$OUT/V9-5-hb-after.json" 'd["heartbeat"]["generation"] if d["heartbeat"] else None' 2>&1)
ls1=$($HJ "$OUT/V9-5-hb-after.json" 'd["heartbeat"]["payload"]["last_swept_at"] if d["heartbeat"] else None' 2>&1)
adm=$($HJ "$OUT/V9-5-hb-after.json" 'd.get("heartbeat_admissible")' 2>&1)
check V9-5-generation "heartbeat generation before=$g0 after=$g1 (fresh row -> 0, existing -> +1)" \
  bash -c "if [ '$g0' = null ]; then [ '$g1' = 0 ]; else [ '$g1' = \$(( $g0 + 1 )) ] 2>/dev/null; fi"
check V9-5-last_swept_at "last_swept_at=$ls1 within [$t5-5, $t5e+5] (journal window of the pass)" \
  /usr/bin/python3 -I -c "import sys; v=float(sys.argv[1]); sys.exit(0 if $t5-5 <= v <= $t5e+5 else 1)" "$ls1"
check V9-5-admissible "_heartbeat_admissible(now, row) == true (persistent_guards.py:481, read as jarvis-state)" test "$adm" = true
check V9-5-journal-heartbeat "journal heartbeat_at=$hbj5 == stored last_swept_at=$ls1" \
  /usr/bin/python3 -I -c "import sys; sys.exit(0 if float(sys.argv[1]) == float(sys.argv[2]) else 1)" "$hbj5" "$ls1"
[ "$FAILED" = 0 ] || stop_now V9-5 "sweep pass not proven"

# ---------- V9-6 rate limit and shell peer ----------
t6=$(date +%s); sleep 1
rec systemctl start jarvis-reconciliation-sweep.service
sleep 1
jctl_since "$t6" -u jarvis-reconciliation-sweep.service -u jarvis-state-writer.service >"$OUT/V9-6-journal.txt" 2>&1 || true
check V9-6-rate "second start at once -> ERR_SWEEP_RATE" grep -q 'ERR_SWEEP_RATE' "$OUT/V9-6-journal.txt"
hb_snapshot >"$OUT/V9-6-hb-after.json" 2>&1 || true
check V9-6-unchanged "heartbeat row unchanged by the refused pass" \
  test "$($HJ "$OUT/V9-5-hb-after.json" 'd["heartbeat"]')" = "$($HJ "$OUT/V9-6-hb-after.json" 'd["heartbeat"]')"
rec JENV "$VPY" -B "$KIT/helpers.py" sweep_client
cp "$REC_O" "$OUT/V9-6-shell.json"
check V9-6-shell "jarvis shell SWEEP_PASS via StateClient.from_environment -> ERR_SWEEP_PEER (K-2)" out_has 'ERR_SWEEP_PEER'
rec AJ call --sock state --verb SWEEP_PASS --args "{\"role\":\"reconciliation_sweep\",\"preflight_go\":true,\"report_sha256\":\"$(printf '0%.0s' {1..64})\"}"
cp "$REC_O" "$OUT/V9-6-shell-raw.json"
check V9-6-shell-raw "raw SWEEP_PASS from a jarvis shell -> ERR_SWEEP_PEER (independent of the client)" out_has '"error": "ERR_SWEEP_PEER"'

# ---------- V9-7 Codex-disabled at real GO ----------
# K-3 (REVIEW-INTEGRATED): in R1, route_entrypoint.main() calls f108_supervision.supervise() first, which refuses
# F108_NOT_AVAILABLE_IN_R1 before the Codex-disabled check (c5799d9 f108_supervision.py:285-293; contract 5.2 order,
# C-T15). The kit expects that code, dispatched false, no ledger row, no audit row. Contract 7.3 V9-7 text
# ("CODEX_DISABLED") needs the matching amendment; the CODEX_DISABLED proof in R1 stays with the hermetic X tests.
rec AJ call --sock state --verb AUDIT_READ_RECENT --args '{"limit":50}'; cp "$REC_O" "$OUT/V9-7-audit-before.json"
rec JENV "$VPY" -B "$KIT/helpers.py" route_payload; cp "$REC_O" "$OUT/V9-7-payload.json"
rec bash -c "sudo -u jarvis bash -c 'set -a; source /etc/jarvis/jarvis.env; set +a; cd /srv/jarvis/app; exec $VPY -B -m core.route_entrypoint' < '$OUT/V9-7-payload.json'"
cp "$REC_O" "$OUT/V9-7-route.json"
check V9-7-dispatched '"dispatched": false' out_re '"dispatched": ?false'
check V9-7-refused '"refused": "F108_NOT_AVAILABLE_IN_R1" (K-3)' out_re '"refused": ?"F108_NOT_AVAILABLE_IN_R1"'
check V9-7-code '"code": "F108_NOT_AVAILABLE_IN_R1"' out_re '"code": ?"F108_NOT_AVAILABLE_IN_R1"'
check V9-7-codex-line "preflight in the same run reported codex disabled (V9-4 'codex dispatch: DISABLED')" grep -qF 'codex dispatch: DISABLED (every Codex dispatch path refuses)' "$OUT/V9-4-preflight.txt"
rec /usr/bin/python3 -I -B "$KIT/helpers.py" ledger_args "$OUT/V9-7-payload.json"; largs=$(head -1 "$REC_O")   # root: $OUT is 0700
verdict V9-7-ledger-args RECORDED "LEDGER_LOOKUP args (MissionRunner key: step_id_for + step_payload): $largs"
rec AJ call --sock state --verb LEDGER_LOOKUP --args "$largs"
cp "$REC_O" "$OUT/V9-7-ledger.json"
check V9-7-ledger "LEDGER_LOOKUP result null (A-10 resolved: MissionRunner's own ledger key)" test "$($J "$OUT/V9-7-ledger.json" 'd["reply"]["result"]')" = null
rec AJ call --sock state --verb AUDIT_READ_RECENT --args '{"limit":50}'; cp "$REC_O" "$OUT/V9-7-audit-after.json"
check V9-7-no-intent "no new audit row (AUDIT_READ_RECENT identical before/after)" \
  test "$($J "$OUT/V9-7-audit-before.json" 'd["reply"]["result"]')" = "$($J "$OUT/V9-7-audit-after.json" 'd["reply"]["result"]')"

# ---------- V9-8 re-assert HALT (explicit; the trap would also do it) ----------
rec touch "$HALT"; rec chown root:root "$HALT"; rec chmod 0644 "$HALT"; sync
check V9-8-HALT "HALT root:root 644 1" test "$(stat -c '%U:%G %a %h' "$HALT")" = "root:root 644 1"
halt_id >"$OUT/H1-reasserted"
run_a17_preflight; cp "$REC_O" "$OUT/V9-8-preflight.txt"
check_goready V9-8-preflight
t8=$(date +%s); sleep 1
rec systemctl start jarvis-reconciliation-sweep.service; s8=$REC_RC
rec systemctl show -p ExecStartPre jarvis-reconciliation-sweep.service
check V9-8-sweep "sweep start fails (rc=$s8), ExecStartPre status=3" bash -c "[ $s8 != 0 ] && grep -q 'status=3' '$REC_O'"
check V9-8-RESTART_BLOCK "RESTART_BLOCK sha256 == R0" test "$(rb_sha)" = "$R0"
# r12 (Condition 6): repeat the correlated production refusal with HALT restored: status 3 must win (the unit's HALT
# line refuses first; the restart-block check and the death-check never run).
il_refusal_case V9-8-interlock 3 halt
check V9-8-interlock-R0 "RESTART_BLOCK sha256 == R0 after the HALT refusal" test "$(rb_sha)" = "$R0"
check V9-8-interlock-HALT "HALT root:root 644 1 after the refusal" test "$(stat -c '%U:%G %a %h' "$HALT")" = "root:root 644 1"
il_reset V9-8-interlock "$PLAT" "$PLAT_H"
finish
