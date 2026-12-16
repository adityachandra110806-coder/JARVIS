#!/usr/bin/env bash
# lib-nightshift.sh - shared helpers, SOURCED by the deploy/nightshift/*.sh scripts.
# (owner Decisions 34, 40, 44, 45). It has no --dry-run flag of its own: the caller sets
# NS_DRY_RUN=1 for a dry run and every ns_run / ns_check below then only prints.
# STATUS: UNVERIFIED-ON-HOST (only dry runs have executed).
set -euo pipefail

NS_DRY_RUN="${NS_DRY_RUN:-0}"
NS_APP=/srv/jarvis/app
NS_PY=/srv/jarvis/venv/bin/python
NS_HALT=/etc/jarvis/HALT
NS_STATE_DIR=/var/lib/jarvis-nightshift
NS_UNIT=jarvis-platform.service
NS_SANDBOX_ENV=/etc/jarvis/jarvis-sandbox.env
NS_IMAGE_ENV=/etc/jarvis/jarvis-sandbox-image.env
NS_ENV_FILES=(/etc/jarvis/jarvis.env /etc/jarvis/jarvis-platform.env "$NS_SANDBOX_ENV" "$NS_IMAGE_ENV")
NS_WARNINGS=()

ns_say()  { printf '%s\n' "$*"; }
ns_die()  { printf 'STOP: %s\n' "$*" >&2; exit 1; }
ns_warn() { printf 'WARNING: %s\n' "$*" >&2; NS_WARNINGS+=("$*"); }

# ns_run: a command that changes the host. Printed first; not executed in a dry run.
ns_run() {
  if [ "$NS_DRY_RUN" -eq 1 ]; then ns_say "DRY-RUN: + $*"; return 0; fi
  ns_say "+ $*"
  "$@"
}
# ns_check: a read-only check that must hold. Described only in a dry run.
ns_check() {
  local desc="$1"; shift
  if [ "$NS_DRY_RUN" -eq 1 ]; then ns_say "DRY-RUN: check: $desc"; return 0; fi
  "$@" || ns_die "check failed: $desc"
  ns_say "ok: $desc"
}
# ns_need: is something still missing? Always "yes" in a dry run, so the full plan is printed.
ns_need() { [ "$NS_DRY_RUN" -eq 1 ] || ! "$@"; }

ns_is_root()      { [ "$(id -u)" -eq 0 ]; }
ns_is_linux()     { [ "$(uname -s)" = Linux ]; }
ns_pid1_systemd() { [ "$(ps -p 1 -o comm= | tr -d ' ')" = systemd ]; }
ns_has_jarvis()   { getent passwd jarvis >/dev/null; }
# The daemon account must hold its own primary group only: never docker, never sudo.
# The jarvis account may carry exactly one supplementary group, jarvis-stateread (F-093 R1: the
# traverse-only group of /srv/jarvis/state). Any other group (docker, sudo, adm, lxd, ...) refuses,
# and so does jarvis-stateread together with any other group.
ns_jarvis_no_extra_groups() {
  local groups gid sr
  groups=$(id -G jarvis) || return 1
  gid=$(id -g jarvis) || return 1
  [ -n "$gid" ] || return 1
  [ "$groups" = "$gid" ] && return 0
  sr=$(getent group jarvis-stateread | cut -d: -f3)
  [ -n "$sr" ] && [ "$sr" != "$gid" ] && [ "$groups" = "$gid $sr" ]
}
# HALT counts as present for any kind of entry at that path (file, symlink, directory).
ns_is_halted()    { [ -e "$NS_HALT" ] || [ -L "$NS_HALT" ]; }

ns_refuse_cr_bom() {
  if [ "$(LC_ALL=C tr -d -c '\r' < "$1" | wc -c)" -ne 0 ]; then ns_die "$1 contains CR (CRLF line endings); refusing to use it"; fi
  if [ "$(head -c 3 "$1" | od -An -tx1 | tr -d ' \n')" = efbbbf ]; then ns_die "$1 starts with a BOM; refusing"; fi
}

