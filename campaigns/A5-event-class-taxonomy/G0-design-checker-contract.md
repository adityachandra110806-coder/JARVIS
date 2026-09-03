# G0 Design — Event-Class Taxonomy Checker Contract

**Status: DESIGN ONLY. Not implementation. Not implementation
authorization.** Produced per Council decision
`JARVIS-A5-CAMPAIGN-CR-013-DEC-1` (`.campaign/decisions/CR-013-DEC-1.md`),
which authorized checker-contract *design* to begin now, before or in
parallel with human content preparation, while explicitly withholding
authorization for implementation, ratification, or any operational use.
Independent (G1-equivalent) adversarial review of this document is
required before any implementation (G2) may begin, per `A5_CONTRACT.md`
§32 and this repository's own established precedent for every other
design track in this campaign.

**Revision note (three internal review passes, none exposed to
Council yet)**: an internal draft was independently reviewed before
ever being committed; that first pass found `PASS_WITH_DISCLOSED_GAPS`
with four HIGH-severity findings (most seriously, two instances of
implicitly encoding a policy/architecture assumption where only a
structural "shape" decision was authorized) and two MEDIUM findings —
each marked inline as "v2 correction — [finding], per independent
review." A second pass re-checked those corrections rather than
trusting the "all six fixed" claim, and found four genuinely resolved
but two with real residual defects, marked "v2 correction, second
pass": a stale field-name reference left over from a rename, an
advisory field whose vocabulary check still gated Council eligibility
through the same PASS/FAIL bit as an authoritative field, and —
separately, inside the H4 fix itself — a canonicalization claim that
misattributed a Unicode-normalization requirement to RFC 8785/JCS when
the standard's actual text says the opposite. A third pass then
re-checked THOSE corrections rather than trusting the "all three
fixed" claim — the first two were confirmed genuinely and consistently
fixed throughout the document, but the third (the Unicode-normalization
correction) had fixed the *substance* of the claim while citing the
wrong RFC section for it (§3.2.3, which is correct only for the
adjacent array-ordering claim; the actual Unicode text is in §3.1) —
the same false-external-attribution failure mode recurring a third
time in the same clause, at successively narrower scope each time
(first the claim itself was backwards, then the claim was right but
still misattributed). Fixed, marked "v3 correction." Given this
pattern, this note deliberately does not claim the document is now
error-free — only that a fourth independent pass has not yet been run
against the current text, and that the three passes so far converged
toward, rather than away from, correctness on each item they actually
re-examined. Because no draft of this document was ever committed or
exposed to Council, there is no separate, immutable earlier artifact
to preserve — this single, three-times-corrected document is what
would proceed to any further review.

## 0. Scope, exactly as authorized

**In scope**: the *shape* of a submitted taxonomy artifact (structural
fields, types, required-ness, cross-reference resolution against
already-closed vocabularies this contract already defines) and how a
validator checks that shape mechanically. Also in scope: precisely
characterizing when closure and non-overlap are, and are not,
mechanically decidable — per `CR-013-DEC-1`'s explicit condition that
"a mechanical closure or non-overlap conclusion is permissible only
where the submitted operational domain and condition language make
that property decidable; otherwise the checker must report the
limitation and fail closed rather than manufacture completeness."

**Never in scope, by design, identical to every prior document in this
track**: any event-class content. No candidate event class,
illustrative or otherwise, appears anywhere below. This document
designs a validator that operates on *whatever* content a human
supplies — it does not anticipate, hint at, or constrain what that
content will substantively say, only what shape it must take and what
already-closed vocabularies (defined by `A5_CONTRACT.md` itself, not
invented here) it may reference.

**Explicitly deferred, per `CR-013-DEC-1`**: implementation of any of
this design; the artifact directory's actual creation (it does not yet
exist — confirmed via `ls campaigns/A5-event-class-taxonomy`, exit
code 2, prior to this document); solicitation or receipt of real
content; ratification of anything.

## 1. What the checker must NOT do

