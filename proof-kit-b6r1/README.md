# B6/R1 VM proof kit (CONTRACT-B6-R1 revision 2.6 deltas applied, section 7; round 2 vs integrated commit c5799d9)

Prepared 2026-12-11 by an Opus agent; **aligned to the built code** the same day (second pass, see
"Assumption resolution" at the end). **Not run.** Only the two `-DryRun` modes were executed: they made no
VirtualBox, ssh or scp call. Contract read at 15:55:12 (r2.3), SHA-256
`3b6d7aec2bdfd54586c7ef266ebeddf62290b2ce4d1f050a193ab2c90e0c130e`. Code read (read-only `git show`):
`b6r1/a-layout-v2` 5b491b0, `b1/p1-sweep-preflight` 2613c27, `b1/codex-disabled` 0c860ff, `b6r1/d-enroll` e62e78f,
`b6r1/b-state-writer` a7ffec2. WP-C (`b6r1/c-client` f94f0ac, partial: no `state_client.py`/`safety_reader.py` yet) and
WP-E (not built) are **pending**: their items are marked `PENDING-WP-C` / `PENDING-WP-E` below. The pre-alignment kit is
kept at `D:\jarvis-work\b6r1\vmproof-v1-backup`. Re-check this kit when WP-C/WP-E land, when D-1 changes the enroll
script, or if the contract changes again.

## What this is

| File | Role |
|---|---|
| `Invoke-B6R1-CloneA.ps1` | Clone A `jarvis-b6r1-a-<yymmdd>`: 7.1 H1-H3, then 7.2 A0-A29. HALT stays asserted the whole time |
| `Invoke-B6R1-CloneB-V9.ps1` | Clone B `jarvis-b6r1-v9-<yymmdd>`: 7.3 V9-pre to V9-9. This is the only place HALT is removed (Owner Decision 50, Council CQ-4) |
| `lib\B6R1-Common.ps1` | Shared host functions. It keeps every safety property of `Invoke-CloneTests-Venv2.ps1`, see below |
| `guest\lib.sh` | Guest helpers. Records each command (command line, stdout, stderr, exit code) under `/var/log/b6r1proof`. Prints `VERDICT\|step\|status\|evidence` lines |
| `guest\g*.sh`, `guest\v9-*.sh` | Bash step-group scripts, one per contract step group, all under `set -euo pipefail` |
| `guest\proofclient.py` | Raw protocol probe (section 3). Prints reply bytes, every `SCM_CREDENTIALS` record and `SO_PEERCRED`. It is independent of the client under test |
| `guest\helpers.py`, `guest\hbstate.py` | Small probes: SafetyReader, sweep client, deny checks, ptrace, sys.path ownership, route payload, heartbeat snapshot |
| `D:\jarvis-work\pins\proof-wheels\*.whl` + `VERIFY.md` | CQ-11 wheels. 5 of 5 match lock `45430f1` |

### Safety properties (both drivers)

- **Forbidden VM names.** `jarvis-gateb`, `jarvis-gateb2` and `jarvis-cleanbase` are refused as clone names, and
  are refused for `startvm`, `modifyvm`, `controlvm` and `unregistervm`. Only three commands may name them:
  `clonevm jarvis-cleanbase --snapshot clean-base --options link`, `showvminfo` and `list`.
- **Mutating commands target this run's clone only.** `startvm`, `modifyvm`, `controlvm` and `unregistervm` are
  refused on any other VM name.
- **Clone names are checked.** Clone A must match `^jarvis-b6r1-a-\d{6}$`. Clone B must match
  `^jarvis-b6r1-v9-\d{6}$`, and the HP authorization record must contain that exact name and "Decision 50".
  The driver also checks the `showvminfo` name on the host, and the guest marker `/var/lib/b6r1-v9/CLONE_NAME`
  is re-checked before the release.
- **H1 precondition.** `jarvis-cleanbase` and `jarvis-gateb2` must both be `poweroff`. The pre and post state
  records follow the NTI pattern: the gateb2 record must be byte-identical, and the cleanbase diff goes to the
  reviewer.
- **Port and network.**
  - The port defaults to 2222, one run at a time. The driver refuses if the port is listening or another
    running VM forwards it.
  - Inherited NAT rules are deleted.
  - The new rule is `"<clone>,tcp,127.0.0.1,<port>,,22"`.
- **Host-side handling of native tools.**
  - All native output is captured through `cmd /c` redirection.
  - No string is piped into ssh, git or python.
  - Guest files are written LF with no BOM, and checked for CR and BOM.
  - The guest kit is sha256-verified on the guest (`/opt/b6r1proof`, root:root 0755/0644).
- **HALT on Clone A.**
  - A static lint refuses any Clone A kit line that would rm, mv, unlink, rename or truncate HALT.
  - Clone A refuses to include `v9-03-release.sh` or `v9-reassert.sh`.
  - Every Clone A step group ends with a check that HALT's identity and sha256 equal H0. H0 is recorded at the
    end of A1. Every write check is a non-mutating `test -w`.
- **HALT on Clone B.**
  - `v9-03-release.sh` sets an EXIT/HUP/INT/TERM trap that re-asserts HALT (`touch`, `chown root:root`,
    `chmod 0644`, `sync`) before it removes anything.
  - It refuses to start unless all of these hold: the marker matches, V9-2 GO-READY was recorded, HALT equals
    H0, RESTART_BLOCK equals R0, and the timer is not enabled.
  - Afterwards the controller re-checks HALT with `ls -ln` and runs `v9-reassert.sh` if HALT is missing.