# ns_parse_kv FILE KEY_REGEX: prints "KEY<TAB>VALUE" for each KEY=VALUE line whose key matches.
# Values are taken literally (one pair of surrounding double quotes is removed). Nothing in the
# file is ever evaluated by the shell.
ns_parse_kv() { ns_kv_lines "$2" < "$1"; }
# ns_kv_lines KEY_REGEX: the same, reading standard input.
ns_kv_lines() {
  local re="$1" line key val
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in ''|'#'*) continue ;; esac
    case "$line" in *=*) ;; *) continue ;; esac
    key="${line%%=*}"
    val="${line#*=}"
    if ! printf '%s\n' "$key" | grep -Eq "$re"; then continue; fi
    case "$val" in '"'*'"') val="${val#\"}"; val="${val%\"}" ;; esac
    printf '%s\t%s\n' "$key" "$val"
  done
}
# JV-SEC-953 (COUNCIL-fix1215-w6a item 49). ns_env_policy FD: "UID GID MODE TYPE" of the file open
# on descriptor FD (stat of the descriptor, not of the path name).
ns_env_policy() { LC_ALL=C stat -L -c '%u %g %a %F' "/proc/self/fd/$1"; }
# ns_env_key_injected KEY: true for a loader, interpreter or shell injection name. These are never
# exported from an env file into this root shell (or anything it starts).
ns_env_key_injected() {
  case "$1" in
    LD_*|DYLD_*|PYTHON*|MALLOC_*|BASH_FUNC_*|PERL5*|PERLLIB|RUBYLIB|RUBYOPT|NODE_OPTIONS|NODE_PATH) return 0 ;;
    BASH_ENV|ENV|PATH|IFS|CDPATH|GLOBIGNORE|SHELLOPTS|BASHOPTS|PS4|PROMPT_COMMAND) return 0 ;;
    GLIBC_TUNABLES|GCONV_PATH|LOCPATH|NLSPATH|HOSTALIASES|RESOLV_HOST_CONF) return 0 ;;
  esac
  return 1
}
# ns_load_env FILE: export the KEY=VALUE lines of a root-owned env file (missing file: skipped).
# JV-SEC-953: the file is opened ONCE; that descriptor must be a regular file owned by root:root
# with no group or other write bit, and it is the descriptor that is parsed. Every key is
# screened before anything is exported: one injection key refuses the whole file. Returns 1 on
# any refusal (ns_load_all_env and its callers fail with it).
ns_load_env() {
  local file="$1" fd policy uid gid mode kind key val i
  local -a keys=() vals=()
  if [ ! -e "$file" ] && [ ! -L "$file" ]; then return 0; fi
  if ! exec {fd}<"$file"; then ns_warn "$file cannot be opened; refusing it"; return 1; fi
  policy=$(ns_env_policy "$fd" 2>/dev/null) || policy=""
  read -r uid gid mode kind <<< "$policy" || true
  if [ "${uid:-}" != 0 ] || [ "${gid:-}" != 0 ] || ! [[ "${mode:-}" =~ ^[0-7]{3,4}$ ]] ||
     (( (8#$mode & 8#022) != 0 )) || [[ "${kind:-}" != "regular file" && "${kind:-}" != "regular empty file" ]]; then
    exec {fd}<&-
    ns_warn "$file must be a regular root:root file without group or other write (seen: ${policy:-unreadable}); refusing it"
    return 1
  fi
  while IFS=$'\t' read -r key val; do
    keys+=("$key"); vals+=("$val")
  done < <(ns_kv_lines '^[A-Z][A-Z0-9_]*$' <&"$fd")
  exec {fd}<&-
  for key in "${keys[@]}"; do
    if ns_env_key_injected "$key"; then
      ns_warn "$file sets $key (a loader, interpreter or shell injection name); refusing the whole file"
      return 1
    fi
  done
  for i in "${!keys[@]}"; do
    export "${keys[$i]}=${vals[$i]}"
  done
}
ns_load_all_env() { local f; for f in "${NS_ENV_FILES[@]}"; do ns_load_env "$f" || return 1; done; }
# ns_conf_get FILE KEY: the literal value of KEY in a config file, or empty.
ns_conf_get() {
  local key val
  while IFS=$'\t' read -r key val; do
    if [ "$key" = "$2" ]; then printf '%s' "$val"; return 0; fi
  done < <(ns_parse_kv "$1" '^[A-Z][A-Z0-9_]*$')
}

# Everything that touches the queue, the databases or the engine runs AS the jarvis account,
# from the app directory, with the daemon's own environment.
ns_as_jarvis() { ( cd "$NS_APP" && runuser -u jarvis -- "$@" ); }
ns_jarvis_py() { ns_as_jarvis "$NS_PY" "$@"; }
ns_engine()    { printf '%s' "${JARVIS_SANDBOX_ENGINE:-docker}"; }
ns_engine_cmd() { ns_as_jarvis "$(ns_engine)" "$@"; }

# ns_engine_status: prints ROOTLESS, ADVISORY or UNVERIFIED for the configured engine.
# ADVISORY = a rootful engine: whoever may talk to it is root-equivalent on this host.
ns_engine_status() {
  local out
  case "$(ns_engine)" in
    docker)
      out=$(ns_engine_cmd info --format '{{json .SecurityOptions}}' 2>/dev/null) || { printf UNVERIFIED; return 0; }
      case "$out" in *'name=rootless'*) printf ROOTLESS ;; '['*) printf ADVISORY ;; *) printf UNVERIFIED ;; esac ;;
    podman)
      out=$(ns_engine_cmd info --format '{{.Host.Security.Rootless}}' 2>/dev/null) || { printf UNVERIFIED; return 0; }
      case "$out" in true) printf ROOTLESS ;; false) printf ADVISORY ;; *) printf UNVERIFIED ;; esac ;;
    *) printf UNVERIFIED ;;
  esac
}

