#!/bin/bash
# probe-74.sh -- READ-ONLY platform probe for CONTRACT-B6-R1 section 7.4 (WSL2 jarvis-kernel).
#
# Guarantee: this script writes NOTHING except its own output to stdout. No files, no temp
# files, no sudo, no systemctl start/stop/enable, no sysctl writes, no package installs, no
# network, no AppArmor profile loads. Every command below is a read (cat/ls/stat/findmnt/
# systemctl is-active/journalctl read) or an in-process python3 -I -B check on socketpairs and
# pidfds that live only inside the python process. Exit code is always 0 unless bash itself fails.
#
# Output format:
#   ITEM|<id>|<PROVEN|ABSENT|UNVERIFIED>|<evidence>
#   === RAW BEGIN <label> :: <command>  ...raw output...  === RAW END <label> rc=<n>
#
# PROVEN here means "the platform prerequisite was observed by a read-only probe on this
# distro". It is NOT the behavioural proof the contract asks for (writer auth under real
# socket activation, AppArmor enforcement, tripwire DENIED transport, ...). See README-WSL2-PROBE.md.
set -u
export LC_ALL=C
export SYSTEMD_PAGER=cat PAGER=cat SYSTEMD_COLORS=0

PROBE_VERSION="probe-74 v1 (CONTRACT-B6-R1 7.4)"
WRITE_SIDE="needs write-side proof (owner: read-only only, Decision 58)"

if command -v timeout >/dev/null 2>&1; then T="timeout 15"; else T=""; fi

RAW_OUT=""
RAW_RC=0
# raw <label> <command...>: run a read-only command, print a raw evidence block, keep output/rc.
raw() {
    local label=$1
    shift
    echo "=== RAW BEGIN $label :: $*"
    RAW_OUT=$("$@" 2>&1)
    RAW_RC=$?
    printf '%s\n' "$RAW_OUT"
    echo "=== RAW END $label rc=$RAW_RC"
}

# item <id> <status> <evidence>: one machine-readable line (evidence flattened, '|' replaced).
NPROVEN=0; NABSENT=0; NUNVER=0
item() {
    local ev
    ev=$(printf '%s' "$3" | tr '\n\r|' '  /')
    echo "ITEM|$1|$2|$ev"
    case "$2" in
        PROVEN) NPROVEN=$((NPROVEN + 1)) ;;
        ABSENT) NABSENT=$((NABSENT + 1)) ;;
        *) NUNVER=$((NUNVER + 1)) ;;
    esac
}

PY=""
if command -v python3 >/dev/null 2>&1; then PY=python3; fi

echo "### $PROBE_VERSION"
raw header-date date -u +%Y-%m-%dT%H:%M:%SZ
raw header-id id
raw header-self sha256sum -- "$0"
raw header-os cat /etc/os-release
raw header-virt systemd-detect-virt
raw header-wslinterop ls -d /proc/sys/fs/binfmt_misc/WSLInterop

# ---------------------------------------------------------------- kernel
raw kernel-uname uname -r
KREL=$RAW_OUT
raw kernel-version cat /proc/version
KMAJ=0; KMIN=0
if [[ $KREL =~ ^([0-9]+)\.([0-9]+) ]]; then KMAJ=${BASH_REMATCH[1]}; KMIN=${BASH_REMATCH[2]}; fi
if [ "$KMAJ" -gt 6 ] || { [ "$KMAJ" -eq 6 ] && [ "$KMIN" -ge 5 ]; }; then KGE65=yes; else KGE65=no; fi
item KERNEL PROVEN "uname -r=$KREL; >=6.5: $KGE65"

# ---------------------------------------------------------------- LSM / AppArmor
raw lsm-list cat /sys/kernel/security/lsm
LSM_RC=$RAW_RC; LSM=$RAW_OUT
raw apparmor-enabled cat /sys/module/apparmor/parameters/enabled
AA_RC=$RAW_RC; AA=$(printf '%s' "$RAW_OUT" | tr -d '\n ')
raw apparmor-securityfs ls -la /sys/kernel/security/apparmor/
AASFS_RC=$RAW_RC
if command -v aa-status >/dev/null 2>&1; then
    raw aa-status-enabled aa-status --enabled
    AAST="aa-status --enabled rc=$RAW_RC"
else
    echo "=== RAW aa-status-enabled :: aa-status not installed (not installed by this probe)"
    AAST="aa-status not installed"
fi
if [ "$LSM_RC" -eq 0 ]; then
    item LSM_LIST PROVEN "lsm=$LSM"
