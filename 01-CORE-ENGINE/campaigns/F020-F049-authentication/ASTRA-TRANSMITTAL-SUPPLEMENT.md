# Astra Independent AI Assessment — Transmittal Supplement

**Purpose of this file**: a short, scannable transmittal note attaching the existing
`ASTRA-F020-F049-INDEPENDENT-SECURITY-ASSESSMENT.md` (unchanged) to the external human
security reviewer's package as supplemental input. Prepared per Council ruling SS190
(`HANDOVER.md`), which authorized *exactly this and nothing else* on the AI side:

> **Yes — one strictly administrative handoff supplement is permissible; no technical
> iteration is authorized.** Council permits attaching the existing Astra report
> unchanged plus a short transmittal identifying SS183, the 11 finding IDs, their
> recorded status, and working-tree provenance. No new assessment, replacement
> mechanism, experimental plan, finding correction, or revised design belongs in that
> supplement.

**This file introduces no new technical claims, analysis, findings, or design content of
its own.** It does not select, contact, or commission a reviewer. It does not close
F-049, does not lift the SS183 hold, and does not substitute for the required external
human security review.

---

## 1. What this supplement is

An addition to the existing external-review package (`EXTERNAL-SECURITY-REVIEW-BRIEF.md`,
`REVIEWER-HANDOFF-CHECKLIST.md`) — not a replacement for either. It exists because a
separate, operator-commissioned AI security assessment (Astra/`gpt-6-astra`) was produced
*after* the brief and checklist were assembled, and Council ruled (SS190) that its
findings should reach the eventual human reviewer as supplemental input, clearly labeled
as AI-generated and non-substituting.

## 2. Governing context

- **SS183** (`HANDOVER.md`) is the ruling that put F-020/F-049 on hold pending exactly
  one external human security review, and is what this whole package exists to serve.
- **SS189** (`HANDOVER.md`) recorded the Astra assessment's completion and its 11
  findings.
- **SS190** (`HANDOVER.md`) is the ruling that authorized this transmittal specifically,
  reconfirmed SS183 is otherwise unaffected, and foreclosed any AI-side technical
  iteration beyond this one packaging step.

## 3. The attached artifact

`ASTRA-F020-F049-INDEPENDENT-SECURITY-ASSESSMENT.md` (this directory) — 478 lines,
70,299 bytes, unmodified since its own completion. Its own text verifies HEAD as
`8be690c81ad82e563988a2201d04fffee4741d0d`, matching this transmittal's provenance below.
Read it in full; this supplement does not restate its analysis, only its finding ledger.

## 4. The 11 findings — exact severity/disposition, reproduced from `HANDOVER.md` SS189 (not re-derived)

