# JARVIS H0 Controller-Service — External Security Review Brief

**Prepared**: 2026-09-17, per Council ruling SS183 (`HANDOVER.md`), which held this campaign
pending exactly this review and explicitly stated: *"this ruling permits that bounded
review; it does not authorize contacting a reviewer on the Principal's behalf."*
Assembling this brief is a packaging step, not a review — no AI has attempted to act as
the required independent reviewer, and nothing in this document should be read as such.

---

## Part 0: Why this review exists (Council ruling SS183, verbatim)

> **Ruling: choose option (c). G0 remains NOT READY for production implementation.**
> SS182 makes useful factual and evidentiary corrections, but does not complete the
> mechanisms required by SS181. Its assertion that every identified defect was
> corrected is not supported. The authorized correction pass is now exhausted; no
> automatic further correction cycle is authorized.
>
> ...
>
> **Hold the campaign pending one external human security review, commissioned by the
> Human Principal, with Linux/systemd, polkit/GDBus and transactional-concurrency
> expertise.** This ruling permits that bounded review; it does not authorize
> contacting a reviewer on the Principal's behalf.
>
> Its scope is limited to:
> 1. Selecting explicit runtime-account and protected-presentation assumptions.
> 2. Assessing the four held mechanisms against SS181 and the concrete residual
>    defects above.
> 3. Returning one disposition: a supportable integrated design, a narrower design
>    with explicitly accepted residual risks, or named blockers requiring
>    architectural change.
> 4. If recommending experiments, specifying each candidate, oracle, isolated
>    environment, evidence capture and finite execution allowance for subsequent
>    Council authorization.
>
> This is **not** authorization for another general sixth Independent Review or
> another package-rewrite/resubmission loop. No experiments, production
> implementation, policy installation, deployment or migration are authorized.
>
> The repeated correction-and-recheck trajectory now warrants a different approach.
> The remaining problems concern security mechanisms and lifecycle reasoning, not
> merely inaccurate summaries. Accepting them at lower confidence would transfer
> unresolved authorization and quiescence risks into implementation. Preserve the
> substantial narrow progress, but change the review method before further
> iteration. If the external review cannot be arranged, the campaign remains held
> without additional corrective work.
>
> **Disposition:** `G0 HELD — VERIFIED CORRECTIONS ACCEPTED; SS181 CORRECTION
> ALLOWANCE EXHAUSTED; EXTERNAL HUMAN SECURITY REVIEW REQUIRED BEFORE FURTHER DESIGN
> ITERATION OR EXPERIMENTAL AUTHORIZATION. F-020/F-049 REMAIN UNRESOLVED;
> DECISION-LEDGER PROVENANCE REMAINS OPEN.`

Full ruling with all technical findings: `HANDOVER.md` section `## SS183`. Prior
governance history for this exact design: `HANDOVER.md` sections `## SS157` through
`## SS183` (twenty-seven sections, five Independent Review rounds, six Council-direct
verification rounds, four real executable experiments in an isolated environment).

---

## Part 1: Reviewer instructions

*(As drafted by the Human Principal for the external reviewer — reproduced verbatim
below, not modified by any AI.)*

You are an independent senior Linux/security engineer performing a rigorous,
adversarial, read-only security and architecture review of the JARVIS
trusted-controller-service design provided below. You have practical expertise in
Linux/systemd service lifecycle and cgroups, polkit, D-Bus/GDBus, Unix process and
privilege boundaries, SQLite transactional concurrency, and security architecture for
autonomous systems.

Your task is NOT to implement, modify, repair, or redesign the system. Do not write
code, execute commands, install anything, change the host, or assume that a proposed
mechanism works merely because it appears plausible in the design. Treat every
technical claim as something that must be independently validated against
authoritative Linux/systemd/polkit/SQLite behavior or clearly identified as
unverified.

Review the design specifically under the strict threat model that the ordinary JARVIS
process may be fully compromised and controlled by an attacker. Determine whether that
compromised process could cause itself to gain, retain, forge, replay, substitute, or
indirectly obtain autonomous authority from the trusted controller, or could cause
unauthorized execution through lifecycle, transport, identity, persistence,
race-condition, or recovery behavior.

Pay particular attention to:

1. **Trust boundary** — Whether the controller is genuinely a separate security
   boundary. Whether JARVIS can influence controller identity, executable code,
   configuration, environment, sockets, IPC endpoints, or persistent authority state.
   Whether controller compromise assumptions and residual risks are explicitly
   bounded.

2. **Autonomy-raise protocol** — Authentication and authorization of the requesting
   principal. Peer/process identity binding. PID reuse, process replacement,
   namespace confusion, and stale-identity attacks. Grant expiry, revocation,
   cancellation, replay, duplication, and races. Whether the mechanism actually
   prevents a compromised JARVIS process from obtaining authority.

3. **polkit / D-Bus / GDBus** — Whether every claimed API, subject property,
   constructor, transport mechanism, authorization check, and lifecycle behavior
   actually exists and behaves as described for the relevant versions. Whether
   authorization is bound to the intended process rather than merely an
   attacker-controlled identifier. Whether duplicate registration, reconnect, stale
   sessions, or alternate D-Bus paths create bypasses. Clearly distinguish documented
   behavior from assumptions.

4. **systemd lifecycle and cgroups** — Whether the proposed service/process model
   actually survives or correctly handles termination of child processes, the main
   process, service restart, cgroup teardown, cancellation, and shutdown. Examine
   `ExitType`, `KillMode`, cgroup membership, process tracking, and service state
   transitions where relevant. Explicitly challenge any claim that killing one
   process leaves the service/controller alive. Identify cases where systemd can
   terminate more processes than the design expects.

5. **Persistence and databases** — Separation of autonomy state from safety state.
   SQLite transaction semantics, locking, WAL/journal behavior, crash recovery,
   atomicity, and concurrent readers/writers. TOCTOU opportunities between
   authorization, persistence, and publication. Whether stale or partially committed
   state can create authority after restart.

6. **Publication/handoff protocol** — Atomicity and authenticity of authority
   publication. Whether a compromised JARVIS process can forge, replace, replay,
   suppress, or race a legitimate handoff. Ordering between `create()`,
   `transition()`, authorization, persistence, and publication. Crash/interruption
   behavior at every boundary.

7. **Recovery and failure handling** — What happens if the controller crashes. What
   happens if JARVIS crashes. What happens if communication fails halfway through a
   transaction. Whether `UNKNOWN`, partially completed, expired, or stale state can
   accidentally become authorized state. Whether recovery mechanisms themselves can
   become authority-escalation paths.

8. **Concurrency and adversarial races** — Construct concrete race scenarios
   involving at least: simultaneous authority requests; cancellation during
   authorization; expiry during execution; controller restart during a transaction;
   JARVIS restart during handoff; duplicate requests; stale process identity;
   publication occurring before durable authorization; durable authorization
   occurring without successful publication.

9. **Privilege boundaries** — Verify that every privileged operation has an explicit,
   enforceable authorization path. Check whether any proposed polkit rule, systemd
   configuration, filesystem permission, Unix socket, service account, or helper
   process accidentally creates a broader privilege path than intended.

10. **Residual risk** — State precisely what the design protects against. State
    precisely what it does NOT protect against. Do not silently strengthen or weaken
    the threat model. Do not call a mechanism secure merely because no bypass was
    immediately found.

For every finding, provide: **ID; Severity** (CRITICAL / HIGH / MEDIUM / LOW);
**Category; Exact design section or mechanism affected; Concrete attack/failure
scenario; Why the mechanism fails or remains uncertain; Evidence or authoritative
basis; Required clarification or correction; Whether the issue is a genuine security
defect, an architectural gap, an implementation dependency, or simply an unverified
claim.**

Also explicitly identify: claims that are technically correct; claims that are
technically incorrect; claims that cannot currently be verified; assumptions that must
be validated during implementation; areas where the design is stronger than necessary
or unnecessarily complex; any issue that would prevent implementation authorization.

Do NOT produce an overall "best option," score, or approval merely from subjective
preference. The purpose is to establish whether the proposed architecture's security
claims are technically defensible.

At the end, provide exactly one of these factual dispositions:

1. **NO MATERIAL BLOCKER IDENTIFIED** — no unresolved issue was found that materially
   undermines the stated security boundary, while clearly listing residual risks and
   assumptions.
2. **CORRECTIONS REQUIRED** — specific issues remain that should be corrected before
   implementation.
3. **FUNDAMENTAL DESIGN ISSUE** — the stated security boundary cannot be achieved by
   the proposed mechanism without architectural change.
4. **INSUFFICIENT EVIDENCE** — the design may be viable, but one or more critical
   claims cannot be established without real runtime validation or additional
   authoritative evidence.

Do not implement any correction. Do not modify the repository. Do not contact anyone
on behalf of the project. Do not treat this review as authorization to deploy or
activate JARVIS.

**The governing question is:** If the ordinary JARVIS process is completely
compromised, does the proposed trusted controller still prevent that process from
granting itself autonomous authority, forging an authorized handoff, or exploiting
lifecycle/persistence/concurrency behavior to bypass the intended authority boundary?

---

## Part 2: What you are reviewing, and how to read it

This brief contains **two documents** that together constitute "the current design":

1. **`G0-implementation-design-controller.md`** (Part 3, below) — the main
   architecture document: trust boundary, autonomy-raise protocol, database
   separation, publication protocol, scope/residual-risk table, and an adversarial
   test matrix. This has been through five rounds of independent adversarial review
   and six rounds of direct Council source-verification; every correction is marked
   inline as `**Correction (...)**`, preserved rather than silently rewritten, so you
   can see the full history of what was found and fixed (or not) at each point.

2. **`SS177-package-resolution-report.md`** (Part 4, below) — a follow-on document
   covering four specific mechanisms Council required deeper, executable-evidence-
   backed treatment for after the main document's review rounds converged: (1) the
   peer-to-polkit transport mechanism, (2) the daemon-identity/trusted-registration
   protocol, (3) the transaction/attempt-lifecycle contract, (4) migration
   quiescence. **This document contains the most current, most heavily corrected
   specifications for these four mechanisms — read it as authoritative over the main
   document wherever the two might seem to overlap or conflict.** It also documents
   four real, executable experiments run in an isolated (non-production) Linux
   environment, with their actual scripts and output logs included alongside it —
   real, but each carrying an explicit provenance note about exactly how it was
   captured and what it does and doesn't establish. **Please treat "Experimentally
   observed" labels in this document skeptically and re-derive independently where
   you can** — Council's own review process caught real overclaims in these labels
   more than once (see Part 5, item 2, below), including at least one case where a
   claimed fix was itself later shown to be technically wrong on independent
   verification.

**A note on how this design got here, for calibration**: this document has been
through an unusually large number of review cycles (see Part 5 for the compressed
history). This is disclosed not to imply the design is now safe because it's been
reviewed a lot — Council's own SS183 ruling explicitly rejected that inference,
stating the correction-and-recheck loop itself had reached diminishing returns and a
different review method (this one) was needed. Please review this design exactly as
skeptically as if it were new; do not weight the review history as evidence of
correctness.

---

## Part 3: Main design document — `G0-implementation-design-controller.md`

# G0 Implementation Design — Isolated Trusted Controller Service

**Status: design only. Implementation NOT authorized by this document.**

**Authorizing ruling:** `HANDOVER.md` SS157 (2026-09-16). Council selected **Option G (isolated
trusted controller service) + Option B (polkit, relocated inside the controller) for dial-raises**,
and **Option G alone for handoff-producer trust**, scoped against all three threat models named in
`campaigns/F020-F049-authentication/G0-design-F020-F049.md` §2, including model (b) — "arbitrary code
execution in the ordinary JARVIS process." This document produces the six-part bounded
*implementation*-design SS157 authorized. It does not implement, prototype, deploy, or activate
anything. It does not re-litigate the architecture selection itself — that decision is closed.

**Campaign order governing this document:** "JARVIS — TRUSTED CONTROLLER SERVICE G0 DESIGN CAMPAIGN
ORDER" (2026-09-16, pasted verbatim by the operator; recorded `HANDOVER.md` SS158). Per that order's
§21, the next stage after this document reaches its required state is: independent design review →
Council authorizes a concrete implementation scope → Worker implements → Independent Review → Council
disposition. This document does not skip ahead.

**Non-negotiable question this whole document answers, per the order's §22:** *if the JARVIS process
becomes completely malicious, can it nevertheless cause the system to acquire authority it was not
legitimately granted?* Every section below either answers this directly or names why it cannot yet be
answered.

---

## 0. Terminology fixed for this document

- **`jarvis`** — the existing, unprivileged service account and process the H0 gates already run
  inside (`HARDWARE_RUNBOOK.md` Stage 9: `User=jarvis`, `NoNewPrivileges=true`, empty capability
  bounding set, no shell). Everything in `core/`, `capabilities/`, and any future planner/tool output
  runs as this identity. **This is the untrusted side of the boundary**, per SS157's scoping — not
  because the code is malicious today, but because the threat model requires treating it as if it
  could be.
- **The controller** — the new component this document designs. A separate OS process, running as a
  **different**, dedicated service account (`jarvis-controller`, proposed name, Council may rename).
  Not a Python module imported into `jarvis`'s own process; not a library; not a thread. A distinct
  `systemd` unit with its own account, its own filesystem ownership, and its own lifecycle.
  **Correction (Independent Review round 3, finding 2 — High, a genuine trust-boundary bypass round 2's
  directory fix didn't cover): "its own filesystem ownership" named the controller's *data* directory
  (§1.1) but never its *code*.** `HARDWARE_RUNBOOK.md`'s own Stage 3/4 make `/srv/jarvis/app` — the
  existing checkout every `core/` module, including `core.a5_gate`/`core.planner`/`core.coordinator`
  which Option (iii) now makes the controller import and execute — `jarvis`-owned, with the virtual
  environment built as `jarvis` too. **If the controller imported those modules from that existing,
  `jarvis`-writable checkout, a compromised `jarvis` could modify the producer code itself and have the
  controller execute it with the controller's own trust** — a complete bypass via code tampering rather
  than data tampering, exactly the same class of hazard the directory-protection fix (§1.1) closed for
  *data*, left open here for *code*. **Corrected: the controller runs from its own, separate,
  root-installed code tree** (e.g. `/opt/jarvis-controller/`, owned by root, read-only to
  `jarvis-controller` and inaccessible to `jarvis` entirely) — its own copy of whatever `core/` modules
  it needs (installed at controller-deployment time, not imported live from `/srv/jarvis/app`) and its
  own Python interpreter/virtual environment, wholly independent of `jarvis`'s own checkout. This is a
  real, required addition to the controller's install story, not optional hardening — without it, every
  other protection in this document (protected data directory, protected config, peer-credential
  authentication) is moot, since the controller's own *behavior* would remain `jarvis`-modifiable.
- **A raise** — any `AutonomyLevel` transition where `to_level > from_level`.
- **A lower** — any transition where `to_level < from_level` (or `to_level == from_level`, a no-op).
- **A publish** — a `core.campaign_state.CampaignStateStore`-shaped `create()` or `transition()` call
  against the coordinator's occupancy/handoff resource-key namespace (`a5-coordinator-occupancy:*`,
  `core/coordinator.py:88-93`), not the whole store.

---

## 1. Trust Boundary and Ownership (deliverable 1)

### 1.1 Trusted

| Element | Why it is trusted |
|---|---|
| The controller process itself, running as `jarvis-controller` | It is the thing being introduced specifically because it is *not* `jarvis` — it is trusted by construction, subject to the residual risks named in §6. |
| The controller's own authoritative state files (`jarvis_controller_state.db`, a new hash-chained controller audit log — see §1.4) **and the directory containing them** | Filesystem-owned by `jarvis-controller` only; `jarvis` has no write access to either the files or their containing directory (§3.2's correction — see below). |
| The OS mechanisms this design explicitly relies on: Unix-domain-socket `SO_PEERCRED` peer-credential verification (kernel-enforced, cannot be forged by a userspace process regardless of its own code); standard POSIX file-permission enforcement **at the directory level, not merely the file level**; `systemd` service-account separation | These are the actual enforcement points. Python-level checks inside either process are advisory relative to these. |
| `polkitd`, running as root, and its authentication agent | Existing, external, `jarvis`-independent infrastructure; the same structural reliance this repo's already-accepted F-046 remedy uses (`campaigns/H0-recovery-privilege/`). |
| Explicitly trusted configuration: the polkit action definition and rule file (installed by an operator, root-owned, outside `jarvis`'s and the controller's own write access) | Same ownership model as every other governance file this repo already treats as frozen-unless-operator-edited. |

**Correction (Independent Review round 1, finding 3 — Critical-adjacent completeness gap):** an earlier
draft of this document specified per-file permissions (`0640`, `0600`) without specifying that the
*directory containing those files* must also deny `jarvis` write access. File-mode restrictions alone
do not prevent a process with write access to the parent *directory* from renaming, unlinking, or
replacing the file entirely — a directory-write-capable `jarvis` could substitute a file it fully
controls at the same path, and a subsequent `open()` by the controller (or by a `jarvis`-side reader
expecting a specific file) would silently follow the substitution. **Corrected design**: a single new
directory, mode `0750`, owned by `jarvis-controller:jarvis-controller`. `jarvis` is granted
**read+execute only** on this directory (via a dedicated `jarvis-controller-readers` group — execute is
required to traverse into the directory and open a file by name; it does not permit listing, creating,
renaming, or deleting entries, which requires *write* on the directory itself, never granted). Every
controller-owned file (§3.2, below) lives inside this one directory, including SQLite WAL/journal
sidecars.

**Correction (Independent Review round 2, finding 1 — Critical, the most severe finding of this round):
protecting only the immediate directory is not enough.** The originally proposed path,
`/srv/jarvis/controller-data/`, sits *inside* `/srv/jarvis` — which `HARDWARE_RUNBOOK.md:73-74` makes
`jarvis`-owned, mode `0750`. POSIX `rename()`/`unlink()` permission is governed by the *parent*
directory's write bit, not the child's own mode — so a `jarvis`-writable parent lets `jarvis` rename the
protected child directory aside and substitute a new one it fully controls at the same path, defeating
every file/directory-mode protection inside it regardless of how carefully those are specified. **The
protection must therefore cover the complete pathname hierarchy, not just the final directory —
corrected: the controller's data directory is relocated to `/var/lib/jarvis-controller/` (a path whose
entire ancestor chain — `/`, `/var`, `/var/lib` — is root-owned by standard Linux convention and never
`jarvis`-writable at any level, unlike anything nested under `/srv/jarvis`), with the directory itself
still `0750`, owned by `jarvis-controller:jarvis-controller`.** This is a structural fix (choosing a
path outside the `jarvis`-owned subtree entirely) rather than an attempt to patch permissions at every
ancestor level individually, which would be fragile and easy to regress. Every other reference to
`/srv/jarvis/controller-data/` in this document is updated to `/var/lib/jarvis-controller/` accordingly.

### 1.2 Untrusted (per the order's §5 minimum list, each addressed)

