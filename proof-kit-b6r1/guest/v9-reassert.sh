#!/bin/bash
# Host-invoked safety net for Clone B (the "trap path" from the controller): if HALT is absent, create it
# root:root 0644 and sync. Never removes or edits an existing HALT beyond owner/mode.
set -u
H=/etc/jarvis/HALT
[ -e "$H" ] || touch "$H"
chown root:root "$H"; chmod 0644 "$H"; sync
echo "REASSERT|$(stat -c '%U:%G %a %h %F' "$H")"
