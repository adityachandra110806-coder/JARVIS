# Questions for Javed (Council C1 ruling: design review failed; questions go to Javed before another revision). Not a decision.

Prepared 2026-11-28 by Claude (coding aid) for Javed's B3 review. Nothing in this file decides anything. Aditya decides; Javed reviews and merges. No code was changed, run, or deployed to prepare it.

- **Baseline:** master `87aaf210d8147754fe2a121dc50ddfecc4f6c7c1`. All `file:line` references below were re-checked at this commit. Paths are relative to `01-CORE-ENGINE/` unless they start with `02-DOCUMENTATION/`.
- **Why this file exists:** Council ruling C1 (2026-11-28, under owner decision G-3), condition 5: *"If the design fails review or cannot establish its authority boundary, send the unresolved questions to Javed under B3 before another revision."* The design failed review. Both conditions apply.
- **Inputs:**
  - Ruling: `followups/codex-2026-11/COUNCIL-batchC-c1-pr16-r1/RESULT.md`, section C1, lines 1-21
  - Design: `followups/wave1-2026-11-28/F132-MODEL5-DESIGN-r1-DRAFT.md`
  - Review (verdict FAIL): `followups/wave1-2026-11-28/F132-MODEL5-REVIEW-r1.md`
  - Model comparison: `followups/wave1-2026-11-28/C1-F132-RESCOPE-MODELS-DRAFT.md` (rev2)

---

## 1. The problem in plain words

### F-132 (High, open)

JARVIS can restart, stop or start a systemd service as a "recovery" step. Before it acts, it takes a **claim** on that service so that only one recovery can run on it at a time. The claim has a time limit (a **lease**).

The bug is that JARVIS can lose the claim and then act anyway. There are two ways this happens.

1. **The sweep.** The background reconciliation sweep treats any claim older than the grace period (90 seconds) as crashed. It marks the claim finished and releases the reservation: `infrastructure/persistent_guards.py:548-577`. It cannot tell a crashed caller from a slow one.
2. **Takeover.** A new caller can take over a reservation as soon as its lease time has passed. It does not wait for the sweep: `infrastructure/guards.py:94-112`. The SQL `ON CONFLICT ... WHERE lease_expires_at <= updated_at` swaps in the new owner.

In both cases the original caller is not told. It goes on to the dispatch line, `core/mission_runner.py:1398-1403`, and calls the recovery executor, which runs `systemctl <action> -- <service>` (`core/recovery_executor.py:151-166`). It only finds out it lost the claim afterwards, in `end_attempt()`, called from the `finally` block at `mission_runner.py:1430-1456`. By then the restart has been sent.

The only check right before dispatch is the F-108 release check, `core/f108_supervision.py:171-183`. It looks at the F-108 attempt row and a wall-clock deadline. It never looks at the recovery claim.

**Result:** two callers can each send a restart for the same service. An independent reproduction showed the stale caller reaching a fake dispatcher after a successor had been admitted. A duplicate restart on a real host has **not** been shown. Council B61-2 requires a claim-bound fence at every point where a recovery takes effect.

### F-134 (Medium, open; Javed's second-person check pending)

The idempotency ledger stops the same step from running twice. For a step it has already seen, it uses the `side_effect_free` flag **stored on the old row**, not the flag in the current plan: `core/idempotency.py:431-435`. If the stored flag is `true`, an `IN_FLIGHT` row, or a `FAILED` row under the attempt limit, comes back as `RUN` with no ownership check (`idempotency.py:443-461`).

The flag is not part of the hashed step payload (`core/mission_runner.py:582-589` lists `step_id, action, description, service, write_paths, args`). So changing the plan's flag to `false` still lands on the same old row. An old service row stored as "safe to repeat" can therefore send a restart again. The ledger also has no service column, so you cannot tell which old rows were service actions from the row alone.