| ID | Severity | Disposition | Status relative to prior (SS152–188) record |
|---|---|---|---|
| ASTRA-01 | High | UNVERIFIED (U1) | Reconfirms already-known gap (peer-to-polkit transport never exercised end-to-end) |
| ASTRA-02 | High | UNVERIFIED (U2) | Reconfirms already-known gap (no instance-bound daemon identity/registration lifecycle) |
| ASTRA-03 | High | **FAIL** | **Newly surfaced by Astra** — a polkit policy permitted by the design's own stated conditions (non-retained YES) can authorize a raise without fresh human approval; not identified anywhere in SS152–188. Recorded as Astra's finding, not independently adjudicated. |
| ASTRA-04 | Medium | FAIL (source-level); UNVERIFIED (U4) full handler | Reconfirms/sharpens an already-known gap — the "authoritative" Phase 2 transaction example is broken as written (missing parameter, schema/column mismatch) |
| ASTRA-05 | Medium | FAIL (cleanup contract); UNVERIFIED (U4) ultimate effect | Reconfirms/sharpens an already-known gap — non-busy rollback failure doesn't discard the connection |
| ASTRA-06 | Medium | UNVERIFIED (U5/U10) | Reconfirms already-known gap (incomplete attempt cancellation/disconnect/resource-lifetime handling) |
| ASTRA-07 | High | UNVERIFIED (U6/U8) | Reconfirms already-known gap (no demonstrated migration admission/recovery barrier) |
| ASTRA-08 | Medium | **FAIL** (inventory completeness); UNVERIFIED (U6) boundary enforcement | Reconfirms/sharpens an already-known gap — recovery allowlist omits legitimate human-approved targets outside `JARVIS_AUTORECOVER_SERVICES` |
| ASTRA-09 | Low | **FAIL** (experiment sufficiency); UNVERIFIED (U6) valid demonstration | Independently reconfirms the exact defect class SS179/SS183 already found in the cgroup experiments (observer contamination / `ExitType=main` teardown) |
| ASTRA-10 | Medium | **FAIL** | **Explicit architectural disagreement raised by Astra**, not previously recorded in SS152–188: disputes the main design document's own claim (D:1193-1230, 1862) that the in-process `MissionRunner` gate remains an independent execution-safety backstop under full process compromise. Recorded as Astra's disagreement with the design text; not resolved here. |
| ASTRA-11 | Medium | FAIL (stronger provenance property) — explicitly scoped residual | Astra itself labels this "an already-known scoped residual, not a newly discovered violation of selected (iii-a)" — recorded as such, not as a new finding |

No Critical severity assigned to anything. None of the FAIL results is an executed
exploit — all are source-level/documentary analysis; no experiment, test, or privileged
operation was run for the Astra assessment.

**For the human reviewer specifically**: ASTRA-03 and ASTRA-10 are the two items with no
prior counterpart anywhere in this campaign's SS152–188 record — they warrant explicit
disposition in the reviewer's own findings, not just acknowledgment. The remaining nine
reconfirm or sharpen gaps already named in `EXTERNAL-SECURITY-REVIEW-BRIEF.md` /
`REVIEWER-HANDOFF-CHECKLIST.md` and can be treated as corroborating evidence for those.

## 5. Astra's own stated limitations (preserved, not paraphrased away)

Static/documentary analysis only; ran no project code; did not inspect a deployed Linux
controller host; prior experimental output (from the SS177/SS178 experiments) is
historical and was not independently re-authenticated by this assessment; script
inspection can invalidate a claimed oracle but cannot certify a recorded run occurred
exactly as described; HEAD alone cannot reproduce untracked campaign documents.

## 6. Astra's own governance-limitation statement (quoted verbatim)

> "This assessment is an AI-generated technical assessment. It is not the required
> SS183 external human security review. It does not authorize implementation, does not
> close F-049, does not override Council, and does not substitute for independent human
> review."

## 7. Working-tree / provenance record for this transmittal

- HEAD at time of writing: `8be690c81ad82e563988a2201d04fffee4741d0d`
- `HANDOVER.md`, `FINDINGS.md`: modified, uncommitted (per SS185's ruling — the
  tool-permission block on splitting the six-findings commit from `HANDOVER.md`'s
  append-only history, unchanged since).
- `campaigns/F020-F049-authentication/` (this directory, including this file and the
  attached Astra report): untracked.
- No production code, tests, policy files, or JARVIS state were touched in producing
  this transmittal.

## 8. What this supplement does NOT do

- Does not authorize implementation, deployment, or any host/policy change.
- Does not close F-049 or any of the 11 Astra findings.
- Does not substitute for, narrow, or discharge the SS183-required external human
  security review.
- Does not add any technical analysis beyond what `ASTRA-F020-F049-INDEPENDENT-SECURITY-ASSESSMENT.md`
  and `HANDOVER.md` SS189 already state.

---

*This transmittal was assembled by reproducing content already present in
`ASTRA-F020-F049-INDEPENDENT-SECURITY-ASSESSMENT.md` and `HANDOVER.md`'s SS183/SS189/SS190
record. No new technical or architectural content was introduced. No AI has attempted the
external human review this campaign requires.*
