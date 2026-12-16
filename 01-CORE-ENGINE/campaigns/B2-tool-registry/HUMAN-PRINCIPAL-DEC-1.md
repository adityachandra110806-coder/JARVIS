# Human Principal Decision Record — B2-TOOL-REGISTRY-HP-DEC-1

> Authored 2026-09-08, in direct response to a Fablefy adversarial-review
> FAIL finding on the B-2 Option D implementation diff: the diff itself
> was assessed as correct and well-tested, but no durable, git-tracked
> record existed selecting "Option D" as the authorized design, contrary
> to this repository's own established practice (every prior CR/A5
> implementation cycle in `.campaign/decisions/` begins from a recorded
> decision). This record closes that specific gap. It is authored by the
> Director (Claude), not by Council or Fablefy — unlike the
> `.campaign/decisions/CR-NNN-DEC-1.md` series, which record genuine
> Council (separate-model) rulings, **this decision was made by the
> Human Principal directly, in conversation**, and this record's sole
> purpose is to durably preserve that instruction with exact, verifiable
> provenance. See PROVENANCE below for how to independently re-verify
> every quotation in this file.
>
> **Naming note**: this record was originally filed as `CR-DEC-1.md`,
> which a Fablefy adversarial review (2026-09-08) flagged as close
> enough to the `.campaign/decisions/CR-NNN-DEC-1.md` Council-ruling
> filename pattern that a reader scanning filenames alone could
> mistake this for a genuine Council ruling. Renamed to
> `HUMAN-PRINCIPAL-DEC-1.md` and `DECISION_ID` updated to
> `B2-TOOL-REGISTRY-HP-DEC-1` in response, to keep the filename itself,
> not just the body text, unambiguous about who made this decision.

## Structured summary (derived from the original quotations below; the quotations, not this summary, are authoritative)

- **DECISION_ID**: B2-TOOL-REGISTRY-HP-DEC-1
- **Subject**: NOT_DONE_YET.md finding B-2 ("no Tool/Agent Registry") — design-option selection
- **Decision-maker**: Human Principal, directly (not Council; no Council ruling ever selected an option — the Council rulings obtained during this campaign, e.g. `B2-D-7C38` and `B2-R39-7D4C`, both explicitly presupposed an option had already been chosen and ruled only on file-scope/pipeline-sequencing questions)
- **Disposition**: Option D authorized — a shared, frozen registry (`core/tool_registry.py`) consulted inside `core/mission_runner.py`'s `validate_step()` function, the dispatcher-agnostic chokepoint both `LocalDispatcher` and `CodexCliDispatcher` pass through — superseding Options A, B, and C from `campaigns/B2-tool-registry/G0-design.md` §4-5
- **Scope of this authorization**: design-option selection only. It does not itself authorize implementation completeness, correctness, or merge — those remain separately gated by the standard implementation → independent verification → independent adversarial review → merge-authorization cycle, exactly as `campaigns/B2-tool-registry/G0-design.md`'s own §7 ("Non-goals of this document") already stated.
- **Evidence basis**: three direct quotations from this Claude Code session's own persisted transcript, none from Council, none inferred or reconstructed from memory — see ORIGINAL_DECISION_ARTIFACTS below.

## ORIGINAL_DECISION_ARTIFACTS

All three quotations below are recovered verbatim, by direct grep/read, from this session's own transcript file:
`C:\Users\<user>\.claude\projects\C--Users-<user>-Downloads-jarvis-h0\33e31484-a5f3-4301-9b63-e09cfdd8a2b2.jsonl`
(a Claude Code session transcript — a real, persisted file on this machine, but not itself part of this git repository; see DURABILITY below for why that matters and how this record resolves it, following the same treatment as the `.campaign/decisions/CR-001-DEC-1.md`-series precedent for session-scratchpad evidence).

### Artifact 1 — initial selection instruction

Transcript line 6130, `"type":"user"`, `"origin":{"kind":"human"}`, `"promptSource":"typed"`, `"timestamp":"2026-09-08T16:56:32.628Z"`:

```
❯ do B-2
```

This was typed in direct response to a Director-presented menu (a prior Council ruling, `CR35-A9D4`, had established that the calling system must present a status menu rather than self-select a workstream). "B-2" was item 2 on that menu (Tool/Agent Registry).

### Artifact 2 — option preference, embedded in a longer free-text answer

Transcript line 6142, `"type":"user"`, `"timestamp":"2026-09-08T17:05:24.921Z"` — a `tool_result` answering an `AskUserQuestion` prompt whose actual question text was *"Which B-2 (Tool/Agent Registry) design option should be implemented?"* (with options A/B/C/D presented). The Human Principal's answer began "Yes." (responding to an earlier, separate offer to share the fuller roadmap backlog) and then, within a much longer message covering 20 backlog sections and a restatement of the Executive/Worker/Reviewer/Council/Human-Principal workflow, contained this line verbatim:

```
B-2 — Tool/Agent Registry, currently leaning Option D.
```