Status: Medium and open on `origin/docs/f134-owner-ruling` at `90ef598`, and "Proposed Medium" at candidate ref `c9c8c42`. The reproduction used a fake dispatcher and synthesized admission.

### Model 5: what Council approved for design (design only)

Model 5 is a **separate, privileged executor service**: one small trusted process per host, running as its own OS user (`jarvis-recovery-exec`). It is the **only** principal allowed to tell systemd to start, stop or restart a covered unit. The `jarvis` user's direct polkit grant (F-046, `campaigns/H0-recovery-privilege/policy/50-jarvis-recovery.rules:2-10`) would be withdrawn.

For each unit the executor holds:

- an OS file lock;
- a database storing the claim, reservation, generation number, F-108 release, and a durable **"about to send" marker**.

Every writer has to go through that one lock: the sweep, takeover, cleanup, F-108 revocation, and manual clearance. The send sequence is:

1. Under the lock, write the marker and the one budget debit together.
2. Check the clock one last time.
3. Send exactly one D-Bus `StartUnit`, `StopUnit` or `RestartUnit` call.

If the process dies, the marker stays and keeps the unit blocked until there is evidence of what happened. `/route` still waits for the result (it stays synchronous). If the wait times out, it returns "uncertain" with a status handle and never resends.

F-134 is handled by a fail-closed **cutover**: snapshot the old stores, map old rows to units using the historical payload hash, and quarantine every unresolved service row and unit. Service recovery stays disabled until all of that is verified.

Council approved this **for one detailed design and an independent review only**. Implementation, deployment and finding closure each need separate authorization. B2 (the SS183 scope review) and A2 (whether the overnight r5-r7 material can count as evidence) are still pending.

---

## 2. What the independent review found

Review `R-f132-model5-review-r1`, verdict **FAIL**. Plain-word version of each item follows. Section names refer to `F132-MODEL5-DESIGN-r1-DRAFT.md`.

### CONFIRMED

**C1.1: A late send after the clock check (needs a separate F-108 ruling).**
The design's last clock check (§1 step 4, "Final admission and send") happens inside the executor process, just before it sends to systemd. Nothing stops the process from pausing after that check, for scheduling, swapping or a debugger. During the pause the F-108 deadline or the claim lease can expire. The process then wakes up and sends anyway.

- The lock and marker block a successor, but they do not stop that original late send.
- The design's own test A2 explicitly allows "at most one original call reaches PID 1", even after the deadline.
- systemd's `StartUnit`, `StopUnit` and `RestartUnit` take only a unit name and a job mode. There is no way to pass "refuse this if it arrives after time T" or a claim token.

So the design moves the F-108 cutoff:

- **Today:** the deadline is checked in the worker, immediately before dispatch (`core/f108_supervision.py:181-183`, called at `core/mission_runner.py:1400-1402`).
- **Design:** "the executor admitted it before the deadline", with the actual systemd acceptance possibly later.

C1 says any change to F-108's release contract needs a **separate Council ruling** (`COUNCIL-batchC-c1-pr16-r1/RESULT.md:19`). If the rule must be "systemd accepted it before the deadline", Model 5 cannot meet it with stock systemd. The design says this itself (draft §1, "F-108 ruling required").

**C1.5: The old sweep units are not in the touch set.**
The design adds new `jarvis-recovery-sweep.service` and `.timer` files. It never says what happens to the existing `jarvis-reconciliation-sweep.service` and `.timer`, which are defined at `02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md:356-419` and enabled at `:423`.

- That old service runs as `User=jarvis` with write access to `/srv/jarvis/data` (`HARDWARE_RUNBOOK.md:365, 384`).
- It runs `core/reconciliation_sweep.py:124-170`, which releases reservations in the **old** stores.
- Its timer has `OnBootSec=2min` (`HARDWARE_RUNBOOK.md:414`), so a reboot re-arms it automatically.

The cutover and rollback plans have to name both old units and say when each may run.

