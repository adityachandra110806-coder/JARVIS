## 1. Executive Summary

This independent assessment finds the held controller design **UNVERIFIED as an end-to-end security mechanism**, with concrete **FAIL** results in several specified algorithms and claimed guarantees. Narrow **PASS** results support the selected primitives; they do not establish the composition identity → operator authorization → attempt → protected write → recovery.

The important failures are: an explicitly permitted non-retained polkit YES policy does not require fresh human approval; the authoritative Phase 2 example lacks its target-level parameter and references a nonexistent state column; one rollback-failure branch does not discard an uncertain connection; the proposed recovery inventory excludes legitimate human-approved targets; and neither cgroup experiment establishes the claimed operational quiescence protocol. Exact daemon identity, current-instance agent registration, outstanding-grant invalidation, protected presentation, cancellation/disconnect completion, and migration admission fencing remain insufficiently established.

I disagree with the main design's unconditional assertion that MissionRunner GATE 1 remains an independent, fully reliable execution-safety backstop under full compromise of that same process. I also find a policy counterexample beyond the previously emphasized cached-authorization problem: permitting YES defeats the implication that the design's listed dependencies establish fresh operator approval. These are analytical conclusions, not allegations of an executed exploit.

The separate controller account, protected authority store, constrained publication interface, generation comparison, uniquely targeted cancellation, and rollback-mode locking are useful foundations. Their deployed composition has not been demonstrated. This review neither closes the four packages nor changes the hold.

## 2. Repository Snapshot Reviewed

Repository root: C:\Users\<user>\Downloads\jarvis-h0.

Verified HEAD: **8be690c81ad82e563988a2201d04fffee4741d0d**. This matches the supplied snapshot. The initial verification explicitly changed to the repository root before running git rev-parse HEAD; a subsequent read-only verification returned the same value. Review date: 2026-09-18.

This was a **working-tree review**, not solely a review of committed HEAD. FINDINGS.md and HANDOVER.md were modified before this assessment. git ls-files returned no tracked files under campaigns/F020-F049-authentication/. Other pre-existing untracked artifacts were present. Git status emitted inaccessible-ignore/directory warnings, so its output is not a complete filesystem inventory. None of these existing changes is attributed to this review.

The following SHA-256 hashes identify the actual primary evidence read, including untracked documents:

| Artifact | SHA-256 |
|---|---|
| Main design | 3f656272ff5823e0e697c698b4622288677463e2a8b4ce72ca58609647997e12 |
| SS177 package report | 01d4dcd7c4d09e9486f9a0c20a2beae3d81f6f0ca0e581664735acc5e22afe8d |
| External review brief | b71194e303372821cd4ff4bf202ffacef39585f5f8781a5dde5c686d08119c1b |
| Reviewer checklist | b2c3fffa016fa926b1ac71c651934099a4d65a59cd42b4f509f9cc183726c9d9 |
| FINDINGS.md | 5c3050e6400665158cf6fdecac5eb61b5369f72353b2b334d737a6726989a8bb |
| HANDOVER.md | 5ff468c082d6740fc79697200c24723492b261cdc99f39d5983d20895e42a7f0 |

The report path did not exist at the pre-write check. This report is the only authorized output. No experiment, test suite, controller, service, policy, migration, or privileged administration was executed.

## 3. Documents Reviewed

References below use original working-tree line numbers, not line numbers inside the brief.

| Reference | Material and review coverage |
|---|---|
| D | [G0-implementation-design-controller.md](G0-implementation-design-controller.md): architecture, threat model, RPCs, identity, authorization, storage, publication, migration, residuals, test matrix, and appended correction history |
| R | [SS177-package-resolution-report.md](SS177-package-resolution-report.md): all four packages, claim/evidence tables, proposed consolidated mechanisms, scripts, and unresolved qualifications |
| B | [EXTERNAL-SECURITY-REVIEW-BRIEF.md](EXTERNAL-SECURITY-REVIEW-BRIEF.md): reviewer instructions and governance packaging; Parts 3–4 checked against D and R; Part 5 read directly |
| C | [REVIEWER-HANDOFF-CHECKLIST.md](REVIEWER-HANDOFF-CHECKLIST.md): complete companion instructions |
| H | [HANDOVER.md](../../../02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md), sections SS152–SS188, located by SS1 section headings; the unrelated preceding history was not read wholesale |
| F | [FINDINGS.md](../../../02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md): F-020 at line 131, F-049 at line 191, and associated cross-references |
| E | [experiments-SS177](experiments-SS177/): all five experiment scripts and all four accompanying logs, inspected without execution |
| S | Direct dependency source: core/autonomy.py, core/campaign_state.py, core/a5_gate.py, core/safety.py, relevant MissionRunner gates/dispatch, core/recovery_authorization.py, and core/recovery_executor.py |

The scripts were pkg1_fd_transport_experiment.py, pkg3_polkit_registration_experiment.py, pkg24_sqlite_transaction_experiment.py, pkg24_sqlite_forced_busy_commit_experiment.py, and pkg5_cgroup_quiescence_experiment.sh. There is no separate forced-busy log file in that directory; its evidence is presented through the package material.

An in-memory comparison found the complete stripped text of D and R inside B. The brief therefore does not supply independent experimental corroboration. R takes precedence over D wherever they overlap, including when R withdraws a purported solution and records an unresolved requirement. Historical closure language in D does not override these corrections or SS183.

Primary platform documentation and versioned source were fetched independently during this review; specific links appear in section 10 and at the relevant findings.

## 4. Scope and Exclusions

The four held packages are the review target: peer-to-polkit transport; daemon identity/registration; transaction/attempt lifecycle; migration quiescence. Protected authority writes and publication are the privileged effects analyzed. Downstream execution is considered only where the design relies on it as a security dependency or migration must account for it.

The adversary may fully control ordinary JARVIS code and its writable data, run under the jarvis account, submit concurrent permitted RPCs, disconnect, retry, and retain reader locks. Root, kernel, the correctly isolated controller, and correctly protected configuration are outside that adversary's assumed control. Natural crashes and service restarts are nevertheless relevant.

The review does not assume every jarvis process is entitled to raise: selected Option A requires the exact daemon subject for that RPC. Other RPCs retain the broader account boundary. It also does not silently extend architecture selection into a general sandbox for all code executed by a compromised process.

No implementation, prototype, design revision, policy installation, experiment authorization, deployment, or governance decision forms part of this assessment. Suggested evidence and clarification are analytical requirements for a future authorized process, not instructions to commence engineering.

## 5. Methodology

I first established HEAD and the working-tree evidence boundary, then read the design and package mechanisms, extracted trust boundaries and invariants, and constructed adversarial event orderings. Preliminary concerns included incomplete subject binding, registration after restart, grant invalidation, disconnect handling, uncertain rollback cleanup, and the migration boundary. I then compared those conclusions with SS152–SS188 and the brief's historical synthesis.

Perfect blinding was impossible: D and R contain inline prior-review corrections interleaved with normative text. Those were visible while reading the target. They were treated as claims to test, not findings to inherit. The chronological HANDOVER comparison followed the preliminary assessment.

Evidence types are distinguished throughout:

- **PASS:** a stated, bounded property is established by inspected source, documentation, or a valid logical argument. A design-level PASS is expressly not a deployed-handler PASS.
- **FAIL:** a concrete source-level counterexample or algorithmic defect establishes violation of the stated property. Runtime exploitation is not implied.
- **UNVERIFIED:** the property lacks adequate evidence; section 18 identifies the specific missing evidence.

