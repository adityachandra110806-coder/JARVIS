#!/bin/bash
# A1 (and V9-0): runbook Stage 2 with CONTRACT-B6-R1 section 8.1 (a)-(g) applied, verbatim blocks.
# The script already runs as root; the runbook's own `sudo` prefixes are kept verbatim (root -> sudo is a no-op).
# ASSUMPTION A-03: the blocks below are the 45430f1 runbook Stage 2 with the 8.1 replacements applied by
# hand; g01 also extracts Stage 2 from the shipped integrated runbook into $OUT for a diff by the reviewer.
# Records H0 = stat + sha256 of /etc/jarvis/HALT at the end. Never removes, moves or renames HALT.
source /opt/b6r1proof/lib.sh
if [ -f "$OUT/H0" ]; then verdict A1 FAIL "H0 already recorded: Stage 2 must run once on a fresh clone"; finish; fi
if [ -f /home/jarvisadmin/b6r1/HARDWARE_RUNBOOK.md ]; then
  sh_rec "awk '/^## STAGE 2 /{p=1} /^## STAGE 3 /{p=0} p' /home/jarvisadmin/b6r1/HARDWARE_RUNBOOK.md > $OUT/stage2-from-integrated-runbook.md; sha256sum $OUT/stage2-from-integrated-runbook.md"
fi

cat >"$OUT/stage2-block1.sh" <<'B1'
( set -euo pipefail
# A service account with no shell and no sudo. JARVIS runs as this.
if ! getent passwd jarvis >/dev/null; then
  # Refuse an orphan/pre-existing group rather than silently reusing its access.
  if getent group jarvis >/dev/null; then
    echo 'STOP: jarvis group exists without the expected account' >&2
    exit 1
  fi
  sudo useradd --system --user-group --create-home \
    --home-dir /home/jarvis --shell /usr/sbin/nologin jarvis
fi
IFS=: read -r account _ uid gid _ account_home account_shell < <(getent passwd jarvis)
sys_uid_max=$(awk '$1 == "SYS_UID_MAX" {print $2}' /etc/login.defs)
sys_uid_max=${sys_uid_max:-999}
# KIT DEVIATION D-K1 (README; finding F-ALIGN-4): contract 8.1(a) puts a `! { ...; }` command group inside
# `[[ ... ]]`, which bash rejects at parse time (see stage2-block1-verbatim.sh and its `bash -n` record).
# Same predicate, valid bash: the group check is evaluated first, then used inside [[ ]].
# The `|| true` keeps the original behaviour when jarvis-stateread does not exist yet (block 1b creates it).
jarvis_groups_ok=0
stateread_gid=$(getent group jarvis-stateread | cut -d: -f3 || true)
if [ "$(id -G jarvis)" = "$gid" ] || [ "$(id -G jarvis)" = "$gid $stateread_gid" ]; then jarvis_groups_ok=1; fi
if [[ "$account" != jarvis || "$uid" -eq 0 || "$uid" -gt "$sys_uid_max" ||
      "$account_home" != /home/jarvis || "$account_shell" != /usr/sbin/nologin ||
      "$(id -gn jarvis)" != jarvis ||
      "$jarvis_groups_ok" != 1 ||
      "$(sudo passwd -S jarvis | awk '{print $2}')" != L ]]; then
  echo 'STOP: incompatible jarvis account; review it, do not silently alter it' >&2
  exit 1
fi
)
B1

# The contract 8.1(a) fragment exactly as written, kept only to record that bash cannot parse it (never executed).
cat >"$OUT/stage2-block1-verbatim.sh" <<'B1V'
if [[ "$account" != jarvis || "$uid" -eq 0 || "$uid" -gt "$sys_uid_max" ||
      "$account_home" != /home/jarvis || "$account_shell" != /usr/sbin/nologin ||
      "$(id -gn jarvis)" != jarvis ||
      ! { [ "$(id -G jarvis)" = "$gid" ] ||
          [ "$(id -G jarvis)" = "$gid $(getent group jarvis-stateread | cut -d: -f3)" ]; } ||
      "$(sudo passwd -S jarvis | awk '{print $2}')" != L ]]; then
  echo 'STOP: incompatible jarvis account; review it, do not silently alter it' >&2
  exit 1
fi
B1V
rec bash -n "$OUT/stage2-block1-verbatim.sh"
verdict A1-contract-8.1a-parse RECORDED "bash -n on the verbatim contract 8.1(a) fragment: rc=$REC_RC $(head -c 200 "$REC_E" | tr '\n' ' ') (rc!=0 confirms F-ALIGN-4; the kit ran the equivalent D-K1 form)"

