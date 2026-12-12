#!/bin/bash
# V9-pre (guest half): write the clone-name marker at V9-0 and record hostname / machine-id.
# Usage: v9-00-marker.sh <exact clone name jarvis-b6r1-v9-yymmdd>
source /opt/b6r1proof/lib.sh
N=${1:-}
[[ "$N" =~ ^jarvis-b6r1-v9-[0-9]{6}$ ]] || { verdict V9-pre FAIL "bad clone name '$N'"; finish; }
if [ -e /var/lib/b6r1-v9/CLONE_NAME ]; then verdict V9-pre FAIL "marker already present"; finish; fi
install -d -o root -g root -m 0700 /var/lib/b6r1-v9
printf '%s\n' "$N" >/var/lib/b6r1-v9/CLONE_NAME; chmod 0600 /var/lib/b6r1-v9/CLONE_NAME
rec hostname; rec cat /etc/machine-id; rec cat /var/lib/b6r1-v9/CLONE_NAME
check V9-pre-marker "guest marker = $N" test "$(cat /var/lib/b6r1-v9/CLONE_NAME)" = "$N"
finish
