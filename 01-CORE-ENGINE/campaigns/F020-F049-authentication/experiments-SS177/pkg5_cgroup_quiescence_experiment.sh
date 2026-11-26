#!/usr/bin/env bash
# Council-authorized (HANDOVER.md SS177) experimental artifact for Package "Finding 5:
# migration quiescence" of the JARVIS H0 controller-service G0 design.
#
# Disposable research script. Runs entirely inside the caller's OWN delegated
# user-systemd cgroup slice -- no root/sudo required. Does not touch any real JARVIS
# deployment, service, or state.
#
# Claim under test (Council ruling SS176, finding 5):
#   "D:1377-1386 still relies on one cgroup.procs file... It supplies neither recursive
#    emptiness nor an enforced no-subgroup invariant, and does not establish coverage of
#    already-existing descendants."
#
# Re-execs itself inside a real `systemd-run --user --scope` so that everything this
# script spawns is genuinely, natively a member of that scope's cgroup from birth
# (cgroup membership is inherited across fork()) -- then creates one further nested
# child cgroup and moves a worker process into it, exactly mirroring the real design's
# "consumer runs inside a dedicated cgroup, dispatched work goes one level deeper" shape.

set -uo pipefail

if [ "${G0_PKG5_INNER:-}" != "1" ]; then
  UNIT="g0pkg5-$$"
  echo "=== Package (Finding 5): migration-quiescence cgroup experiment (unprivileged, --user scope) ==="
  exec env G0_PKG5_INNER=1 G0_PKG5_UNIT="$UNIT" \
    systemd-run --user --scope --unit="$UNIT" -- "$0" "$@"
fi

UID_NUM=$(id -u)
PARENT="/sys/fs/cgroup/user.slice/user-${UID_NUM}.slice/user@${UID_NUM}.service/app.slice/${G0_PKG5_UNIT}.scope"
CHILD="$PARENT/child"

echo "Running INSIDE the real parent scope now. My own cgroup: $(cat /proc/self/cgroup)"
[ -d "$PARENT" ] || { echo "FAIL: expected parent cgroup not found at $PARENT"; exit 1; }

cleanup() {
  [ -d "$CHILD" ] && for p in $(cat "$CHILD/cgroup.procs" 2>/dev/null || true); do kill -9 "$p" 2>/dev/null || true; done
  sleep 0.2
  rmdir "$CHILD" 2>/dev/null || true
}
trap cleanup EXIT

mkdir "$CHILD"
echo "Created nested child cgroup: $CHILD"

# Launch a worker (a genuine child of THIS process, hence already a member of $PARENT
# from birth) and move it one level deeper, into $CHILD.
bash -c "exec sleep 30" &
WORKER_PID=$!
sleep 0.2
echo "$WORKER_PID" > "$CHILD/cgroup.procs"
sleep 0.2
echo "Worker PID $WORKER_PID moved into nested child cgroup: $CHILD"
echo

echo "--- Test A: does the PARENT's own cgroup.procs (non-recursive) show the worker? ---"
PARENT_PROCS=$(cat "$PARENT/cgroup.procs" 2>/dev/null || true)
echo "PARENT's cgroup.procs currently lists PIDs: [$PARENT_PROCS] (this script's own PID $$"
echo "  and/or the systemd-run wrapper; must NOT include worker PID $WORKER_PID)"
if ! echo "$PARENT_PROCS" | grep -qx "$WORKER_PID"; then
  echo "CONFIRMED: worker PID $WORKER_PID does NOT appear in the parent's own cgroup.procs."
  echo "CONFIRMS Council's exact finding: checking only the parent's own cgroup.procs"
  echo "         does NOT prove the subtree is empty -- a live, nested descendant worker"
  echo "         is completely invisible to a check of that one file, even though the"
  echo "         parent scope itself still shows its own resident process(es)."
else
  echo "UNEXPECTED: worker PID appears directly in parent's cgroup.procs -- move failed silently"
  exit 1
fi
echo

echo "--- Test B: does cgroup.events' 'populated' field correctly, recursively detect it? ---"
PARENT_POPULATED=$(cat "$PARENT/cgroup.events" | grep populated | awk '{print $2}')
echo "PARENT's cgroup.events populated = $PARENT_POPULATED (expect 1 -- recursive descendant is live)"
if [ "$PARENT_POPULATED" = "1" ]; then
  echo "CONFIRMS: cgroup.events' populated field DOES correctly report recursive occupancy"
  echo "          where a single cgroup.procs check misses it entirely."
else
  echo "UNEXPECTED: populated=$PARENT_POPULATED, expected 1"
  exit 1
fi
echo

echo "--- Test C: after the nested worker exits, but THIS script (also inside the parent"
echo "    scope) is still running, does populated correctly stay 1 (whole-subtree tracking)? ---"
kill -9 "$WORKER_PID" 2>/dev/null || true
sleep 0.3
MID_POPULATED=$(cat "$PARENT/cgroup.events" | grep populated | awk '{print $2}')
echo "PARENT's cgroup.events populated with worker dead, this script still running = $MID_POPULATED (expect 1)"
if [ "$MID_POPULATED" = "1" ]; then
  echo "CONFIRMS: populated tracks the ENTIRE subtree, not merely the nested child -- correct"
  echo "          semantics for migration quiescence (the consumer's own process, plus any"
  echo "          dispatched descendants, must ALL be gone before populated reads 0)."
else
  echo "UNEXPECTED: populated=$MID_POPULATED, expected 1 (this script itself is still a live resident)"
fi
echo

rmdir "$CHILD" 2>/dev/null || true
echo "=== EXPERIMENT COMPLETE ==="
echo "Settles Council's finding-5 requirement: the migration-quiescence check must read"
echo "PARENT_CGROUP/cgroup.events' 'populated' field (recursive, whole-subtree), never a"
echo "bare read of PARENT_CGROUP/cgroup.procs (single-level, misses nested/pre-existing"
echo "descendants) -- both facts now experimentally observed, not merely cited from docs."