cat >"$OUT/stage2-block1b.sh" <<'B1B'
( set -euo pipefail
# F-093 R1: the state writer's own account. It owns every protected runtime store; jarvis never does.
if ! getent passwd jarvis-state >/dev/null; then
  if getent group jarvis-state >/dev/null; then
    echo 'STOP: jarvis-state group exists without the expected account' >&2; exit 1
  fi
  sudo useradd --system --user-group --no-create-home \
    --home-dir /nonexistent --shell /usr/sbin/nologin jarvis-state
fi
IFS=: read -r s_account _ s_uid s_gid _ s_home s_shell < <(getent passwd jarvis-state)
sys_uid_max=$(awk '$1 == "SYS_UID_MAX" {print $2}' /etc/login.defs)
sys_uid_max=${sys_uid_max:-999}
if [[ "$s_account" != jarvis-state || "$s_uid" -eq 0 || "$s_uid" -gt "$sys_uid_max" ||
      "$s_home" != /nonexistent || "$s_shell" != /usr/sbin/nologin ||
      "$(id -gn jarvis-state)" != jarvis-state || "$(id -G jarvis-state)" != "$s_gid" ||
      -n "$(getent group jarvis-state | cut -d: -f4)" ||
      "$(awk -F: -v g="$s_gid" '$4 == g' /etc/passwd | wc -l)" -ne 1 ||
      "$(sudo passwd -S jarvis-state | awk '{print $2}')" != L ]]; then
  echo 'STOP: incompatible jarvis-state account; review it, do not silently alter it' >&2
  exit 1
fi
# Traverse-only group for /srv/jarvis/state: exactly one member, jarvis.
getent group jarvis-stateread >/dev/null || sudo groupadd --system jarvis-stateread
id -nG jarvis | tr ' ' '\n' | grep -qx jarvis-stateread || sudo usermod -a -G jarvis-stateread jarvis
test "$(getent group jarvis-stateread | cut -d: -f4)" = jarvis ||
  { echo 'STOP: jarvis-stateread members must be exactly jarvis' >&2; exit 1; }
for a in jarvis jarvis-state; do
  sudo test ! -e "/var/lib/systemd/linger/$a" || { echo "STOP: linger enabled for $a" >&2; exit 1; }
done
)
B1B

cat >"$OUT/stage2-block2.sh" <<'B2'
( set -euo pipefail
# Governance directory: root owns it, jarvis may read, jarvis may NOT write.
sudo mkdir -p /etc/jarvis
sudo chown root:root /etc/jarvis
sudo chmod 755 /etc/jarvis

# Secure the ancestors first; never recursively give /srv/jarvis to jarvis.
sudo install -d -o root -g root -m 0755 /srv /srv/jarvis
stat -c '%U:%G %a %n' / /srv /srv/jarvis
# Expect root:root 755 for all three. STOP on any mismatch (including /).
for d in / /srv /srv/jarvis; do
  if sudo -u jarvis test -w "$d"; then
    echo "STOP: jarvis can write $d" >&2
    exit 1
  fi
done

# Only runtime storage is jarvis-owned. Workspace is created in Stage 3.
sudo install -d -o jarvis -g jarvis -m 0750 /srv/jarvis/data /srv/jarvis/backups

# B6 safety store (layout v2, F-093 R1): root-owned, sticky; the state writer's group (jarvis-state)
# may create files (SQLite sidecars, witness); others (jarvis) may only traverse. Fresh host only.
if sudo test -e /srv/jarvis/safety && [ -n "$(sudo ls -A /srv/jarvis/safety)" ]; then
  echo 'STOP: /srv/jarvis/safety is not empty; prior safety state needs a separately authorized migration' >&2; exit 1
fi
sudo install -d -o root -g jarvis-state -m 1771 /srv/jarvis/safety
# Protected runtime state (audit, autonomy, ledger, recovery stores): owned by jarvis-state;
# jarvis may only traverse (to let ScopeGuard stat each file), never read or write.
sudo install -d -o jarvis-state -g jarvis-stateread -m 0710 /srv/jarvis/state
# Root-only destination for backups of protected state (Stage 12).
sudo install -d -o root -g root -m 0700 /srv/jarvis/backups-protected

# Start HALTED. HALT is an application gate, not writer quiescence (Stage 12).
# Stage 15 remains blocked by F-093/F-094.
sudo touch /etc/jarvis/HALT
sudo chown root:root /etc/jarvis/HALT
# B6 accepts HALT only as root:root 0644 with one link. A different mode
# (for example 0640 under umask 027) is not read as "halted by HALT" but as
# an unverifiable HALT, which also halts and fails the Stage 6 PASS check.
sudo chmod 0644 /etc/jarvis/HALT

# Verify the exact B6 layout. STOP on any difference.
test "$(stat -c '%U:%G %a %F' /etc/jarvis)" = "root:root 755 directory" || { echo 'STOP: /etc/jarvis' >&2; exit 1; }
# HALT need not be empty (a re-run on a redeploy may find a HALT with content).
case "$(stat -c '%U:%G %a %h %F' /etc/jarvis/HALT)" in
  "root:root 644 1 regular empty file"|"root:root 644 1 regular file") ;;
  *) echo 'STOP: HALT' >&2; exit 1 ;;
