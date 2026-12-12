#!/bin/bash
# A28 optional hermetic suite as an unprivileged user with the CQ-11 wheels (command-scoped PYTHONPATH,
# -p no:cacheprovider). NOT RUN if the wheels were not verified.
# ASSUMPTION A-19: "unprivileged user" = jarvisadmin without sudo, on a private copy of the app tree
# (/var/tmp/b6r1-hermetic, owned by jarvisadmin) so the root-owned /srv/jarvis/app is never written.
source /opt/b6r1proof/lib.sh
if [ ! -f "$OUT/WHEELS_OK" ]; then verdict A28 NOT-RUN "wheels not verified (CQ-11)"; finish; fi
H=/var/tmp/b6r1-hermetic
rec rm -rf -- "$H"
rec install -d -o jarvisadmin -g jarvisadmin -m 0755 "$H"
rec runuser -u jarvisadmin -- tar -x -C "$H" -f /home/jarvisadmin/b6r1/app.tar
# r11b: repo-root test inputs (apps/, deploy/, the runbook, the CI workflow) read by tests via ROOT = repo root
rec runuser -u jarvisadmin -- tar -x -C "$H" -f /home/jarvisadmin/b6r1/rootfiles.tar
sh_rec "cd $H/01-CORE-ENGINE && runuser -u jarvisadmin -- env -i PATH=/usr/bin:/bin HOME=/home/jarvisadmin PYTHONPATH=/srv/jarvis/prooftools/site timeout 7200 $VPY -B -m pytest -p no:cacheprovider -q"
cp "$REC_O" "$OUT/A28-pytest.txt"
verdict A28 RECORDED "rc=$REC_RC counts: $(tail -1 "$REC_O")"
halt_guard A28-HALT
finish