Restated because it is the single most important constraint on this
design, not a footnote: the checker must never supply a missing
policy value, never infer a "reasonable" interpretation of ambiguous
submitted text, and never certify closure or non-overlap by assuming
completeness it cannot actually verify. Per `A5_CONTRACT.md` §14, a
missing or ambiguous value is a `PARK`/`ESCALATE_UNDEFINED` case for
the *runtime* system — and, by the same logic applied one level up, an
*undecidable* structural question at validation time must be reported
as undecidable, never silently resolved either way. A checker that
falsely certifies "closed, no gaps" over content it cannot actually
prove closed would be worse than no checker at all: it would launder
an unverified property into an apparently-verified one.

## 2. Submission format

A submitted taxonomy is one JSON document (this repository's own
"standard library only" constraint, per `CLAUDE.md`, rules out
introducing a YAML dependency; JSON needs none). Top-level shape:

```json
{
  "taxonomy_version": "<string, required>",
  "content_digest": "<sha256 hex, required — computed over the
                      canonicalized event_classes array below, not
                      supplied by the author; the checker computes and
                      verifies this itself, closing the trivial gap of
                      an author hand-typing a stale or wrong digest>",
  "operational_domain": {
    "description": "<string, required — the author's own bounded
                      statement of what real-world condition space
                      this taxonomy claims to cover>",
    "input_vocabulary": ["<string>", ...],
    "bounded": true | false
  },
  "authorship": {
    "author": "<string, required — identifies the human author or
                delegated role, per CR-013-DEC-1's provenance
                requirement>",
    "delegation_record": "<string | null — reference to a durable
                            delegation record if the author is not the
                            campaign principal directly; null if the
                            principal authored it themselves>",
    "authored_at": "<ISO 8601 timestamp, required>"
  },
  "ratification": {
    "ratified_by": "<string | null>",
    "ratified_at": "<ISO 8601 timestamp | null>",
    "status": "DRAFT" | "SUBMITTED" | "RATIFIED"
  },
  "event_classes": [
    {
      "class_id": "<string, required, unique within this document>",
      "stable_identity": "<string, required — the class's own
                            human-readable name/description>",
      "observable_inputs": ["<string>", ...],
      "eligibility_conditions": "<string, required — the author's own
                                   condition language>",
      "permitted_responses": ["RECOVER" | "NOTIFY" | "RECORD" | "ESCALATE", ...],
      "termination_escalation_behavior": {
        "on_completion": "<string, required>",
        "on_escalation": "<string | null>",
        "author_expected_planner_outcome": "<PROPOSE_ACTION | NO_ACTION_WARRANTED |
                                              ESCALATE_UNDEFINED | null — advisory
                                              only, see prose below>"
      }
    }
  ]
}
```

**`author_expected_planner_outcome` — advisory only, not authoritative
(v2, per independent review Finding H2).** Renamed from
`maps_to_planner_outcome` in v1 and re-scoped: PLANNER OUTCOME
(`A5_CONTRACT.md` §9/§11) is not a static per-class property — it is
the output of a per-cycle, two-stage evaluation (ELIGIBILITY via A1's
`load_objectives()`, then AUTHORITY via A2's `run_planning_cycle()`/
`validate_plan()`) that depends on runtime state no static taxonomy
document can know in advance. §9 is explicit that a self-report of
authority "carries no independent weight." This field is therefore the
author's own non-binding expectation of the common case, recorded for
human readability only, never treated as authoritative by any checker
pass or any future runtime consumer. §4.2 verifies only that its
value, when present, is a member of §9's closed vocabulary — it draws
no other conclusion from it, and no future design may promote it to
authoritative status without its own separate, explicit authorization.

Every field name, type, and required/optional marking above is a
*shape* decision — infrastructure design, the same category of choice
this campaign has repeatedly treated as within Claude's design
authority (e.g. `RECOVERY_AUTHORIZER_RESOURCE_KEY`'s naming, exit
codes 7/8's assignment, `CampaignStateStore`'s resource-key scheme).
None of it is taxonomy *content* — `event_classes` is an empty array
until a human populates it, and this document never suggests what
should go inside one.

## 3. The five §7-required properties, mapped to the schema