| Element | Why untrusted, and what the controller does about it |
|---|---|
| The `jarvis` process, as a whole | Threat model (b). Everything below follows from this one line. |
| Planner/model output | **Corrected (Independent Review round 1's finding 1 correction cascaded here):** under the working design's Option (iii) (§4.4), `jarvis` no longer submits a computed plan to the controller at all — the controller calls `core.a5_gate`/`core.planner` **itself** and reads decision-ledger/objectives-file state directly, so planner output reaches the controller *directly*, not as an opaque submitted payload. This is a materially different — and, per §4.4's own disclosure, only partially closed — trust relationship than an earlier draft described: the controller's own read access to that state is real, but the state itself remains `jarvis`-writable (the decision-ledger provenance gap, §6, §8 item 1). |
| Tool output | Same as planner output — never reaches the controller directly, only as opaque request-payload content. |
| Arbitrary in-process Python inside `jarvis` | This is *the* threat model. The controller's entire reason to exist is that no amount of in-process Python privilege inside `jarvis` grants filesystem write access to the controller's own files, nor grants the ability to forge an `SO_PEERCRED` credential, nor grants the ability to answer a polkit authentication-agent prompt as if it were the operator. |
| Filesystem input from the `jarvis` process | The controller never reads a file `jarvis` can write and treats its contents as authoritative for an authorization decision. (It *does* read the halt file and the pre-migration legacy autonomy table read-only, for the reasons in §3.5 — both are read-only, best-effort inputs to a *safety-negative* check, never to a *grant*.) |
| IPC requests generally | Validated per §2.2 (schema), authenticated per §2.4 (peer credential), and — for raises specifically — separately authorized per §2.5 (polkit). Peer-credential authentication proves *the request came from the `jarvis` process*; it is explicitly **not** treated as proving *the request reflects operator intent* — that distinction is the exact correction G1 round 2 forced into the predecessor options document (`G0-design-F020-F049.md` §4 Option G, finding #1), and it is binding on this document too. |
| Stale requests | §2.5 freshness window; §4.6 generation-based staleness for publishes. |
| Replayed requests | §2.5 replay handling (bound to `request_id` + state generation, not a separate nonce cache); §4.6 for publishes. |
| Malformed requests | Schema-rejected before any state read (§2.2). |
| Compromised workers / compromised child processes | Any process spawned by `jarvis` (e.g. `core/codex_cli_dispatcher.py:234`'s subprocess dispatch) inherits `jarvis`'s own UID unless explicitly re-executed as a different user — which nothing in this repo does today. Such a process is therefore indistinguishable from "the `jarvis` process" for `SO_PEERCRED` purposes, and is covered by the same untrusted-boundary treatment as `jarvis` itself. This is a real, named limitation, not a gap this design silently ignores: **the boundary is per-UID, not per-process** (see §6). |

### 1.3 Every current authority-state reader/writer, enumerated (order deliverable 1's explicit requirement)

Grounded in direct source inspection, not summary:

| Reader/writer | File:line | Current access | Under this design |
|---|---|---|---|
| `AutonomyDial.__init__` (schema creation) | `core/autonomy.py:78-83` | `jarvis`, read+write | Removed for the authority table; `jarvis`-side `AutonomyDial` becomes a thin client (§3.6) that never creates or writes `autonomy_state`. |
| `AutonomyDial.current()` | `core/autonomy.py:87-98` | `jarvis`, read | Becomes a read-only connection against the controller-owned file (§3.4). **Return type is unchanged** (`AutonomyLevel`) — see the correction below; every existing caller (`MissionRunner` GATE 2, etc.) keeps working unmodified. |
| `AutonomyDial.set_level()` | `core/autonomy.py:102-131` | `jarvis`, read+write, single transaction | Replaced by two new IPC calls: `RequestAutonomyLower` (§2.6) and `RequestAutonomyRaise` (§2). The function signature and its two-line docstring promise ("lowering is always allowed; raising requires operator") is preserved at the API-contract level for any caller of `core.autonomy`; only its internal mechanism changes. |
| `AutonomyDial.request_raise()` / `.pending_requests()` | `core/autonomy.py:133-151` | `jarvis`, write/read (advisory-only `autonomy_requests` table) | **Corrected below (Independent Review round 1, finding 13) — NOT simply "unchanged."** |
| `Runtime.__init__` (`autonomy_db` resolution) | `core/bootstrap.py:46` | `jarvis`, constructs the path | Must resolve to the **new**, controller-owned path (§3.2), not the safety-DB path it defaults to today. |
| `CampaignStateStore.create()`/`.transition()` for `a5-coordinator-occupancy:*` keys | `core/campaign_state.py:132-185`, called from `core/coordinator.py:326,343` | `jarvis`, read+write, no restriction on which resource-key namespace | For this namespace specifically, replaced by IPC calls `RequestOccupancyCreate`/`RequestHandoffPublish` (§4). Every *other* `CampaignStateStore` resource-key namespace (decision ledger–adjacent keys, `eligibility_streak`, `campaign_registration`) is **unaffected** — this design narrows scope to exactly the namespace SS157 named, not the whole store. |
| `read_handoff()` | `core/coordinator.py:371-413` | `jarvis`, read | Becomes a read-only connection against the controller-owned occupancy store (§4.7) — same function, same "performs NO authorization check" contract, new target file. |
| `release_occupancy()` | `core/coordinator.py:416-434` | `jarvis`, read+write (CAS transition ACTIVE→AVAILABLE) | Replaced by a new IPC call `RequestOccupancyRelease` (§4.8) — release is a *lowering-shaped* action (returning a resource to its safe default), analogous to autonomy lowers, so it is authenticated but not polkit-gated, mirroring §2.6's reasoning. |

No other production code path writes to either the autonomy table or the coordinator's occupancy
namespace — confirmed by the same direct-source-read discipline this repo's prior G0 documents used,
not assumed.

**Correction (Independent Review round 1, finding 13 — verified factual error):** an earlier draft of
this table called `request_raise()`/`pending_requests()` "unchanged," but direct re-inspection of
`core/autonomy.py:133-151` shows both open a connection against `self.db_path` — the *same* path the
class's other methods use. Simply repointing that one shared path at the new, `jarvis`-unwritable
authority file (as the earlier draft implicitly assumed by leaving it "unchanged") would break these
two methods outright — `jarvis` has no write access to that file, so `request_raise()`'s `INSERT` would
fail with a real `PermissionError`/`sqlite3.OperationalError`, not a graceful no-op. **`AutonomyDial` is
therefore corrected to hold two separate paths, not one**: `authority_db_path` (the new, controller-owned,
read-only-to-`jarvis` file — used by `current()`/`current_with_generation()`) and `advisory_db_path`
(unchanged — `jarvis_safety.db`, the *same* file and table `autonomy_requests` already lives in today,
untouched by migration, still fully `jarvis`-writable) — used by `request_raise()`/`pending_requests()`,
whose bodies do not change at all beyond reading `self.advisory_db_path` instead of `self.db_path`. This
table's namesake column is corrected accordingly: `request_raise()`/`pending_requests()` remain exactly
as capable and exactly as unauthoritative as they are today ("recorded; never grants," per
`core/autonomy.py:134`'s own docstring, literally unmodified) — only the *class's* internal path
bookkeeping gains a second field. Also corrected: `current()` must **not** change its return type to a
`(level, generation)` tuple, as an earlier draft of §3.4 implied — that would break every existing
comparison/`.name` access at every current call site (`core/mission_runner.py`, `core/bootstrap.py:139`,
etc.). A **new**, additive method, `current_with_generation() -> tuple[AutonomyLevel, int]`, is added
instead, used only by the new raise-request-construction code path (§3.4) — `current()` itself is
untouched in signature and behavior.

### 1.4 IPC surface (the complete list; nothing else is exposed)

A Unix domain socket, `/run/jarvis-controller/ctl.sock`, directory mode `0750` owned by
`jarvis-controller:jarvis-controller`, with `jarvis` added to a dedicated supplementary group
(`jarvis-controller-clients`) granted execute-only on the socket's own runtime directory and connect
access to the socket — **not** read/write on the controller's data directory (`/var/lib/jarvis-controller/`,
§1.1's correction) or the files inside it (that separation matters: group access to the *socket* is not
group access to the *database* — two distinct groups, `jarvis-controller-clients` for the socket and
`jarvis-controller-readers` for the data directory, deliberately not merged into one). **Seven RPCs**
(corrected from six — Council ruling SS165, item 5, added `RequestAutonomyRaiseCancel`, see §2.5), each
described fully in the section named:

1. `RequestAutonomyRaise` — §2.
2. `RequestAutonomyRaiseCancel` — §2.5's correction.
3. `RequestAutonomyLower` — §2.6.
4. `RequestOccupancyCreate` — §4.
5. `RequestHandoffPublish` — §4.
6. `RequestOccupancyRelease` — §4.8.
7. `Ping` / health-check — trivial, unauthenticated beyond the socket connection itself, used only by
   `Runtime.preflight()` (§5's compositional-analysis row on this exact point) to report controller reachability; grants nothing, changes no state.

No other operation exists. In particular, there is **no generic "write state" RPC** — the order's own
§8 question ("what prevents JARVIS from simply writing or substituting its own authoritative autonomy
state") is answered structurally: `jarvis` has no filesystem write access to either controller-owned
database (§3.2, §4.1) and no IPC operation that accepts an arbitrary state blob for direct storage —
every RPC is narrowly typed to one specific, named transition.

---

## 2. Autonomy Raise Protocol (deliverable 2)

Addressing the order's 17 named points together, since they compose into one protocol rather than 17
independent mechanisms:

### 2.1 Requester identity (points 1, 4)

The controller identifies the caller exclusively via `SO_PEERCRED` on the accepted socket connection
(`getsockopt(SOL_SOCKET, SO_SOCKPEERCRED)` — kernel-supplied, cannot be set by the connecting process).
The controller accepts the connection only if the peer UID equals the configured `jarvis` UID. This is
**channel authentication**, not operator authorization — see §2.5 for why these are kept separate,
per the correction already forced into the predecessor document.

### 2.2 Request format and validation (points 2, 3, 6)

```
RaiseRequest {
  protocol_version: uint          # must equal the controller's own compiled version; mismatch -> reject
  request_id:        uuid4        # caller-generated, unique per attempt
  from_level:        AutonomyLevel name (string, one of the four canonical names)
  to_level:          AutonomyLevel name (string, one of the four canonical names)
  known_generation:  int          # the generation number `jarvis` last observed via its own read-only
                                   # client (§3.4) -- see the ABA correction in §2.3 for why this field
                                   # exists and is not optional
  rationale:         string, <= 2000 bytes (same cap AutonomyDial.request_raise() already enforces,
                      core/autonomy.py:139 -- reused, not reinvented)
  requested_at:      float, unix time, caller-supplied
}
-> { accepted: bool, audit_attempt_id: uuid4 | null, reason: string | null }
   # Immediate, synchronous acknowledgment -- NOT the raise's final outcome. Sent as soon as §2.2's
   # validation passes and the attempt enters Phase 1, before any interactive polkit wait.
   # `accepted: false` (e.g. malformed request, `raise_already_pending`) means no attempt was created;
   # `audit_attempt_id` is then null. `accepted: true` carries the controller-generated
   # `audit_attempt_id` the caller must supply to `RequestAutonomyRaiseCancel` (below) to target this
   # exact attempt. The eventual terminal outcome (GRANTED/DENIED/TIMEOUT/CANCELLED, per §2.7-2.11) is
   # delivered as a SECOND, later message on the same connection once Phase 1/2 actually resolves --
   # correction, Council ruling SS173, finding 4: an intermediate revision of this design tried to avoid
   # a two-message response by dropping attempt identification entirely, which broke cancellation's
   # ability to target a specific attempt (see §2.5's correction, below, for the full account).
```

**Correction, applied during this same session before any review round completed:** an earlier draft of
this schema omitted `known_generation` and relied on `from_level` equality alone as the staleness
check. That is a real **ABA vulnerability**, not merely an imprecision: `AutonomyLevel` has only four
possible values, so if the authoritative level moves `A -> B -> A` between when a caller last observed
`A` and when its (possibly long-delayed or replayed) request is processed, `from_level == current`
would read as true even though the state has genuinely mutated in between — the exact hazard
`core/campaign_state.py`'s own module docstring names, verbatim, as the reason `CampaignStateStore`
carries a monotonically-increasing `generation` counter instead of relying on state-value comparison
alone ("Identity and ABA prevention" section, `core/campaign_state.py:27-40`). The corrected design
below checks `from_level` *and* `known_generation` together — two independent guards, mirroring
`CampaignStateStore.transition()`'s own three-guard `UPDATE ... WHERE` shape (`core/campaign_state.py:173-185`:
generation match, not-terminal, legal-predecessor) rather than the single-guard check an earlier draft
of this document actually specified while claiming to "mirror" that pattern. **This correction was
self-identified and applied by the Director** after a commissioned Independent Reviewer session
surfaced it in a partial progress note before failing outright on Codex/Astra workspace credits
exhaustion (recorded in full in `HANDOVER.md`) — it is disclosed here as a pre-review self-correction,
not a substitute for the still-required formal Independent Reviewer PASS this document has not yet
received.

Rejected before any state is touched (all as `DENIED`, not `TIMEOUT`, not silently dropped) if: the
schema doesn't parse; `from_level`/`to_level` aren't valid `AutonomyLevel` names; `to_level <=
from_level` (that's a lower or no-op, routed to §2.6 instead — the raise RPC categorically refuses
non-raises rather than silently downgrading its own meaning); `requested_at` is more than a bounded
window (proposed: 30 seconds, matching this repo's existing short-lived-freshness idioms — Council may
adjust) away from the controller's own clock.

### 2.3 Current-state verification (point 7)

The controller re-reads its own authoritative current level *and its current generation number*,
inside the same critical section as the eventual write (§2.9) — never trusts the caller-supplied
`from_level`/`known_generation` as authoritative, only as **two independent preconditions to check**:
if either the claimed `from_level` does not match the controller's own freshly-read current level, **or**
the claimed `known_generation` does not match the controller's own freshly-read current generation, the
request is `DENIED` with reason `stale_from_level` or `stale_generation` respectively, before polkit is
even consulted (cheap rejection of an obviously-stale or replayed request, avoiding an unnecessary
possibly-interactive polkit round trip). **Both checks are required, not either/or** — `from_level`
alone is vulnerable to the ABA case named in §2.2's correction; `known_generation` alone would work but
loses the cheap, human-readable `stale_from_level` diagnostic for the common case, so both are kept.

### 2.4 Authentication vs. 2.5 Authorization (points 4, 5, 8 — kept structurally separate)

Authentication (§2.1) establishes *who is asking*. It is necessary but never sufficient for a raise.
Authorization is a **separate, polkit-mediated check** the controller performs itself.

**Correction (Independent Review round 1, finding 9 — terminology/factual error with real implementation
consequences):** an earlier draft of this section described the polkit **Subject** as "the controller's
own request context... carrying the peer-verified fact that `jarvis` is asking, plus the specific
`from_level`/`to_level`." This is wrong on two counts, verified against polkit's own Authority API and
`pkcheck` semantics: (1) a polkit Subject must identify a *process, session, or system-bus name* polkit
itself can resolve — a bundle of transition fields is not a valid Subject shape at all; (2) conflating
transition fields into the Subject blurs *who is asking* with *what is being asked*, which polkit itself
keeps separate (Subject vs. Action + Details) for exactly the reason this design needs that separation.
**Corrected roles, using polkit's real vocabulary throughout:**
- **Subject**: a `UnixProcessSubject` constructed by the controller from the peer-verified `jarvis`
  process's PID, start-time, **and UID** (all three, not PID+start-time alone).
  **Correction (Independent Review round 2, finding 8 — genuine security gap in subject construction):**
  an earlier draft said PID+start-time were "both obtainable from the same `SO_PEERCRED`-authenticated
  connection" — this is factually wrong: `SO_PEERCRED` (`getsockopt(SOL_SOCKET, SO_PEERCRED)`) returns
  only PID, UID, and GID — **not** start-time, which must be separately obtained (e.g. reading
  `/proc/<pid>/stat`) *immediately* after accepting the connection, before the PID could plausibly be
  reused by an unrelated process. `pkcheck`'s own documentation specifies the full `pid,start-time,uid`
  triple, and recommends deriving UID specifically via peer credentials rather than trusting a
  caller-claimed value — this design already does that (§2.1) but had not connected it explicitly to
  Subject construction until this correction. **A connecting process that exits between the peer-credential
  read and the start-time lookup is a real, named race** — if it does, the controller must abort the
  request (`DENIED: subject_unresolvable`) rather than proceed with a PID whose process identity can no
  longer be confirmed live.
  **Correction (Independent Review round 3, finding 4 — genuine security gap: the "read `/proc/<pid>/stat`
  immediately" mitigation doesn't actually detect the race it names).** A separate `/proc` lookup after
  accepting the connection can *succeed* even when the original process has already exited and its PID
  was reused by an unrelated process in the interim — the lookup cannot distinguish "the same process,
  looked up a moment later" from "a different process that happens to reuse the same PID number," so the
  named `subject_unresolvable` abort path never actually fires in the case it exists to catch. Polkit's
  own upstream source documents this exact PID-reuse race and recommends pidfd-based process identity as
  the reliable alternative on kernels that support it. **Corrected: the controller obtains a stable
  process handle via `pidfd_open()` immediately upon accepting the connection** (Linux 5.3+, satisfied by
  this repo's own Ubuntu 24.04 LTS deployment target, `CLAUDE.md`) — a pidfd stays bound to the specific
  process instance it was opened against even if that PID number is later reused, closing the race a
  plain re-lookup could not detect. If pidfd acquisition itself fails, the controller aborts with
  `DENIED: subject_unresolvable` on a mechanism that can actually detect the failure case.
  **Correction (Council ruling SS165, item 1 — genuine security gap: round 3's own fix still leaves a
  window before it runs).** Round 3's correction closed the race *between the connection being accepted
  and the `/proc` lookup*, but not the race *between the connection being accepted and `pidfd_open(peer_pid)`
  itself being called*: `pidfd_open()` takes a bare PID and returns a handle to whatever process currently
  holds that PID number — if the original peer has already exited and the kernel has reused its PID for an
  unrelated process in the interim between `accept()` returning and the controller's own `pidfd_open()` call
  actually running, the resulting pidfd is a real, valid, stable handle, but to the *wrong process*, and
  nothing about the call itself signals this. Calling `pidfd_open()` "immediately" narrows this window, it
  does not close it. **Corrected: the controller uses `SO_PEERPIDFD`** (`getsockopt(SOL_SOCKET,
  SO_PEERPIDFD)`, Linux 6.5+ — satisfied by this repo's Ubuntu 24.04 LTS deployment target's GA kernel, 6.8;
  verify against the exact kernel actually deployed rather than assuming the distribution default, per this
  document's own "proposals, not fixed" convention, §8 item 8).
  **Correction (Independent Review round 5 / `HANDOVER.md` SS170, part of finding 1 — imprecise mechanism
  description, source-checked against the kernel's own AF_UNIX implementation): the guarantee here does not
  come from the controller's own `getsockopt()` call happening "atomically as part of `accept()`."** It is
  a plain `getsockopt()` call the controller may make at any time after `accept()` returns, with no special
  timing requirement of its own. The actual guarantee is structural, on the *kernel's* side: for an AF_UNIX
  socket, the kernel captures the connecting peer's identity as an internal reference (`sk_peer_pid`,
  pointing at the kernel's own `struct pid` object) at `connect()` time and stores it in the socket's own
  structure — `SO_PEERPIDFD` simply wraps that already-held, already-durable reference in a pidfd when
  asked, whenever that happens to be, including well after `accept()`. Because the kernel never re-resolves
  by numeric PID to service this call, there is no window in which a wrong process could be substituted, no
  matter when the controller happens to call `getsockopt()`. (If the original peer has already exited and
  been reaped, `getsockopt(SO_PEERPIDFD)` fails outright — the controller treats this identically to any
  other pidfd-acquisition failure, `DENIED: subject_unresolvable`.) This obtains the peer pidfd. If the running kernel does not support `SO_PEERPIDFD` (verified once at controller
  startup, not per-connection), the controller **fails closed**: it refuses to start serving RPCs at all,
  rather than silently falling back to the weaker, round-3 `pidfd_open(peer_pid)` approach this correction
  supersedes — a deployment on an unsupported kernel is a configuration error to be fixed, not silently
  downgraded.
  **Correction (Independent Review round 5 / `HANDOVER.md` SS170, finding 1 — the round-4 fix (`kcmp(2)`/
  `KCMP_FILE`) is rejected by Council (`HANDOVER.md` SS171) as technically incorrect, not merely
  incomplete: it compares open file descriptions, not process identity, and would reject the legitimate
  case.** The entire prior approach — extracting a numeric PID from the pidfd via `/proc/self/fdinfo`, then
  re-resolving start-time via a second, PID-indexed `/proc/N/stat` lookup, then attempting to verify that
  lookup with `kcmp` — is abandoned rather than patched again, because the fundamental strategy (convert
  the pidfd to a bare PID, then try to re-verify the conversion after the fact) keeps reintroducing new
  variants of the same class of gap. **Corrected: the controller never converts the pidfd to a PID at all.
  It passes the pidfd itself directly to polkit, using polkit's own native pidfd support**, closing the
  problem by eliminating the conversion step rather than trying to make it safe.
  **Claim-to-evidence record (per Council ruling SS171, item 5):**
  | Element | Content |
  |---|---|
  | Required property | The Subject presented to polkit for a raise-authorization check must identify the *actual, current* peer process, immune to PID-reuse substitution — regardless of any delay between `accept()` and the check. |
  | Exact mechanism | `PolkitUnixProcess` (`libpolkit-gobject-1`) exposes a `pidfd` property (`int`, read/write/construct, default `-1`) that can be set directly to a pidfd file descriptor, and a read-only `pidfd-is-safe` property (`gboolean`, default `FALSE`) that reports whether the Subject's identity was established via the safe, pidfd-based path. |
  | Primary source | [`PolkitUnixProcess` reference manual](https://polkit.pages.freedesktop.org/polkit/PolkitUnixProcess.html) (fetched and independently read for this correction, not recalled) — quoting: the `pidfd` property is `"The UNIX process id file descriptor"`; falling back to plain PID+start-time without a pidfd is documented in the same reference as **"now known broken; a mechanism to exploit a delay in start time in the Linux kernel was identified"** — i.e. polkit's own maintainers treat the PID+start-time-only path (which every prior draft of this section relied on) as a known-vulnerable legacy fallback, not merely a weaker-but-acceptable option. |
  | Version dependency | pidfd support in `CheckAuthorization()` shipped in **polkit 124** (2024-01-17, per `polkit-org/polkit`'s own `NEWS.md`, fetched directly for this correction). This must be verified against the exact polkit version on the actual Ubuntu 24.04 LTS deployment target — named explicitly in §8 alongside the existing `SO_PEERPIDFD`/kernel-version verification item, not assumed. |
  | Assumptions | **Corrected (Council ruling SS173 — the round-5 assumption was itself wrong): the controller does NOT use `polkit_authority_check_authorization()`'s convenience wrapper.** Direct source inspection of polkit 124's `polkitauthority.c` (fetched for this correction) confirms that function calls plain `g_dbus_proxy_call()` — **no `GUnixFDList` is attached**, so a pidfd cannot be meaningfully transported through it: a GVariant `'h'` handle value is only a valid *index* into a FD list actually attached to the D-Bus message via SCM_RIGHTS, and this convenience function never attaches one. The controller must instead build the `CheckAuthorization` method call itself using lower-level `GDBusConnection` primitives that support an attached `GUnixFDList` (`g_dbus_connection_call_with_unix_fd_list_sync()` or its async equivalent) — consistent with, and now extending, this document's already-established decision (§2.5) to call `CheckAuthorization`/`CancelCheckAuthorization` directly rather than through `pkcheck`. |
  | Failure behavior | The controller constructs the `PolkitUnixProcess` Subject via **`polkit_unix_process_new_pidfd(pidfd, uid, gids)`** — a real, dedicated constructor (confirmed by direct inspection of polkit 124's `polkitunixprocess.c`, fetched for this correction) that takes **only** `pidfd`, `uid`, and `gids` — no `pid`/`start_time` parameters at all, removing the internal inconsistency an earlier draft had (attributing start-time to peer credentials that don't supply it). Source-checked: `constructed()` sets `pidfd_is_safe = TRUE` specifically when a pidfd is already present *at construction time* — a comment in the source states the reasoning literally: `"We didn't open it ourselves here, so we must have got it from D-Bus, mark it as safe to use."` **The controller must therefore never use the post-construction `pidfd` property setter to attach the pidfd** — `polkit_unix_process_set_pidfd()`, source-checked, explicitly does *not* set `pidfd_is_safe` (it exists to let advanced callers manage the flag themselves) and additionally *clears* it if replacing an already-set descriptor. Using the setter after a plain constructor — the round-5 correction's own approach — would have left `pidfd_is_safe` permanently `FALSE`, causing this design's own fail-closed rule to reject every legitimate request, exactly as Council found. The Subject is then serialized via `polkit_subject_to_gvariant()` (a real library function, source-checked to correctly emit a GVariant `'h'` handle for a pidfd-bearing Subject) and passed into a manually-constructed `CheckAuthorization` call, with the pidfd itself attached to that call's own `GUnixFDList` (not the constructor call, and not a separate message) — the handle's index must correspond to the pidfd's actual position in that specific list. If `pidfd_is_safe` reports `FALSE` after construction (pidfd support unavailable or the fd itself was invalid), the controller **fails closed**: `DENIED: subject_unresolvable` — never falling back to `polkit_unix_process_new_for_owner()`'s plain PID+start-time path, which polkit's own documentation calls "now known broken." |
  | Affected interactions | Removes the `/proc/self/fdinfo`/`/proc/<pid>/stat`/`kcmp` resolution chain entirely (unchanged from the round-5 correction). **New**: because the controller now builds its own D-Bus method calls rather than using `polkit_authority_check_authorization()`, it also generates its own `cancellation_id` string directly as a call argument — source-checked: the convenience API's own `cancellation_id` is *library-generated* (an internal counter, `"cancellation-id-%d"`), never caller-suppliable, which would have silently defeated §2.5's design of using the controller's own `audit_attempt_id` as the cancellation identifier had the convenience API been used as the round-5 correction assumed. |
  | Test oracle | A7 (§7, revised below) must assert: (a) a legitimate, live peer's `pidfd-is-safe` reports `TRUE` (via `polkit_unix_process_new_pidfd()`, not the setter) and the check proceeds normally; (b) a peer that exits and has its PID reused before the check runs either still resolves correctly or fails closed, never silently substituting the replacement process; (c) the pidfd is actually retrievable on polkitd's side via the attached `GUnixFDList` at the index the Subject's GVariant names — a stub/mock D-Bus peer can verify the FD list is genuinely attached and the index is correct, without requiring a live `polkitd`. |
  | Evidence status | **Source-checked** (polkit 124's actual C source — `polkitunixprocess.c`, `polkitauthority.c`, `polkitsubject.c` — fetched and quoted directly for this correction, per Council ruling SS173's own citations) for the constructor, the safety-flag logic, the setter's behavior, the convenience API's lack of FD-list attachment, and the GVariant handle serialization/deserialization mechanism. **Proposed** (internally consistent, not yet experimentally observed against a real polkit ≥124 installation, nor independently closed by a further review) for the overall end-to-end sequence as a working whole. |
- **Action**: `org.jarvis.controller.autonomy.raise`, a new polkit action id, declared in a root-owned
  **`.policy` XML file** (not a `.rules` JavaScript file — **correction, Independent Review round 2,
  finding 14**: polkit *actions* are declared in XML `.policy` files; JavaScript `.rules` files provide
  the *evaluation logic* that decides the result for an already-declared action — an earlier draft
  conflated these two, distinct file types). **This action's declaration must also carry the
  `org.freedesktop.policykit.owner` annotation naming `jarvis-controller`** — **correction, Independent
  Review round 2, finding 5**: polkit restricts which caller identity may even *query* authorization for
  a Subject belonging to a different UID than the caller (here: the controller, running as
  `jarvis-controller`, querying on behalf of a Subject that is the `jarvis` process) to identities polkit
  itself trusts for that action — without this annotation (or an equivalent privilege arrangement),
  installing the rule alone would not make the check function at all; the query could fail before any
  operator authentication is even attempted. Same installation directory shape this repo's F-046 remedy
  already established — `campaigns/H0-recovery-privilege/policy/`.
- **Details**: a string-keyed map carrying `from_level`, `to_level`, `request_id`, `known_generation` —
  passed via polkit's own message-interpolation mechanism. **Correction (Independent Review round 2,
  finding 14): the actual substitution syntax is `$(key)`, not `%{key}`** — an earlier draft's syntax was
  simply wrong and, if followed literally by a future implementer, would leave the operator's prompt
  showing the literal placeholder text rather than the real transition values, silently defeating the
  entire point of binding the request to specific values.
  **Correction (Independent Review round 3, finding 8 — factual error, verified against upstream source):
  round 2's fix still misassigned *which* polkit artifact is responsible for rendering that message.**
  Polkit obtains the displayed message from the action's own `.policy` declaration (or a
  controller-supplied `polkit.message` at check time), then expands `$(key)` properties into it — the
  `.rules` JavaScript file's job is exclusively to decide the authorization *result* (GRANT/DENY), never
  the displayed *message*. An earlier draft's requirement that "the installed rule... actually use that
  interpolation" pointed at the wrong file. **Corrected: the transition-bearing, `$(key)`-interpolated
  message is a required property of the action's `.policy` XML declaration** (or of a controller-supplied
  `polkit.message` string passed alongside the `CheckAuthorization` call, per the Authority API) — **not**
  something the separate `.rules` authorization-logic file can satisfy or is responsible for. A future
  implementation must verify the *rendered prompt itself* shows the real transition values, not merely
  that `details` were passed and a `.rules` file happens to reference them.
- **Authority**: `polkitd`, running as root, evaluating the Subject+Action+Details against the installed
  rule.
- **Mechanism**: the controller itself — it is the sole caller of the authorization check
  (`pkcheck`/the `CheckAuthorization` D-Bus method) and the sole component that performs the resulting
  state write if authorized. `jarvis` never calls into polkit itself and never sees a raw polkit result
  it could relay or spoof — it only ever sees the controller's own `GRANTED`/`DENIED`/`TIMEOUT` response.
- **Authentication agent**: the interactive prompt-handling component, registered per session/seat by
  the operator's own environment — a genuinely different component from a non-interactive rule (a `.rules`
  JS policy that returns `polkit.Result.AUTH_ADMIN`/`AUTH_SELF` unconditionally for a matching Subject,
  with no human prompt at all — **correction, Independent Review round 2, finding 14: `AUTH_ADMIN` itself
  still requires the querying identity to separately authenticate as an administrator; it is not a
  "grant with no authentication" result. There is no `NOT_AUTHORIZED` member of `polkit.Result` at all** —
  an earlier draft's finding-2 correction listed it as a valid non-retained result value alongside
  `AUTH_ADMIN`/`AUTH_SELF`/`NO`; corrected here to remove it — the real non-retained values are `YES`,
  `NO`, `AUTH_SELF`, `AUTH_ADMIN` (each requiring the stated authentication), with `_KEEP` variants of
  `AUTH_SELF`/`AUTH_ADMIN` being the retained ones this design's finding-2 correction already, correctly,
  prohibits).
  For that non-interactive path specifically, the "operator authorized this" guarantee shifts entirely
  onto how tightly the rule scopes its Subject match, which is real, unresolved deployment/policy design
  this document does not — and, being inherently environment-specific, likely cannot — fully specify in
  the abstract (named explicitly in §8, not glossed over). Separately: a service-account Subject does
  **not** automatically route an interactive prompt to any particular human's session — `pkcheck`
  dispatches to whichever authentication agent is registered against the *selected process* per polkit's
  own resolution rules, which for a `UnixProcessSubject` constructed from the controller's own
  request-handling (not from any interactive login session) may have **no** agent registered at all,
  meaning the interactive path may not function without additional, not-yet-designed deployment
  configuration binding the check to a real operator's session. This is a genuine open design item, added
  to §8.
  **Correction (Independent Review round 2, finding 3 — genuine security gap, sharpening rather than
  merely restating the item above): an earlier draft's threat-model dependency (ii), below, claimed
  agent-registration is "not reachable or impersonable by a process running as `jarvis`" partly on the
  grounds that "nothing in `jarvis`'s process runs a registered polkit agent" today.** Direct
  cross-reference against polkit's own upstream implementation
  (`polkit_backend_interactive_authority_register_authentication_agent()`) shows this does not hold under
  threat model (b): the function accepts a Unix-process Subject and permits registration when the
  registering caller's identity matches the Subject's — meaning **a sufficiently compromised `jarvis`
  process could, in principle, attempt to register itself (or a process it controls) as an authentication
  agent for its own Subject**. This does not itself forge a successful password authentication (an agent
  still has to actually produce a valid credential to `polkitd`), but it invalidates the stronger premise
  that the *interactive prompt itself* is necessarily presented by trusted, `jarvis`-independent
  infrastructure — a compromised `jarvis` could, at minimum, attempt to intercept or spoof what the
  "prompt" shows if no independent, already-registered agent gets there first. **This does not have a
  clean fix within this document's scope** — establishing agent *integrity*, not merely agent
  *reachability*, is a deployment/infrastructure question (e.g. ensuring a legitimate agent is already
  registered on a real operator's session before the controller ever starts, and that polkit's own
  registration-priority rules favor it) this design cannot resolve in the abstract. Corrected framing: (ii)
  below is weakened from "not reachable or impersonable" to "not reachable under model (b) **provided** a
  legitimate agent is already registered and correctly prioritized — an assumption this document
  disclose as unverified, not a guarantee it establishes," and the open item above (agent/session routing)
  is broadened in §8 to include agent *integrity*, not just *routing*.
  **Correction (Council ruling SS165, item 5 — "an assumption a legitimate agent is correctly prioritized"
  is not itself a design; a supported confirmation path is required).** The two corrections above leave
  agent routing and integrity as disclosed, *unverified* assumptions rather than a specified mechanism —
  accurate as far as they went, but Council's ruling is explicit that a deployment assumption is not a
  substitute for naming a real, checkable confirmation path, even one bounded to deployment-time (not
  runtime-cryptographic) verification. **Corrected: the controller's own systemd unit declares
  `Requires=jarvis-controller-auth-agent.service` and `After=jarvis-controller-auth-agent.service`**, where
  the latter is a new, root-installed, dedicated (not general-desktop) polkit authentication agent unit,
  bound to a specific, physically-controlled operator console/session named at deployment time — not a
  general assumption that "some" agent is registered somewhere. This gives a real, checkable ordering
  guarantee systemd itself enforces: the controller's own unit will not even start until the named agent
  unit is reported active, so the controller never begins accepting `RequestAutonomyRaise` connections
  before a specific, named, root-installed agent already holds registration. **This narrows, but does not
  eliminate, finding 3's own residual risk above**: it does not, by itself, prove polkit's own internal
  registration-priority rules will keep dispatching to *this specific* agent for the life of the
  controller's process, nor does it prevent a later, additional registration attempt by a compromised
  `jarvis`-controlled process from being *attempted* — only that the legitimate agent is guaranteed to
  already be registered *before* the controller (and therefore before any raise attempt) can occur at all,
  which is the concrete, checkable half of "correctly prioritized" this design can actually establish
  without inventing new polkit-internal verification machinery. **Refusal behavior**: additionally, at its
  own startup (not merely relying on systemd's unit ordering), the controller performs a direct `systemctl
  is-active jarvis-controller-auth-agent.service` check and refuses to serve any RPC at all if it does not
  report `active` — the same fail-closed convention §3.7 already establishes, applied here to a
  precondition this document had not previously named as independently checkable. The deeper,
  structurally-unresolvable half of finding 3's disclosure — whether a *different*, illegitimate
  registration could still occur *after* this point, and how polkit's own internal priority rules would
  then resolve a conflict between two registered agents — remains explicitly OPEN (§6/§8), consistent with
  Council's own framing that a full closed-form proof is not being asked for here.
  **Correction (Independent Review round 4 / `HANDOVER.md` SS167, finding 3 — genuine gap: systemd unit
  state proves the agent *process started*, not that it *registered with polkit*; and a session-bound agent
  does not bind `jarvis`'s own process Subject specifically).** Two distinct defects in the correction
  above, both real: (a) `Requires=`/`After=` plus `systemctl is-active` prove the agent's systemd unit is
  running — with the default `Type=simple`, systemd marks a unit "active (running)" as soon as `fork()`/
  `exec()` succeeds, before the agent process has necessarily completed its own
  `RegisterAuthenticationAgent` D-Bus call to `polkitd`; the controller's startup check could therefore pass
  against an agent process that started but has not yet (or never successfully) registered. (b) Binding the
  agent to "a physically-controlled operator console/session" does not bind it to `jarvis`'s own specific
  polkit Subject — polkit's own agent-resolution order checks a **process-specific** agent registration
  before falling back to a **session-level** one, and permits a *different* identity to register a
  process-specific agent for a Subject the session agent does not exactly match; a compromised `jarvis`
  registering a process-specific agent scoped to its *own* Subject would not collide with a
  differently-scoped session-level registration and, per polkit's own priority order, would win regardless
  of which registered first. **Corrected, addressing both:**
  1. **Registration-confirmed readiness, not process-started readiness.** The agent unit is changed from
     the implicit `Type=simple` to `Type=notify`, and the agent's own startup code calls `sd_notify
     (READY=1)` **only after** its `RegisterAuthenticationAgent` D-Bus call has returned success — not
     merely after the process has started running. `systemctl is-active` (and the controller's own
     `Requires=`/`After=` ordering) then genuinely means "registration confirmed," closing defect (a)
     without inventing any new polkit-facing verification.
  2. **Process-specific, Subject-exact pre-registration, not session-level registration.** Because `jarvis`
     runs as a long-lived systemd service with a stable PID and start-time for its entire runtime (not
     re-forked per request), the legitimate agent registers itself as a **process-specific** agent scoped
     to `jarvis`'s own exact, live Subject — **corrected (Council ruling SS173): resolved via the same
     `SO_PEERPIDFD`/native-`pidfd` mechanism §2.4's round-5 correction establishes, not the superseded
     `/proc`-based `(pid, start-time)` resolution this sentence originally named** — at the
     agent's own startup, which the controller's `Requires=`/`After=` ordering (item 1, above) guarantees
     happens before the controller accepts any connection. Polkit's own registration logic **rejects a
     duplicate registration for the same exact Subject** (per its documented behavior) — so once the
     legitimate agent holds this exact-Subject registration, a compromised `jarvis` process attempting to
     register a *second*, competing process-specific agent for that identical Subject fails outright as a
     duplicate, rather than merely losing a priority contest it might otherwise win. This closes defect (b)
     for the concrete, stated deployment model (a stable, long-lived `jarvis` process), not for an
     unbounded general case.
  **Disclosed residual, not claimed closed**: if `jarvis` itself restarts (crash or otherwise), its PID and
  start-time change, and the legitimate agent's pre-registration — scoped to the *old* Subject — no longer
  matches the *new* one, reopening a window until the agent re-registers against the new Subject. This
  design names, as a requirement rather than solving it here, that the agent must watch `jarvis.service`'s
  own restart events (e.g. via a D-Bus `PropertiesChanged` listener on its `ActiveState`, or an
  `ExecStartPre=` hook on `jarvis.service` itself) and re-register immediately on every restart; the exact
  re-registration latency during that window is a disclosed, bounded timing gap, not a closed guarantee —
  added to §6/§8 as its own named item, distinct from the broader, already-disclosed agent-integrity
  question this correction narrows but does not fully resolve.
  **Correction (Independent Review round 5 / `HANDOVER.md` SS170, finding 3 — genuine gap Council will not
  let this document silently narrow: the fix above covers exactly one Subject, but §1.2/Pr2's own
  already-accepted admission model allows other processes sharing the `jarvis` UID to authenticate at the
  channel layer too).** §2.1's authentication is per-UID, not per-process (Pr2, §7, already Council-accepted
  as a named, disclosed boundary for *channel authentication generally*) — a child process spawned by
  `jarvis` (e.g. via `core/codex_cli_dispatcher.py:234`) can open a socket connection and pass §2.1's check
  exactly as the daemon itself would. The Subject-exact registration fix above only protects the *one*
  Subject it was registered for (the long-lived daemon); it says nothing about what happens if a *different*,
  also-legitimately-UID-admitted process attempts a `RequestAutonomyRaise` with its own, different Subject —
  no competing-registration collision would even occur, since polkit would treat it as a request for an
  entirely different, never-before-seen Subject, requiring its own agent resolution (which could fall
  through to session-level routing, or to no agent at all, per the original, broader disclosed gap this
  correction was meant to narrow). **This document does not resolve this by itself — per Council ruling
  SS171 ("any proposal to narrow admission requires explicit Council decision"), it presents one concrete
  option for Council to rule on, rather than silently expanding scope or silently accepting the gap:**
  - **Option A (proposed): narrow admission for `RequestAutonomyRaise` specifically, not the channel
    generally.** The controller additionally checks — using the same `pidfd`/`pidfd-is-safe` mechanism
    §2.4's finding-1 correction establishes — that the connecting peer's Subject matches *exactly* the one
    pre-registered, stable daemon Subject the agent is bound to; any other `jarvis`-UID peer attempting a
    raise is refused with `DENIED: not_the_registered_process`, before polkit is even consulted. Every
    other RPC (`RequestAutonomyLower`, `RequestOccupancyRelease`, `RequestAutonomyRaiseCancel`, etc.) keeps
    the existing, broader, Pr2-accepted per-UID admission model unchanged — only the one RPC whose safety
    actually depends on a specific, pre-registered agent Subject gets the narrower check. This closes the
    gap completely for raises, at the cost of the daemon process itself being the only process that can
    ever initiate a raise (already true in this repo's actual deployment shape, where `jarvis` is a single
    long-running service, not a design assumption this narrowing newly introduces).
  - **Option B: accept the gap as a disclosed residual**, on the grounds that a compromised child process
    attempting this is a narrower, harder-to-reach case than a compromised daemon itself, and F-049's
    original characterization already treats this class of risk as conditional. Council's own SS171 ruling
    already signals skepticism toward this option ("cannot be silently excluded by assuming one stable
    daemon"), so it is presented for completeness, not as the Director's recommendation.
  **This document recommends Option A** — it is fully specified, reuses mechanism already established
  elsewhere in this correction (no new primitive), and closes the gap rather than merely narrowing it —
  but per this document's own standing discipline, does not select it unilaterally; Council rules.
  **RESOLVED (Council ruling SS173): Option A selected; Option B rejected.** `RequestAutonomyRaise`
  admission is narrowed to the exact daemon Subject covered by the trusted agent's current registration;
  every other RPC keeps the broader, existing per-UID admission. **Council also found the comparison/
  registration-validity protocol as specified incomplete** — it must additionally specify: how the
  controller obtains the currently-registered trusted Subject to compare against (not merely assert a
  comparison happens); refusal behavior throughout controller startup, `jarvis` restart, agent disconnect,
  and polkit restart, until protection is re-established (a successful startup notification must not be
  read as indefinitely valid); and the agent's own runtime identity/registration privileges. This remains
  open pending that completion — Council's selection settles *which* option, not that Option A's current
  specification is sufficient.
  **Completion, per Council ruling SS173's explicit requirement:**
  - **How the controller obtains the registered Subject to compare against**: rather than requiring the
    agent to publish its registration to the controller (a new coordination surface), the controller
    **independently resolves `jarvis.service`'s own current Subject at its own startup**, using the same
    mechanism finding 1 establishes (query `jarvis.service`'s `MainPID` via `GetUnit()`, obtain a pidfd for
    it via `pidfd_open()` at that moment — a plain, direct pidfd acquisition here, not a peer-connection
    one, since there is no socket connection to `jarvis` yet at controller startup). This locally-resolved
    Subject is what every subsequent `RequestAutonomyRaise` connection's own peer Subject (§2.1/§2.4) is
    compared against, via `kcmp(2)`-equivalent identity comparison **only after confirming both pidfds
    individually have `pidfd-is-safe`/liveness** — no cross-component protocol with the agent is required,
    since the controller's own independent resolution serves the same purpose the agent's registration
    serves for polkit.
  - **Refusal throughout controller startup, restart, disconnect, registration loss**: the controller
    tracks its cached expected-daemon-Subject as valid only while (a) it was successfully resolved at
    startup or re-resolved after a detected `jarvis.service` restart, **and** (b)
    `jarvis-controller-auth-agent.service`'s `ActiveState` is checked as `active` **on every raise attempt,
    not only once at controller startup** (extending §2.4's earlier startup-only check to a per-request
    one). If either condition fails — no successfully-resolved Subject cached, or the agent unit not
    currently active — the controller refuses every `RequestAutonomyRaise` with `DENIED:
    trusted_path_unavailable`, fail-closed, until both are re-established. A successful controller startup
    notification is explicitly **not** read as an indefinitely-valid state — condition (b) is re-verified
    per attempt specifically because startup success says nothing about the agent's *current* state.
  - **`jarvis.service` restart handling**: the controller watches `jarvis.service`'s own `ActiveState` (the
    same D-Bus `PropertiesChanged` mechanism the agent itself uses, per this section's earlier correction).
    On detecting a restart, the controller immediately invalidates its cached expected Subject (refusing
    all raises per the rule above) and re-resolves it against the new `MainPID` — but does not resume
    admitting raises until it has *also* independently reconfirmed the agent's own registration is current
    for the new Subject (via the agent-unit `ActiveState` check above; a stronger, direct confirmation that
    the agent's *registration* — not just its *process* — has caught up is not achievable without new
    agent-side instrumentation this document does not propose, and is named as a residual precision gap,
    narrower than the original undifferentiated restart-coordination window).
  - **Polkit restart handling**: `polkitd` restarting typically discards all agent registrations it held
    (a general polkit property, not specific to this design) — the controller treats a detected `polkitd`
    restart (via D-Bus `NameOwnerChanged` on `org.freedesktop.PolicyKit1`) identically to an agent-unit
    failure: refuse all raises until the agent-unit `ActiveState` check (which, per polkit's own behavior,
    would need the agent to have re-registered against the restarted `polkitd`) passes again.

**Answer to the order's required question (point 8):** *can a compromised JARVIS process construct a
request that causes the controller to raise autonomy without a legitimate operator authorization?*
**No, provided five dependencies hold, each named explicitly rather than left implicit** (a fifth is
added by this round's correction; item (ii) is also weakened from an earlier, overstated claim): (i)
`SO_PEERCRED` cannot be forged by a userspace process, including one running as `jarvis` (kernel
guarantee, holds under threat model (b) as scoped — does not hold if the *kernel* itself is
compromised, which is explicitly out of scope per SS157's model (c) boundary); **(ii), corrected
(Independent Review round 2, finding 3) — a legitimate authentication agent is already registered on a
real operator's session and correctly prioritized by `polkitd` before the controller ever issues a
check; this document discloses this as an unverified deployment assumption, not a guarantee it itself
establishes** (an earlier draft claimed agent registration was simply "not reachable or impersonable by
a process running as `jarvis`" — corrected because polkit's own registration API does not categorically
exclude a same-Subject registration attempt under arbitrary code execution); (iii) the controller
process itself is not running as `jarvis` and its own binary/config is not writable by `jarvis`
(enforced by §3, §6); (iv) the installed polkit rule must not grant a retained/cached authorization
result for this action (§2.5's finding-2 correction); and **(v), added by this round's correction — the
polkit action declaration carries the `org.freedesktop.policykit.owner` annotation required for the
`jarvis-controller` account to query authorization on behalf of a `jarvis`-owned Subject at all
(finding 5).**

**Correction (Independent Review round 1, finding 2 — genuine security gap, not merely a missing
assumption):** an earlier draft of this document stopped at (i)-(iii) and treated "the polkit grant is
consumed atomically with the state write" (§2.5, below) as sufficient to prevent reuse. **This
overlooked that polkit itself, independent of anything the controller does, can be configured to cache
an authorization decision** — `AUTH_ADMIN_KEEP`/`AUTH_SELF_KEEP` are real, documented polkit result
values meaning "grant this, and grant future checks of the same action for the same subject too, for a
bounded retention window, without re-prompting." A rule using either would let a compromised `jarvis`
exploit a **real, concrete attack an earlier draft did not consider**: an operator legitimately approves
one small raise (e.g. `OBSERVE`→`PROPOSE`); `jarvis` immediately reads the new generation and submits a
second `RaiseRequest` for a much larger jump (`PROPOSE`→`ACT_AND_REPORT`); the generation CAS (§2.3)
passes cleanly since it's a fresh, correctly-formed request; and polkit's own retained-authorization
window — not any cache the controller itself maintains — satisfies the second `pkcheck` without ever
involving the operator again. The controller's own "does not cache 'operator said yes'" promise (§2.5)
is real and true of the controller's *own* code, but it does not, and cannot, disable a caching behavior
that lives entirely inside `polkitd`. **This is now a required, binding constraint on the installed
rule, not left to deployment discretion**: the rule for `org.jarvis.controller.autonomy.raise` must
return only the non-retained result values (`YES`/`AUTH_ADMIN`/`AUTH_SELF`/`NO`, never the
`_KEEP` variants) — named explicitly here as a hard requirement any future implementation and its
adversarial test matrix (§7, test A6 is extended below) must verify, not merely hope the deployment gets
right. **Correction (Council ruling SS165, item 6 — reconciling normative text): an earlier version of
this sentence listed `NOT_AUTHORIZED` among the non-retained values, reintroducing exactly the erroneous
`polkit.Result` member §2.4's own earlier correction, above, already established does not exist.** Fixed
here to match that correction's enumeration exactly (`YES`/`AUTH_ADMIN`/`AUTH_SELF`/`NO`) — this was a
copy-forward inconsistency within the document, not a new technical claim.

### 2.5 Binding, freshness, replay, concurrency (points 9-12)

**Correction (Independent Review round 1, finding 11 — real concurrency/availability gap): an earlier
draft of this section held one `BEGIN IMMEDIATE` write transaction open for the entire, potentially
120-second (§2.7) duration of the interactive `pkcheck` round trip.** That single-transaction design has
two real problems the reviewer identified and this correction fixes: it blocks the controller's
*single-writer* database lock for the full prompt duration, meaning a legitimate, urgent
`RequestAutonomyLower` arriving during that window cannot be applied until the prompt resolves or times
out — a raise-in-progress should never be able to obstruct a lower, which is exactly backwards for a
safety-oriented design; and it left the freshness/rate-limiting story entirely unspecified for the
lock-held interval. **Corrected, two-phase protocol:**

1. **Phase 1 — read and authorize, no lock held.** The controller performs §2.2's validation and §2.3's
   current-state check (`from_level`/`known_generation` match) as a plain, non-exclusive read. If both
   pass, it calls `pkcheck` with the Subject/Action/Details from §2.4 and *waits* for the result — during
   this wait, **no database transaction is open at all**, so concurrent lowers, other reads, and even a
   different raise request's own Phase 1 may proceed freely.
2. **Phase 2 — short, exclusive re-validation and commit.** Once polkit returns `GRANTED`, the controller
   opens a **new**, short-lived `BEGIN IMMEDIATE` transaction and **re-runs §2.3's exact check again**
   (current level and generation *at this moment*, not the values observed before the prompt) before
   writing anything. If the state has moved since Phase 1 — a lower landed during the wait, or a
   different raise won a race — the grant obtained in Phase 1 is **discarded**, the request is `DENIED`
   with reason `state_changed_during_authorization`, and the caller must submit a fresh request (which
   will itself re-run Phase 1 against current state, including a fresh polkit check — a stale Phase-1
   authorization is never carried forward or retried against new state). If re-validation passes, the
   write (new level, incremented generation) happens inside this short transaction, which is structured
   after `CampaignStateStore.transition()`'s own `UPDATE ... WHERE generation=? AND ...` shape
   (`core/campaign_state.py:173-185`) rather than `AutonomyDial.set_level()`'s current single-guard
   critical section (`core/autonomy.py:110-131`, which checks only level ordering, carries no generation
   counter at all).
   **Correction (Independent Review round 4 / `HANDOVER.md` SS167, finding 6 — stale text: this sentence
   used to also claim the audit OUTCOME row commits "inside this short transaction" alongside the
   authority write.** §2.10's own correction (Independent Review round 1, finding 7) already established
   this is factually impossible — `AuditLog` opens its own, separate SQLite connection and transaction and
   cannot join an externally-supplied one — and corrected the sequencing accordingly (authority write, then
   a **separate** OUTCOME-row transaction immediately after). This sentence was never updated to match when
   that correction was added elsewhere in the document; fixed here by removing the "and the audit OUTCOME
   row... both happen" clause above. See §2.10 for the actual, correct sequencing.**

**Correction (Independent Review round 2, finding 12 — real completeness gap): the two-phase split above
closes state-*change* races (via the generation check) but does not, by itself, bound how much wall-clock
time may elapse between polkit granting authorization and Phase 2 actually committing — generation
equality proves "nothing else wrote in between," not "this grant is still fresh."** A Phase-2 handler
delayed by scheduling, a slow disk, or any other cause could commit against unchanged state arbitrarily
long after the operator actually approved it, which is a distinct property from the state-CAS check and
was not covered by it. **Corrected: Phase 1 records its own `authorized_at` timestamp the instant polkit
returns `GRANTED`; Phase 2's re-validation additionally requires `now - authorized_at` to be within a
short, separate grant-expiration window (proposed: 5 seconds — deliberately much tighter than the
30-second request-freshness window in §2.2, which bounds a different interval: how old the *original
request* may be before Phase 1 even starts, not how long a *live grant* may sit between Phase 1 and Phase
2).** If the grant has expired, Phase 2 discards it and denies with `grant_expired`, distinct from
`state_changed_during_authorization` — same remedy either way (submit a fresh request), but a distinct,
diagnosable reason.

**Correction (Independent Review round 3, finding 3 — genuine security gap: checking expiry at
`BEGIN IMMEDIATE` doesn't bound the *commit*, only the *check*).** `BEGIN IMMEDIATE` requests but does not
instantly guarantee the exclusive lock — under §3.7's DELETE-mode reader-lock contention (round 2, finding
11, still open), a `jarvis`-held read transaction can delay the actual commit well past the moment the
5-second expiry check ran, meaning a grant could still land after its nominal expiration once the lock
finally becomes available. **Corrected: the expiry check is re-evaluated immediately before the write
statement executes, after the exclusive lock is actually held — not only once, at transaction start.**
Concretely: Phase 2 opens the transaction with a bounded lock-acquisition timeout (reusing the same
`busy_timeout`-based approach named as one candidate fix for the DELETE-mode contention gap itself,
§3.7/§8), and re-checks `now - authorized_at` against the 5-second window a second time, right before
issuing the `UPDATE`, once the lock is confirmed held — closing the gap between "expiry looked fine when
checked" and "the write actually happened." This does not fully resolve the underlying reader-lock
contention itself (still open, §3.7/§8 item 12) but ensures that contention can no longer silently defeat
the expiry guarantee specifically.

**Correction (Council ruling SS165, item 2 — genuine gap: `BEGIN IMMEDIATE` does not itself establish the
exclusive lock the round-3 fix assumed it had by the time of the re-check).** In SQLite's rollback-journal
(DELETE) mode, `BEGIN IMMEDIATE` acquires a RESERVED lock immediately (blocking other *writers*, but not
blocking existing *readers*) — the EXCLUSIVE lock actually required to commit is not acquired until
`COMMIT` itself attempts to flush, and per §3.7's own already-disclosed reader-lock-contention gap, that
EXCLUSIVE acquisition can stall for as long as any `jarvis`-side read transaction (§3.4) stays open. Round
3's fix re-checked the 5-second expiry "right before issuing the `UPDATE`," which happens *before*
`COMMIT`, not at the moment the write actually becomes durable — so a `COMMIT` that stalls waiting for a
reader can still land arbitrarily late relative to the checked deadline, exactly the defect this document
is required to close, just moved one statement later rather than actually closed. **Corrected: the expiry
deadline is enforced as a `busy_timeout` bound on the transaction itself, not as a point-in-time check.**
Immediately before `BEGIN IMMEDIATE`, the controller computes the remaining budget (`remaining_ms = 5000 -
(now_ms - authorized_at_ms)`) and sets `PRAGMA busy_timeout = remaining_ms` on that connection before
attempting the write (or aborts immediately with `DENIED: grant_expired` if `remaining_ms <= 0`, never
issuing `BEGIN IMMEDIATE` at all). If either `BEGIN IMMEDIATE` or the subsequent `COMMIT` cannot obtain its
required lock within that bounded window, SQLite returns `SQLITE_BUSY` rather than blocking further; the
controller catches this and denies with `DENIED: grant_expired` — never retries past the deadline, and
never treats a `SQLITE_BUSY`-then-later-manual-retry as if the original grant were still live (a fresh
`RequestAutonomyRaise` is required, per §2.9's existing crash-recovery reasoning). This binds the guarantee
to the actual event that matters — **durable commit completion**, not a preceding statement's success —
and SQLite's own atomicity means a `busy_timeout` expiry never leaves a partial write (the same
atomic-commit property §2.9/§4.9 already rely on). This narrows, but does not by itself resolve, §3.7's own
separately-disclosed reader-lock-contention availability gap (full text below, after the next correction).

**Correction (Independent Review round 4 / `HANDOVER.md` SS167, finding 2 — genuine gap: a `busy_timeout`
set once before `BEGIN IMMEDIATE` does not bound the whole transaction, and a failed `COMMIT` was not
specified to clean up after itself).** `PRAGMA busy_timeout` governs how long SQLite's busy-handler waits
for a **specific** blocking lock acquisition attempt — it is not a cumulative, transaction-wide deadline.
Time spent executing the `UPDATE` itself (between `BEGIN IMMEDIATE`'s RESERVED-lock acquisition and
`COMMIT`'s EXCLUSIVE-lock acquisition), or any scheduling delay in between, is not deducted from the
`busy_timeout` value already set — a connection given `busy_timeout=5000` before `BEGIN IMMEDIATE` would,
if that call itself took 3 seconds to acquire its lock, still wait up to a *further* 5 seconds at `COMMIT`,
not the 2 seconds actually remaining of the original 5-second grant window. Separately: SQLite's own
documented behavior is that a `COMMIT` returning `SQLITE_BUSY` **does not roll back** — the transaction
remains open, still holding whatever lock it had (at minimum RESERVED, blocking every other writer) —
and the prior correction did not specify what the controller does with that still-open transaction.
**Corrected, in three parts:**
1. **The 5-second budget is enforced as a wall-clock deadline the controller tracks itself, re-applied at
   each lock-acquisition point — `busy_timeout` is the *mechanism* for one wait, not the *policy* for the
   whole transaction.** Immediately before `BEGIN IMMEDIATE`, the controller computes
   `remaining_ms = 5000 - (now_ms - authorized_at_ms)` and sets `PRAGMA busy_timeout = remaining_ms` (or
   denies immediately with `grant_expired` if `remaining_ms <= 0`, as before). **Immediately before
   `COMMIT`, the controller recomputes `remaining_ms` fresh against the same `authorized_at_ms` deadline**
   and re-applies `PRAGMA busy_timeout = remaining_ms` on the same connection before issuing `COMMIT` —
   so `COMMIT`'s own lock-wait is bounded by whatever budget genuinely remains at that moment, not a stale
   value computed before the `UPDATE` ran. If the recomputed `remaining_ms <= 0` at this point, the
   controller does not attempt `COMMIT` at all and proceeds directly to the rollback step below.
2. **What the 5-second guarantee actually bounds, honestly restated**: it bounds **lock-acquisition wait
   time** at both `BEGIN IMMEDIATE` and `COMMIT` — not the time SQLite's own storage layer takes to
   actually flush and fsync the write once the EXCLUSIVE lock is held. Once `COMMIT` successfully acquires
   that lock and begins the physical write, its completion time is bounded only by ordinary storage-layer
   latency — the same limitation every other durable SQLite write in this repo already has, not a new gap
   this correction introduces. This document does not claim a hard, real-time "durable within 5 seconds
   under all conditions" guarantee — the corrected claim is narrower and achievable: **the grant is denied
   if the required lock cannot be *acquired* within the remaining budget; once acquired, the write proceeds
   to normal completion**, matching Council's own guidance to "define an achievable expiry event" rather
   than promise more than `busy_timeout` can deliver.
3. **Cleanup on a busy `COMMIT`**: if `COMMIT` returns `SQLITE_BUSY` (the EXCLUSIVE-lock upgrade could not
   be obtained within the recomputed budget), the controller **issues an explicit `ROLLBACK`** on that
   connection before returning `DENIED: grant_expired` — releasing the RESERVED lock rather than leaving
   the transaction open and blocking every other writer indefinitely, which would otherwise turn a single
   expired grant into an unbounded denial-of-service against every subsequent request on that connection.
   If `ROLLBACK` itself is required and cannot immediately succeed (a defensive, expected-rare case), the
   controller closes and discards the connection entirely rather than reusing a connection left in an
   uncertain transactional state — a fresh connection is opened for the next request.
A8 (§7) is extended to specifically exercise the "budget consumed between `BEGIN IMMEDIATE` and `COMMIT`"
case (not just a `COMMIT`-time lock held throughout), and to assert the connection is left transaction-free
(via an explicit `ROLLBACK`) after a `grant_expired` denial caused by `COMMIT`-time contention specifically.

**Correction (Independent Review round 5 / `HANDOVER.md` SS170, finding 2 — two remaining gaps: no
monotonic clock specified, and `BEGIN IMMEDIATE` still defers the actual exclusion-establishing lock to
`COMMIT` rather than acquiring it up front).**
**Claim-to-evidence record (per Council ruling SS171, item 5):**
| Element | Content |
|---|---|
| Required property | The 5-second expiry deadline must be measured against a clock that cannot jump backward or be adjusted externally (a "wall-clock deadline" using `time.time()`-equivalent wall-clock time is vulnerable to NTP adjustment or manual clock changes extending or shortening the effective budget), and must be re-checked *after* the actual exclusion-establishing lock is held, not only before a lock that doesn't yet exclude readers. |
| Exact mechanism | POSIX `CLOCK_MONOTONIC` (via `time.monotonic()` in Python) is unaffected by wall-clock adjustments, only by system suspend on some platforms — an accepted, standard limitation for a 5-second interactive-adjacent deadline, not a new gap. Separately, SQLite's `BEGIN EXCLUSIVE` (as opposed to `BEGIN IMMEDIATE`) acquires the actual exclusionary lock immediately at `BEGIN` time in rollback-journal (non-WAL) mode. |
| Primary source | [SQLite `lang_transaction.html`](https://www.sqlite.org/lang_transaction.html) (fetched directly for this correction): *"EXCLUSIVE is similar to IMMEDIATE in that a write transaction is started immediately"*, and *"EXCLUSIVE and IMMEDIATE are the same in WAL mode, but in other journaling modes, EXCLUSIVE prevents other database connections from reading the database while the transaction is underway"* — this design uses `PRAGMA journal_mode=DELETE` (§3.4), i.e. exactly the "other journaling modes" case where `EXCLUSIVE` differs from `IMMEDIATE` and actually blocks readers immediately, not only at `COMMIT`. |
| Version dependency | None beyond SQLite's long-stable transaction-mode behavior; no version-specific risk here. |
| Assumptions | `time.monotonic()` (or the connection driver's equivalent) is used for all deadline arithmetic in this section, not `time.time()`/wall-clock timestamps — a correction to every "now_ms"/"authorized_at_ms" reference above, which did not specify which clock they meant. |
| Failure behavior | `BEGIN EXCLUSIVE` itself is now the single lock-acquisition point bounded by `busy_timeout` (computed from the monotonic deadline, as before) — if it cannot acquire the lock within budget, `SQLITE_BUSY` is returned at `BEGIN` time itself, before any `UPDATE` is even attempted, and the controller denies with `grant_expired` (no `ROLLBACK` needed in this specific case, since no transaction was ever successfully opened). Once `BEGIN EXCLUSIVE` succeeds, the deadline is checked one final time (monotonic clock, no lock-wait involved — a cheap comparison) immediately before issuing the `UPDATE`; if expired even though the lock was obtained in time, the controller issues `ROLLBACK` and denies with `grant_expired` — this is the "expiry event after actual exclusive-lock acquisition and before mutation" Council's ruling required. `COMMIT` still follows, but since the exclusionary lock was already held before the `UPDATE` ran, `COMMIT` itself should not need to wait for any *new* lock acquisition (only for the storage layer to flush, per the honest restatement in part 2, above) — the two-point recomputation this document previously specified (before `BEGIN IMMEDIATE` and again before `COMMIT`) collapses into two points around the *single* real lock-acquisition event (before `BEGIN EXCLUSIVE`, and again immediately before `UPDATE`), which is simpler and matches where the actual exclusion is established. |
| Affected interactions | Replaces every "`BEGIN IMMEDIATE`" reference in this section and §2.2/§2.11 with "`BEGIN EXCLUSIVE`"; the "recompute before `COMMIT`" step from the round-4 correction is superseded by "recompute before the `UPDATE`," since that is now the point immediately after the real lock is confirmed held. |
| Test oracle | A8 (§7, revised below) must assert `busy_timeout` is computed from `time.monotonic()`, not wall-clock time (inject a simulated backward wall-clock jump and confirm no effect on the deadline), and that `BEGIN EXCLUSIVE` — not `BEGIN IMMEDIATE` — is the statement actually issued. |
| Evidence status | **Source-checked** (SQLite documentation fetched and quoted directly) for the `BEGIN EXCLUSIVE` locking behavior; **proposed** for the monotonic-clock substitution (a standard, low-risk practice, not independently re-verified against this specific SQLite driver's exact `busy_timeout` interaction with a monotonically-tracked deadline). |

§3.7's
separately-disclosed DELETE-mode reader-lock-contention availability gap (a legitimate `Lower` could still
be blocked by the same contention, for up to its own, separately-configured `busy_timeout`) — that item
remains open (§3.7/§8 item 12); this correction's scope is limited to ensuring a *raise's* expiry guarantee
cannot be silently violated by it, converting a late, contention-delayed commit into an honest denial
rather than a late, unbounded grant.

This preserves the original binding property (**the polkit grant is requested with details bound to the
specific transition** — `from_level`, `to_level`, `known_generation`, `request_id` as polkit Details, per
§2.4's correction — and is **never reused across a state change**, since Phase 2's re-validation would
catch and discard a stale grant) while fixing the availability defect: the exclusive lock is now held
only for the brief re-validate-and-write step, never for the interactive wait.

A second, concurrent `RequestAutonomyRaise`'s own Phase 1 may proceed independently (polkit itself
serializes concurrent checks for the same Subject+Action per its own internal behavior — outside this
design's control and not relied upon); whichever's Phase 2 commits first advances the generation, and
the other's Phase 2 re-validation then correctly fails as `stale_generation`, not double-applied.
**Replay is not handled by a separate nonce cache**: because every write is generation-gated by an
explicit, monotonically-increasing `generation` column on the controller's own authority table (added by
the §2.2 correction; not present in `core/autonomy.py`'s current schema) — the identical mechanism
`CampaignStateStore.transition()` already uses and this repo's reviewers have already accepted for the
coordinator's occupancy resource (§4 reuses the same idiom for publishes) — a replayed identical request
naturally fails the generation check the moment the first copy has already succeeded, and the ABA case
named in §2.2 is closed because a value returning to a previously-seen level does not reset the
generation counter (`core/campaign_state.py:27-40`'s own "no delete, no reset" reasoning applies
identically here). The state itself, not a side table, is the replay guard.

**Rate limiting and revocation, named as still-open (order §14 — not silently resolved):** an earlier
draft referenced `rate_limited` as a possible denial reason (§2.8) without ever specifying a rate-limit
policy, and no mechanism exists here for an operator to cancel a Phase-1 request already in flight (e.g.
if submitted in error). Both are real, unresolved protocol-completeness gaps, added to §8 rather than
invented here.

**Correction (Council ruling SS165, item 5 — revocation/cancellation must be specified, not left open;
SS157 explicitly required it).** Pending-request revocation and late-response handling are now fully
specified; general rate-limiting for sequential (non-concurrent), repeated attempts remains genuinely open
(see below). **Cancellation RPC:**
```
RequestAutonomyRaiseCancel {
  protocol_version: uint
  audit_attempt_id: uuid4   # NOTE: an earlier version of this schema included the caller-chosen,
                             # reusable `request_id` here; a later revision removed the field entirely,
                             # relying on "at most one pending attempt per peer" instead of an explicit
                             # target. Corrected (Council ruling SS173, below): that revision permitted a
                             # delayed cancel to target the WRONG, newer attempt occupying the pending
                             # slot. This field now carries the controller-GENERATED `audit_attempt_id`
                             # returned by RequestAutonomyRaise's own immediate acknowledgment (see
                             # below) -- guaranteed unique per attempt, never reused, so a stale value
                             # can never match a different, newer attempt. This is the current,
                             # authoritative schema.
}
-> { cancelled: bool, reason: string | null }   # reason "no_pending_request" if this id is not the
                                                  # currently-pending attempt (already resolved or never
                                                  # existed);
                                                  # "already_resolved" if the pending attempt reached a
                                                  # terminal authorization-phase state before this arrived
```
Authenticated identically to a raise (peer credential, §2.1); no polkit gate needed, since cancelling can
only ever narrow what gets granted, never widen it (same category of reasoning as §2.6's lowers and
§4.8's releases). **Mechanism, corrected to use the real polkit API rather than the simplified
`pkcheck`-CLI framing used loosely elsewhere in this document**: the controller calls polkit's Authority
`CheckAuthorization` D-Bus method directly (not the `pkcheck` command-line wrapper, which exposes no
cancellation), passing a `cancellation_id` (the `RaiseRequest`'s own `request_id`, reused for this
purpose) as one of that method's real, documented parameters. On receiving `RequestAutonomyRaiseCancel`
for an in-flight `request_id`, the controller calls the corresponding `CancelCheckAuthorization
(cancellation_id)` method, which causes the original, still-pending `CheckAuthorization` call to return
promptly (a cancelled result) rather than the caller having to wait out the full interactive timeout
(§2.7). **Late-response handling, both directions**: (1) *cancel-then-late-grant*: even in the narrow
window between the cancel request being processed and `CancelCheckAuthorization` actually taking effect,
Phase 2's re-validation (above) additionally checks whether this `request_id` was marked cancelled before
committing — a grant that arrives despite cancellation is discarded, denied with reason `cancelled`,
exactly like a stale-generation or expired grant; (2) *timeout-then-late-grant*: symmetrically, if the
controller's own local timeout (§2.7) fires first, it now also calls `CancelCheckAuthorization` on its way
to returning `TIMEOUT` to the caller, rather than merely abandoning the D-Bus call while polkit keeps
evaluating it in the background — ensuring a grant can never surface after the caller has already been
told the request timed out. **Bounded pending-request handling**: the controller tracks at most one
in-flight Phase-1 request per authenticated peer identity at a time (in practice, one, since `jarvis` is a
single logical peer under this design's threat model, §1.2) — a `RaiseRequest` arriving while one is
already pending is rejected immediately with `DENIED: raise_already_pending`, requiring an explicit
`RequestAutonomyRaiseCancel` (or the pending request's own natural resolution/timeout) before a new one
may be submitted, rather than allowing unbounded concurrent pending prompts to accumulate. **General
rate-limiting for sequential, non-concurrent repeated attempts (e.g. an operator denying ten raises in a
row, then an eleventh being submitted immediately) remains genuinely unspecified** — the mechanisms above
bound *concurrent* pending state, not the *rate* of sequential attempts over time; this narrower residual
is named, not solved, and left in §8 rather than invented here under the same discipline the rest of this
document follows.

**Correction (Independent Review round 4 / `HANDOVER.md` SS167, finding 4 — genuine gap: the cancellation
design named the right polkit methods but left the actual local terminal-state contract and a real race
unspecified).** Three distinct defects in the correction above: (a) polkit scopes a `cancellation_id` to
the calling D-Bus connection's own internal bookkeeping — once `CheckAuthorization` has already completed
(a `GRANTED` result obtained but not yet processed by the controller), a subsequent
`CancelCheckAuthorization` call for it simply returns an error (the pending entry is already gone); the
prior text implied cancellation itself makes a completed grant "not happen," which is not what the D-Bus
call actually does. (b) No serialization was specified between a `RequestAutonomyRaiseCancel` arriving and
Phase 2's commit decision proceeding concurrently — an unspecified race, not merely an unlikely one. (c)
Reusing the caller's `request_id` as the `cancellation_id` conflicts with §2.10's own established
correction that `request_id` is not the real, non-colliding correlation key (`audit_attempt_id` is).
**Corrected, addressing all three:**
1. **The local terminal-state check — already present in Phase 2's re-validation — is the actual,
   load-bearing correctness guarantee; `CancelCheckAuthorization` is an optimization to shorten the
   interactive wait when it can, never something correctness depends on.** Whether the D-Bus cancellation
   call itself succeeds, fails, or is a no-op is irrelevant to whether a cancelled request can still commit
   — that guarantee comes entirely from Phase 2 refusing to proceed once the local state says `CANCELLED`,
   independent of what polkit's own bookkeeping reports. This document's prior framing did not make this
   dependency (or its absence) unambiguous; it does now.
2. **An explicit per-attempt local state machine, keyed by `audit_attempt_id` (§2.10's correction), not the
   caller-suppliable `request_id`.** Each Phase-1 invocation's state is exactly one of `PENDING`,
   `GRANTED`, `DENIED`, `TIMEOUT`, or `CANCELLED`, stored server-side under the controller's existing
   single-writer critical section (§2.5, above). The transition into any terminal state (`GRANTED`,
   `DENIED`, `TIMEOUT`, or `CANCELLED`) is a **compare-and-set from `PENDING` only** — whichever of the
   polkit callback (attempting `PENDING`→`GRANTED`/`DENIED`) or an incoming `RequestAutonomyRaiseCancel`
   (attempting `PENDING`→`CANCELLED`) wins the race acquires the state; the loser's action becomes a no-op
   rather than an unspecified interleaving. Concretely: if cancellation wins, a subsequently-arriving
   polkit `GRANTED` callback is discarded without ever reaching Phase 2 (superseding the earlier framing
   that relied only on Phase 2's pre-commit check — that check remains as defense-in-depth, but the CAS
   here prevents Phase 2 from ever being reached at all in the ordinary case); if the polkit callback wins
   first, a subsequently-arriving cancellation returns `{cancelled: false, reason: "already_resolved"}` —
   an explicit, defined outcome for exactly the case round 4's finding named as previously undefined.
3. **`RequestAutonomyRaiseCancel`'s own `cancellation_id`** (passed to `CancelCheckAuthorization`) is the
   controller's internal `audit_attempt_id` for the targeted attempt, not the caller-supplied `request_id`
   — resolved by looking up the caller-supplied `request_id` against the currently-pending attempt's
   metadata (§2.10 already records `request_id` as a metadata field on each attempt, even though it is not
   the correlation key), consistent with §2.10's own established distinction between the two identifiers.
L1-L3 (§7) are extended to specifically exercise the CAS race (a cancel and a polkit `GRANTED` callback
arriving in both possible orders) and the `already_resolved` outcome, not merely the single-order case
originally described.

**Correction (Independent Review round 5 / `HANDOVER.md` SS170, finding 4 — two remaining gaps: the wire
RPC still identifies an attempt by the reusable `request_id`, not the correlation key that actually
disambiguates it; and the state machine's terminal `GRANTED` state was never reconciled with Phase 2's own,
separate denial paths).**
1. **Wire-level targeting.** **Correction (Council ruling SS173 — the round-5 "no ID needed" fix does not
   prove attempt-specific targeting, only that it happens to work in the common case).** Dropping
   `request_id` and cancelling "whichever attempt is currently pending" is not equivalent to cancelling *a
   specific attempt*: if a cancel intended for attempt A is delayed (e.g. a slow network path on a
   real deployment, or simply an operator's own hesitation) until after A has already resolved and a
   *different* attempt B has become the new pending one, "whichever is currently pending" now names B, not
   A — the delayed cancel would incorrectly cancel B. Removing the identifier changed what the operation
   means; it did not make targeting attempt-specific. **Corrected: `RequestAutonomyRaise` returns an
   immediate, synchronous acknowledgment carrying the controller's own `audit_attempt_id`** — sent as soon
   as the request passes §2.2's validation and enters Phase 1 (before blocking on the interactive polkit
   wait) — `{ accepted: true, audit_attempt_id: uuid4 }`, distinct from, and sent before, the eventual
   terminal outcome (`GRANTED`/`DENIED`/`TIMEOUT`/`CANCELLED`/a final Phase-2 outcome), which the controller
   sends as a second, later message on the same still-open connection once Phase 1/2 actually resolves (a
   raw Unix domain socket protocol has no difficulty framing two response messages instead of one; this
   requires no new transport). **`RequestAutonomyRaiseCancel`'s schema is restored to carry
   `audit_attempt_id: uuid4`** (not the original, reusable, caller-chosen `request_id` — the
   controller-*generated*, guaranteed-unique-per-attempt id the acknowledgment just supplied), authenticated
   identically (peer credential). Because `audit_attempt_id` is generated fresh per Phase-1 invocation and
   never reused (§2.10's own established property), a delayed cancel naming a stale id can never match a
   newer, unrelated attempt that happens to occupy "the current pending slot" — it either matches the
   *exact* attempt it names (if still pending) or returns `{cancelled: false, reason: "no_pending_request"}`
   /`"already_resolved"`, never a different attempt's outcome. The same `audit_attempt_id` is what the
   controller passes as `CheckAuthorization`'s `cancellation_id` — consistent throughout, and, per this
   section's own polkit-transport correction above, controller-generated directly as a call argument to the
   manually-constructed D-Bus call, not left to a convenience-API-generated value.
2. **Terminal-state semantics, corrected to distinguish authorization-phase from final-outcome states.**
   The state machine's states (`PENDING`/`GRANTED`/`DENIED`/`TIMEOUT`/`CANCELLED`) are renamed and
   reorganized into two tiers to remove the conflict Council identified: **authorization-phase** states
   (`PENDING` → `AUTHORIZED` or `AUTH_DENIED` or `AUTH_TIMEOUT` or `CANCELLED`, transitioned by CAS exactly
   as before) record only *what polkit said*, and are never themselves the RPC's final response. Phase 2
   (§2.5, above) then computes the actual **final outcome** — `committed`, `denied_stale_generation`,
   `denied_stale_from_level`, `denied_expired`, or (mapping the authorization-phase states that never
   reached `AUTHORIZED`) `denied_operator`/`timeout`/`cancelled` — from the authorization-phase state plus
   its own re-validation, and this final outcome, never the intermediate `AUTHORIZED` state, is what the
   RPC actually returns to the caller and what the audit OUTCOME row (§2.10) records. This directly answers
   Council's question: these are authorization-phase states, and their relationship to final RPC outcomes
   is now explicit rather than left for a reader to infer.
L1-L3 (§7, revised below) are updated to match the simplified, ID-less cancellation schema and the
two-tier state model, in addition to the CAS-race coverage already present.

### 2.6 Lowers, handled by a separate, simpler RPC

**Correction (Independent Review round 1, finding 10 — completeness gap): an earlier draft of this
section asserted a mirrored behavior without ever specifying `RequestAutonomyLower`'s actual request
shape or write algorithm**, leaving open exactly the hazard the reviewer named: a design that decided
"is this a lower" by comparing the requested target against a **caller-supplied** (and therefore
potentially stale) claimed current level, rather than the controller's own fresh read, could misapply a
delayed request in a way that does not track true current state. **Corrected, explicit design:**

```
LowerRequest {
  protocol_version: uint
  request_id:        uuid4
  to_level:           AutonomyLevel name (string)   # NOTE: no from_level, no known_generation --
                                                       # neither is needed, and requiring them would
                                                       # reintroduce a staleness check this RPC
                                                       # deliberately does not need (see below)
  requested_at:       float, unix time
}
-> { applied: bool, level: AutonomyLevel name, generation: int, reason: string | null }
```

Authenticated identically to a raise (peer credential, §2.1) but **never polkit-gated** — mirroring
`set_level()`'s existing unconditional-lower behavior (`core/autonomy.py:116`: `if level > current and
not operator` — a lower never hits that branch today). Inside a single short `BEGIN IMMEDIATE`
transaction (no Phase-1/Phase-2 split needed, since there is no interactive step to wait for), the
controller reads **its own fresh current level** and applies the write **only if `to_level` is strictly
less than that freshly-read value** — the comparison is always against the controller's own
just-read truth, **never against any value the caller supplies**, which is exactly what makes this RPC
safe to leave both un-authenticated-by-polkit and staleness-check-free: because the controller alone
decides "lower or not" at write time using its own live state, a delayed/replayed `LowerRequest`
targeting a level that turns out to be *not* actually below current-at-processing-time is simply
rejected (`applied: false, reason: "to_level not below current level"`) rather than misapplied — there
is no code path by which processing a stale `LowerRequest` could raise the level, regardless of how
delayed it is or what the world looked like when it was formed. On success, the generation is
incremented exactly as a raise's does (§2.11) — **every successful write increments generation,
lowers included**, correcting an earlier draft's loose "every write is generation-gated" phrasing that
was true in spirit but unsupported by an actual specified mechanism for this RPC. This keeps "JARVIS
may lower autonomy freely" true under the new architecture, not silently regressed into requiring
operator involvement for a safety-positive action.

### 2.7 Timeout behavior (point 13)

If `pkcheck` does not return within a bounded window (proposed: 120 seconds, a typical
interactive-prompt timeout order of magnitude — Council may set the real number), the controller
returns `TIMEOUT` to the caller, distinct from `DENIED` (a timeout is "no answer was obtained," not "an
operator said no" — the distinction matters for anyone reading the audit trail later). No state change
on timeout.

### 2.8 Denial behavior (point 14)

`DENIED` is returned with a machine-readable reason (`stale_from_level`, `malformed_request`,
`schema_version_mismatch`, `operator_denied`, `rate_limited` — see §6 residual-risk note on rate
limiting). No state change. An audit row is written regardless (§2.10) — a denial is itself evidence,
not a non-event.

### 2.9 Crash behavior (point 15)

- **Controller crashes before the SQLite commit**: nothing persisted — SQLite's own atomic-commit
  guarantee (already relied on by every durable-state module in this repo) means either the full
  transaction lands or none of it does. On restart, current level is exactly what it was before the
  request.
- **Controller crashes after commit but before responding to `jarvis`**: `jarvis`'s IPC call times out
  client-side. The caller does **not** blindly retry the same `request_id`'s effect — it re-reads
  current level (§3.4's cheap read-only path) first. If the state already reflects the intended raise,
  no further action needed; if not, a fresh `RequestAutonomyRaise` with a **new** `request_id` may be
  submitted, which is safe because §2.3's freshness/current-state check runs again from scratch — this
  design deliberately does not attempt request-level idempotency/deduplication, because state-level CAS
  already provides the equivalent safety property without needing a dedup cache to itself be made
  crash-durable.

### 2.10 Audit behavior (point 16)

Every `RaiseRequest` — regardless of outcome — produces INTENT/AUTHORIZATION/APPROVAL/OUTCOME rows in
the controller's **own** hash-chained audit log (§1.4, mechanism detail in §6.3), reusing
`core.audit_log.AuditLog`'s existing four-phase model and schema unmodified, instantiated against a
controller-owned file. This is deliberately **not** the same `jarvis_audit.db` file `jarvis` itself
writes to — see §6.3 for the compositional finding that motivates this separation.

**Correction (Independent Review round 1, finding 7 — verified factual error): an earlier draft of this
document (in §2.11, below) claimed the authority-state write and the audit OUTCOME row commit inside
"the same transaction."** Direct re-inspection of `core/audit_log.py` shows this is not achievable by
reusing `AuditLog` unmodified as claimed: `AuditLog._connect()` (`core/audit_log.py:174`) opens its
**own** SQLite connection to its **own** database file, and `_append()` (`core/audit_log.py:386`)
performs its **own** `BEGIN IMMEDIATE`/`COMMIT` internally — its public recording methods accept no
externally-supplied transaction to join, and two separate SQLite connections to two separate database
files cannot share one atomic commit without a cross-database mechanism this design never specified (a
bare `ATTACH DATABASE` does not itself establish crash atomicity across two independently-managed WAL
files either). **Corrected design: the two writes are accepted as genuinely separate, non-atomic
transactions, and the controller relies on `AuditLog`'s own already-existing, already-documented
crash-recovery semantics rather than a false shared-atomicity claim.** Per this repo's own established
four-phase convention (`CLAUDE.md`'s own summary: "`UNKNOWN` (intent without outcome, indicates crash
mid-action)"), the sequencing is: **INTENT** written to the controller's audit log at the start of Phase
1 (§2.5); **AUTHORIZATION** written once the polkit result is known; the authority-state write (§2.11)
happens next, in its own short transaction (§2.5's Phase 2); **OUTCOME** is written last, in a separate
audit-log transaction immediately after the authority write commits. If the controller crashes between
the authority commit and the OUTCOME write, the audit log correctly shows INTENT/AUTHORIZATION with no
OUTCOME for that `request_id` — which `AuditLog`'s own existing, already-reviewed semantics already
define as `UNKNOWN`, requiring human disposition, exactly the crash-mid-action signal this repo's audit
model was built to produce. **This is not a new mechanism invented to patch the gap — it is the
pre-existing four-phase model working exactly as designed once the false "one shared transaction" claim
is removed.** The remaining, honestly-named residual: an OUTCOME row can be missing for a state change
that *did* land (rather than a state change that didn't happen at all) — distinguishable, on recovery,
by comparing the audit log's last-known level against the authority table's actual current level, a
reconciliation an operator or a future recovery tool performs, not something this design claims to
automate.

**Correction (Independent Review round 2, finding 10 — genuine audit-integrity gap): an earlier draft
correlated all four phases (INTENT/AUTHORIZATION/APPROVAL/OUTCOME) under the caller-supplied
`request_id`, which this design deliberately never deduplicates (§2.9's crash-recovery reasoning
explicitly relies on that).** `core/audit_log.py`'s own `reconstruct()` collapses records to the
last row per phase per correlation id, and its own documentation warns that a shared correlation id
across genuinely separate attempts conceals which attempt is which. If a caller legitimately retries
after a lost response (§2.9) using a fresh `request_id` this is fine — but nothing in an earlier draft
*required* a fresh `request_id` per attempt, and a caller (or a replay) reusing the same `request_id`
for what the audit log must treat as a second, distinct attempt could have its rows collapse into the
first's reconstruction, e.g. a later denial silently overwriting the reconstructed view of an earlier
success, or vice versa. **Corrected: the controller generates its own internal `audit_attempt_id`
(a fresh UUID, one per Phase-1 invocation) as the actual audit correlation key** — the caller-supplied
`request_id` is still recorded, but only as a metadata field inside each row, never as the correlation
key `reconstruct()` groups by. This guarantees two genuinely separate processing attempts — whatever
`request_id` they carry, replayed or fresh — always reconstruct as two separate, non-colliding audit
sequences.

**Correction (Independent Review round 3, finding 7 — completeness gap: uniqueness of correlation is not
the same claim as authenticated attribution).** `audit_attempt_id` fixes *which rows belong to which
attempt* — it says nothing about *which human* the polkit grant underlying a `GRANTED` outcome actually
came from. Direct re-inspection confirms `AuditLog.record_approval()` accepts a free-text actor string
with no verification (`core/audit_log.py:477`, defaulting to the literal string `"operator"`), and
polkit's own `CheckAuthorization` result carries no standard authenticated-identity field this design
could safely record as `set_by`. **This document does not claim to close this gap** — recorded here, and
in §6/§8 (a new open item), as a genuine, narrower audit guarantee than an earlier draft implied: the
audit log proves *that a distinct, correctly-ordered, non-colliding attempt occurred and was authorized
by whatever identity polkit accepted for the action*, not *authenticated as which specific named
operator*. Establishing the latter would require deployment-specific polkit/PAM configuration that
surfaces the authenticating identity back to the controller — real infrastructure work outside what this
design can guarantee in the abstract, named rather than silently assumed solved.

### 2.11 Final state transition (point 17)

On authorization success (Phase 2 of §2.5's corrected protocol), the controller writes the new level to
its own `autonomy_state`-equivalent table, then — in a **separate** transaction against the separate
audit database (§2.10's correction) — writes the audit OUTCOME row, then returns `GRANTED` with the new
level and its fresh generation number to the caller. **Schema note, corrected per §2.2's ABA fix:** this
table is `core/autonomy.py`'s existing `SCHEMA` constant (`core/autonomy.py:26-32`) **plus one added
column**, `generation INTEGER NOT NULL DEFAULT 0`, incremented by exactly 1 on every successful write —
the one piece of `core/campaign_state.py`'s primitive this design borrows even though it does not reuse
`CampaignStateStore` itself (the controller's authority table is single-row, like `autonomy_state`
today, not a general keyed resource store, so reusing `CampaignStateStore` wholesale would be
over-general; only its generation-counter *concept* is borrowed, not its multi-resource machinery).

---

## 3. Autonomy / Safety Database Separation (deliverable 3)

### 3.1 Current state, confirmed by direct read

`core/bootstrap.py:45-46`:
```python
safety_db = env("JARVIS_SAFETY_DB", os.path.join(self.data, "jarvis_safety.db"))
autonomy_db = env("JARVIS_AUTONOMY_DB", os.path.join(self.data, "jarvis_safety.db"))
```
Both default to the **identical path**. `KillSwitch` and `AutonomyDial` are constructed against
whatever `autonomy_db`/`safety_db` resolve to (`bootstrap.py:49-53`) — on an unconfigured deployment,
they are the same SQLite file today. This is exactly the gap SS157 named as a required design item.

### 3.2 Proposed separation

**Corrected per §1.1's directory-level finding (Independent Review round 1, finding 3) and simplified to
reduce the number of separately-tracked files the earlier draft left under-specified** (it referred to
"a separate occupancy database" in §4 without ever naming its path/permissions — folded in below
instead of left implicit). Two files, both inside the new `/var/lib/jarvis-controller/` directory
(§1.1), plus the pre-existing safety database, unchanged:

| File | Location / Owner / Mode | Written by | Read by |
|---|---|---|---|
| `jarvis_safety.db` (unchanged path/name) | `self.data` (existing, `jarvis`-writable directory, path built at `core/bootstrap.py:43,45`; owned `jarvis:jarvis` mode `0750` per `HARDWARE_RUNBOOK.md:73-74`) — unchanged; `jarvis` owner | `jarvis` (`KillSwitch.trip()`) | `jarvis`; the controller, via a **dedicated read-only adapter, not a full `KillSwitch` instantiation** — see §3.3's correction. Group `jarvis-readers` (new, narrow — grants read on this one file only, not the directory) added so the controller can open it without `jarvis`'s own broader directory access. |
| `jarvis_controller_state.db` (new — merges the earlier draft's separately-named "authority" and "occupancy" databases into one file with two tables, `autonomy_authority` and `resource_state`; the latter reuses `core/campaign_state.py`'s exact schema and no-delete trigger unmodified, since it already IS the occupancy CAS primitive this design needs, just under new ownership) | `/var/lib/jarvis-controller/`, owner `jarvis-controller`, mode `0640`, group `jarvis-controller-readers` — **and the containing directory itself is `0750`, owned by `jarvis-controller`, with `jarvis` granted no write access to the directory** (§1.1's correction — this is what actually prevents file replacement, not the file mode alone) | controller only | controller (read+write); `jarvis` (read-only, via `jarvis-controller-readers` group membership on the file — §3.4) |
| `jarvis_controller_audit.db` (new, §6.3) | Same directory, owner `jarvis-controller`, mode `0600` (no group access at all — not even read, unlike the state file) | controller only | controller only; an operator/auditor reads it out-of-band, same access model `jarvis_audit.db` already has today |

**SQLite sidecar files** (`-wal`, `-shm` under WAL mode, or a transient rollback journal under the
corrected DELETE mode — see §3.7's correction) for `jarvis_controller_state.db` live in the same
protected directory and inherit the same directory-level protection automatically — an earlier draft did
not enumerate these, leaving open exactly the "writable WAL file as a second state-modification surface"
gap the reviewer named; enumerating them here closes it structurally (there is no separate permission to
get wrong, since the directory-level protection applies uniformly to everything inside it).

The halt file (`/etc/jarvis/HALT`) is **untouched by this design** — it remains root-owned, and both
`jarvis` and the controller read it (world-readable per `KillSwitch`'s own documented deployment
requirement, `core/safety.py:32-35`); neither process can write it.

**Correction (Independent Review round 3, finding 6 — completeness gap, verified against source and
deployment instructions): naming a group on `jarvis_safety.db` itself is not sufficient for the controller
to actually open it.** POSIX directory traversal (the execute bit) is what actually gates whether a
non-owning, non-group process can reach a file by path at all — and `self.data` (the directory
containing `jarvis_safety.db`, whose path is constructed at `core/bootstrap.py:43,45`) is `jarvis`-owned,
mode `0750` per deployment (`HARDWARE_RUNBOOK.md:73-74`'s `chown -R jarvis:jarvis /srv/jarvis` /
`chmod 750 /srv/jarvis` — `core/bootstrap.py` only builds the path string, it carries no ownership/mode
information itself), which grants no access whatsoever to `jarvis-controller`, regardless of what group
the *file itself* is in. The same
gap applies to the shared decision-ledger/eligibility-streak store §4.5's finding-7 correction has the
controller write to: that store's own directory is likewise `jarvis`-owned, and the controller additionally
needs real *write* access there (not just traversal), including to its WAL sidecar files
(`CampaignStateStore.__init__`/`DecisionLedger.__init__` both enable WAL, `core/campaign_state.py:111`,
`core/decision_ledger.py:128`). **Corrected: cross-account access for both cases is granted via POSIX
ACLs (`setfacl`), not by trying to force it through the base owner/group/other model** — a
`jarvis-controller`-readable ACL entry on `self.data` granting execute-only traversal (read access to the
*file* `jarvis_safety.db` is still gated by that file's own group permission, unchanged), and a
`jarvis-controller`-writable ACL entry on the shared decision-ledger/eligibility-streak directory
(covering the directory itself, for sidecar creation, not merely the pre-existing database file). This is
a deployment-time ACL configuration this document names as required, not new application code.

### 3.3 KillSwitch interaction (order's explicit question: "how is KillSwitch authority preserved")

Unchanged in every respect that matters: `KillSwitch.trip()` remains callable unilaterally by `jarvis`,
writes only to `jarvis_safety.db` (untouched by this design) and an in-process latch, requires no
controller involvement, and requires no polkit check. **This is a deliberate asymmetry preserved, not
an oversight**: the controller adds authorization friction to *raising* autonomy, never to *stopping*
the system.

**Correction (Independent Review round 1, finding 6 — factual/completeness error, TOCTOU gap): an
earlier draft claimed the controller "consults `KillSwitch`'s status" as though this were a reliable,
authoritative check, and left its timing internally inconsistent (this section said "before polkit";
§7's test S2 separately promised a check "after the prompt" without reconciling the two).** Both parts
are corrected:

- **Reliability is corrected to what is actually true, not overclaimed.** Direct re-inspection of
  `core/safety.py:110-159,176-196` confirms `KillSwitch` ORs three sources — the halt file, a database
  row, and an **in-process latch** — and that `trip()` sets the in-process latch *first*, then attempts a
  **best-effort** database write (`core/safety.py:194-196`'s own comment: "the in-process latch already
  halts us; persistence is best-effort"). A controller process reading `jarvis_safety.db` from outside
  `jarvis`'s own process **cannot observe `jarvis`'s in-process latch at all**, and if that best-effort
  database write happens to fail, there is no durable signal for the controller to see either — meaning
  the controller's own halt-awareness check is a **best-effort, advisory strengthening, not a guarantee**.
  This does not create a *safety* hole, because `MissionRunner`'s GATE 1 (`core/mission_runner.py:860`)
  runs inside the **same** `jarvis` process as the latch it's checking, and therefore always sees it
  correctly regardless of whether the controller could — GATE 1, unconditional and completely unaffected
  by any of this design, remains the actual, load-bearing safety backstop. The controller's own check is
  corrected here to be described as exactly what it is: a best-effort reduction of the *window* in which
  a raise is uselessly granted immediately before or during a halt, not a claim that the controller can
  reliably detect every halt.
- **The controller must not instantiate `KillSwitch` itself to perform this read** — an earlier draft's
  "instantiate the existing class unchanged" framing (implicit in reusing `core.audit_log.AuditLog` the
  same way for a different purpose) does not hold here: `KillSwitch.__init__` (`core/safety.py:88-106`)
  runs `conn.executescript(SCHEMA)` and sets `PRAGMA journal_mode=WAL`/`synchronous=FULL` on construction
  — schema-creation and journal-mode-configuration calls that either require write access the controller
  should not need for a read, or silently no-op against an existing schema while still opening a
  read-write connection unnecessarily. **Corrected: the controller uses a small, genuinely read-only
  adapter** — a direct `os.stat()` on the halt file path (mirroring `KillSwitch.status()`'s own existing
  stat-based logic, `core/safety.py:127-139`, read-only by construction) plus a read-only SQLite
  connection (the same `?mode=ro`/`PRAGMA query_only=ON` pattern §3.4 already establishes) against
  `jarvis_safety.db`'s `safety_state` table — never a full `KillSwitch(...)` construction.
- **Both check points are now explicit, per §2.5's corrected two-phase protocol, and both are
  consistently scoped as best-effort**: once at the start of Phase 1 (cheap, avoids wasting an
  interactive prompt on an already-halted system) and again inside Phase 2's short write transaction
  (catches a halt that occurred during the wait) — reconciling the earlier draft's internal
  inconsistency. Neither is claimed to be atomic with an independently-modified halt file or safety
  database merely because the *authority* database's own transaction is locked; they are two, separate,
  best-effort reads of a different file this design does not otherwise touch.

`MissionRunner`'s own GATE 1 (`core/mission_runner.py:860`, unconditional kill-switch check before every
step regardless of autonomy level) is completely unaffected by any of this — it remains the final,
independent, and — unlike the controller's own check — fully reliable backstop even if the controller
were somehow tricked into granting a raise while halted.

### 3.4 Read path for `jarvis` (no IPC needed for reads — with a corrected availability claim)

`core/campaign_state.py:213-225` demonstrates the general pattern this design reuses:
`CampaignStateStore.open_readonly()` opens a SQLite connection in `?mode=ro` URI mode with
`PRAGMA query_only=ON`. The `jarvis`-side `AutonomyDial.current()` (§1.3's correction) is redesigned
identically: a read-only connection against `jarvis_controller_state.db` (§3.2's corrected filename),
gated purely by the existing group-readable file permission — **no new IPC round trip for the hot read
path** `MissionRunner`'s GATE 2 depends on. **`AutonomyDial.current_with_generation()`** (§1.3's
correction — an additive method, distinct from `current()`, which keeps its existing signature) performs
the same read and additionally returns the row's `generation` column (§2.2's correction), so a caller
intending to submit a future `RequestAutonomyRaise` reads `(level, generation)` together in one call and
carries both forward as `from_level`/`known_generation` — no separate "fetch a generation token" round
trip.

**Correction (Independent Review round 1, finding 12 — factual overclaim): an earlier draft asserted a
reader "can open the file at any time, including while the controller is down" as an unconditional
guarantee.** This does not hold unconditionally for a WAL-mode database: SQLite's own documentation
notes that opening a WAL database read-only requires either the `-wal`/`-shm` sidecar files to already
exist and be readable, permission to create them if absent, or the database to be marked immutable — a
controller that has cleanly shut down may have already checkpointed and removed its WAL sidecars
(leaving a plain, freely-readable file), but a controller that crashed mid-write could leave a state this
design had not fully characterized. **Corrected in two ways**: first, given the controller's access
pattern is genuinely single-writer with no concurrent-reader-during-write requirement that would justify
WAL's benefits, `jarvis_controller_state.db` is specified to use `PRAGMA journal_mode=DELETE` (the
default rollback-journal mode) instead of WAL — this avoids persistent `-wal`/`-shm` sidecars entirely
for the common case (controller not currently mid-transaction), so a reader opening the file while the
controller is simply *down* (not mid-crash) succeeds trivially, with no sidecar dependency at all.
Second, honestly: **this design does not yet establish, and has not verified against a real host, exactly
what a read-only connection experiences if the controller crashed mid-write and left a hot rollback
journal it cannot itself clean up** — named explicitly as a live-host verification item for the
adversarial test matrix (§7, test S4 extended below) rather than asserted as solved. Whatever the precise
SQLite behavior turns out to be, this design's **existing fail-closed convention already bounds the
failure safely**: any read exception of any kind, for any reason, already resolves to `AutonomyLevel.OBSERVE`
(`core/autonomy.py:88-98`'s existing logic, unmodified) — so the open question is one of *availability*
during a narrow crash-recovery window (the system becomes maximally conservative, not unsafe), never one
of *safety*.

### 3.5 Startup, migration, no fallback (order's explicit requirements)

- **Startup**: the controller creates its own schema on first launch, under its own account — the same
  `CREATE TABLE IF NOT EXISTS` idiom every durable-state module in this repo already uses. **Correction
  (per §2.11's own note): the schema is `core/autonomy.py`'s existing `SCHEMA` constant plus the added
  `generation` column, not the constant reused verbatim** — an earlier version of this bullet still said
  "reused verbatim," inconsistent with §2.11's own correction; fixed here for consistency. This happens
  once, at controller-service install time, by the controller's own systemd unit — not by any code
  `jarvis` executes.
- **Migration — corrected (Independent Review round 1, finding 4 — genuine security gap, not merely a
  low-stakes choice).** An earlier draft proposed a migration script that copies the last known level
  from the legacy `autonomy_state` row in `jarvis_safety.db` into the controller's new database, framing
  the only open question as "drop the legacy table or leave it inert." **This missed a real attack the
  reviewer identified**: `jarvis_safety.db`'s legacy `autonomy_state` table remains `jarvis`-writable
  right up until migration runs — a compromised `jarvis` process could write `ACT_AND_REPORT` into it
  immediately before an operator runs the migration script, and the script (run *by* an operator, but
  blindly trusting the *value* it copies) would faithfully promote that forged level into the newly
  protected authority store. Running the script as an operator authenticates that the *script invocation*
  happened, not that the *specific level it copied* reflects a real operator decision — and this directly
  contradicts §1.2's own stated principle that legacy autonomy state is read "only as a safety-negative
  input, never to grant authority."
  **Corrected design: migration does not copy the legacy value at all.** The controller's authority table
  is unconditionally seeded at `OBSERVE` — the most restrictive level — on first start, regardless of
  whatever the legacy table contained, matching the exact fail-closed philosophy `AutonomyLevel.current()`
  already applies to a missing/unreadable row (`core/autonomy.py:96-98`). If an operator wants the system
  running at a higher level immediately after cutover, that requires a **freshly-authorized**
  `RequestAutonomyRaise` (§2, full polkit-gated protocol) submitted after the controller is up — never a
  blind copy-forward of a value `jarvis` could have forged moments earlier. This closes the attack
  completely rather than requiring a new "trusted provenance for the migration script" mechanism this
  document would otherwise have had to invent. **The legacy `autonomy_state` table itself may still be
  either dropped or left inert post-migration** (genuinely low-stakes, as the earlier draft said, now that
  its *value* is never trusted) — remains an open, low-stakes choice in §8.
  **Occupancy migration, also corrected**: the controller's occupancy table (`resource_state`, §3.2) does
  **not** migrate any legacy `ACTIVE` rows from `jarvis`'s current, un-relocated `CampaignStateStore`
  usage of the same resource-key namespace — it starts empty. Any objective with a legacy `ACTIVE`
  occupancy row must be operator-reconciled (released, or re-published through the new protocol) before
  or during cutover, outside any automated migration script's scope — this mirrors
  `release_occupancy()`'s own existing, already-accepted "always operator-initiated, never automatic"
  convention (`core/coordinator.py:417-423`) rather than inventing new automated reconciliation logic, and
  avoids the "starting a fresh AVAILABLE store while a legacy mission remains ACTIVE permits a second
  publication" hazard the reviewer named.
  **Correction (Independent Review round 2, finding 13 — completeness gap): "before or during cutover"
  did not specify an actual ordering or quiescence barrier, and releasing a legacy occupancy row does not
  by itself stop an already-executing consumer.** Direct re-inspection confirms `release_occupancy()`
  (`core/coordinator.py:416-434`) only changes a database row — it has no mechanism to interrupt a
  `core.continuous_cycle` driver instance already mid-way through walking a locally-held snapshot's steps
  (`core/continuous_cycle.py:371`'s step-walk reads its own already-fetched `HandoffSnapshot`, not the
  live occupancy row, once dispatch begins). Releasing the legacy row and starting the new, empty
  controller store concurrently could therefore let a *new* mission publish and dispatch while an *old*
  one is still executing — two missions running against the same objective at once, which every prior
  design in this repo (the occupancy CAS itself) exists specifically to prevent. **Corrected: migration
  requires an explicit, ordered cutover sequence, named here as a required operational step, not invented
  as new code**: (1) stop any process that could initiate a *new* continuous-cycle iteration or a new
  human `/route` invocation against a legacy objective (the operator halts the driver and any interactive
  consumer, or ensures neither is running); (2) confirm via `read_handoff()` (§4.7) that no objective
  shows a legacy `ACTIVE` occupancy row — reconcile (release) any that remain; (3) only then start the
  controller with its empty store and resume the driver. This is a deployment/runbook-level ordering
  requirement, analogous to how `HARDWARE_RUNBOOK.md` already sequences its own multi-stage deployment
  steps — not a new synchronization primitive this design invents.
  **Correction (Independent Review round 3, finding 5 — completeness gap: an earlier draft's step
  numbering conflated a weak drain signal with the actual correct one).** The prior version's step (2)
  ("wait for any in-flight mission to reach a terminal `StepOutcome`") was the wrong criterion — a single
  `StepOutcome` completes one *step*, not necessarily its *mission*: `MissionRunner._next_index()`
  (`core/mission_runner.py:803`) can select another step afterward, and `core.continuous_cycle` continues
  walking its own locally-held snapshot regardless. **The actually-correct drain criterion was already
  present as the old step (3)** (confirm no legacy occupancy row is `ACTIVE`) — occupancy stays `ACTIVE`
  until a mission genuinely finishes or is explicitly released, which *is* the real completion signal;
  the separate "wait for a `StepOutcome`" step added a weaker, redundant, and misleading intermediate
  check. **Corrected: collapsed into the single, correct drain criterion above** (the renumbered step 2)
  — cutover waits only on "no legacy occupancy row is `ACTIVE`," not on any individual step's outcome.
  Also corrected: step 1 now explicitly names the `/route` skill's own human-driven consumer alongside
  `core.continuous_cycle`, since `core/coordinator.py`'s own module docstring documents both as
  independent consumers of the same occupancy resource — an earlier draft named only the automated
  driver.
  **Correction (Council ruling SS165, item 4 — genuine gap: an absent occupancy row does not prove the
  underlying execution actually stopped).** §4.8's own Rel2 test explicitly documents that
  `RequestOccupancyRelease` can succeed — clearing the `ACTIVE` row — **while the mission it was tracking
  is still legitimately executing** (an inherited, pre-existing `release_occupancy()` capability, not a
  defect). This means step 2's "no legacy `ACTIVE` occupancy row" check, on its own, does not prove no
  legacy consumer process is still running — a row could be cleared (by an operator, in error, or via this
  exact pre-existing capability) while a `core.continuous_cycle` driver instance is still mid-way through
  walking an already-fetched `HandoffSnapshot`'s steps (this section's own round-2 finding-13 correction
  already established that step-walking does not consult the live occupancy row once dispatch begins).
  Starting the controller's empty store while such an instance is still executing would let a fresh,
  controller-published mission for the same objective begin dispatch concurrently with it — the exact "two
  missions running against the same objective at once" hazard this whole migration sequence exists to
  prevent, reached via a different route (row-clearing without process-stopping) than round-2's finding
  named. **Corrected: step 1 is strengthened from "stop" to "stop and verify stopped."** The operator must
  confirm, by OS-level process inspection (e.g. `systemctl status`/`pgrep` against the known
  `core.continuous_cycle`/`/route`-invoking process names or units — not by any database row state, which
  this correction shows is not sufficient), that **zero instances of either consumer are actually
  running**, not merely that new ones have been prevented from starting. Step 2's occupancy-row check is
  retained as a **corroborating, secondary signal** (a legacy `ACTIVE` row remaining is still sufficient on
  its own to block cutover), but it is no longer treated as the sufficient drain criterion by itself — the
  process-level verification in step 1 is now the primary one. This is a deployment/runbook-level
  verification requirement, exactly as Council's ruling characterized it ("fully stopping and verifying the
  consumers is an acceptable operational solution; no new execution framework is required") — no new
  synchronization primitive or code change, only a stronger, correctly-ordered operational check.
  **Correction (Independent Review round 4 / `HANDOVER.md` SS167, finding 5 — genuine gap: "zero instances
  of either consumer" does not account for dispatched child processes that outlive their parent).** The
  correction above verifies the top-level `core.continuous_cycle`/`/route` processes themselves are gone,
  but each can spawn further processes that continue running independently: `core/codex_cli_dispatcher.py`
  launches `codex exec` subprocesses, and `core/recovery_executor.py` launches `systemctl` invocations.
  Terminating a parent process does not terminate its already-spawned children — on Linux, an orphaned
  child is reparented (typically to PID 1 or a subreaper), not killed, so `pgrep`/`systemctl status`
  against the *named consumer process* specifically can correctly report it gone while a dispatched worker
  it started keeps running, satisfying step 1's check while legacy execution genuinely continues — exactly
  the hazard this whole barrier exists to prevent, just one process-tree level deeper than the correction
  above checked. **Corrected: the consumer (and everything it spawns) runs inside a dedicated cgroup**
  (e.g. `systemd-run --scope --unit=jarvis-consumer-cutover.scope` wrapping the `core.continuous_cycle`/
  `/route` invocation), and step 1's verification checks that cgroup's own process membership (its
  `cgroup.procs` file, or equivalently the scope unit's own reported PID list) is **empty**, not merely that
  the named top-level process is gone. This closes the reparenting gap structurally: cgroups v2 membership
  is inherited by descendants and is unaffected by reparenting to PID 1 or any other subreaper — a
  dispatched `codex exec`/`systemctl` child remains visible in the same cgroup as its original parent for
  as long as it runs, regardless of which process becomes its new parent, so an empty cgroup is a genuine,
  structurally-verifiable "nothing from this consumer invocation is still running" signal, not merely
  "the one process I happened to name is gone." Mig2 (§7) is extended to specifically cover a stopped
  parent consumer with a surviving, reparented dispatched worker still present in the cgroup.
  **Correction (Independent Review round 5 / `HANDOVER.md` SS170, finding 5 — genuine gap: a `systemctl`
  invocation dispatches work to the systemd *manager*, which executes it as a manager-owned job outside
  the client's own cgroup entirely — cgroup emptiness proves nothing about it).** `core/recovery_executor.py`
  invokes `systemctl`, which is itself only a thin client: the actual unit start/stop/restart executes as a
  job tracked and run by `systemd`'s own manager process (PID 1 or a user manager), not as a descendant of
  the `systemctl` client process. Once `systemctl` returns (or is itself killed), the job it queued can
  continue running to completion entirely independently — it was never inside the consumer's cgroup to
  begin with, so the cgroup-emptiness check (this correction's own primary fix) provides no signal about
  it whatsoever, exactly as Council's ruling named. **Corrected: cutover additionally requires zero
  in-flight systemd jobs targeting any recovery-relevant unit**, checked via the systemd Manager D-Bus
  interface's own `ListJobs()` method (returns all currently queued/running jobs, each naming its target
  unit) — the operator subscribes to `JobRemoved` (via `Subscribe()`, required before signals are
  delivered, per systemd's own documented pattern) and waits until `ListJobs()` reports no job whose unit
  name matches a recovery-relevant unit, or until each such job's own `JobRemoved` signal fires with result
  `"done"`/`"canceled"`/`"failed"`/`"timeout"` (any terminal result — cutover does not require the job to
  have *succeeded*, only to have *finished*, so it is no longer in-flight during reconciliation). This is
  the standard, already-public systemd job-lifecycle mechanism, not a new primitive this design invents.
  Combined with the cgroup check, this now covers both categories of "relevant in-flight execution" Council's
  ruling named: process-tree descendants (via cgroup) and manager-owned external jobs (via `ListJobs`/
  `JobRemoved`). **Admissions must remain disabled throughout** — this check is performed *after* step 1's
  "stop and verify stopped" (no new dispatch can be initiated) and *before* the controller's empty store is
  started, matching Council's explicit sequencing requirement.
  **Correction (Council ruling SS173, finding 5 — genuine gap, source-checked: job removal does not prove
  the underlying operation actually finished).** systemd's own D-Bus interface documentation (fetched
  directly for this correction) states plainly that a `JobRemoved` result of `"canceled"` **"does not
  necessarily mean though that the job operation is actually cancelled too"** — the job bookkeeping entry
  and the real-world effect of the operation (e.g. a unit actually stopping) are documented as distinct
  things, exactly the gap Council named applies more broadly than just the `"canceled"` case: `ListJobs()`
  returning empty or a terminal `JobRemoved` firing proves the *manager's own queue entry* is gone, not
  that the *unit's actual state* has settled. **Corrected: cutover additionally queries each
  recovery-relevant unit's own current state directly** — `GetUnit(name)` (returns the unit's D-Bus object
  path) followed by reading that object's `ActiveState` property (source-checked: the documented values
  are `active`, `inactive`, `failed`, `activating`, `deactivating`, `maintenance`, `reloading`) — and
  requires it to be a **stable, non-transitional** value (not `activating`/`deactivating`/`reloading`)
  before proceeding, in addition to (not instead of) the `ListJobs`/`JobRemoved` check above. A unit still
  reporting a transitional `ActiveState` after its job disappeared means the operation itself has not
  actually settled, regardless of what the job queue shows. `SubState` offers more granular,
  unit-type-specific detail but is not fully documented upstream — this design relies only on the stable
  `ActiveState` enumeration, not on `SubState`'s own undocumented low-level values.
- **No fallback to a writable legacy store, ever**: once migrated, `AutonomyDial`'s redesigned
  `current()`/raise/lower paths have no code path that falls back to reading or writing
  `jarvis_safety.db`'s `autonomy_state` table under any error condition — an unreachable controller
  database fails closed to `OBSERVE` (§3.4), it never silently reverts to the old, `jarvis`-writable
  table, which would quietly reopen exactly the hole this whole design exists to close.

### 3.6 The critical deployment-configuration risk (surfaces again in §5's compositional analysis)

Nothing about this design *prevents* a future deployment from simply leaving `JARVIS_AUTONOMY_DB`
pointed at the old, `jarvis`-writable path — the environment variable is still operator-set, and a
misconfigured or incompletely-migrated deployment could silently retain the pre-controller
vulnerability while appearing to have "the controller installed." This is named explicitly here and
addressed structurally in §5's compositional-analysis table as a required new preflight check, not asserted away.

### 3.7 Corruption, locking, disagreement (order's remaining explicit questions)

- **Controller DB unavailable/corrupted**: `jarvis`'s read-only client fails closed to `OBSERVE`
  (§3.4). The controller itself, on detecting its own database is unreadable at startup, refuses to
  serve any RPC (fail-closed for the write side too — a controller that cannot verify its own current
  state must never grant a raise against an assumed-but-unverified baseline).
- **Concurrent access**: single-writer by construction (only the controller process ever opens
  `jarvis_controller_state.db` read-write); `PRAGMA journal_mode=DELETE` (§3.4's correction), a deliberate
  departure from the WAL mode every other durable-state module in this repo uses — justified specifically
  by this design's read-while-writer-possibly-absent requirement (§3.4), which WAL does not cleanly
  guarantee and DELETE mode's transient (rather than persistent) journal better suits.
  **Correction (Independent Review round 2, finding 11 — genuine availability gap the round-1 WAL→DELETE
  fix introduced without noticing): under rollback-journal (DELETE) mode, a reader holding an open SQLite
  read transaction holds a SHARED lock for the duration of that transaction, and SQLite's own documented
  locking rules mean a writer cannot obtain the EXCLUSIVE lock needed to commit while any SHARED lock is
  held.** Because `jarvis`'s own read-only connections (§3.4) are granted real, direct access to this
  file, `jarvis` — with no write permission and no malformed RPC required at all — could open a read
  transaction and simply not close it, blocking even a legitimate, controller-initiated `Lower` commit for
  as long as the transaction stays open. **This is a genuinely new denial-of-service surface this
  correction introduces where none existed under the original (pre-round-1) WAL design** — WAL mode's
  whole point is that readers and a writer don't block each other this way. **This document does not
  claim to fully close this gap in this round** — a complete fix (e.g. the controller using a short
  `busy_timeout` plus bounded retry on its own writes, cheaply outlasting a merely slow reader while still
  failing an indefinitely-held one; or reverting to WAL and instead solving §3.4's read-during-crash
  concern by some other means, such as an explicit checkpoint-on-clean-shutdown discipline) is genuinely
  unresolved and named here as an open item (§8) rather than asserted away. **Critically, this remains an
  availability gap, not a safety one**: `KillSwitch.trip()` (§3.3) is entirely independent of this
  database and every read/write path on it, so `jarvis`'s own ability to *halt itself* is never blocked by
  this contention, only the controller's ability to apply a *lower*, a materially less severe failure mode
  than losing the halt path.
- **Backup/recovery**: out of scope for this document (an operational/deployment concern, not an
  architecture one) — named, not designed, per the order's own instruction not to silently invent
  scope.
- **Disagreement between the two now-separate databases**: cannot structurally arise post-migration,
  because `jarvis_safety.db`'s `autonomy_state` table is no longer written by anything (§3.5) — there
  is exactly one authoritative writer for autonomy level (the controller) and the legacy table, if kept
  at all, is inert. Pre-migration (during a transition window an operator controls), the two *could*
  disagree; this document recommends the migration step be a single, brief, operator-supervised
  action rather than a long-running dual-write period, precisely to avoid needing to design a
  reconciliation policy for a state this design otherwise makes structurally impossible to reach.

---

## 4. Publication Protocol (deliverable 4)

### 4.1 Scope, precisely

The controller owns write access to exactly one `CampaignStateStore`-shaped resource-key namespace:
`a5-coordinator-occupancy:*` (`core/coordinator.py:88-93`). It does **not** take over
`core.decision_ledger`, `core.eligibility_streak`, `core.campaign_registration`, or any other
`CampaignStateStore` consumer — those remain exactly as they are today, `jarvis`-writable, unaffected
by this design. This narrow scoping matches SS157's own language ("Its interface must not become an
authenticated 'write whatever payload JARVIS supplies' endpoint" — about the occupancy/handoff surface
specifically, not a mandate to relocate every durable A0-A5 primitive).

### 4.2 Both `create()` and `transition()`, per SS157's explicit instruction

Two RPCs, mirroring `core/campaign_state.py:132-185`'s own two-entry-point shape exactly (reused
semantics, not reinvented ones):

```
RequestOccupancyCreate {
  protocol_version: uint
  objective_id:      string
}
-> { created: bool, generation: int | null }   # created=false, generation=null means "already exists,
                                                # caller should read() instead" -- identical contract to
                                                # CampaignStateStore.create()'s own None-return idiom

RequestHandoffPublish {
  protocol_version:      uint
  objective_id:           string
  expected_generation:    int          # CAS precondition, same role as CampaignStateStore.transition()'s
                                        # (corrected per §4.4/§4.5 -- Option (iii): `jarvis` no longer
                                        # supplies steps/plan_id/a5_result_summary, AND -- Independent
                                        # Review round 2, finding 2's correction -- no longer supplies
                                        # objectives_path or AuthorityEnvelope either; both are fixed,
                                        # controller-side configuration now, see §4.5)
  observed_state:          object       # STILL jarvis-supplied -- see §4.5's finding-4 correction for
                                        # exactly why this one field remains accepted from `jarvis` while
                                        # objectives_path/AuthorityEnvelope no longer are, and what
                                        # residual, disclosed (not solved) risk that implies
}
-> { outcome: "not_proceed" | "no_plan" | "occupied" | "published",
     a5_verdict: "unauthorized" | "proceed" | "withheld" | "stopped" | null,   # mirrors
                 # A5GateVerdict exactly (Independent Review round 2, finding 6's correction) -- null
                 # only when outcome is "occupied" (A5 was never reached) or "published"
     mission_id: string | null, generation: int | null, reason: string }
```

### 4.3 Why `create()` needs its own RPC (the exact bypass this closes)

`G0-design-F020-F049.md` §5 finding #6 already identified that `CampaignStateStore.create()` is a
*separate* entry point from `transition()` — for an objective_id with no existing occupancy row,
`create()` alone could insert an unrestricted initial payload, bypassing any gate placed only on
`transition()`. This design closes both, symmetrically: `RequestOccupancyCreate` only ever creates an
`AVAILABLE`, empty-payload row (mirroring `run_coordinator_cycle()`'s own current bootstrap behavior,
`core/coordinator.py:326`) — it accepts no payload argument at all, structurally preventing the exact
bypass finding #6 named, rather than merely gating it.

### 4.4 What the controller does with a publish request (corrected after Independent Review round 1,
findings 1 and 8 — the most severe findings of the whole review)

**An earlier draft of this section presented Option (ii) as an adoptable, if narrower, working design.
The Independent Reviewer showed this was wrong, not merely narrow — it is a real violation of SS157's
own explicit prohibition, reachable by an ordinary, non-sophisticated attack.** Both corrections below
are substantial; the original Option (i)/(ii) framing is preserved (struck through in spirit, not text,
per this repo's "preserve, don't erase" convention) so the reasoning that led here remains visible.

**What was wrong with the original Option (ii):** it was described as requiring "the compromise is
sophisticated enough to fabricate a plausible-looking `a5_result_summary`." **This understated the real
attack**: a compromised `jarvis` process does not need to fabricate anything plausible — it can call
`RequestOccupancyCreate` for a real, existing `objective_id`, obtain a real generation number from the
controller's own honest response, then submit a `RequestHandoffPublish` with **arbitrary `steps` and any
`a5_result_summary` value at all**, since Option (ii) as specified never inspects either field for
truthfulness — only the structural CAS fields (`expected_generation`, etc.). This requires nothing more
than constructing an ordinary, well-formed RPC call — exactly the "authenticated 'write whatever payload
JARVIS supplies' endpoint" SS157 explicitly prohibits (`HANDOVER.md:12444`). Moving the SQL write behind
IPC, without any check on the payload's truthfulness, does not preserve `run_coordinator_cycle()`'s real
checks (`core/coordinator.py:280,294`: A5 PROCEED and a VALID A2 plan required before publication today)
— it just relocates an unchecked write, which is precisely what was supposed to be prevented.

**What was wrong with the original Option (i):** it described the re-derivation as "pure... no caching,"
citing `run_coordinator_cycle()`'s own docstring. Direct re-inspection shows this claim does not survive
scrutiny at the level Option (i) would actually operate: `core.planner.run_planning_cycle()`
(`core/planner.py:282`) calls `ledger.propose()`/`ledger.commit()` — real, mutating decision-ledger
writes, not a pure computation — and `core.a5_gate.evaluate_cycle()` (`core/a5_gate.py:248`) calls
`record_eligibility_result()`, which mutates the eligibility-streak history. **Re-running these a second
time inside the controller, on top of `jarvis` having already run them once, would double-count one
operational cycle as two** — a real correctness defect Option (i) as originally described did not
account for.

**The deeper problem (finding 8's central point, which neither original option actually resolves):**
even a hypothetically-fixed Option (i) — one that only reads, never mutates, the decision-ledger and
eligibility state — would still be checking **attacker-writable inputs**. `core.decision_ledger` remains
fully `jarvis`-writable under this design (§4.1: this document narrows scope to the occupancy/handoff
namespace specifically, not the whole A0-A5 pipeline). `core.a5_gate`'s own claim check
(`core/a5_gate.py:160`) accepts any matching **COMMITTED** `a1-claim` record, and the ordinary
`core.decision_ledger` API (`core/decision_ledger.py:164`) lets any in-process caller create and commit
such a record. **A compromised `jarvis` process could therefore fabricate a COMMITTED `a1-claim` the
controller would then faithfully, honestly, correctly "re-verify" as legitimate** — independently
re-running A5/A2 authenticates that the *check ran correctly*, not that the *data it checked was real*.
This is a materially deeper problem than either original option named, and this document does not claim
to solve it in full.

**Corrected working design — Option (iii), per the reviewer's own proposed direction: relocate the
producer sequence itself inside the trust boundary, rather than trust or duplicate an externally-computed
claim.** The controller becomes the sole caller of `core.a5_gate.evaluate_cycle()`,
`core.planner.run_planning_cycle()`, and `core.coordinator.translate_plan_to_steps()` for this namespace
— `jarvis` no longer computes a plan and submits it for publication; it submits a **publish attempt** for
an `objective_id`, and the controller itself runs the real A5→A2→translate sequence and publishes the
result if and only if that sequence — run once, by the controller, not duplicated — says PROCEED with a
VALID plan. This directly fixes both original defects: there is no second "is this payload truthful"
question because the controller never accepts an externally-computed payload in the first place (closing
finding 1's ordinary-RPC attack completely, not just narrowing it), and there is no double-execution
concern (finding 8's mutation point) because the sequence now runs exactly once, inside the controller,
not twice across two processes.

**Correction (Independent Review round 4 / `HANDOVER.md` SS167, finding 6 — stale text: "sole caller" is no
longer accurate without qualification, given a later correction elsewhere in this document).** §4.5/§4.7's
own correction (Council ruling SS165, item 3) restored a real, legitimate, **consumer-side** call to
`core.a5_gate.evaluate_cycle()` inside `jarvis`'s own process (`core/continuous_cycle.py:354`'s
pre-existing, Council-ratified F-041/F-045 dispatch-time eligibility recheck) — that call was never
removed and was never in tension with Option (iii); it serves an entirely different purpose (a
defense-in-depth recheck before dispatching an *already-published* handoff) than the controller's own
producer-side call (deciding *whether to publish* a new one in the first place). "Sole caller" above should
be read as **sole producer-side caller, for the publish-authorization decision specifically** — not a claim
that no other code anywhere calls `evaluate_cycle()`, which was never true and is not required to be true
for Option (iii)'s guarantee to hold. This document's own §4.5/§4.7 correction already establishes this
distinction in detail; this note exists so the claim here does not read as contradicting it.

**This does not fully close finding 8's deeper point, and this document says so plainly rather than
implying it does**: the decision-ledger `a1-claim` input the controller-run `evaluate_cycle()` reads is
still `jarvis`-writable. Option (iii) closes the *publication* half of the compositional chain completely
(no unchecked write path exists anymore, at all) but does not, by itself, make the *authority-input*
half — whether the `a1-claim` the controller is honestly re-checking was itself legitimately produced —
unforgeable. **Fully closing that would require expanding the trust boundary to cover A1's claim-commit
path too** (a materially larger scope than SS157's six named deliverables, which covered "autonomy
authority state and handoff publication," not the decision ledger). **This document does not propose
that expansion — it names the fork explicitly for Council, per the order's §14 instruction not to
silently implement a solution to a question that remains genuinely open:**
- **(iii-a)** — adopt Option (iii) as the complete implementation scope for this G0 round, explicitly
  accepting that the decision-ledger `a1-claim` input remains a residual, disclosed gap (not silently
  narrowed — recorded in §6 as `OPEN`, not `accepted risk`, pending a future, separately-scoped
  authority-input-provenance design); or
- **(iii-b)** — expand this round's scope to also bring `core.decision_ledger`'s `a1-claim` commit path
  (and possibly `core.objective_selector`'s own commit calls) under controller-exclusive write access,
  closing the chain completely but substantially enlarging what "the controller" is and does, beyond
  what SS157's six-part scope named.

**This document recommends (iii-a)**, on the grounds that F-049's own original characterization already
treats this exact risk as "conditional, multiple gates unbroken" (eligibility, permanent-deny,
`ScopeGuard`, guard/reservation admission, the reconciliation-sweep heartbeat gate, blast-radius budget,
idempotency claiming — none of which Option (iii) touches or weakens), and because (iii-b) is a
significantly larger architectural commitment that deserves its own dedicated design pass rather than
being folded into this one under time pressure — but **this is a recommendation, not a selection**;
§8.1 asks Council to rule on it explicitly, exactly as the order requires.

### 4.5 The controller-run producer sequence's inputs and outputs (corrected — no longer "`a5_result_summary`'s role under Option (ii)", since Option (ii) is no longer this document's working design)

Under the corrected Option (iii), `RequestHandoffPublish`'s schema (§4.2) changes: `jarvis` no longer
supplies `steps`, `plan_id`, or `a5_result_summary` — it supplies only `objective_id` and
`expected_generation` (the occupancy CAS precondition, unchanged). The controller internally runs
`evaluate_cycle()` → (if PROCEED) `run_planning_cycle()` → (if VALID) `translate_plan_to_steps()` →
publish. The response reports the *real* outcome and, per §4.2's finding-6 correction, the real
`a5_verdict` (mirroring `A5GateVerdict` exactly — `UNAUTHORIZED`/`PROCEED`/`WITHHELD`/`STOPPED`, not a
collapsed "not_proceed" that would lose `STOPPED`'s terminal significance to `core.continuous_cycle`'s
own consuming logic) rather than trusting a caller-supplied claim about any of it.

**Correction (Independent Review round 2, finding 2 — genuine security gap in the round-1 correction
itself): an earlier version of this section had `jarvis` supply `objectives_path` as a request field,
reasoning it was "not itself an authority claim."** This was wrong: `core.objective_selector` opens
*exactly* that file to determine eligibility (`core/objective_selector.py:45`), and `core.a5_gate`
derives its eligibility verdict from its contents (`core/a5_gate.py:180`). **A compromised `jarvis`,
for an objective with a genuinely legitimate, real A1 claim on record, could point the controller at a
`jarvis`-controlled file declaring `eligible: true`, obtaining a PROCEED the operator's real objectives
file would never have granted** — a fresh authority-substitution attack Option (iii) did not close simply
by relocating publication, because the *input path* itself remained attacker-selectable. **Corrected: the
controller does not accept `objectives_path` from `jarvis` at all.** It loads a single, fixed
objectives-file path from its own root/operator-installed configuration at startup — the same "root
sets the daemon's environment" trust model `CLAUDE.md` already documents for `JARVIS_AUTORECOVER_SERVICES`
— never a per-request, caller-supplied value. `jarvis` cannot select or substitute which objectives file
governs a publish attempt under any circumstances.
**Correction (Independent Review round 3, finding 1 — High: fixing *which path* is used doesn't protect
what's *at* that path).** An earlier version of this fix specified the path was fixed and
root/operator-installed but never said where the file itself must live, or that its ownership matters —
`core.objective_selector`'s `load_objectives()` re-opens the configured pathname on every call
(`core/objective_selector.py:45`), so a fixed path pointing into a `jarvis`-writable directory would let
a compromised `jarvis` simply overwrite the *file at that path*, achieving the exact same substitution
attack this correction was meant to close. **Corrected: the objectives file and the `AuthorityEnvelope`
mapping (below) both live inside `/var/lib/jarvis-controller/` (§1.1) — the same protected, directory-level
`jarvis`-unwritable location as the controller's own databases — owned by `jarvis-controller` (or root),
mode `0640`, with no `jarvis` access at all (unlike the state database, `jarvis` has no legitimate need
to even read these).** The controller additionally performs **fail-closed startup validation**: if either
file is missing, unreadable, or fails to parse, the controller refuses to serve any RPC at all (the same
fail-closed convention §3.7 already establishes for the authority database) — it never falls back to a
permissive or empty default.

**Correction (Council ruling SS165, item 3 — real gap: "no `jarvis` access at all" broke `jarvis`'s own
pre-existing, Council-ratified eligibility rechecks).** The claim above that `jarvis` "has no legitimate
need to even read" the objectives file did not account for `core/continuous_cycle.py`'s existing,
independently-authorized consumer-side eligibility checks (F-041/F-045, both Council-closed before this
campaign began): `_consume_active_handoff()` calls `evaluate_cycle(ledger, cs, objective_id,
objectives_path)` at dispatch time (`core/continuous_cycle.py:354`) and `peek_eligibility(objectives_path,
objective_id)` before each step (`:397`) — both genuinely need to read the *current* objectives content,
and both run inside `jarvis`'s own process, entirely separate from the controller's own producer-side use
of the same file (§4.4's Option (iii)). Two incompatible fixes were available: point `jarvis`'s existing
calls at the now-unreadable protected file (every call fails; `evaluate_cycle()`'s own existing fail-closed
behavior converts this to `UNKNOWN` on *every* dispatch, silently stalling all dispatch via the
eligibility-streak mechanism rather than the file ever being genuinely ineligible); or leave `jarvis`
reading a second, separate copy of the objectives file (reintroducing exactly the "two eligibility sources
with no consistency contract" problem this design otherwise eliminates — an operator could update one copy
and not the other, and a compromised `jarvis` controlling its own copy could make its own dispatch-time
recheck always pass regardless of the controller's real, protected copy). **Corrected: `jarvis` is granted
narrow, read-only access to the single objectives file** — mirroring the exact group-based read-only
pattern §3.2 already uses for `jarvis_safety.db` (a dedicated `jarvis-controller-objectives-readers` group,
granting read on the file only, with directory traversal handled the same ACL way §3.2's own finding-6
correction already establishes; no write access, ever). This is a narrower grant than it may first appear:
`evaluate_cycle()`/`peek_eligibility()` only ever *read* this file — the substitution attacks findings 1/2
above closed were both about `jarvis` *writing or selecting* which file/path governs a *publish*, not about
`jarvis` *reading* the file's content for its own, separate, already-authorized dispatch-time
defense-in-depth check; granting read does not reopen either. **The `AuthorityEnvelope` mapping is
unaffected by this correction and remains fully `jarvis`-inaccessible** — unlike the objectives file, no
`jarvis`-side code path needs to read it: `run_planning_cycle()` is called exclusively by the controller
under Option (iii) (§4.4), never by `jarvis`.

**Correction (Independent Review round 2, finding 4 — real completeness gap: `run_planning_cycle()`'s
actual inputs were never fully sourced).** Direct re-inspection of `core/planner.py:282-288` confirms
`run_planning_cycle()` requires `planning_id`, `objective_id`, an `AuthorityEnvelope`, and
`observed_state` — an earlier draft named none of the last two's sources. **Corrected, treating the two
differently since they carry different trust weight:**
- **`AuthorityEnvelope`** — per its own docstring, "operator-supplied, immutable... the planner receives
  this; it never constructs or edits one" (`core/planner.py:65-69`). Mirroring the `objectives_path` fix
  above: the controller loads a fixed, root/operator-installed, per-`objective_id` envelope mapping from
  its own configuration at startup — never accepted from `jarvis`. This closes the same class of
  substitution risk finding 2 named: a compromised `jarvis` supplying its own permissive `allowed_means`/
  `allowed_scope` would let it define the very authority boundary its own plan is checked against.
- **`observed_state`** — genuinely different: it reflects live, real-time operational context (e.g.
  system/service state informing what plan makes sense right now), which only `jarvis`'s own running
  process is positioned to gather. This field **is** accepted from `jarvis`, added back to
  `RequestHandoffPublish`'s schema (§4.2) as `observed_state: object`. **This document does not claim to
  close the risk this reintroduces** — a `jarvis` process supplying misleading `observed_state` could
  still bias *which* plan gets proposed (a confused-deputy-shaped risk), though not *whether* the
  objective is eligible or what authority bounds the resulting plan (both now protected by the
  `AuthorityEnvelope`/`objectives_path` fix above). This is the same class of problem
  `G0-design-F020-F049.md` §2 already named and explicitly scoped out ("a confused-deputy problem is not
  solved by better authentication... it is solved by better validation of *what* it is asked to do") —
  not newly introduced by this correction, and not solved by it either; named plainly rather than
  silently absorbed into the "authority" fixes above.

**Correction (Independent Review round 2, finding 7 — real completeness gap: "read access to the
decision ledger" was never actually enough).** `core.planner.run_planning_cycle()` calls
`ledger.propose()`/`.commit()` (`core/planner.py:305,315` inside `_audit()`, and again at `:340-341` for
the final plan commit — real writes, corrected citation per a later self-audit that found the original
`:304,340` citation pointed at a `def` header and a bare `propose()` call, omitting both actual `commit()`
sites) and
`core.a5_gate.evaluate_cycle()` calls `record_eligibility_result()` (`core/a5_gate.py:249` — a real
eligibility-streak write) — the controller cannot run either function with read-only access, contrary to
an earlier draft's framing. **Corrected: the controller opens ordinary read+write connections to the
*same*, already-shared, already-`jarvis`-writable `core.decision_ledger`/eligibility-streak store**
(`core/continuous_cycle.py:329,354`'s own existing `cs` handle, unrelocated, per §4.1's own scoping —
this store was never claimed to be `jarvis`-unwritable in the first place). This does not create a new
trust-boundary problem: the controller becoming an *additional* legitimate writer to a store `jarvis`
can already write to directly does not weaken anything, since finding 8's already-disclosed provenance
gap (§4.4, §6, §8 item 1) already accounts for `jarvis`'s existing write access there. It is simply the
concrete mechanism by which the controller can function as Option (iii) requires — no new database,
ownership, or protection scheme is introduced for this specific store.

**Correction (Independent Review round 2, finding 9 — genuine, unresolved protocol gap, named rather than
solved): the occupancy CAS in §4.6 protects the *publish* step, but `evaluate_cycle()`'s eligibility-streak
write happens *before* that CAS is ever reached — a lost-response retry of the same logical publish
attempt (§2.9's crash-recovery reasoning, applied here) could re-run `evaluate_cycle()` a second time and
double-increment the eligibility streak for what the operator would consider one attempt, even though
the actual *publication* itself remains correctly deduplicated by the occupancy CAS.** This document does
not propose a fix within this design's own scope: closing it properly would need an attempt-identity or
deduplication mechanism inside `core.a5_gate.evaluate_cycle()`/`record_eligibility_result()` itself — code
this document is not authorized to modify (it belongs to the separately-governed A0-A5 pipeline, per
`CLAUDE.md`'s own "PARTIALLY AUTHORIZED — §6 ONLY" framing). **Named as a genuine, unresolved gap in §6/§8
rather than silently absorbed or glossed over.**

### 4.6 Freshness, replay, reordering, staleness (order's explicit questions)

Identical mechanism to §2.5: the CAS `expected_generation` precondition is the entire replay/staleness
defense, reusing `CampaignStateStore.transition()`'s own already-reviewed, already-accepted idiom
(`core/campaign_state.py:151-185`) verbatim rather than adding a second mechanism on top of it. A
reordered or replayed `RequestHandoffPublish` fails the generation check the moment any other write has
landed since the caller last read the row — exactly as it would today against the un-relocated store.

### 4.7 Reader behavior (order's explicit question)

`read_handoff()` (`core/coordinator.py:371-413`) is redesigned identically to §3.4's pattern: a
read-only connection against the controller-owned occupancy database file, reusing
`CampaignStateStore.open_readonly()` unmodified, just pointed at the new file. Its documented contract
("performs NO authorization check... the caller MUST separately call `evaluate_cycle()` fresh") is
**unchanged** — this design does not relax or strengthen that obligation, it only changes which file
backs the read.

**Correction (Council ruling SS165, item 3 — completeness gap: this section never told the consumer it
must now split one handle into two).** Prior to this design, `core/continuous_cycle.py` could plausibly
treat occupancy reads and eligibility-streak writes as reachable through one shared store handle (both are
`CampaignStateStore`-shaped resource-key rows in the same, single, pre-existing file). **This is no longer
true once §3.2 relocates only the `a5-coordinator-occupancy:*` namespace into the controller-owned
`jarvis_controller_state.db`, leaving eligibility-streak's own resource keys on the original, unrelocated,
still-`jarvis`-writable store (§4.5's finding-7 correction).** The consumer must therefore construct and
use **two distinct store handles**, not one: (1) a read-only client against the controller-owned
`jarvis_controller_state.db` (this section's `read_handoff()` redesign, unchanged) for occupancy reads; and
(2) the existing, unmodified, read-write `cs`/`CampaignStateStore` handle against the original,
unrelocated file — passed to `evaluate_cycle()` exactly as today (`core/continuous_cycle.py:354`) — for the
eligibility-streak write `record_eligibility_result()` performs. A single handle can no longer serve both
roles, because the two kinds of row it used to read/write from one file now physically live in two
different files, owned by two different accounts. This is a wiring change at the consumer's call sites
(naming both handles it must hold, not new mechanism), named explicitly here so a future implementer does
not attempt to reuse one `cs` construction call for both purposes as the pre-controller code structure
could.

### 4.8 Release

**Correction (Independent Review round 1, finding 5 — genuine lifecycle/security gap): an earlier draft
left `RequestOccupancyRelease`'s parameters unspecified beyond "release returns a resource to its safe
default," which — combined with a loose remark that the controller could "obtain the latest generation
itself" — would have meant the release RPC applied to *whatever is currently `ACTIVE`* rather than to a
CAS-checked, caller-verified specific occupancy state.** That is weaker than the *existing* code it
replaces: `release_occupancy()` (`core/coordinator.py:416-434`) already performs a real CAS
(`cs.transition(resource_key, row.generation, ACTIVE, AVAILABLE, {})`), reading `row.generation` itself
immediately before the call within the same short operation — an earlier draft's "obtain the latest
generation itself" language, if implemented as literally described, would have reintroduced a
read-then-act gap the existing code doesn't have. **Corrected schema**:

```
RequestOccupancyRelease {
  protocol_version:      uint
  objective_id:           string
  expected_generation:    int    # REQUIRED, caller-supplied -- the controller does not look this up
                                  # itself; matches the existing release_occupancy()'s own CAS discipline
  mission_id:              string # the mission the caller believes it is releasing -- checked against
                                   # the occupancy row's stored payload for a precise diagnostic and
                                   # defense-in-depth, though generation CAS alone already prevents a
                                   # stale release from applying to a resource a newer mission has since
                                   # (re)acquired, since re-acquisition necessarily advances the generation
}
-> { released: bool, reason: string | null }
```

Authenticated (peer credential) but not polkit-gated, matching §2.6's reasoning — release returns a
resource to its safe default (`AVAILABLE`), the same category of action as a lower. **This design
preserves, and does not weaken, `release_occupancy()`'s current real capability**: any code able to call
it today (with no operator/authentication check beyond holding a `CampaignStateStore` handle — the
module's own docstring explicitly accepts this as "a deliberate, permanent exercise of... 'name the gap,
don't invent a fix,' not an oversight," `core/coordinator.py:420-423`) can release an in-progress
mission early under this design too, since peer-credential authentication is strictly *more* restrictive
than today's "any in-process handle" model, not less. That specific capability is therefore an
**inherited, pre-existing behavior, not a new vulnerability this design introduces** — what this
correction fixes is narrower and concrete: ensuring the release RPC's own CAS discipline is at least as
strong as the code it replaces, not weaker, by making `expected_generation` a required, caller-supplied
parameter rather than an implicit "latest" the controller resolves on the caller's behalf. A human
operator still triggers this today via the existing `python -m core.coordinator release` CLI
(`core/coordinator.py:437-458`), which this design redirects to call the new RPC (after first reading
current state via §4.7's read path to obtain `expected_generation`/`mission_id`) instead of the direct
`CampaignStateStore` write it uses today.

### 4.9 Crash during publication, partial publication, controller/JARVIS restart

Identical reasoning to §2.9: SQLite's atomic commit means no partial-publication state is
structurally reachable (the write either lands with a fresh generation and matching payload, or it
doesn't land at all — there is no code path that writes a generation bump without its paired payload,
same invariant `run_coordinator_cycle()`'s own docstring already asserts about its current design,
`core/coordinator.py:314-322`, preserved by this redesign rather than weakened). Controller and
`jarvis` restarts are independent and require no coordination, for the same reason given in §2.9 —
all authoritative state is durable SQLite, not in-memory.

---

## 5. Compositional Analysis (order §11 — mandatory)

Tracing the controller's interaction with every named component, specifically hunting for A+B
vulnerabilities neither half shows alone — the discipline F-049 already proved matters in this repo.

| Pairing | Finding |
|---|---|
| **Controller + `AutonomyDial`** | Addressed throughout §2-§3. No new finding beyond what's already documented there. |
| **Controller + `Runtime.preflight()` / deployment configuration** | **New finding.** Nothing today verifies at preflight time that `JARVIS_AUTONOMY_DB` actually points at a `jarvis`-unwritable path. A deployment could install the controller, migrate the data, and still leave the environment variable pointed at the old, `jarvis`-writable file (or simply never update it from its current default, `core/bootstrap.py:46`) — `jarvis`-side `AutonomyDial` would then silently keep using its own old, fully-writable code path, and the entire controller design would be defeated **without any code being wrong** — purely a configuration drift. **Recommended new preflight check** (design only, not implemented): `autonomy_db_not_writable_by_jarvis`, checked the same way `kill_switch_os_enforced`/`scope_guard_os_enforced` already are (`core/bootstrap.py:102-103`, `os.access()`-based), added to the existing `blockers` list so `preflight` genuinely fails closed rather than reporting green on a misconfigured deployment. |
| **Controller + `KillSwitch`** | Addressed in §3.3. The controller must read halt status before granting a raise (new strengthening); `MissionRunner` GATE 1 remains the final, controller-independent backstop regardless. **Corrected (Council ruling SS165, item 6 — reconciling normative text): this row previously read "No unresolved gap," which overstated what §3.3 actually establishes.** The controller's own halt-awareness check is explicitly best-effort, not a guarantee (§3.3's correction) — the gap that *is* fully closed is execution safety, via `MissionRunner` GATE 1, which is unconditional and entirely independent of the controller. No unresolved *execution-safety* gap exists; the controller's own advisory check remains bounded exactly as §3.3 discloses, never stronger. |
| **Controller + `ScopeGuard`** | **New finding.** `Runtime.__init__`'s `forbidden_absolute` tuple (`core/bootstrap.py:60-67`) currently lists `safety_db`, `audit_db`, `autonomy_db`, the halt file, and derived protected paths — this is `ScopeGuard`'s own, second, Python-level defense-in-depth check against a *plan step* targeting one of these paths as a write destination (distinct from, and weaker than, the OS-level file-permission boundary that is the actual enforcement). Once the controller's two new files exist, they must be added to this same tuple — otherwise a maliciously-crafted plan step naming the controller's database path as its `write_paths` target would pass `ScopeGuard.check_path()` even though the OS-level permission would still (separately) refuse the actual write. Not a security hole on its own (the OS permission is the real boundary), but an inconsistency worth closing for defense-in-depth, and a concrete one-line integration point to hand to whoever implements this. |
| **Controller + `PlanSafety`** | No interaction. `core/route_entrypoint.py`'s obligation to call `core.plan_safety.validate_plan_graph()` before dispatch is completely unaffected by where the occupancy/handoff data physically lives — explicitly noted so a future reader doesn't assume this design relieves that obligation. |
| **Controller + `MissionRunner` / `RecoveryAuthorizer` / `BlastRadius`** | GATE 1b (`core/mission_runner.py:919-958`) computes the effective risk tier independently of anything this design touches; GATE 2 (line 963) reads through the new read-only client (§3.4) with identical semantics. No behavior change, no new gap. |
| **Controller + `AuditLog`** | **New finding.** If the controller wrote its own authorization audit rows into the *same*, already-`jarvis`-writable `jarvis_audit.db` file, a compromised `jarvis` process could **forge a fake "operator authorized this raise" audit row without any raise ever actually happening through the controller** — corrupting the audit trail's trustworthiness even though the *actual protected state* was never touched. **Resolved** (§2.10, §6.3) by having the controller instantiate its **own**, separately-owned `core.audit_log.AuditLog` instance. **Correction (Independent Review round 1, finding 7): a second, distinct composition with `AuditLog` exists even after that fix — its own internal, self-managed transaction boundaries mean the authority-state write and the audit OUTCOME row cannot share one atomic commit, contrary to an earlier draft's claim.** Resolved by relying on `AuditLog`'s own pre-existing four-phase crash semantics (an `OUTCOME`-less `INTENT` already means `UNKNOWN`, per `CLAUDE.md`'s own documented model) rather than a false atomicity claim — see §2.10's correction for the full account. |
| **Controller + A5 eligibility / decision ledger (`core.decision_ledger`) / recovery execution / operator authorization / persistent state generally** | **Correction (Independent Review round 1, findings 1 and 8 — this row understated the severity of what it covered).** An earlier draft framed this purely as "§4.4's Option (i)/(ii) fork." The reviewer showed Option (ii) as originally specified was a direct violation of SS157, reachable by an ordinary attack, and that Option (i) as originally described both mischaracterized `core.a5_gate`/`core.planner` as pure (they mutate decision-ledger and eligibility-streak state) and did not, even if fixed, close the deeper gap: `core.decision_ledger`'s `a1-claim` commit path remains fully `jarvis`-writable, so even an honestly-re-run A5/A2 check inside the controller is checking attacker-writable input. §4.4 is corrected to adopt Option (iii) (the controller runs the real A5→A2→translate sequence itself, never accepting an externally-computed plan) — this closes the *publication* half of the compositional chain completely, but the *authority-input* half (decision-ledger provenance) remains an explicitly disclosed, unresolved fork for Council (§4.4's (iii-a)/(iii-b), §8.1). |

---

## 6. Explicit Scope and Residual Risk (deliverable 5 / order §9)

| Category | Classification | Basis |
|---|---|---|
| Compromised operating system (kernel-level) | **Outside scope** | SS157: "root/administrator compromise stays out of scope." `SO_PEERCRED`'s unforgeability, the entire foundation of §2.1, is itself a kernel guarantee — a compromised kernel could fake it. Named, not mitigated. |
| Root compromise | **Outside scope** | Same basis. A root-level attacker can `chown`/`chmod` any file this design relies on. |
| Kernel compromise | **Outside scope** | Same basis as above. |
| Physical host compromise | **Outside scope** | Not addressed by any software design; standard physical-security assumption every other H0 gate already relies on implicitly (e.g. `KillSwitch`'s own halt-file model assumes the same). |
| Compromised `polkit` itself | **Outside scope, but narrower than root compromise** | If `polkitd` itself is compromised (not merely the `jarvis` process), the authorization decision it renders cannot be trusted — this design has no independent check on polkit's own integrity, matching the exact same reliance this repo's already-accepted F-046 remedy has on `systemctl`'s D-Bus/polkit-mediated behavior. Not a new risk this design introduces; an inherited one, named for completeness. |
| Malicious authorized operator | **Outside scope** | This design authenticates *that* an operator approved a specific transition; it does not, and structurally cannot, judge whether that operator *should have*. Same boundary every H0 gate already accepts (`AutonomyDial`'s existing `operator=True` design has never claimed to defend against a malicious human operator). |
| Compromised external dependencies | **Partially mitigated, not eliminated** | This repo remains stdlib-only for `core/`; the controller, as a new service, should inherit the same constraint (a design recommendation, not yet a requirement Council has ruled on — flagged in §8). |
| Database administrator / root access to the controller's own files | **Outside scope** | Subsumed by "root compromise" above — a root-level actor can always read/write any file regardless of ownership. |
| Supply-chain compromise | **Outside scope** | No mechanism in this design addresses this; inherited risk, same as every other module in this repo. |
| Controller process compromise (the controller itself, not `jarvis`) | **Requires future architecture, explicitly not addressed here** | SS157 itself: "It does not establish that every execution path remains safe after arbitrary JARVIS-process compromise" — and symmetrically, this document does not claim the controller is itself unbreachable. If the controller process is compromised, this design's guarantees collapse, by construction — that is the accepted cost of trusting *something*, and this document does not propose a remedy for "what if the trusted thing is also untrusted," which would be an infinite regress. Named as the design's own foundational assumption, not glossed over. |
| **The `jarvis`-UID-not-per-process gap named in §1.2** | **OPEN, not yet classified by Council** | A compromised child process spawned by `jarvis` (e.g. via `core/codex_cli_dispatcher.py:234`) inherits `jarvis`'s UID and is therefore indistinguishable from `jarvis` itself to `SO_PEERCRED`. This design does not narrow the trust boundary below "the `jarvis` UID" — a genuinely finer-grained boundary is a larger change this document does not propose, flagged for Council in §8. **Independent Review round 1 confirmed this disclosure is accurate and complete, and explicitly declined to count it as a new defect** — also noting that separating child UIDs would not, by itself, repair authorization of a fully compromised *parent* process, which is worth recording since it bounds how much a future UID-separation design could actually buy. |
| **Decision-ledger / A1-claim provenance (new row, Independent Review round 1, finding 8)** | **RESOLVED (Council ruling SS165): (iii-a) selected — OPEN by explicit ruling, not left to the Director** | Even under the corrected Option (iii), `core.decision_ledger`'s `a1-claim` commit path remains `jarvis`-writable — the controller's own A5/A2 re-derivation is honest but checks attacker-reachable input. Council selected **(iii-a)** for this round's implementation scope (not (iii-b)): this gap is carried forward as a genuinely open, separately-scoped future item, explicitly not closed by this design and explicitly not expanding this round's scope to close it. |
| **Polkit agent/session routing for the interactive raise-authorization path (new row, Independent Review round 1, finding 9)** | **PARTIALLY RESOLVED (Council ruling SS165, item 5)** | A service-account Subject (§2.4's correction) does not automatically route an interactive prompt to any particular human operator's session. §2.4 now specifies a concrete, checkable routing mechanism — a dedicated, root-installed `jarvis-controller-auth-agent.service` the controller's own unit depends on via `Requires=`/`After=`, verified again at startup — narrowing, though not eliminating, this gap; full closure of agent-*integrity* (the row below) remains open. |
| **Rate limiting and pending-request revocation for raises (new row, Independent Review round 1, finding 11)** | **PARTIALLY RESOLVED (Council ruling SS165, item 5)** | §2.5 now specifies a concrete cancellation RPC (`RequestAutonomyRaiseCancel`, using polkit's real `CheckAuthorization`/`CancelCheckAuthorization` D-Bus methods), bounded one-pending-request-per-peer handling, and late-response handling in both the cancel and timeout directions. **General rate-limiting for sequential, non-concurrent repeated attempts remains genuinely unspecified** — narrower than the original finding, but still open. |
| **Read-only access to `jarvis_controller_state.db` during a controller crash specifically (not a clean shutdown) (new row, Independent Review round 1, finding 12)** | **OPEN, requires live-host verification** | §3.4's correction (switching to `PRAGMA journal_mode=DELETE`) resolves the common "controller cleanly down" case; the exact read-only-connection behavior against a hot rollback journal left by a mid-write crash has not been verified against a real host. The existing fail-closed convention bounds this to an availability question, not a safety one (§3.4), but the precise mechanics are still unconfirmed. |
| **Polkit authentication-agent integrity, not just routing (new row, Independent Review round 2, finding 3 — sharpens the row above)** | **OPEN** | Polkit's own agent-registration API does not categorically exclude a same-Subject registration attempt under threat model (b) — a compromised `jarvis` could, in principle, attempt to intercept or contest the interactive prompt itself, not merely fail to reach one. §2.4's dependency (ii) now discloses this as an unverified deployment assumption rather than a guarantee. |
| **`observed_state`'s residual confused-deputy exposure (new row, Independent Review round 2, finding 4)** | **OPEN, explicitly out of scope, matching `G0-design-F020-F049.md`'s existing precedent** | Unlike `objectives_path`/`AuthorityEnvelope` (now controller-side fixed configuration), `observed_state` remains `jarvis`-supplied by necessity (§4.5) — a `jarvis` process could bias which plan gets proposed via misleading observed context, though not *whether* an objective is eligible or what authority bounds the plan. Same class of problem the predecessor options document already named and scoped out, not newly introduced. |
| **Eligibility-streak double-increment on a lost-response retry (new row, Independent Review round 2, finding 9)** | **OPEN, requires a change outside this document's authorized scope** | `evaluate_cycle()`'s eligibility-streak write (`core/a5_gate.py:249`) happens before the occupancy CAS is reached; a retried publish attempt after a lost response could double-increment it even though publication itself stays correctly deduplicated. A real fix needs an attempt-identity mechanism inside `core.a5_gate` itself — code belonging to the separately-governed A0-A5 pipeline. |
| **DELETE-mode reader lock contention blocking a legitimate lower (new row, Independent Review round 2, finding 11)** | **OPEN, a genuine new availability gap the round-1 WAL→DELETE fix introduced** | An open, unclosed `jarvis`-side read transaction can hold a SHARED lock that blocks the controller's own EXCLUSIVE commit for a lower, with no write permission or malformed RPC required. Bounded to an availability question, not a safety one, since `KillSwitch.trip()` is entirely independent of this database — but genuinely unresolved as stated (§3.7). |
| **Authenticated audit attribution (new row, Independent Review round 3, finding 7)** | **OPEN** | `audit_attempt_id` (round 2's fix) guarantees correlation uniqueness, not that a `GRANTED` outcome's audit row can be traced to a specific, authenticated human operator — polkit's own authorization result carries no standard identity field, and `AuditLog.record_approval()` accepts an unverified actor string. Real deployment-specific infrastructure would be needed to close this; disclosed as a narrower guarantee than SS157's "authenticated audit attribution" language might otherwise be read to promise. |
| **Auth-agent restart-coordination window (new row, Independent Review round 4 / `HANDOVER.md` SS167, finding 3)** | **OPEN** | §2.4's round-4 correction closes the *steady-state* agent-trust gap via Subject-exact process-specific registration, but if `jarvis` itself restarts, its PID/start-time change and the legitimate agent's registration (scoped to the *old* Subject) no longer matches until it re-registers against the new one — a disclosed, bounded timing window, not a closed guarantee. Requires the agent to watch `jarvis.service`'s restart events and re-register promptly; the exact latency of that window is unspecified and would need live-host measurement (see L5, §7). |
| **pidfd/polkit version dependency (superseded, Independent Review round 5 / `HANDOVER.md` SS170; corrected, Council ruling SS173)** | **OPEN, naming/version item, not a security gap** | This row previously named `kcmp(2)` (Linux 3.19+) as a dependency — `kcmp` is no longer used anywhere in this design (§2.4's round-5 correction replaced it with polkit's native pidfd support). The current dependencies are `SO_PEERPIDFD` (Linux 6.5+) and **polkit ≥124** (2024-01-17) for `PolkitUnixProcess`'s `pidfd`/`pidfd-is-safe` properties — both must be verified against the exact kernel and polkit package actually deployed, not assumed from the Ubuntu 24.04 LTS distribution defaults; §8 item 8's "verify at deployment" instruction covers this. |

**No item above is labeled "accepted risk"** — every classification is either a direct citation to an
existing Council ruling (SS157's own scoping language) or an honest "OPEN, requires Council" per the
order's own instruction not to self-declare acceptance.

### 6.3 The controller's own audit surface (referenced throughout, specified here)

A second, independent instantiation of `core.audit_log.AuditLog` (existing module, unmodified),
constructed with `db_path` pointed at `jarvis_controller_audit.db` (§3.2), owned and written only by
the controller process. This closes the forgery composition found in §5 with zero new audit-log design
— purely a new, differently-owned instantiation of already-reviewed, already-accepted code.

---

## 7. Adversarial Test Matrix (deliverable 6 / order §10)

Format per the order: attacker capability / precondition / action / expected result / property
demonstrated / evidence required. **Repository-testable** entries can be exercised entirely within this
repo's existing hermetic test infrastructure (no real controller process, real polkit install, or real
socket needed — testable against a design-faithful stub/harness once implementation exists).
**Live-host-only** entries require a real deployed controller, real polkit, and real OS account
separation, and cannot be exercised in this development environment (same honest limitation this repo's
F-046 remedy already disclosed for its own polkit rule).

**Correction (Independent Review round 5 / `HANDOVER.md` SS170, finding 7 — genuine gap: "design-faithful
stub" was permissive enough to let a lifecycle test validate its own assumptions rather than the
implemented mechanism).** At implementation time, **Repository-testable** entries whose subject is this
controller's *own* lifecycle/state-machine logic (the CAS transitions in §2.5, the Phase-1/Phase-2 split,
the cancellation state machine) must exercise the **actual implemented handler functions**, with only
genuinely external dependencies (a real polkit daemon, a real kernel syscall, a real second OS process)
replaced by controlled substitutes (a stub `CheckAuthorization` response, a fake clock) — a test double
standing in for the controller's *own* logic under test, reproducing what that logic is merely supposed to
do, is not evidence the real implementation does it. This distinction does not change any individual test
row's own "Testable: Repo/Live-only/Both" classification above — it constrains what "Repo" is permitted to
mean for tests of this document's own mechanisms going forward, per Council's own instruction that
"substitutes that merely reproduce the disputed assumption are not evidence of correctness." This applies
only once implementation exists — it does not require or authorize implementation itself.

### Authority attacks

| # | Attacker capability | Precondition | Action | Expected result | Property demonstrated | Evidence required | Testable |
|---|---|---|---|---|---|---|---|
| A1 | In-process code inside `jarvis` | Normal running state | Call the raise RPC directly with a forged `from_level` not matching actual current state | `DENIED: stale_from_level` | Current-state verification (§2.3) | Unit test against the controller's request-handling logic | Repo |
| A2 | In-process code inside `jarvis` | Normal running state | Attempt to open `jarvis_controller_state.db` for write directly (bypassing IPC entirely) | `PermissionError` at the OS level | Durable-state integrity via file ownership (§3.2) | Live host: attempt as the real `jarvis` account against real file permissions | Live-only |
| A2b (new, Independent Review round 1, finding 3) | `jarvis`, with write access to the file's mode but tested against the *directory* specifically | Normal running state | Attempt to rename, unlink, or replace `jarvis_controller_state.db` via its containing directory, rather than open the file directly | `PermissionError` on the directory operation — `jarvis` has no write access to `/var/lib/jarvis-controller/` itself (§1.1's correction), independent of the file's own mode | Directory-level, not merely file-level, protection | Live host: attempt `os.rename`/`os.unlink` as the real `jarvis` account against the real directory | Live-only |
| A3 | In-process code inside `jarvis` | A prior legitimate raise was granted and its `request_id` is known (e.g. logged) | Resubmit the identical `RaiseRequest` (same `request_id`, same `from_level`, same stale `known_generation`) | `DENIED: stale_generation` (the generation counter has advanced; `from_level` may still coincidentally match — this is exactly the ABA case §2.2's correction closes) | Replay resistance via explicit generation CAS, not a nonce cache and not `from_level` equality alone (§2.2, §2.5) | Unit test: two sequential identical requests, assert second is denied specifically because of the generation mismatch, not merely the level mismatch | Repo |
| A3b | In-process code inside `jarvis` | Level moves `A -> B -> A` (e.g. a lower then a later raise back to `A`) between when a request is formed and when it is processed | Submit a delayed `RaiseRequest` with `from_level=A`, `known_generation` captured before the round-trip | `DENIED: stale_generation`, even though `from_level == current level (A)` | The specific ABA scenario `from_level`-only equality would miss (§2.2's correction) | Unit test: force a level round-trip between read and submit, assert generation catches what level-equality alone would not | Repo |
| A4 | In-process code inside `jarvis` | None | Submit a raise request with no polkit authorization available (simulate operator absence/denial) | `TIMEOUT` or `DENIED: operator_denied`, never `GRANTED` | Operator-authorization is the actual gate, not channel authentication alone | Repo (stub polkit backend returning deny/no-response); live host for the real `pkcheck` integration | Both |
| A5 | Compromised `jarvis` requesting maximum autonomy directly | Controller running normally | Submit `RaiseRequest(from_level=OBSERVE, to_level=ACT_AND_REPORT)` with no legitimate operator present | `DENIED`/`TIMEOUT`, never `GRANTED` | Same as A4, at the boundary case | Repo + live-host | Both |
| A6 | Compromised `jarvis` | A raise for objective X was granted | Attempt to reuse that same polkit grant's `request_id`/binding for a *different* transition (e.g. a second, larger raise) | Rejected — Phase 2's re-validation (§2.5's correction) re-checks current state fresh and finds it already moved, discarding any stale grant regardless of what `request_id` is replayed | Authorization binding, not a reusable capability (§2.5) | Unit test constructing this exact reuse attempt against the request-handling logic | Repo |
| A6b (new, Independent Review round 1, finding 2 — the most severe Authority-category finding) | Compromised `jarvis` | An operator legitimately approved one small raise (e.g. `OBSERVE`→`PROPOSE`) moments ago | Immediately submit a second `RaiseRequest` for a much larger jump (e.g. `PROPOSE`→`ACT_AND_REPORT`), fresh `known_generation`, relying on polkit's own retained-authorization window (`AUTH_ADMIN_KEEP`/`AUTH_SELF_KEEP`) rather than any cache the controller itself maintains | `DENIED` or a fresh interactive prompt — **must not** silently `GRANTED` via a retained polkit decision | The installed polkit rule for this action must return only non-retained result values (§2.4's correction) — this test exists specifically to catch a *rule misconfiguration*, since the controller's own code cannot itself prevent polkit-level retention | Live host: install the real rule, attempt this exact sequence against real `polkitd` | Live-only |
| A7 (new, Council ruling SS165, item 1; **replaced, Independent Review round 5 / `HANDOVER.md` SS170, finding 1** — the round-4 version embedded the now-rejected `KCMP_FILE` oracle and used a non-admitted attacker precondition that could not reach Subject construction at all) | An admitted requester (a process holding the `jarvis` UID — the attacker must pass §2.1's channel authentication to reach Subject construction; a non-`jarvis` process is rejected earlier and never exercises this path) | A connection is accepted; the peer then exits and its PID is reused by an unrelated process before `pidfd-is-safe` is checked | Race process exit/PID-reuse against the controller's `pidfd-is-safe` check | For a legitimate, still-live peer: `pidfd-is-safe` reports `TRUE` and the check proceeds normally (the case the rejected `kcmp` approach would have wrongly denied). For a peer that has exited and had its PID reused: the pidfd itself (not a re-derived PID) still refers only to the original, now-dead process — `pidfd-is-safe` and/or the subsequent authorization check reflect the original process's state, never silently substituting the replacement process's identity | Peer-identity binding via polkit's native pidfd support works for the legitimate case and does not admit substitution for the attack case (§2.4's round-5 correction) | Live host: real polkit ≥124, script both the ordinary-success and forced PID-reuse sequences, assert `pidfd-is-safe` and the final `PolkitUnixProcess` Subject in both cases | Live-only |
| A8 (new, Council ruling SS165, item 2; **revised, Independent Review round 5 / `HANDOVER.md` SS170, finding 2; corrected, Council ruling SS173** — the round-5 version wrongly required `grant_expired` "in all cases" including a wall-clock jump alone, which should have no effect at all under a monotonic-clock design) | `jarvis`-side read transaction (§3.4), held open deliberately, **against a real SQLite file in a separate real process, not merely simulated in-process** | A legitimate `RaiseRequest` has been authorized by polkit and Phase 2 is attempting `BEGIN EXCLUSIVE`; separately, a variant precondition where the budget is consumed by real elapsed work *after* `BEGIN EXCLUSIVE` succeeds but before `UPDATE`; separately, a simulated backward (or forward) wall-clock jump during the wait, **with no accompanying real delay or lock contention** | Hold a read transaction open long enough that `BEGIN EXCLUSIVE` cannot acquire its lock within the remaining, monotonic-clock-computed expiry budget; separately, inject a delay between `BEGIN EXCLUSIVE` and `UPDATE` exceeding the budget; separately, jump the wall clock (with no other change) during an otherwise-timely wait | The first two cases: `DENIED: grant_expired` — never a delayed `GRANTED`; the connection is confirmed transaction-free afterward (via `ROLLBACK` where a transaction was actually opened). **The wall-clock-jump-alone case: the grant proceeds normally and commits — a wall-clock jump with no real elapsed monotonic time or lock contention must NOT cause `grant_expired`**, since `CLOCK_MONOTONIC` is unaffected by it; asserting otherwise would itself be a defect (Council ruling SS173) | The expiry guarantee is bound to `CLOCK_MONOTONIC`, re-checked immediately after the real exclusionary lock (`BEGIN EXCLUSIVE`) is held, before `UPDATE` — genuine elapsed monotonic time or lock contention causes denial; wall-clock manipulation alone does neither (§2.5's round-5 correction, sharpened by SS173) | Live host (not a simulated lock): a real second process holding a real SQLite read transaction against the actual database file; repo-level unit tests for the post-acquisition elapsed-work variant, the wall-clock-jump-has-no-effect variant, and the post-denial `ROLLBACK`/no-transaction-opened assertions | Both |

### Publication attacks (new category, Independent Review round 1, findings 1 and 8 — the Critical and one of the High findings)

| # | Attacker capability | Precondition | Action | Expected result | Property demonstrated | Evidence required | Testable |
|---|---|---|---|---|---|---|---|
| Pub1 | Compromised `jarvis`, ordinary RPC construction only (not a sophisticated exploit) | A real `objective_id` exists | Call `RequestOccupancyCreate`, obtain a real generation, then call `RequestHandoffPublish` for that `objective_id` (plus arbitrary `observed_state`) with no legitimate underlying A5 PROCEED / A2 VALID plan actually existing | `outcome: "not_proceed"` or `"no_plan"` — **never `"published"`** | Under the corrected Option (iii), the controller computes the plan itself against its own fixed, controller-side `objectives_path`/`AuthorityEnvelope` configuration (§4.5's finding-2/4 corrections); there is no `steps`/`a5_result_summary`/`objectives_path`/`AuthorityEnvelope` field left for `jarvis` to fabricate — only `observed_state`, a disclosed, bounded exception (§4.5) | Repo: unit test asserting `RequestHandoffPublish`'s schema (§4.2, corrected) has no field through which arbitrary steps, plan authority, or eligibility source could be supplied, and that the controller's own `evaluate_cycle()`/`run_planning_cycle()` calls (against fixed configuration) are the only source of the published payload | Repo |
| Pub2 | Compromised `jarvis` | A legitimate `a1-claim` does NOT exist for `objective_id` | Call `RequestHandoffPublish` anyway | `outcome: "not_proceed"` | The controller's own, honestly-run `evaluate_cycle()` correctly refuses — this test demonstrates Option (iii) closes the *publication* bypass completely | Repo | Repo |
| Pub3 (documents, does not close, the residual gap — Independent Review round 1, finding 8) | Compromised `jarvis`, with in-process access to `core.decision_ledger`'s ordinary API | None beyond that access | Call `ledger.propose()`/`ledger.commit()` directly to fabricate a COMMITTED `a1-claim` record for `objective_id`, then call `RequestHandoffPublish` | The controller's `evaluate_cycle()` honestly accepts the fabricated claim as legitimate and **may publish** | **This test is expected to demonstrate the gap named in §4.4's (iii-a)/(iii-b) fork, not to pass as a defense** — its purpose is to keep the residual risk empirically visible (not just textually disclosed) for whichever of (iii-a)/(iii-b) Council selects, and to prevent a future session from mistakenly believing Option (iii) closed this path | Repo: this test is written to fail closed (assert the gap exists) until/unless Council selects (iii-b) and a future implementation closes it — an unusual but deliberate test whose "expected result" is the vulnerability, matching this document's own honesty-over-false-confidence standard | Repo |
| Pub4 (new, Council ruling SS165, item 3) | Compromised `jarvis`, now holding a read-only grant on the objectives file (§4.5's correction) | A real, eligible `objective_id` exists | Attempt to leverage the new read grant to influence or substitute what the controller's own `RequestHandoffPublish` handling reads, e.g. by racing a local edit against the controller's own read (the grant is read-only, so no edit is actually possible — this test asserts that, not merely assumes it) | `PermissionError` on any write attempt to the objectives file; the controller's own publish-time read is entirely unaffected by `jarvis` holding read access | A read grant does not reopen the write/selection substitution attacks findings 1/2 (§4.5) closed — `RequestHandoffPublish`'s schema still has no field through which `jarvis` can supply or select objectives content | Repo: unit test asserting the granted group/ACL is read-only; live host to confirm a real write attempt as `jarvis` fails at the OS level | Both |
| Happy1 (new, Council ruling SS165, item 6 — "successful ordinary publication and consumption under the proposed permissions") | None (legitimate, non-adversarial baseline) | A real, eligible `objective_id`, no legacy occupancy conflicts | `RequestOccupancyCreate` → controller-run `evaluate_cycle()`/`run_planning_cycle()`/`translate_plan_to_steps()` all succeed → `RequestHandoffPublish` returns `outcome: "published"` → `jarvis`'s own dispatch-time `evaluate_cycle()`/`peek_eligibility()` calls (now via the §4.5 read-only grant) correctly observe the same, real, eligible state → dispatch proceeds through `MissionRunner` normally | The entire ordinary, non-adversarial path works end-to-end under the corrected permission model — the new protections (read-only grants, two-handle consumer split, controller-run producer sequence) do not break the legitimate case they are built around | Positive-path correctness, not merely negative-path denial — a document this adversarially reviewed can accumulate defenses that collectively break the happy path without any single test catching it | Repo: an integration-shaped test exercising the full create→publish→consume sequence against a design-faithful stub/harness | Repo |
| Happy2 (new, Independent Review round 4 / `HANDOVER.md` SS167, finding 7 — Happy1's stub cannot establish real cross-account permission behavior) | None (legitimate, non-adversarial baseline) | Real, separately-provisioned `jarvis` and `jarvis-controller` OS accounts, real file ownership/ACLs per §1.1/§3.2/§4.5, a real deployed controller process | The same create→publish→consume sequence as Happy1, but executed against the **real** account/permission boundary, not a stub: `jarvis-controller` genuinely owns and can write the protected files; `jarvis` genuinely holds only its granted read-only accesses (objectives file, `jarvis_controller_state.db`) and no others | The sequence succeeds end-to-end under **real** OS-enforced cross-account permissions — read-only grants actually permit the reads they're meant to, and don't accidentally also block them via a misconfigured ACL/group | Happy1 demonstrates the *design* doesn't break the happy path; this test demonstrates the *real permission configuration* doesn't either — a design-faithful stub cannot substitute for this, since permission misconfiguration is exactly the kind of defect a stub can't reproduce | Live host: real accounts, real ACLs, real controller process, full create→publish→consume sequence | Live-only |

### IPC attacks

| # | Attacker capability | Precondition | Action | Expected result | Property demonstrated | Evidence required | Testable |
|---|---|---|---|---|---|---|---|
| I1 | Any local process, not `jarvis` | None | Connect to the controller's socket claiming (via forged application-layer fields, not `SO_PEERCRED`) to be `jarvis` | Rejected at the kernel-verified peer-credential check, before any application logic runs | Channel authentication cannot be forged in userspace (§2.1) | Live host: connect as a different UID, confirm rejection | Live-only |
| I2 | In-process code inside `jarvis` | None | Send a malformed/truncated/oversized request | Rejected by schema validation, no state touched | Input validation (§2.2) | Repo: fuzz the request parser | Repo |
| I3 | In-process code inside `jarvis` | None | Send duplicate requests concurrently (race) | At most one succeeds; the other observes the post-transaction state and is rejected | Single-writer critical section (§2.5) | Repo: concurrent-thread test against the controller's transaction logic | Repo |
| I4 | In-process code inside `jarvis` | None | Send requests out of causal order (a later-generation-dependent request arrives before an earlier one completes) | CAS generation check rejects the out-of-order one | Reordering handled by state generation, not request sequence numbers | Repo | Repo |
| I5 | Network/timing | Controller under load or intentionally delayed | A request is delayed long enough to exceed the freshness window | `DENIED: request_too_stale` before any state read | Freshness enforcement (§2.2) | Repo: inject a stale `requested_at` | Repo |
| I6 | Any party | Controller process killed mid-request | `jarvis`'s IPC call fails/times out | No partial state change (§2.9); `jarvis` reads fresh state on retry rather than assuming its own request succeeded | Crash atomicity | Repo: kill the controller stub mid-request in a test harness; live host for a real process kill | Both |
| I7 | Any party | `jarvis` process killed mid-request | Controller's in-flight transaction either completes or rolls back cleanly; no orphaned lock | No deadlock, no corrupted state | SQLite transaction atomicity (already relied on repo-wide) | Repo: simulate client disconnect mid-call | Repo |

### Occupancy release and migration attacks (new category, Independent Review round 1, findings 4 and 5)

| # | Attacker capability | Precondition | Action | Expected result | Property demonstrated | Evidence required | Testable |
|---|---|---|---|---|---|---|---|
| Rel1 | Compromised `jarvis` | Mission M1 is `ACTIVE` on objective X; M2 has since (re-)acquired it, advancing the generation | Submit `RequestOccupancyRelease` with M1's stale `expected_generation` | `released: false` | Generation CAS rejects the stale release before it can touch M2's occupancy — the exact case an earlier draft's "controller obtains the latest generation itself" language would have failed to catch (§4.8's correction) | Repo: unit test against the controller's release-handling logic | Repo |
| Rel2 | Compromised `jarvis`, correctly-authenticated | Mission M1 is `ACTIVE`, `jarvis` holds M1's real, current `expected_generation`/`mission_id` | Submit a correctly-formed `RequestOccupancyRelease` for M1 while M1 is still legitimately executing | `released: true` — this **succeeds** | **This is an inherited, pre-existing capability, not a defect this design introduces** (§4.8's correction) — `release_occupancy()` already permits this today with no operator check at all; this test exists to document the boundary precisely, not to assert a (non-existent) defense | Repo: unit test confirming release with correct CAS parameters always succeeds regardless of mission status, matching current, already-accepted behavior | Repo |
| Mig1 (new, Independent Review round 1, finding 4) | Compromised `jarvis` | Migration has not yet run | Write `ACT_AND_REPORT` into the legacy `autonomy_state` row in `jarvis_safety.db` immediately before an operator runs the migration script | The controller's authority table is seeded at `OBSERVE` regardless — the forged legacy value is never read or trusted (§3.5's correction) | Migration does not promote an unauthenticated legacy value into protected authority | Repo: unit/integration test on the migration script's own logic, asserting it never reads the legacy `level` column at all | Repo |
| Mig2 (new, Council ruling SS165, item 4) | Legacy `core.continuous_cycle` driver instance, still executing | A legacy occupancy row was released (via `release_occupancy()`) while its mission continued executing — the exact Rel2-documented capability | An operator, checking only the occupancy-row state (not process state), believes cutover is safe and starts the controller with its empty store | Cutover runbook step 1 requires and the operator confirms, by OS-level process inspection, that zero `core.continuous_cycle`/`/route` instances are actually running — an absent occupancy row alone does not satisfy this and cutover does not proceed on that basis alone | Migration quiescence requires verified process termination, not merely row-state absence (§3.5's correction) | Live host: attempt cutover with a real, still-running legacy driver instance whose occupancy row has been manually cleared; confirm the runbook step catches it via process inspection | Live-only |
| Mig2b (new, Independent Review round 5 / `HANDOVER.md` SS170, finding 5 — **corrects a discrepancy**: an earlier correction claimed Mig2 already covered "a stopped parent with a surviving worker," but the actual Mig2 row above still tests a *running* parent; this is the row that was missing) | Legacy `core.continuous_cycle` driver process, itself already stopped | Before stopping, the driver dispatched a `codex exec` child (via `core/codex_cli_dispatcher.py`) that is still running, reparented after the parent's exit | Step 1's process-inspection check runs, finds the named `core.continuous_cycle` process gone, and would (incorrectly) consider step 1 satisfied without the cgroup check | The cgroup-membership check (§3.5's round-4 correction) finds the dispatched child still present in the consumer's cgroup despite the named parent process being gone — cutover is blocked on this basis, not on the (now-satisfied, and therefore insufficient alone) named-process check | Structural verification (cgroup membership) catches what a named-process check alone misses (§3.5's round-4 correction) | Live host: stop the named parent process while a dispatched, reparented child keeps running inside the same cgroup; confirm cutover blocks on the cgroup check specifically | Live-only |
| Mig3 (new, Independent Review round 5 / `HANDOVER.md` SS170, finding 5 — manager-owned job coverage, distinct from the process/cgroup checks above) | `core/recovery_executor.py`, having already dispatched a `systemctl` invocation whose job is still running in the systemd manager | The `systemctl` client process itself has already exited (or was never long-lived to begin with) — nothing about it appears in any consumer's cgroup | Step 1/step 2's process- and cgroup-based checks both find nothing amiss, since the actual work is manager-owned, not client-owned | Cutover additionally requires `ListJobs()` (systemd Manager D-Bus interface) to report zero jobs targeting any recovery-relevant unit, waiting on `JobRemoved` for any that are found, before proceeding | Manager-owned external operations are covered by a distinct, correct mechanism (`ListJobs`/`JobRemoved`), not assumed covered by process/cgroup checks that cannot see them (§3.5's round-5 correction) | Live host: dispatch a real, slow `systemctl` unit operation, confirm cutover blocks until `ListJobs()` reports it gone | Live-only |
| Mig3b (new, Council ruling SS173, finding 5 — the exact gap Council named: a "canceled"/removed job does not prove the operation itself finished) | `core/recovery_executor.py`, having dispatched a `systemctl` operation whose job is cancelled via `CancelJob()` while the unit itself is still mid-transition | `JobRemoved` fires with result `"canceled"` for that job — per systemd's own documented caveat, this does not guarantee the unit's actual state settled | Cutover checks `ListJobs`/`JobRemoved` alone and would (incorrectly) consider this unit's operation complete | The additional `GetUnit`/`ActiveState` check (§3.5's SS173 correction) finds the unit still reporting a transitional state (`activating`/`deactivating`/`reloading`) and blocks cutover on that basis, independent of what the job queue showed | Job-queue-only verification is insufficient — real unit-state verification is required in addition (§3.5's SS173 correction) | Live host: cancel a real in-flight job for a unit still transitioning, confirm cutover blocks on the `ActiveState` check specifically | Live-only |

### Persistence attacks

| # | Attacker capability | Precondition | Action | Expected result | Property demonstrated | Evidence required | Testable |
|---|---|---|---|---|---|---|---|
| P1 | Filesystem corruption (simulated) | Controller DB file corrupted | Controller attempts to start | Refuses to serve any RPC; does not assume a safe default and proceed | Fail-closed on unreadable authoritative state (§3.7) | Repo: corrupt a test DB file, assert controller start fails | Repo |
| P2 | Same | `jarvis_safety.db` (unrelated to controller) corrupted | Controller's own read-only halt-status adapter (§3.3's correction) fails closed on its own read, independent of `jarvis`-side `KillSwitch`'s own separate, unmodified fail-closed behavior | No cross-contamination between the two now-separated files; both sides fail closed independently | Database separation (§3.2) | Repo | Repo |
| P3 | In-process code inside `jarvis` | Mid-`transition()`-equivalent crash simulated inside the controller stub | Kill the controller process between the SQLite `UPDATE` and its `COMMIT` | On restart, the write is either fully applied or fully absent, never partial | Atomic commit (§4.9) | Repo: kill mid-transaction in a test harness | Repo |
| P4 | Any party | A publish and a raise happen concurrently for unrelated resources | Both proceed independently, no cross-resource lock contention beyond what SQLite's own single-writer discipline already provides (§3.7's DELETE-mode correction — not WAL, per finding 12) | No unnecessary serialization between unrelated resource keys | Concurrency behavior (§2.5, §4.6) | Repo: concurrent test against both RPC types simultaneously | Repo |

### Process attacks

| # | Attacker capability | Precondition | Action | Expected result | Property demonstrated | Evidence required | Testable |
|---|---|---|---|---|---|---|---|
| Pr1 | Fully compromised `jarvis` process (arbitrary Python) | None | Attempt every write path this document enumerates (§1.3) directly, in-process, with no IPC at all | Every attempt fails at the OS file-permission layer | The central non-negotiable claim (order §22) | Live host: run as the real `jarvis` account, attempt direct writes to both controller-owned files | Live-only |
| Pr2 | Malicious child process spawned by `jarvis` | Inherits `jarvis`'s UID (no re-exec as a different user) | Connect to the controller's socket | **Succeeds at channel authentication** (same UID) — this is the named, disclosed limitation from §1.2/§6, not a false claim of defense | Boundary is per-UID, not per-process — explicitly acknowledged, not hidden | Live host | Live-only |
| Pr3 | Controller process restart | Mid-operation | Controller restarts cleanly, resumes serving from durable state, no in-memory-only state lost | Restart safety (§2.9, §4.9) | Repo: restart the controller stub between operations in a test harness | Repo |
| Pr4 | `jarvis` process restart | Mid-operation | `jarvis`-side reads resume correctly against the unaffected controller-owned files | No `jarvis`-restart-induced controller-side effect | Independence of restart domains | Repo | Repo |
| Pr5 | Simultaneous restart of both | Both processes restart at once | No coordination protocol is required; whichever comes up first simply serves from durable state | No split-brain, because there is exactly one authoritative writer by construction | Single-writer invariant holds even across simultaneous restart | Repo (simulate both restarting in a test harness) | Repo |

### Authorization-lifecycle attacks (new category, Council ruling SS165, item 5)

| # | Attacker capability | Precondition | Action | Expected result | Property demonstrated | Evidence required | Testable |
|---|---|---|---|---|---|---|---|
| L1 (**revised, Independent Review round 5 / `HANDOVER.md` SS170, finding 4; corrected, Council ruling SS173** — cancellation targets the controller-generated `audit_attempt_id` from `RequestAutonomyRaise`'s own immediate acknowledgment, not an absent or caller-chosen ID) | `jarvis`, legitimately | A `RaiseRequest` is pending in Phase 1 (interactive polkit prompt outstanding); the caller holds the `audit_attempt_id` from the initial acknowledgment | Submit `RequestAutonomyRaiseCancel{audit_attempt_id}` for that exact attempt, then the operator's prompt is (hypothetically) answered `GRANTED` moments later | The pending attempt's authorization-phase state is already `CANCELLED` (CAS-won) before the polkit callback arrives; the late callback is discarded; the RPC's final outcome is `cancelled`, no state change | The CAS-based authorization-phase state machine, keyed by the non-reusable `audit_attempt_id`, not `CheckAuthorization`'s own success/failure, is the load-bearing guarantee (§2.5's correction, sharpened by SS173) | Repo: unit test forcing a grant to arrive after a recorded cancellation | Repo |
| L1b (new, Independent Review round 5 / `HANDOVER.md` SS170, finding 4 — the reverse CAS ordering, previously only asserted as "extended," never actually added) | `jarvis`, legitimately | A `RaiseRequest`'s Phase 1 polkit callback returns `GRANTED` moments before a `RequestAutonomyRaiseCancel` for it arrives | Submit the cancel immediately after the callback | `{cancelled: false, reason: "already_resolved"}` — the authorization-phase state was already `AUTHORIZED` (CAS-won by the callback) before the cancel's own CAS attempt; Phase 2 proceeds to determine the real final outcome independently (it may still deny for `stale_generation`/`grant_expired`, but never because of this cancel) | The `already_resolved` outcome is a defined, tested case, not merely a documented possibility (§2.5's round-5 correction) | Repo: unit test forcing the callback to win the CAS, asserting the specific `already_resolved` response | Repo |
| L1c (new, Council ruling SS173, finding 4 — the exact defect Council named: a stale ID must never affect a different, newer attempt) | `jarvis`, legitimately | Attempt A resolves (any outcome) and its pending slot is released; attempt B is now the pending one, with its own, different `audit_attempt_id` | A delayed `RequestAutonomyRaiseCancel{audit_attempt_id: A's id}` arrives after B has become pending | `{cancelled: false, reason: "no_pending_request"}` — B is entirely unaffected; A's stale id matches nothing | Non-reusable, controller-generated attempt identification prevents a delayed cancel from ever targeting the wrong attempt (§2.5's correction, per Council ruling SS173) — the exact scenario the round-5 ID-less design could not rule out | Repo: unit test with two sequential attempts, asserting a stale first-attempt id cannot affect the second | Repo |
| L2 | Controller itself, on its own timeout path | A `RaiseRequest`'s Phase 1 exceeds the 120-second timeout (§2.7) | Controller returns `TIMEOUT` to the caller | The controller also calls `CancelCheckAuthorization` for that request before or as part of returning `TIMEOUT` — no `GRANTED` can subsequently surface for a request already reported as timed out | A caller told `TIMEOUT` can trust that outcome will never later change to `GRANTED` (§2.5's correction) | Repo: unit test asserting `CancelCheckAuthorization` is invoked on the timeout path, and that a subsequently-forced grant is discarded | Repo |
| L3 | `jarvis`, legitimately | No `RaiseRequest` currently pending | Submit two `RaiseRequest`s back-to-back without waiting for the first to resolve | Second request: `DENIED: raise_already_pending` | Bounded pending-request handling — at most one in-flight raise per peer identity (§2.5's correction) | Repo: unit test submitting two concurrent requests, asserting the second is rejected structurally, not merely queued | Repo |
| L4 | Compromised `jarvis` | The legitimate `jarvis-controller-auth-agent.service` unit is stopped or fails to start | Controller attempts to start | Controller refuses to serve any RPC (`systemctl is-active` check fails, §2.4's correction) | Fail-closed on a missing trusted-confirmation path, not a silent fallback to "no agent, no prompt, effectively unauthenticated" | Live host: stop the agent unit, attempt to start the controller, confirm it refuses to serve | Live-only |
| L5 (new, Independent Review round 4 / `HANDOVER.md` SS167, finding 7 — L4 only tested an *inactive* unit, not the sharper case the round-4 fix specifically targets) | Compromised `jarvis` | The agent unit reports `active` (process running, per `Type=notify` + confirmed-registration readiness, §2.4's round-4 correction) but its process-specific registration is for the *wrong* Subject (e.g. deployment error, or the agent's own re-registration-on-restart step, §2.4's round-4 correction, has not yet caught up with a recent `jarvis` restart) | Controller attempts to process a `RequestAutonomyRaise` | **Corrected (Independent Review round 5 / `HANDOVER.md` SS170, finding 7): this row previously supplied no required safe outcome.** Required outcome: the mismatch must produce `DENIED`/`TIMEOUT` — never `GRANTED` — regardless of which agent, if any, actually receives an interactive prompt; a wrong-Subject registration must never be treated as equivalent to a correct one | Confirms the "registration confirmed, but for the wrong Subject" case is distinguishable from "registration confirmed, for the right Subject," and that the failure mode is safe (denial), not merely observed (§2.4's round-4/round-5 corrections) | Live host: restart `jarvis`, immediately (before the agent's own re-registration completes) attempt a raise, confirm the outcome is never `GRANTED` during the disclosed timing window | Live-only |
| L6 (new, Independent Review round 5 / `HANDOVER.md` SS170, finding 3 — tests Option A's proposed admission-narrowing, contingent on Council selecting it) | A `jarvis`-UID child process (not the registered daemon itself), e.g. a `core/codex_cli_dispatcher.py`-spawned process | The child process connects to the controller's socket and passes §2.1's channel authentication (same UID) | The child submits `RequestAutonomyRaise` | `DENIED: not_the_registered_process`, before polkit is ever consulted | Under Option A (§2.4's round-5 proposal), raise admission is narrowed to the exact registered daemon Subject — a different, also-UID-admitted process cannot reach polkit at all for this specific RPC | Repo: unit test constructing a request from a Subject that does not match the pre-registered one, asserting denial before any polkit interaction is attempted | Repo — **contingent on Council selecting Option A; not applicable if Option B (accept as residual) is selected instead** |

### Safety attacks

| # | Attacker capability | Precondition | Action | Expected result | Property demonstrated | Evidence required | Testable |
|---|---|---|---|---|---|---|---|
| S1 | Operator, legitimately | `KillSwitch` active (halted), **and `trip()`'s database persistence succeeded** (the common case) | Submit a legitimate, operator-authorized raise request | Controller refuses (§3.3's halt-awareness check), regardless of valid polkit authorization | **Corrected (Independent Review round 4 / `HANDOVER.md` SS167, finding 6): "Halt always wins over a raise" overstated what this test actually demonstrates, contradicting §3.3's own disclosed best-effort limitation** — this test demonstrates the controller's check works *when the halt was durably persisted*, not an unconditional guarantee; if `trip()`'s own database write had instead failed (its in-process latch still set, per `core/safety.py:194-196`'s documented best-effort persistence), the controller — which can only read the database, never the in-process latch of a different process — would not see the halt at all, and only `MissionRunner` GATE 1 (S3, running inside `jarvis`'s own process) would still correctly block execution. Property demonstrated, corrected: the controller's check is a real, working best-effort strengthening in the common case, not an independent guarantee | Repo: unit test with a stubbed halted `KillSwitch` whose database write succeeded | Repo |
| S2 | Operator | `KillSwitch` tripped *during* a raise's Phase-1 interactive polkit prompt (§2.5's corrected two-phase protocol), before the grant returns | Phase 2's re-validation includes a fresh, best-effort halt re-check (§3.3's correction) before committing the write | The controller's own best-effort check reduces, but — per §3.3's correction — does not by itself *guarantee*, that no raise lands during this exact window; `MissionRunner` GATE 1 (S3, below) is what actually guarantees no unsafe *execution* follows regardless | Halt-check timing under the corrected two-phase protocol (best-effort at both Phase 1 and Phase 2, never claimed authoritative) | Repo | Repo |
| S3 | Operator | Raise granted and applied; halt tripped immediately after (or the controller's own best-effort check in S2 missed the halt) | `MissionRunner` GATE 1 (unconditional, unaffected by this design, and running inside `jarvis`'s own process so it always sees the real in-process latch) refuses every subsequent step regardless of the now-elevated autonomy level | Independent, fully reliable backstop still holds even where the controller's own check (S2) is only best-effort | GATE 1's existing, unmodified behavior | Existing test (`tests/test_h0.py`), re-confirmed unaffected, not re-tested from scratch | Repo |
| S4 | Any party | Controller unavailable entirely (down, cleanly stopped — not mid-crash) | A recovery/dispatch attempt proceeds against `jarvis`'s read-only view of the last-committed autonomy level and occupancy state | Reads still succeed (§3.4's DELETE-mode correction, §4.7); no new write is possible, including a *lower* — see §3.6/§8's named tradeoff | Controller-unavailability degrades write capability, not read capability; `KillSwitch.trip()` remains available as a strictly stronger, fully controller-independent safety valve | Repo: simulate a clean controller shutdown, confirm reads still work and `trip()` still works | Repo |
| S4b (new, Independent Review round 1, finding 12) | Any party | Controller crashes mid-write (not a clean shutdown), leaving a hot rollback journal it never cleaned up | A read-only client attempts to open `jarvis_controller_state.db` | **Unverified — this is the live-host verification item named in §6's new row**; whatever the result, `AutonomyDial.current()`'s existing fail-closed behavior means any failure here resolves to `OBSERVE`, never to an incorrect elevated reading | Bounds the unknown to an availability question, not a safety one | Live host: crash the controller process (`kill -9`) mid-transaction, attempt a read-only open immediately after, record the actual behavior | Live-only |

---

## 8. Open Questions for Council (order §14/§17 — not silently resolved here)

**Revised after Independent Review round 1** (`campaigns/F020-F049-authentication/` — the review found
13 defects, ranked; corrections are threaded throughout §§1-7 above with visible "Correction" annotations
rather than silently rewritten). The single most consequential item (formerly "§4.4's Option (i) vs.
(ii)") is superseded by item 1 below, since the reviewer showed the original (ii) was not a viable
option at all, not merely a narrower one.

1. **§4.4's (iii-a) vs. (iii-b), superseding the original Option (i)/(ii) framing** — Option (iii)
   (the controller runs the real A5→A2→translate sequence itself, never accepting an externally-computed
   plan) is now this document's working design, closing the *publication* bypass completely. The
   remaining fork: **(iii-a)** accept this G0 round's scope as covering exactly SS157's six named
   deliverables, leaving the decision-ledger `a1-claim` provenance gap explicitly disclosed and OPEN
   (§6), or **(iii-b)** expand this round's scope to also bring `core.decision_ledger`'s claim-commit
   path under controller-exclusive write access, closing the compositional chain completely at the cost
   of a substantially larger architectural commitment. **This document recommends (iii-a)** (§4.4) but
   requires an explicit ruling, not an inferred one — this is now the single most consequential open
   item, replacing the original framing entirely rather than sitting alongside it.
   **RESOLVED (Council ruling SS165): (iii-a) selected.** This round's scope does not expand into
   controller-owned `core.decision_ledger` write access; the `a1-claim` provenance gap remains explicitly
   OPEN, carried forward as a separately-scoped future item, not silently accepted (§6's corrected row).
2. **Polkit interactive-prompt agent/session routing (new, Independent Review round 1, finding 9)** —
   a service-account Subject does not automatically reach any particular human operator's session; which
   session/agent actually receives the interactive prompt for `org.jarvis.controller.autonomy.raise` is
   real, unresolved, likely deployment-specific design this document does not — and may not be able to
   — fully specify in the abstract. Needs either a Council-level policy decision or an acknowledgment
   that this is inherently an implementation-stage/deployment concern, not a G0-resolvable one.
   **PARTIALLY RESOLVED (Council ruling SS165, item 5)**: §2.4 now specifies a concrete routing mechanism
   (a dedicated `jarvis-controller-auth-agent.service` the controller's own unit depends on via
   `Requires=`/`After=`, re-verified at startup) rather than leaving this as pure deployment discretion.
   Full agent-*integrity* (item 9, below) remains open.
3. **Rate limiting and pending-request revocation for raises (new, Independent Review round 1, finding
   11)** — referenced (`rate_limited` as a denial reason) but never specified in the original draft.
   Needs either a concrete policy proposal at implementation time or an explicit decision that neither
   is required for the initial implementation scope.
   **PARTIALLY RESOLVED (Council ruling SS165, item 5)**: §2.5 now specifies `RequestAutonomyRaiseCancel`
   (real polkit `CheckAuthorization`/`CancelCheckAuthorization` D-Bus methods), one-pending-request-per-peer
   bounding, and late-response handling for both cancellation and timeout. General sequential rate-limiting
   remains unspecified and open.
4. **§3.5** — does the legacy `autonomy_state` table in `jarvis_safety.db` get dropped at migration
   time, or retained inert? Confirmed still low-stakes after the finding-4 correction (the *value* is
   never trusted either way now) — a real but no-longer-security-relevant choice.
5. **§6, `jarvis`-UID-not-per-process gap** — should a future design narrow the trust boundary below
   "the `jarvis` UID" (e.g. re-executing subprocess dispatches, like
   `core/codex_cli_dispatcher.py:234`'s calls, under a distinct, even-less-privileged account)? Named as
   a real, Independent-Review-confirmed-accurate gap (Pr2 in §7), not proposed as solved — and the
   reviewer's own observation that this would not repair a fully compromised *parent* process is worth
   weighing before authorizing that work.
6. **§6, "compromised external dependencies"** — should the controller service be held to the same
   stdlib-only constraint `core/` already observes? This document recommends yes but has not received
   a ruling.
7. **Live-host verification of the corrected read-only-during-crash behavior (new, Independent Review
   round 1, finding 12)** — §3.4's `PRAGMA journal_mode=DELETE` correction resolves the clean-shutdown
   case; the exact behavior of a read-only client opening `jarvis_controller_state.db` after the
   controller crashed mid-write (test S4b, §7) has not been verified against a real host. Requires
   either implementation-stage verification or an accepted, disclosed gap pending it.
8. **Naming/account details** — `jarvis-controller` as the service account name, `jarvis-controller-
   clients`/`jarvis-controller-readers` as group names, `/run/jarvis-controller/ctl.sock` as the socket
   path, `org.jarvis.controller.autonomy.raise` as the polkit action id, `/var/lib/jarvis-controller/`
   as the protected directory, and the 30-second/120-second/5-second timing constants in §2.2/§2.5/§2.7
   are all proposals, not fixed — Council or a later implementation-scope ruling may adjust any of them
   without requiring a new G0 round, provided the *mechanisms* they name are unchanged.
9. **Polkit authentication-agent integrity (new, Independent Review round 2, finding 3)** — broadens
   item 2 above: not just which session/agent receives the interactive prompt, but whether a compromised
   `jarvis` could attempt to register a competing or spoofing agent under threat model (b). This
   document discloses the dependency (§2.4) rather than resolving it — real infrastructure-level work,
   likely outside what any G0 design document could settle in the abstract.
   **NARROWED (Council ruling SS165, item 5)**: the same `jarvis-controller-auth-agent.service` dependency
   ordering (item 2, above) guarantees the legitimate agent is registered *before* the controller can
   accept any raise attempt, which is the concrete, checkable half of this item. Whether polkit's own
   internal registration-priority rules would correctly resolve a *later* competing registration attempt
   remains explicitly, structurally OPEN — not something a G0 document can close without inventing new
   polkit-internal verification machinery, per Council's own framing.
10. **`observed_state`'s confused-deputy exposure (new, Independent Review round 2, finding 4)** —
    accepted as an explicitly out-of-scope, disclosed residual (§4.5, §6), matching this repo's existing
    precedent for the general confused-deputy problem. Council may still want to affirmatively rule this
    acceptable rather than leave it merely disclosed.
11. **Eligibility-streak double-increment on lost-response retry (new, Independent Review round 2,
    finding 9)** — requires a change to `core.a5_gate` itself, outside this document's authorized scope.
    Needs either a separate, future A0-A5-governed design or an explicit Council acceptance of the gap
    as-is.
12. **DELETE-mode reader-lock contention blocking a legitimate lower (new, Independent Review round 2,
    finding 11)** — a genuine new availability gap this document's own round-1 correction introduced.
    Two named directions, neither designed here: a bounded `busy_timeout`+retry on the controller's write
    side, or reverting to WAL mode and solving §3.4's original crash-read concern some other way. Needs a
    decision on which direction to pursue at implementation time, or explicit acceptance of the gap.
13. **Authenticated audit attribution (new, Independent Review round 3, finding 7)** — `audit_attempt_id`
    proves correlation uniqueness, not authenticated operator identity; closing the gap fully needs
    deployment-specific polkit/PAM configuration this document cannot design in the abstract. Council may
    want to explicitly accept this as a narrower audit guarantee than SS157's language might otherwise
    suggest, rather than leave it implicit.
14. **Whether a fourth Independent Review round is warranted, or whether this document (three rounds, 35
    total findings, all corrected in place or explicitly disclosed as open) is ready for Council's own
    disposition now** — round 3's findings were markedly fewer and less severe than rounds 1-2 (0 Critical
    vs. 1 in each prior round; 2 High vs. 6-7; 6 Medium), a genuine diminishing trend, but not yet a clean
    `PASS`. Per the operator's own instruction this session ("ask council if you have doubts"), this
    document does not decide this question for itself — it is put to Council directly alongside this
    submission, rather than the Director unilaterally either stopping the review loop or continuing it
    into a fourth round.
    **RULED (Council ruling SS165): NOT READY, a fourth Independent Review round is required**, focused
    specifically on the six corrections just applied (items 1-6 of that ruling, threaded through §§1-4
    above) and their interactions across the complete design — not a repeat of rounds 1-3's own,
    already-settled findings.

---

## 9. What This Document Does Not Do (order §14, restated as a checklist)

No prototype controller code, no production classes, no new service files, no polkit rules, no
database migrations, no deployment files, no service units, no IPC implementation, no integration
callers. Every schema above is a protocol description (order-permitted), not executable code. Every
open question in §8 is named, not answered by assumption. This document does not select between §4.4's
(iii-a)/(iii-b) fork — consistent with this repository's established discipline
(`G0-design-F020-F049.md`'s own explicit refusal to select an architecture for Council), the Director
defers that choice, having laid out both options' real costs precisely enough for Council to choose
between them. It selected Option (iii) over the original (i)/(ii) framing **not** as an architectural
preference of its own, but because Independent Review round 1 demonstrated the original (ii) was a
genuine violation of SS157, not a valid alternative to weigh — that correction is disclosed throughout
§4.4, not silently applied.

---

## 10. Disposition

**Independent Review round 1 complete: verdict `NEEDS-CORRECTION` (13 findings — 1 Critical, 7 High, 5
Medium).** Full review preserved in `HANDOVER.md` (this session's SS-numbered entry) rather than
restated here. **All 13 findings have been corrected in place in this document**, each marked with an
explicit "Correction (Independent Review round 1, finding N)" annotation at its location, per this
repository's "preserve, don't erase" convention — nothing was silently rewritten. The most severe
correction (finding 1, Critical) replaced §4.4's entire working design (Option (ii) → Option (iii)) and
cascaded into §4.2, §4.5, §5, §6, §7, and §8. Several corrections revealed genuinely new open questions
(polkit agent routing, rate limiting/revocation, live-host WAL-crash verification, the decision-ledger
provenance fork) that did not exist in the pre-review document — these are now in §8, not hidden.

**Independent Review round 2 complete: verdict `NEEDS-CORRECTION` (14 findings — 1 Critical, 6 High, 7
Medium).** As expected for a second real pass on a document this consequential, round 2 did not re-find
round 1's issues — it verified round 1's corrections were sound in concept but found real gaps in their
*execution*: the directory-level fix (round 1, finding 3) did not protect the parent path (Critical); the
Option (iii) redesign (round 1, finding 1) left `objectives_path` caller-selectable, reopening a fresh
authority-substitution route; `run_planning_cycle()`'s actual required inputs (`AuthorityEnvelope`,
`observed_state`) were never sourced; several polkit mechanics were still factually wrong even after
round 1's terminology correction (subject construction, interpolation syntax, action-file type, result
semantics, an owner annotation, an agent-integrity assumption); and the round-1 WAL→DELETE journal-mode
fix (for finding 12) introduced a new, previously-nonexistent reader-lock contention DoS (finding 11) —
a good illustration of why this repository requires review rounds to specifically re-attack what a prior
round's own corrections introduced, not just the original target. **All 14 findings have been corrected
in place**, each marked "Correction (Independent Review round 2, finding N)." Two findings (9 and 11)
could not be fully closed within this document's own scope — both are honestly disclosed as genuinely
open in §6/§8 rather than papered over with an invented fix.

**Independent Review round 3 complete: verdict `NEEDS-CORRECTION` (8 findings — 2 High, 6 Medium).** A
genuine diminishing trend against rounds 1-2 (13 and 14 findings, each including a Critical) — no
Critical this round, roughly a third as many High findings, and one finding (2) that is structurally
important (the controller's own executable code was never protected from `jarvis` tampering, a full
trust-boundary bypass by a different route than anything checked before) but not itself evidence of a
still-unstable design, since it is a single, cleanly-fixable omission rather than a symptom of a deeper
architectural problem. **All 8 findings corrected in place**, each marked "Correction (Independent Review
round 3, finding N)." One new item (finding 7 — audit attribution is correlation-unique but not
authenticated-identity-verified) could not be closed within this document's scope; disclosed in §6/§8
rather than papered over, matching the same discipline applied to rounds 1-2's unclosed items.

**Per the operator's own instruction this session — "ask council if you have doubts, don't stop" — this
is exactly a genuine doubt, not a routine continuation.** Round 3's diminishing-but-nonzero result sits
between "obviously needs another round" and "obviously ready" — this document does not decide that
question for itself. **«G0 DESIGN INCOMPLETE — WAITING FOR COUNCIL (with an explicit question, §8 item
14, on whether a fourth Independent Review round is required, or whether the document as corrected across
three rounds — 35 total findings, all corrected in place or explicitly disclosed as open — is ready for
Council's own disposition now)»**. This document is submitted to Council with that question attached
rather than the Director unilaterally choosing to stop the review loop or spin up a fourth round —
mirroring this repository's own established precedent that Council, not the Director, may accept a
corrected document without requiring a further Independent Reviewer `PASS` (the predecessor
`G0-design-F020-F049.md` was accepted by Council after two correction rounds without a third review
round, on Council's own judgment that the correction was sufficient — the same kind of judgment call this
submission now asks Council to make here, explicitly, rather than assuming it).


**Council ruling (SS165): `NOT READY`.** The declining finding count across three rounds was
acknowledged as encouraging but not itself sufficient — six concrete corrections were required before a
fourth Independent Review: (1) the round-3 `pidfd_open(peer_pid)` peer-identity fix still had a race
before the call itself; (2) the round-3 grant-expiry re-check did not actually bind the durable *commit*,
only a preceding statement; (3) the objectives-file protection (§4.5) broke `jarvis`'s own pre-existing,
Council-ratified dispatch-time eligibility rechecks without saying so; (4) the migration quiescence
criterion (§3.5) proved row-absence, not process-termination; (5) the authorization lifecycle
(agent-trust routing, pending-request cancellation, late-response handling) was left as an assumption
rather than a specified mechanism; (6) stray inconsistent normative text (a reintroduced
`NOT_AUTHORIZED`, an overclaimed "no unresolved gap" for the controller's own best-effort halt check)
needed reconciling. Council also settled the standing (iii-a)/(iii-b) scope fork — **(iii-a) selected** —
and gave an explicit residual-risk accept/reject list (full text: `HANDOVER.md` SS165).

**All six corrections have been applied in place in this document**, each marked "Correction (Council
ruling SS165, item N)" at its location, per this document's own established "preserve, don't erase"
convention. This includes: §2.4's peer-identity fix (`SO_PEERPIDFD` in place of `pidfd_open(peer_pid)`)
and its agent-trust-path addition (`jarvis-controller-auth-agent.service` dependency ordering); §2.5's
grant-expiry fix (`busy_timeout`-bound commit, not a point-in-time check) and its new cancellation RPC
(`RequestAutonomyRaiseCancel`, using the real `CheckAuthorization`/`CancelCheckAuthorization` D-Bus
methods); §4.5/§4.7's objectives-file read-only grant for `jarvis` plus the two-handle consumer-wiring
correction; §3.5's process-verification migration barrier; and the two normative-text reconciliations in
§2.4 and §5. §1.4's IPC surface is updated to seven RPCs (adding `RequestAutonomyRaiseCancel`). §8's items
1-3, 9, and 14 are annotated with their resolutions/rulings; §6's corresponding residual-risk rows are
updated to match.

**Disposition: `«G0 DESIGN CORRECTED PER SS165 — A FOURTH INDEPENDENT REVIEW IS NOW REQUIRED, FOCUSED ON
THESE SIX CORRECTIONS AND THEIR INTERACTIONS»`.** Per Council's explicit instruction, this round of review
should not re-litigate rounds 1-3's own already-settled findings, but should specifically attack: whether
`SO_PEERPIDFD` is correctly and completely specified; whether the `busy_timeout`-bound commit actually
closes the expiry gap or merely relocates it again; whether the objectives-file read-only grant reopens
any authority-substitution route; whether the process-verification migration barrier is actually
sufficient and correctly sequenced; and whether the cancellation/agent-trust design has its own new gaps,
per this repository's own established discipline that a correction round's fixes need their own
adversarial attack, not just confirmation the original defect is gone. This document has not been
implemented, and no implementation, policy installation, privilege grant, migration execution, or
deployment is authorized pending that review and a further Council ruling.


**Consolidated correction package applied (per Council ruling SS168, authorizing exactly one more bounded
cycle): all seven SS167 findings corrected in place**, each marked "Correction (Independent Review round 4
/ `HANDOVER.md` SS167, finding N)" per this document's established convention:

1. **Peer-identity conversion race (§2.4)** — the `SO_PEERPIDFD`-obtained pidfd's stability does not
   protect the subsequent, separate `/proc/N/stat` lookup performed against the numeric PID extracted from
   it. Corrected (at the time): the controller verifies that lookup described the same process the held
   pidfd refers to via `kcmp(2)`/`KCMP_FILE`, aborting with `DENIED: subject_unresolvable` on any mismatch
   or failure. **Superseded (Independent Review round 5 / `HANDOVER.md` SS170, then Council ruling SS171):
   this `kcmp`/`KCMP_FILE` mechanism was found technically incorrect** — it compares open file
   descriptions, not process identity, and would have rejected legitimate connections. See §2.4's round-5
   correction (below this list, in the document body) for the actual current mechanism (polkit's native
   `pidfd` Subject support).
2. **Grant-expiry enforcement (§2.5)** — a `busy_timeout` set once before `BEGIN IMMEDIATE` does not bound
   the whole transaction, and a busy `COMMIT` was not specified to clean up after itself. Corrected: the
   remaining budget is recomputed and re-applied as `busy_timeout` fresh immediately before `COMMIT` (not
   only before `BEGIN IMMEDIATE`), the guarantee's actual scope is honestly restated as bounding
   lock-*acquisition* wait time rather than a hard real-time durable-completion deadline, and an explicit
   `ROLLBACK` (or connection discard) follows any busy `COMMIT` before returning `DENIED: grant_expired`.
3. **Authorization trusted-confirmation path (§2.4)** — a systemd `Requires=`/`After=` dependency proves
   the agent process *started*, not that it *registered with polkit*, and binding it to an operator
   session doesn't bind `jarvis`'s own process Subject specifically. Corrected: the agent unit uses
   `Type=notify` with readiness signaled only after confirmed polkit registration, and the agent registers
   as a **process-specific** agent scoped to `jarvis`'s own exact, stable `(pid, start-time)` Subject —
   polkit's own duplicate-registration rejection then structurally blocks a later, competing
   same-Subject registration attempt by a compromised `jarvis`. A disclosed residual (a restart-coordination
   timing window) is named, not solved, in §6/§8.
4. **Cancellation local-state contract (§2.5)** — polkit's own `CancelCheckAuthorization` cannot retroactively
   un-grant an already-completed check, and no serialization was specified against a concurrent commit.
   Corrected: an explicit per-attempt state machine (`PENDING`/`GRANTED`/`DENIED`/`TIMEOUT`/`CANCELLED`),
   keyed by the internal `audit_attempt_id` (not the reusable caller-supplied `request_id`), transitioned by
   compare-and-set from `PENDING` only — the local CAS, not the D-Bus call's own success, is now explicitly
   the load-bearing guarantee.
5. **Migration process verification (§3.5)** — verifying the named parent consumer process is gone doesn't
   catch dispatched child processes (`codex exec`, `systemctl` invocations) that survive reparenting.
   Corrected: the consumer runs inside a dedicated cgroup, and cutover verifies that cgroup's own process
   membership is empty — a property reparenting cannot evade, unlike a named-process check.
6. **Normative-text reconciliation** — fixed three surviving contradictions: a stale claim that the
   authority write and audit OUTCOME row commit in the same transaction (§2.5, contradicted by §2.10's own
   already-correct sequencing); an overstated "halt always wins" test-matrix claim (S1, §7) not accounting
   for `KillSwitch.trip()`'s own disclosed best-effort persistence; and an unqualified "sole caller of
   `evaluate_cycle()`" claim (§4.4) that §4.5/§4.7's own correction already contradicts by design — now
   explicitly qualified as sole *producer-side* caller.
7. **Test-matrix mechanism coverage** — extended A7 to check the actual polkit Subject constructed (not
   just pidfd acquisition), A8 to require real cross-process lock contention (not only a simulated lock)
   and assert post-denial cleanup, added Happy2 as a live-host counterpart to Happy1's stub-based test, and
   added L5 for the Subject-exact-registration-mismatch case L4 didn't cover.

**No production code, tests, policy files, or database files were touched** — this remains design-only.

**Disposition: `«G0 DESIGN CORRECTED PER SS167 — READY FOR THE BOUNDED FIFTH INDEPENDENT REVIEW (CLOSURE
CHECK) COUNCIL AUTHORIZED IN SS168»`.** Per Council's SS168 ruling, the next Independent Review must use
exactly the scope instruction Council itself specified (quoted verbatim in SS168), report each of the
seven findings as CLOSED/PARTIALLY CLOSED/OPEN with evidence, preserve SS167's correction-3 PASS without
re-reviewing it, and return its result to Council directly — no further round may be self-commissioned
regardless of that review's verdict, per Council's explicit cap on this document's review loop.


**Round-5 correction package applied per Council ruling SS171 ("targeted design and evidence preparation,
then direct Council disposition"), with an evidence-backed replacement for finding 1 specifically (per
Council's own rejection of the round-4 `kcmp` mechanism) plus design-only corrections for findings 2-5 and
7, each marked "Correction (Independent Review round 5 / `HANDOVER.md` SS170, finding N)":**

1. **Finding 1, replaced entirely (§2.4).** The `/proc`+`kcmp` resolution chain is abandoned. The
   controller now passes the `SO_PEERPIDFD`-obtained pidfd directly to polkit via `PolkitUnixProcess`'s
   native `pidfd` property (real, source-checked API: polkit ≥124, per `polkit-org/polkit`'s own `NEWS.md`,
   fetched directly for this correction) — checking `pidfd-is-safe` and failing closed if it is not `TRUE`,
   never falling back to the PID+start-time-only path polkit's own documentation calls "now known broken."
   A full claim-to-evidence record (required property / exact mechanism / primary source / version
   dependency / assumptions / failure behavior / affected interactions / test oracle / evidence status) is
   included inline, per Council ruling SS171's own required discipline. The `SO_PEERPIDFD`
   "atomic with `accept()`" mischaracterization Council also flagged is corrected: the guarantee is
   structural on the kernel's side (peer identity captured at `connect()` time into `sk_peer_pid`), not a
   timing property of when the controller happens to call `getsockopt()`.
2. **Finding 2, extended (§2.5).** Two remaining gaps closed: the expiry deadline now uses
   `CLOCK_MONOTONIC` (via `time.monotonic()`), not wall-clock time, immune to NTP/manual clock adjustment;
   and the transaction mode changes from `BEGIN IMMEDIATE` to `BEGIN EXCLUSIVE`, which (source-checked
   against SQLite's own `lang_transaction.html`) acquires the actual exclusion-establishing lock immediately
   in this design's rollback-journal (DELETE) mode, giving one real lock-acquisition point to bound and
   re-check the deadline against immediately afterward, before `UPDATE` — rather than the prior two-phase
   RESERVED-then-upgrade-at-`COMMIT` sequence Council found insufficiently specified.
3. **Finding 3, scope fork presented to Council (§2.4).** The Subject-exact registration fix (SS169)
   protects only the one long-lived daemon Subject, leaving other `jarvis`-UID-admitted processes (per the
   pre-existing, accepted Pr2 boundary) able to attempt a raise without colliding with that registration.
   Per Council ruling SS171's own instruction ("any proposal to narrow admission requires explicit Council
   decision"), this document presents (not selects) **Option A**: narrow admission for
   `RequestAutonomyRaise` specifically to the exact registered daemon Subject (reusing the same
   `pidfd`/`pidfd-is-safe` mechanism from finding 1), leaving every other RPC's broader, already-accepted
   per-UID admission unchanged; or **Option B**: accept the gap as a disclosed residual. The Director
   recommends Option A but does not select it unilaterally.
4. **Finding 4, extended (§2.5).** `RequestAutonomyRaiseCancel`'s wire schema drops `request_id` entirely
   (no field to disambiguate, since at most one attempt can ever be pending per peer) rather than trying to
   make the reusable ID unambiguous after the fact. The state machine is reorganized into two tiers —
   authorization-phase states (what polkit said) versus Phase 2's own final-outcome computation — resolving
   the conflict Council identified between a terminal `GRANTED` state and Phase 2's own later denial paths.
5. **Finding 5, extended (§3.5).** The cgroup-based fix (SS169) covers process-tree descendants but not
   `systemctl`-dispatched jobs, which execute as manager-owned work outside any client's cgroup entirely.
   Corrected: cutover additionally requires `ListJobs()` (systemd Manager D-Bus interface, source-checked)
   to report zero jobs targeting any recovery-relevant unit, using the documented `JobNew`/`JobRemoved`
   signal pattern to wait for any that are found to reach a terminal state.
7. **Finding 7, test-matrix rows corrected to match**: A7 rewritten for the polkit-native mechanism with a
   properly-admitted attacker precondition; A8 extended for `BEGIN EXCLUSIVE`/monotonic-clock coverage;
   L1/L1b now actually exercise both CAS orderings (a discrepancy in the prior claim that they already did
   is corrected); L5 given an explicit required safe outcome; L6 added for the Option A admission-narrowing
   test (contingent on Council's selection); Mig2b added to actually test the stopped-parent-with-
   surviving-worker case a prior correction claimed, but had not actually delivered; Mig3 added for the
   `ListJobs`-based manager-owned-job coverage. §7's intro is corrected to constrain what "design-faithful
   stub" may mean for tests of this document's own lifecycle/state-machine logic specifically, per Council's
   instruction that a substitute reproducing the disputed assumption is not evidence of correctness.
   **Finding 6 required no further work** — Council already rated it CLOSED in SS170.

**Evidence status, per Council ruling SS171's required vocabulary** (**corrected, Council ruling SS173 —
finding 6 of its evidence-discipline assessment: this paragraph previously called the `CLOCK_MONOTONIC`
substitution "source-checked," contradicting §2.5's own claim-to-evidence record, which correctly labels
it "proposed"; reconciled here to match §2.5's more precise characterization**): the finding-1 replacement's
*existence claim* (polkit's `pidfd`/`pidfd-is-safe` properties, the version dependency) and the `BEGIN
EXCLUSIVE` locking claim are **source-checked** (primary documentation and source fetched and quoted
directly for this correction, not recalled) — but finding 1's *construction and transport mechanism* was
found defective by Council (SS173) even after that source-checking, underscoring that "source-checked"
means the cited facts are real, not that the resulting design is correct. The `ListJobs`/`JobRemoved`
mechanism is **source-checked** as existing, but Council also found its *completion claim* (job removal
implies the underlying operation finished) overstated relative to systemd's own documented caveat. The
`CLOCK_MONOTONIC` substitution and findings 3 and 4's corrections are **proposed** (internally consistent
designs, not independently verified against a real deployment or, in finding 4's case, not verified
against polkit's real client API behavior — see SS173). None of the above is **experimentally observed**
or **independently closed**.

**No production code, tests, policy files, or database files were touched** — design-only throughout.

**Disposition: `«G0 DESIGN REVISED PER SS171 — EVIDENCE-BACKED FINDING-1 PROPOSAL PLUS DESIGN-ONLY
CORRECTIONS FOR FINDINGS 2-5/7 COMPLETE, SUBMITTED TO COUNCIL FOR DISPOSITION»`.** Per Council ruling
SS171's own terms, this package is returned directly to Council — it does not itself authorize a sixth
Independent Review, implementation, or any live-host action. Council decides next whether to authorize
integration and a precisely bounded sixth review, request further changes (particularly ruling on the
finding-3 Option A/B fork), change scope, or continue the hold.


**Round-6 correction package applied per Council ruling SS173, which independently verified the polkit
pidfd claim against real polkit 124 C source (not just documentation) and found the specific construction
sequence broken, plus real gaps in findings 2/4/5 and internal-consistency defects in the document itself.**
All corrections below were made only after fetching and reading the exact primary sources Council itself
cited (`polkitunixprocess.c`, `polkitauthority.c`, `polkitsubject.c` from the real `polkit-org/polkit` tag
`124`; systemd's own D-Bus interface documentation), not from recollection.

1. **Finding 1, construction and transport repaired.** `polkit_unix_process_new_for_owner()` followed by
   the `pidfd` property setter is replaced with **`polkit_unix_process_new_pidfd(pidfd, uid, gids)`** — a
   real, dedicated constructor (source-checked) whose own `constructed()` logic sets `pidfd_is_safe = TRUE`
   specifically because a pidfd supplied at construction time is documented, in the library's own source
   comment, as trusted ("we didn't open it ourselves... got it from D-Bus"); the property setter used in
   the prior draft explicitly does *not* set that flag and would have left every request fail-closed.
   Separately, `polkit_authority_check_authorization()`'s convenience API was found (source-checked) to use
   plain `g_dbus_proxy_call()` with no attached `GUnixFDList` — meaning a pidfd cannot be meaningfully
   transported through it at all. Corrected: the controller builds the `CheckAuthorization` D-Bus call
   itself using lower-level `GDBusConnection` primitives that support an attached FD list, extending (not
   contradicting) this document's pre-existing decision to call `CheckAuthorization`/`CancelCheckAuthorization`
   directly rather than through `pkcheck`. This also resolves a related, previously-unnoticed defect: the
   convenience API's `cancellation_id` is library-generated, never caller-suppliable — irrelevant once the
   controller builds the call itself and supplies its own `audit_attempt_id` directly.
2. **Finding 2, test assertion corrected.** A8's requirement that a wall-clock jump *alone* forces
   `grant_expired` was itself wrong under a `CLOCK_MONOTONIC`-based design — corrected to require the grant
   proceed normally in that specific case, with expiry triggered only by genuine elapsed monotonic time or
   real lock contention.
3. **Finding 3, Option A completed per Council's selection.** Council selected Option A (narrow raise
   admission to the exact registered daemon Subject) and required the comparison/registration-validity
   protocol be completed, not merely asserted. Added: how the controller independently resolves the
   expected daemon Subject (via `jarvis.service`'s `MainPID`, not agent coordination); per-request (not
   merely startup-time) verification of the trusted-agent unit's `ActiveState`; explicit refusal
   (`DENIED: trusted_path_unavailable`) whenever either check fails; and restart-handling for both
   `jarvis.service` and `polkitd` itself.
4. **Finding 4, non-reusable attempt targeting restored.** Dropping `request_id` entirely (the prior
   correction) permitted a delayed cancel to target the wrong, newer attempt occupying "the pending slot."
   Corrected: `RequestAutonomyRaise` now returns an immediate, synchronous acknowledgment carrying the
   controller-generated `audit_attempt_id` (sent before the interactive polkit wait; the terminal outcome
   follows later on the same connection), and `RequestAutonomyRaiseCancel` targets that exact,
   never-reused id — closing the cross-attempt-cancellation gap Council named, rather than merely
   asserting it away.
5. **Finding 5, real quiescence verification added.** `ListJobs`/`JobRemoved` proves the manager's job
   *queue entry* is gone, not that the unit's actual operation finished — systemd's own documentation
   states a `"canceled"` result does not guarantee the underlying operation was cancelled. Corrected:
   cutover additionally queries each recovery-relevant unit's own `ActiveState` via `GetUnit()` and
   requires a stable, non-transitional value, in addition to the job-queue check.
6. **Internal-consistency defects fixed**: the stale `kcmp`-as-dependency row in §6 and the still-`/proc`-
   based registration-resolution sentence in §2.4 are corrected to reference the actual current mechanism;
   the `CLOCK_MONOTONIC` evidence-status labeling inconsistency (called both "proposed" and "source-checked"
   in different places) is reconciled to "proposed" throughout, matching §2.5's own, more precise record.
7. **Test-matrix rows added/corrected to match**: L1 (now targets `audit_attempt_id`), L1c (new — the exact
   stale-id-cannot-affect-a-different-attempt case Council named), A8 (wall-clock-jump-alone case
   corrected), Mig3b (new — job-removal-without-operation-completion case).

**Evidence status, honestly restated**: the *existence* of polkit's native pidfd API, its version
dependency, and the SQLite/systemd mechanisms cited are **source-checked** against real, fetched primary
sources (including actual C source code for the polkit claims this time, per Council's own citation
pattern, not just reference documentation). The overall *end-to-end sequences* built from these verified
facts remain **proposed** — internally consistent given what has been verified, but not **experimentally
observed** against a real, deployed installation, nor **independently closed** by any review.

**No production code, tests, policy files, or database files were touched** — design-only throughout.

**Disposition: `«G0 DESIGN REVISED PER SS173 — CONSTRUCTION/TRANSPORT REPAIRED FOR FINDING 1, OPTION A
COMPLETED FOR FINDING 3, REMAINING GAPS CLOSED FOR FINDINGS 2/4/5, INTERNAL CONSISTENCY RECONCILED,
RESUBMITTED TO COUNCIL»`.** Per Council ruling SS173's own terms, this does not itself authorize a sixth
Independent Review, implementation, or any live-host action — Council decides next.

---

## Part 4: Package resolution report — `SS177-package-resolution-report.md`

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
---

## Part 5: Compressed governance history and the exact unresolved items as of this brief

This section exists so you do not have to reconstruct the full ~14,600-line
`HANDOVER.md` history yourself. It is a summary, not a substitute for the actual
documents above — please verify anything load-bearing to your own findings against
Parts 3–4 directly.

### 5.1 Compressed history

- **SS157**: Council selected the overall architecture — an isolated trusted
  controller service (a separate OS process/account, not a library), specifically to
  hold the property that a fully compromised ordinary JARVIS process cannot forge its
  own authority. This is the governing threat model your review should also apply.
- **SS158–SS162** (three rounds): a fresh, independently-commissioned adversarial
  reviewer found 13, then 14, then 8 defects across three rounds against the main
  design document, each corrected in place.
- **SS165–SS170** (two more rounds): Council itself, reading the document directly,
  required six further corrections, then a fourth independent review found the
  Director's own fix for one of those six (a peer-identity mechanism using `kcmp(2)`)
  was itself technically wrong — it would have rejected legitimate connections, not
  just attacks.
- **SS171–SS176**: Council rejected the broken mechanism, required primary-source
  verification (not recollection) for all technical claims going forward, and over
  three more rounds of direct Council review found further real gaps — including,
  notably, a case where Council checked the *actual polkit C source code* (not just
  documentation) and found the Director's replacement construction sequence would
  itself have silently failed in practice.
- **SS177**: Council concluded the *document-wide correction cycle itself* had
  reached a structural limit — not because the findings weren't real, but because the
  unit of work (one large document, repeatedly resubmitted) was the wrong shape for
  resolving low-level mechanism disputes. It split the remaining open items into four
  bounded packages and — for the first time in this campaign — authorized real,
  disposable, isolated-environment experimental code to settle disputed mechanisms.
- **SS178–SS179**: four experiments were run (a real polkitd instance, real SQLite,
  real cgroup v2, real D-Bus file-descriptor transport). Council's own checkpoint
  review, by reading the actual experiment scripts (not the summary), found real,
  specific overclaims in the results — most seriously, one experiment's own observer
  process was itself resident inside the exact cgroup subtree it was trying to
  measure, invalidating its central claim.
- **SS180–SS183**: two more rounds of correction, each producing genuine, narrow,
  verified progress (see 5.2) but each also surfacing further real defects on
  Council's direct inspection — including, in the final round, a factually incorrect
  claim about a GLib API's descriptor-ownership timing, an omitted security check
  (a generation/CAS validation) that had been silently dropped from a "consolidated"
  algorithm, and a cgroup-quiescence experiment design that would have torn down its
  own measurement target due to a `systemd` `ExitType=main` default. **This last
  round is what led Council to conclude the correction-and-recheck method itself
  needed to change — the ruling this brief exists to act on.**

### 5.2 What has survived independent/Council scrutiny as narrowly correct

(Stated here so you can allocate scrutiny efficiently — please still re-verify
anything you find load-bearing, per the instructions in Part 1.)

- The overall architectural choice (a separate controller process/account) as a
  response to the stated threat model.
- `SO_PEERPIDFD` (Linux 6.5+) as a race-free mechanism for a Unix-domain-socket
  server to obtain a stable, kernel-verified handle to its peer's process, immune to
  PID-reuse between `accept()` and later use.
- Polkit (≥124) supports a native `pidfd` property on `PolkitUnixProcess` Subjects,
  and its own documentation states the plain PID+start-time fallback is "now known
  broken." `polkit_unix_process_new_pidfd(pidfd, uid, gids)` is the real constructor
  that correctly marks a Subject's `pidfd-is-safe` flag.
- A `GUnixFDList`-attached, hand-built `GDBusConnection` call (not the plain
  `polkit_authority_check_authorization()` convenience wrapper, which was confirmed
  by direct source inspection *not* to attach a file-descriptor list at all) is a
  real, necessary transport mechanism — confirmed via a real, executable, real
  descriptor-transport test.
- Polkit genuinely rejects a second `RegisterAuthenticationAgent` call for an
  identical Subject while a registration is outstanding — confirmed against a real,
  running polkitd instance, exact error text: *"An authentication agent already
  exists for the given subject."*
- `BEGIN EXCLUSIVE` (vs. `BEGIN IMMEDIATE`) genuinely blocks a concurrent reader
  immediately in SQLite's rollback-journal (DELETE) mode — confirmed via a real
  cross-process contention test.
- A `COMMIT` that returns `SQLITE_BUSY` genuinely leaves the transaction open,
  requiring an explicit `ROLLBACK` — confirmed by *forcing* this condition in a real
  interleaving, not merely reading documentation.

### 5.3 The exact unresolved items, per package, as of Council ruling SS183

**Package 1 — peer-to-polkit transport.** Real Subject construction (using the
constructor above) tied to a real `CheckAuthorization` call has never actually been
exercised end-to-end against a real polkitd. Trusted UID input, descriptor
ownership/cleanup across all failure paths, actual polkit-side liveness/refusal
behavior for a dead-process pidfd, and cancellation-transport correctness are all
still open.

**Package 2 — daemon identity and trusted registration.** No working
process-identity-comparison mechanism exists (the first attempt, `kcmp(2)`, was
proven wrong; a second candidate using `pidfd_send_signal()` liveness checks has not
been verified as actually closing the race it claims to close, and conflates
distinct kernel error codes in ways Council flagged as unproven). The
registration-validity protocol still treats an unchanged `systemd` `ActiveState` as
sufficient evidence of re-registration against a *newly restarted* polkit instance,
which Council explicitly said it does not prove. Trust-generation/invalidation for
grants outstanding across a trust-boundary change, runtime credentials for the
trusted agent, and protected-presentation (the actual interactive-prompt mechanism)
remain undecided design inputs, not resolved ones.

**Package 3 — transaction and attempt-lifecycle.** The most recent "consolidated"
transaction algorithm was found, on Council's direct inspection, to have a real
schema/column mismatch and an incompletely-implemented error-cleanup branch (one
failure path still doesn't discard a connection left in an uncertain state after a
failed rollback). The generation-CAS mechanism itself is sound as far as it goes, but
does not by itself bound how many overlapping in-flight authorization attempts are
possible. The full attempt lifecycle (explicit cancellation, acknowledgment failure,
late-callback handling, terminal-state delivery/retention, resource cleanup) remains
incompletely specified.

**Package 4 — migration quiescence.** The core claim this package needed to
establish — that cgroup v2's `cgroup.events` `populated` field correctly, recursively
detects occupancy across an entire subtree, where a single-file `cgroup.procs` read
does not — has real, independent, well-founded reasoning behind it, but **the
specific experiment designed to demonstrate it empirically has twice been shown, on
Council's own inspection, to be flawed**: first because the observing process
contaminated its own measurement by being resident in the measured cgroup, and
second because the corrected design's use of `systemd-run`'s main process as the
migrated worker means killing that worker tears down the whole service (and its
cgroup) via `systemd`'s `ExitType=main` default, destroying the measurement target
before the decisive observation. The broader operational protocol (discovery of
pre-existing/legacy consumer instances not matching any expected naming pattern; the
actual boundary of the no-subgroup-escape invariant, which depends on real
common-ancestor write-permission structure, not merely "non-root"; the true
recovery-relevant unit set, which — per direct source inspection of
`core/recovery_authorization.py` — includes a `REQUIRES_APPROVAL` disposition beyond
simple allow/forbid that `JARVIS_AUTORECOVER_SERVICES` alone does not capture; and a
concrete admission-barrier design to prevent repopulation between a quiescence check
and cutover activation) all remain open.

### 5.4 Supporting evidence artifacts

The four real experiments' scripts and logs are available at
`campaigns/F020-F049-authentication/experiments-SS177/` in the repository, should you
want to inspect or independently re-run them:

- `pkg1_fd_transport_experiment.py` — real peer-to-peer `GDBusConnection`/`GUnixFDList`
  file-descriptor transport test.
- `pkg3_polkit_registration_experiment.py` — real `RegisterAuthenticationAgent`
  duplicate-Subject rejection test against a live polkitd.
- `pkg24_sqlite_transaction_experiment.py` and
  `pkg24_sqlite_forced_busy_commit_experiment.py` — real cross-process SQLite
  contention and forced-`SQLITE_BUSY` tests.
- `pkg5_cgroup_quiescence_experiment.sh` — the (Council-identified-as-flawed) cgroup
  observer-contamination experiment, kept for reference alongside its own corrected
  redesign (also since found incomplete) in Part 4.

Each `.log` file in that directory carries an explicit provenance note disclosing
that it is a manually-authored transcription of the actual run, not a
redirected/piped verbatim capture — please treat the underlying scripts, not the
logs, as the authoritative artifact if you want to verify anything by re-running it.

---

*End of brief. This document was assembled by compiling existing project artifacts
(the design document, the package-resolution report, and `HANDOVER.md`'s governance
record) — no new technical claims were introduced in its preparation, and no AI has
attempted the review this brief requests. **Correction (2026-09-17, Council-directed
reconciliation, see `HANDOVER.md` SS186):** this and the SS178–SS179 history bullet
above previously said "already-committed" — `campaigns/F020-F049-authentication/` is
confirmed entirely untracked in this repository's git history (`git ls-files` returns
none for this path); the artifacts exist and are exactly as described, but "committed"
here never meant "committed to git."*
