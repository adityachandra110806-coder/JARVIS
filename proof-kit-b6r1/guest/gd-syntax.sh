#!/bin/bash
# DIAG ONLY: syntax-check every installed kit file on the clone before use (bash -n; py_compile into a tmp dir
# outside the app tree). Changes nothing else. Usage: gd-syntax.sh
source /opt/b6r1proof/lib.sh
T=$(mktemp -d /root/b6r1-pyc.XXXXXX)
for f in "$KIT"/*.sh; do
  rec bash -n "$f"
  check "SYN-$(basename "$f")" "bash -n rc=$REC_RC $(head -c 200 "$REC_E" | tr '\n' ' ')" test "$REC_RC" = 0
done
for f in "$KIT"/*.py; do
  rec /usr/bin/python3 -I -c "import py_compile,sys; py_compile.compile(sys.argv[1], cfile=sys.argv[2], doraise=True)" "$f" "$T/$(basename "$f")c"
  check "SYN-$(basename "$f")" "py_compile rc=$REC_RC $(head -c 200 "$REC_E" | tr '\n' ' ')" test "$REC_RC" = 0
done
rec rm -rf -- "$T"
rec bash -c "find $KIT -name '__pycache__' -o -name '*.pyc' | wc -l"
check SYN-no-pycache "no pycache in the kit dir ($(cat "$REC_O"))" test "$(cat "$REC_O")" = 0
halt_guard SYN-HALT
finish