`A5_CONTRACT.md` §7 requires each event class to have: stable
identity, observable inputs, eligibility conditions, permitted
responses, termination/escalation behavior. Mapped 1:1 above:
`stable_identity`, `observable_inputs`, `eligibility_conditions`,
`permitted_responses`, `termination_escalation_behavior`. The checker's
structural-conformance pass (§4.1 below) verifies all five are present
and non-empty for every entry in `event_classes` — nothing more,
nothing less.

## 4. Checker passes

### 4.1 Structural conformance (always decidable — pure schema validation)

For each `event_classes` entry: confirm all required fields present,
correctly typed, non-empty where non-empty is required. Confirm
`class_id` uniqueness across the document. Confirm `content_digest`
matches a fresh SHA-256 computation over the canonicalized
`event_classes` array.

**Canonicalization procedure (v2 correction — H4 from independent
review).** v1's "UTF-8, sorted keys, no extraneous whitespace" was
asserted as sufficient but left array ordering and Unicode
normalization unspecified — genuinely ambiguous, not actually
deterministic as written. This repository's own existing hash-chain
code (`core/audit_log.py:202,292,464,491`) does not resolve this
either: it uses two different, mutually inconsistent `json.dumps`
conventions in the same file (one bare `sort_keys=True`, one adding
`separators=(",", ":")`), and neither addresses array order or
Unicode form — "reuse an existing convention" is not actually
available as a clean answer here (this corrects open question 2 below,
which asked only *which* convention to reuse, not whether one already
existed cleanly). Specified precisely instead: canonicalize per
**RFC 8785 (JSON Canonicalization Scheme, JCS)** — object keys sorted
by UTF-16 code unit, numbers in JCS's specified shortest-round-trip
form, no insignificant whitespace, and **array element order preserved
exactly as submitted, never reordered** (RFC 8785 §3.2.3 itself is
explicit that arrays are not reordered — "array element order MUST NOT
be changed" — so this matches the standard exactly, not a deviation
from it; arrays are order-significant in this schema regardless — e.g.
a future extension could give `permitted_responses`' order meaning).
**Unicode strings are preserved exactly as submitted, with no
normalization applied** — this is not this design's own addition but
JCS's own explicit position (RFC 8785 §3.1, not §3.2.3 — a third
independent review pass caught this document mis-locating the quote
inside §3.2.3, correct only for the array-ordering claim above:
JCS-compliant processing "does not take [Unicode normalization] into
consideration... all components involved in a scheme depending on JCS
MUST preserve Unicode string data 'as is'"). An earlier draft of this
section incorrectly asserted JCS requires NFC normalization — the
opposite of what the standard actually says; corrected here after a
second independent review caught the misattribution, rather than
repeating the exact "self-authored decision dressed as an
already-settled external fact" failure mode this whole document exists
to avoid, this time in a
technical rather than policy register. SHA-256 over the resulting byte
sequence. This is a real, existing, rigorously specified standard
(not invented here), closing the ambiguity a hand-rolled spec left
open, and is genuinely decidable/implementable without further design
choices. This pass is always fully decidable: it is ordinary
schema/type validation with no dependence on what the strings inside
`eligibility_conditions` or `observable_inputs` actually mean.

### 4.2 Closed-vocabulary reference integrity (always decidable) — authoritative fields only

Every value in `permitted_responses` must be a member of
`A5_CONTRACT.md` §10's closed response vocabulary: exactly
`{RECOVER, NOTIFY, RECORD, ESCALATE}` — no other string is valid, and
the checker's own copy of this set must cite §10 in its source and be
updated only if §10 itself is amended (never independently). This
pass is always fully decidable: membership-checking against a fixed,
already-authorized, finite set is not a judgment call.

**`author_expected_planner_outcome` is checked separately, and does
NOT gate Council eligibility (v2 correction, second pass — a second
independent review found the first correction's wiring still let this
advisory-only field block review through the same PASS/FAIL bit as an
authoritative one, and separately found this section still named the
pre-rename field, `maps_to_planner_outcome` — both are fixed here).**
Because §3's own text is explicit that this field "is therefore the
author's own non-binding expectation... never treated as authoritative
by any checker pass," its vocabulary membership (against §9's closed
set, exactly `{PROPOSE_ACTION, NO_ACTION_WARRANTED, ESCALATE_UNDEFINED}`,
when the field is present at all — it may be `null`) is reported in
its own separate output field, `advisory_field_conformance` (§5), and
is explicitly excluded from the three passes that gate Council
eligibility. An author who fills this field with an invalid value gets
an honest finding, but is never blocked from Council review on that
basis alone, matching its advisory status in substance, not merely in
prose.