esac
test "$(stat -c '%U:%G %a %F' /srv/jarvis/safety)" = "root:jarvis-state 1771 directory" || { echo 'STOP: safety store' >&2; exit 1; }
test "$(sudo stat -c '%U:%G %a %F' /srv/jarvis/state)" = "jarvis-state:jarvis-stateread 710 directory" || { echo 'STOP: state dir' >&2; exit 1; }
for d in /etc /etc/jarvis /srv /srv/jarvis /srv/jarvis/safety; do
  # Same mount as /: the B6 directory walk refuses any other mount here.
  test "$(findmnt -n -o TARGET --target "$d")" = / || { echo "STOP: $d is not on the / mount" >&2; exit 1; }
done
# No POSIX ACL on any walked directory or on HALT (mirrors core/safety_binding.py
# refuse_posix_acl: only ENODATA counts as "no ACL"; EOPNOTSUPP refuses).
sudo python3 -I - / /etc /etc/jarvis /etc/jarvis/HALT /srv /srv/jarvis /srv/jarvis/safety /srv/jarvis/state <<'PY'
import errno, os, sys
for path in sys.argv[1:]:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        for name in ("system.posix_acl_access", "system.posix_acl_default"):
            try:
                os.getxattr(fd, name)
            except OSError as exc:
                if exc.errno == errno.ENODATA:
                    continue
                sys.exit(f"STOP: cannot verify POSIX ACL absence on {path}: {exc}")
            sys.exit(f"STOP: POSIX ACL present on {path}")
    finally:
        os.close(fd)
PY
# The state writer admits a sweep heartbeat only if same-UID processes cannot ptrace the sweep (YAMA >= 1).
ps_scope=$(cat /proc/sys/kernel/yama/ptrace_scope 2>/dev/null || echo missing)
case "$ps_scope" in 1|2|3) ;; *) echo "STOP: kernel.yama.ptrace_scope=$ps_scope; need 1 or higher" >&2; exit 1 ;; esac
)
B2

cat >"$OUT/stage2-block3.sh" <<'B3'
( set -euo pipefail
for p in /etc/jarvis /etc/jarvis/HALT; do
  for a in jarvis jarvis-state; do
    if sudo -u "$a" test -w "$p"; then echo "STOP: $a can write $p" >&2; exit 1; fi
  done
done
echo 'PASS: neither jarvis nor jarvis-state can write /etc/jarvis or HALT'
)
B3

for b in stage2-block1 stage2-block1b stage2-block2; do
  rec bash "$OUT/$b.sh"
  check "A1-$b" "rc=$REC_RC" test "$REC_RC" = 0
  [ "$REC_RC" = 0 ] || finish
done
rec sudo -l -U jarvis;       verdict A1-sudo-jarvis RECORDED "sudo -l -U jarvis rc=$REC_RC (manual review gate; no grants expected)"
rec sudo -l -U jarvis-state; verdict A1-sudo-jarvis-state RECORDED "sudo -l -U jarvis-state rc=$REC_RC (manual review gate)"
rec bash "$OUT/stage2-block3.sh"
check A1-nonmutating-write-check "prints PASS, rc=$REC_RC" out_has 'PASS: neither jarvis nor jarvis-state can write /etc/jarvis or HALT'

rec stat -c '%U:%G %a %h %F %n' /srv/jarvis/safety /srv/jarvis/state /etc/jarvis/HALT
check A1-safety "store root:jarvis-state 1771" test "$(stat -c '%U:%G %a' /srv/jarvis/safety)" = "root:jarvis-state 1771"
check A1-state "state jarvis-state:jarvis-stateread 710" test "$(stat -c '%U:%G %a' /srv/jarvis/state)" = "jarvis-state:jarvis-stateread 710"
check A1-HALT "HALT root:root 644 1" test "$(stat -c '%U:%G %a %h' /etc/jarvis/HALT)" = "root:root 644 1"
check A1-stateread "jarvis-stateread members == jarvis" test "$(getent group jarvis-stateread | cut -d: -f4)" = jarvis
check A1-accounts "jarvis and jarvis-state exist" getent passwd jarvis jarvis-state
halt_id >"$OUT/H0"; chmod 0600 "$OUT/H0"
verdict A1-H0 RECORDED "H0 = $(tr '\n' ' ' <"$OUT/H0")"
finish