No uncertainty is converted into PASS. Severity concerns impact and exploitability under stated preconditions, separately from confidence. Historical logs are manually authored transcriptions, not fresh observations or authenticated verbatim captures.

## 6. Trust Boundaries

| Boundary | Trusted side / untrusted side | Security consequence |
|---|---|---|
| Installed controller code | Protected controller executable, imports, interpreter/configuration / jarvis-writable checkout | Separate UID alone is insufficient if executable dependencies remain writable. D:26–118 requires a separate protected installation. |
| Authority files | Controller-owned directory, ancestry, database and sidecars / jarvis readers | Prevents direct authority forgery only if actual ownership, ACLs, groups and all write paths satisfy the design. |
| Socket admission | Kernel-derived connection credentials / caller-supplied fields | UID admits an account; exact-daemon comparison is an additional condition for raises. Neither proves operator intent. |
| Polkit broker | Trusted controller's D-Bus connection and subject construction / submitted RPC | An authorization of the controller itself, a substituted process, or a different request is insufficient. |
| Authentication agent | Protected agent, credentials and presentation / compromised daemon | Correct registration must be bound to the current daemon and polkit instances; an active unit is not that evidence. |
| Attempt to write | Immutable request and winning authorization state / concurrent callbacks, cancels, retries | Database generation alone cannot bind a grant to a trust instance or define cancellation completion. |
| Publication inputs | Protected objectives and envelope / writable claim ledger and observed_state | Deriving the plan inside the controller restricts output, but does not authenticate every input. |
| Migration | New authority state / legacy consumers, descendants, manager-owned operations and admission paths | A momentarily empty cgroup or job queue cannot establish a stable cutover boundary alone. |
| Execution gates | Honest MissionRunner logic / arbitrary execution in that process | Python checks protect compliant flows; they are not a separate enforcement domain against full process compromise. |

## 7. Security Invariants

These results have deliberately different scopes. “High confidence” can describe a well-established deficiency.

| Invariant | Threat | Protection mechanism | Evidence | Attack attempted and result | Confidence |
|---|---|---|---|---|---|
| I1: jarvis cannot directly rewrite protected authority | File replacement, malicious imports, sidecars | Separate account and fully protected paths | D:26–118,1141–1177 | Trace writable parent/import/ACL paths: specification covers them; deployment absent. UNVERIFIED, U7. | High on specification; limited on installation |
| I2: peer handle does not retarget after PID reuse | Peer exits and numeric PID is recycled | SO_PEERPIDFD | Linux source, section 10 | Stored kernel process reference defeats numeric reopen substitution. PASS, primitive only. | High |
| I3: admitted raise subject is the current registered daemon | MainPID race, registration loss | Expected-subject comparison and registration protocol | R:480–583 | Restart between identity reads or after registration: protocol incomplete. UNVERIFIED, U2. | High |
| I4: each raise has legitimate fresh operator authorization for its tuple | Silent policy grant, stale/cross-request grant | Polkit policy, details, agent and immutable attempt | D:596–638; R:569–583 | Permitted YES is a policy-level counterexample. FAIL, ASTRA-03; actual presentation UNVERIFIED, U3. | High |
| I5: at most one same-generation state transition succeeds | A and B authorize from generation g | Same-transaction generation predicate | D:808–820; core/campaign_state.py:173–185 | Serialized matching writes cannot both consume g. PASS as an abstract CAS property; R's concrete example FAIL, ASTRA-04. | High |
| I6: a cancel/timeout winning PENDING prevents this attempt's write | Late successful callback | Per-attempt CAS and no Phase 2 for losing callback | D:832–965 | Cancel-first excludes AUTHORIZED in the specified state graph. PASS for that graph; real handlers UNVERIFIED, U5. | High / limited respectively |
| I7: an old trust instance cannot supply a later write | Restart after grant, unchanged DB generation | No completed mechanism | R:559–567 | Ordinary generation still matches. UNVERIFIED, U2. | High |
| I8: returning denial cannot leave reusable uncertain transaction state | Non-busy error followed by rollback failure | Rollback/discard contract | R:647–667 | Non-busy branch swallows rollback failure without discard. FAIL, ASTRA-05. | High |
| I9: pre-migration work cannot execute across activated cutover | Surviving worker, external job, repopulation | Discovery, confinement, quiescence and admission barrier | R:695–780 | Target inventory is incomplete; admission barrier absent. FAIL for inventory, UNVERIFIED for complete boundary, U6. | High |
| I10: protected publication proves genuine upstream claim provenance | Fabricated committed A1 claim | Controller re-runs A5 using writable ledger | D:1867,2038–2050; core/a5_gate.py:148–165 | A5 accepts matching COMMITTED records regardless of producer authenticity. FAIL for stronger provenance claim, ASTRA-11. | High |
| I11: halt remains independently enforced against compromised jarvis | Bypass gate or dispatch directly | In-process GATE 1 | D:1193–1230,1862; MissionRunner source | The attacker controls the enforcement process. FAIL for unconditional independence, ASTRA-10. | High |
| I12: all attempt resources and outcomes terminate coherently | Rapid grants, lost ACK, disconnected caller | UID slot and 30-second terminal retention | R:679–686 | AUTHORIZED releases slot before Phase 2; retention does not bound outstanding callbacks. UNVERIFIED, U5/U10. | High |

## 8. Identity Analysis

Three identities must not be conflated: the socket peer, the expected daemon instance, and the human authorizing a request.

For the first, kernel connection credentials and SO_PEERPIDFD provide a sound starting point. A connected socket may subsequently be inherited or transferred; its connection identity is not proof of the current instruction stream's integrity. That is not a new bypass of a threat model already allowing daemon compromise.

For the second, R:480–523 proposes obtaining MainPID, opening a pidfd, reading UID, and comparing subjects. R:549–557 admits the acquisition sequence is not atomic. Concrete schedule: read daemon PID N; daemon exits; N is reused; open N; derive UID from a separate proc read; compare against a peer. Without an established comparison/acquisition procedure, the expected identity can describe a different process. Same-UID reuse is especially relevant because merely checking jarvis UID does not resolve the distinction. This does not itself prove that polkit will grant authorization; it defeats the intended admission/registration binding.

The proposed fdinfo/liveness reasoning is not a complete proof of identity equivalence across namespaces, exit, reaping, and reuse. A permission error cannot simply be equated with a dead process. I do not resurrect the rejected kcmp comparison, and I do not propose a replacement algorithm.

For the third, a process subject plus an audit attempt ID is not an authenticated human identity. The report leaves runtime agent credentials and presentation undecided. A trusted registration needs a trustworthy registering principal, exact scope, current broker instance, and demonstrated prompt/response handling. Duplicate-registration rejection proves none of those prerequisites by itself.

Disposition: stable peer-handle primitive PASS; complete identity chain UNVERIFIED, U1–U3.

## 9. Authorization Analysis

The intended grant authorizes a particular autonomy transition, not arbitrary controller activity: action identifier, peer/daemon subject, from_level, to_level, known_generation, and controller-generated audit_attempt_id must remain bound through the protected update. The caller's request_id and requested_at are not authentication evidence. An attacker can choose a fresh timestamp or reuse a caller ID.

The ACK is acceptance of an attempt, not authorization or commitment. AUTHORIZED is the terminal authorization-phase result, not the final write result. Phase 2 may still reject stale state or expiry. These distinctions are necessary for honest client behavior and audit interpretation.