### 4.3 Reference integrity within the document (always decidable)

Any field that names another `class_id` (none appear in the schema
above today, but the schema is extensible) must resolve to a real,
present `class_id` elsewhere in the same document. Dangling references
fail this pass. Fully decidable — pure graph lookup.

### 4.4 Closure and non-overlap (decidable ONLY under an explicit precondition)

**What "closure" means here, precisely (v2 correction — L1 from
independent review).** `A5_CONTRACT.md` §7 does not require a
submitted taxonomy to exhaustively cover its entire operational
domain — §7 already provides an automatic, unconditional runtime
fallback (`ESCALATE_UNDEFINED`) for exactly the case where an observed
condition matches no defined class. The taxonomy's own content is
never required to anticipate that case explicitly; the fallback exists
so it doesn't have to. "Closure," as this checker uses the term,
therefore means something narrower than total coverage: for whatever
portion of the domain the submission *does* claim to define classes
over, is that coverage well-defined and unambiguous — not whether the
whole domain is covered. v1 of this design incorrectly suggested an
alternative where a submission could satisfy "closure" by including an
explicit catch-all class mapped to `ESCALATE_UNDEFINED` — struck in
v2: nothing in §7 requires or even contemplates such a class, the
runtime fallback already covers that case unconditionally, and
suggesting the pattern in a design document risked exactly the
"agent-authored example calcifying into a de facto taxonomy" failure
mode `campaigns/A5-pipeline-wiring/G0-design.md` §0 warns against.
Whether some *stronger* notion of closure (e.g., total domain coverage
with no reliance on the runtime fallback) should ever be a Council
requirement is a substantive policy question for the human principal
and Council, not something this design resolves or leans toward.

Per `CR-013-DEC-1`'s own condition, this pass is gated on
`operational_domain.bounded`. If `bounded: false` (the domain is an
open-ended, natural-language-described condition space — the default,
and the only honest answer for most real operational domains), the
checker MUST NOT attempt to certify closure or non-overlap at all. It
reports:

```
CLOSURE: UNDECIDABLE (operational_domain.bounded = false)
NON_OVERLAP: UNDECIDABLE (operational_domain.bounded = false)
```

and stops there — not a failure of the submission, an honest
statement of what mechanical checking can and cannot establish over
open-ended natural-language content.

**Even under `bounded: true`, this design does not yet specify a
sufficient algorithm (v2 correction — H3 from independent review).**
v1 described enumerating "every value combination" over
`operational_domain.input_vocabulary`, but that field is specified
(§2) only as a flat, unstructured list of strings — it has no notion
of independent variables or per-variable domains, so "value
combination" presupposes a Cartesian-product structure the schema does
not actually provide. Resolving this requires restructuring
`input_vocabulary` itself (e.g. into named variables with enumerated
domains) in addition to the already-disclosed need for a formal,
checkable sub-language for `eligibility_conditions` (§6, open question
1, widened in v2 to cover both). Until both are resolved, closure and
non-overlap are reported `UNDECIDABLE` even when `bounded: true` — this
design provides no algorithm sufficient to do otherwise today, and
does not want to overstate readiness it doesn't have. §4.1–§4.3
(structural conformance, closed-vocabulary references, internal
reference integrity) remain fully available regardless.

## 5. Output contract

The checker produces one structured report, never a bare pass/fail
boolean, so that a `CLOSURE: UNDECIDABLE` result cannot be
misread as `CLOSURE: FAIL` or silently coerced to `PASS`:

