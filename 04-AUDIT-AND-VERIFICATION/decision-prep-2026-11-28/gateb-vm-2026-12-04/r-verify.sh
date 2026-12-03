# Gate B VM re-run: verification of whatever Stage 3 installed. Usage: bash r-verify.sh <label>
# Runs: receipt, Stage 6 preflight (expected FAIL), Stage 7 trace, full hermetic suite with -rs (Stage 8 + F-017),
# F-092 x5, test 4, Stage 9/9b state check, test 1 block (HARDWARE_RUNBOOK.md:1231-1276, verbatim).
set -u
L="$1"; OUT="$HOME/gateb/$L"; mkdir -p "$OUT"
cd /srv/jarvis/app
echo "== receipt =="; cat /srv/jarvis/app.source-commit
echo "== STAGE 6 preflight (expected FAIL) =="
sudo -u jarvis bash -c 'set -euo pipefail; set -a; source /etc/jarvis/jarvis.env; set +a; exec "$@"' bash \
  /srv/jarvis/venv/bin/python -m core.bootstrap preflight > "$OUT/preflight.txt" 2>&1; echo "preflight-exit=$?"
grep -E '\[FAIL\]|BLOCKERS' "$OUT/preflight.txt"
echo "== STAGE 7 trace =="
/srv/jarvis/venv/bin/python -m tools.interpreter_trace . > "$OUT/trace.txt" 2>&1; echo "trace-exit=$?"
grep -E 'CRITICAL: [0-9]+' "$OUT/trace.txt"
RUN() { sudo -u jarvis env PYTHONDONTWRITEBYTECODE=1 /srv/jarvis/venv/bin/python -m pytest -o cache_dir=/srv/jarvis/data/pytest-cache "$@"; }
echo "== STAGE 8 + F-017: full hermetic suite, -rs =="
RUN -q -rs > "$OUT/suite.txt" 2>&1; echo "suite-exit=$?"
grep -E '^FAILED|^ERROR|passed|failed' "$OUT/suite.txt" | tail -12
echo "-- F-017-relevant skips (non-Windows reasons):"
grep '^SKIPPED' "$OUT/suite.txt" | grep -viE 'windows|ntfs|unc |extended-length|junction|device name|normcase|drive semantics|separator' || echo "(none besides Windows-only)"
echo "== F-092 x5 =="
for i in 1 2 3 4 5; do printf 'run %s: ' "$i"; RUN -q tests/test_f092_unauth_drain.py 2>&1 | tail -1; done
echo "== test 4 =="
sudo -u jarvis rm /etc/jarvis/HALT 2>&1; rc=$?
{ [ "$rc" -ne 0 ] && sudo test -f /etc/jarvis/HALT; } && echo "PASS: test 4" || echo "FAIL: test 4"
echo "== Stage 9/9b state =="
for u in jarvis.service jarvis-reconciliation-sweep.service jarvis-reconciliation-sweep.timer; do
  echo "$u: $(systemctl is-active -- $u) / $(systemctl is-enabled -- $u)"
done
ls /etc/jarvis/BACKUP_IN_PROGRESS /etc/systemd/system/*.d/90-backup-inhibit.conf 2>/dev/null && echo "WARNING: inhibit present" || echo "inhibit released (13A-2 precondition)"
echo "== test 1 block (verbatim) =="
( set -uo pipefail   # no -e: every step below checks its own result
fail() { echo "FAIL: $*" >&2; exit 1; }
sudo test -f /etc/jarvis/HALT || fail "HALT is not asserted"
cursor=$(sudo journalctl -n 0 --show-cursor --no-pager | sed -n 's/^-- cursor: //p') ||
  fail "journal cursor query failed"
[ -n "$cursor" ] || fail "no journal cursor"
start_rc=0
sudo systemctl start jarvis.service || start_rc=$?
unit_rc=0
sudo systemctl show -p ExecStartPre,NRestarts jarvis.service > /tmp/jarvis-test1-unit.txt || unit_rc=$?
journal_rc=0
sudo journalctl -u jarvis.service --after-cursor="$cursor" --no-pager -o json \
  > /tmp/jarvis-test1-journal.json || journal_rc=$?
stop_rc=0
sudo systemctl stop jarvis.service || stop_rc=$?
[ "$unit_rc" -eq 0 ] || fail "unit evidence capture failed"
[ "$journal_rc" -eq 0 ] || fail "journal evidence capture failed"
[ "$stop_rc" -eq 0 ] || fail "systemctl stop failed"
[ "$start_rc" -ne 0 ] || fail "systemctl start unexpectedly succeeded"
python3 - /tmp/jarvis-test1-journal.json <<'PY' || fail "no status-3 ExecStartPre exit tied to the HALT marker"
import json, sys
marker, exits = set(), set()
for line in open(sys.argv[1], encoding="utf-8"):
    e = json.loads(line)
    msg = e.get("MESSAGE")
    if isinstance(msg, str) and "JARVIS-HALT-REFUSAL" in msg and e.get("_SYSTEMD_INVOCATION_ID"):
        marker.add(e["_SYSTEMD_INVOCATION_ID"])
    if (e.get("EXIT_CODE") == "exited" and e.get("EXIT_STATUS") == "3"
            and e.get("COMMAND") == "ExecStartPre" and e.get("INVOCATION_ID")):
        exits.add(e["INVOCATION_ID"])
sys.exit(0 if marker & exits else 1)
PY
jobs=$(sudo systemctl list-jobs --no-legend --no-pager --full jarvis.service) ||
  fail "systemctl list-jobs failed"
[ -z "$jobs" ] || fail "a job for jarvis.service is still queued: $jobs"
active=$(sudo systemctl show -p ActiveState --value jarvis.service) || fail "state query failed"
sub=$(sudo systemctl show -p SubState --value jarvis.service) || fail "state query failed"
[ "$active" = inactive ] || fail "ActiveState=$active"
[ "$sub" = dead ] || fail "SubState=$sub"
sudo test -f /etc/jarvis/HALT || fail "HALT disappeared"
echo "PASS: test 1"
)
echo "test1-exit=$?"
cp /tmp/jarvis-test1-unit.txt /tmp/jarvis-test1-journal.json "$OUT/"
echo "RVERIFY-DONE $L"
