#!/bin/bash
# A23 tripwire (AppArmor enforced): confined exec -> EACCES; tripwire service once -> JARVIS-TRIPWIRE-ALERT;
# HALT untouched (present); --dry-run --assume-halt-absent --since-boot writes nothing.
# ASSUMPTION A-16: the tripwire .service (not the timer) is installed from the app tree to /usr/local/lib/systemd/system
# like the writer units, started once, never enabled; its ExecStart path is whatever the reviewed unit names.
# r5 (Council COUNCIL-b6r1-a14-apparmor-r2 condition 5, contract r2.9 7.2 A23), exact text:
# "Run the confined throwaway probe with /usr/bin/python3 -I -B -S. Attempt os.execv('/bin/true', ['true']). Catch only
#  the expected EACCES at that call and emit A23-EXPECTED-EACCES for the kit to verify. Require the matching AppArmor
#  exec denial and the journal alert JARVIS-TRIPWIRE-ALERT exec denied: /usr/bin/true; HALT present (untouched)."
# Also: keep --dry-run --assume-halt-absent --since-boot, verify HALT and cursor nonmutation, record every alert reason;
# if there is no live allowlisted getattr sample, E-T5 is the hermetic evidence. The census check FAILS on missing,
# unreadable or unparseable evidence (census.py ships in the formal Clone A kit).
source /opt/b6r1proof/lib.sh
CENSUS="$KIT/census.py"
ALERT_EXEC='JARVIS-TRIPWIRE-ALERT exec denied: /usr/bin/true; HALT present (untouched)'
if [ "$(cat /sys/module/apparmor/parameters/enabled 2>/dev/null)" != Y ]; then
  verdict A23 NOT-RUN "AppArmor absent: tripwire must print NOT APPLICABLE (never PASS)"
  rec /usr/bin/python3 -I -B "$APP/deploy/state/jarvis-state-tripwire"; check A23-na "prints 'tripwire: NOT APPLICABLE (AppArmor absent)'" out_has 'tripwire: NOT APPLICABLE (AppArmor absent)'
  halt_guard A23-HALT; finish
fi
check A23-census-present "census.py present and readable in the kit ($CENSUS)" test -f "$CENSUS" -a -r "$CENSUS"
# census_window TAG SINCE [UNTIL] : kernel+audit journal (json) -> census.py --strict; sets CENS_OK=1 only if journalctl
# exited 0, census.py exited 0 (no unparseable line) and printed a SUMMARY line; FAIL verdict otherwise.
CENS_OK=0
census_window() {
  local tag=$1 s=$2 u=${3:-} jrc crc
  local j="$OUT/A23-$tag-kjournal.json" t="$OUT/A23-$tag-census.tsv"
  set +e
  if [ -n "$u" ]; then journalctl -o json --no-pager -q --since "@$s" --until "@$u" _TRANSPORT=kernel + _TRANSPORT=audit >"$j" 2>"$j.err"
  else journalctl -o json --no-pager -q -b _TRANSPORT=kernel + _TRANSPORT=audit >"$j" 2>"$j.err"; fi
  jrc=$?
  if [ -r "$CENSUS" ] && [ -r "$j" ]; then /usr/bin/python3 -I -B "$CENSUS" --strict <"$j" >"$t" 2>"$t.err"; crc=$?; else crc=99; : >"$t"; fi
  set -e
  if [ "$jrc" = 0 ] && [ "$crc" = 0 ] && grep -q '^SUMMARY' "$t"; then CENS_OK=1
    verdict "A23-census-$tag" PASS "evidence valid: journalctl rc 0, census rc 0: $(grep '^SUMMARY' "$t" | tr '\t' ' ')"
  else CENS_OK=0
    verdict "A23-census-$tag" FAIL "evidence missing/unreadable/unparseable: journalctl rc=$jrc census rc=$crc $(head -c 200 "$t.err" | tr '\n' ' ') $(grep '^SUMMARY' "$t" | tr '\t' ' ')"; fi
}
# ---- probe ----
tp=$(date +%s); sleep 1
rec systemd-run --wait --pipe --collect --quiet -p AppArmorProfile=jarvis-state --uid=jarvis-state \
  /usr/bin/python3 -I -B -S -c $'import errno, os\ntry:\n    os.execv(\'/bin/true\', [\'true\'])\nexcept PermissionError as e:\n    if e.errno != errno.EACCES:\n        raise\n    print(\'A23-EXPECTED-EACCES\')'
cp "$REC_O" "$OUT/A23-probe.out"; cp "$REC_E" "$OUT/A23-probe.err"
check A23-exec "probe printed A23-EXPECTED-EACCES (EACCES caught only at the execv call) and exited 0 (rc=$REC_RC)" \
  bash -c "[ '$REC_RC' = 0 ] && grep -qx 'A23-EXPECTED-EACCES' '$REC_O'"