The non-retention requirement correctly addresses repeated checks using cached grants, but is insufficient for the human-approval invariant. D:632 explicitly permits YES. An effective rule returning YES for this action and daemon meets that enumeration while allowing authorization without a new prompt. Agent readiness and request details do not force a prompt when policy already authorizes. This establishes ASTRA-03's policy-level failure; it does not assert that such a policy is installed.

A second stale-authorization sequence remains unresolved: grant A under daemon/broker instance X; X changes before Phase 2; authority row remains at generation g; A's state comparison still matches. R explicitly acknowledges that database generation is not trust generation. Preventing new admissions after a detected restart does not invalidate a previously authorized attempt.

There is a bounded replay argument: after a successful transition increments g, replaying the same tuple cannot match g again if generations are monotonic and the predicate is correctly applied. Conversely, re-reading the new generation and obtaining a new policy grant is a new authorization, not a replay prevented by CAS. This distinction is why cached/silent policy grants matter.

Lowering is intentionally not a polkit-authenticated raise. Its transactional comparison must use actual current state. A same-level no-op does not increment generation (D:976–1006), so it is not a revocation mechanism for a pending raise. Cancellation after AUTHORIZED is also not specified to undo that grant. These semantics should be made clear to a reviewer; neither is independently called an exploit here.

Publication has a separate indirect-authority dependency: re-running A5 does not authenticate jarvis-writable claims. The scoped selection (iii-a) expressly preserves that limitation; section 15 records it without expanding the campaign.

## 10. D-Bus / polkit / systemd Analysis

Labels here classify platform claims, independently of the three security dispositions.