(The review also confirmed the design does list `mission_runner.py` and `route_entrypoint.py` as separate protected scopes, plus the F-108, policy and storage changes.)

**Confirmed in the design's favour: the five r7 failure classes.** The review checked each one against the pinned source and found that each has a Model 5 rule and an acceptance test (E1, O1-O4, L1/L2, E2, V2/V3). The supporting source is:

| r7 failure class | Source at the baseline |
|---|---|
| Base-guard fallback | `mission_runner.py:1651-1660`; `persistent_guards.py:283-286, 369-372` |
| Legacy flag replay | `idempotency.py:431-461`; `mission_runner.py:582-589` |
| Stale settlement | `idempotency.py:307-339` |
| Later denial masks an earlier effect | `audit_log.py:514-516` ("deny" wins in `reconstruct()`), consumed by `f108_launcher.py:103-106` |

These are **not** open questions. They are listed so you know what passed.

### SUSPECTED

**C1.2 / C1.4: Maintenance can start while a unit's result is still unknown.**
The design lets administrators do maintenance under a "recorded service maintenance fence" (draft §2, last paragraph; writer table, last row). Before maintenance it closes new admissions and drains lock holders. It never requires proof that a **marked** attempt is finished. Picture this:

1. The sender dies.
2. systemd still has its job queued or running.
3. Maintenance starts.

Draining lock holders does not cancel a systemd job. Tests E2 and V2 do not exercise maintenance entry in that state.

**C1.2 / C1.4: An alternate caller misreads `dispatched=true`.**
The continuous-cycle driver (A5 §6, not activated) calls `supervise()` at `core/continuous_cycle.py:439`. It stops on `status == "uncertain"` or on `escalated` with an attempt ID (`:441-449`), stops if `dispatched` is falsy (`:450-459`), and otherwise moves on to the next step (`:460`).

Model 5 redefines `dispatched=true` to mean "systemd accepted the job". That can be true even when the job then **failed**, or when settlement and bookkeeping are incomplete. Under the redefinition, the cycle would advance past a failed or unsettled restart. The design has no caller contract for this and no test proving the cycle stops.

**C1.3 / C1.4: Old budget events can be counted twice after a re-snapshot.**
On the live path the design charges one debit, keyed by attempt ID. The **old** budget store, however, is just a list of `{ts, service}` pairs with no attempt ID (`core/persistent_recovery_authorizer.py:166, 201-203, 235`). The design keys imports by source snapshot.

Suppose an import is interrupted and a new snapshot is taken. If both staged imports are counted, the same historical events appear twice and eat budget slots that were never used. The design does not say whether publication picks exactly one staged import or how overlap is reconciled. Test L2 does not cover this transition.

---

## 3. Questions for Javed

Each question lists options and what each answer changes in the next design revision (r2). "Council" means a separate Council ruling, which needs Aditya's delegation as before. Please answer in writing and cite source or evidence for each answer, as the C1 rev2 draft asks (`C1-F132-RESCOPE-MODELS-DRAFT.md:80`).

### Q1. Is "the executor admitted it before the deadline" an acceptable F-108 cutoff? (C1.1)

- **(a) Yes, the executor's local admission point is the cutoff.** One late systemd acceptance after the deadline is allowed, provided a marker exists and blocks everything else. A route can return `uncertain` before the job reaches systemd.
  - *Changes:* r2 keeps §1 as written and writes the new F-108 release contract out as a separate document for Council. `core/f108_supervision.py`, `f108_launcher.py` and `f108_worker.py` stay in the touch set. Test A2 stays as written.
  - **Still needs the separate Council ruling** C1 requires before implementation.
- **(b) Yes, but with a bound.** For example, the executor refuses to send if more than N ms have passed since the final clock check (re-checked after the send call returns), and any overrun is recorded as an incident.
  - *Changes:* r2 adds a measured bound and an overrun record. Linux test V3 must measure the check-to-send gap. A Council ruling is still needed, because the cutoff still sits before PID 1.
