# Gate B VM (interim evidence): FIXTURE DRILL. RUNBOOK STAGE 12 (HARDWARE_RUNBOOK.md:957-1158) + STAGE 13 test 10 (:1313-1352)
# The audit source on this disposable VM was empty, so per the runbook (:1103-1106) a labelled disposable fixture
# (3 correlation IDs, FIXTURE-DRILL-VM-*) is written first. This is a FIXTURE DRILL, not live-record evidence.
set -u
cd /srv/jarvis/app
echo "== FIXTURE: write labelled audit records as jarvis =="
sudo -u jarvis env PYTHONDONTWRITEBYTECODE=1 /srv/jarvis/venv/bin/python - <<'PY'
from core.audit_log import AuditLog
a = AuditLog("/srv/jarvis/data/jarvis_audit.db")
try:
    for n in range(1, 4):
        c = f"FIXTURE-DRILL-VM-{n:03d}"
        a.record_intent(c, "gateb-fixture", "noop", {"fixture": True, "note": "Gate B VM fixture drill; no real action"})
        a.record_authorization(c, "deny", "fixture drill", risk_tier=1)
        a.record_outcome(c, result=None, error="fixture: not executed")
    print("fixture chain:", a.verify_chain())
finally:
    a.close()
PY
echo "fixture-exit=$?"

echo "== STAGE 12 block 1: crontab cleanup =="
( set -euo pipefail
sudo -H python3 -I - <<'PY'
import os
import subprocess

env = dict(os.environ, LC_ALL="C")
for user in ("root", "jarvis"):
    command = ["crontab", "-u", user]
    result = subprocess.run(command + ["-l"], capture_output=True, text=True, env=env)
    if result.returncode:
        if result.returncode == 1 and result.stderr.strip() == f"no crontab for {user}":
            continue
        raise SystemExit(f"STOP: cannot read {user} crontab: {result.stderr}")
    kept = [line for line in result.stdout.splitlines(keepends=True)
            if line.lstrip().startswith("#") or "/usr/local/bin/jarvis-backup" not in line]
    revised = "".join(kept)
    if revised != result.stdout:
        subprocess.run(command + ["-"], input=revised, text=True, check=True, env=env)
PY
)
echo "s12-cron-exit=$?"
echo "== launcher inventory (VM: expect nothing jarvis-related) =="
ls /etc/cron.d; sudo systemctl list-timers --all --no-pager | grep -i jarvis || echo "no jarvis timers active"

echo "== STAGE 12 block 2: maintenance inhibit =="
( set -euo pipefail
sudo touch /etc/jarvis/HALT /etc/jarvis/BACKUP_IN_PROGRESS
sudo chown root:root /etc/jarvis/HALT /etc/jarvis/BACKUP_IN_PROGRESS
sudo chmod 0644 /etc/jarvis/HALT /etc/jarvis/BACKUP_IN_PROGRESS
for unit in jarvis.service jarvis-reconciliation-sweep.service jarvis-reconciliation-sweep.timer; do
  directory=/etc/systemd/system/$unit.d
  inhibit=$directory/90-backup-inhibit.conf
  sudo install -d -o root -g root -m 0755 "$directory"
  if sudo test -e "$inhibit"; then
    printf '[Unit]\nConditionPathExists=!/etc/jarvis/BACKUP_IN_PROGRESS\n' |
      sudo cmp -s - "$inhibit" || { echo "STOP: incompatible $inhibit" >&2; exit 1; }
  else
    printf '[Unit]\nConditionPathExists=!/etc/jarvis/BACKUP_IN_PROGRESS\n' |
      sudo tee "$inhibit" >/dev/null
  fi
  sudo chown root:root "$inhibit"
  sudo chmod 0644 "$inhibit"
done
sudo systemctl daemon-reload
sudo systemctl stop jarvis-reconciliation-sweep.timer jarvis.service jarvis-reconciliation-sweep.service
for unit in jarvis.service jarvis-reconciliation-sweep.service jarvis-reconciliation-sweep.timer; do
  state=$(sudo systemctl show "$unit" --property=ActiveState --value)
  case "$state" in inactive|failed) ;; *) echo "STOP: $unit is $state" >&2; exit 1 ;; esac