- **Outputs and teardown.**
  - Enrollment stdout and stderr exist only on the controller (CQ-10). Steps A8, A9, A10, A13, A27-enroll and
    V9-0 run over ssh with `> X.out 2> X.err`. There is no `tee` and no on-guest copy.
  - Outputs are collected as one guest tar, and its sha256 is verified on the host. The host writes
    `SHA256SUMS.txt` for everything.
  - The clone is powered off and deleted. Clone A is deleted even after a failure, unless `-KeepClone` is given.
    Clone B is always deleted and has no keep option.

## How to run (lead, after the gates)

Run only when all of the following hold:
- the integrated commit exists and passed the integrated review (CQ-8, CQ-10);
- the HP authorization is recorded, and for Clone B it names the exact clone and Decision 50;
- the reviewed SHA-256 of `jarvis-safety-enroll` is known (Stage 5b Step 0);
- a custody sheet is filled;
- the open assumptions below have been resolved or accepted.

```powershell
# Dry runs (safe; touch no VM):
D:\jarvis-work\b6r1\vmproof\Invoke-B6R1-CloneA.ps1 -DryRun
D:\jarvis-work\b6r1\vmproof\Invoke-B6R1-CloneB-V9.ps1 -DryRun

# Clone A (HALT asserted throughout):
D:\jarvis-work\b6r1\vmproof\Invoke-B6R1-CloneA.ps1 -Commit c5799d941aa37ba01144e741fd4ec66652adcfd9 `
   -ReviewedEnrollSha256 1e9bc3c135dfe5d472326073d090c0972b476d500f8582309c708095c2e197b1 -CustodySheet <path> `
   -Authorization 'Owner Decision 47 HP-AUTH-<id>'
# Clone B (Decision 50), same commit, after Clone A:
D:\jarvis-work\b6r1\vmproof\Invoke-B6R1-CloneB-V9.ps1 -Commit c5799d941aa37ba01144e741fd4ec66652adcfd9 -CloneName jarvis-b6r1-v9-261212 `
   -ReviewedEnrollSha256 1e9bc3c135dfe5d472326073d090c0972b476d500f8582309c708095c2e197b1 -CustodySheet <path> -Authorization 'Owner Decision 50 HP-AUTH-B6R1-V9-261212'
