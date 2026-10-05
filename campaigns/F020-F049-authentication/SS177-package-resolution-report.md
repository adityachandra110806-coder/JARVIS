# SS177 Package Resolution Report

**Corrected per Council ruling SS179** (`HANDOVER.md`), which reviewed this report and the
committed experiment scripts/logs directly and found several evidence-classification
overclaims. This revision downgrades every classification SS179 identified as
unsupported, and adds the specific corrections SS179 required. Nothing below asserts a
classification stronger than SS179 accepted. The original prose describing what each
experiment *attempted* is preserved; only the evidence-status classifications and any
factually incorrect claims are corrected, each marked inline.

Prepared per Council ruling SS177, which ended the document-wide
design-correction/Council-source-check cycle after SS176's third consecutive round of
real findings, split the remaining work into four bounded packages, and — for the first
time in this campaign — authorized narrow experimental code in a disposable, isolated
Linux environment to settle disputed low-level mechanisms.

**Environment used**: a pre-existing WSL2 Ubuntu instance on the operator's own
development machine (not the JARVIS host, not connected to any JARVIS deployment or
real state). Confirmed disposable and isolated before use. Real, installed software
used for genuine experiments: polkitd 127-2ubuntu1 (well above the 124 version the
design cites), a real system D-Bus, systemd 259, cgroup v2 with `nsdelegate`, Python
3.14 with PyGObject (`gi.repository.Gio`/`GLib`), and SQLite 3.46.1. All cgroup and
D-Bus experiments ran **fully unprivileged** (no sudo/root used anywhere) except the
polkit agent-registration experiment, which used only a synthetic Subject (the
experiment script's own PID) against the test instance's own polkitd — no policy was
installed, no host configuration changed, no real JARVIS state touched. The five
experiment scripts and their output logs are committed alongside this report in
`campaigns/F020-F049-authentication/experiments-SS177/`.

**Evidence-provenance correction (Council ruling SS179):** the four `.log` files in that
directory are manually-authored transcriptions of the actual terminal output, not
redirected/piped verbatim captures. Each log now carries a provenance note added per
SS179's instruction, disclosing exactly how it differs from a byte-exact transcript
(reformatting, an outdated script filename reference, or omitted passages, as
applicable). SS179 did not dispute the underlying recorded values, error text, or
timings on this basis — only their status as complete transcripts, now corrected.

Per Council's cap: **one candidate per package** is presented here. Per SS179, no
further experimental execution has been performed or is authorized without fresh,
specific Council authorization naming the unresolved property and a genuinely
discriminating oracle first.

---

## Package 1: Finding 1 — peer-to-polkit transport

**Required result (Council's own words):** "One concrete descriptor-bearing message
construction, including FD-list index conversion, trusted UID, ownership, liveness,
cleanup and cancellation connection. Demonstrate ordinary success and the specified
refusal cases, including local FD number differing from list index."

**Council ruling SS179 on this package**: *"ACCEPT under option (a) for FD-list index
construction, authorizing focused review of its integration specification; HOLD under
option (c) for the remaining transport protocol."*

### What the experiment actually did (corrected description)

`pkg1_fd_transport_experiment.py` creates a real socketpair and two peer
`GDBusConnection`s, appends an **ordinary file** (a temp file, standing in for a pidfd)
to a `Gio.UnixFDList`, attaches that list to a message, and sends the *returned index*
in a generic `(hi)`-typed message body. The receiver retrieves the descriptor via that
index and asserts matching `fstat()` device/inode.

**Correction (Council ruling SS179): this experiment did NOT construct a polkit
Subject, acquire a real pidfd, supply a UID to any polkit object, or call
`CheckAuthorization`.** An earlier version of this report stated the experiment "used a
synthetic UID for the Subject constructor" — this is factually incorrect and is
withdrawn: no Subject was constructed at all. The experiment is narrowly scoped to the
FD-list transport primitive in isolation, not the polkit integration built on top of it.

**Correction (Council ruling SS179): the "negative case" is a receiver-side lookup
using the separately-transmitted raw local fd number, not a second, malformed request
actually sent to polkit.** The experiment demonstrates what a receiver would recover if
it mistakenly used the raw number as an index (`-1`, a wrong/invalid slot) — it does not
send that malformed value to a real service and observe a live refusal.

### Claim-to-evidence record

| Element | Content | Status |
|---|---|---|
| Required property | The receiving side must recover a working, correctly-identified descriptor from the transported handle, using the mechanism a real Subject/`CheckAuthorization` call would need. | — |
| Exact mechanism | `Gio.UnixFDList.append(local_fd)` returns an index distinct from the local fd number; that index, placed in an `'h'`-typed GVariant field and sent alongside a `GUnixFDList` attached to the same D-Bus message, is recovered on the receiving side via `message.get_unix_fd_list()` + `fd_list.get(index)`. | **Experimentally observed**, for the raw FD-list transport primitive only — not for its use inside an actual polkit Subject/`CheckAuthorization` construction, which was not exercised. |
| Primary source | Council ruling SS176 (citing `polkitsubject.c`'s real serialization/deserialization code) for the *problem statement*; this experiment for the *isolated transport mechanism*. | Combined |
| Version dependency | GLib/GDBus's `GUnixFDList` mechanism is long-stable; no new version risk beyond polkit ≥124 already named for the (still-unexercised) polkit-integration half. | Source-checked |
| Assumptions | A hand-built `GDBusConnection` call is used, not `polkit_authority_check_authorization()`'s convenience wrapper (confirmed necessary by SS173's own source-check) — **this experiment did not itself exercise that hand-built call against real polkitd; it used a synthetic peer-to-peer connection only.** | Source-checked (SS173) for the necessity claim; **not exercised** by this experiment for the actual polkit-facing call. |
| Failure behavior | **Correction (SS179): retaining descriptors throughout a successful run does not establish the proposed close-timing rule, nor that any send failure implies no request was sent.** The script does not exercise failure injection (a mid-send disconnect, a premature close) and does not explicitly demonstrate cleanup of the receiver-side descriptor or the temp file. | **Unresolved / not exercised** — withdrawn from any "observed" claim. |
| Test oracle | The transported-index-vs-raw-fd-number distinction, and correct recovery via `fstat()` device/inode matching. | Experimentally observed, for that narrow claim only. |
| Evidence status | **Experimentally observed, narrowly**: the FD-list index-vs-raw-number distinction and correct recovery of a duplicated descriptor, via a real `GDBusConnection` pair and real `GUnixFDList`/SCM_RIGHTS transport. **Correction (Council ruling SS181): this is NOT a cross-process observation** — the sender and receiver are two threads inside a single Python process (a `threading.Thread` runs the receiver), each with its own `GDBusConnection` over a real socketpair. The real socket/GDBus/descriptor-transport mechanism is still genuinely exercised (SCM_RIGHTS transport is a kernel-level, connection-based mechanism, not something that requires separate processes to be real) — only the "cross-process" characterization is withdrawn, not the underlying observation. **Not observed**: Subject construction, UID handling, pidfd acquisition/liveness, `CheckAuthorization` integration, ownership/cleanup contract, or cancellation transport — none of these were exercised by this script. | — |

### Requirement-by-requirement disposition (per Council ruling SS179)

| Requirement (Council, SS176/SS177/SS179) | Disposition |
|---|---|
| FD-list index conversion | **Satisfied (accepted by Council, SS179)** — experimentally observed for the isolated transport primitive. |
| Actual Subject/message construction (placing the index into a real `polkit_unix_process_new_pidfd()`-built Subject and a real `CheckAuthorization` call body) | **Unresolved** — not exercised; the script builds a generic `(hi)` body, not a real polkit Subject. A reviewable integration specification is required, per SS179, showing the actual construction rather than treating this step as demonstrated. |
| Trusted UID input | **Unresolved** — no UID was supplied to any polkit object in this experiment; the design still needs to specify which UID value is trusted input (peer-credential-derived, per §2.1) and where it's enforced. |
| Descriptor ownership through construction/marshalling/completion | **Unresolved** — SS179 explicitly rejected inferring the close-timing rule from a single successful run; this is unexercised, security-relevant, and not merely editorial. |
| Actual liveness checks | **Unresolved** — this experiment used an ordinary open file, not a real pidfd against a real/dead process. |
| Error cleanup | **Unresolved** — not exercised under simulated failure. |
| Connection-scoped cancellation | **Unresolved** — `CancelCheckAuthorization`'s own transport was not tested; out of this experiment's scope. |
| Supported deployment conditions | **Confirmed**: polkit 127 (above the cited 124 minimum) is present in the test environment — though this experiment did not itself call into polkit, so this confirms only that the *environment* supports the eventual integration, not that the integration itself was exercised. |

**Package 1 status (per Council ruling SS179): the FD-list index-vs-raw-number transport primitive is accepted as experimentally settled — a genuine, real defect avoided, and worth preserving.** Everything connecting that primitive to an actual polkit Subject/`CheckAuthorization` construction — UID input, ownership/cleanup, liveness, cancellation — remains unresolved and is authorized for a focused, reviewable specification, not further experimentation at this time.

---

## Package 2: Finding 3 — identity and trusted registration

**Required result:** "One explicit acquisition/comparison mechanism and
registration-validity protocol connecting the daemon instance, trusted agent and current
polkit instance. Include invalidation, outstanding attempts, restoration, runtime
credentials and protected presentation."

**Council ruling SS179 on this package**: *"ACCEPT under option (a) for the observed
duplicate-registration rejection, authorizing focused identity/registration protocol
review; HOLD under option (c) for identity comparison, trusted registration validity,
and presentation."*

### What the experiment actually did

`pkg3_polkit_registration_experiment.py` uses the real system bus to register a
`unix-process` Subject containing its own PID and real start-time. It then registers the
identical Subject at a different object path, through the **same bus connection**. The
second call is rejected with the real, exact error text: *"An authentication agent
already exists for the given subject."*

**This is not a complete competing-agent security demonstration** (Council ruling
SS179): there is no independent competing caller (both registration attempts came from
the same connection/process), no pidfd-based identity comparison, no working
authentication-agent endpoint, no authentication exchange, and no restart/disconnect
sequence. The first "agent" is explicitly fake and unreachable.

### Claim-to-evidence record

| Element | Content | Status |
|---|---|---|
| Required property | Polkit must refuse a second registration attempt for the same Subject once a registration exists. | — |
| Exact mechanism | `RegisterAuthenticationAgent(subject, locale, object_path)`, real D-Bus method on `org.freedesktop.PolicyKit1.Authority`. | **Experimentally observed**, for this specific same-connection, same-process test sequence. |
| Primary source | Council ruling SS176, citing `polkitbackend/polkitbackendinteractiveauthority.c`, for the claim; this experiment for direct confirmation against a real, running daemon. | Combined |
| Failure behavior | Real rejection with real error text, quoted above. | Experimentally observed, for this test sequence. |
| **Correction (Council ruling SS179)**: cross-package contribution | An earlier version of this report stated Package 1's experiment "confirms the pidfd/FD-list transport mechanism works" as a contribution to "identity acquisition/comparison" for this package. **Withdrawn**: transporting an ordinary file descriptor does not demonstrate pidfd-based identity comparison; Package 1 tested a different, narrower primitive and does not establish anything about identity comparison specifically. | Corrected |
| **Correction (Council ruling SS179)**: registration privilege claim | An earlier version of this report concluded "registration does not require root" from this experiment succeeding as an ordinary user. **Withdrawn**: the script does not record the UID it ran as, so this conclusion is not independently supported by the committed execution record. Council explicitly declined to infer execution credentials from the mere absence of `sudo` in the script text. No change to any runtime-credential or installation-trust claim is authorized on this basis. | Corrected — reclassified as **unresolved**, not as an informed partial result. |
| Evidence status | **Experimentally observed, narrowly**: duplicate-Subject registration rejection, for one same-connection test sequence against a real polkitd. **Not observed**: identity comparison (pidfd-based or otherwise), the registration-validity lifecycle, agent runtime credentials, or protected presentation. | — |

### Requirement-by-requirement disposition (per Council ruling SS179)

| Requirement (Council, SS176/SS177/SS179) | Disposition |
|---|---|
| Duplicate-Subject registration rejection | **Satisfied (accepted by Council, SS179)** — for the tested same-connection sequence. |
| One explicit identity acquisition/comparison mechanism | **Unresolved** — not exercised; registration rejection is an adjacent, different primitive from an actual identity-comparison mechanism, and cannot substitute for the controller's own still-required admission identity check. |
| Registration-validity protocol (invalidation, restoration, across daemon/agent/polkit restarts) | **Unresolved** — not exercised. |
| Outstanding attempts during invalidation | **Unresolved** — not exercised. |
| Agent runtime credentials / registration privileges | **Unresolved** — the earlier "non-root" claim is withdrawn per the correction above; no conclusion is drawn either way from this experiment. |
| Protected presentation | **Unresolved** — out of scope for a registration-API-level experiment. |

**Package 2 status (per Council ruling SS179): the single, narrow duplicate-registration-rejection property is accepted as experimentally confirmed against a real, running polkitd for the tested sequence — genuinely useful, since it is a real property finding-3's fix can build on.** It does not by itself establish identity comparison, registration validity across restarts, or a functioning trust chain — all of which remain unresolved and are authorized for a focused, reviewable protocol specification.

---

## Package 3: Findings 2+4 — transaction and attempt lifecycle

**Required result:** "One coherent transaction algorithm and one complete
attempt-state/resource-lifetime contract. Preserve repaired cancellation targeting and
expiry semantics; complete error, disconnect, acknowledgment, retention and cleanup
behavior."

**Council ruling SS179 on this package**: *"ACCEPT under option (a) for the
demonstrated locking and rollback behavior, authorizing focused transaction/lifecycle
specification review; HOLD under option (c) for the complete deadline and attempt-state
contracts."*

### What the experiments actually did

The main SQLite script creates a real DELETE-journal database and coordinates a reader
subprocess through a readiness file after its `SELECT`. The writer's `BEGIN EXCLUSIVE`
fails after ~204 ms against a 200 ms `busy_timeout` while a concurrent reader holds a
real `SHARED` lock; a contrasting `BEGIN IMMEDIATE` against the identical setup succeeds
immediately. This demonstrates `BEGIN EXCLUSIVE` encountering contention that `BEGIN
IMMEDIATE` does not, at `BEGIN` time.

A separate, follow-up script genuinely forces a `COMMIT`-time `SQLITE_BUSY`: a reader
holds a shared lock, the writer performs **`BEGIN IMMEDIATE`** and `UPDATE`, and
`COMMIT` raises `OperationalError('database is locked')`. The script asserts the
transaction remains open (`in_transaction=True`), explicitly rolls back, confirms it is
closed, and performs a subsequent successful write.

### Corrections (Council ruling SS179)

**The "C2" sub-test's classification is withdrawn.** An earlier version of this report
classified "busy_timeout is a per-call, not cumulative, budget" as experimentally
observed. Council found the test's own code comments describe a planned second blocking
operation on a fresh connection — intended to prove the per-call claim — that the actual
code never implements. The test measures one blocked `BEGIN EXCLUSIVE`, sleeps, starts
an unrelated second reader, and commits; it does not perform the comparison it was
designed to demonstrate. **This specific claim reverts to source-supported (per
SQLite's own documented `busy_timeout` semantics), not experimentally observed.**

**The forced-`SQLITE_BUSY` experiment used `BEGIN IMMEDIATE`, not the proposed `BEGIN
EXCLUSIVE` algorithm.** It genuinely validates the required cleanup behavior (explicit
`ROLLBACK` needed after a busy `COMMIT`) — that finding stands — but it does not
validate a reader-contention failure occurring *after* the proposed algorithm's own
`BEGIN EXCLUSIVE` has already acquired its exclusive lock, which is a narrower, not-yet
directly-tested scenario.

**C4 (the `CLOCK_MONOTONIC` sleep measurement) does not manipulate the wall clock** — it
only measures a real sleep via `time.monotonic()`. Council confirmed this is
appropriately relied on as a platform contract, not something requiring a dedicated
wall-clock-jump experiment.

**Correction (Council ruling SS181): the claim-to-evidence table's first row previously
implied the wrong causality direction** ("`BEGIN EXCLUSIVE` blocks a concurrent reader"
reads as an already-established exclusive transaction blocking a *later* reader attempt
— the opposite of what was tested). **Corrected**: the actual sequence is reader-first —
an existing reader holds a `SHARED` lock, and the writer's subsequent `BEGIN EXCLUSIVE`
attempt is what gets blocked, by that pre-existing reader.

### Claim-to-evidence record

| Element | Content | Status |
|---|---|---|
| A writer's `BEGIN EXCLUSIVE` is blocked by a pre-existing reader, in DELETE journal mode (not merely deferred to `COMMIT`, as `BEGIN IMMEDIATE` would be) | Real cross-process test: reader subprocess holds a genuine `SHARED` lock *first*; writer's subsequent `BEGIN EXCLUSIVE` blocks for the `busy_timeout`-bounded duration. | **Experimentally observed** (accepted, SS179) |
| `BEGIN IMMEDIATE` does not block at `BEGIN` time against the same reader | Same test, contrasting statement. | **Experimentally observed** (accepted, SS179) |
| `busy_timeout` is per-call, not cumulative | Comments describe an unimplemented second blocking comparison. | **Withdrawn as experimentally observed (SS179) — source-supported only.** |
| A `COMMIT` returning `SQLITE_BUSY` leaves the transaction open, requiring explicit `ROLLBACK` | Genuinely forced via a real `BEGIN IMMEDIATE` + concurrent-reader interleaving; `in_transaction` asserted before and after `ROLLBACK`. | **Experimentally observed** (accepted, SS179) — but demonstrated against `BEGIN IMMEDIATE`, not yet against the proposed `BEGIN EXCLUSIVE` algorithm's own post-lock-acquisition failure path. |
| `CLOCK_MONOTONIC` is immune to wall-clock manipulation | Platform contract; no wall-clock manipulation attempted. | Source-supported (platform contract), not independently re-derived — no new experiment required per SS179. |
| Evidence status | **Experimentally observed** for: `BEGIN EXCLUSIVE` vs. `BEGIN IMMEDIATE` contention behavior; busy-`COMMIT` leaving a transaction open requiring `ROLLBACK`. **Not observed** (reverted per SS179): per-call `busy_timeout` independence. **Not yet observed**: the specific `BEGIN EXCLUSIVE`-then-busy-`COMMIT` sequence (only `BEGIN IMMEDIATE`-then-busy-`COMMIT` was actually forced). | — |

### Requirement-by-requirement disposition (per Council ruling SS179)

| Requirement | Disposition |
|---|---|
| `BEGIN EXCLUSIVE` immediate-exclusion claim | **Satisfied (accepted, SS179)**. |
| Busy-`COMMIT` explicit rollback requirement | **Satisfied (accepted, SS179)**, for the `BEGIN IMMEDIATE` case specifically; the identical claim for `BEGIN EXCLUSIVE` (the actual proposed algorithm) is a reasonable inference but not itself separately forced. |
| Per-call `busy_timeout` independence | **Reverted to unresolved-by-experiment (SS179)** — source-supported only; the test claiming this did not actually implement the comparison it describes. |
| Monotonic-vs-wall-clock deadline | **Satisfied** — platform contract, no experiment needed. |
| One coherent, consolidated transaction algorithm (no layered historical instructions) | **Unresolved** — a text-consolidation task, not addressed here. |
| Attempt-state/resource-lifetime contract (peer-limit key, pending-slot release, terminal retention, callback/timeout/disconnect ordering) | **Unresolved** — protocol-design completions, not addressed. |
| Stale contradictory text (`request_id` lookup / "ID-less" schema references) | **Unresolved** — a text-reconciliation task, not yet applied. |

**Package 3 status (per Council ruling SS179): the core locking behavior (`BEGIN EXCLUSIVE` vs. `BEGIN IMMEDIATE` contention, and busy-`COMMIT` cleanup) is accepted as experimentally confirmed, within the specific boundaries tested.** The per-call `busy_timeout` claim is withdrawn as an experimental result (source-supported only). The broader lifecycle contract and text consolidation remain unresolved and are authorized for a focused specification review — no further script execution is authorized for this package at this time.

---

## Package 4: Finding 5 — migration quiescence

**Required result:** "One operational protocol covering existing and nested workers,
containment, escape/repopulation prevention, relevant external operations and
revalidation through activation."

**Council ruling SS179 on this package**: *"HOLD under option (c). Accept the limited
parent-membership observation, but reject the claimed experimental closure of recursive
population detection. No architecture redesign is presently justified by this
evidence."*

### The decisive defect (Council ruling SS179) — the core claim is REJECTED, not merely incomplete

**An earlier version of this report classified `cgroup.events`'s recursive `populated`
tracking as "Satisfied — experimentally observed." Council rejected this
classification outright, and it is withdrawn here.**

The experiment script re-executes itself *inside* the parent scope via `systemd-run
--user --scope`, so the observing process itself remained a live, resident member of
the parent cgroup for the entire experiment. This means every `populated` reading of
`1` is exactly what would be expected from the observer's own presence **regardless of
whether the nested child had a live descendant or not** — the observer contaminated the
very measurement it was trying to take. Killing the nested worker and then observing
`populated` still read `1` proves nothing distinguishing "the nested descendant is
still tracked" from "the parent's own resident process alone accounts for the reading."
**The experiment never observed an empty parent containing only a live nested
descendant, nor a verified whole-subtree transition to `0`.**

This is a defect in the experiment's own design (a classic observer-effect bug), not
evidence that `cgroup.events` has incorrect semantics — the underlying kernel mechanism
may well behave exactly as the design proposes; this particular test simply did not
isolate the property well enough to prove it either way.

**What the experiment did establish** (Council ruling SS179, accepted — **qualification
corrected per Council ruling SS181, which found this claim stated more strongly than
its checks support**): a worker process moved into a nested child cgroup did not appear
in the *parent's own* `cgroup.procs` listing — supporting the warning against relying on
that single, non-recursive file alone. **This is a limited parent-membership observation
only** — the script did not read back child-cgroup membership to confirm the move
actually succeeded, nor independently confirm the worker was still alive at the moment
of observation, nor treat either as a fatal-checked precondition. The word "live" in any
summary of this result should be understood as "presumed still running," not "verified
running," until the corrected experiment design (below) actually checks this.

### What a genuinely discriminating experiment would require (Council ruling SS179 — criteria for a future, separately-authorized corrective experiment, not permission to run it now)

- An observer process located **outside** the measured subtree entirely (not re-exec'd
  into the parent scope).
- Checked, confirmed placement and liveness of the worker in the nested child.
- An observation of the **parent's own `cgroup.procs` being empty** while the nested
  descendant remains alive and the parent's `cgroup.events` `populated` reads `1`.
- A subsequent, verified transition to a genuinely empty subtree with `populated`
  reading `0`.

### Claim-to-evidence record (corrected)

| Element | Content | Status |
|---|---|---|
| A single, non-recursive read of a parent cgroup's `cgroup.procs` misses a live process in a nested child cgroup | The nested worker's PID does not appear in the parent's own `cgroup.procs` listing. | **Experimentally observed (accepted, SS179)**, as a limited parent-membership observation. |
| `cgroup.events`'s `populated` field correctly, recursively reflects whole-subtree occupancy | **REJECTED (Council ruling SS179)** — the observer's own residency in the parent cgroup confounds every measurement; the experiment cannot distinguish "recursive detection of the nested descendant" from "trivial detection of the observer's own presence." | **Not experimentally established.** Classification of "Satisfied" is withdrawn. |
| Evidence status | **Experimentally observed, narrowly**: a nested descendant is invisible to a bare `cgroup.procs` read of the parent. **Not observed, and explicitly rejected as a closure claim**: recursive `populated` tracking — the central claim this package needed to settle. | — |

### Requirement-by-requirement disposition (per Council ruling SS179)

| Requirement | Disposition |
|---|---|
| Recursive containment primitive (`cgroup.events` vs. `cgroup.procs`) | **REJECTED as experimentally closed (Council ruling SS179)** — the experiment's own design (observer contamination) does not isolate this property. Remains **HELD**, pending a genuinely discriminating re-run under a fresh, specific authorization (criteria listed above), which has not been sought or granted in this pass. |
| Parent-membership-alone insufficiency | **Satisfied (accepted, SS179)** — a narrower, still-useful observation that survives scrutiny. |
| No-subgroup invariant | **Unresolved** — not tested. |
| Coverage of already-existing (pre-cutover) descendants | **Unresolved** — not established, since the core recursive-detection claim itself is unresolved. |
| Manager-owned external operations (`ListJobs`/`ActiveState`) | **Unchanged from SS174** — not re-tested in this pass. |
| Recovery-relevant unit set definition | **Unresolved**. |
| Revalidation through reconciliation and activation | **Unresolved**. |

**Package 4 status (per Council ruling SS179): HELD in full.** The one claim this package most needed to settle — recursive, whole-subtree occupancy detection via `cgroup.events` — was not actually demonstrated, due to a real flaw in the experiment's own design (the observer measuring its own presence rather than isolating the nested descendant). Only the narrower, negative observation (a bare `cgroup.procs` read misses a nested descendant) is accepted. No architecture change is indicated by this — the defect is in the test, not in the proposed mechanism, which remains a candidate pending a properly-isolated re-test under fresh authorization.

---

## Consolidated disposition (per Council rulings SS179 and SS181)

**Note (Council ruling SS181): the accept/hold determinations below are unchanged from
SS179** ("The narrow findings accepted in SS179 remain accepted. These corrections do
not reopen them.") — SS181 found additional factual errors and specification gaps
*within* what was already correctly classified as held or narrowly accepted, all
corrected in place above (Package 1's cross-process mischaracterization and ownership-
timing error; Package 2's unproven exit-race claim and incomplete registration table;
Package 3's backwards causality phrasing and the consolidated algorithm's missing
security mechanism; Package 4's overstated "verified live" claim, the experiment
design's cgroup-destroying cleanup order, and the mischaracterized `recovery_executor.py`
dispatch table). None of these corrections change which package-level claims are
accepted versus held — they sharpen the held specifications and fix real errors within
them.

| Package | Core disputed mechanism | Status after Council's checkpoint review |
|---|---|---|
| 1 (Finding 1) | FD-list index vs. raw local fd number | **Accepted, narrowly** — the isolated transport primitive only. Subject construction, UID input, ownership/cleanup, liveness, cancellation transport all remain **held**, authorized for a focused specification review. |
| 2 (Finding 3) | Duplicate-Subject registration rejection | **Accepted, narrowly** — for the tested same-connection sequence. Identity comparison, registration-validity lifecycle, runtime credentials, and protected presentation all remain **held**. The earlier "no root required" and "Package 1 contributes to identity comparison" claims are **withdrawn**. |
| 3 (Findings 2+4) | `BEGIN EXCLUSIVE` locking + busy-`COMMIT` cleanup | **Accepted** for `BEGIN EXCLUSIVE`-vs-`IMMEDIATE` contention and busy-`COMMIT`-requires-`ROLLBACK` (the latter demonstrated via `BEGIN IMMEDIATE`, not yet `BEGIN EXCLUSIVE` specifically). Per-call `busy_timeout` independence is **withdrawn** as an experimental claim (source-supported only). Text consolidation and the broader lifecycle contract remain **held**. |
| 4 (Finding 5) | `cgroup.events` recursive tracking vs. `cgroup.procs` | **Held in full** — the central recursive-detection claim was **not** established due to an observer-contamination flaw in the experiment's own design; only the narrower "single-file check misses a nested descendant" observation is accepted. |

**Summary, corrected**: this experimental pass produced real, narrow, genuinely useful
confirmations in three of four packages (FD-list index construction; duplicate-Subject
registration rejection; `BEGIN EXCLUSIVE` contention and busy-`COMMIT` cleanup) — each
now properly scoped to exactly what was tested, no broader. Package 4's central claim
was not established, due to a real flaw in the experiment's own design that Council
identified by reading the actual script, not the summary. Several classifications in
the original version of this report overstated what the underlying code actually
exercised; all are corrected above per Council ruling SS179's specific findings. No
production code, tests, policy files, or database files were touched; no JARVIS state
was read or modified; nothing here authorizes implementation, deployment, or migration.

**Authorized next step (Council ruling SS179, explicit)**: a focused, reviewable
specification of each held package's remaining interface and acceptance criteria — not
further experimental execution. Any future experimental proposal must first identify
the specific unresolved property and a genuinely discriminating oracle (as Package 4's
corrected write-up above now does), and receive fresh, specific authorization before
execution.

---

# Held-Package Interface Specifications (second deliverable, Council ruling SS179)

Concrete, reviewable specifications for the interfaces and acceptance criteria SS179
held in each package. These are design-level specifications, not executable
experiments — none of this has been run.

## Package 1: Subject/message construction, UID input, ownership, cleanup

**Interface:**

```
construct_raise_subject(peer_pidfd: int, peer_uid: int) -> (Subject, GUnixFDList, int index):
    fd_list = Gio.UnixFDList.new()
    index = fd_list.append(peer_pidfd)          # NEVER use peer_pidfd itself as the handle
    subject_gvariant = GLib.Variant("(sa{sv})", ("unix-process", {
        "pidfd": GLib.Variant("h", index),      # index into fd_list, not a raw fd number
        "uid":   GLib.Variant("i", peer_uid),   # see "Trusted UID input" below
    }))
    return subject_gvariant, fd_list, index

send_check_authorization(connection, subject_gvariant, fd_list, action_id, details,
                          flags, cancellation_id) -> pending_call:
    message = Gio.DBusMessage.new_method_call(
        "org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
        "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization")
    message.set_body(GLib.Variant("(@(sa{sv})s@a{ss}us)",
        (subject_gvariant, action_id, details_gvariant, flags, cancellation_id)))
    message.set_unix_fd_list(fd_list)           # the SAME list index was appended to
    return connection.send_message_with_reply(message, ...)
```

**Correction (Council ruling SS181): `details_gvariant` is left undefined above, and
this pseudocode's syntax has not been verified as valid for the actual binding used.**
Both are named explicitly as unresolved, not assumed: `details_gvariant` must be a real
`a{ss}` GVariant built from the same string-keyed details map §2.4 already specifies
elsewhere in this design (`from_level`, `to_level`, `request_id`, `known_generation`) —
the construction shown here is illustrative of the *shape* of the call, not a verified,
compilable/runnable statement in any specific language binding. **A single authorization
outcome plus a descriptor-count check cannot close this package** (Council ruling
SS181): inspecting how many descriptors arrived says nothing about whether polkit
correctly received, resolved, and acted on the Subject those descriptors represent —
only a real `CheckAuthorization` round-trip against a real, running polkitd, observing
its actual `GRANTED`/`DENIED`/`TIMEOUT` response, can establish that.

**Trusted UID input**: `peer_uid` is the value `SO_PEERCRED` returned for this
connection at accept time (§2.1) — never a value read from any request payload, and
never re-derived from the pidfd itself (pidfd-to-UID resolution is a separate,
unnecessary indirection when `SO_PEERCRED` already gave a kernel-verified UID for this
exact connection).

**Ownership contract — corrected (Council ruling SS181): the earlier append-to-send
duplication-window claim was factually wrong.** Source-checked directly against GLib's
own documentation for `g_unix_fd_list_append()`: *"The file descriptor is duplicated
using `dup()`. You keep your copy of the descriptor and the copy contained in `list`
will be closed when `list` is finalized."* Duplication happens **immediately at
`append()`**, via `dup()` — not deferred to send time. This means the `GUnixFDList`
holds its own, fully independent duplicate from the moment `append()` returns; the
caller's original `peer_pidfd` and the list's own copy have **separate lifetimes from
that point on**. Corrected contract: the controller may close its own `peer_pidfd`
immediately after `fd_list.append()` returns, or retain it longer if a later liveness
re-check needs it (a separate design choice, not a transport-correctness requirement) —
there is no "must stay open until send" window to guard, because the list's copy does
not depend on the original remaining open. The list's own duplicate is closed
automatically when the `GUnixFDList` object itself is finalized (garbage-collected),
which the controller should not rely on for timely cleanup in a long-lived process —
explicitly drop the reference (or call the binding's own dispose/unref, if the language
binding requires it) once the message has been sent, rather than waiting for GC.

**Liveness check**: `pidfd-is-safe` — set true by `constructed()` specifically when a
non-negative pidfd is present at construction time — is evaluated on the *daemon's*
side (polkitd constructs and evaluates the actual `PolkitUnixProcess` Subject from what
it receives), not locally by the controller. **This does not by itself supply a
live/dead-process contract observable by the controller** (Council ruling SS181): the
controller has no direct signal for *why* a check failed (invalid Subject vs. a dead
process vs. an unrelated authorization denial) unless polkitd's own error response
distinguishes them. **Unresolved, named explicitly rather than assumed**: what error
`CheckAuthorization` actually returns for a Subject built from an already-dead pidfd
must be established by direct observation against a real polkitd (a real
`CheckAuthorization` experiment, held per this package's own acceptance criteria below)
before this design can claim a specific, observable refusal behavior for that case.

**Error cleanup — corrected (Council ruling SS181): the "no partial send is possible,
therefore no action occurred" claim is withdrawn — this is exactly the assumption SS179
already rejected once, reintroduced here in different words.** D-Bus message framing
being atomic at the transport level says nothing about whether polkitd *received and
acted on* a request before a failure was observed locally — a reply can be lost after
the daemon has already processed the request. **Corrected: any locally-observed failure
around a `CheckAuthorization` send (a raised exception, a timeout with no reply, a
broken connection) is treated as an attempt of *uncertain outcome*, not as
"nothing happened."** The controller does not retry blindly; instead, per §2.9's
existing crash-recovery reasoning (already established elsewhere in this design for the
analogous "did my write land" problem), it treats an uncertain `CheckAuthorization`
outcome the same way: read current state fresh (was a grant somehow applied despite the
local failure?) before deciding whether a fresh `RequestAutonomyRaise` may be submitted,
rather than assuming the uncertain attempt is equivalent to `DENIED`.

**Cancellation connection**: the `cancellation_id` parameter in the message body above
is the controller's own `audit_attempt_id` (§2.5's correction), and
`CancelCheckAuthorization` is invoked as a second, separate message on the *same*
`GDBusConnection` object (not a new connection) — per Council's SS176 finding that
cancellation scoping is connection-bound, this must be the identical `GDBusConnection`
instance the original `CheckAuthorization` call was sent on.

**Acceptance criteria**: (a) a real `CheckAuthorization` call constructed exactly this
way, against a real polkitd, receives a real `GRANTED`/`DENIED`/`TIMEOUT` result (not
merely a transport-level success) — this is the specific, currently-missing experiment
that would close this package, requiring a real pidfd (not a plain file) and a real
interactive-or-non-interactive polkit rule to check against; (b) a forced mid-send
disconnect leaves no dangling descriptor or half-sent message state (verifiable via
`lsof`/`/proc/<pid>/fd` inspection after the failure).

## Package 2: identity acquisition/comparison and registration-validity protocol

**Interface:**

```
# At controller startup, and after every detected jarvis.service restart:
resolve_expected_daemon_subject() -> (pidfd: int, uid: int):
    main_pid = systemd_manager.GetUnit("jarvis.service").MainPID   # real property read
    pidfd = pidfd_open(main_pid, 0)
    uid = read_uid_from_proc_status(main_pid)   # /proc/<pid>/status "Uid:" line, real value
    return pidfd, uid

# On every RequestAutonomyRaise connection:
admit_raise_connection(peer_pidfd: int) -> bool:
    if expected_daemon_pidfd is None:
        return False   # DENIED: trusted_path_unavailable -- no valid cached identity
    if not agent_unit_active():   # real, per-request systemctl/GetUnit ActiveState check
        return False   # DENIED: trusted_path_unavailable
    return pidfds_refer_to_same_process(peer_pidfd, expected_daemon_pidfd)
```

**Identity comparison mechanism — the specific item this package must settle, honestly
named as still open**: `pidfds_refer_to_same_process()` has no verified implementation
in this campaign. `kcmp(2)`/`KCMP_FILE` is rejected (SS171/SS176 — compares open file
descriptions, not process identity). One candidate avenue, **source-checked for this
correction (Council ruling SS181)**: reading `/proc/self/fdinfo/<pidfd>`'s `Pid:` line
for both pidfds and comparing those, combined with a `pidfd_send_signal(pidfd, 0, NULL,
0)` liveness check.

**Correction (Council ruling SS181): the claim that sequential liveness checks "close
the exit race" is itself unproven, and conflates distinct failure modes.** Source-checked
against `pidfd_send_signal(2)`'s own ERRORS section: only `ESRCH` ("the target process
does not exist, i.e. it has terminated **and been waited on**") indicates the process is
actually gone. `EPERM` (no signal-send permission — two distinct causes: lacking
permission, or, per the same man page, "`pidfd` doesn't refer to the calling process,
and `info.si_code` is invalid") and `EINVAL` (invalid PID namespace for the caller to
signal the target, among other causes) are **not** death signals and must not be treated
as equivalent to `ESRCH` — a permission or namespace failure while checking liveness
must be handled as its own case (likely `DENIED: subject_unresolvable`, since the
controller cannot establish liveness either way), never silently folded into "the
process is dead" or "the process is alive." Separately, per the same man page's own
wording, `ESRCH` requires the process to have been *reaped* — a terminated-but-unreaped
(zombie) target may not yet produce `ESRCH`, meaning a bare liveness check does not
cleanly distinguish "genuinely alive" from "dead but not yet reaped" in all cases. **This
entire mechanism, including how these three distinct outcomes (alive / dead-and-reaped /
permission-or-namespace-error) map to the controller's own decision, remains proposed,
not source-checked as a complete algorithm, and not experimentally observed** — it is
not sufficiently specified to close this package, and is named as the concrete next
design task, not asserted as settled here.

**Registration-validity protocol:**

| Event | Controller behavior |
|---|---|
| Controller startup | Resolve expected daemon Subject (above). If resolution fails, refuse all raises (`trusted_path_unavailable`) until it succeeds. |
| Every raise attempt | Re-check agent-unit `ActiveState == active` (not cached from startup). |
| Detected `jarvis.service` restart (via `PropertiesChanged` on `ActiveState`) | Immediately invalidate the cached expected Subject; refuse all raises until re-resolved. |
| Detected `polkitd` restart (via `NameOwnerChanged` on `org.freedesktop.PolicyKit1`) | Treat identically to agent-unit failure; refuse all raises until the agent-unit `ActiveState` check passes again (implying re-registration against the new polkitd instance). |
| Outstanding `CheckAuthorization` call during any of the above invalidations | Let it complete or time out per its own §2.7 deadline; do not forcibly cancel it merely because the daemon/agent state changed — its own Phase 2 re-validation (§2.5) already re-checks current state before acting on the result. |

**Correction (Council ruling SS181): "agent-unit `ActiveState == active`" does not prove
registration with a *newly restarted* polkitd instance.** The agent's systemd unit can
remain `active` (its process never died) across a `polkitd` restart, even though its
*registration* — a piece of state polkitd itself holds — is gone the moment `polkitd`
restarts. The table's "detected polkitd restart" row already requires re-registration
in principle, but does not specify how the controller obtains **positive evidence** that
the re-registration actually happened, tied to the *current* polkitd instance
specifically. **Corrected requirement, not yet a full mechanism**: re-registration
success/failure must be observed directly (e.g., the agent's own unit reports readiness
only after a real `RegisterAuthenticationAgent` call to the *current* polkitd instance
succeeds, using the same `Type=notify`-after-confirmed-registration pattern §2.4 already
established for the daemon-restart case) — an unchanged `ActiveState` alone is
insufficient and is not being asserted as sufficient here.

**Corrected requirement — race-safe MainPID/pidfd/UID acquisition**: `resolve_
expected_daemon_subject()`'s three reads (`MainPID`, `pidfd_open()`, `/proc/<pid>/status`)
are not atomic with respect to each other — `jarvis.service` could restart *between* the
`MainPID` read and the `pidfd_open()` call. **Named as unresolved**: the correct
sequencing needs the same class of protection Package 1's finding-1 correction already
established for the peer-connection case (obtain the pidfd via the most immediate
available kernel primitive, verify liveness before trusting any subsequently-derived
value) — not yet specified concretely for this startup-time, non-connection-based
resolution path, which is a genuinely different acquisition context than `SO_PEERPIDFD`.

**Corrected requirement — outstanding-grant invalidation on trust-boundary change**: if a
`jarvis.service`/`polkitd` restart occurs *after* a raise has already been `AUTHORIZED`
(§2.5's two-tier model) but before Phase 2 commits, ordinary database-state matching
(the generation check) does not, by itself, invalidate that grant merely because trust
was re-established for a *different* underlying daemon/polkit instance in the interim.
**Named as unresolved**: a trust-generation concept (a counter incremented on every
detected `jarvis.service`/`polkitd` restart, checked alongside the existing
autonomy-state generation in Phase 2) is the most likely fix, but is not yet specified
as a concrete mechanism here — flagged rather than asserted as solved.

**Runtime credentials and protected presentation — corrected (Council ruling SS181):
these remain genuinely unresolved design inputs, not satisfied by the prior framing.**
"The agent runs as whatever account systemd's own unit file names" describes a
deployment mechanism, not a decision about *which* account, and does not by itself
satisfy SS179's requirement that this package specify runtime credentials. Likewise,
naming protected presentation "out of scope for design-level specification" does not
resolve it — SS179's own required scope explicitly listed "protected presentation" as
part of what this package's specification must cover. **Both are named here as open
items requiring an explicit Council-level deployment decision** (which account the
agent runs as; which specific, existing interactive-agent implementation, if any, this
design commits to) — not resolved by this report, and not silently narrowed out of
scope. (A candidate for the presentation decision, not yet committed to: an existing
agent implementation such as `polkit-agent-helper-1`, whose own presentation security
this design would not need to build, only correctly invoke — offered as one option for
Council's decision, not asserted as sufficient.)

**Acceptance criteria**: (a) `pidfds_refer_to_same_process()` has a real, source-checked
implementation (not `kcmp`) with a demonstrated true-positive (same process) and
true-negative (different process, including a deliberately-induced PID-reuse scenario)
case; (b) a real `jarvis.service` restart, observed live, correctly triggers refusal
until re-resolution; (c) a real `polkitd` restart, observed live, correctly triggers
refusal until the agent's re-registration is confirmed.

## Package 3: consolidated transaction algorithm and attempt-lifecycle contract

**Consolidated transaction algorithm** (replacing all layered historical instructions
in §2.5 with one current version).

**Correction (Council ruling SS181): the version below is a proposed replacement for
review, not yet an authoritative closure — it was previously missing the actual
security mechanism (state/generation revalidation) this design's whole CAS-based
replay/staleness defense depends on, blanket-mapped every `OperationalError` to
`grant_expired` (conflating a busy-lock timeout with a genuine data error), and left
rollback-failure and connection disposal unspecified.** Corrected:

```
def phase2_commit(conn, authorized_at_monotonic, from_level, known_generation,
                   deadline_ms=5000):
    remaining = deadline_ms - (time.monotonic() - authorized_at_monotonic) * 1000
    if remaining <= 0:
        return DENIED("grant_expired")   # no transaction ever opened
    conn.execute(f"PRAGMA busy_timeout = {int(remaining)}")
    try:
        conn.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError as e:
        return handle_lock_failure(conn, e, retried_begin=True)  # see below -- BEGIN
                                                                    # itself never opened;
                                                                    # a busy failure here
                                                                    # needs no ROLLBACK,
                                                                    # but the branch is
                                                                    # named explicitly,
                                                                    # not silently merged
                                                                    # with the post-BEGIN case
    try:
        remaining = deadline_ms - (time.monotonic() - authorized_at_monotonic) * 1000
        if remaining <= 0:
            conn.execute("ROLLBACK")
            return DENIED("grant_expired")
        # THE ACTUAL SECURITY CHECK -- corrected: an earlier version of this function
        # omitted this and used a bare "UPDATE ...", which is not itself a security
        # decision. This re-validates the CAS precondition inside the same critical
        # section as the write, exactly mirroring CampaignStateStore.transition()'s own
        # `UPDATE ... WHERE generation=? AND ...` shape (core/campaign_state.py:173-185).
        cur = conn.execute(
            "UPDATE autonomy_authority SET level=?, generation=generation+1 "
            "WHERE from_level=? AND generation=?",
            (to_level, from_level, known_generation),
        )
        if cur.rowcount == 0:
            conn.execute("ROLLBACK")
            return DENIED("stale_generation")   # the actual CAS failure path -- distinct
                                                   # from grant_expired, and distinct from
                                                   # any SQLite-level error
        conn.execute("COMMIT")
    except sqlite3.OperationalError as e:
        return handle_lock_failure(conn, e, retried_begin=False)
    return COMMITTED(new_generation=known_generation + 1)

def handle_lock_failure(conn, error, retried_begin):
    # Distinguishes "the lock itself timed out" (SQLITE_BUSY family) from any other
    # OperationalError, which must NOT be silently treated as an ordinary expiry.
    if not is_busy_error(error):
        # A genuine, non-lock data/schema error -- this is a defect or corruption
        # signal, not an expiry. Attempt rollback for cleanliness, but report distinctly.
        try:
            conn.execute("ROLLBACK")
        except sqlite3.OperationalError:
            pass   # see connection-disposal note below
        return DENIED("internal_error")   # never silently reported as grant_expired
    if not retried_begin:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.OperationalError:
            # Rollback itself failed while busy -- the connection's transactional state
            # is now uncertain. Corrected: the connection is discarded entirely (closed,
            # never returned to any pool/reuse), not assumed clean. A fresh connection
            # serves the next request.
            discard_connection(conn)
    return DENIED("grant_expired")
```

This is the proposed, single authoritative version for review — every earlier "recompute
before COMMIT too," "BEGIN IMMEDIATE," and two-phase-with-separate-recomputation
description in the existing design text should be replaced by it once reviewed, not
layered alongside, per Council's SS176/SS179 text-consolidation requirement. It is
**not** yet asserted as closing this package — it has not been experimentally exercised
in this form (only `BEGIN IMMEDIATE`-based busy-COMMIT behavior was actually forced;
see Package 3's corrected claim-to-evidence table above), and Council has not reviewed
this specific revision.

**Attempt-state/resource-lifetime contract:**

| Element | Specification |
|---|---|
| Peer-limit key | The peer's `SO_PEERCRED`-derived UID (not PID — UID is what §1.2/Pr2 already treats as the admission-scoping identity; a per-PID key would let two connections from different `jarvis`-UID processes each hold a "pending" slot, defeating the one-pending-per-peer bound). |
| Pending-slot release | Released the instant the attempt reaches ANY terminal authorization-phase state (`AUTHORIZED`/`AUTH_DENIED`/`AUTH_TIMEOUT`/`CANCELLED`) — not delayed until Phase 2's final outcome is also known, so a new `RaiseRequest` may be submitted immediately after a terminal authorization-phase transition even while Phase 2 itself is still running. **Reconciliation (Council ruling SS181): this needs an explicit argument, not just an assertion that generation-keyed revalidation "prevents any resulting double-write."** The corrected `phase2_commit()` above shows the actual mechanism: if a second `RaiseRequest` reaches its own `AUTHORIZED` state and begins Phase 2 while the first's Phase 2 is still in flight, at most one of the two `UPDATE ... WHERE generation=?` statements can match (SQLite's own single-writer serialization ensures they cannot both see the same pre-commit generation value) — the second necessarily observes `rowcount == 0` and returns `stale_generation`, never a double-write. This bounds *correctness* of overlapping Phase 2 work; it does not bound *how many* Phase-2 attempts can be in flight at once, which remains an unbounded-concurrency question this table does not otherwise constrain (in practice bounded by there being at most one pending Phase-1 slot per peer, but two DIFFERENT peers are not excluded by this table alone under the current, broader per-UID admission model — see Package 2's own admission-narrowing discussion for the raise-specific case). |
| Terminal-state retention | Retained for 30 seconds after reaching a final outcome (matching the existing 30-second request-freshness window elsewhere in this design, reused rather than inventing a new constant) — a late `RequestAutonomyRaiseCancel` naming an `audit_attempt_id` older than that returns `no_pending_request`, not a stale match. |
| Callback/timeout/disconnect ordering | The FIRST of {polkit callback returns, local §2.7 timeout fires, client disconnects} to occur wins the authorization-phase CAS; the other two become no-ops against an already-terminal state. Disconnect specifically: if the underlying socket closes before either the callback or timeout, the controller still completes Phase 1 through to a terminal authorization-phase state (the client not being present to receive the eventual acknowledgment does not change what the controller itself records) — no half-finished attempt is left pending indefinitely. |

**Acceptance criteria**: (a) the consolidated algorithm above replaces the layered text
in the actual design document (§2.5), with old text marked superseded per this
document's own convention, not deleted silently; (b) a lifecycle-ordering test
(implementable without new privileged access — plain threading/multiprocessing against
the real state machine, once implemented) demonstrates each of the three termination
races above resolves to exactly one winner.

## Package 4: properly-isolated recursive-detection experiment (specified, not run) + operational protocol

**Corrected experiment design**, addressing Council's exact four criteria (quoted in the
Package 4 section above) — **specified here for future authorization, not executed**:

```bash
# Observer runs OUTSIDE the measured subtree (e.g. in the caller's own login-session
# cgroup, NOT re-exec'd into the scope under test).
UNIT="g0pkg5-isolated-$$"
systemd-run --user --unit="$UNIT" --collect -- sleep 60   # detached, NOT --scope,
                                                              # NOT holding the caller's
                                                              # own shell inside it
PARENT="/sys/fs/cgroup/user.slice/user-$(id -u).slice/user@$(id -u).service/app.slice/${UNIT}.service"

# Checked delegation and discovery -- corrected (Council ruling SS181): do not assume
# $PARENT exists or is writable; confirm both explicitly, as fatal preconditions.
[ -d "$PARENT" ] || { echo "BLOCKER: parent cgroup path not found -- delegation assumption wrong"; exit 1; }
[ -w "$PARENT" ]  || { echo "BLOCKER: parent cgroup not writable by this UID"; exit 1; }
mkdir "$PARENT/child" || { echo "BLOCKER: could not create nested child cgroup"; exit 1; }

# Move the placeholder sleep itself into the child -- corrected: verify the move
# actually succeeded and the process is genuinely live there, both as fatal checks,
# not attempted-and-assumed.
WORKER_PID="$(systemctl --user show -p MainPID --value "$UNIT.service")"
echo "$WORKER_PID" > "$PARENT/child/cgroup.procs" || { echo "BLOCKER: move into child failed"; exit 1; }
grep -qx "$WORKER_PID" "$PARENT/child/cgroup.procs" || { echo "BLOCKER: worker not confirmed in child"; exit 1; }
kill -0 "$WORKER_PID" 2>/dev/null || { echo "BLOCKER: worker not confirmed alive after move"; exit 1; }

# Confirm PARENT's own cgroup.procs is now genuinely empty (not just "doesn't list the worker"):
[ -z "$(cat "$PARENT/cgroup.procs")" ] || { echo "BLOCKER: parent procs not empty as expected"; exit 1; }

# Confirm PARENT's cgroup.events populated == 1 despite PARENT's own procs being empty
# -- corrected: a missing/unreadable cgroup.events file must be treated as a hard
# failure of the experiment, NEVER interpreted as populated=0.
POPULATED="$(grep populated "$PARENT/cgroup.events" 2>/dev/null || echo "MISSING")"
[ "$POPULATED" = "populated 1" ] || { echo "BLOCKER: expected populated=1, got: $POPULATED"; exit 1; }

# Corrected: do NOT stop the service yet -- stopping a --collect unit removes its own
# cgroup once the unit is released, which would destroy $PARENT before the decisive
# zero-observation can be taken. Kill only the WORKER first, keep the service's own
# cgroup alive, observe, and only clean up the service afterward.
kill "$WORKER_PID"
for i in $(seq 1 50); do
    POPULATED="$(grep populated "$PARENT/cgroup.events" 2>/dev/null || echo "MISSING")"
    [ "$POPULATED" = "populated 0" ] && break
    [ "$POPULATED" = "MISSING" ] && { echo "BLOCKER: cgroup disappeared before zero-observation -- experiment invalid, NOT a populated=0 result"; exit 1; }
    sleep 0.2
done
[ "$POPULATED" = "populated 0" ] || { echo "BLOCKER: never observed populated=0 within bound"; exit 1; }
echo "PASS: verified live nested descendant with empty parent procs (populated=1), then a genuine populated=0 transition, from an external observer never a member of the measured hierarchy."

# Only now, after the decisive observation, release the service and its cgroup.
systemctl --user stop "$UNIT.service"
```

This design differs from the rejected one specifically by never running the observing
process itself inside the measured hierarchy — `systemd-run --user --unit=... --collect`
(without `--scope`) launches a detached, transient *service* the observer can monitor
and control from outside, rather than a *scope* wrapping the observer's own shell.
**Corrections (Council ruling SS181) beyond the observer-placement fix**: delegation and
the move's success/liveness are now checked as fatal preconditions, not attempted and
assumed; a missing `cgroup.events` file is explicitly treated as a hard failure, never
silently read as `populated=0`; and the service is kept alive until *after* the decisive
zero-observation, since stopping a `--collect` unit releases its own cgroup and would
otherwise destroy the very hierarchy the experiment needs to measure.

**Operational protocol for existing/nested workers** (design-level, independent of the
above experiment):

| Requirement | Specification |
|---|---|
| Discovery of pre-existing consumer instances | The cutover runbook step (§3.5) must enumerate running consumer instances via `systemctl --user list-units 'jarvis-consumer-*.scope'` (or the real, deployed unit-naming pattern) *before* assuming none exist. **Correction (Council ruling SS181): a unit-name pattern does not discover a legacy worker that never used that naming scheme** (e.g. a consumer started manually, or before this scoping convention existed, with no matching unit name at all). **Corrected**: the runbook step must define a fail-closed blocker for anything it cannot positively enumerate — e.g. cross-checking against `ps`/`/proc`-level process enumeration for the known consumer executable path as a secondary signal, and treating any discrepancy (a live consumer process not matching any expected unit) as a hard block on cutover, not a silently-accepted gap. |
| No-subgroup escape invariant | **Correction (Council ruling SS181): "non-root status alone" does not establish confinement — the claim is corrected to name the actual kernel rule.** Per cgroup v2's own documentation, cross-hierarchy process migration requires write access to the common ancestor of the source and destination cgroups — the actual boundary is *which paths this specific UID has write access to*, not merely "not root." **Corrected specification**: the consumer's delegated subtree must be the *only* cgroup-tree location this UID has write access to (verified at deployment as an ACL/ownership audit, not assumed from account type alone), and even then, **a single successful denied-migration test does not prove the invariant holds against every path** — the acceptance criterion (below) is revised to require testing migration attempts to multiple representative outside-subtree targets, not one. Separately: any manager-mediated escape path (e.g. a privileged systemd unit the consumer can request start of, which itself runs outside the delegated subtree) is a distinct question this cgroup-permission check does not cover, and is named here as a further open item, not folded into this one invariant. |
| Recovery-relevant unit set | **Correction (Council ruling SS181): `core/recovery_executor.py` does not have a closed dispatch table of unit names — it has a closed *action* vocabulary** (`ALLOWED_ACTIONS = frozenset({"start", "stop", "restart"})`, confirmed by direct source read) **validated against a conservative unit-name *pattern* (`_SERVICE_NAME_RE`), not an enumerable list of specific services.** The claimed "existing enumerable recovery-unit set" is withdrawn — no such closed list exists in this module. **Corrected**: the actual bound on which services are recovery-relevant is `JARVIS_AUTORECOVER_SERVICES` (the root-controlled, pre-authorized environment variable `CLAUDE.md` documents as the real service allowlist) — the migration-quiescence protocol must read *that* list, not derive one from `recovery_executor.py`'s own code, which only bounds the *verb*, not the *target*. |
| Revalidation through reconciliation and activation | After cutover starts the new controller-owned store, the FIRST `RequestOccupancyCreate`/`RequestHandoffPublish` for any previously-migrated objective must re-check (not assume) that the corresponding legacy cgroup is still empty. **Correction (Council ruling SS181): a single check on the first post-cutover request does not itself prevent repopulation between that check and activation, nor cover relevant manager-owned jobs/external operations** (the `ListJobs`/`ActiveState` mechanism from findings 5's earlier corrections, not re-derived here). **Corrected, naming what's still missing rather than asserting closure**: an actual admission barrier is needed — e.g., the controller refuses to proceed from "quiescence confirmed" to "new store activated and accepting admissions" as two separable steps with a window between them; the correct design closes that window (activation atomic with, or immediately following with no intervening admission-accepting state, the final check) rather than treating a single point-in-time check as sufficient. This specific mechanism is not yet designed here. |

**Acceptance criteria**: (a) the corrected experiment above, once run under fresh
authorization, produces a genuine `populated=1`-with-empty-parent-procs observation and
a subsequent `populated=0` transition, with delegation, move-success, and liveness all
checked as fatal preconditions (not merely attempted); (b) **corrected (Council ruling
SS181): the no-subgroup invariant claim requires testing against multiple representative
outside-subtree targets, not one** — e.g. a sibling consumer's own cgroup, the
`app.slice` parent itself, and an unrelated user's delegated subtree (if testable) —
each attempted (as the unprivileged consumer account) and each confirmed refused by the
kernel; a single denied-migration test does not establish the invariant holds generally.