- **(c) No, the cutoff must be systemd (PID 1) accepting the job.**
  - *Changes:* Model 5 cannot meet this with stock systemd (the review confirmed it). r2 cannot proceed as Model 5. The blocker goes back to Council, which could reopen the C1 model choice: for example Model 4 (external supervision, retiring JARVIS mutation), or Model 1 (a claim-aware target), which has the same problem unless a custom target exists. Service recovery stays disabled.
- **(d) Defer.** Keep service recovery disabled. r2 fixes only C1.2-C1.5, and Q1 goes to Council first.
  - *Changes:* the next revision is partial, and F-132 stays open with recovery off.

### Q2. In what order should Council and r2 run?

- **(a)** Council rules on the F-108 contract (Q1) first, and r2 follows.
- **(b)** r2 is written now with both branches ((a) and (c) of Q1) spelled out, and Council picks.
- **(c)** Council's ruling and r2's review happen together.

*Changes:* (a) avoids wasted revision work. (b) and (c) are faster but risk a redo.

### Q3. What happens to the existing `jarvis-reconciliation-sweep.service` and `.timer`? (C1.5)

The relevant source is `HARDWARE_RUNBOOK.md:356-423, 767-768`. Options:

- **(a) Stop, disable and mask both before cutover step 1.** Remove them at enablement. Rollback leaves them masked, because the old stores must not be swept once the new authority exists.
- **(b) Retire them and repoint.** Change `ExecStart` to a new sweep that talks to the executor. The new `jarvis-recovery-sweep.*` units are then dropped from the design.
- **(c) Keep them running read-only (heartbeat only) until enablement.** This needs a code change to `core/reconciliation_sweep.py` so it never calls `reservation_store.release()` (`infrastructure/persistent_guards.py:577`).
- **(d)** Something else you specify.

*Changes:*

- r2's touch set and `MODEL-5-RUNBOOK.md` must name these units in cutover, rollback and roll-forward.
- `HARDWARE_RUNBOOK.md` Stage 9b (and its Stage 15 start lines 767-768) needs a matching edit.
- (c) adds `reconciliation_sweep.py` behaviour to the protected scope.
- **Also please confirm:** has any real host installed these units yet? If none has, the cutover only needs to cover the runbook, not a live host.

### Q4. What must be true before administrator maintenance can start? (C1.2)

- **(a) Strict.** No maintenance on a unit while it holds a marker without proven quiescence (systemd job terminal, or a fenced reboot).
  - *Changes:* r2 adds this prerequisite. Maintenance on a stuck unit may wait indefinitely, which matches the Council dissent at `RESULT.md:19`.
- **(b) Unit-scoped.** Maintenance may proceed on the host, but every unit with an unresolved marker stays quarantined and is excluded from maintenance actions.
  - *Changes:* r2 adds per-unit exclusion and tests it in E2/V2.
- **(c) Reboot as the only general fence.** Host-wide maintenance requires a recorded, fenced reboot first. The historical effect stays "unknown", but quiescence is established.
  - *Changes:* r2 makes reboot the documented route, and V2 must exercise it.
- **(d)** Administrators are outside the boundary, and the design documents the risk only.
  - *Changes:* the gap is accepted, and Council would need to accept the risk.

In every case, tell us **who** may declare maintenance and what they must record.

### Q5. Which callers besides `/route` count, and what must `dispatched` mean to them? (C1.4)

Callers found at the baseline:

- `core/continuous_cycle.py:439` (A5 §6, not activated);
- `core/f108_worker.py:79` (wraps `run_one_step`);
- `capabilities/demo_harness.py:122` and `capabilities/memory_documents_integration_harness.py:97, 142`, which construct `MissionRunner` directly. The demo harness injects no recovery dispatcher, so its service steps are refused today (CR-3).

