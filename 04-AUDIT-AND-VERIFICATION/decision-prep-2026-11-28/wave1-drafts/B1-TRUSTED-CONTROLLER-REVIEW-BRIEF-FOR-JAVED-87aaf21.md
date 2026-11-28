# Review input for Javed (Council ruling B1 2026-11-28: scoping only; owner B3 amendment: Javed reviews; no external sharing)

**Status: DRAFT review input. It is not a decision, a review, or a verdict.** Prepared 2026-11-28 by Claude (AI coding aid). The only change was writing this file: the repo (`master` 87aaf21) was read and not edited, and nothing was committed, pushed or sent to anyone. Nothing here authorizes experiments, implementation, policy installation, deployment or activation. SS183's prohibitions still apply.

**Source documents (canonical copies at 87aaf21):**

- `01-CORE-ENGINE\campaigns\F020-F049-authentication\EXTERNAL-SECURITY-REVIEW-BRIEF.md`: 3,628 lines, 369,899 bytes, SHA-256 prefix `6E10439925B827E4`. It is byte-identical to the followups copy at `followups\director-scripts-2026-10-18\A2\src\campaigns\F020-F049-authentication\`.
- `01-CORE-ENGINE\campaigns\F020-F049-authentication\REVIEWER-HANDOFF-CHECKLIST.md`: 144 lines, SHA-256 prefix `AF8244D0D7035D49`. This is also identical to the followups copy.
- Note: the two copies of `ASTRA-F020-F049-INDEPENDENT-SECURITY-ASSESSMENT.md` differ. The repo copy has hash prefix `B4846D8A…` and the followups A2 copy has `90166342…`. **Use the repo copy.** Also, the transmittal's stated size (70,299 bytes) does not match the repo file (70,863 bytes). Javed should check which one is the "unmodified" original before relying on it.

**Open governance point for Aditya (not something Claude can decide).** SS183 asked for "one external human security review, commissioned by the Human Principal, with Linux/systemd, polkit/GDBus and transactional-concurrency expertise". Owner decision B3-amended assigns the review to Javed, with no outside sharing. Two things need a recorded owner decision before the verdict can close anything:

- whether Javed's review counts as SS183's "external" review;
- whether Javed is also the second-person check on his own review's adoption.

Javed also merges. This brief does not answer either question.

---

## 1. Scope in plain English

### What the Trusted Controller is for

Today the right to raise JARVIS's autonomy level is a plain Python flag, `AutonomyDial.set_level(..., operator: bool = False)` at `01-CORE-ENGINE\core\autonomy.py:102-103`, which is still present at 87aaf21. Any code running inside the JARVIS process can pass `operator=True` and so grant itself more autonomy.

The Trusted Controller is a proposed separate OS process running under its own account. It would be the only holder of authority-raising state, so that **even a fully compromised, attacker-controlled JARVIS process cannot give itself autonomy**. That includes forging, replaying or racing a grant, or exploiting crash, restart, persistence or concurrency behaviour.

Council chose the architecture at SS157: Option G, an isolated trusted controller service, plus Option B, polkit for dial raises. Two documents describe the design, and both are reproduced inside the brief:

- `G0-implementation-design-controller.md` (brief Part 3) covers the trust boundary, the raise protocol, autonomy/safety DB separation, the handoff publication protocol, residual risk and a test matrix.
- `SS177-package-resolution-report.md` (brief Part 4) **takes precedence over Part 3 wherever they overlap**. It covers the four held mechanisms below, with four isolated-environment experiments.

### The four held mechanisms (checklist lines 39-50)

1. **Peer-to-polkit transport.** The controller authenticates the requester to polkit by the requester's real kernel identity: `SO_PEERPIDFD`, then `polkit_unix_process_new_pidfd`, then a hand-built `GDBusConnection` call with a `GUnixFDList`. The point is to avoid a PID that can be spoofed or reused. *Open:* no end-to-end real `CheckAuthorization` call has been made, and descriptor ownership and cleanup, dead-process pidfd behaviour and cancellation are all unresolved.
2. **Daemon identity and trusted registration.** The controller's own authentication-agent identity with polkit has to hold across restarts, and it must tell a legitimate re-registration apart from an attacker's. *Open:* the `kcmp(2)` approach was proven wrong, and the `pidfd_send_signal` liveness approach is unverified. Treating "systemd `ActiveState` unchanged" as proof that registration is still valid is not proven. Runtime credentials and protected presentation (the interactive prompt) are undecided.
3. **Transaction and attempt lifecycle.** This is the SQLite state machine for an in-flight authorization: create, commit, cancel, expiry, crash recovery, concurrency. *Open:* the "consolidated" algorithm had a schema/column mismatch and an incomplete cleanup after a failed rollback. Generation-CAS does not limit how many attempts can overlap. Cancellation, acknowledgement failure, late callbacks, terminal-state retention and cleanup are not fully specified.
4. **Migration quiescence.** This is proof that a cgroup subtree has no live JARVIS process before cutover. *Open:* the `cgroup.events populated` experiment was flawed twice (observer contamination, then systemd `ExitType=main` teardown). Not yet worked out: discovering legacy consumers, the boundary of the no-subgroup-escape rule, the true recovery-relevant unit set (including `REQUIRES_APPROVAL` at `core\recovery_authorization.py:57`), and an admission barrier against repopulation.

### The findings this resolves

- **F-020** (`FINDINGS.md:131`, Medium, `OPEN`): `AutonomyDial.operator=True` is an unauthenticated boolean, and `permits_planning()` is never called in production, so OBSERVE and PROPOSE behave the same way.
- **F-049** (`FINDINGS.md:191`, Medium, conditional): a compositional chain. F-020's unauthenticated raise, plus F-048's untested A5-cycle-to-recovery seam, plus `core\coordinator.py`'s unauthenticated handoff producer, could reach an under-gated Tier-2 recovery dispatch. Status: `WAITING_FOR_COUNCIL`, with design authorized and implementation not. The G0 design is **HELD under SS183** pending this review.
- **Adjacent, not merged:**
  - **F-050** (`FINDINGS.md:233`): `read_handoff()` consumes any ACTIVE row, whoever wrote it.
  - **F-102** (`FINDINGS.md:285`, High): the `/route` Tier-3 approval accepts a caller-asserted approval, and its status line says *"Include `/route` approval in HP DEC-45 external review scope"*.

  **Owner decision needed:** is F-102 inside Javed's scope? The 2026-09-17 brief does not include it.

### The SS183 scope (verbatim, brief lines 21-39; HANDOVER.md:14526-14528)

1. Select explicit runtime-account and protected-presentation assumptions.
2. Assess the four held mechanisms against SS181 and the residual defects.
3. Return one disposition: (a) a supportable integrated design, (b) a narrower design with explicitly accepted residual risks, or (c) named blockers requiring architectural change.
4. If recommending experiments, specify the candidate, oracle, isolated environment, evidence capture and finite allowance for each one. **Do not run any experiments.**

The scope is explicitly not a sixth general review and not another rewrite loop.

---

## 2. Every referenced file/path mapped to 87aaf21

How to read the flags:

- **OK**: exists and the content is unchanged.
- **MOVED**: exists, but the path or line pin shifted. The current location is given.
- **STALE**: the reference no longer holds, either because the content changed in substance or the claim is now false.
- **PROPOSED**: a design artefact that does not exist and is not supposed to exist yet.
- **HOST**: a deploy-time OS path, not a repo path.

The brief was assembled on 2026-09-17. The repo commit for that date is `8be690c`, and line pins below were compared mechanically between `8be690c` and `87aaf21`.

All code paths gained the `01-CORE-ENGINE\` prefix and all docs moved under `02-DOCUMENTATION\` (layout commit `b409d6d`, 2026-11-26). Every row below is therefore at least MOVED in path terms. The flag column describes the content.

### 2a. Campaign documents and artefacts

| Brief reference | Path at 87aaf21 | Flag |
|---|---|---|
| `campaigns/F020-F049-authentication/` | `01-CORE-ENGINE\campaigns\F020-F049-authentication\` | MOVED (prefix only) |
| `G0-implementation-design-controller.md` | `01-CORE-ENGINE\campaigns\F020-F049-authentication\` | MOVED |
| `SS177-package-resolution-report.md` | same dir | MOVED |
| `G0-design-F020-F049.md` / `campaigns/F020-F049-authentication/G0-design-F020-F049.md` | same dir (357 lines) | MOVED |
| `campaigns/F020-F049-authentication/experiments-SS177/` with `pkg1_fd_transport_experiment.py`, `pkg3_polkit_registration_experiment.py`, `pkg24_sqlite_transaction_experiment.py`, `pkg24_sqlite_forced_busy_commit_experiment.py`, `pkg5_cgroup_quiescence_experiment.sh` and their `.log` files | `01-CORE-ENGINE\campaigns\F020-F049-authentication\experiments-SS177\` (all present) | MOVED |
| `ASTRA-TRANSMITTAL-SUPPLEMENT.md`, `ASTRA-F020-F049-INDEPENDENT-SECURITY-ASSESSMENT.md` (checklist §5) | same dir | MOVED. The size/hash discrepancy is noted in the header. |
| `campaigns/H0-recovery-privilege/` and `.../policy/` | `01-CORE-ENGINE\campaigns\H0-recovery-privilege\policy\` (`50-jarvis-recovery.rules`, `policy.test.cjs`) | MOVED |
| Brief end note (SS186 correction): `campaigns/F020-F049-authentication/` is "entirely untracked in this repository's git history" | It has been tracked since `cf556b8` (2026-10-06), and 16 files are tracked at 87aaf21 | **STALE** |
| ASTRA transmittal "Its own text verifies HEAD as `8be690c…`" | The review base is now 87aaf21 | **STALE base.** HANDOVER.md:20317 already flagged a "stale transmittal HEAD (8be690c)". |

### 2b. Governance documents

| Brief reference | Path at 87aaf21 | Flag |
|---|---|---|
| `HANDOVER.md` (42 refs; sections SS157-SS190) | `02-DOCUMENTATION\04-reports-and-reviews\HANDOVER.md` (20,952 lines). Sections are append-only and still present, e.g. SS183 at line 14526. | MOVED |
| "~14,600-line `HANDOVER.md`" (Part 5) | 20,952 lines now | STALE (cosmetic) |
| `HANDOVER.md:12444` (SS157 prohibition on a JARVIS-supplied endpoint) | Line 12444 is now the `## SS157` heading. The quoted prohibition is inside that section. | MOVED (cite the section, not the line) |
| `HARDWARE_RUNBOOK.md` and `HARDWARE_RUNBOOK.md:73-74` (`chown jarvis:jarvis /srv/jarvis`, `chmod 750`) | `02-DOCUMENTATION\03-governance\HARDWARE_RUNBOOK.md:75-76` | MOVED (content same) |
| `CLAUDE.md` (6 refs: Ubuntu 24.04 target, UNKNOWN status, AUTORECOVER env trust, "PARTIALLY AUTHORIZED — §6 ONLY") | `CLAUDE.md` (repo root, unchanged location). The cited facts still hold. | OK |
| `FINDINGS.md` (F-020/F-049, via checklist) | `02-DOCUMENTATION\04-reports-and-reviews\FINDINGS.md:131, 191` | MOVED |
| `A5_CONTRACT.md:44` (cited in F-049) | `02-DOCUMENTATION\01-contracts\A5_CONTRACT.md` | MOVED (line not re-verified) |

