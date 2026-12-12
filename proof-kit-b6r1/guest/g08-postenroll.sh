#!/bin/bash
# Guest-side checks after the HOST-streamed enrollment commands (A8, A9, A10, A13, A27-enroll).
# The enrollment commands themselves never run here (CQ-10: evidence streams to the controller).
# Usage:
#   g08-postenroll.sh prepared <manifest_sha256 printed by prepare>        (A8)
#   g08-postenroll.sh no-installed                                        (A9)
#   g08-postenroll.sh enrolled                                            (A10 guest side)
#   g08-postenroll.sh snapshot <tag>                                      (A13 before/after; V9-0 R0)
#   g08-postenroll.sh compare <tagA> <tagB>                               (A13)
source /opt/b6r1proof/lib.sh
mode=${1:-}
case "$mode" in
prepared)
  rec sha256sum /etc/jarvis/safety-manifest.json
  g=$(cut -d' ' -f1 "$REC_O")
  check A8-manifest-sha "guest sha256 $g == printed ${2:-<none>}" test -n "${2:-}" -a "$g" = "${2:-}"
  rec /usr/bin/python3 -I -c 'import json;d=json.load(open("/etc/jarvis/safety-manifest.json"));print(d.get("protocol_version"),"reader_uid" in d,d.get("reader_uid"),d.get("daemon_uid"),d.get("store_gid"),d.get("mount_policy"))'
  # Manifest v2 field names from safety_binding.py:30-31 (b6r1/a-layout-v2); mount policy constant :48.
  check A8-manifest-v2 "protocol_version 2, reader_uid=jarvis, daemon_uid=jarvis-state, store_gid=jarvis-state, SELF_BIND: $(cat "$REC_O")" \
    out_re "^2 True $(jarvis_uid) $(state_uid) $(state_gid) same-as-root-or-identity-self-bind$"
  rec stat -c '%U:%G %a %h' /etc/jarvis/RESTART_BLOCK
  check A8-RESTART_BLOCK "RESTART_BLOCK root:root 644 1 (prepare step 1)" out_has 'root:root 644 1'
  rec stat -c '%U:%G %a %h %n' /etc/jarvis/safety-manifest.json /etc/jarvis/RESTART_BLOCK
  rec ls -la /etc/jarvis /srv/jarvis/safety
  ;;
no-installed)
  check A9-no-INSTALLED "test ! -e /etc/jarvis/INSTALLED" test ! -e /etc/jarvis/INSTALLED ;;
enrolled)
  rec ls -la /etc/jarvis /srv/jarvis/safety
  check A10-INSTALLED "INSTALLED present" test -f /etc/jarvis/INSTALLED
  check A10-RESTART_BLOCK "RESTART_BLOCK present" test -f /etc/jarvis/RESTART_BLOCK ;;
snapshot)
  tag=${2:?tag}
  sh_rec "cd / && sha256sum /etc/jarvis/safety-manifest.json /etc/jarvis/INSTALLED /etc/jarvis/RESTART_BLOCK /srv/jarvis/safety/jarvis_safety.db /srv/jarvis/safety/jarvis_safety.db.witness > $OUT/snap-$tag.sha256; cat $OUT/snap-$tag.sha256"
  check "SNAP-$tag" "hash snapshot $tag recorded" test "$REC_RC" = 0
  rec sha256sum /etc/jarvis/RESTART_BLOCK
  verdict "SNAP-$tag-RESTART_BLOCK" RECORDED "$(cut -d' ' -f1 "$REC_O")" ;;
compare)
  check "UNCHANGED-$2-$3" "manifest/INSTALLED/RESTART_BLOCK/DB/witness sha256 unchanged ($2 vs $3)" cmp -s "$OUT/snap-$2.sha256" "$OUT/snap-$3.sha256" ;;
*) verdict g08 FAIL "bad mode $mode" ;;
esac
halt_guard "g08-$mode-HALT"
finish