done
if sudo pgrep -a -u jarvis; then
  echo 'STOP: jarvis processes remain; do not snapshot' >&2
  exit 1
else
  status=$?
  [ "$status" -eq 1 ] || exit "$status"
fi
)
rc=$?; echo "s12-inhibit-exit=$rc"; [ "$rc" -eq 0 ] || { echo "T5-STOPPED"; exit 1; }

echo "== STAGE 12 block 3: install jarvis-backup (runbook content verbatim) =="
sudo tee /usr/local/bin/jarvis-backup >/dev/null <<'EOS'
#!/bin/bash
set -euo pipefail
umask 027
[ "$(id -un)" = jarvis ] || { echo 'STOP: run as jarvis' >&2; exit 1; }
[ -f /etc/jarvis/BACKUP_IN_PROGRESS ] || { echo 'STOP: maintenance inhibit absent' >&2; exit 1; }
cd /srv/jarvis/app
PYTHONDONTWRITEBYTECODE=1 /srv/jarvis/venv/bin/python - <<'PY'
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
from core.audit_log import AuditLog

data = Path("/srv/jarvis/data")
backup_root = Path("/srv/jarvis/backups")
audit_path = data / "jarvis_audit.db"
checkpoint = data / "jarvis_audit.db.checkpoint"
if not audit_path.is_file() or not checkpoint.is_file():
    raise SystemExit("STOP: audit DB/checkpoint pair missing")
audit = AuditLog(str(audit_path))
try:
    report = audit.verify_chain()
    if report.get("intact") is not True or report.get("rows", 0) <= 0:
        raise SystemExit(f"STOP: nonempty intact source audit required: {report}")
    records = [list(row) for row in audit.conn.execute("SELECT * FROM audit_log ORDER BY seq")]
finally:
    audit.close()
dest = Path(tempfile.mkdtemp(prefix="recovery-set-", dir=backup_root))
for database in sorted(data.glob("*.db")):
    if not database.is_file() or database.is_symlink():
        raise SystemExit(f"STOP: unexpected database path: {database}")
    source = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
    target = sqlite3.connect(dest / database.name)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
# No other writers may run between SQLite snapshots and this checkpoint copy.
shutil.copy2(checkpoint, dest / checkpoint.name)
shutil.copy2("/etc/jarvis/jarvis.env", dest / "jarvis.env")
manifest = {"audit_report": report, "audit_records": records,
            "databases": sorted(path.name for path in dest.glob("*.db"))}
