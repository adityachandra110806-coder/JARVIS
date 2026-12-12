#!/bin/bash
# A0 (and V9-0): platform record. STOP conditions: suid_dumpable == 1; ptrace_scope < 1; no SO_PEERPIDFD;
# venv module missing. The proof never changes a sysctl.
source /opt/b6r1proof/lib.sh
rec uname -r
rec cat /proc/version_signature
rec systemctl --version
rec python3 -VV
rec python3 -c 'import sqlite3;print(sqlite3.sqlite_version)'
rec cat /sys/module/apparmor/parameters/enabled; aa_enabled=$(tr -d '\n' <"$REC_O")
sh_rec 'aa-status --enabled; echo "aa-status-rc=$?"'
rec cat /proc/sys/fs/suid_dumpable; sd=$(tr -d '\n' <"$REC_O")
rec cat /proc/sys/kernel/yama/ptrace_scope; ps=$(tr -d '\n' <"$REC_O")
rec cat /etc/machine-id
rec python3 -I -c 'import socket;a,b=socket.socketpair();
try:
    v=a.getsockopt(socket.SOL_SOCKET,77); print("SO_PEERPIDFD supported", v)
except OSError as e:
    print("SO_PEERPIDFD unsupported", e.errno); raise SystemExit(1)'
pidfd_rc=$REC_RC
rec python3 -m venv --help; venv_rc=$REC_RC
rec systemd-detect-virt
rec stat -f -c %T /sys/fs/cgroup
rec sha256sum /etc/ssl/openssl.cnf
verdict A0 RECORDED "kernel=$(uname -r) apparmor=$aa_enabled suid_dumpable=$sd ptrace_scope=$ps machine-id inherited from cleanbase (disclosed)"
check A0-suid_dumpable "suid_dumpable=$sd (must not be 1)" test "$sd" != 1
case "$ps" in 1|2|3) verdict A0-ptrace_scope PASS "ptrace_scope=$ps >= 1";; *) verdict A0-ptrace_scope FAIL "ptrace_scope=$ps: STOP (S-7); the proof never changes the sysctl";; esac
check A0-SO_PEERPIDFD "SO_PEERPIDFD probe rc=$pidfd_rc (STOP for B-T12b/V9 if unsupported)" test "$pidfd_rc" = 0
check A0-venv "python3 -m venv --help rc=$venv_rc" test "$venv_rc" = 0
[ "$aa_enabled" = Y ] && verdict A0-apparmor RECORDED "AppArmor enabled (A15/A23 expect enforce)" || verdict A0-apparmor RECORDED "AppArmor NOT enabled: A15 label and A23 tripwire become NOT APPLICABLE; ask the lead"
finish
