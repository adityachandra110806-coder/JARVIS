# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-001-DEC-1

> Archived by a governance-repair operation on 2026-09-03, after a
> forensic reconstruction (same session continuity) found this
> decision existed only as non-durable session-scratchpad evidence and
> a HANDOVER.md quotation. This archival operation preserves the
> recovered decision text; it does not constitute a new Council
> decision and does not independently establish the authenticity or
> independence of the original Council process. See PROVENANCE below.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-001-DEC-1
- **Subject**: Decision D implementation-authorization readiness (RecoveryGuard / RecoveryAuthorizer legs, gap dispositions)
- **Disposition**: NOT ready for implementation authorization (Option B) — G-STRUCT-1 OPEN; G-LOCKED-RESET and G-CAS-CAPACITY ACCEPTED_RESIDUAL_RISK
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: Decision D (both legs) — RecoveryGuard and RecoveryAuthorizer/BlastRadius gap dispositions and implementation-authorization readiness
- **Evidence references**: RecoveryAuthorizer/BlastRadius design-review history; RecoveryGuard `G0-design-v3.md` and its independent review (per the request packet this decision responded to)
- **Implementation authorization stated**: NO — implementation explicitly not authorized by this decision
- **Conditions**: RecoveryGuard must specify a bounded recovery mechanism for the cross-store crash window and receive independent adversarial review before Decision D returns for implementation authorization
- **Residual-risk dispositions stated**: G-LOCKED-RESET ACCEPTED_RESIDUAL_RISK; G-CAS-CAPACITY ACCEPTED_RESIDUAL_RISK; G-STRUCT-1 OPEN (explicitly NOT accepted as residual)

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_1_final.txt` (Tier 2 — original session evidence).
No Tier 1 artifact (a dedicated, separately-authenticated Council
output file distinct from this session's own scratch capture) exists.
This is the strongest surviving representation.

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-001-DEC-1
DECISION: B — Decision D is not ready for implementation authorization. RecoveryGuard requires further design and independent review addressing G-STRUCT-1; no further pre-authorization work is required for G-LOCKED-RESET or G-CAS-CAPACITY as currently characterized.
GAP_DISPOSITIONS:
  G-STRUCT-1: OPEN — A crash can create persistent denial state across two authorities with neither an atomic boundary nor reconciliation. Although conservative with respect to wrongful permission, an indefinite operational lockout conflicts materially with the campaign's unattended continuous-operation purpose and is not acceptable as an unbounded residual.
  G-LOCKED-RESET: ACCEPTED_RESIDUAL_RISK — Independent testing established that the reset flag is not safety-authoritative: the durable reservation store independently enforces the relevant exclusion. The defect should remain documented, but the evidence does not justify blocking implementation authorization on it.
  G-CAS-CAPACITY: ACCEPTED_RESIDUAL_RISK — Retry exhaustion is bounded, propagates into the existing generic error handler, and produces a clean refusal rather than wrongful permission or process failure. This is a characterized conservative-direction availability risk.
RATIONALE: RecoveryAuthorizer/BlastRadius has sufficient design-level closure: its safety-relevant gaps were repeatedly tested, Gap B is closed on both write and decision-read paths, and its remaining Gap E is disclosed as conservative-direction-only. RecoveryGuard's latest review credibly confirms closure of the three earlier severe defects and adequately characterizes G-LOCKED-RESET and G-CAS-CAPACITY. Review-round count alone is not a blocking criterion. G-STRUCT-1 is different in kind, however: it admits a crash-created, persistent inconsistency with no recovery path. Safe denial is necessary but not sufficient for a component intended to support unattended continuous operation. Because Decision D seeks authorization for both legs together, this remaining open gap prevents implementation authorization now.
AUTHORITY_BASIS: The campaign Authority Matrix assigns Council accountability and responsibility for both gap acceptance and implementation authorization. This decision dispositions the submitted gaps and preserves the established boundary that design review does not itself authorize production changes.
DISSENT: None. The only material uncertainty is the eventual remediation mechanism for G-STRUCT-1; that is an engineering-design question and does not alter its present OPEN disposition.
CONDITIONS: Before Decision D returns for implementation authorization, RecoveryGuard must specify a bounded recovery mechanism for the cross-store crash window—such as an atomic boundary, compensating transaction, or deterministic reconciliation—and receive an independent adversarial review that tests crashes at each inter-store boundary and re-runs the previously successful lease-release, durable-counter, stale-read, and contention scenarios. No production implementation is authorized by this decision.
ISSUED_AT: 2026-09-02T22:27:20+05:30
```

## Cross-check against HANDOVER.md's prior quotation (§53.4)

HANDOVER §53.4 quotes an abridged/paraphrased version of this same
decision (shorter gap-disposition rationale text, same substantive
DECISION/gap dispositions, same ISSUED_AT `2026-09-02T22:27:20+05:30`).
**No substantive conflict** — HANDOVER's version reads as a condensed
paraphrase of the fuller original text above, not a different
decision. The original text above (from the scratchpad, Tier 2) is
archived here in full as the strongest recovered representation;
HANDOVER's shorter quotation is not.

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT. The governing
charter was, per this campaign's own contemporaneous record
(HANDOVER §53.1), "supplied as chat text, not a file" and its
SHA-256 (`43583fa1a331af359148e3592898bef3b55fd44b510053a9fd24a0449f39e15a`)
is an assertion about transcribed text, not a verification against a
durable, committed charter artifact. This decision's own text does not
restate a charter version/hash field. No charter file exists in this
repository at any commit.

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_1_final.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this archival)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2), not reconstructed from HANDOVER alone.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER. This decision was requested and interpreted by the same Claude continuity that authored the evidence packet it responded to. No mechanism external to that continuity can attest that the decision text above was generated by a genuinely independent governance process rather than a compliant tool invocation.
- **DURABILITY**: RETROACTIVELY ARCHIVED — NOT DURABLE AT ORIGINAL DECISION TIME. This record was committed to the repository during a governance-repair operation on 2026-09-03, well after `ISSUED_AT`. Its prior existence rested solely on a non-versioned session-local file and a HANDOVER.md narrative quotation.
- **ORIGINAL_DECISION_DATE**: 2026-09-02T22:27:20+05:30 (per `ISSUED_AT` above)
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION. This archival closes the durability defect only.