else
    item LSM_LIST UNVERIFIED "/sys/kernel/security/lsm unreadable rc=$LSM_RC"
fi
case ",$LSM," in *,apparmor,*) LSM_AA=yes ;; *) LSM_AA=no ;; esac
if [ "$AA_RC" -eq 0 ] && [ "$AA" = "Y" ] && [ "$LSM_AA" = yes ] && [ "$AASFS_RC" -eq 0 ]; then
    item APPARMOR_PRESENT PROVEN "enabled=Y; apparmor in lsm list; securityfs dir listable; $AAST"
elif [ "$AA_RC" -ne 0 ] || [ "$AA" = "N" ] || { [ "$LSM_RC" -eq 0 ] && [ "$LSM_AA" = no ]; }; then
    item APPARMOR_PRESENT ABSENT "enabled-file rc=$AA_RC value='$AA'; apparmor in lsm=$LSM_AA; $AAST (contract 7.4: record ABSENT; arming needs separately approved config, O-5)"
else
    item APPARMOR_PRESENT UNVERIFIED "inconsistent: enabled='$AA' lsm_has_apparmor=$LSM_AA securityfs_rc=$AASFS_RC; $AAST"
fi
item APPARMOR_ENFORCEMENT UNVERIFIED "presence is not enforcement: no profile is loaded by this probe; needs A15/A23-style proof on this kernel"

# ---------------------------------------------------------------- SO_PEERPIDFD
if [ -n "$PY" ]; then
    raw so-peerpidfd "$PY" -I -B -c 'import socket,os
a,b=socket.socketpair()
try:
    v=a.getsockopt(socket.SOL_SOCKET,77); print("SO_PEERPIDFD supported", v)
    try:
        os.close(v)
    except OSError:
        pass
except OSError as e:
    print("SO_PEERPIDFD unsupported", e.errno); raise SystemExit(1)'
    if [ "$RAW_RC" -eq 0 ]; then
        item SO_PEERPIDFD PROVEN "getsockopt(SOL_SOCKET,77) on socketpair returned a pidfd; kernel $KREL (>=6.5: $KGE65)"
    elif printf '%s' "$RAW_OUT" | grep -q 'SO_PEERPIDFD unsupported'; then
        item SO_PEERPIDFD ABSENT "getsockopt(SOL_SOCKET,77) failed: $RAW_OUT; kernel $KREL (>=6.5: $KGE65); absent -> no heartbeat ever, recovery stays disabled"
    else
        item SO_PEERPIDFD UNVERIFIED "probe error rc=$RAW_RC: $RAW_OUT"
    fi
else
    item SO_PEERPIDFD UNVERIFIED "python3 not found; kernel $KREL (>=6.5: $KGE65)"
fi

# ---------------------------------------------------------------- cgroup v2 + cgroup.events
raw cgroup-fstype stat -f -c %T /sys/fs/cgroup
CGFS=$(printf '%s' "$RAW_OUT" | tr -d '\n ')
if [ "$RAW_RC" -eq 0 ] && [ "$CGFS" = "cgroup2fs" ]; then
    item CGROUP_V2 PROVEN "stat -f /sys/fs/cgroup = cgroup2fs"
elif [ "$RAW_RC" -eq 0 ]; then
    item CGROUP_V2 ABSENT "stat -f /sys/fs/cgroup = $CGFS (not unified cgroup2fs)"
else
    item CGROUP_V2 UNVERIFIED "stat failed rc=$RAW_RC: $RAW_OUT"