(dest / "expected.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
(dest / "COMPLETE").write_text("Quiesced recovery set; scratch verification still required.\n", encoding="utf-8")
print(dest)
PY
EOS
SETFILE=$(mktemp)
( set -euo pipefail
sudo chown root:root /usr/local/bin/jarvis-backup
sudo chmod 755 /usr/local/bin/jarvis-backup
stat -c '%U:%G %a %n' / /usr /usr/local /usr/local/bin /usr/local/bin/jarvis-backup
for p in / /usr /usr/local /usr/local/bin /usr/local/bin/jarvis-backup; do
  if sudo -u jarvis test -w "$p"; then
    echo "STOP: jarvis can write $p" >&2
    exit 1
  fi
done
sudo -u jarvis /usr/local/bin/jarvis-backup | tee "$SETFILE"
)
rc=$?; echo "s12-backup-exit=$rc"; [ "$rc" -eq 0 ] || { echo "T5-STOPPED"; exit 1; }
RECOVERY_SET=$(tail -1 "$SETFILE"); echo "recovery-set=$RECOVERY_SET"

echo "== STAGE 12 block 4: restore drill =="
( set -euo pipefail
cd /srv/jarvis/app
sudo -u jarvis env PYTHONDONTWRITEBYTECODE=1 /srv/jarvis/venv/bin/python - "$RECOVERY_SET" <<'PY'
import json
from pathlib import Path
import shutil
import sys
import tempfile
from core.audit_log import AuditLog

recovery_set = Path(sys.argv[1]).resolve(strict=True)
if not (recovery_set / "COMPLETE").is_file():
    raise SystemExit("STOP: incomplete recovery set")
expected = json.loads((recovery_set / "expected.json").read_text(encoding="utf-8"))
if expected["audit_report"].get("intact") is not True or expected["audit_report"].get("rows", 0) <= 0:
    raise SystemExit("STOP: expected audit must be nonempty and intact")
if not expected["audit_records"]:
    raise SystemExit("STOP: expected records missing")
scratch = Path(tempfile.mkdtemp(prefix="restore-drill-", dir=recovery_set.parent))
for name in expected["databases"]:
    if Path(name).name != name or not name.endswith(".db"):
        raise SystemExit("STOP: invalid database name in manifest")
    shutil.copy2(recovery_set / name, scratch / name)
if not (scratch / "jarvis_audit.db").is_file():
    raise SystemExit("STOP: audit database missing")
shutil.copy2(recovery_set / "jarvis_audit.db.checkpoint", scratch / "jarvis_audit.db.checkpoint")
audit = AuditLog(str(scratch / "jarvis_audit.db"))
try:
    actual = audit.verify_chain()
    if actual.get("intact") is not True or actual.get("rows", 0) <= 0:
        raise SystemExit(f"STOP: restored audit not intact/nonempty: {actual}")
    if actual != expected["audit_report"]:
        raise SystemExit(f"STOP: restored audit differs from expected head: {actual}")
    records = [list(row) for row in audit.conn.execute("SELECT * FROM audit_log ORDER BY seq")]
    if records != expected["audit_records"]:
        raise SystemExit("STOP: restored records differ from expected records")
    print(f"PASS: {actual['rows']} expected records, intact chain; scratch={scratch}")
finally:
    audit.close()
PY
)
echo "s12-restore-exit=$?"

echo "== STAGE 13 test 10: tamper drill on a disposable copy =="
LIVE_BEFORE=$(sudo sha256sum /srv/jarvis/data/jarvis_audit.db /srv/jarvis/data/jarvis_audit.db.checkpoint)
( set -euo pipefail
cd /srv/jarvis/app
sudo -u jarvis env PYTHONDONTWRITEBYTECODE=1 /srv/jarvis/venv/bin/python - "$RECOVERY_SET" <<'PY'
from pathlib import Path
import shutil, sqlite3, sys, tempfile
from core.audit_log import AuditLog

recovery_set = Path(sys.argv[1]).resolve(strict=True)
if not (recovery_set / "COMPLETE").is_file():
    raise SystemExit("STOP: incomplete recovery set")
scratch = Path(tempfile.mkdtemp(prefix="tamper-drill-", dir=recovery_set.parent))
for name in ("jarvis_audit.db", "jarvis_audit.db.checkpoint"):
    shutil.copy2(recovery_set / name, scratch / name)
db = scratch / "jarvis_audit.db"
before = AuditLog(str(db))
try:
    report = before.verify_chain()
finally:
    before.close()
if report.get("intact") is not True or report.get("rows", 0) <= 0:
    raise SystemExit(f"STOP: copy not intact/nonempty before tampering: {report}")
print(f"copy before tampering: {report}")
conn = sqlite3.connect(db)
with conn:
    deleted = conn.execute(
        "DELETE FROM audit_log WHERE rowid = (SELECT MIN(rowid) FROM audit_log)").rowcount
conn.close()
if deleted != 1:
    raise SystemExit(f"STOP: expected exactly one deleted row, got {deleted}")
after = AuditLog(str(db))
try:
    tampered = after.verify_chain()
finally:
    after.close()
print(f"tampered copy: {tampered}; scratch={scratch}")
if tampered.get("intact") is not False:
    raise SystemExit("FAIL: deletion not detected")
print("PASS: deletion detected on the disposable copy")
PY
)
echo "test10-exit=$?"
LIVE_AFTER=$(sudo sha256sum /srv/jarvis/data/jarvis_audit.db /srv/jarvis/data/jarvis_audit.db.checkpoint)
[ "$LIVE_BEFORE" = "$LIVE_AFTER" ] && echo "live data untouched: YES" || echo "live data untouched: NO"
echo "$LIVE_AFTER"
echo "T5-DONE"