**Honest characterization**: "currently leaning" is tentative language, not an unambiguous selection, and it was not a direct answer to the four presented options (the reply's structure did not select one of the four `AskUserQuestion` options at all — it answered a different, adjacent question about the fuller backlog). Fablefy's FAIL finding on the implementation diff was, more fundamentally, that no durable git-tracked record of *any* kind existed selecting an option — not specifically a finding about how Artifact 2's phrasing should be parsed. Read narrowly for Artifact 2 alone, though, the same underlying problem holds: tentative phrasing embedded in an unrelated answer would not have been a sound record even if one had been written down at the time. Artifact 3 closes both the broader gap (no record existed) and the narrower one (the closest thing to a record was ambiguous).

### Artifact 3 — explicit confirmation

Transcript line 6730, `"type":"user"`, `"timestamp":"2026-09-08T18:13:01.785Z"` — a `tool_result` answering a Director-issued `AskUserQuestion` asked specifically to close the Artifact-2 ambiguity, after Fablefy's FAIL finding was disclosed to the Human Principal and the Human Principal replied "yes, proceed that way" to the proposal to draft this record. The question asked:

```
Confirming for the durable decision record: is Option D (registry
consulted at core/mission_runner.py's validate_step() chokepoint) the
authorized design for B-2, superseding Options A/B/C?
```

The recorded answer:

```
Yes, Option D is authorized (Recommended)
```

This is the artifact that converts Artifact 2's tentative "currently leaning" into an unambiguous, direct, contemporaneous authorization.

**Disclosed limitation**: the "Yes, Option D is authorized" option was itself labeled `(Recommended)` by the same Director asking the question — a mild self-referential nudge, flagged by a subsequent Fablefy review of this record (2026-09-08) as worth disclosing even though it does not invalidate the result. The alternative ("No, reconsider the option") was presented with equal prominence and would have been equally actionable had it been selected; the Human Principal's selection of "Yes" is unambiguous either way. Recorded here for full transparency rather than omitted.

## Cross-check against prior Council rulings

Two Council rulings obtained earlier in this campaign are consistent with, but do not themselves constitute, this decision:

- `B2-D-7C38` (session scratchpad, `council_question_37.txt`/ruling log) — ruled that CR-015's `core/mission_runner.py` file restriction was scoped to that campaign only and does not bind B-2, authorizing an attempt at Option D's implementation specifically *because* Option D had already been named by the Human Principal as the design being pursued. It did not itself select Option D — it presupposed the selection and ruled only on file-scope eligibility.
- `B2-R39-7D4C` — ruled that Fablefy review of the already-implemented diff could proceed in parallel with an unrelated, separately disclosed `capabilities/reflection.py` finding. It explicitly noted: *"I did not inspect files, execute tests, verify prior calls, or independently authenticate the claimed delegation"* — it is a sequencing ruling, not a design-authorization ruling, and does not substitute for this record.

No Council ruling at any point in this campaign purports to select Option D over A/B/C. That selection is, and has only ever been, the Human Principal's, per Artifacts 1-3 above.

## CHARTER_VALIDATION

Not applicable in the same sense as the `.campaign/decisions/` CR-series (which validates against an A5-campaign Council charter). This record documents a direct Human Principal instruction, which requires no charter delegation to be authoritative — the Human Principal is the root of authority in this repository's own governance model (see the workflow restatement quoted in full within Artifact 2's transcript entry, itself Human-Principal-authored: *"You = Human Principal / ultimate authority... You remain the final authority outside any explicitly delegated Council boundary"*).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACTS**: this session's own Claude Code transcript, `33e31484-a5f3-4301-9b63-e09cfdd8a2b2.jsonl`, lines 6130, 6142, and 6730 — independently re-verifiable by any party with access to that file via direct grep for the quoted strings.
- **DURABLE_REPOSITORY_RECORD**: this file.
- **PROVENANCE_STATUS**: Recovered directly from the primary session transcript (not a scratchpad reconstruction, not a HANDOVER.md paraphrase) by the same continuity that is a party to the conversation being quoted.
- **INDEPENDENCE_STATUS**: N/A for Artifacts 1 and 3 — these are direct, typed/UI-mediated Human Principal input, not a model-generated ruling requiring independence assessment. Artifact 2 is likewise direct Human Principal input; its INDEPENDENCE_STATUS concern is not "was this genuinely independent of Claude" but "was this phrasing unambiguous" — addressed explicitly above and resolved by Artifact 3.
- **DURABILITY**: The underlying transcript file is a real, persisted, machine-local file, but is not part of this git repository and is not itself version-controlled. This record commits its exact content into the repository, following the same "convert non-versioned session evidence into a durable, committed record" pattern established by `.campaign/decisions/CR-001-DEC-1.md` through `CR-022-DEC-1.md`.
- **ORIGINAL_DECISION_DATE**: 2026-09-08T16:56:32.628Z (Artifact 1) through 2026-09-08T18:13:01.785Z (Artifact 3).
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated).
- **AUTHENTICITY**: Each quotation can be independently re-verified by any party with filesystem access to the cited transcript path and line numbers, cross-checked against the exact strings reproduced above.
