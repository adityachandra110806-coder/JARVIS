# B2 draft decision — SS183 scope for F-132 recovery fencing

**DRAFT — not in force. No decision is made by this file.**

**Repository baseline** `87aaf21` (five-section layout). The r7 design and its review were pinned to `b7eebc8`.

## 1. Decision

For Aditya to decide: classify the claim-bound recovery fence described by the r7 touch set and conditions below as outside the SS183 Trusted Controller hold and SS190 item 4. The hold continues to cover the G0 Trusted Controller campaign (F-020/F-049) and all four held mechanisms. B2 concerns the boundary of that hold. The disposition of F-132 and any future design round belongs to C1. [`HANDOVER.md` SS183](../02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md#L14526-L14621), [`HANDOVER.md` SS190 item 4](../02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md#L15157-L15168)

## 2. Basis

- SS183 holds the G0 campaign pending a bounded external human security review. SS190 reaffirms the hold and rules out a primitive-only implementation or subset design under another title. F-132 is recorded separately as High, REPRODUCED with a fake recovery dispatcher, and OPEN. The register records no demonstrated live duplicate side effect. The proposed scope is local recovery ownership and dispatch fencing. The controller's Package 4 admission barrier and Mig3/Mig3b migration quiescence mechanisms remain held. `02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md:14572–14587,14595–14621,15120–15132,15157–15168`; `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:314`; `01-CORE-ENGINE/campaigns/F020-F049-authentication/G0-implementation-design-controller.md:1983–1984`; r7 `DESIGN.md:32–40,155–158,210–218`; r7 review `RESULT.md:27,31`.
- Historical B61-2 records the remedy route as a reviewed claim-bound fence that accounts for the check/effect race against reconciliation. Historical B62-3 records the design as under review and grants no implementation authority. `COUNCIL-B61/RESULT.md:13–17`; `COUNCIL-B62/RESULT.md:15–17`.

**r7 FAILED review.** The verdict applies to the artifact whose SHA-256 is `650f25ba28d3236761ef4041faf856d609754bdec2c46149ee3813fe23e2cec2`. The r5 and r6 reviews also returned FAIL. r5/r6 review `RESULT.md:1`; r7 review `RESULT.md:1,35`.

| Required fix from the r7 review | Blocking issue |
| --- | --- |
| Persistent guard (`RESULT.md:5`) | The design must specify `PersistentRecoveryGuard` with both stores attached and define refusal for base-guard and missing-store fallbacks. V32 already calls for these refusals. `DESIGN.md:124–126,257,298`. |
| Administrative clearance (`RESULT.md:7`) | The proposed predicates can accept `not_run` for a durably returned effect. Allowed outcomes, approver routes and accounting repair must agree with the phase, digest, ledger state and prior dispositions. Keep quarantine when the evidence is insufficient. `DESIGN.md:167–190`. |
| Legacy ledger rows (`RESULT.md:9`) | An existing ledger row can retain `side_effect_free: true` even when the incoming step declares false. A future proposal must handle existing uncertain service rows, including old idle reservations, and extend V35. `DESIGN.md:124–125,144,260`. |
| Refusal and bookkeeping (`RESULT.md:11`) | Distinguish proven marker refusal from an unknown database commit outcome. Define superseded-generation reports, `STALE_LEASE_IGNORED`, and failure to append `bookkeeping_incomplete`, preserving quarantine and accurate effect attribution. `DESIGN.md:80–96,128–142,259`. |
| Dispatcher and audit claims (`RESULT.md:13,25`) | Define and test an enforceable production dispatcher check that accounts for subclasses and the test opt-in. Treat 120 seconds as the accepted timeout setting. Lock hold can be unbounded. `AuditLog.reconstruct()` can still report `DENIED` after an effect, which blocks a broad attribution guarantee unless a scoped runner remedy is established. Editing AuditLog requires a separate DEC-13 reopening. `DESIGN.md:146–153,192–208`. |

## 3. Conditions

1. Limit the proposed touch set to these five paths. r7 `DESIGN.md:210–218`.

   | Path at `87aaf21` | Proposed r7 work |
   | --- | --- |
   | `01-CORE-ENGINE/infrastructure/guards.py` | Reservation schema migration, conditional transitions, disposition table and lock probe helper. |
   | `01-CORE-ENGINE/infrastructure/persistent_guards.py` | Claim credential, renewal, fenced wrapper, reconciliation and administrative clear operation. |
   | `01-CORE-ENGINE/core/mission_runner.py` | Fenced service dispatch, runner outcome handling, side-effect-free refusal, dispatcher and guard checks, and test opt-in. |
   | `01-CORE-ENGINE/core/reconciliation_sweep.py` | Quarantine, lock probe, blocked status, paging hooks and reservation-row scan. |
   | `01-CORE-ENGINE/tests/test_f132_recovery_fence.py` | One new focused test file. The checks are prospective. |

   **Changed since the 2026-10-20 draft**

   | File scope | r4 / October draft | r7 |
   | --- | --- | --- |
   | Additions or removals | Four source files and a generic allowance for new tests. r4 itself named `tests/test_f132_recovery_fence.py`. | Zero file additions or removals relative to r4. The allowance now names the single test file under `01-CORE-ENGINE/tests/`. |
   | Explicit exclusions | Executor, controller mechanisms and DEC-13 modules were excluded by the October draft. | The executor is read-only. The route entry point is expressly outside the touch set. Neither appeared as a proposed edit in r4. |

   r4 `DESIGN.md:85–87`; r7 `DESIGN.md:210–218`.

2. Keep the fence limited to current claim ownership at the synchronous service dispatch boundary. The r7 proposal uses exact credentials, reservation markers and serialization with reconciliation. It uses lease expiry or the pre-effect window for owned idle rows and the 90-second grace for never-leased claims. Marked rows stay closed to new admissions except via the defined transitions. A busy or unavailable reservation store fails closed. The lock probe provides diagnostics and each admission and entry still requires its own lock attempt. r7 `DESIGN.md:32–49,63–119`.
3. Keep `01-CORE-ENGINE/core/recovery_executor.py` read-only for type and timeout inspection. Exclude `01-CORE-ENGINE/core/route_entrypoint.py`, ledger source `01-CORE-ENGINE/core/idempotency.py`, and the DEC-13 modules `01-CORE-ENGINE/core/safety.py`, `01-CORE-ENGINE/core/autonomy.py` and `01-CORE-ENGINE/core/audit_log.py`. Any required expansion goes back to Aditya for an explicit scope decision. Frozen edits also require B6/DEC-13 disposition. r7 `DESIGN.md:121–153,192–218`; r7 review `RESULT.md:9–13,31`.
4. Limit quarantine clearance to human attestations and the proposed database operation. If quiescence is unestablished, the service remains quarantined. Response clocks trigger escalation and review. Clearance requires the evidence and approvers specified by a design that resolves the review blocker on durable effect evidence. Keep the Trusted Controller, its Package 4 admission barrier and Mig3/Mig3b outside this work, including automated inspection of systemd jobs, units, cgroups, processes or children for clearance. If work crosses a held boundary, stop and return to Aditya. r7 `DESIGN.md:155–190,218`; r7 review `RESULT.md:7,27,31`; `02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md:15157–15168`.

## 4. What this does NOT authorize

B2 is a scope ruling only. Even if approved, it does not approve r7 or any design, a further design round, implementation, experiments (including on a real host), a commit, or a merge. Closing F-132 requires separate disposition. Any future proposal needs independent technical review on its actual base, with the five r7 blockers addressed. r7's verification plan is prospective. r7 `DESIGN.md:220–263`; r7 review `RESULT.md:1–13,31,37`.

| Related decision | Interaction |
| --- | --- |
| B1 / SS183 | The choice to continue deferral or commission the external Trusted Controller review remains with B1. |
| C1 / F-132 | F-132 is parked after r7. C1 covers whether to authorize r8, choose a different approach, engage a human reviewer or keep it parked. |
| B6 / DEC-13 | Reopening the frozen modules requires a separate decision. The review's audit attribution blocker does not reopen AuditLog. |
| CAND-03 | The review extends the concern to existing ledger rows with the persisted flag. Candidate disposition and any remediation authority are separate. |

`JARVIS-OPEN-DECISIONS-2026-11-27.md:33–38,50,55`; r7 review `RESULT.md:9–13,21–25`.

## 5. Retrospective

The October draft proposed a separate retrospective disposition for r1–r4. Leave it open. A prospective scope ruling supplies no retrospective ratification of those rounds or the overnight r5–r7 work. A2 tracks ratification or re-review of the overnight outputs. Historical authorization for r5–r7 is **UNVERIFIED**. `JARVIS-OPEN-DECISIONS-2026-11-27.md:14`; 2026-10-20 draft §5.

## 6. Where recorded

This working draft is `_prep/DRAFT-DECISION-SS183-F132-SCOPE-r7-2026-11-28.md`. B2 and its later explicit disposition belong in `C:\Users\DELL\Downloads\JARVIS-OPEN-DECISIONS-2026-11-27.md` and Claude's memory under the current A6/A7 arrangement while the archive location is deferred. A later change to a recorded decision takes a new linked record. `JARVIS-OPEN-DECISIONS-2026-11-27.md:15,18,23,34`.

Aditya explicitly states **APPROVE / REJECT / DEFER / EDIT** and the exact scope. Record his decision using `Decided by: Aditya (owner) <date>. Second-person check: pending (Javed)`. Javed's acceptance of the role is recorded as pending. Council, Claude, Codex and other AI tools are coding aids only. Claude may record Aditya's explicit chat decision under A3a. Repository changes go through branches and pull requests. Javed reviews and merges pull requests into master under A1/A4. `JARVIS-OPEN-DECISIONS-2026-11-27.md:13–16,23`.

Local source paths for the shorthand citations above are relative to `C:\Users\DELL\Downloads\jarvis-audit-2026-09-25\followups\`.

- r7 design: `codex-free-2026-10-20/W-f132-fence-design-r7-CLAUDE-DRAFT/DESIGN.md`
- r4 design: `sol-wave-2026-10-03/W-f132-fence-design-r4/DESIGN.md`
- r5, r6 and r7 reviews: `sol-wave-2026-10-03/R-f132-fence-design-r5c-b7eebc8/RESULT.md`, `sol-wave-2026-10-03/R-f132-fence-design-r6c-b7eebc8/RESULT.md`, `sol-wave-2026-10-03/R-f132-fence-design-r7c-b7eebc8/RESULT.md`
- Historical B61/B62 records: `sol-wave-2026-10-03/COUNCIL-B61/RESULT.md`, `sol-wave-2026-10-03/COUNCIL-B62/RESULT.md`
- 2026-10-20 draft: `HP-DECISION-SS183-F132-SCOPE-2026-10-20.md`

---

### Approval block

| Field | Entry |
| --- | --- |
| Decision | |
| Exact scope or edits | |
| Decided by / date | |
| Second-person check | |