### 2c. Code line pins (`core\...` means `01-CORE-ENGINE\core\...`)

The following files have **unchanged content** between 8be690c and 87aaf21, so every pin in them is valid: `coordinator.py`, `audit_log.py`, `safety.py`. Pins in `autonomy.py` (one line changed, outside the cited ranges), `a5_gate.py`, `decision_ledger.py:128,164` and `objective_selector.py:45` resolve to the same lines.

| Brief pin | Now at | Flag |
|---|---|---|
| `core/autonomy.py:26-32, 78-83, 87-98, 88-98, 96-98, 102-131, 110-131, 116, 133-151, 134, 139` | same lines | OK |
| `core/safety.py:32-35, 88-106, 110-159, 127-139, 176-196, 194-196` | same lines (file unchanged) | OK |
| `core/coordinator.py:88-93, 280, 294, 314-322, 326, 343, 371-413, 416-434, 417-423, 420-423, 437-458` | same lines (file unchanged) | OK |
| `core/audit_log.py:174, 386, 477` | same | OK |
| `core/a5_gate.py:160, 180, 248, 249` | same | OK |
| `core/decision_ledger.py:128, 164`; `core/objective_selector.py:45` | same | OK |
| **`core/bootstrap.py:45-46` (brief §3.1, the foundation of design §3): "Both default to the identical path" `jarvis_safety.db`** | `core\bootstrap.py:48-49`. `autonomy_db` now defaults to **`jarvis_autonomy.db`**, changed by F-088 closure `4fae60e`, 2026-09-25. | **STALE (substantive).** The default-collision premise of §3.1 is gone. A collision now happens only if an operator points both env vars at one file. Javed should judge whether §3's separation rationale still stands as written. |
| `core/bootstrap.py:46` | `:49` (value changed, see above) | **STALE** |
| `core/bootstrap.py:43,45` | `:46,48` | MOVED |
| `bootstrap.py:49-53` (KillSwitch/AutonomyDial construction) | about `:52-56` | MOVED |
| `core/bootstrap.py:60-67` | `:63-70` | MOVED |
| `core/bootstrap.py:102-103` | `:105-106` | MOVED |
| `core/bootstrap.py:139` | `:156` | MOVED |
| Brief line 382: `autonomy_requests` "already lives in" `jarvis_safety.db` | Only true if an operator overrides the env var. The default is now `jarvis_autonomy.db`. | **STALE** |
| **`core/codex_cli_dispatcher.py:234`** (`proc = subprocess.run(` as the example of a child inheriting the `jarvis` UID) | That line no longer exists. Spawning is now `managed_run(...)` / `self.executable.run(...)` at `:244-247`, a bound and verified operator executable (CP-13/F-108, `a20f9a1`, 2026-10-09). | **STALE.** The UID-inheritance claim probably still holds, since nothing re-execs as another user, but Javed must re-verify it against the new spawn boundary. |
| `core/campaign_state.py:27-40` | same | OK |
| `core/campaign_state.py:111` | `__init__` now at `:113` | MOVED |
| `core/campaign_state.py:132-185` (create) | `create()` at `:137` | MOVED (+5) |
| `core/campaign_state.py:151-185` (transition) | `:156-190` | MOVED (+5) |
| `core/campaign_state.py:173-185` (CAS UPDATE) | `:178-190` | MOVED (+5) |
| `core/campaign_state.py:213-225` | `:218-230` | MOVED (+5) |
| `core/continuous_cycle.py:329, 354, 371` | `:330, 355, 372` | MOVED (+1) |
| `core/mission_runner.py:803, 860, 919-958` | `:828, 885, 944-983` | MOVED (+25) |
| `core/planner.py:65-69` (AuthorityEnvelope) | `:67-71` | MOVED |
| `core/planner.py:282, 282-288` (run_planning_cycle) | `:355-361` | MOVED (+73; A2 now has plan_safety + `commit_exclusive`) |
| `core/planner.py:305, 315` (`ledger.commit`) | `:378, 388` | MOVED. Behaviour may have changed with `commit_exclusive()` (4fae60e), so re-check. |
| `core/recovery_executor.py` (unpinned; `ALLOWED_ACTIONS` closed vocabulary) | `core\recovery_executor.py:69`, still `frozenset({"start","stop","restart"})` | OK. The file changed (4fae60e, a20f9a1), but the cited claim holds. |
| `core/recovery_authorization.py` (`REQUIRES_APPROVAL` disposition) | `:57`, still present | OK |
| `core/route_entrypoint.py`, `core/mission_runner.py`, `core/audit_log.py`, `core/continuous_cycle.py`, `core/coordinator.py`, `core/autonomy.py`, `core/campaign_state.py`, `core/bootstrap.py` (unpinned) | `01-CORE-ENGINE\core\...` | MOVED |
| `tests/test_h0.py` | `01-CORE-ENGINE\tests\test_h0.py` | MOVED |
| `core/`, `capabilities/` | `01-CORE-ENGINE\core\`, `01-CORE-ENGINE\capabilities\` | MOVED |

### 2d. Non-repo references (not stale)

- **PROPOSED (do not exist yet, as designed):** `jarvis_controller_state.db`, `jarvis_controller_audit.db`, `/var/lib/jarvis-controller/`, `/srv/jarvis/controller-data/`, `/opt/jarvis-controller/`, `/run/jarvis-controller/ctl.sock`, `jarvis-controller-auth-agent.service`.
- **HOST:** `/etc/jarvis/HALT`, `/srv/jarvis`, `/srv/jarvis/app`, `jarvis.service`, `jarvis_safety.db`, `jarvis_audit.db`, `/proc/...`.
- **Upstream:** `polkit-org/polkit` `NEWS.md` and `polkitbackend/polkitbackendinteractiveauthority.c`. These are external upstream sources, so Javed should verify them against the polkit version on the actual target host.

---

## 3. Review questions for Javed

**Core questions (SS183 items 1-4):**

1. **Runtime-account and protected-presentation assumptions (SS183 item 1).** State explicitly:
   - the controller's account;
   - the authentication agent's account and credentials;
   - who sees and answers the polkit prompt, on what seat or session, and why a compromised `jarvis` cannot drive or spoof it.
2. **Trust boundary.** Can `jarvis` influence any of the controller's executable, config, environment, socket, IPC endpoints, DB files or their parent directories, given `/srv/jarvis` is `jarvis:jarvis 0750` (`HARDWARE_RUNBOOK.md:75-76`)?
3. **Package 1 (transport).** Is `SO_PEERPIDFD`, then `polkit_unix_process_new_pidfd`, then a hand-built `GDBusConnection` call with a `GUnixFDList` correct for the target's kernel (Ubuntu 24.04 LTS) and polkit version? Answer: correct, incorrect, or cannot be verified. Who owns and closes each fd on every failure path? What does polkit do with a dead-process pidfd? How does cancellation travel?
4. **Package 2 (identity and registration).** Is there any working process-identity comparison that closes the restart/re-registration race? Is "unchanged `ActiveState`" ever sufficient evidence of a re-registration? How are outstanding grants invalidated when trust generation changes?
5. **Package 3 (lifecycle).** Is the consolidated transaction algorithm correct once the schema mismatch and the failed-rollback connection-discard branch are fixed? What bounds overlapping in-flight attempts? Is the full state machine complete: cancel, acknowledgement failure, late callback, expiry during execution, terminal retention, cleanup?
6. **Package 4 (quiescence).** Is `cgroup.events populated` a sound recursive-occupancy oracle? What is the real no-subgroup-escape boundary? What is the full recovery-relevant unit set, including `REQUIRES_APPROVAL`? What admission barrier prevents repopulation between the check and cutover?
7. **Races.** Give concrete scenarios for the brief Part 1 §8 list:
   - simultaneous requests;
   - cancel during authorization;
   - expiry during execution;
   - controller restart mid-transaction;
   - JARVIS restart during handoff;
   - duplicates;
   - stale identity;
   - publication before durable authorization, and durable authorization without publication.
8. **Publication and handoff (F-049/F-050).** Does moving `create()`/`transition()` behind the controller actually close the unauthenticated handoff producer that `core\coordinator.py:371-413` documents?
9. **Experiments (SS183 item 4).** If you recommend any, specify the candidate, oracle, isolated environment, evidence capture and a finite allowance for each. **Do not run them.**
10. **Disposition (SS183 item 3).**

**Stale-premise questions raised by this refresh:**

11. **Autonomy/safety DB default.** At 87aaf21 the defaults are separate files (`bootstrap.py:48-49`). Does design §3 (Autonomy/Safety Database Separation) still state the right problem? Or should it now address operator misconfiguration, and `jarvis` write access to both files in the same `jarvis`-owned directory?
12. **New spawn boundary.** With CP-13/F-108's bound operator executable (`codex_cli_dispatcher.py:244-247`), does design §1.2's "compromised child process" row still hold as written?
13. **Code drift since 8be690c.** `planner.py` (+101 lines, `commit_exclusive`), `decision_ledger.py`, `route_entrypoint.py`, `mission_runner.py` and `objective_selector.py` (+207 lines) all changed materially. Does any of that change a claim the design relies on?

**Optional, if Aditya puts it in scope:**

14. **F-102.** The `/route` `FixedApprover` accepts a caller-asserted approval. Is that the same authority-boundary class, and would the controller design cover it?

**Record conflict to resolve before writing the verdict (raised at HANDOVER.md:20317).** SS183 asks for **three** outcomes: integrated design, narrower design with accepted risks, or named blockers. The brief Part 1 and the checklist §7 ask for **four**: NO MATERIAL BLOCKER IDENTIFIED, CORRECTIONS REQUIRED, FUNDAMENTAL DESIGN ISSUE, INSUFFICIENT EVIDENCE.

*Suggestion for Aditya to accept or change (not decided):* Javed states one Part-1 disposition **and** which SS183 outcome it maps to.

---

## 4. Checklist items: still applicable vs obsolete

| Checklist section | Status | Note |
|---|---|---|
| §1 What is reviewed (G0 doc + SS177 report, SS177 authoritative) | **Applicable** | Paths now under `01-CORE-ENGINE\campaigns\F020-F049-authentication\`. |
| §2 Threat model (fully compromised JARVIS process; do not weaken or strengthen it) | **Applicable** | Unchanged. |
| §3 Four held mechanisms (lines 39-50) | **Applicable** | Unchanged. |
| §4 Unresolved questions per package | **Applicable** | Add the stale-premise questions in §3 above (items 11-13). |
| §5 Evidence: brief, HANDOVER SS157-SS190, `experiments-SS177/`, ASTRA supplement | **Applicable, with path updates** | HANDOVER is now in `02-DOCUMENTATION\04-reports-and-reviews\`. The ASTRA copy and size discrepancy needs checking. ASTRA's HEAD is 8be690c, not 87aaf21. |
| §6 Finding format (ID, severity, category, section, scenario, basis, correction, defect type) | **Applicable** | |
| §7 Evidence to provide (authoritative citations; per-mechanism correct / incorrect / cannot verify; nine categories; one disposition) | **Applicable** | Resolve the 3-vs-4 disposition conflict (§3 above). |
| §8 Do not assume (review history is not evidence; distrust "Experimentally observed"; no bypass found is not the same as secure; no implementation authority) | **Applicable** | |
| Brief Part 1 final lines: "Do not modify the repository. Do not contact anyone on behalf of the project." | **Applicable** | Matches the B3 amendment (no external sharing). |
| Header "This document does not select, contact, or commission a reviewer" / "belongs to the Human Principal" | **Obsolete as written** | Owner decision B3-amended has named Javed. "Human Principal" now means Aditya (owner). |
| Brief Part 0/1 framing of an **"external"** reviewer commissioned by the Principal, and the expectation of an outside expert (implicitly needing NDA, quote and transmittal arrangements; see ASTRA transmittal "to the external human reviewer") | **Obsolete / superseded** | B3-amended: Javed reviews, with no outside quotes or outreach. Whether this meets SS183's "external" wording is open (see header). |
| §9 step 1: "reviewer returns findings to the Human Principal in whatever form the Principal and reviewer agree on" | **Applicable, adjusted** | Javed returns the written verdict (see §5) to Aditya. |
| §9 steps 2-3: "findings → Council ruling → corrections → independent verification → Council closure"; "if no reviewer is found, campaign stays held" | **Partly obsolete** | Under the A1/A3 protocol (2026-11-27), Aditya's recorded decision is binding, pending Javed's second-person check, and Council output is advisory input. The no-AI-design-iteration-without-reopening rule still applies. The "no reviewer found" branch is moot now that a reviewer is named. |
| Footer "SS157–SS183 record" vs §5 "SS157 through SS190" | Minor inconsistency | Use SS157-SS190. |

---

## 5. Effort estimate and expected evidence

**Reading load:**

- The brief is 3,628 lines. That is roughly 2,450 lines of G0 design with inline corrections, about 950 lines for the SS177 report plus interface specs, and about 230 lines of instructions and history.
- The ASTRA assessment is 478 lines.
- There are 5 experiment scripts.
- About 15 core modules need checking against the drift noted in §2c.
- Primary-source checks are needed for polkit (≥124 pidfd API, agent registration), GLib/GDBus fd-list ownership, `SO_PEERPIDFD` / `pidfd_send_signal(2)`, cgroup v2 `cgroup.events`, systemd `ExitType` / `KillMode`, and SQLite locking and WAL/rollback semantics.

**Realistic estimate (one reviewer, read-only, no experiments):**

| Activity | Days |
|---|---|
| Read the brief, threat model, SS183 and the four packages | 2-3 |
| Primary-source verification for packages 1-2 (polkit, GDBus, pidfd) | 2-3 |
| Packages 3-4 (SQLite lifecycle, cgroup/systemd quiescence) | 2-3 |
| Race scenarios, publication/handoff (F-049/F-050), stale-premise items 11-13 | 1-2 |
| Writing the verdict | 1-2 |
| **Total** | **8-13 working days** |

If polkit, GDBus or cgroup internals are new to Javed, add 3-5 days. **INSUFFICIENT EVIDENCE is a legitimate and honest outcome:** several claims, such as end-to-end `CheckAuthorization` and quiescence, cannot be settled without runtime experiments, which are not authorized. Adding F-102 adds about 1-2 days.

**Evidence Javed should produce:** one written verdict file, dated and naming base commit 87aaf21. It should contain:

1. Reviewer name, date, base commit and the documents read, with their hashes.
2. The SS183 item 1 assumptions Javed selected (runtime accounts, protected presentation).
3. For each of the four mechanisms: **technically correct**, **technically incorrect**, or **cannot currently be verified**, with authoritative citations (man pages, upstream source or docs, with versions).
4. Findings in the checklist §6 format: ID, severity, category, section, concrete scenario, basis, required correction, and defect type.
5. A response to stale-premise items 11-13, and to item 14 if it is in scope.
6. Any recommended experiments, specified per SS183 item 4 and not run.
7. **Exactly one disposition**, mapped to SS183's three outcomes per the conflict note in §3.
8. A statement that nothing was implemented, run, installed or shared externally.

The verdict then goes to Aditya for a recorded owner decision. It does not unlock implementation by itself, and F-020/F-049 stay OPEN until that decision is made.

---
## Annexes added 2026-11-28 per Council ruling COUNCIL-batchD-javed-review-inputs-r1 (G-3)

### Annex A: disposition format (B1-b)
Report ONE factual verdict and ONE SS183 disposition:
| Your factual verdict | SS183 disposition |
|---|---|
| NO MATERIAL BLOCKER IDENTIFIED | (a) if the integrated design is supportable; (b) if only a bounded design is supportable and Aditya explicitly accepts its residual risks |
| CORRECTIONS REQUIRED | (b) only if the bounded design meets that standard on its own; (c) if a named correction needs architectural change; otherwise HOLD pending the corrections |
| FUNDAMENTAL DESIGN ISSUE | (c), naming the blocked security property and the architectural change needed |
| INSUFFICIENT EVIDENCE | HOLD pending named evidence; (c) only if a separate architectural blocker warrants it |
State the basis and the evidence that would change the disposition. Experiment proposals stay unexecuted.

### Annex B: F-102 interface question (B1-c)
Read-only question: do the Trusted Controller's security claims depend on authenticated `/route` Tier-3 consent (F-102, High: the approval channel accepts a caller-asserted approval; `core/route_entrypoint.py` approval path), and does the proposed boundary cover that consent? Record the dependency and any limit it puts on the controller's claim. If it materially undermines the claim, it affects the B1 disposition. The full F-102 assessment stays under DEC-45.

### Annex C: ASTRA attachment pin (B1-d)
Authoritative historical attachment: `ASTRA-F020-F049-INDEPENDENT-SECURITY-ASSESSMENT.md` blob at commit **cf556b8**, 70,299 bytes. Use the 87aaf21 copy only for current paths. Address ASTRA-03 and ASTRA-10 explicitly (SS190 requests).
| Copy | Bytes | SHA-256 |
|---|---:|---|
| Historical cf556b8 blob (= LF-normalised A2 copy) | 70,299 | 93d0ac016067af6d1187ac552e16e929790348ca1d4c8e3d05871e6751731aab |
| A2 copy on disk (CRLF) | 70,777 | 901663424c01c44d7f66f1d57cc5ecb0f718777fbb6d9da49dec718efa870a5d |
| 87aaf21 committed blob | 70,385 | bf11448c0083b0b2e04ff4d0f6ed90ad267339e6cc88146377adffdf11bbb0e8 |
| 87aaf21 checkout on disk | 70,863 | b4846d8a9a353f73db9a32f6322de31643d6fa7046bdaf72bbd3d5a7d9ba2f45 |
The 87aaf21 copy differs from the historical one only in line endings and the HANDOVER.md/FINDINGS.md links changed in 7f122ca.

### Annex D: commissioning and recusal (B1-a)
Before the formal review: Aditya records the SS183 substitution (Javed as the commissioned human reviewer) and its bounds. You accept, record your relevant expertise (Linux/systemd, polkit/GDBus, transactional concurrency), and disclose any role in designing or drafting the reviewed work. You deliver the verdict to Aditya; Aditya decides adoption, with "Second-person check: recused (Javed, report author)".
