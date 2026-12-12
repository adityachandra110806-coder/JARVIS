#!/bin/bash
# gd-alertctx.sh STEP - COUNCIL-b6r1-interlock-v2-r2 Condition 1 Linux-root integration test (authorized diag clone,
# enrolled, interlock installed, writer running; run AFTER D-IL-ARMED because it TRIPs the real writer). Uses
# systemd-run with the EXACT [Service] execution properties of the installed literal alert instance to exercise:
# the installed helper's --status (judged against the record directory's known census and expected exit), both
# protected flag pins and the record pin, and the REAL TRIP child (il_alertctx.py) - recording mount IDs, the child's
# real/effective/saved IDs, supplementary groups, capability masks, the inherited-descriptor census (the child refuses
# with code DESCRIPTORS otherwise), NoNewPrivs, and the authenticated writer's peer and read-back evidence. A transient
# unit under another name supplies SANDBOX evidence only; the literal OnFailure instance is proven by D-IL-V9 (journal-
# only refusals) and D-IL-ARMED (an incident whose TRIP reaches the real writer). LF, no BOM.
source /opt/b6r1proof/lib.sh
source /opt/b6r1proof/il-lib.sh
S=${1:-D-IL-ALERTCTX}
J="/usr/bin/python3 -I -B $KIT/helpers.py jget"
halt_guard "$S-HALT-before"
# 1. the exact execution properties, from the installed literal instance (everything in [Service] but ExecStart/Type)
rec systemctl cat "$PLAT_H"; cp "$REC_O" "$OUT/$S.alert.cat"
props=()
while IFS= read -r l; do props+=(-p "$l"); done < <(awk '/^\[/{sec=$0; next} sec=="[Service]" && /^[A-Za-z]+=/ && !/^(ExecStart|Type|TimeoutStartSec)=/' "$OUT/$S.alert.cat")
verdict "$S-props" RECORDED "systemd-run properties from the installed alert unit: ${props[*]}"
il_alert_props "$S"
# 2. --status in that sandbox, judged against the known census
want_state=ABSENT
[ ! -e "$IL_REC" ] || want_state=$($ILFIX parse "$IL_REC" | sed -n 's/^state=\([A-Z]*\) .*/\1/p')
n_inc=$(find "$IL_RECDIR" -mindepth 1 -maxdepth 1 -name 'incident-*' | wc -l)
n_res=$(find "$IL_RECDIR" -mindepth 1 -maxdepth 1 ! -name last-invocation ! -name .lock ! -name .handler.lock ! -name archive ! -name 'incident-*' | wc -l)
want_rc=2; [ "$n_inc" = 0 ] && [ "$n_res" = 0 ] && { [ "$want_state" = RELEASED ] || [ "$want_state" = CLEAN ]; } && want_rc=0
rec timeout 120 systemd-run --wait --pipe --collect --quiet --unit="b6r1-alertctx-status-$$" "${props[@]}" "$IL_DC" --status
cp "$REC_O" "$OUT/$S.status.out"; cp "$REC_E" "$OUT/$S.status.err"
check "$S-status" "sandboxed --status rc=$REC_RC (expect $want_rc), census record=$want_state incidents=$n_inc residue=$n_res ($(grep -h 'JARVIS-INTERLOCK-STATUS record=' "$REC_O" "$REC_E" | head -1))" \
  bash -c "[ $REC_RC = $want_rc ] && grep -hq 'JARVIS-INTERLOCK-STATUS record=$want_state incidents=$n_inc .*residue=$n_res' '$OUT/$S.status.out' '$OUT/$S.status.err'"
check "$S-status-no-handler-unavailable" "no pin/handler failure in the sandbox" bash -c "! grep -hq 'HANDLER UNAVAILABLE\|CHECK-ERROR' '$OUT/$S.status.out' '$OUT/$S.status.err'"
# 3. pins + real TRIP child in that sandbox; writer evidence in a cursor-bounded window
il_status "$S-before"
il_open "$S" || true
rec timeout 120 systemd-run --wait --pipe --collect --quiet --unit="b6r1-alertctx-$$" "${props[@]}" /usr/bin/python3 -I -B "$KIT/il_alertctx.py"
sed -n 's/^B6R1-ALERTCTX //p' "$REC_O" >"$OUT/$S.json"
verdict "$S-raw" RECORDED "rc=$REC_RC $(head -c 900 "$OUT/$S.json")"
sleep 1
il_capture "$S" "$OUT/$S.journal.json" || true
g() { { $J "$OUT/$S.json" "$1" 2>/dev/null || echo NONE; } | sed 's/^"\([^"]*\)"$/\1/'; }
ju=$(jarvis_uid); jg=$(id -g jarvis)
check "$S-no-errors" "probe ran without error ($(g 'd["errors"]'))" test "$(g 'd["errors"]')" = '[]'
check "$S-self" "sandbox NoNewPrivs=1 (self: $(g 'd["self"]'))" test "$(g 'd["self"]["NoNewPrivs"]')" = 1
verdict "$S-mounts" RECORDED "mount IDs in the sandbox: $(g 'd["mounts"]')"
check "$S-anchor-pin" "protected /etc/jarvis pin ok, HALT and RESTART_BLOCK verified ($(g 'd["anchor_pin"]'))" \
  bash -c "[ '$(g 'd["anchor_pin"]["ok"]')' = true ] && [ '$(g 'd["anchor_pin"]["HALT"]')' = true ] && [ '$(g 'd["anchor_pin"]["RESTART_BLOCK"]')' = true ]"
check "$S-record-pin" "root record directory pin ok ($(g 'd["record_pin"]'))" test "$(g 'd["record_pin"]["ok"]')" = true
check "$S-child-ids" "TRIP child resuid/resgid all jarvis ($ju/$jg), groups [] ($(g '[d["trip_child"]["resuid"], d["trip_child"]["resgid"], d["trip_child"]["groups"]]'))" \
  test "$(g '[d["trip_child"]["resuid"], d["trip_child"]["resgid"], d["trip_child"]["groups"]]')" = "[[$ju, $ju, $ju], [$jg, $jg, $jg], []]"
check "$S-child-caps" "TRIP child CapEff/CapPrm/CapAmb all zero ($(g 'd["trip_child"]["caps"]'))" \
  test "$(g 'd["trip_child"]["caps"]')" = '{"CapAmb": "0000000000000000", "CapEff": "0000000000000000", "CapPrm": "0000000000000000"}'
check "$S-child-fds" "TRIP child inherited no descriptor > 2 (code $(g 'd["trip_child"]["code"]') != DESCRIPTORS)" test "$(g 'd["trip_child"]["code"]')" != DESCRIPTORS
check "$S-trip" "candidate parse of the child result: CONFIRMED ($(g 'd["trip_parse"]'))" test "$(g 'd["trip_parse"][0]')" = CONFIRMED
cid=$(g 'd["trip_child"]["correlation_id"]'); cpid=$(g 'd["trip_child"]["pid"]')
check "$S-writer-peer" "writer journal: STATE-WRITER-TRIP peer_uid=$ju peer_pid=$cpid code=TRIPPED correlation_id=$cid (authenticated writer peer)" \
  bash -c "grep -F 'STATE-WRITER-TRIP peer_uid=$ju peer_pid=$cpid code=TRIPPED ' '$OUT/$S.journal.json' | grep -qF 'correlation_id=$cid '"
il_tripped "$S-readback"
il_flags "$S"
finish
