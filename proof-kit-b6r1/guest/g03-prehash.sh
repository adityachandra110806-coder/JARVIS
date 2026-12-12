#!/bin/bash
# A3 (and V9-0): Stage 5b Step 0 pre-run hash check of the enrollment command and its helper.
# Usage: g03-prehash.sh <reviewed-enroll-sha256> <reviewed-helper-sha256>
source /opt/b6r1proof/lib.sh
E=${1:-}; H=${2:-}
rec sha256sum "$ENROLL" "$HELPER"
ge=$(awk -v f="$ENROLL" '$2==f{print $1}' "$REC_O"); gh=$(awk -v f="$HELPER" '$2==f{print $1}' "$REC_O")
check A3-enroll "enroll sha256 $ge == reviewed $E" test -n "$E" -a "$ge" = "$E"
check A3-helper "helper sha256 $gh == reviewed $H" test -n "$H" -a "$gh" = "$H"
rec stat -c '%U:%G %a %h %F %n' "$ENROLL" "$HELPER" "$APP/deploy/cp0708"
rec head -1 "$ENROLL"
check A3-shebang "shebang #!/usr/bin/python3 -I (4.1)" out_has '#!/usr/bin/python3 -I'
halt_guard A3-HALT
finish