```json
{
  "structural_conformance": "PASS" | "FAIL",
  "closed_vocabulary_references": "PASS" | "FAIL",
  "internal_reference_integrity": "PASS" | "FAIL",
  "advisory_field_conformance": "PASS" | "FAIL",
  "closure": "PASS" | "FAIL" | "UNDECIDABLE",
  "non_overlap": "PASS" | "FAIL" | "UNDECIDABLE",
  "findings": [{"class_id": "...", "field": "...", "problem": "..."}]
}
```

`advisory_field_conformance` covers only `author_expected_planner_outcome`
(§4.2) — separated from `closed_vocabulary_references` precisely so an
advisory-only field's own value can never gate anything an authoritative
field gates (v2 correction, second pass, above).

**Proposed, not asserted (v2 correction — M1 from independent review):**
a submission being eligible for Council review only once
`structural_conformance`, `closed_vocabulary_references`, and
`internal_reference_integrity` are all `PASS` is this document's own
proposed procedural rule, not something `CR-013-DEC-1` itself specifies
(that decision describes what Council checks and how it disposes of a
submission, not a pre-filter on Council's ability to see one at all).
Offered here as defensible fail-closed engineering, but subject to
Council's own confirmation or revision, not settled by this design.
`advisory_field_conformance` is deliberately NOT one of the three
gating passes, per the correction above.

## 6. Open questions for independent review

1. **(Widened in v2 to also cover H3.)** Should `eligibility_conditions`
   support an optional, separate formal sub-language (e.g., a small
   boolean expression grammar over `observable_inputs`) specifically to
   make §4.4's bounded-domain case actually checkable in practice, or
   is natural-language-only sufficient given most real domains will
   report `bounded: false` anyway? And, inseparably: should
   `operational_domain.input_vocabulary` be restructured from a flat
   string list into named variables with enumerated per-variable
   domains, so that "value combination" enumeration is actually
   well-defined? Both are real design choices with consequences for
   how much closure/non-overlap checking is ever practically achievable
   — this document takes no position on either, better decided with a
   reviewer's adversarial input than asserted here.
2. **(Corrected in v2 — H4 found "reuse an existing convention" was not
   actually available cleanly.)** Is RFC 8785 (JCS) over SHA-256 the
   right digest mechanism (§4.1), or is there a reason to prefer
   something else? This repository's own `core/audit_log.py` was
   checked and found to use two mutually inconsistent `json.dumps`
   conventions internally, neither addressing array order or Unicode
   form — not a clean precedent to reuse, contrary to v1's assumption
   that one existed.
3. **(Widened in v2 — M2 found the original phrasing under-captured
   CR-013-DEC-1's actual requirement.)** `CR-013-DEC-1` requires a
   delegation record to state not just that authorship was delegated,
   but "its scope and whether it includes ratification authority."
   `authorship.delegation_record` (§2) is currently a bare string,
   which cannot be mechanically cross-checked against
   `ratification.ratified_by` to confirm a given ratifier was actually
   within a delegation's stated scope. Should `delegation_record`
   become a structured field (e.g. `{reference, scope, includes_ratification: bool}`)
   so this is mechanically checkable, and should the checker gain a
   pass verifying `ratification.ratified_by` is consistent with any
   stated delegation? Left open — a real design choice, not decided
   here.
4. Should the checker be a standalone script (`python -m
   core.event_taxonomy_checker`, mirroring `core/reconciliation_sweep.py`'s
   own CLI convention) or a library function meant to be called from
   elsewhere? No caller is authorized to exist yet (per `CR-013-DEC-1`,
   operational integration requires its own separate authorization), so
   this document leans toward a standalone CLI tool with no production
   caller — but flags the choice for review rather than deciding it
   unilaterally.

## 7. What this design does not do

Does not implement anything. Does not create `campaigns/A5-event-class-taxonomy/`'s
taxonomy-content artifact (still does not exist). Does not author, or
provide an example of, any event class. Does not authorize checker
implementation, ratification of any submission, or any operational
integration — all three remain separately gated per `CR-013-DEC-1`.
Requires its own independent adversarial review before any
implementation (G2) may begin.
