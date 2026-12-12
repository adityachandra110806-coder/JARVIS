#!/bin/bash
# A29 / V9-9 guest half: collect every log and output into one tar readable by jarvisadmin, plus its sha256.
# Also records the final HALT state (Clone A: must equal H0; Clone B: re-asserted root:root 0644).
source /opt/b6r1proof/lib.sh
rec stat -c '%U:%G %a %h %i %F %n' "$HALT"
verdict FINAL-HALT RECORDED "$(cat "$REC_O") sha256=$(sha256sum "$HALT" 2>/dev/null | cut -d' ' -f1)"
sh_rec "journalctl --no-pager -o short-iso-precise -b > $OUT/journal-boot.txt; wc -l $OUT/journal-boot.txt"
sh_rec "cd $OUT && sha256sum -- * > /tmp/b6r1-guest-SHA256SUMS && mv /tmp/b6r1-guest-SHA256SUMS $OUT/guest-SHA256SUMS"
T=/home/jarvisadmin/b6r1-guest-logs.tar
rec tar -c -f "$T" -C /var/log b6r1proof
chown jarvisadmin:jarvisadmin "$T"; chmod 0644 "$T"
sha256sum "$T" | cut -d' ' -f1 >"$T.sha256"; chown jarvisadmin:jarvisadmin "$T.sha256"
echo "GUESTTAR|$(cat "$T.sha256")"
finish