```

**The custodian step needs a person.** After `prepare`, the driver writes `CUSTODIAN-INSTRUCTIONS.txt` in the run
folder and waits up to 60 minutes (`-CustodianWaitMinutes`). The custodian archives `prepare.out` off the machine,
then writes `custodian-confirmation.txt` containing the line `prepare.out sha256: <hash>` plus where it was
archived, who confirmed and the UTC date. That file's SHA-256 becomes `--custodian-confirmation-sha256`.

**Other options:**
- `-NoWheels` (Clone A): records A7 and A28 as NOT RUN.
- `-SkipA28`: skips the optional hermetic suite.
- `-Port`: sets a different free port.
- `-KeepClone` (Clone A only): keeps the clone for inspection.

**Outputs** go to `D:\jarvis-work\b6r1\vmproof\runs\<clone>-<utc>\out\`:
- `RESULTS.md` and `results.tsv` (every verdict);
- `runner.log`;
- `steps\NN-<label>.out/.err` (streamed guest output);
- `enroll\*.out/.err` (enrollment evidence, controller only);
- `b6r1-guest-logs.tar` and its `.sha256` (every guest command record, `verdicts.tsv`, H0, the boot journal);
- `protected-*-pre/post.txt`, `cleanbase-diff.txt`, `custodian-confirmation.txt`;
- `SHA256SUMS.txt`.

**Stop rule.** The driver stops at the first step group that exits non-zero. The remaining steps are recorded
NOT-RUN, then collection and deletion still happen. A FAIL in A7 means **STOP and revise the contract** (4.7
resolution rule; no weaker fallback).

## Step map (contract section 7 to script)

### Clone A (7.1, 7.2), in contract order (A20b and A20c run before A18)

| Contract | Driver label | Guest script / host action | Checks (status per line in RESULTS.md) |
|---|---|---|---|
| H1 | (pre) | host `showvminfo` ×2 | both poweroff; pre records |
| H2 | (pre) | host `clonevm ... --options link`, NAT, `startvm --type headless` | refuses forbidden names, reuse and a busy port |
| H3 | (pre) | host `git archive <commit> 01-CORE-ENGINE` (+ `units.tar`, `rootfiles.tar`, runbook, see A-04 / A-19) | guest `sha256sum` == host (app.tar, rootfiles.tar) |
| A0 | A0 | `g00-platform.sh` | suid_dumpable != 1; ptrace_scope >= 1 (STOP); SO_PEERPIDFD (STOP); venv; AppArmor recorded; openssl.cnf sha256 |
| A1 | A1 | `g01-stage2.sh` | Stage 2 blocks with 8.1(a)-(g); non-mutating PASS line; modes; records H0 |
| A2 | A2 | `g02-install.sh --wheels yes\|no` | app root-owned/go-w; venv 3.12 root-owned; wheels re-verified on the guest + `zipfile -e` to `/srv/jarvis/prooftools/site`; env == 8.2 |
| A3 | A3 | `g03-prehash.sh <enroll> <helper>` | both sha256 == reviewed |
| A4-A6 | A4-A6 | `g04-preenroll.sh` | A4 rc 1, binding False, blocker; A5 three refusals, nothing changed; A6 pid listed, nothing written |
| A7 | A7 | `g07-lr-suites.sh` | NOT RUN without WHEELS_OK; all pass, none skipped; no cache in the app tree |
| A8 | A8 | host-streamed `prepare`, then `g08-postenroll.sh prepared <sha>`, then the custodian wait | PREPARED; manifest sha equal; protocol 2 + reader_uid |
| A9 | A9 | host-streamed `commit` with a flipped intent, then `g08 no-installed` | exit 1; no INSTALLED |
| A10 | A10 | host-streamed `commit`, then `g08 enrolled` | exact ENROLLED last line |
| A11-A12 | A11-A12 | `g11-store.sh` | exact listing; Step 5 block PASS line; CQ-1 stat ok, read/list fail |
| A13 | A13 | `g08 snapshot`, three host-streamed reruns, `g08 snapshot/compare` | ALREADY ENROLLED / Pb exit 1 / VERIFIED; hashes unchanged |
| A14-A16 | A14-A16 | `g14-writer.sh` | 5c block; verify clean; socket modes; label, NNP, caps, uid/gid; state files 600; SO_PEERCRED [1,0]; one SCM_CREDENTIALS == MainPID |
| A17 | A17 | `g17-preflight.sh A17` | GO-READY shape (exact lines, one HALT blocker) |
| A20b/A20c | A20b-A20c | `g20bc-sweep-peers.sh` | unit peer `refused: HALTED`; shell `ERR_SWEEP_PEER`; heartbeat unchanged; (1)-(4) refusals; reset-failed; (5) sys.path ownership |
| A18 | A18 | `g18-units-halt.sh` | start fails, JARVIS-HALT-REFUSAL, status=3, inactive, not enabled |
| A19 | A19 | `g19-negatives.sh` | (a)-(f), (h), (i) as stated; (g) NOT RUN |
| A20-A21 | A20-A21 | `g20-f094.sh` | real unit status=3; confined sweep exit 2, role, workspace false, only the HALT blocker, no SWEEP_PASS; PING ok, workspace EROFS, data ok |
| A22 | A22 | `g22-stopverify.sh` | positive exit 0; negative exit 1 naming the survivor; H0 unchanged |
| A23 | A23 | `g23-tripwire.sh` | EACCES; JARVIS-TRIPWIRE-ALERT; dry run writes nothing; `--assume-halt-absent` alone exits 2 |
| A24 | A24 | `g24-autonomy.sh` | PROPOSE; ERR_AUTONOMY_RAISE; OBSERVE restored |
| A25-A27 | A25-A27 | `g25-status-trip.sh`, then host-streamed `verify` and `commit` | H0; sources [halt_file]; TRIPPED confirmed; four sources; `jarvis-peer:proof`; writer journal TRIP UNVERIFIED (F-ALIGN-3); enroll `verify` exit 4; `commit` re-run exit 1 `REFUSED: B0 writer/activation-route inventory:` naming `jarvis-state-writer.socket`, nothing written (Council N-1) |
| A28 | A28 | `g28-hermetic.sh` | counts recorded; NOT RUN without wheels |
| A29 | (teardown) | `g29-collect.sh` + host | guest tar sha256; poweroff; `unregistervm --delete`; list vms; gateb2 identical; cleanbase diff |

Recorded NOT-RUN by contract:
- HALT-absent refusal (D-T4 only);
- R1 with a protocol-1 manifest (C-T7 only);
- SWEEP_PASS HALT-during-pass and publication races (B-T13 and B-T27 only).

### Clone B (7.3)

| Contract | Script / action | Checks |
|---|---|---|
| V9-pre | host HP record + `showvminfo` name; `v9-00-marker.sh <name>` | exact name; marker written |
| V9-0 | H1-H3; `g00`, `g01`, `g02 --wheels no`, `g03`; host-streamed `prepare` + custodian; host-streamed `commit`; `g11 --a11-only`; `g14` (A14-A15, plus A16 as a harmless extra); `g08 snapshot v9r0` sets **R0** | as Clone A |
| V9-1 | `v9-01-units.sh` | verify clean; timer neither enabled nor active |
| V9-2 | `g17-preflight.sh V9-2` | GO-READY; writes the marker the release requires |
| V9-3 to V9-8 | `v9-03-release.sh <name> <R0>` (one script, one trap) | HALT removed; writer restarted; fresh MainPID; one cred record == new pid; `writer_latched false`; RESTART_BLOCK == R0; interlock UNVERIFIED. V9-4 GO. V9-5 `swept: true`, journal, heartbeat changed. V9-6 ERR_SWEEP_RATE, rows unchanged, ERR_SWEEP_PEER. V9-7 `dispatched false`, CODEX_DISABLED, LEDGER_LOOKUP null, no new audit row. V9-8 HALT re-asserted, GO-READY, sweep status=3, R0 |
| (after) | controller `ls -ln /etc/jarvis/HALT`; `v9-reassert.sh` if needed | HALT asserted |
| V9-9 | teardown, always deleted | as A29 |

## What stays UNVERIFIED (even after a passing run)

- **Restart-interlock service enforcement.** The interlock is not installed (CQ-4).
- **Proof scope.** The run proves one VirtualBox Ubuntu 24.04 clone at one commit. It does not prove the
  jarvis-kernel host or deployment authority. F-093 and F-094 stay OPEN, and the deployment STOPs, owner lift
  and Javed's checks remain.
- **Without verified wheels:** A7 and A28 are NOT RUN, and the SQLite sidecar mode/owner and the interruption
  (D-T23) checks stay UNVERIFIED (CQ-11).
- **Contract NOT-RUN items** listed above.
- **The writer-journal admission line format** (A-11) and the **heartbeat generation semantics** (A-08). These
  are recorded and need reviewer reading.
- **WSL2 `jarvis-kernel`** (7.4). The kit never targets it, and V9 never runs there. These stay UNVERIFIED until
  its own proof:
  - AppArmor presence and enforcement (if absent, record ABSENT; arming then needs a separately approved
    configuration, O-5);
  - `SO_PEERPIDFD` (kernel >= 6.5; if absent, no heartbeat ever and recovery stays disabled);
  - cgroup v2 `cgroup.events` (verify-stopped fails closed without it);
  - the `/dev/kmsg` to journald DENIED transport (tripwire degraded);
  - writer authentication (`SCM_CREDENTIALS` per reply, CQ-2) and pidfd `poll` liveness on the Microsoft kernel;
  - YAMA presence and `ptrace_scope` >= 1 (if absent: R1 preflight blocker, no GO);
  - SAME_AS_ROOT for `/etc/jarvis` and the identity self-bind for the store;
  - how the systemd version handles `AppArmorProfile=` when AppArmor is absent;
  - SQLite sidecar mode and owner.

  ENFORCED on WSL2 means only "against the `jarvis` uid inside the distro", because `wsl -u root` and
  Windows-side VHDX access bypass DAC. Only the read-only probes of 7.4 are allowed without further
  authorization. Any write-bearing step needs host-specific authorization, human execution and HALT asserted.

## Original assumptions (v1 text, kept for the record; superseded by "Assumption resolution" below)

v1 text: the contract did not specify these points. The resolution of each against the built code, and what is still
pending, is in the table at the end of this file.

| ID | Assumption | Where |
|---|---|---|
| A-01 | sudo on the clone uses `D:\jarvis-vm\access\vm-password-cleanbase.txt` fed to `sudo -S -k -p ''` (the NTI r3 pattern). The Venv2 runner used no sudo at all. The host key is checked against `known_hosts_cleanbase` (linked clones inherit cleanbase's key) with `StrictHostKeyChecking=yes` | lib `Invoke-Guest` |
| A-02 | The port defaults to 2222 (per the brief). The contract says "a free port". The NAT rule is named after the clone | lib |
| A-03 | Stage 2 means the `45430f1` runbook Stage 2 blocks with 8.1(a)-(g) applied by hand, including `/srv/jarvis/state` in the ACL list (8.1(e)). The integrated runbook's Stage 2 is extracted to `stage2-from-integrated-runbook.md` for a reviewer diff. The `sudo -l` reviews are only RECORDED (manual gate) | `g01` |
| A-04 | H3 archives only `01-CORE-ENGINE`, but A18 needs the root unit of record `deploy/systemd/jarvis-platform.service`. It is shipped as `units.tar` from the same commit, together with the runbook. Units go to `/etc/systemd/system` (runbook 9 and 9b); the writer and tripwire units go to `/usr/local/lib/systemd/system` (8.4) | lib, `g18`, `v9-01` |
| A-05 | `prepare` stdout contains a `PREPARED` line and the canonical INTENT as one line starting `{"event":"INTENT",`. `manifest_sha256` and `utc` are read from it. `intent_sha256` is computed as sha256(line + "\n") and cross-checked with any printed `intent_sha256` | drivers |
| A-06 | The custodian confirmation is a file handshake (see above). `--custody-sha256` = sha256 of `-CustodySheet`. `--authorization` comes from the parameter (safe character set) | drivers |
| A-07 | The client API is `core.state_client.StateClient()` with no arguments, plus `sweep_pass(report_sha256=...)`. The A20b transient unit also gets `EnvironmentFile=/etc/jarvis/jarvis.env` and `WorkingDirectory=/srv/jarvis/app` (the contract shows only `--uid/--gid`) | `helpers.py sweep_client`, `g20bc`, `v9-03` |
| A-08 | The heartbeat table, the "generation" column and the `_heartbeat_admissible` signature are not named. `hbstate.py` snapshots tables matching heartbeat/sweep/campaign (read as jarvis-state, umask 077). "Unchanged" and "changed" are checked by snapshot equality. Generation +1 and "within 5 s" need a reviewer reading. `_heartbeat_admissible` is called only if `HB_CALL` is supplied | `hbstate.py`, `g20bc`, `v9-03` |
| A-09 | The A7 suites print the sidecar presence and mode/owner and the D-T23 kill matrix (the kit runs `-rA` and keeps the full output) | `g07` |
| A-10 | The V9-7 payload is a guess: step `{"step_id":"v9-7-codex-disabled-probe","action":"codex_task","risk_tier":1,...}`, with the mission id from `core.identity.new_id(EntityType.MISSION)`. Both names are unverified. `LEDGER_LOOKUP` uses the step dict as `payload`. "No INTENT row" is checked as `AUDIT_READ_RECENT` identical before and after | `helpers.py route_payload`, `v9-03` |
| A-11 | Only the refusal journal format (3.5) is fixed. The writer's pidfd-admission and `SWEEP_PASS`-accepted line format is not, so those checks grep for `SWEEP_PASS` plus the unit name, or are RECORDED | `g20bc`, `v9-03` |
| A-12 | "systemd-analyze verify clean" means rc 0 and no stderr line naming a jarvis unit. Unrelated host-unit warnings are tolerated and recorded | `g14`, `v9-01` |
| A-13 | A19(d) says "16385-byte frame", but r2 raised the request cap to 196608 (3.1). The kit sends 196609 bytes (must be refused) and records what happens at 16385 | `g19` |
| A-14 | The A20 sweep JSON has `preflight.blockers` | `g20` |
| A-15 | `jarvis-verify-stopped <unit> <cgroup>` (8.8 form), executable by its git mode in the app tree | `g22` |
| A-16 | The tripwire `.service` (not the timer) is installed from the app tree to `/usr/local/lib/systemd/system` and started once. The A23 dry run is invoked directly from the app tree. The kit also runs `--assume-halt-absent` alone (must exit 2, N-2); HALT is present, so nothing can be created | `g23` |
| A-17 | "Allowlisted getattr lines produce no alert" is not synthesized. It is RECORDED for the reviewer | `g23` |
| A-18 | The safety DB table `safety_state` holds `updated_by` | `g25` |
| A-19 | The A28 "unprivileged user" is `jarvisadmin` without sudo, on a private copy of `app.tar` in `/var/tmp`. r11b: `rootfiles.tar` (same commit: `apps/`, `deploy/`, `02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md`, `.github/workflows/hermetic-tests.yml`) is extracted next to it, because tests read those from the repo root (e.g. `tests/platform/api/test_api_contract_p7.py` at collection; inventory in `RESULT-r11-a28.md`); `app.tar` itself is unchanged | `g28` |
| A-20 | A5 and A6 enrollment invocations run on the guest; they are not in 7's streaming list and are expected to refuse. A13 and A27 reruns are streamed | `g04`, drivers |
| A-21 | A15 and A16 use the raw `proofclient.py` (canonical framing from `core.safety_binding.canonical`) rather than `core.state_client`, so that reply credentials are shown independently. A26 and A27 use the real `SafetyReader`; `.sources` items expose `.value == "halt_file"` and the trip result exposes `.code` | `g14`, `g25` |
| A-22 | A2's Stage 3 follows the A2 cell (extract, `chown -R root:root`, `chmod -R go-w`, workspace, receipt), not the full runbook staged-swap block. `/var/lib/jarvis-interlock` is not created (r2.1 `-` prefix) | `g02` |
| A-23 | Stop policy: halt at the first failing step group. Clone A is deleted even after a failure unless `-KeepClone` is given. Clone B is always deleted | drivers |
| A-24 | `ExecStartPre` status 3 is read from `systemctl show -p ExecStartPre` (`status=3`) | `g18`, `g20`, `v9-03` |
| A-25 | The guest bash scripts have **not** been syntax-checked: Git Bash is barred and no Linux was started. The Python helpers were AST-parsed on the host only. Run `bash -n` on the first clone run, or review by eye | all |

Also for the lead:
- The contract changed twice while this kit was being written (r2 to r2.1 at 13:49). The kit follows r2.1:
  - wheels extracted with `zipfile` to `/srv/jarvis/prooftools/site`;
  - `-p no:cacheprovider`;
  - `-/var/lib/jarvis-interlock`;
  - `--collect` and `reset-failed`;
  - A20c(5).
- The A7 test files (`test_cp0708_enroll_linux.py`, `test_safety_layout_v2.py`, `test_state_writer_linux.py`,
  `test_r1_linux.py`) and the deploy files (`deploy/state/*`, `deploy/apparmor/jarvis-state`,
  `deploy/env/jarvis.env.template` per 8.2) do not exist at `45430f1`. The kit assumes the integrated commit
  carries them at the contract paths.

## Assumption resolution (alignment pass 2026-12-11, against the built code)

Status words: **RESOLVED** (checked against the cited code; kit updated where needed), **KEPT** (an operational
convention, not a code question; unchanged), **PENDING-WP-C** / **PENDING-WP-E** (the package is not built yet; the kit
follows the contract text), **OPEN-CONTRACT** (code and contract disagree; the lead decides). File:line citations are
`git show <branch>:01-CORE-ENGINE/<path>` line numbers.

| ID | Resolution | Evidence (branch commit, file:line) | Kit change |
|---|---|---|---|
| A-01 | KEPT. sudo via the password file and `sudo -S -k -p ''`; host key pinned with `known_hosts_cleanbase` | operational (NTI r3 pattern) | none |
| A-02 | KEPT. Port 2222, one run at a time; NAT rule named after the clone | operational | none |
| A-03 | PENDING-WP-E (the runbook Stage 2 is WP-E text; WP-E is not built). The kit uses the contract 8.1 text, with one forced deviation **D-K1**: the 8.1(a) fragment puts `! { ...; }` inside `[[ ]]`, which bash cannot parse (finding F-ALIGN-4). g01 runs the same predicate in valid bash and records `bash -n` of the verbatim fragment | contract 8.1(a) lines 1440-1443 | g01: D-K1 + `A1-contract-8.1a-parse` record |
| A-04 | PENDING-WP-E for the unit text. The paths are unchanged: platform unit from root `deploy/systemd/jarvis-platform.service` (contract 8.6); writer units from `deploy/state/` (built, b6r1/b-state-writer a7ffec2) | RESULT-B file list | none |
| A-05 | **RESOLVED (was wrong).** `prepare` prints `manifest_bytes=`, `manifest_sha256=`, `installation_id=`, `host_key=`, `utc=`, `intent=<canonical INTENT>`, `intent_sha256=`, then `PREPARED` and a `next:` block. There is no bare `{"event":"INTENT",...}` line, so the v1 parser would have thrown on a real run (F-ALIGN-1). Hashes are sha256(JSON + LF), because `canonical()` appends LF. `commit` prints an evidence JSON line, then `ENROLLED installation_id=... protocol=2 epoch=1 state=ACTIVE/ARMED witness=ARMED halted_by=HALT restart_block=PRESENT`, plus `ALREADY ENROLLED (verified)` on a re-run. `verify` prints the evidence line, then `VERIFIED`. Refusals are `REFUSED: ...` (exit 1), `NOT ENROLLED (...)` (1), `USAGE: ...` (2), `INTERRUPTED at step N; state Sx` (3, detail on stderr) and `STOP: ...` (4). The root check runs first: `REFUSED: must run as root`. Pb: `REFUSED: manifest exists (state Pb); ...` | d-enroll e62e78f `deploy/cp0708/jarvis-safety-enroll`:106-149, 195-201, 1231, 1246-1252, 1273-1280, 1576-1580, 1631-1632, 1709-1716; a-layout-v2 `core/safety_binding.py`:61-62 | `Get-PrepareFacts` moved to `lib\B6R1-Common.ps1` and rewritten. It requires each `key=` line exactly once, an exact `PREPARED`, and sha256(manifest_bytes+LF) == manifest_sha256 and sha256(intent+LF) == intent_sha256. It checks that the intent equals the canonical INTENT rebuilt from the printed fields, and that the manifest is protocol 2 with reader_uid. Host unit check: synthetic sample PASS, tampered utc refused |
| A-06 | KEPT (custodian file handshake). Flags confirmed: `--custody-sha256`, `--continuous-custody-confirmed`, `--no-prior-install`, `--custodian-confirmation-sha256`, `--authorization`. Hex values must be 64 lowercase; no option may be repeated | enroll :1666-1685, :1648-1651 | none |
| A-07 | **RESOLVED (round 2, K-2).** `StateClient.from_environment().sweep_pass(report_sha256=...)`: the manifest supplies the writer uid. The no-argument `StateClient()` leaves `daemon_uid` None and refuses `SOCKET_PATH` before sending. The raw shell probes stay as extra evidence | c5799d9 `core/state_client.py`:410-418, 469 | helpers.py `sweep_client` (also prints its pid/uid for the journal checks) |
| A-08 | **RESOLVED.** The heartbeat is the row `resource_state['recovery_sweep_heartbeat']` in `<JARVIS_STATE>/jarvis_recovery_claims.db`. Columns are `state`, `state_payload` (`{"last_swept_at": <writer clock>}`), `generation` and `updated_at`. The first write creates generation **0**; later writes are a CAS to +1 (F-ALIGN-5). Admissibility is `_heartbeat_admissible(now, row)` on `row.payload` | b-state-writer `core/state_writer.py`:71-74, 113-142, 824-878; `infrastructure/persistent_guards.py`:131, 137, 481-496, 499-512; `core/campaign_state.py`:80-86, 149-194 | hbstate.py rewritten (exact row, read-only, real `_heartbeat_admissible`). V9-5 checks the generation (fresh → 0, else +1), `last_swept_at` within the pass window ±5 s, and admissible true. A20b and V9-6 compare only the heartbeat row |
| A-09 | RESOLVED. `test_sidecar_facts_after_wal_switch` prints its facts under `-s`. The r2.2 A7 command has `-s` and the kit now adds it | d-enroll `tests/test_cp0708_enroll_linux.py`:239; contract 7.2 A7 | g07: `-s`, versions record, sidecar excerpt |
| A-10 | **RESOLVED.** `new_id(EntityType.MISSION)` exists. The stdin payload keys are `mission_id`/`index`/`total_steps`/`step`/`approval`/`dispatcher`/`recovery`. Any step without `service` is refused with `"dispatched": false, "refused": "CODEX_DISABLED"` (exit 2). `LEDGER_LOOKUP` now uses MissionRunner's own key, `step_id_for` + `step_payload` | codex-disabled 0c860ff `core/identity.py`:63-64, 92; `core/route_entrypoint.py`:69-97, 330, 539-542, 635-717; `core/f108_supervision.py`:290; `core/mission_runner.py`:564-585, 1236-1238 | helpers.py `ledger_args`; v9-03 V9-7 uses it | **Round 2 (K-3):** in R1, `python -m core.route_entrypoint` returns `"refused": "F108_NOT_AVAILABLE_IN_R1"` (`code` the same, dispatched false), because `supervise()` refuses R1 before the Codex-disabled check (c5799d9 `core/f108_supervision.py`:285-293, contract 5.2, C-T15). V9-7 now expects that; contract 7.3 V9-7 needs the matching amendment.
| A-11 | **RESOLVED (round 2, K-4; round-1 "negative" result superseded).** The writer now journals `STATE-WRITER-TRIP peer_uid=<u> peer_pid=<p> code=<C> epoch=<n/-> correlation_id=<32hex/-> reason_len=<n> reason_sha256=<64hex>` once per accepted TRIP, and `STATE-WRITER-SWEEP peer_uid=<u> peer_pid=<p> cgroup=0::/system.slice/jarvis-reconciliation-sweep.service swept=<true/false> refused=<R/-> heartbeat_at=<repr float/->` once per admitted SWEEP_PASS. Refused requests still write only `STATE-WRITER-REFUSAL ...` | c5799d9 `core/state_writer.py`:731-744, 902-917; RESULT-B "Journal formats" (WP-B 33f5bf2, stack 01bdddb) | A20b-journal-admission (exactly one SWEEP line, full match for the unit-peer pid, swept=false refused=HALTED) + A20b-journal-shell (no SWEEP line for shell pids, full-match REFUSAL ERR_SWEEP_PEER); V9-5-journal (full match with the sweep ExecMainPID, swept=true refused=-, heartbeat_at == stored last_swept_at); A27-journal (exactly one full-match TRIP line, peer_uid jarvis, code TRIPPED, reason_len 8, sha256("vm proof")). All are real checks on `journalctl -o cat` (lib.sh `wj_since`); the substitute checks stay as extras |
| A-12 | KEPT ("verify clean" = rc 0 and no stderr line naming a jarvis unit) | systemd behaviour | none |
| A-13 | RESOLVED. The request cap is 196608 bytes; a 196609-byte frame must be refused. The 16385-byte frame is inside the cap and is non-canonical because of padding (ERR_MALFORMED expected; recorded) | b-state-writer `core/state_protocol.py`:43-44 | none |
| A-14 | RESOLVED. The sweep prints `{"preflight": <report>, "swept": false}` and exits 2 when the preflight refuses. The report holds `role`, `blockers` and `checks.workspace_writable` | p1 2613c27 `core/reconciliation_sweep.py`:145, 196-208; `core/bootstrap.py`:356, 429-449 | g20: exact jget checks for role, `checks.workspace_writable` and swept |
| A-15 | PENDING-WP-E (`jarvis-verify-stopped` is not built) | contract 8.8 | none |
| A-16 | PENDING-WP-E (tripwire script and unit not built) | contract 8.4 | none |
| A-17 | KEPT (allowlisted-getattr no-alert stays RECORDED) | n/a | none |
| A-18 | RESOLVED. Table `safety_state(key, value, updated_at, updated_by)`. The writer trips with `by="jarvis-peer:"+by` | a-layout-v2 `core/safety.py`:30-34, 149-159; b-state-writer `core/state_writer.py`:658-665 | comment only |
| A-19 | KEPT (jarvisadmin without sudo, on a private copy; it also runs the non-root L tests that skip as root in A7) | n/a | none |
| A-20 | RESOLVED (A27 re-runs per Council N-1: verify 4, commit 1 with the B0 prefix naming the socket). A5 and A6 refusals come from `_require_root` (first, before argument parsing) and from the C8 B0 inventory. The B0 finding text names the pid (`process <pid>: ...`) | enroll :195-201, 532-572, 749-760 | none |
| A-21 | **RESOLVED (round 2, K-1).** A26/A27 use `core.safety_reader.switch_for_environment()`, which in R1 builds `SafetyReader(StateClient.from_environment(), ..., _defer_status=True)`, so construction does not latch and A26 sees `["halt_file"]`. `SafetyReader(StateClient.from_environment())` is not used (it latches at construction). Raw framing as before | c5799d9 `core/safety_reader.py`:411-430 | helpers.py `reader` (both status calls) |
| A-22 | KEPT (A2 cell Stage 3); the env template is PENDING-WP-E (`deploy/env/jarvis.env.template` not built). WP-D needs exactly `JARVIS_DATA=/srv/jarvis/data` and `JARVIS_STATE=/srv/jarvis/state` as the only active lines naming those keys, in a root:root 0644 file | RESULT-D notes 4-5; enroll `_check_env` | g02: `A2-env-enroll-compat`, `A2-env-mode` |
| A-23 | KEPT (stop at the first failing group; Clone A deleted unless `-KeepClone`; Clone B always deleted) | n/a | none |
| A-24 | KEPT (`systemctl show -p ExecStartPre` contains `status=3`); systemd output, confirm on the first run | n/a | none |
| A-25 | Done by reading (no bash on this host). Every guest script was read for syntax. One real parse error was found, in the **contract** fragment 8.1(a) (D-K1 above). The kit's own scripts showed no syntax problem. Python helpers AST-parse OK on the host. `bash -n` still runs on the first clone run for the recorded 8.1(a) fragment | this pass | see A-03 |

### Findings from the alignment pass (for the lead)

- **F-ALIGN-1 (fixed in kit).** The v1 drivers expected a bare INTENT JSON line. Real `prepare` prints `intent=<JSON>`, so the v1 Clone A and Clone B runs would have stopped at A8 with an exception.
- **F-ALIGN-2 (RESOLVED by Council `COUNCIL-b6r1-verify-a27-r1-RULING.md` N-1, which amends 7.2 A27).** WP-D runs C8 (B0) before state detection (`jarvis-safety-enroll`:749-760). A27 now expects: `enroll verify` exits 4; the identical `commit` re-run, with the writer socket still active, exits **1** with the prefix `REFUSED: B0 writer/activation-route inventory:` and names `jarvis-state-writer.socket` (finding `unit jarvis-state-writer.socket: ActiveState=...`, :591-592); nothing is written. The driver checks all three, records any `process <pid>:` findings (the writer PID when present) as `A27-enroll-commit-pid`, and proves "nothing written" by g08 snapshots `a27pre`/`a27post` taken around the two re-runs (residual risk: an idle-writer WAL checkpoint in that window would also change the DB hash; read the compare together with the writer journal).
- **F-ALIGN-3 (CLOSED in round 2: WP-B 33f5bf2 adds the TRIP/SWEEP journal lines; the kit checks them, see A-11).** Round-1 text: The writer journals no accepted SWEEP_PASS, pidfd admission or TRIP. So these contract clauses cannot be shown: A20b "journal shows the pidfd admission", V9-5 "writer journal: SWEEP_PASS accepted from uid jarvis, cgroup ...", and A27 "writer journal TRIP from uid jarvis". The kit records them **UNVERIFIED** with substitute evidence. The fix is a contract amendment or a WP-B log line (WP-B is protected code; not changed here).
- **F-ALIGN-4 (contract defect; kit deviation D-K1).** The 8.1(a) replacement fragment is not valid inside `[[ ]]`. WP-E must not paste it verbatim. The kit uses an equivalent form and records `bash -n` of the verbatim fragment on the clone.
- **F-ALIGN-5 (wording).** V9-5 says "heartbeat generation +1", but on a fresh Clone B the first pass creates the row with generation 0. The kit accepts a fresh row → 0, or an existing row → +1.
- **F-ALIGN-6 (wording).** A7 "all pass" cannot mean "none skipped" as root: non-root L tests and clone-only tests skip by design. The kit now fails A7 on any failure or error, and requires these to be **PASSED**: D-T17, D-T22, `test_sidecar_facts_after_wal_switch`, `test_real_enrollment_verify_and_access`, D-T23 (all cases), the hot-journal case, B-T5 and B-T24. Skips are listed in `A7-skipped.txt`. `tests/test_r1_linux.py` (WP-C) is not built yet, so A7 fails until it exists (PENDING-WP-C).
- **F-ALIGN-7 (CONFIRMED in round 2, K-3; kit expects F108_NOT_AVAILABLE_IN_R1; contract 7.3 V9-7 amendment needed).** Round-1 text: V9-7 needs `CODEX_DISABLED`. WP-C adds `F108_NOT_AVAILABLE_IN_R1` in `f108_supervision.supervise`, which `route_entrypoint.main` calls first (`route_entrypoint.py`:646-648). If WP-C puts that refusal before X's CODEX_DISABLED check (`f108_supervision.py`:286-292), V9-7 gets `F108_NOT_AVAILABLE_IN_R1` instead. The order must be fixed in WP-C or in the contract.
- **F-ALIGN-8 (SETTLED in round 2: C-T30 pins the doubled form the kit expects).** Round-1 text: A17 and A20 expect the doubled HALT detail `halt file present: /etc/jarvis/HALT; halt file present: /etc/jarvis/HALT`, but C-T8 says the HALT-only detail is the single phrase. The kit follows A17 and A20 (exact text). Recheck when SafetyReader exists.
- **D-1 / N-3 note.** WP-D is still at e62e78f; the N-3 relabel to r2.3 will change the enroll script's LF SHA-256. `-ReviewedEnrollSha256` stays a required parameter (no default) on both drivers. Contract r2.2 (D-1) adds a kill point between the WAL pragma and the schema read. If the enroll script changes, `-ReviewedEnrollSha256` changes with it (the kit takes it from the review record, never from RESULT-D).

### Safety properties re-checked after the edits

- Forbidden VM names and clone-name patterns are unchanged.
- HALT on Clone A: the static lint passed on all 24 kit files (dry run), and Clone A still refuses `v9-03-release.sh` and `v9-reassert.sh`.
- HALT on Clone B: it is removed only by `v9-03-release.sh`, after its EXIT/HUP/INT/TERM trap is set. The controller re-check and `v9-reassert.sh` are unchanged.
- The HP record check is now stricter. The record must sit in `vmproof\hp-records\` (the default is `HP-AUTH-B6R1-V9-261212.txt`). It must start with its `HP-AUTH-B6R1-V9-<yymmdd>` id line, name the exact clone as a whole word, cite Decision 50, and carry the owner `Approved:` line.
  - A real run therefore needs `-CloneName jarvis-b6r1-v9-261212`.
  - The default name (today's date) is refused.
- The custodian wait is unchanged.

### Round 2 (REVIEW-INTEGRATED, commit c5799d9 = b6r1/integration)

- K-1, K-2, K-3, K-4 applied (rows A-07, A-10, A-11, A-21). WP-C and WP-E are now built in the integrated commit, so the PENDING-WP-C / PENDING-WP-E marks above are historical; the kit was checked against c5799d9 only for the four review items.
- A7 (g07) now also runs `tests/test_codex_disabled.py` as root; `test_x_t1_disabled_preflight_real_systemctl_binding_linux` (X-T1-linux) must be PASSED (REVIEW-INTEGRATED R-2).
- Run commands above use the integrated commit and the reviewed enroll hash given by the lead (`-ReviewedEnrollSha256` stays a required parameter, no default).
- Changed files were backed up first to `D:\jarvis-work\b6r1\vmproof-r1-backup`.

## r12 (2026-12-12): interlock v2 (COUNCIL-b6r1-interlock-v2-r1 Condition 6)

Full map, hashes, blockers: `D:\jarvis-work\b6r1\RESULT-interlock-kit.md`.

- New guest files: `il-lib.sh` (cursor-bounded journal windows, bounded waits, judge wrapper, runbook-verbatim Stage 9i
  install and Stage 12 uninstall, proof-only probe drop-in and fixtures), `ilj.py` (judge over `journalctl -o json`),
  `ilfix.py` (proof-only record fixtures), `probe_daemon.py` (inert probe), `g27i-interlock.sh` (A27i-0..9 and the
  diag `D-IL-*` steps), `v9-01i-interlock.sh` (V9-1 platform unit + Stage 9i). Changed: `v9-03-release.sh`
  (V9-3-interlock replaces the UNVERIFIED line; V9-8 adds the status-3 refusal).
- Clone A: A27i-0..A27i-9 after the A27 block, before A28 (reboot/reset via `Restart-ProofClone`). Clone B: V9-1i
  after V9-1. Diag: `-InterlockRehearsal` runs only the new steps (plus enrollment, A14-A16 and A18 prerequisites).
- All three drivers take `-ReviewedInterlockSums <review record>` (required for real runs; checked against the
  commit's blobs on the host before any clone exists).
- BLOCKER B-1: with HALT held, `jarvis-death-check` refuses every admission (status 3) before it reads the record, so
  the admission-dependent A27i rows report `FAIL BLOCKED-UNDER-HALT` until a reviewed resolution exists.
- Live test of the new shell on a throwaway clone: `D:\jarvis-work\scripts\Test-InterlockKit-1212.ps1` (director runs).

## r13 (2026-12-12): COUNCIL-b6r1-interlock-v2-r2 kit side

See `D:\jarvis-work\b6r1\RESULT-interlock-kit.md` section r2. New: admission-only fixture (hash-pinned, Clone A / diag only), Condition 2 inventory, stop-order proof (gd-stoporder.sh), alert-sandbox integration (gd-alertctx.sh, g07i ti), Linux gates (g07i lr/l; Clone A step A7i), A27i-6c two interruption cases (strace harness), A27i-8d overlap. B-1 resolved by r2 Condition 4.