sleep 2; tq=$(date +%s)
census_window probe "$tp" "$tq"
nexec=$( { grep -P '^ROW\t' "$OUT/A23-probe-census.tsv" || true; } | awk -F'\t' '$3=="DENIED" && $4=="exec" && ($6=="/usr/bin/true" || $6=="/bin/true") {n+=$2} END{print n+0}')
check A23-exec-denial "matching AppArmor exec denial for /usr/bin/true in the probe window (records: $nexec)" \
  bash -c "[ '$CENS_OK' = 1 ] && [ '$nexec' -ge 1 ]"
# ---- tripwire service once ----
rec install -o root -g root -m 0644 "$APP/deploy/state/jarvis-state-tripwire.service" /usr/local/lib/systemd/system/jarvis-state-tripwire.service
rec systemctl daemon-reload
t0=$(date +%s); sleep 1
rec systemctl start jarvis-state-tripwire.service
sleep 2
set +e; journalctl --no-pager -o short-iso-precise --since "@$t0" >"$OUT/A23-journal.txt" 2>"$OUT/A23-journal.err"; jrc=$?; set -e
check A23-journal-capture "journal capture rc=$jrc" test "$jrc" = 0
check A23-alert "journal line JARVIS-TRIPWIRE-ALERT" grep -q 'JARVIS-TRIPWIRE-ALERT' "$OUT/A23-journal.txt"
check A23-alert-exec "exact alert line: $ALERT_EXEC" grep -Fq -- "$ALERT_EXEC" "$OUT/A23-journal.txt"
{ grep -o 'JARVIS-TRIPWIRE-ALERT .*' "$OUT/A23-journal.txt" || true; } | sort | uniq -c >"$OUT/A23-alert-reasons.txt"
verdict A23-alert-reasons RECORDED "every alert reason (count reason): $(tr '\n' ';' <"$OUT/A23-alert-reasons.txt" | cut -c1-800)"
# ---- allowlisted getattr evidence source ----
census_window boot ''
ng=$( { grep -P '^ROW\t' "$OUT/A23-boot-census.tsv" || true; } | awk -F'\t' '$3=="DENIED" && $4=="getattr"' | wc -l)
if [ "$CENS_OK" = 1 ] && [ "$ng" -gt 0 ]; then
  verdict A23-allowlist RECORDED "allowlisted getattr evidence source: LIVE - $ng unique jarvis-state getattr DENIED record(s) this boot (A23-boot-census.tsv; none synthesized by this kit); classifier behaviour also proven hermetically by tests/test_tripwire.py (E-T5)"
elif [ "$CENS_OK" = 1 ]; then
  verdict A23-allowlist RECORDED "no live allowlisted getattr sample this boot: the hermetic evidence is E-T5 (tests/test_tripwire.py: allowlisted getattr does not alert)"
else
  verdict A23-allowlist FAIL "boot census evidence invalid: allowlist evidence source cannot be recorded"
fi
halt_guard A23-service-HALT
rec systemctl is-enabled jarvis-state-tripwire.timer
# ---- dry run: HALT and cursor nonmutation ----
CUR=/var/lib/jarvis-tripwire/cursor
cur_id() { if [ -e "$CUR" ]; then stat -c '%U:%G %a %i %s %Y' "$CUR"; sha256sum "$CUR" | cut -d' ' -f1; else echo ABSENT; fi; }
cb=$(cur_id); hb=$(halt_id)
before=$(ls -la --time-style=+%s.%N /var/lib/jarvis-tripwire /etc/jarvis 2>&1)
verdict A23-cursor-before RECORDED "$(echo "$cb" | tr '\n' ' ')"
# deploy/state/* is git mode 100644 (direct exec -> 126): run via the shebang interpreter like the unit does.
rec /usr/bin/python3 -I -B "$APP/deploy/state/jarvis-state-tripwire" --dry-run --assume-halt-absent --since-boot
check A23-dryrun "dry run (--dry-run --assume-halt-absent --since-boot) prints 'would create /etc/jarvis/HALT'" both_has 'would create /etc/jarvis/HALT'
after=$(ls -la --time-style=+%s.%N /var/lib/jarvis-tripwire /etc/jarvis 2>&1)
ca=$(cur_id); ha=$(halt_id)
check A23-dryrun-cursor "cursor unchanged by the dry run ($(echo "$ca" | tr '\n' ' '))" test "$cb" = "$ca"
check A23-dryrun-halt "HALT identity+sha256 unchanged by the dry run" test "$hb" = "$ha"
check A23-dryrun-nowrite "dry run wrote nothing (/var/lib/jarvis-tripwire and /etc/jarvis listings unchanged)" test "$before" = "$after"
rec /usr/bin/python3 -I -B "$APP/deploy/state/jarvis-state-tripwire" --assume-halt-absent
check A23-flag-alone "--assume-halt-absent alone -> exit 2 (N-2)" test "$REC_RC" = 2
halt_guard A23-HALT
finish
