# CP-07/08 draft operator record

**DRAFT - not installed, not approved for installation.** The PR remains
draft. Exact helper bytes, installation paths, ownership and modes need
separate approval before privileged execution on a disposable Linux systemd VM.
The cp0708 layout-v2 restart interlock guards `jarvis-platform.service` only.
(Council COUNCIL-b6r1-interlock-v2-r1, G5; the unit of record by Owner
Decision 44.) `jarvis-daemon.service` is retired as an interlock target: no
such unit exists and none is guarded. The legacy `jarvis.service` stays
absent. The state writer, the reconciliation sweep, Night Shift and the
Docker units are outside this interlock.

## Binding and draft layout

- The fixed manifest is `/etc/jarvis/safety-manifest.json`. Its canonical
  ASCII JSON fields, in order, are `protocol_version`, `installation_id`,
  `db`, `witness`, `halt`, `daemon_uid`, `store_gid`, and `mount_policy`.
  Version is 1. Paths are absolute and canonical. The witness is the DB path
  plus `.witness`. HALT is fixed to `/etc/jarvis/HALT`. The mount policy is
  one of two exact values, with no default and no fallback between them.
  `same-as-root` keeps its strict meaning: every component of a directory
  walk is on the mount of `/`. `same-as-root-or-identity-self-bind` (the
  value the maintenance helper prepublishes) also admits a component on a
  different mount, but only if `/proc/self/mountinfo`, looked up by the
  mnt_id read from that component's descriptor (never by path), shows an
  identity self-bind: same major:minor and `st_dev` as `/`, the `/` mount's
  root field is `/` and agrees with `st_dev`, the component mount's root
  field equals its mountpoint and the mountpoint is that component, and
  no idmap marker. That is what systemd `ReadWritePaths=` creates under
  `ProtectSystem=strict` (Council COUNCIL-b6-sandbox-fix-scope-1208-r1,
  option B). Any other mount (a bind of a different, parent or sub
  directory, tmpfs, overlay, a self-bind stacked on a foreign bind, an
  idmapped mount, a foreign bind under a valid self-bind) and any mount
  table read or parse error refuses. Btrfs subvolume roots are refused (an
  accepted limitation). Each pinned directory keeps its own observed
  mnt_id for later `verify()`, file opens and SQLite descriptor checks.
  The fixed anchor `/etc/jarvis` is always pinned with `same-as-root`,
  because it is read before the manifest names a policy. The store and the
  helpers' marker and record directories use the manifest policy.
- Every directory walked and every file opened through `checked_open` is
  refused if it carries a POSIX ACL (`system.posix_acl_access` or
  `system.posix_acl_default`). The check uses `listxattr` and `getxattr`
  on the descriptor and fails closed: any error other than ENODATA for an
  ACL attribute (including EOPNOTSUPP on a filesystem without ACL support)
  refuses, and a platform without xattr calls refuses. Host requirement:
  the anchor, the safety store, the marker and record directories and all
  their ancestors must be on filesystems mounted with POSIX ACL support
  (ext4 default on Ubuntu 24.04); a filesystem returning EOPNOTSUPP refuses.
- Mount table entries whose root field is an nsfs reference such as
  `mnt:[4026532497]` (snapd, docker, `ip netns`) or ends in `//deleted` are
  tolerated as well-formed so they do not make the whole table refuse, but
  they can never satisfy the identity-self-bind acceptance. Every other
  mountinfo parse rule stays strict.
- On refusal, `jarvis-death-check` and `jarvis-restart-block-check` log the
  exception type and its message (`str(exc)`), so the raising check is
  recorded in the journal.
- The root-owned anchor and ancestors must resist writes and substitution.
  Manifest, HALT, restart block and installation tombstone use root:root
  mode 0644. The draft chooses a root-owned sticky store directory mode 1770
  with the daemon's primary group. The DB is root-owned, group writable
  at 0660. The witness is daemon-owned at 0640. The daemon creates SQLite
  sidecars under its UID and primary group at 0660. The store directory
  itself must have protected ancestors. These choices require VM proof
  with the actual DAC, ACLs, capabilities, VFS and SQLite build. Linux
  `/proc/self/fd` checks that a matching device, inode and mount appear
  on a descriptor newly observed after the SQLite open. A descriptor
  already pointing to that inode before the open provides no evidence.
  The Python SQLite API exposes no connection-owned file descriptor.
  Another thread can open a matching descriptor during the check, and a
  VFS that reuses a matching descriptor already present can cause a
  conservative refusal. The exact-candidate VM proof must trace the
  connected SQLite VFS opens and the DB, WAL and SHM descriptors under
  normal service operation, then force a substitution after inventory
  and restore the original path before verification. Confirm that the
  replacement supplies neither an admitted snapshot nor a confirmed
  trip. Trace descriptor reuse and verify the sidecar locations and
  policy with the deployed SQLite build and mount layout.
  Runtime refuses a WAL without its SHM file. Offline maintenance
  can fold that combination on the working copy.