fi
raw cgroup-self cat /proc/self/cgroup
CGLINE=$(printf '%s\n' "$RAW_OUT" | grep '^0::' | head -n 1)
CGPATH=${CGLINE#0::}
EVF=""
if [ -n "$CGLINE" ] && [ -n "$CGPATH" ] && [ "$CGPATH" != "/" ]; then
    EVF="/sys/fs/cgroup${CGPATH}/cgroup.events"
fi
EV_OK=no
if [ -n "$EVF" ]; then
    raw cgroup-events-self cat "$EVF"
    if [ "$RAW_RC" -eq 0 ] && printf '%s' "$RAW_OUT" | grep -q '^populated '; then EV_OK=self; fi
else
    echo "=== RAW cgroup-events-self :: own cgroup is '${CGPATH:-<none>}' (root or none): no cgroup.events there"
fi
# A system.slice unit cgroup (read-only listing + read of the first one found).
UNITEV=""
for f in /sys/fs/cgroup/system.slice/*.service/cgroup.events; do
    [ -e "$f" ] && { UNITEV=$f; break; }
done
if [ -n "$UNITEV" ]; then
    raw cgroup-events-unit cat "$UNITEV"
    if [ "$RAW_RC" -eq 0 ] && printf '%s' "$RAW_OUT" | grep -q '^populated ' && [ "$EV_OK" = no ]; then EV_OK=unit; fi
else
    echo "=== RAW cgroup-events-unit :: no /sys/fs/cgroup/system.slice/*.service/cgroup.events found"
fi
case "$EV_OK" in
    self) item CGROUP_EVENTS PROVEN "readable with populated line: $EVF (own cgroup $CGPATH)" ;;
    unit) item CGROUP_EVENTS PROVEN "readable with populated line: $UNITEV (own cgroup ${CGPATH:-none} had none)" ;;
    *) if [ "$CGFS" = "cgroup2fs" ]; then
           item CGROUP_EVENTS UNVERIFIED "no readable cgroup.events found (own cgroup '${CGPATH:-none}', unit file '${UNITEV:-none}'); verify-stopped fails closed without it"
       else
           item CGROUP_EVENTS ABSENT "not cgroup v2 ($CGFS); verify-stopped fails closed"
       fi ;;
esac

# ---------------------------------------------------------------- /dev/kmsg, journald, kernel -> journal
raw kmsg-ls ls -l /dev/kmsg
raw dmesg-restrict cat /proc/sys/kernel/dmesg_restrict
if [ -r /dev/kmsg ]; then KMSG_DAC=yes; else KMSG_DAC=no; fi
echo "=== RAW kmsg-test-r :: test -r /dev/kmsg -> $KMSG_DAC"
KMSG_READ=skip
if [ -n "$PY" ] && [ -e /dev/kmsg ]; then
    # One non-blocking read of one record; opened O_RDONLY, nothing written.
    raw kmsg-read "$PY" -I -B -c 'import os,errno
try:
    fd=os.open("/dev/kmsg",os.O_RDONLY|os.O_NONBLOCK)
except OSError as e:
    print("open failed errno", e.errno, errno.errorcode.get(e.errno)); raise SystemExit(2)
try:
    r=os.read(fd,8192); print("read ok bytes", len(r))
except BlockingIOError:
    print("read ok (no record pending, EAGAIN)")
except OSError as e:
    print("read failed errno", e.errno, errno.errorcode.get(e.errno)); raise SystemExit(3)
finally:
    os.close(fd)'
    KMSG_READ=rc$RAW_RC
fi
if [ "$KMSG_DAC" = yes ] && [ "$KMSG_READ" = rc0 ]; then
    item KMSG_READABLE PROVEN "test -r yes; actual non-blocking read ok"
elif [ ! -e /dev/kmsg ]; then
    item KMSG_READABLE ABSENT "/dev/kmsg does not exist"
else
    item KMSG_READABLE ABSENT "test -r=$KMSG_DAC; actual read=$KMSG_READ (user cannot read kernel log; informational, the transport needed is kernel->journald)"
fi

raw pid1-comm ps -p 1 -o comm=
PID1=$(printf '%s' "$RAW_OUT" | tr -d '\n ')
raw journald-active $T systemctl is-active systemd-journald
JA=$(printf '%s' "$RAW_OUT" | tr -d '\n ')
if [ "$JA" = "active" ]; then
    item JOURNALD_RUNNING PROVEN "systemctl is-active systemd-journald = active"
elif [ "$PID1" != "systemd" ]; then
    item JOURNALD_RUNNING ABSENT "PID 1 is '$PID1', not systemd; is-active said: $RAW_OUT"
else
    item JOURNALD_RUNNING ABSENT "is-active rc=$RAW_RC: $RAW_OUT"
fi
raw journal-kernel $T journalctl -k -n 5 --no-pager
JK_RC=$RAW_RC; JK=$RAW_OUT
if [ "$JK_RC" -eq 0 ] && [ -n "$JK" ] && ! printf '%s' "$JK" | grep -qiE 'no entries|insufficient permissions|no journal files'; then
    item KMSG_TO_JOURNAL PROVEN "journalctl -k returned kernel entries (transport kernel->journald seen); AppArmor DENIED lines specifically still UNVERIFIED"
elif printf '%s' "$JK" | grep -qiE 'insufficient permissions|permission denied|not seeing messages'; then
    item KMSG_TO_JOURNAL UNVERIFIED "journalctl -k permission-limited for this user (rc=$JK_RC): $(printf '%s' "$JK" | head -n 2)"
else
    item KMSG_TO_JOURNAL UNVERIFIED "journalctl -k rc=$JK_RC, no kernel entries seen: $(printf '%s' "$JK" | head -n 2) (tripwire degraded if transport absent)"
fi

# ---------------------------------------------------------------- YAMA
if [ -e /proc/sys/kernel/yama/ptrace_scope ]; then
    raw yama-ptrace-scope cat /proc/sys/kernel/yama/ptrace_scope
    YS=$(printf '%s' "$RAW_OUT" | tr -d '\n ')
    case "$YS" in
        1|2|3) item YAMA_PTRACE_SCOPE PROVEN "ptrace_scope=$YS (>=1)" ;;
        0) item YAMA_PTRACE_SCOPE ABSENT "ptrace_scope=0 (<1): R1 preflight blocker, no GO (probe never changes the sysctl)" ;;
        *) item YAMA_PTRACE_SCOPE UNVERIFIED "unreadable/odd value rc=$RAW_RC: '$RAW_OUT'" ;;
    esac
else
    echo "=== RAW yama-ptrace-scope :: /proc/sys/kernel/yama/ptrace_scope missing"
    item YAMA_PTRACE_SCOPE ABSENT "/proc/sys/kernel/yama/ptrace_scope missing (YAMA not built/enabled): R1 preflight blocker, no GO"
fi

# ---------------------------------------------------------------- systemd
raw systemd-version sh -c 'systemctl --version | head -n 1'
SDV=$RAW_OUT
if [ "$PID1" = "systemd" ]; then
    item SYSTEMD_PID1 PROVEN "ps -p 1 comm=systemd; $SDV"
else
    item SYSTEMD_PID1 ABSENT "PID 1 comm='$PID1' (enable [boot] systemd=true in /etc/wsl.conf is an owner step); $SDV"
fi
if printf '%s' "$SDV" | grep -q '^systemd [0-9]'; then
    item SYSTEMD_VERSION PROVEN "$SDV"
else
    item SYSTEMD_VERSION UNVERIFIED "systemctl --version gave: $SDV"
fi

# ---------------------------------------------------------------- python / sqlite
if [ -n "$PY" ]; then
    raw python-vv "$PY" -VV
    PYV=$RAW_OUT
    raw sqlite-version "$PY" -I -B -c 'import sqlite3;print(sqlite3.sqlite_version)'
    if [ "$RAW_RC" -eq 0 ]; then
        item SQLITE_VERSION PROVEN "sqlite $RAW_OUT; $PYV"
    else
        item SQLITE_VERSION UNVERIFIED "import sqlite3 failed rc=$RAW_RC: $RAW_OUT"
    fi
    item PYTHON_VERSION PROVEN "$PYV"
else
    item PYTHON_VERSION ABSENT "python3 not on PATH"
    item SQLITE_VERSION UNVERIFIED "python3 not on PATH"
fi

# ---------------------------------------------------------------- mounts
for tgt in / /srv /srv/jarvis /srv/jarvis/safety; do
    id_t=_$(printf '%s' "${tgt#/}" | tr '/a-z' '_A-Z')
    [ "$id_t" = "_" ] && id_t=_ROOT
    if [ -e "$tgt" ]; then
        raw "findmnt$id_t" findmnt -n -o TARGET,FSTYPE,OPTIONS --target "$tgt"
        if [ "$RAW_RC" -eq 0 ]; then
            item "MOUNT$id_t" PROVEN "$tgt -> $RAW_OUT"
        else
            item "MOUNT$id_t" UNVERIFIED "findmnt rc=$RAW_RC: $RAW_OUT"
        fi
    else
        echo "=== RAW findmnt$id_t :: $tgt does not exist (not created by this probe)"
        item "MOUNT$id_t" ABSENT "$tgt does not exist"
    fi
done

# ---------------------------------------------------------------- pidfd poll liveness
if [ -n "$PY" ]; then
    raw pidfd-poll "$PY" -I -B -c 'import os,select
if not hasattr(os,"pidfd_open"):
    print("os.pidfd_open missing"); raise SystemExit(4)
ev=select.POLLIN|select.POLLHUP|select.POLLERR|select.POLLNVAL
fd=os.pidfd_open(os.getpid())
p=select.poll(); p.register(fd,select.POLLIN)
alive=p.poll(0); print("self pidfd poll(0) events:", alive)
pidline=[l for l in open("/proc/self/fdinfo/%d"%fd).read().splitlines() if l.startswith("Pid:")]
print("fdinfo", pidline, "getpid", os.getpid())
os.close(fd)
c=os.fork()
if c==0:
    os._exit(0)
cfd=os.pidfd_open(c)
p2=select.poll(); p2.register(cfd,select.POLLIN)
dead=p2.poll(2000); print("exited child pidfd poll events:", dead)
os.waitpid(c,0)
os.close(cfd)
ok_alive = all((e & ev)==0 for _,e in alive)
ok_dead = any((e & ev)!=0 for _,e in dead)
ok_fdinfo = bool(pidline) and pidline[0].split()[1]==str(os.getpid())
print("alive_no_events", ok_alive, "exited_signals", ok_dead, "fdinfo_pid_matches", ok_fdinfo)
raise SystemExit(0 if (ok_alive and ok_dead and ok_fdinfo) else 5)'
    case "$RAW_RC" in
        0) item PIDFD_POLL PROVEN "pidfd_open+poll: live self no events, exited child POLLIN, fdinfo Pid matches (in-process; non-child cross-uid poll on the real writer still UNVERIFIED)" ;;
        4) item PIDFD_POLL ABSENT "os.pidfd_open not available in this python" ;;
        *) item PIDFD_POLL UNVERIFIED "probe rc=$RAW_RC: $(printf '%s' "$RAW_OUT" | tail -n 2)" ;;
    esac
else
    item PIDFD_POLL UNVERIFIED "python3 not found"
fi

# ---------------------------------------------------------------- SCM_CREDENTIALS basic
if [ -n "$PY" ]; then
    raw scm-credentials "$PY" -I -B -c 'import socket,struct,os
a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
b.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
me=(os.getpid(),os.getuid(),os.getgid())
a.sendmsg([b"x"],[(socket.SOL_SOCKET,socket.SCM_CREDENTIALS,struct.pack("3i",*me))])
msg,anc,flags,addr=b.recvmsg(16,socket.CMSG_SPACE(12))
creds=[struct.unpack("3i",d[:12]) for (l,t,d) in anc if l==socket.SOL_SOCKET and t==socket.SCM_CREDENTIALS]
print("explicit:", creds, "expected", me, "flags", flags)
a.sendmsg([b"y"])
msg2,anc2,flags2,addr2=b.recvmsg(16,socket.CMSG_SPACE(12))
creds2=[struct.unpack("3i",d[:12]) for (l,t,d) in anc2 if l==socket.SOL_SOCKET and t==socket.SCM_CREDENTIALS]
print("kernel-attached (no explicit cmsg):", creds2)
spoof="not-tested"
if os.getuid()!=0:
    try:
        a.sendmsg([b"z"],[(socket.SOL_SOCKET,socket.SCM_CREDENTIALS,struct.pack("3i",1,0,0))])
        spoof="ACCEPTED (bad)"
        b.recvmsg(16,socket.CMSG_SPACE(12))
    except PermissionError as e:
        spoof="refused EPERM (good)"
    except OSError as e:
        spoof="refused errno %d"%e.errno
print("impostor pid=1 uid=0 send:", spoof)
ok = creds==[me] and creds2==[me] and spoof.startswith("refused")
raise SystemExit(0 if ok else 5)'
    if [ "$RAW_RC" -eq 0 ]; then
        item SCM_CREDENTIALS_BASIC PROVEN "SEQPACKET socketpair SO_PASSCRED: explicit and kernel-attached creds match (pid,uid,gid); forged pid=1/uid=0 refused (in-process only)"
    else
        item SCM_CREDENTIALS_BASIC UNVERIFIED "probe rc=$RAW_RC: $(printf '%s' "$RAW_OUT" | tail -n 3)"
    fi
else
    item SCM_CREDENTIALS_BASIC UNVERIFIED "python3 not found"
fi

# ---------------------------------------------------------------- write-side items (never probed here)
item SAME_AS_ROOT_ETC_JARVIS UNVERIFIED "$WRITE_SIDE"
item STORE_SELF_BIND UNVERIFIED "$WRITE_SIDE"
item APPARMORPROFILE_DIRECTIVE_BEHAVIOUR UNVERIFIED "$WRITE_SIDE"
item SQLITE_SIDECAR_MODE_OWNER UNVERIFIED "$WRITE_SIDE"
item WRITER_AUTH_REAL_WRITER UNVERIFIED "$WRITE_SIDE"

echo "### SUMMARY proven=$NPROVEN absent=$NABSENT unverified=$NUNVER"
echo "### END $PROBE_VERSION"
exit 0
