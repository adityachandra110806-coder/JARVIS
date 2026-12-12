#!/bin/bash
# A17 (and V9-2): Stage 6 preflight as jarvis inside the A17 confinement -> GO-READY shape. ScopeGuard on 01771 (CQ-1).
# Usage: g17-preflight.sh [STEPNAME]   (default A17)
source /opt/b6r1proof/lib.sh
S=${1:-A17}
run_a17_preflight
cp "$REC_O" "$OUT/$S-preflight.txt"
check_goready "$S"
check "$S-scope-guard" "scope_guard_os_enforced = True on the 01771 store (CQ-1, unweakened)" out_re '^  \[ok  \] scope_guard_os_enforced = True$'
halt_guard "$S-HALT"
rm -f "$OUT/V9-PREFLIGHT-GOREADY"
[ "$S" = V9-2 ] && [ "$FAILED" = 0 ] && touch "$OUT/V9-PREFLIGHT-GOREADY"
finish