Options:

- **(a) Keep `dispatched` with its current meaning and add new fields.** Add, for example, `manager_accepted` and `settled`. Callers advance only on a definitive success (bound job result plus completed settlement).
  - *Changes:* r2 adds a caller contract and a test that `continuous_cycle` stops on accepted-but-failed and accepted-but-unsettled.
- **(b) Redefine `dispatched` as the design proposes and fix each caller.**
  - *Changes:* `continuous_cycle.py` joins the touch set, and any other governed caller must be listed.
- **(c) Exclude service steps from every non-`/route` caller** (refuse at construction).
  - *Changes:* r2 adds a refusal plus test E1 coverage for each caller.

Please also say whether the capabilities harnesses are in or out of scope.

### Q6. How are old budget events imported when a snapshot is replaced? (C1.3)

- **(a) Exactly one staged import is published.** A replacement snapshot throws away all earlier staging, and its own events are the only ones imported.
  - *Changes:* r2 states this, and L2 tests interrupt-then-replace.
- **(b) Merge with de-duplication by `(ts, service)`.**
  - *Changes:* this is simple, but it could merge two genuinely separate events with identical timestamps, which undercounts. r2 must justify it.
- **(c) Take the larger count per service per active window, never the sum.**
  - *Changes:* this is conservative against double counting but is a new rule to test.
- **(d) Over-count deliberately (fail-closed).** Counting twice only blocks recoveries, so it is accepted until the window expires.
  - *Changes:* this is the simplest. r2 records it as an accepted availability cost.

### Q7. Does any real deployed ledger or audit data exist that needs migrating?

The design's §3 cutover assumes old ledger, claim, reservation, F-108 and budget stores exist on a host. Project records describe the system as not deployed.

- **(a) No deployed host exists.** The cutover becomes "start empty, with recovery disabled until enablement".
  - *Changes:* r2 can shrink §3 to a rule for future rollbacks and roll-forwards, which cuts a lot of complexity. F-134 is still fixed in code (refuse service-bearing `side_effect_free: true` at validation and at claim).
- **(b) A host or test host exists with data.**
  - *Changes:* r2 must keep the full §3. Please name which stores are complete enough to classify rows, which units must stay disabled, and where historical plans live (design question 3).

### Q8. What evidence proves an ambiguous send is finished, and who are the two approvers?

The design (§4, "Clearance") requires quiescence evidence and, for manual repair, an authenticated operator plus an independent second approval.

- **(a)** The two approvers are Aditya and Javed. The evidence is the systemd job's terminal state, or a fenced reboot record.
- **(b)** Name other people or roles.
- **(c)** Manual repair is not allowed. A unit with an ambiguous send stays quarantined until a fenced reboot.

*Changes:* r2 names the approvers, the exact evidence each must sign (receipt digest, evidence hashes, requested disposition), and the admin socket's identity checks. Under (c), r2 removes manual repair.

### Q9. What about the surfaces where a later "deny" hides an earlier restart?

`AuditLog.reconstruct()` returns `DENIED` if any authorization row for that correlation ID is "deny" (`core/audit_log.py:514-516`). F-108's terminal check consumes it (`core/f108_launcher.py:103-106`).

- **(a)** Model 5 gives every service attempt its own correlation ID, and each consumer is moved to the attempt receipt. The frozen `audit_log.py` is left untouched.
  - *Changes:* r2 lists every consumer, and test O4 fails if any still masks.
- **(b)** Request a bounded DEC-13 reopening to change `reconstruct()`.
  - *Changes:* a separate ruling is needed, and `audit_log.py` joins the touch set.
- **(c)** Accept masking for historical shared-ID rows only, and report them as "uncertain".
  - *Changes:* r2 documents a known limitation.

### Q10. Is exclusive control of each pilot unit established, and what F-108 containment evidence is required?