- The interlock's root record is
  `/var/lib/jarvis-interlock-v2/records/last-invocation`, mode 0600 in a
  root:root 0700 directory; the clean-exit marker is
  `/var/lib/jarvis-interlock-v2/clean-exit/marker` (`jarvis:jarvis`, file
  0600, directory 0700), non-safety state outside the safety layout. Both
  directories are children of the root:root 0755 shared parent
  `/var/lib/jarvis-interlock-v2` (Council COUNCIL-b6r1-interlock-v2-r6; see
  "Interlock v2").
- Root helpers expect protected Linux paths under `/usr/local/libexec` and
  root-controlled safety implementation source under `/srv/jarvis/app`.
  Review the Linux checkout bytes, including LF shebang lines, before
  approving exact artifact hashes. Root alert transport is provisionally
  a root:root 0700 executable at `/etc/jarvis/alert-transport`. The
  operator must separately review its destination, authentication and
  acknowledgement contract. It receives the event on standard input.

## Ceremony gates and current implementation

B0–B3 require HP authorization, a continuous custody record from OS
installation through B0, enumeration and quiescence of every writer and
activation route, protected HALT and restart block, and publication of the
archived manifest with matching SHA-256. A custody gap or prior installation
evidence rules out class N. Inventory and compare device, inode, owner, mode,
size and hashes before a write. Preserve SQLite sidecars, including any
non-empty WAL. Verify offline backup hashes and fold a separate working
copy before classifying. Restore is a separate logged HP decision.
Logical SQLite rollback does not establish byte-identical live DB or
sidecars. Archive and re-inventory the failed live set before considering
restoration, and hold any old code in halt-only service configuration.

The draft maintenance CLI provides offline manifest prepublication only.
Its internal primitives cover inventory, backup, WAL folding and
classification, recording an acknowledged INTENT and tombstone, and
P1/M1/C1, witness staging and activation.

