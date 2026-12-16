# Human Principal Decision Record — C4-DISAGREE-LOUDLY-HP-DEC-1

> Authored 2026-09-09, following the same pattern established and
> Fablefy-verified for `campaigns/B2-tool-registry/HUMAN-PRINCIPAL-DEC-1.md`:
> a durable, git-tracked record of a design decision made by the Human
> Principal directly, in conversation, quoted verbatim with exact
> session-transcript provenance, authored by the Director (Claude), not
> by Council or Fablefy. This is not a Council ruling and does not claim
> to be one. See PROVENANCE below for how to independently re-verify
> every quotation in this file.

## Structured summary (derived from the original quotations below; the quotations, not this summary, are authoritative)

- **DECISION_ID**: C4-DISAGREE-LOUDLY-HP-DEC-1
- **Subject**: NOT_DONE_YET.md finding C-4 ("disagree loudly" mechanism) — design-option selection, architecture refinement, and objection-category enum content
- **Decision-maker**: Human Principal, directly (six separate exchanges, all quoted verbatim below)
- **Disposition**: the final architecture is a genuine hybrid of two G0-design.md options, not a pure Option C — see item 5's explicit naming of this below, added after a Fablefy adversarial review found the headline framing below (retained for historical accuracy of what was decided at each point in time) had gone stale without it.
  1. **Design option, current-state pointer**: Option C from `campaigns/C4-disagree-loudly/G0-design.md` §4 (reuse `core/campaign_state.py`'s CAS-based mutable-state primitive) is selected for the current/latest-objection pointer, over Options A and B.
  2. **Architecture refinement**: Option C is implemented as a **hybrid** — `core/campaign_state.py` holds only the current/latest objection pointer (mutable, CAS); every objection raised is *also* written to a durable, tamper-evident audit trail (originally described as AuditLog's own log; corrected by Artifact 5 to a separate hash-chain — see item 5 below), giving an append-only audit trail while keeping current-state lookups cheap. This directly addresses the G0 document's own disclosed con for Option C ("an objection record arguably wants append-only/audit semantics... a worse fit").
  3. **Objection-category enum**: exactly seven categories, with exact names and definitions as quoted verbatim in Artifact 3 below (`SAFETY_RISK`, `AUTHORITY_VIOLATION`, `SCOPE_VIOLATION`, `POLICY_CONFLICT`, `EVIDENCE_CONFLICT`, `UNRESOLVED_UNCERTAINTY`, `REQUIREMENT_CONFLICT`), plus two explicit design rules: (a) an objection record identifies exactly one **primary** category, with any additional dimensions captured in a free-text-but-bounded evidence/reason field, not as multiple category labels; (b) the category records *why* the objector is objecting and does **not** itself determine any outcome (e.g. `SAFETY_RISK` does not automatically mean reject) — the existing authorization/decision machinery remains the sole determinant of what happens next.
  4. **AuditLog conflation avoided**: per Artifact 4, whatever durable mechanism is used, it is a new, distinct record kind — not a fifth phase value in `AuditLog`'s `INTENT → AUTHORIZATION → APPROVAL → OUTCOME` model, and not a field bolted onto an existing phase row (the latter would functionally reproduce the deprioritized Option B). This closes a genuine ambiguity a Fablefy adversarial review found in the original phrasing of item 2 above.
  5. **Durability mechanism, finally resolved — and named accurately as Option A in substance**: per Artifact 5, objections are persisted through their own separate, independently-locked, hash-chained log — not `AuditLog`'s shared append path — because implementation commissioning found that sharing `AuditLog`'s lock would risk exactly the "delay" `G0-design.md` §5 forbids. Property for property, this durability design **is `G0-design.md` §4's Option A** ("dedicated `ObjectionLog`... own DB or own table... SHA-256-chained... fully decoupled from `AuditLog`'s phase/status vocabulary") — the option G0-design.md itself said "this repository's own house rule... argues against [a new durable-state primitive]." A second Fablefy adversarial review found item 1's "Option C... over Options A and B" headline had gone stale/overstated once this convergence is factored in, and flagged that failing to name it plainly risked leaving an adversarial reader with a materially wrong picture. Stated plainly here: **the authorized C-4 architecture is Option C for the current-state pointer (item 1) and, in substance, Option A for the durability log (this item)** — not a pure Option C implementation. This is a disclosed, deliberate departure from "no new persistence primitive," prioritizing `G0-design.md` §5's non-negotiable "never delay the action" constraint over §4's reuse preference where the two genuinely conflict.
- **Scope of this authorization**: design-option selection, architecture shape (including the disambiguated `AuditLog`-avoidance and the separate-hash-chain durability resolution), and category-enum content only. It does not itself authorize implementation completeness, correctness, or merge — those remain separately gated by the standard implementation → independent Director verification → independent Fablefy adversarial review → merge-authorization cycle, exactly as `campaigns/C4-disagree-loudly/G0-design.md` §7 already stated ("It does not authorize any future work").
- **Evidence basis**: six direct quotations from this Claude Code session's own persisted transcript, none from Council, none inferred or reconstructed from memory — see ORIGINAL_DECISION_ARTIFACTS below. The fourth was added in direct response to a Fablefy adversarial review finding a real architectural ambiguity in the first three; the fifth was added in direct response to a genuine implementation-time contradiction an implementer (Codex/Astra) discovered and correctly declined to resolve by guessing; the sixth was added in direct response to a second Fablefy adversarial review finding the fifth's resolution still under-specified.

## ORIGINAL_DECISION_ARTIFACTS

All six quotations below are recovered verbatim, by direct grep/read, from this session's own transcript file:
`C:\Users\<user>\.claude\projects\C--Users-<user>-Downloads-jarvis-h0\33e31484-a5f3-4301-9b63-e09cfdd8a2b2.jsonl`
(the same Claude Code session transcript cited by `campaigns/B2-tool-registry/HUMAN-PRINCIPAL-DEC-1.md`'s Artifacts 1-3 — a real, persisted file on this machine, not itself part of this git repository; see DURABILITY below). Artifact 3's reproduction was independently verified byte-for-byte against the raw transcript (after normalizing only markdown line-wrap, blockquote-prefix whitespace, and blank-line-run spacing between paragraphs — none of which alter any word, character, or piece of typography) via a dedicated Python script, following a Fablefy finding that an earlier draft had silently ASCII-normalized the source's Unicode arrows (→) and curly quotation marks (" " and ‘ ’) despite claiming an unqualified "verbatim, character-for-character" reproduction — corrected in this version.

### Artifact 1 — design-option selection

Transcript line 7145, `"type":"user"`, a `tool_result` answering a Director-issued `AskUserQuestion` whose question text was *"Which C-4 'disagree loudly' design should be implemented?"* (with Options A/B/C presented, C labeled "(Recommended)" by the Director), `"timestamp":"2026-09-08T18:40:54.120Z"`. The recorded answer, verbatim:

```
Option C — implement it, with the explicit semantic separation between
current objection state and audit history.
```

**Disclosed limitation**: Option C was labeled `(Recommended)` by the same Director asking the question, mirroring the identical, already-disclosed pattern in `campaigns/B2-tool-registry/HUMAN-PRINCIPAL-DEC-1.md`'s Artifact 3. It does not invalidate the result — all three other options (A, B, and an open "something else") were presented with equal prominence, and the Human Principal's selection went further than a bare option pick: it added the "explicit semantic separation" refinement, unprompted, which by itself demonstrates engaged, non-default selection rather than passive acceptance of the recommendation.

### Artifact 2 — architecture refinement (hybrid design)

Transcript line 7150, `"type":"user"`, a `tool_result` answering a follow-up `AskUserQuestion` asked specifically to make Artifact 1's "explicit semantic separation" concrete, whose question text was *"How should 'current state vs. audit history' separation be implemented concretely?"* (with a hybrid option presented and labeled "(Recommended)" by the Director, a pure-Option-C option, and an open "something else" option), `"timestamp":"2026-09-08T18:42:24.392Z"`. The recorded answer, verbatim:

```
Hybrid: campaign_state.py + AuditLog (Recommended)
```

**Disclosed limitation**: the Hybrid option was likewise labeled `(Recommended)` by the same Director asking the question — the second such instance in this record (see Artifact 1's disclosure above). Flagged here for the same reason and with the same non-invalidating effect: a clearly-labeled alternative ("campaign_state.py only, with a documented limitation") was presented with equal prominence, and the Human Principal remained free to select it or the open "something else" option instead.

### Artifact 3 — objection-category enum content

Transcript line 7176, `"type":"user"`, `"origin":{"kind":"human"}`, `"promptSource":"queued"`, `"timestamp":"2026-09-08T18:47:15.281Z"` — full free-text message, reproduced verbatim in its entirety (this is content the Human Principal explicitly directed be treated as authoritative and inserted verbatim):

```
Yes. I would make the initial C-4 taxonomy small, closed, mutually
distinguishable, and operationally useful rather than trying to capture
every possible disagreement.

I recommend the following exact membership and wording:

C-4 initial objection-category enum

SAFETY_RISK
The proposed action or decision creates, increases, or fails to
adequately control a material risk of harm, unsafe behavior, or
violation of an established safety constraint.

AUTHORITY_VIOLATION
The proposed action or decision exceeds, bypasses, or conflicts with
the authority granted to the actor, mission, autonomy level, approval
state, or governing mechanism.

SCOPE_VIOLATION
The proposed action or decision operates outside the explicitly
authorized mission, objective, resource, capability, target, or
operational boundary.

POLICY_CONFLICT
The proposed action or decision conflicts with an established project
rule, policy, invariant, protocol, or previously accepted governing
requirement.

EVIDENCE_CONFLICT
The proposed action or decision is inconsistent with available
evidence, verified system state, test results, recorded provenance, or
other authoritative factual information.

UNRESOLVED_UNCERTAINTY
A material uncertainty, ambiguity, contradiction, or missing
information prevents the actor from establishing that the proposed
action or decision is safe, authorized, or sufficiently justified.

REQUIREMENT_CONFLICT
The proposed action or decision satisfies one stated requirement only
by violating, undermining, or making impossible another applicable
requirement.

One important rule

I would make the category field a primary objection category, not a
free-form collection of overlapping labels.

If an objection genuinely has multiple dimensions, the objection
record should still identify one primary category and put the
additional reasoning in the objection's explanatory evidence/reason
field. That keeps the enum stable and makes later analysis meaningful.

I would also explicitly establish:

> The category describes why the objector is objecting; it does not
> itself determine the outcome.

For example, SAFETY_RISK does not automatically mean “reject,” just as
UNRESOLVED_UNCERTAINTY does not automatically mean “escalate.” The
category records the nature of the dissent; the existing
authorization/decision machinery determines what happens next.

Why I prefer these seven

They cover the major classes without collapsing important
distinctions:

Safety → “this may be dangerous.”

Authority → “you aren't authorized to do this.”

Scope → “this isn't within what we agreed to do.”

Policy → “this contradicts an established rule.”

Evidence → “the facts/state don't support this.”

Uncertainty → “we don't know enough to safely establish this.”

Requirement conflict → “you can't satisfy all applicable requirements
simultaneously.”

And importantly, I would not create categories such as DISAGREEMENT,
BAD_IDEA, LOW_CONFIDENCE, HUMAN_PREFERENCE, or OTHER in the initial
closed enum. Those either describe the existence of dissent rather
than its reason, are too subjective, or become dumping grounds that
destroy the value of the taxonomy.

If you want this to be the authoritative C-4 content, these seven
names and definitions should be inserted verbatim into the
decision/design record and treated as Human-Principal-authored
content.
```

### Artifact 4 — AuditLog integration resolution ("its own phase/annotation" disambiguated)

Added following a Fablefy adversarial review of an earlier draft of this record (2026-09-09), which correctly flagged that Artifact 2's "its own phase/annotation" phrase was genuinely ambiguous between two structurally different implementations — one of which (a bolted-on field on an existing phase row) would functionally reproduce Option B, the design `G0-design.md` itself deprioritized for risking exactly the conflation Section 3.1 warns against.

Transcript line 7373, `"type":"user"`, a `tool_result` answering a Director-issued `AskUserQuestion` whose question text was *"The approved hybrid design says objections get 'its own phase/annotation' in AuditLog. This is ambiguous between two structurally different implementations. Which did you mean?"* (three options presented: a new distinct row-type labeled "(Recommended)" by the Director, a literal new phase enum value, and a bolted-on annotation field explicitly flagged in its own option description as "functionally very close to the rejected Option B"), `"timestamp":"2026-09-08T18:59:24.013Z"`. The recorded answer, verbatim:

```
New distinct row-type, not a phase value (Recommended)
```

**Disclosed limitation**: the selected option was labeled `(Recommended)` by the same Director asking the question — the third such instance in this record. As with Artifacts 1 and 2, two clearly-described, equally-prominent alternatives were available, one of which was explicitly flagged as reproducing a deprioritized design; selecting the recommended option was not the only reasonable outcome available.

**Resolved architecture, precisely stated (superseded in part by Artifact 5 below)**: `core/audit_log.py`'s `AuditLog` gains a new, distinct, hash-chained record kind for objections — chained into the same tamper-evident log as existing phase records, but a genuinely separate record type, not a fifth value added to the `INTENT → AUTHORIZATION → APPROVAL → OUTCOME` phase enum, and not a field bolted onto an existing phase row. `AuditLog`'s existing phase/status vocabulary and its `Reconstruction`/`ActionStatus` logic are not to be modified by this design — only extended with a structurally separate, additively-chained record kind. `core/campaign_state.py` separately holds only the current/latest objection pointer per Artifacts 1-2.

**Superseding note**: implementation commissioning under this paragraph surfaced a genuine tension this record did not anticipate — see Artifact 5. "Chained into the same tamper-evident log" is corrected there to "its own separate hash-chain," for durability/no-contention reasons, not a change of any other element of this paragraph (still not a phase-enum value, still not a bolted-on field, still additive, still no modification to `AuditLog`'s existing phase/status vocabulary).

### Artifact 5 — durability/no-contention correction (own hash-chain, not the shared AuditLog append path)

Added after the implementation-commissioning Codex run (2026-09-09) correctly stopped rather than guess, per this record's own default-follow-through policy, on discovering a genuine contradiction Artifact 4 did not anticipate: `core/audit_log.py`'s `AuditLog._append()` acquires a shared `_append_lock`/`_checkpoint_lock` and performs a synchronous `fsync` before returning. Chaining objection records into that *same* log/lock path — as Artifact 4's "Resolved architecture" paragraph originally said — means a synchronous objection write genuinely contends for the same lock an action's own audit writes need, which risks exactly the "delay" `G0-design.md` §5 says must never happen. The implementer explicitly declined to silently weaken that guarantee by guessing, and asked instead.

Transcript line 7600, `"type":"user"`, a `tool_result` answering a Director-issued `AskUserQuestion` whose question text was *"How should the objection mechanism avoid contending with an action's own audit writes, given AuditLog's shared append-lock?"* (three options presented: a separate hash-chain with its own lock, labeled "(Recommended)" by the Director; keeping the same log and accepting bounded lock contention plus an async-persistence crash window, explicitly framed as "Codex's own proposed interpretation"; and an open "something else" option), `"timestamp":"2026-09-08T19:17:14.311Z"`. The recorded answer, verbatim:

```
Separate hash-chain, own lock (Recommended)
```

**Disclosed limitation**: the selected option was labeled `(Recommended)` by the same Director asking the question — the fourth such instance in this record. Two clearly-described alternatives were available with equal prominence, one of which was the implementer's own proposed reading rather than a Director invention; selecting the recommended option was not the only reasonable outcome available.

**Resolved architecture (superseded in the persistence/locking specifics by Artifact 6 below)**: objections are persisted through a genuinely separate, hash-chained, tamper-evident log with its own lock — not `AuditLog`'s shared append path, and not contending with any action's own audit writes for that lock. This is a real departure from "reuse existing primitives, no new persistence mechanism" (the `core/eligibility_streak.py`-precedent bar `G0-design.md` §4 held Option C to), traded deliberately in favor of the harder constraint in `G0-design.md` §5 ("must never... block, delay... the action it is attached to"), which this record treats as non-negotiable where the two are in tension. `core/campaign_state.py`'s CAS-based current-objection pointer (Artifacts 1-2) is unaffected by this correction. Tamper-evidence (hash-chaining) is preserved; it is simply a second, independent chain rather than an extension of the first.

### Artifact 6 — persistence/locking specifics (closing the under-specification a second Fablefy review flagged)

A second Fablefy adversarial review of the Artifact-5 version of this record (2026-09-09) found the "Resolved architecture, final" paragraph above still under-specified three implementation-critical details — persistence mechanism, whether the "own lock" is cross-process-safe, and whether `AuditLog`'s crash-consistency machinery (pre-commit fsync, orphan/rollback detection) needed replicating — and warned that a re-commissioned implementer might hit a third genuine ambiguity and correctly stop again, exactly as happened for Artifacts 4 and 5.

Transcript line 7725, `"type":"user"`, a `tool_result` answering a Director-issued `AskUserQuestion` whose question text was *"The new objection log needs its persistence/locking specifics pinned down before implementation, or Codex will likely hit a third genuine ambiguity and stop again. AuditLog itself uses: an in-process lock AND a cross-process file lock, a pre-commit fsync, and orphan/rollback detection on the SQLite table. Should the new objection log replicate this same proven pattern?"* (three options: mirroring `AuditLog`'s full pattern, labeled "(Recommended)" by the Director; a lighter in-process-lock-only design with an explicitly weaker, disclosed crash guarantee; and an open "something else" option), `"timestamp":"2026-09-08T19:24:30.559Z"`. The recorded answer, verbatim:

```
Yes, mirror AuditLog's pattern exactly (Recommended)
```

**Disclosed limitation**: the selected option was labeled `(Recommended)` by the same Director asking the question — the fifth such instance in this record. A clearly-described, equally-prominent lighter alternative (with its weaker guarantee stated explicitly, not buried) and an open option were both available.

**Resolved architecture, precisely and finally stated**: the objection log is its own SQLite table in its **own, separate database file** (not the same file as `AuditLog`'s own database), hash-chained for tamper-evidence, guarded by both an in-process `threading.Lock` and a cross-process file lock analogous to `AuditLog`'s own `_checkpoint_lock`, with a synchronous pre-commit `fsync` and the same class of orphan/rollback detection `AuditLog` uses on its own table — the same crash-consistency guarantee `AuditLog` provides for phase records, applied to a structurally separate table/chain so it never acquires or waits on `AuditLog`'s own `_append_lock`/`_checkpoint_lock`. This closes the persistence-mechanism, lock-scope, and crash-consistency questions Artifact 5 left open.

**Separate-database-file requirement, and why it is not a new decision**: the transcript answer underlying this Artifact left "same or separate database file" as the implementer's choice. A fourth Fablefy adversarial review (2026-09-09) correctly flagged that choosing the *same* file would let SQLite's own engine-level writer serialization (both rollback-journal and WAL modes serialize commits per database *file*, not per table) recreate exactly the lock-contention/delay risk Artifact 5 exists to eliminate — regardless of the two logs using separate Python-level lock objects. This document resolves that narrowing directly, without a further Human Principal exchange, because it is not a new tradeoff being weighed: it is the same "never contend with `AuditLog`'s writes" principle Artifact 5 already established, correctly extended to the SQLite-engine level the original phrasing didn't anticipate. No new content or policy is introduced — the separate-file requirement is compelled by Artifact 5's own already-authorized principle, not a fresh choice.

## Cross-check against G0-design.md's own stated requirements

`campaigns/C4-disagree-loudly/G0-design.md` §6 ("What would be needed before implementation could be authorized") lists exactly two content/design decisions and two process requirements:

1. *"A decision among Options A/B/C... by whoever the Human Principal designates for that specific design choice."* — satisfied by Artifact 1 (plus Artifact 2's refinement of how the "explicit semantic separation" concern the Human Principal raised is concretely addressed).
2. *"A decision on the initial objection-category enum's exact membership... such content decisions have been treated as requiring direct Human Principal authorship, not agent invention."* — satisfied by Artifact 3, authored in full by the Human Principal, not proposed by the Director as a strawman (the Director explicitly declined to propose category names itself when this question was first raised, consistent with this same rule).
3. *"Confirmation of which existing durable-state module (if any) is reused, versus a new one added"* — **partially satisfied, with a disclosed, deliberate departure, named plainly**: `core/campaign_state.py` is reused per Artifacts 1-2 without qualification. The audit-trail half is *not* "reuse, no new primitive" — it is a new primitive, and (per the Disposition section above) that new primitive is, property for property, `G0-design.md` §4's own **Option A** ("dedicated `ObjectionLog`... own DB or own table... SHA-256-chained"), not an extension of `AuditLog`. This record treats §5's "never delay the action" constraint as taking priority over §4's "prefer reuse" preference where the two genuinely conflict, and names the resulting convergence on Option A explicitly rather than leaving a reader to infer it from "a new primitive" alone.
4. *"The standard implementation → Director verification → Fablefy adversarial review → merge-authorization cycle"* — not yet performed; this record precedes implementation, exactly mirroring the B-2 sequencing correction (decision record first, implementation and review after) rather than repeating B-2's original ordering mistake (implementation and review before any durable decision record existed).

## CHARTER_VALIDATION

Not applicable, for the same reason stated in `campaigns/B2-tool-registry/HUMAN-PRINCIPAL-DEC-1.md`'s corresponding section: this record documents a direct Human Principal instruction, which requires no charter delegation to be authoritative — the Human Principal is the root of authority in this repository's own governance model.

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACTS**: this session's own Claude Code transcript, `33e31484-a5f3-4301-9b63-e09cfdd8a2b2.jsonl`, lines 7145, 7150, 7176, 7373, 7600, and 7725 — independently re-verifiable by any party with access to that file via direct grep for the quoted strings.
- **DURABLE_REPOSITORY_RECORD**: this file.
- **PROVENANCE_STATUS**: Recovered directly from the primary session transcript (not a scratchpad reconstruction, not a HANDOVER.md paraphrase) by the same continuity that is a party to the conversation being quoted.
- **INDEPENDENCE_STATUS**: N/A — direct, typed/UI-mediated Human Principal input, not a model-generated ruling requiring independence assessment.
- **DURABILITY**: The underlying transcript file is a real, persisted, machine-local file, but is not part of this git repository and is not itself version-controlled. This record commits its exact content into the repository, following the same pattern established by `campaigns/B2-tool-registry/HUMAN-PRINCIPAL-DEC-1.md` and, before that, `.campaign/decisions/CR-001-DEC-1.md` through `CR-022-DEC-1.md`.
- **ORIGINAL_DECISION_DATE**: 2026-09-08T18:40:54.120Z (Artifact 1) through 2026-09-08T19:24:30.559Z (Artifact 6).
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated).
- **AUTHENTICITY**: Each quotation can be independently re-verified by any party with filesystem access to the cited transcript path and line numbers, cross-checked against the exact strings reproduced above.