The design says (§2) that the pilot unit `jarvis-recovery-demo.service` is admitted only after a dependency and path proof. It also says (§5) that the baseline Linux containment verifier is a placeholder.

- **(a)** Javed accepts the design's proof list: trigger units, reverse dependencies, `Exec*` paths, polkit, sudo, groups and bus access. This is checked on a disposable Linux host before enablement.
- **(b)** Javed adds items.
- **(c)** The pilot stays at the demo unit only, and no real service is admitted in this campaign.

*Changes:* the E2/V1 scope, and when definitive F-108 success can be reported.

### Q11. Does the proposed touch set satisfy B2 (SS183), and does anything need its own ruling?

The design's touch set is in draft §5. Its scopes are:

- **Protected:** `core/mission_runner.py`, and `core/route_entrypoint.py` (Council-controlled).
- **F-108 files:** `f108_supervision.py`, `f108_launcher.py`, `f108_worker.py`.
- **Ledger, guard and sweep files:** `idempotency.py`, `persistent_recovery_authorizer.py`, `guards.py`, `persistent_guards.py`, `reconciliation_sweep.py`.
- **Host policy:** the polkit rules, plus new host units.
- **New files:** `privileged_recovery_service.py` and `recovery_cutover.py`, with new state under `/var/lib/jarvis-recovery/`, outside `JARVIS_DATA`. For that reason `security/protected_state_registry.py` is not touched.

Options:

- **(a)** B2 can proceed on this set plus the Q3, Q5 and Q9 additions.
- **(b)** Split it: the F-108 change, host policy and protected files each go through separate scope reviews.
- **(c)** The overlap with SS183/SS190-held work blocks it.

*Changes:* how r2 is packaged and how many Council rulings it needs before implementation.

---

## 4. Evidence Javed may want before answering

1. **The pinned source** at `87aaf21`, for the lines cited in §1 and §2 (`git -C <repo> show 87aaf21:<path>`). All were re-checked for this file.
2. **For Q1: a timing measurement on a disposable Linux host.** Pause the executor between the final clock check and the D-Bus send, then record when PID 1 actually accepts the job relative to the F-108 deadline. This is the design's A2 case on real systemd. None has been run, and this needs separate authorization.
3. **For Q1: the systemd Manager API reference** confirming that `StartUnit`, `StopUnit` and `RestartUnit` take only `(name, mode)`: https://www.freedesktop.org/software/systemd/man/253/org.freedesktop.systemd1.html (Manager Object).
4. **For Q3 and Q7:** whether any host has run `HARDWARE_RUNBOOK.md` Stage 9b or later, and an inventory of any `/srv/jarvis/data/*.db` files that exist anywhere.
5. **For Q5:** a hermetic test showing what `continuous_cycle` does today when `supervise()` returns `dispatched: true` with a failed job. Writing this test is a code change, so it needs approval first.
6. **For Q6:** a sample of the current budget store payload (`{"events": [{"ts", "service"}]}`, from `persistent_recovery_authorizer.py:166`) from any existing data, to see whether timestamp collisions are realistic.
7. **The F-134 owner record** on `origin/docs/f134-owner-ruling` at `90ef598` (`02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:317`), plus its scratch reproduction (`followups/CANDIDATE-REPRODUCTIONS-2026-10-21.md`), which uses a fake dispatcher.
8. **The previous failing review** (r7: `followups/sol-wave-2026-10-03/R-f132-fence-design-r7c-b7eebc8/RESULT.md`) and the model comparison review (`followups/codex-2026-11/R-c1-f132-rescope-review-r1/RESULT.md`), for context on why earlier fence designs failed.
9. **For Q10:** an effective-policy dump (polkit rules, sudoers, group memberships, bus policy) from the target host or a disposable copy.

Still pending and unaffected by this file: B2 (SS183 touch set), A2 (r5-r7 evidence use), disposable Linux validation, and Javed's second-person checks on C1 and F-134.