The enroll CLI `jarvis-safety-enroll` (CONTRACT-B6-R1 r2.4 section 4,
work package D; root only; `prepare`, `commit`, `verify`) implements P1
at manifest protocol 2 (`daemon_uid` = jarvis-state, `store_gid` =
jarvis-state's group, `reader_uid` = jarvis; store `root:store_gid
1771`) on a fresh host only. It uses an operator-attested INTENT
acknowledgement (the operator re-types the SHA-256 of the canonical
INTENT after archiving it off the host; not a cryptographic receipt),
custody and quiescence attestation (`--custody-sha256`,
`--continuous-custody-confirmed`, `--no-prior-install`,
`--custodian-confirmation-sha256`; attested, not verified) and a
fresh-host B0 inventory (processes, the JARVIS units and timers, cron,
at, linger and the cp0708 interlock files; it refuses and never stops or
disables anything). It refuses on any existing manifest, INSTALLED,
store entry, foreign RESTART_BLOCK or default-name safety artifact; it
never creates, moves or removes HALT; it writes no on-host evidence
file (capture its output on the off-host controller). It checks the
helper's LF SHA-256 at run time and executes exactly those bytes; the
helper stays byte-identical. M1, C1, release, backup/restore and the
signed off-host adapter remain unimplemented, and the HP-only P4/C4
release has no command. The exact LF SHA-256 of `jarvis-safety-enroll`
is recorded in the review record after independent review (Stage 5b
Step 0 compares it).

`verify` (CONTRACT-B6-R1 r2.4 section 4.8) is a read-only enrollment
check; at S5 it re-runs the full C8 (B0) inventory and requires HALT as
the sole halt source, so it exits 4 once the writer or any JARVIS unit
is active, or after a HALT release. Council COUNCIL-b6r1-verify-a27-r1
N-2: Run `verify` before Stage 5c, with verified HALT asserted and all C8 (B0) conditions satisfied. After writer activation, use this check only in the authorized offline Stage 12 restore procedure.

## Interlock v2 (layout v2)

Council COUNCIL-b6r1-interlock-v2-r1; Owner Decisions 58 and 59. The
interlock requires manifest protocol 2 (a protocol-1 manifest is refused).
It is installed only after enrollment (runbook Stage 9i) under verified
HALT and verified `RESTART_BLOCK`; `jarvis-safety-enroll` refuses while
any interlock file or drop-in is installed (C8(d), extended by Council r6
for the new layout), so Stage 12
uninstalls it before an offline `verify` and reinstalls it afterwards with
an empty marker directory and no release record. Service enforcement is
UNVERIFIED until A27i and V9-3-interlock pass.

| Path | Owner, mode | Role |
|---|---|---|
| `/usr/local/libexec/jarvis-restart-block-check` | root:root 0755 | `ExecStartPre=+`: exit 4 and `JARVIS-RESTART-BLOCK-REFUSAL: /etc/jarvis/RESTART_BLOCK present` for a verified block, 0 verified absence, 1 any check error (logged) |
| `/usr/local/libexec/jarvis-death-check` | root:root 0755 | `ExecStartPre=+` admission, `ExecStopPost=+ --post-stop`, `--alert`, `--status`, `--replay ID` |
| `/etc/systemd/system/jarvis-platform.service.d/10-cp0708-interlock.conf` | root:root 0644 | drop-in (exact reviewed bytes) |
| `/etc/systemd/system/jarvis-halt-alert@.service` | root:root 0644 | OnFailure incident handler (never enabled) |
| `/var/lib/jarvis-interlock-v2/` | root:root 0755 | shared parent with exactly the two children below; the platform unit's sole interlock write exception |
| `/var/lib/jarvis-interlock-v2/records/` | root:root 0700 | `last-invocation` record, `incident-<id>` records, `.lock`, `.handler.lock`, refused `claim-*` artifacts |
| `/var/lib/jarvis-interlock-v2/clean-exit/` | jarvis:jarvis 0700 | the daemon's `marker` (0600), non-safety state |
| `/var/lib/jarvis-interlock-archive/` | root:root 0700 | Stage 12 evidence archive |

Council COUNCIL-b6r1-interlock-v2-r6: with `ProtectSystem=strict`, each
`ReadWritePaths=` entry becomes its own self-bind mount in the unit's
namespace. The `+` helpers may share that mount layout (DIAG2 observed it on
systemd 255); the pre- and post-commands may also have separate mount
namespaces, so mount IDs are compared only within one process. Separate
record and marker entries
made the marker directory a separate mount (admission refused it) and the
claim rename would cross mounts (`EXDEV`). The helper therefore pins the
shared parent under the manifest mount policy (exact root:root 0755, exactly
its two children) and opens both children relative to that descriptor: each
must be on the parent's mount (a separate child mount, even an identity
self-bind, refuses), with exact owner, group and mode, no symlink and no
POSIX ACL. `JARVIS_CLEAN_EXIT_DIR` is the sole marker setting and must be
exactly `/var/lib/jarvis-interlock-v2/clean-exit` where it is required; the
legacy value, an alias (`JARVIS_CLEAN_EXIT*`) or competing assignments
refuse. `/var/lib/jarvis-interlock` may remain as an empty, verified
root:root 0700 W8 directory for its other consumers;
`/var/lib/jarvis-clean-exit` must be absent at install. Legacy records,
markers, locks, claims or incidents are residue, resolved under the Stage 12
custody procedure and never carried into the new tree. `jarvis-safety-enroll`
C8(d) checks both `last-invocation` paths, the alert unit file and the legacy
marker directory for absence and inspects each present interlock directory
(r6 section 4.4).

Unit order: the unit of record's HALT `ExecStartPre` (status 3) stays
first; the drop-in appends the restart-block check, then admission, and
adds `ExecStopPost=+... --post-stop`, `OnFailure=jarvis-halt-alert@%n.service`,
`Restart=no` (Decision 59, Q-12), `Environment=JARVIS_CLEAN_EXIT_DIR=...`,
`ReadWritePaths=/var/lib/jarvis-interlock-v2` and an ordering-only
`After=jarvis-state-writer.service` (at shutdown the platform's final
safety check runs before the writer stops).

Record (`last-invocation`, canonical ASCII JSON, fields `record_version`
(2), `state`, `unit`, `invocation_id`, `boot_id`): `RELEASED` (both IDs
`null`; the HP-only release publishes it, exact bytes
`{"record_version":2,"state":"RELEASED","unit":"jarvis-platform.service","invocation_id":null,"boot_id":null}`
plus a newline), `PENDING` and `CLEAN` (both IDs set). All record and
incident updates are serialized by `.lock` in the pinned directory.

- Admission (root, bound to the literal unit by its cgroup and the
  manager's `trusted.invocation_id` cgroup record): a verified HALT exits 3
  and a verified `RESTART_BLOCK` exits 4, journal only, with its own line
  `JARVIS-INTERLOCK-ADMISSION-FLAG phase=<initial|final> unit=... invocation=...
  flag=...` (the exact `JARVIS-HALT-REFUSAL` and `JARVIS-RESTART-BLOCK-REFUSAL`
  lines stay exclusive to the unit's HALT command and the restart-block check,
  which requires real and effective UID 0). Otherwise it
  requires a protocol-2 manifest, a valid `RELEASED` or `CLEAN` record, no
  other entries in the record directory and an empty marker directory,
  durably writes `PENDING` (unit, invocation, boot), rechecks both flags
  at that final boundary (a late flag restores the previous record and
  refuses with 3 or 4) and exits 0. A missing, invalid or unresolved
  record (a `PENDING` of any boot), residue or a non-empty marker
  directory refuses with 1 and opens an incident.
- Post-stop (root, same invocation only): for this invocation's `PENDING`
  it first claims the marker entry by an atomic rename into a unique
  root-private `claim-*` name on the same verified mount, then publishes
  `CLEAN` only with `SERVICE_RESULT=success`, `EXIT_CODE=exited`,
  `EXIT_STATUS=0` and a claimed private regular `jarvis` file (nlink 1,
  0600, no ACL, bounded, unchanged during the read) whose bytes are the
  canonical marker of this unit, invocation and boot. Refused claims stay
  in root custody, never followed or traversed. A crash before the
  receipt leaves `PENDING`. A positively evidenced pre-main HALT or
  `RESTART_BLOCK` refusal is `REFUSED_START`, journal only: no admission of
  this invocation, a start-step failure, the manager's own per-command record
  (`systemctl show -p InvocationID -p ExecStartPreEx`, same invocation, the
  exact reviewed precommand list) attributing it to the refusing precommand
  (HALT line 3, restart-block check 4, or admission 3/4), and the matching
  flag verified present. A present flag without that attribution is not
  enough. A precommand check error is a distinct incident class
  (`PRECOMMAND_CHECK_ERROR`, `PRECOMMAND_FAILURE`, `ADMISSION_REFUSED`).
  Everything else, including a missing or mismatched record and malformed
  manager metadata, opens an incident.
- Incident: root HALT first, root `RESTART_BLOCK` second (create if absent,
  never replace or remove), each outcome persisted in
  `incident-<invocation>` before optional work; each step continues after
  a failed one. The incident blocks every later admission until the HP
  archives it. The alert unit (`NoNewPrivileges`, `AF_UNIX` only, private
  /tmp and devices, protected home, kernel tunables/modules/cgroups; council
  r2 Condition 1: effective `ProtectSystem=no` and empty `ReadWritePaths`,
  because the mount boundaries those create are rejected by the protected
  `/etc/jarvis` and record pins; no `Wants=` on the writer) then runs the
  unfinished legs: one writer TRIP through a child as exactly the manifest
  reader (`/usr/bin/python3 -I -B -S`, fixed environment and working
  directory, closed descriptors, no supplementary groups, zero
  capabilities, root-owned source of the transitive core imports compiled
  without bytecode), confirmed only from a valid bounded child result after
  `SafetyReader.trip`'s authenticated fresh status check; then alert
  delivery. `NO_TRANSPORT` is a failed delivery leg. A duplicate or delayed
  callback never reopens, clears or repeats a handled incident.
  `--status` lists incidents without a handler terminal record;
  `--replay ID` reruns only unfinished legs. A confirmed TRIP is never
  replayed; a TRIP that may have reached the writer (interrupted handler,
  timeout, invalid child output, unconfirmed after delivery) is
  `INDETERMINATE` and is left for authorized recovery to reconcile against
  authenticated writer evidence; only a TRIP that certainly had no effect
  (`UNCONFIRMED`) is retried. All incidents share the alert instance name,
  so a callback arriving while another runs is coalesced: run `--status`
  after any interlock event. There is no direct DB or
  witness write and no quarantine (the protocol-1 F2-F4 fallbacks are
  removed).
- Daemon (`core/interlock_marker.py`, `jarvis_platform/__main__.py`): the
  marker is written (link of a private temporary; never replacing an
  entry) only after an orderly stop request, completed shutdown including
  the API, a run that never observed a halt (tracked apart from the latch
  `resume()` clears) and a final fail-closed safety check. A run that
  observed a halt exits 1 (Decision 59, Q-6).

Limits: the marker is a same-UID assertion (a compromised `jarvis` can exit
0 with a matching marker); a flag published after the final admission
boundary can race process creation; the interlock cannot stop a running
daemon; writer unavailability leaves TRIP unconfirmed and alert failure
leaves delivery unconfirmed, with the incident preserved for HP recovery.
The helpers' runtime refusal of loader variables (`LD_*`) is detection, not
prevention: the loader has already run; Stage 9i's effective-environment check
is the barrier.
JV-SEC-308 (COUNCIL-fix1215-w6a item 24): every injection-environment check in
`jarvis-death-check` and `jarvis-restart-block-check` (`INJECTION_PREFIXES`
`LD_*`, `PYTHON*`, `MALLOC_*` and `INJECTION_NAMES` such as `GLIBC_TUNABLES`,
`GCONV_PATH`, `BASH_ENV`, `ENV`) is DETECTION AFTER PROCESS STARTUP: it runs
inside a process the loader and the interpreter have already started with that
environment, so it can refuse to continue but cannot prevent what startup
already did. Prevention is the unit's fixed environment, checked in Stage 9i.
Proof variants for the inert probe change only the `UNIT` line of
`jarvis-death-check` and record its hash.

An authorized live ceremony beyond P1 still needs the stop adapter,
continuous-custody corroboration, off-host authorization and
acknowledgment, re-inventory and post-failure orchestration, and the
HP-only P4/C4 release. The draft provides no release command. Under r5, release requires a verified pair
and distinct HP decisions, with HALT removal followed by fresh
preflight, marker removal, root `RELEASED` record publication and block
removal. Record each act. Preflight reports the block separately so it
can be inspected before release. The rest of the existing preflight
continues to apply, including F-093 writability.

## Failure and evidence

With the interlock installed the guarded unit is never restarted
automatically (`Restart=no`). On an admitted abnormal, unknown or markerless
outcome the helper asserts root HALT, then root `RESTART_BLOCK`, records an
incident, then requests one writer TRIP as the manifest reader and three
alert attempts spaced 30 seconds apart (see "Interlock v2"). Coordinated
rollback of DB and witness by a compromised `jarvis-state` remains outside
the static manifest's detection capability (B6 F6).

Collect exact candidate hashes and Windows/WSL functional and clean-clone
trace evidence. On the disposable Linux systemd VM prove actual helper
privileges, daemon permissions, mount and alias substitution resistance,
SQLite open and sidecar behavior, B0–B3 custody and quiescence, migration
and ceremony interruptions, backup/restore and post-failure inventory,
invocation record and marker boundaries (A27i), the production-unit
restart-block refusal (V9-3-interlock), persistent blocks, off-host
delivery/outage and HP-only release. The real platform's admitted
lifecycle and B4 target-host evidence are separate gates.

The disposable tests emulate directory and identity policy, including
on Linux. For Claude M1, exercise the real `pin_directory`,
`Directory.verify/open/checked_open`, `mount_id`, `require_daemon`, and
`verify_sqlite_descriptor` on the VM. Test both permitted opens and
rejection for wrong UID, GID, mode, ACL, link, mount and replaced parent
under the real service credentials. The replacement test with the
restored pathname exercises descriptor corroboration on Linux with
emulated filesystem policy. Claude L3 still requires the VFS trace and
substitution proof above before claiming enforcement.