| Security-critical claim | Classification and primary evidence | Consequence for this design |
|---|---|---|
| SO_PEERCRED reports connection-time credentials | DOCUMENTED GUARANTEE: [unix(7)](https://man7.org/linux/man-pages/man7/unix.7.html), SO_PEERCRED | Establishes the peer account at connection creation; not operator consent or daemon integrity. |
| SO_PEERPIDFD uses the socket's stored process reference | DOCUMENTED GUARANTEE from versioned [Linux 6.5 sock.c](https://raw.githubusercontent.com/torvalds/linux/v6.5/net/core/sock.c), SO_PEERPIDFD branch | No later numeric-PID reopening is needed for the socket peer. Availability on the actual deployment remains UNVERIFIED, U7. |
| FD payloads use an attached list and a handle index | DOCUMENTED GUARANTEE/source behavior: [polkit 124 polkitsubject.c](https://raw.githubusercontent.com/polkit-org/polkit/124/src/polkit/polkitsubject.c), pidfd deserialization | Receiver obtains the attached descriptor using the handle; an arbitrary local integer is not transport. R's manual-wire integration remains UNVERIFIED, U1. |
| Constructed pidfd-is-safe proves descriptor validity/liveness | Not a documented guarantee. [polkit 124 polkitunixprocess.c](https://raw.githubusercontent.com/polkit-org/polkit/124/src/polkit/polkitunixprocess.c), constructed() marks a supplied nonnegative pidfd safe | The flag records trust in construction; it is not independent authentication of a supplied FD. Complete validation/refusal behavior is UNVERIFIED, U1. |
| GUnixFDList.append duplicates immediately | DOCUMENTED GUARANTEE: [GLib append documentation](https://docs.gtk.org/gio/method.UnixFDList.append.html) | The list owns its duplicate; the caller retains its original. Transport ownership does not settle ownership for later liveness checks, callbacks, or cancellation. |
| CheckAuthorization supplies a reusable generic GRANTED enum | Incorrect abstraction if used as wire parsing. [Authority interface](https://polkit.pages.freedesktop.org/polkit/eggdbus-interface-org.freedesktop.PolicyKit1.Authority.html) defines authorization/challenge booleans and details; cancellation IDs are caller-scoped | Only an actual successful authorized result can feed the local AUTHORIZED state. Exact parsing/error mapping and same-connection cancellation are UNVERIFIED, U1/U5. |
| No KEEP implies a new human prompt | False inference: [polkit manual](https://polkit.pages.freedesktop.org/polkit/polkit.8.html) permits unconditional authorization and documents rule ordering | ASTRA-03. Effective policy, identities, and presentation must establish the intended stronger property. |
| A second identical registration is rejected | DOCUMENTED source behavior: [polkit 124 interactive authority](https://raw.githubusercontent.com/polkit-org/polkit/124/src/polkitbackend/polkitbackendinteractiveauthority.c), registration lookup/rejection | Supports a narrow invariant while the first registration exists. It does not prove the first agent is trusted or remains registered after restart. |
| Active/ordered agent unit proves current broker registration | DESIGN ASSUMPTION, expressly withdrawn in R:535–547 | Requires positive instance-bound evidence; UNVERIFIED, U2. Type=notify is meaningful only if the protected service implements the required readiness condition. |
| Main process exit leaves the transient measurement service alive | Contradicted by default lifecycle in [systemd v255 service manual source](https://raw.githubusercontent.com/systemd/systemd/v255/man/systemd.service.xml), ExitType and RemainAfterExit | R's proposed experiment cannot rely on postponing explicit stop to preserve the cgroup. ASTRA-09. |
| Removed/canceled systemd job proves operation termination | Not guaranteed: [systemd v255 manager interface](https://raw.githubusercontent.com/systemd/systemd/v255/man/org.freedesktop.systemd1.xml), JobRemoved result description | Migration needs evidence of the relevant operation's disposition, not just disappearance of a queue entry. |
| cgroup.events populated is recursive | DOCUMENTED GUARANTEE: [kernel cgroup v2 documentation](https://docs.kernel.org/admin-guide/cgroup-v2.html), cgroup.events | Useful for a known hierarchy at an observation instant. It neither discovers all relevant work nor prevents subsequent admission. |
| Being non-root prevents cgroup escape | False without permissions: same kernel documentation, Delegation Containment | Migration depends on destination/common-ancestor permissions and separate manager-mediated paths; actual containment is UNVERIFIED, U6/U7. |
| EXCLUSIVE in rollback mode establishes exclusion; failed busy COMMIT needs cleanup | DOCUMENTED GUARANTEE: [SQLite transactions](https://www.sqlite.org/lang_transaction.html); historical scripts corroborate only their exercised cases | Supports the locking primitive, not the defective consolidated handler. |
| Busy timeout is a hard durable-completion deadline | Not guaranteed by [SQLite busy_timeout](https://www.sqlite.org/c3ref/busy_timeout.html) | R's budget and post-lock check cannot promise completion before a fixed wall-clock instant. |
| Error automatically means a clean transaction | Not guaranteed: [SQLite get_autocommit](https://www.sqlite.org/c3ref/get_autocommit.html) describes error-dependent rollback | An error return is insufficient evidence that connection reuse is safe. ASTRA-05. |
| Monotonic elapsed time ignores wall-clock adjustment | DOCUMENTED GUARANTEE: [Python time.monotonic](https://docs.python.org/3/library/time.html#time.monotonic) | Appropriate elapsed-time basis; the experiment's sleep is not a wall-clock perturbation test. |

The repository's minimum/version assumptions and the experimental environment are not interchangeable. The report records polkit 127/systemd 259/Python 3.14 in an historical WSL Ubuntu 26.04 environment; the planned deployment baseline differs. Source inspection of polkit 124 and systemd 255 establishes the cited behavior at those versions, not every distribution patch or deployment policy.

## 11. Transaction / Attempt Lifecycle Analysis

The intended path is request validation → allocate server attempt ID and ACK → polkit authorization → winning terminal authorization state → short Phase 2 transaction → final outcome. No database write lock should be held across a human prompt. This is a useful separation, but its transitions must carry the same immutable request.

The concrete authoritative example R:605–645 is not a working statement of that path. to_level is absent from its parameters; without an unexplained external binding its use raises an exception outside the listed OperationalError handler. If externally supplied, the predicate still references from_level as a column of autonomy_authority, whereas D's state schema uses level. The from_level field in core/autonomy.py belongs to the advisory request table, not the authority row. This is an availability/transaction-lifetime defect, not proof of a successful unauthorized write.

The generation argument remains sound independently: two state-changing operations matching the same old generation cannot both succeed if the intended predicate, serialization, and increment are preserved. It does not establish request-to-target binding, resource bounds, agent trust, or consumption of an authorization exactly once across recovery.

Cancel-first and callback-first are different outcomes. The former prohibits Phase 2 by the local CAS. The latter permits Phase 2 and returns already_resolved to a later cancel; that response must not imply either committed or canceled. Polkit cancellation itself is not the write fence.

Disconnect-first remains materially ambiguous: R:686 says it wins and terminalizes the authorization phase but does not name the terminal value or fully specify whether authorization submission/ACK failure has already occurred. A lost final response also does not prove absence of a write. Reading unchanged state while the controller is still processing A cannot prove A will never commit afterward.

After a controller crash, authority-state persistence and authorization persistence are different questions. The design's atomic row update addresses torn state; it does not demonstrate that a reconstructed attempt cannot resume from an old grant. INTENT, authority commit, and OUTCOME are deliberately separate (D:1038–1103). An INTENT without OUTCOME must not be treated as authorization to replay, and an audit failure after commit must not be represented as “nothing happened.” These full recovery paths remain UNVERIFIED, U4/U5/U8.

## 12. Concurrency Analysis

Each row gives an event order, required control, invariant, design behavior, and whether unauthorized protected execution follows.

| Race and concrete order | Control / expected invariant | Actual design analysis and disposition |
|---|---|---|
| A and B both authorize from g; A writes g→g+1; B obtains the write boundary | Concurrent legitimate or malicious requests; no double consumption of g | Correct generation predicate rejects B. PASS for that bounded argument; concrete handler remains defective. No unauthorized second same-generation write follows from this ordering. |
| A pending from g; B lowers actual state and increments g; A later authorizes | Admitted lower and delayed prompt; old state cannot be raised by stale A | A's intended Phase 2 rejects g mismatch. PASS at design-invariant level. Runtime integration UNVERIFIED, U4. |
| A pending; B requests the already-current lower level; A authorizes | Caller can issue lower; expectation that every lower cancels would be stronger than design | B is a no-op and leaves g unchanged. A may proceed. Not an established policy violation: lower-no-op is not the specified cancellation operation. |
| Cancel(A) changes PENDING→CANCELLED; callback(A) returns success | Valid ID and admitted cancel; canceled A cannot write | Callback loses CAS and cannot reach Phase 2 in the specified graph. PASS for graph; real transport and callback ownership UNVERIFIED, U5. |
| Callback(A) changes PENDING→AUTHORIZED; Cancel(A) follows before write | Timing only; cancellation semantics must be honest | Cancel returns already_resolved; A may write. Permitted by defined cutoff, not proof of a cancel bypass. |
| Timeout(A) wins; successful callback arrives later | Slow broker/user; expired pending attempt cannot execute | Local terminal CAS should exclude Phase 2. PASS for graph, UNVERIFIED for actual delivery/cleanup, U5. |
| A finishes; B occupies slot; delayed Cancel(A) arrives | Reusable caller IDs and delay; A's cancel must not target B | Server-generated, non-reused attempt ID prevents slot confusion under D:832–965. PASS for targeting model. Retention/unknown-ID handlers need U5 evidence. |
| MainPID is read; daemon exits/restarts; expected pidfd/UID is read | Crash or restart and possible PID churn; exact instance binding | Expected identity can become incoherent. No complete comparison protocol establishes refusal. UNVERIFIED, U2; unauthorized grant is not proven by identity confusion alone. |
| A authorizes; daemon/agent trust changes; DB generation does not; A enters Phase 2 | Restart after grant; obsolete trust must not authorize execution | Ordinary CAS does not fence A. Corrected requirement lacks mechanism. UNVERIFIED, U2; old table's sufficiency claim is false. |
| Agent registers; polkit restarts; agent remains active; B is admitted | Broker restart; current registration must be established | ActiveState alone is compatible with no current registration. UNVERIFIED, U2/U3; prompt substitution/denial depends on actual policy and agents. |
| ACK is lost; client disconnects/retries; callback(A) arrives | Network/socket timing; no unobservable resurrected attempt | Terminal mapping and recovery are incomplete. UNVERIFIED, U5; re-read is observation, not cancellation fencing. |
| A becomes AUTHORIZED and frees UID slot while Phase 2 waits; B, C repeat | Rapid authorization, especially permissive policy; bounded outstanding work | One pending prompt does not bound Phase 2 work, descriptors, timers or retained callbacks. UNVERIFIED, U10. CAS may prevent same-g double writes while availability still fails. |
| Reader holds SHARED transaction; operator requests lower | jarvis has designed read access; lower availability | A busy timeout ends an individual wait, not the reader's lock. Retained high state is possible. Known availability failure; universal safety inference rejected in ASTRA-10. |
| Quiescence observed; old admission path starts new work; new store activates | Existing launch path not fenced; no cross-boundary execution | A point-in-time check cannot exclude repopulation. Actual barrier expressly absent. UNVERIFIED, U6. |
| Recovery dispatch starts target T outside consumer cgroup; client exits; migration checks only known scopes/allowlist | Previously admitted external operation; all relevant work accounted for | T can be omitted. FAIL of inventory completeness, ASTRA-08; actual unsafe cutover depends on remaining barriers. |
| Controller commits; OUTCOME write or final reply fails; client retries | Crash/I/O or lost response; no replay from ambiguous result | State CAS can reject old g, but audit UNKNOWN and attempt recovery must remain distinct. UNVERIFIED for complete recovery, U8. |

## 13. Migration / Quiescence Analysis

The required security boundary is stronger than stopping a named parent: all relevant legacy effects must finish or be placed in a demonstrably non-executing state, new legacy admissions must remain blocked, protected state must transition coherently, and resumption must not reactivate stale work.

The original cgroup script cannot establish its central contrast. It re-executes the observing shell into the measured scope; the observer itself explains populated=1. It also lacks decisive fatal checks for all setup/movement steps. The record does not establish a live descendant with an empty parent followed by a valid zero observation.

R's proposed external-observer revision is not executed evidence. It moves the transient service's MainPID into the child and kills that same process. Delaying systemctl stop does not ensure service/cgroup persistence. Depending on scheduling, the zero might be observed briefly or the cgroup might disappear. The rejection of missing events is good, but the proposed stable-lifetime explanation is false. The empty-parent command substitution also conflates a failed read with empty output.

Discovery is separate from containment. Name patterns and executable-path checks do not prove complete identification of legacy or compromised workers. A documented recursive counter only covers the hierarchy actually monitored. RecoveryExecutor starts systemctl, while the manager owns the resulting operation outside the client tree. The recovery target set includes approval-required services, not just automatically pre-authorized ones.

A migration schedule illustrates the unresolved composition: observe hierarchy empty and relevant queue clear; before activation, an unfenced old launch path submits work; activate empty new occupancy state; admit a new publication. Two generations of work can now coexist. R:769 acknowledges rather than resolves this admission gap.

Already-authorized controller grants are an additional concern for any migration involving an existing controller: admission closure alone must not permit an old callback to commit after the boundary. No migration/trust-instance binding is demonstrated. For first installation before any controller exists, such controller attempts do not yet exist; the analogous risk is pending legacy work. This distinction avoids inventing a first-install callback that the system could not have.

Restart must not turn “migration in progress” or “quiescence unknown” into ordinary admission, nor reconstruct authorization from audit intent. The relevant state/recovery protocol is UNVERIFIED, U6/U8. Quiescence currently remains an intended security boundary, not an established operational property.

## 14. Fail-Closed Analysis

“Error returned” and “protected effect unreachable” are different claims.

| Failure | Required effect prevention | Assessment |
|---|---|---|
| Malformed RPC or unsupported peer mechanism | Reject before polkit/write admission | Explicit refusal intent in D:250–268 and identity rules. UNVERIFIED for actual parsers and reachability, U1/U7. |
| Missing/corrupt authority DB | No assumed baseline or recreation at elevated state | D:1443–1446 refuses service; honest reader falls to OBSERVE. Recovery/initialization implementation absent: UNVERIFIED, U7/U8. |
| Cleanly unavailable controller with readable state | No new controller mutation | Existing committed level may remain readable by design. This is not automatic revocation of prior authority; broader “all execution stops” is not established. |
| Polkit denial, challenge, error or unavailable broker | No AUTHORIZED transition, hence no Phase 2 | Actual result mapping/transport not exercised. UNVERIFIED, U1/U5. |
| Local timeout or cancel wins | No later callback write | PASS for stated CAS state graph; handlers/resources UNVERIFIED, U5. |
| Lock acquisition expires | No protected update starts after failed admission | Intended budget/check is useful; handler-specific proof UNVERIFIED, U4. |
| Non-busy error plus rollback failure | Uncertain connection never reused | Explicit branch omits disposal: FAIL, ASTRA-05. A later unauthorized commit is not established. |
| Crash before/after state commit | Never infer authorization from ambiguous audit or response | Atomic state and two-database audit are different; full reconciliation UNVERIFIED, U8. |
| Hot journal/read-only reader | No optimistic value on unreadable recovery state | D acknowledges real-host case untested. UNVERIFIED, U7/U8; see [SQLite rollback recovery](https://www.sqlite.org/lockingv3.html). |
| Agent active but registration absent/ambiguous identity | No raise admission | Corrected requirement has no demonstrated protocol: UNVERIFIED, U2. |
| Missing/unreadable cgroup evidence | No quiescence declaration | Revised events check refuses missing data; proposed parent-procs check remains deficient. FAIL of oracle assumption, ASTRA-09. |
| Migration/restart/partial reconciliation | No old or new execution across unknown boundary | No completed admission/recovery mechanism: UNVERIFIED, U6/U8. |
| Reader blocks lower | Lower must not be falsely reported successful | Existing high level may persist. A bounded timeout does not guarantee lowering; independent safety claim FAIL, ASTRA-10. |

## 15. Findings

**ASTRA-01 — Peer-to-polkit integration is not established**

- **Severity:** High, because subject confusion or incorrect result handling could authorize a protected raise for the wrong principal; the available evidence does not establish exploitability.
- **Affected component / security property:** Package 1; kernel peer identity must survive transport and be the actual authorized subject.
- **Scenario / preconditions:** An admitted daemon supplies a request while its process exits, descriptors fail, or broker/cancellation transport fails.
- **Attack sequence:** Acquire peer handle → construct/send real subject → force dead/invalid/misindexed descriptor or transport ambiguity → receive or lose result → attempt Phase 2.
- **Expected invariant:** Only a successful authorization of the intended live/bound subject and request reaches the write.
- **Observed-design behavior:** R:375–473 supplies a manual-wire proposal and open acceptance conditions; generic FD transfer does not exercise real CheckAuthorization.
- **Evidence:** pkg1 script uses a regular file and a custom peer method, not a pidfd/polkit round trip; polkit source distinguishes handle-list deserialization from local integers.
- **Impact / existing mitigation:** Stable kernel handle and attached FD list are useful; complete denial, result and ownership behavior is not established.
- **Residual risk / disposition:** **UNVERIFIED**, U1.
- **Required clarification-remediation:** Real version-matched subject/UID/action/result evidence, invalid/dead-descriptor outcomes, exact ownership and same-connection cancellation traces, with proof denied/ambiguous paths cannot invoke Phase 2.

**ASTRA-02 — Daemon and registration validity lack an instance-bound lifecycle**

- **Severity:** High; an incorrect trusted agent/daemon binding can undermine operator authorization, although a successful unauthorized write is not demonstrated.
- **Affected component / security property:** Package 2 and Phase 2; current daemon identity, current broker registration, and grant validity must agree.
- **Scenario / preconditions:** Daemon or broker restarts during acquisition or after authorization; authority state does not change.
- **Attack sequence:** Read MainPID → process changes → open/inspect identity; alternatively authorize A → restart broker/daemon → unchanged generation passes Phase 2.
- **Expected invariant:** Ambiguous identities and obsolete grants cannot authorize a write.
- **Observed-design behavior:** Separate acquisition reads are acknowledged unsafe; ActiveState is insufficient; outstanding trust-generation mechanism is absent.
- **Evidence:** R:480–567; D:399–594; same-caller duplicate-registration experiment.
- **Impact / existing mitigation:** Exact-daemon admission and startup readiness are selected constraints, but do not establish runtime re-registration or invalidation.
- **Residual risk / disposition:** **UNVERIFIED**, U2.
- **Required clarification-remediation:** A reviewed acquisition/comparison argument and instance-bound registration/invalidation contract, including loss/delay of service/bus events and grants already AUTHORIZED.

**ASTRA-03 — Permitted non-retained policy defeats the fresh-human-approval implication**

- **Severity:** High; under a policy expressly permitted by the stated constraint, a compromised admitted daemon can obtain authorization for a raise without a fresh human decision. No attacker modification of protected policy is required for the counterexample.
- **Affected component / security property:** Polkit policy and D's authorization assurance; fresh legitimate operator approval of the specific raise.
- **Scenario / preconditions:** Effective installed policy returns YES for the action/daemon; other listed dependencies hold. This is a design-permitted configuration, not a claim about an actual installation.
- **Attack sequence:** Compromised daemon reads state/generation → submits a valid higher target → policy grants immediately → authorization phase can succeed without presentation. A correctly functioning intended Phase 2 would then accept the unchanged tuple.
- **Expected invariant:** The listed dependencies suffice to prevent a raise without legitimate per-request operator authorization.
- **Observed-design behavior:** D:596–614 states that implication; D:630–638 explicitly permits YES while excluding KEEP.
- **Evidence:** Those passages and the [polkit policy manual](https://polkit.pages.freedesktop.org/polkit/polkit.8.html). This counterexample concerns the policy layer, independently of the separate broken transaction example.
- **Impact / existing mitigation:** Non-retention prevents one caching route; exact subject, request details and trusted agent cannot force interaction after unconditional authorization.
- **Residual risk / disposition:** **FAIL** of the claimed sufficient conditions; actual effective policy and protected presentation remain UNVERIFIED, U3.
- **Required clarification-remediation:** Establish precisely whether fresh human approval or predelegated policy authority is intended; provide policy/presentation evidence satisfying that chosen invariant. Any scope/policy choice belongs to the appropriate authority. No policy change is performed here.

**ASTRA-04 — Authoritative Phase 2 example cannot perform its specified update as written**

- **Severity:** Medium; ordinary authorized requests encounter a broken write path, with possible retained transaction/lock state. This is not an established escalation.
- **Affected component / security property:** Package 3, functional commit and exception containment.
- **Scenario / preconditions:** Evaluate the proposed function with its documented arguments and state schema.
- **Attack sequence:** Reach BEGIN EXCLUSIVE → evaluate absent to_level binding; if supplied externally, execute WHERE from_level against a state schema containing level.
- **Expected invariant:** The authorized immutable target is supplied explicitly and compared against the actual state columns.
- **Observed-design behavior:** Missing parameter and schema mismatch; the first error is not covered by an OperationalError-only handler.
- **Evidence:** R:605–645; D:1105–1116; core/autonomy.py:26–39 distinguishes state and advisory request schemas.
- **Impact / existing mitigation:** Logical generation revalidation is present but its concrete expression is defective.
- **Residual risk / disposition:** **FAIL**, source-level algorithm. Full handler behavior UNVERIFIED, U4.
- **Required clarification-remediation:** Future authorized work must reconcile the actual schema, target binding and every exception exit; demonstrate the exact handler against its real schema, not a substitute.

**ASTRA-05 — Non-busy rollback failure does not enforce connection disposal**

- **Severity:** Medium; an uncertain transaction can contaminate later requests or retain locks. Later unauthorized persistence is a risk, not an observed outcome.
- **Affected component / security property:** Package 3 error handling; denial must leave no reusable uncertain write context.
- **Scenario / preconditions:** A non-busy OperationalError occurs and attempted rollback also raises OperationalError.
- **Attack sequence:** Enter handle_lock_failure non-busy branch → rollback fails → exception is swallowed → return internal_error without discard.
- **Expected invariant:** Failed cleanup makes the connection unavailable to all later work.
- **Observed-design behavior:** Only the busy branch calls discard_connection.
- **Evidence:** R:647–667; SQLite documents error-dependent transaction state, rather than automatic cleanup for every error.
- **Impact / existing mitigation:** Busy cleanup is improved; the analogous non-busy path remains incomplete.
- **Residual risk / disposition:** **FAIL** of cleanup contract; ultimate persistent effect UNVERIFIED, U4.
- **Required clarification-remediation:** Evidence of complete rollback/disposal and no reuse on every uncertain exit, including exceptions outside the illustrated SQL error class.

**ASTRA-06 — Attempt termination and resource lifetime remain incomplete**

- **Severity:** Medium; ambiguous cancellation/recovery can cause unintended completion, while accumulated outstanding work can deny service. Exact unauthorized completion is not established.
- **Affected component / security property:** Packages 1/3; one coherent attempt result and bounded resource ownership.
- **Scenario / preconditions:** ACK loss, disconnect, delayed callback, rapid authorization, or concurrent Phase 2 work.
- **Attack sequence:** Lose ACK → disconnect → retry while A may still resolve; separately repeatedly reach AUTHORIZED, releasing the UID slot before each Phase 2 completes.
- **Expected invariant:** No disconnected/obsolete attempt resurrects unexpectedly; all messages, FDs, timers and transactions are bounded and retired.
- **Observed-design behavior:** Disconnect's terminal state is unnamed; terminal retention starts only at final outcome; pending admission does not bound later-phase concurrency.
- **Evidence:** D:205–228,832–965; R:445–465,679–686.
- **Impact / existing mitigation:** Unique attempt IDs and local CAS address wrong-attempt cancellation, not the complete lifecycle.
- **Residual risk / disposition:** **UNVERIFIED**, U5/U10.
- **Required clarification-remediation:** A complete transition/resource table and adversarial traces for ACK failure, both cancel orderings, timeout/disconnect, late delivery, retention expiry, restart and repeated admissions.

**ASTRA-07 — Migration lacks a demonstrated admission and recovery barrier**

- **Severity:** High; old work may overlap new authority/occupancy state and bypass the intended exclusive cutover. The complete exploit remains conditional on unverified launch paths.
- **Affected component / security property:** Package 4; quiescence remains true until activation and across restart.
- **Scenario / preconditions:** A legacy admission path, in-flight effect or authorized callback exists during cutover.
- **Attack sequence:** Observe empty/quiescent state → admit or resume old work → activate new store → admit new work.
- **Expected invariant:** No pre-boundary authority or work can execute after the declared boundary.
- **Observed-design behavior:** R explicitly says the actual barrier is not designed; discovery and manager-mediated containment are also unresolved.
- **Evidence:** R:766–769; D:1310–1426; RecoveryExecutor:147–167.
- **Impact / existing mitigation:** Recursive occupancy and job/unit observations are useful inputs, not an atomic admission boundary.
- **Residual risk / disposition:** **UNVERIFIED**, U6/U8.
- **Required clarification-remediation:** Complete legacy/external-work inventory, launch authority analysis, stable admission fencing, operation-specific completion evidence, and restart/resume state evidence.

**ASTRA-08 — Recovery allowlist is not the complete migration target inventory**

- **Severity:** Medium; omission can leave previously authorized external work crossing migration. It requires a relevant non-preauthorized target and prior human approval, limiting exploitability.
- **Affected component / security property:** Package 4 inventory completeness.
- **Scenario / preconditions:** Valid target T is outside JARVIS_AUTORECOVER_SERVICES and is not permanently forbidden; human approval admits recovery.
- **Attack sequence:** Admit T through the approval-required path → dispatch its manager-owned operation → inspect only the preauthorized list during migration.
- **Expected invariant:** Every relevant target/operation is included.
- **Observed-design behavior:** R:768 calls the automatic list the actual bound, but source returns REQUIRES_APPROVAL outside it.
- **Evidence:** core/recovery_authorization.py:153–167; core/recovery_executor.py:147–160; R:768.
- **Impact / existing mitigation:** Action/name validation restricts syntax and verbs, not this target set. Human authorization of the original operation does not prove it ended before cutover.
- **Residual risk / disposition:** **FAIL** of inventory completeness; actual boundary enforcement remains UNVERIFIED, U6.
- **Required clarification-remediation:** A justified inventory covering approval-mediated targets, actual in-flight operations and their lifecycle, rather than an automatic-recovery configuration alone.

**ASTRA-09 — Cgroup evidence does not establish the claimed experiment guarantee**

- **Severity:** Low; the demonstrated defect is an unreliable security-evidence oracle, not a demonstrated production bypass.
- **Affected component / security property:** Package 4 experimental support for quiescence.
- **Scenario / preconditions:** Inspect original script and proposed revision as written.
- **Attack sequence:** Original observer resides in measured scope; revised test kills the transient service's own main process before requiring a persistent cgroup; parent read failure yields empty command-substitution output.
- **Expected invariant:** A live nested worker is independently established, the observation target survives, and every empty observation is a successful read.
- **Observed-design behavior:** Original occupancy is contaminated; revised target lifetime is not assured; one read check is not error-distinguishing.
- **Evidence:** pkg5 script:22–57; R:704–758; systemd ExitType documentation.
- **Impact / existing mitigation:** Missing events are rejected in the revision, which avoids treating disappearance as zero. Kernel recursive semantics themselves are not refuted.
- **Residual risk / disposition:** **FAIL** of experiment sufficiency; a valid operational demonstration remains UNVERIFIED, U6.
- **Required clarification-remediation:** Independently observable setup, verified worker/membership/liveness, controlled target lifetime and successful reads throughout any future separately authorized evidence collection.

**ASTRA-10 — In-process safety is not an independent compromise boundary**

- **Severity:** Medium; the broad assurance can mask retained authority and continued same-process dispatch under compromise. No new root capability or bypass of protected controller storage is established.
- **Affected component / security property:** D's kill-switch and lower-availability composition claims.
- **Scenario / preconditions:** Full ordinary JARVIS process compromise, expressly in the threat model; optionally a long-lived authorized DB reader blocks lower.
- **Attack sequence:** Retain reader transaction so lower cannot complete → bypass/replace the in-process gate or call available dispatch functionality without it → perform actions already accessible to that account.
- **Expected invariant:** The claimed independent backstop prevents execution even in this compromised context.
- **Observed-design behavior:** GATE 1 and dispatch are in the same attacker-controlled process. No separate execution enforcement is supplied by that gate.
- **Evidence:** D:1193–1230,1452–1466,1862; core/mission_runner.py:855–866,1360–1363; core/safety.py:110–159.
- **Impact / existing mitigation:** For honest gate-following code, latch and fail-closed reads remain useful. OS/controller boundaries can still protect their own state.
- **Residual risk / disposition:** **FAIL** of unconditional independent execution-safety assurance.
- **Required clarification-remediation:** Bound the assurance to honest execution paths and explicitly separate accepted execution-sandbox exclusions from controller guarantees. This is not a request to redesign general execution confinement.

**ASTRA-11 — Controller-derived publication does not authenticate writable A1 claims**

- **Severity:** Medium; attacker-controlled eligibility inputs can cause protected publication for an otherwise eligible objective, while protected envelope and downstream gates still constrain impact.
- **Affected component / security property:** Direct publication dependency; genuine claim provenance.
- **Scenario / preconditions:** Compromised jarvis can write the decision ledger; objective/envelope and occupancy prerequisites otherwise pass.
- **Attack sequence:** Fabricate a matching COMMITTED a1-claim record → request publication → controller re-runs A5 → matching record satisfies its claim predicate.
- **Expected invariant:** A stronger end-to-end provenance claim would require authentic upstream authority.
- **Observed-design behavior:** A5 reconstructs writable records and tests ID/state, not authenticated producer origin.
- **Evidence:** core/a5_gate.py:148–165; D:1867,2038–2050; H:SS165.
- **Impact / existing mitigation:** Controller-derived plans and protected objectives prevent arbitrary caller-supplied plans; they do not establish genuine claim authorship.
- **Residual risk / disposition:** **FAIL** for the stronger provenance property, explicitly a known scoped residual, not a newly discovered violation of selected (iii-a).
- **Required clarification-remediation:** Preserve the limitation in any security conclusion and supply provenance evidence only if that stronger property is later brought into authorized scope.

## 16. PASS Results

The following bounded properties are supported:

1. **Stable socket-peer handle:** Linux 6.5 source obtains the pidfd from the stored peer process reference, avoiding numeric PID reopening.
2. **FD-list ownership/index primitive:** GLib documents duplication on append and list-index transport; the generic experiment is consistent with that narrow mechanism.
3. **Duplicate identical-subject registration rejection:** polkit source and the historical same-caller experiment support rejection while a registration exists. First-registration integrity is not included.
4. **Rollback-mode lock distinction and forced busy cleanup observation:** the scripts establish the exercised EXCLUSIVE-versus-reader distinction and a separately forced IMMEDIATE busy-COMMIT case. They do not exercise the consolidated Phase 2 function.
5. **Abstract generation CAS:** the intended comparison/increment excludes two same-generation state transitions and stale transitions after a real intervening lower.
6. **Abstract cancel/timeout winner exclusion:** the specified PENDING CAS prevents a losing callback from authorizing Phase 2.
7. **Non-reused attempt targeting:** a delayed cancellation naming A cannot logically name B merely because B occupies the pending slot.
8. **Monotonic clock semantics:** wall-clock adjustment alone does not alter elapsed monotonic time.

PASS here is not package closure. Documentary proof of a primitive, and a logical invariant conditional on faithful handlers, are not evidence that the missing controller integration exists.

## 17. FAIL Results

Concrete failures are ASTRA-03, ASTRA-04, ASTRA-05, ASTRA-08, ASTRA-09, ASTRA-10, and ASTRA-11, with the scopes stated in section 15.

They establish, respectively: insufficient policy conditions for fresh human approval; a broken Phase 2 example; incomplete cleanup; incomplete recovery inventory; insufficient quiescence experiment oracles; false unconditional in-process safety independence; and the already-disclosed claim-provenance limitation.

None is presented as an executed controller exploit. The proposed controller has not been implemented in the reviewed campaign, and no experiment was run for this assessment. No Critical severity is assigned.

## 18. UNVERIFIED Results

Each unresolved result below has a concrete evidence requirement. These requirements do not authorize collecting that evidence now.

| ID | Property not established | Evidence needed |
|---|---|---|
| U1 | Real peer-to-polkit subject/result transport | Exact versioned wire construction with kernel-derived UID and actual peer pidfd; live positive/negative authorization traces; malformed/index/dead-peer cases; broker/send failures; FD/message ownership; cancellation on the originating D-Bus connection; demonstrated non-reachability of Phase 2 on non-success. |
| U2 | Current daemon identity, registration and outstanding-grant validity | A reviewed identity-acquisition/comparison argument with namespaces, exit/reuse and UID handling; positive registration evidence bound to current broker/daemon; restart/event-loss traces; a proved invalidation condition checked at the protected transition. |
| U3 | Protected human approval and identity | Effective action/default/rule ordering and owner permissions; specified trusted agent account and presentation path; authenticated operator eligibility; evidence the exact request is presented/approved and an admitted compromised daemon cannot obtain a silent grant inconsistent with that invariant. |
| U4 | Full Phase 2 correctness and fail-closed cleanup | Exact schema/parameters and handler; all exception paths; successful/stale/expired updates; forced error plus rollback/discard cases; no connection reuse or later commit after denial; real request-to-target binding. |
| U5 | Attempt completion, cancellation, disconnect and replay recovery | Complete transition and ownership contract; ACK failure before/after submission; both cancel/callback orderings; timeout/disconnect races; late responses; terminal eviction; crash before/after commit; old attempt never resumes solely from audit state. |
| U6 | Operational migration quiescence | Complete consumer and approved external-target inventory; actual cgroup delegation/permissions and manager-mediated launch authority; valid independent observations; operation completion; admission closure through activation; old callback exclusion where applicable; crash/restart/resume evidence. |
| U7 | Deployment protection and compatibility | Actual ownership/ACL/group/path/import/sidecar inventory, selected service configuration and OS/library versions; unsupported-feature refusal; malformed/unreadable state behavior through actual consumers; no writable legacy authority fallback. |
| U8 | Persistent state, publication and audit reconciliation | Real-store evidence for hot-journal recovery, interrupted initialization/migration, protected occupancy/handoff atomicity, state commit versus audit failure, ambiguous response recovery and no automatic reauthorization from INTENT. Authenticated-human attribution requires U3 as well. |
| U9 | Availability of lower and honest-reader halt behavior | An explicit accepted availability contract under malicious readers and outage; evidence actual clients refuse unreadable state and report unsuccessful lower honestly. No such evidence can turn an attacker-controlled Python gate into independent enforcement. |
| U10 | Bounded concurrency/resource lifetime | Accounting for Phase 1, authorized Phase 2, timers, bus calls, FDs and retained terminal records; demonstrated bounds under repeated rapid authorization, slow writes, disconnects and absent callbacks. One pending UID slot is insufficient evidence. |

## 19. Evidence Limitations

The assessment is static and documentary. It ran no project code and did not inspect a deployed Linux controller host. Experimental output is historical, manually transcribed and not independently authenticated here. Script inspection can invalidate a claimed oracle; it cannot certify that the recorded run occurred exactly as described.

The FD test uses a regular file/custom method, not the production subject. The registration test uses the same caller connection and own-process subject with a fake agent object path; it does not demonstrate trusted cross-account presentation or exact deployment credentials. The SQLite tests cover real reader contention and a forced busy commit, but the consolidated function was not exercised. The nominal second C2 operation is not the complete lifecycle promised by its description, and sleeping for elapsed time is not a wall-clock-change experiment. The cgroup limitations are substantive, not merely missing prose.

No deployment permission audit, live policy, agent implementation, event subscription contract, complete attempt handler, or cutover barrier was supplied. Versioned upstream source is strong evidence for its own behavior but cannot establish distribution configuration. Public documentation retrieved during this review may describe versions newer than the proposed deployment; version-specific claims were checked against source where central.

HEAD alone cannot reproduce untracked campaign documents or modified governance records. Hashes in section 2 identify the reviewed inputs. The brief embeds the same evidence rather than adding an independent review. Existing PASS/closure annotations were not treated as test results.

## 20. Comparison With Prior AI Reviews

The comparison was made after preliminary attack analysis, subject to unavoidable exposure to inline corrections.

- **Agreement with SS152/SS157:** Ordinary execution gates do not authenticate who raises autonomy. The selected architecture correctly moves the authority boundary outside the compromised process. Architecture selection is distinct from completion of its implementation design.
- **Agreement with SS165 and later scope records:** Protected publication can coexist with the open writable-claim dependency under selected (iii-a). ASTRA-11 is a confirmed existing residual, not a claim of novelty or authority to expand scope.
- **Agreement with SS169–SS176's eventual corrections:** A stable peer handle must survive actual transport; a safe flag is not descriptor validation; exact-subject registration is different from account admission; non-reused cancel IDs are necessary. I do not adopt the earlier rejected kcmp reasoning.
- **Agreement with SS179/SS183:** Generic transport, duplicate registration and SQLite contention support narrower propositions than early experiment summaries claimed. I independently confirm the schema/target defect, non-busy disposal omission, incomplete attempt lifecycle, invalid cgroup evidence, recovery-set omission and missing admission barrier. These were already recorded by SS183 and are not new discoveries.
- **Disagreement with residual sufficiency wording in D:** D:596–638's enumerated conditions permit YES yet imply protection against a raise without legitimate operator authorization. The explicit silent-policy counterexample in ASTRA-03 goes beyond merely excluding cached grants. I did not find that counterexample identified in the reviewed SS152–SS188 history.
- **Disagreement with D's unconditional execution-safety claim:** D:1193–1230 and 1862 treat an in-process gate as an independent backstop. Under full process compromise that is false. SS157's narrower architecture scope is compatible with this limitation; claiming the selected controller solves general execution enforcement is not.
- **Evidence insufficient despite historical “corrected” wording:** The surviving summaries of completed Option A, repaired transport, and closed lifecycle gaps must be read with R's later withdrawals. Repeated review and declining finding counts cannot establish the missing compositions.
- **Agreement with SS185–SS188 reconciliation:** The selection phase is complete, the implementation design remains held, and historical claims that campaign documents were committed do not match git tracking. Closing the reconciliation discussion did not close F-049.

No separate review of an unseen prior reviewer artifact is claimed; the comparison uses the requested direct design/report annotations and HANDOVER history.

## 21. Recommended Remediation / Clarification

These are evidence and correction requirements for the appropriate future authorized process, not a new design iteration or an engineering work order.

1. Resolve the authorization invariant explicitly: fresh human approval of each raise versus predelegated policy authorization. The present permitted-policy set does not establish the stronger claim.
2. Require a complete, instance-bound identity/registration/grant argument. Positive startup registration and ordinary DB generation are insufficient for restart-time trust.
3. Reconcile the actual Phase 2 schema, immutable target binding and exception cleanup before treating its CAS reasoning as executable evidence.
4. Require one complete attempt lifecycle covering ACK loss, disconnect, both cancellation orderings, late callbacks, restart and resource ownership. Keep authorization-phase termination distinct from final write outcome.
5. Establish the complete migration work set, including approval-mediated and manager-owned operations, then demonstrate admission fencing and recovery through cutover. A cgroup counter alone cannot supply either.
6. Preserve honest limits: generic experiments are not end-to-end tests; unknown audit outcome is not absence of a write; publication derivation is not claim provenance; an in-process gate is not a compromise boundary.
7. Present these technical issues and the existing held package evidence to the required independent human reviewer under the established process. This assessment does not decide that process's outcome.

## 22. Overall Technical Assessment

The design has well-supported ingredients: OS-account separation with protected code/data requirements, a stable kernel peer handle, real FD-list transport semantics, duplicate-subject registration rejection, a useful transactional generation invariant, and an intelligible cancel-first state-machine rule. The inspected experiments corroborate only particular transport, registration and locking behaviors; none demonstrates the complete controller protocol.

Concrete failures prevent a blanket security assurance. The permitted YES policy is a counterexample to the stated fresh-operator-authorization implication. The authoritative Phase 2 example is defective, one cleanup branch leaves uncertainty uncontained, recovery inventory omits approval-mediated targets, and the quiescence experiment explanations do not establish their claimed oracle. Stronger publication provenance and independent in-process execution-safety claims also fail under the disclosed writable-ledger/full-compromise assumptions; the former is an expressly retained scope limitation.

Identity acquisition, current-instance trusted registration, protected presentation, stale-grant invalidation, complete attempt termination/recovery, resource bounds and migration admission fencing remain UNVERIFIED. Examined attack schedules include PID reuse between identity reads, broker restart with an active but unregistered agent, grant-before-restart/write-after-restart, simultaneous same-generation raises, lower-versus-raise, both cancel orders, timeout followed by success, stale cancellation IDs, lost ACK/retry, reader-blocked lower, audit failure after commit, approved external recovery crossing migration, and repopulation between quiescence and activation.

Before this evidence could support a later governance gate, the applicable authority would need the concrete corrections and missing demonstrations identified above, especially a consistent authorization contract and complete identity-to-write and migration/recovery arguments. That is a technical evidence threshold, not a decision that Council should authorize implementation. My conclusions agree with most SS183 concerns but plainly reject the surviving unconditional in-process safety assurance and add the permitted-YES policy counterexample.

## 23. Governance Limitations

This assessment is an **AI-generated technical assessment**. It is **not the required SS183 external human security review**. It **does not authorize implementation**, **does not close F-049**, **does not override Council**, and **does not substitute for independent human review**.

F-049 architecture selection remains complete and Council-accepted. The subsequent controller implementation-design remains HELD. SS183 external human security review remains outstanding. Neither implementation nor further controller-design iteration is authorized by this report. No package disposition here changes the governance record.

Independent AI technical assessment complete; F-049 remains held; SS183 human review remains outstanding; no engineering advancement authorized.