# ns_image_matches_record: the tag the runner uses still resolves to the recorded image id.
ns_image_matches_record() {
  local want="${JARVIS_SANDBOX_IMAGE_ID:-}" tag="${JARVIS_SANDBOX_IMAGE:-jarvis-sandbox:py312}" got
  printf '%s' "$want" | grep -Eq '^sha256:[0-9a-f]{64}$' || return 1
  got=$(ns_engine_cmd image inspect --format '{{.Id}}' "$tag" 2>/dev/null) || return 1
  [ "$got" = "$want" ]
}

# ns_task_state ID: the queue state of a task (QUEUED RUNNING DONE FAILED CANCELLED INTERRUPTED),
# read from `python -m jarvis_platform list`; UNKNOWN when the id is not listed.
ns_task_state() {
  local st
  st=$(ns_jarvis_py -m jarvis_platform list 2>/dev/null | awk -F'\t' -v id="$1" '$1 == id {print $2; exit}') || true
  printf '%s' "${st:-UNKNOWN}"
}
ns_is_terminal() { case "$1" in DONE|FAILED|CANCELLED|INTERRUPTED) return 0 ;; *) return 1 ;; esac; }
# ns_wait_task ID TIMEOUT_S [POLL_S]: waits until the task is terminal. Sets NS_LAST_STATE to the
# last state seen (call it directly, not in a subshell). Returns 0 when terminal, 1 on timeout. NS_SEEN_SANDBOX counts polls that saw at least
# one running sandbox container of THIS task (labels jarvis.sandbox=1 AND jarvis.task=<id>), as
# evidence that this task's work ran in it; another task's container does not count (review S7).
NS_SEEN_SANDBOX=0
ns_task_containers() {  # ns_task_containers ID: ids of running sandbox containers labelled for task ID
  ns_engine_cmd ps -q --filter label=jarvis.sandbox=1 --filter "label=jarvis.task=$1" 2>/dev/null || true
}
ns_wait_task() {
  local id="$1" timeout="$2" poll="${3:-5}" start now st=UNKNOWN
  start=$(date +%s)
  while :; do
    st=$(ns_task_state "$id")
    if [ -n "$(ns_task_containers "$id")" ]; then
      NS_SEEN_SANDBOX=$((NS_SEEN_SANDBOX + 1))
    fi
    if ns_is_terminal "$st"; then NS_LAST_STATE="$st"; return 0; fi
    now=$(date +%s)
    if [ $((now - start)) -ge "$timeout" ]; then NS_LAST_STATE="$st"; return 1; fi
    sleep "$poll"
  done
}
NS_LAST_STATE=UNKNOWN

# ns_submit GOAL REPO [extra submit flags...]: sets NS_TASK_ID (digits) or returns 1. Call it
# directly, not in a subshell.
# The task id is read from the LAST line of STDOUT ONLY. `submit` prints the id on stdout and a
# notice on stderr; with PYTHONUNBUFFERED=1 (jarvis.env) the notice comes after the id, so a
# merged stdout+stderr stream would misread a queued task as refused (review B2).
# For the log, NS_SUBMIT_OUT keeps stdout followed by stderr (a refusal names its reason).
NS_SUBMIT_OUT=""
ns_submit() {
  local goal="$1" repo="$2" id out err errf rc=0
  shift 2
  NS_TASK_ID=""
  errf=$(mktemp) || return 1
  out=$(ns_jarvis_py -m jarvis_platform submit "$goal" --repo "$repo" "$@" 2>"$errf") || rc=$?
  err=$(cat "$errf" 2>/dev/null || true)
  rm -f "$errf"
  NS_SUBMIT_OUT="$out"
  if [ -n "$err" ]; then NS_SUBMIT_OUT="${NS_SUBMIT_OUT:+$NS_SUBMIT_OUT$'\n'}$err"; fi
  [ "$rc" -eq 0 ] || return 1
  id=$(printf '%s\n' "$out" | tail -n 1 | tr -d ' \r')
  printf '%s' "$id" | grep -Eq '^[0-9]{1,12}$' || return 1
  NS_TASK_ID="$id"
}
NS_TASK_ID=""

# One line of plain text for a Markdown table cell.
ns_md_cell() { printf '%s' "$*" | tr '\r\n|' '   ' | cut -c1-300; }

ns_print_warnings() {
  [ "${#NS_WARNINGS[@]}" -gt 0 ] || return 0
  ns_say ""
  ns_say "WARNINGS (${#NS_WARNINGS[@]}):"
  local w
  for w in "${NS_WARNINGS[@]}"; do ns_say "  - $w"; done
}
