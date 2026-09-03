# G1 Review — Event-Class Taxonomy Checker Contract Design

Four independent review passes. The first three (commissioned before
this design was ever committed to the repository or exposed to
Council) are reproduced in full below, in order, exactly as returned
by each reviewer. Fresh instance each time, no recommendation
supplied. The fourth (Pass 4) was separately commissioned per Council
decision `JARVIS-A5-CAMPAIGN-CR-014-DEC-1`, which found that routing
straight to Council after Pass 3's fix — without any reviewer
examining that exact corrected state — was an uninspected
self-correction, not an independently reviewed one. Pass 4 is
reproduced in full at the end of this document.

**Disposition after Pass 3 (superseded by Pass 4, kept for the
record): the third reviewer's verdict was `FAIL` on citation-locator
grounds only (one misattributed RFC section number, inside an
already-twice-corrected clause) — every substantive claim re-checked
across all three passes, including a full independent fetch and
reading of RFC 8785 itself, was confirmed accurate. That one citation
was corrected immediately following the third review. Routed to
Council (`CR-014`) without a fourth internal pass first — Council
correctly declined to accept this as sufficient (see `CR-014-DEC-1`)
and required one fresh, uninvolved review of the exact corrected
artifact before implementation authorization could even be considered.**

**Disposition after Pass 4 (current): `PASS_WITH_DISCLOSED_GAPS`, no
HIGH or CRITICAL findings. A completely fresh reviewer, given no
context from Passes 1–3, independently re-verified every previously
flagged risk area from primary sources — content-authoring boundary,
the RFC 8785 citation (fetched and read directly, both the array-order
and Unicode-normalization claims confirmed verbatim and correctly
located), the `core/audit_log.py` citation, the closure/non-overlap
decidability reasoning, and the advisory-field non-gating property —
and found all of them clean, with no regressions. Five LOW/LOW-MEDIUM
specification-completeness gaps disclosed (none touching content or
authority boundaries). This satisfies `CR-014-DEC-1`'s condition for a
fresh, uninvolved review of the exact current artifact.**

---

# Pass 1

## Adversarial Review — `campaigns/A5-event-class-taxonomy/G0-design-checker-contract.md`

## Verdict: **PASS_WITH_DISCLOSED_GAPS**

The document mostly honors its stated boundary and its vocabulary citations are accurate, but it contains one genuine, if narrow, boundary violation (a smuggled taxonomy-design *pattern*, not content) plus several real engineering-soundness gaps in the parts it claims are "fully decidable" or "deterministic." None of these rise to a level that requires re-doing the whole design, but none should be waved through either — they must be fixed or explicitly re-opened as open questions before G2 implementation is authorized.

---

## HIGH severity

### H1 — §4.4's "fallback catch-all class" clause is a substantive, undisclosed policy choice, not a shape decision

`campaigns/A5-event-class-taxonomy/G0-design-checker-contract.md:188-190`:
> "confirm at least one event class's `eligibility_conditions` formally covers it, OR the design requires a fallback `ESCALATE_UNDEFINED`-mapped catch-all class to exist"

This asserts, as a settled design fact, that a taxonomy may satisfy the "closure" check either by exhaustive coverage or by containing an explicit **catch-all event class**. That is a claim about how event-class *content* should be structured — it tells a future human author "one acceptable pattern is: add a class that maps to `ESCALATE_UNDEFINED` and treat everything else as covered." This is exactly the failure mode §0 of this same document (lines 27-34) and `campaigns/A5-pipeline-wiring/G0-design.md` §0 (lines 25-32, "No candidate event class, illustrative or otherwise, appears anywhere below") were written to prevent: a human reading this document *does* come away with an idea of "the kind of event class" (a catch-all) worth writing, beyond the bare five §7 properties. It is also not something the document flags as an open question for return to the human principal, which CR-013-DEC-1's own CONDITIONS field requires: `.campaign/decisions/CR-013-DEC-1.md:35`, "Any validator rule requiring a substantive policy choice must return to the human principal rather than being inferred."

It is additionally **technically wrong on the contract's own terms**: `A5_CONTRACT.md:160-165` already specifies an *automatic, unconditional* runtime fallback — "If an observed condition does not belong to a defined event class, the planner outcome is `ESCALATE_UNDEFINED`." Nothing in §7 requires the taxonomy itself to contain an explicit class representing that fallback; the fallback exists precisely so classes need not be exhaustive. §4.4's "OR a catch-all class" option is not grounded in §7 at all — it is an invented design pattern presented as if it were a contract-derived requirement.

**Required fix**: strike the "OR ... catch-all class" clause, or explicitly demote it to an open question requiring human/Council disposition, exactly as the document did (correctly) for open questions 1–4 in §6.

### H2 — `termination_escalation_behavior.maps_to_planner_outcome` bakes in an architecturally incorrect model of how PLANNER OUTCOME is determined

`G0-design-checker-contract.md:102-107` places `maps_to_planner_outcome` inside each event class's *static* schema entry, implying a class deterministically pre-declares which of the three §9 outcomes it produces.

This contradicts `A5_CONTRACT.md` §9 and §11 directly. §9 (lines 210-229) is emphatic that `PROPOSE_ACTION` is "a proposal, not an authorization" and that "the authoritative determination of whether a candidate action is actually within the authority envelope is made independently... never by trusting the planner's self-report." §11 (lines 337-486) specifies PLANNER OUTCOME is reached only *after* a two-part, cycle-dependent evaluation — ELIGIBILITY (A1's `load_objectives()`, which can resolve `Eligible`/`Ineligible`/`Cannot be reliably established` and changes cycle-to-cycle) then AUTHORITY (A2's `run_planning_cycle()`/`validate_plan()`, whose result is "an input" to the outcome, not fixed in advance). A single static per-class field cannot represent a value that the contract defines as the output of a multi-stage, per-cycle computation depending on runtime state the taxonomy cannot know in advance. This is a genuine schema-soundness defect, and it is exactly the kind of thing that looks like "shape" (a field name and an enum) but actually encodes an incorrect architectural/policy assumption — the smuggling mechanism the task asked to watch for in §2's "shape decisions are within Claude's design authority" framing (`G0-design-checker-contract.md:112-119`).

**Required fix**: either remove the field, or reframe it (with explicit caveats) as something weaker and non-binding — e.g. "author's own non-authoritative expectation," clearly subordinate to §9's independent-determination rule — and flag the reframing itself as an open question, since it is a substantive modeling choice.

### H3 — §4.4's "value combination" closure algorithm is inconsistent with the schema it operates on

`G0-design-checker-contract.md:184-189` describes closure-checking as enumerating "every value combination... over that finite vocabulary." But `operational_domain.input_vocabulary` (`G0-design-checker-contract.md:75`) is specified only as a flat `["<string>", ...]` — an unstructured list with no variables, no per-variable domains, and no indication of which entries are independent axes to be combined. "Value combination" presupposes a Cartesian-product structure the schema doesn't provide. This is a real internal inconsistency, not just the (correctly disclosed) missing formal sub-language for `eligibility_conditions` (open question 1, lines 224-232) — it means even a resolved open question 1 would not be sufficient, because `input_vocabulary` itself would need restructuring (e.g., into named variables with enumerated domains) before "value combination" enumeration is meaningful. The document's self-assessment that only the eligibility-condition sub-language is missing (line 192-198) *underclaims* how much further design work closure-checking actually needs.

### H4 — The canonicalization/determinism spec is not actually sufficient for a deterministic digest, despite being asserted as one

`G0-design-checker-contract.md:140-142`: "canonicalization: UTF-8, sorted keys, no extraneous whitespace — a deterministic, specified procedure, not a policy choice." This claim does not hold up:

- **Array ordering is unaddressed.** "Sorted keys" only disambiguates object key order; nothing says whether array elements (`observable_inputs`, `permitted_responses`, `event_classes` itself) are order-significant or must be sorted/normalized. Two submissions differing only in array element order would (if arrays are left as-is) produce different digests for what may be semantically identical content, or (if arrays are silently reordered) lose real information — e.g. if response-category priority within `permitted_responses` is ever meaningful. The document doesn't say which.
- **No Unicode normalization form is specified.** Two byte-distinct-but-visually-identical strings (NFC vs NFD) would hash differently under "UTF-8" alone with no normalization step called out.
- **Numeric formatting is silently untested** because the current schema has no numeric fields — but §4.3 (line 164, "the schema is extensible") explicitly anticipates future fields, and the canonicalization spec gives no guidance for when that occurs (e.g. `1` vs `1.0` vs `1e0`).
- The document doesn't reference an existing, rigorous canonical-JSON standard (e.g. RFC 8785/JCS) that already resolves exactly these ambiguities, despite this being the obvious place to anchor a "not a policy choice" claim.

This matters beyond nitpicking because **"determinism" is one of the six categories CR-013-DEC-1 explicitly authorized/required the design to derive from** (`.campaign/decisions/CR-013-DEC-1.md:30`, "structural, vocabulary, reference-integrity, determinism, closure, and non-overlap requirements"). A determinism spec with unresolved array/Unicode/numeric ambiguity is a real gap against that requirement, not just future implementation detail — two independent implementations of "the checker" following this design could legitimately compute different digests for the same logical content. Open question 2 (line 233-236) only asks *which hash convention* to reuse; it does not surface these canonicalization ambiguities at all, so this gap is currently **undisclosed**, not disclosed. (For context: `core/audit_log.py:202-203` and `core/audit_log.py:292` show this repo's own existing hash-chain code already uses two different `json.dumps` conventions — one with default separators, one with `separators=(",", ":")` — underscoring that "reuse an existing convention" is not actually straightforward, and the design's silence on which convention, and on the array/Unicode gaps, is a real omission.)

---

## MEDIUM severity

### M1 — §5's admission-gate rule is a process/governance decision presented as report "shape"

`G0-design-checker-contract.md:217-220`: "A submission is eligible for Council review only if the first three passes are all `PASS`." This is a new procedural rule governing when Council *may* review a submission at all. CR-013-DEC-1's `COUNCIL_ROLE_ONCE_SUPPLIED` field (`.campaign/decisions/CR-013-DEC-1.md:31`) describes what Council checks and how it disposes of a submission, but does not authorize a pre-filter that determines Council's ability to even see one. This is defensible as ordinary "fail closed" engineering, but as written it is asserted rather than flagged for review — the same category of "process decision smuggled as output-contract shape" the task asked to watch for. It should be explicitly marked as a proposal subject to Council's own confirmation, not stated as settled.

### M2 — Open question 3 under-captures CR-013-DEC-1's actual delegation requirement

`G0-design-checker-contract.md:237-240` asks only whether `delegation_record` needs "a more specific, checkable format." CR-013-DEC-1's `AUTHORIZED_CONTENT_SOURCE` field (`.campaign/decisions/CR-013-DEC-1.md:28`) requires the delegation to state "its scope and whether it includes ratification authority" — a specific substantive content requirement, not merely a format/checkability question. As drafted, the schema's `delegation_record` (a bare string, `G0-design-checker-contract.md:83-86`) cannot be mechanically checked against `ratification.ratified_by` to confirm the ratifier was actually authorized to ratify. The open question as phrased doesn't surface this, so it risks looking "handled" (flagged for review) when the actual CR-013-DEC-1 clause it should trace to is not addressed.

---

## LOW severity / notes

### L1 — "Closure" is an inherited term of art without a rigorous source definition
The phrase "closure/no-overlap checker" originates from `campaigns/A5-pipeline-wiring/G0-design.md:28-29` (itself unreviewed prose in a "never in scope" paragraph), not from any definition in `A5_CONTRACT.md`. §7's actual text ("A5 operates over a FIXED, CLOSED set of operational event classes") is about the *class set* being immutable at runtime, not about exhaustive coverage of the condition space — and §7 explicitly tolerates non-coverage via `ESCALATE_UNDEFINED` (lines 160-165). The design's "closure" pass (exhaustive-coverage checking) is a reasonable *quality* check but is not literally required by §7's text, and the document doesn't acknowledge this distinction. Worth Council clarifying explicitly, since CR-013-DEC-1 uses "closure" as an authorized category without defining it either.

### L2 — Non-overlap reasoning is sound and well-grounded (positive finding)
By contrast, §4.4(b)'s non-overlap check is directly and correctly grounded in `A5_CONTRACT.md:167-177` ("Multiple-class matches... this is an undelegated value judgment under §14... No priority ordering between event classes is authorized"). Requiring the checker to confirm classes can't overlap, rather than resolving overlaps after the fact, correctly avoids inventing the priority ordering the contract forbids. This is the one part of §4.4 that is unambiguously right.

### L3 — Output-contract misuse risk is only partially mitigated
Review question 5's concern (UNDECIDABLE being misread as PASS) is well-addressed by the PASS/FAIL/UNDECIDABLE tri-state itself and by §5's explicit statement that UNDECIDABLE "must be visible to Council as exactly that, not silently absent" (lines 217-220). But the design leaves entirely unaddressed how a *future* caller UI/consumer would be prevented from collapsing `UNDECIDABLE` into a green checkmark (e.g., "anything not FAIL is fine"). This is reasonably out of scope today (no caller is authorized — `G0-design-checker-contract.md:243-248`), but is worth naming as a known residual risk for whoever eventually designs the caller, rather than leaving it silently unmentioned.

---

## Recommendation

Return to design authorship with H1–H4 required fixes (strike or re-flag the catch-all clause as an open question; rework or caveat `maps_to_planner_outcome`; reconcile the closure algorithm with the actual `input_vocabulary` schema or explicitly widen open question 1 to cover it; tighten or explicitly re-open the canonicalization spec) before this proceeds to another review round or G2 implementation authorization. Do not treat this review as clearance to proceed to implementation — that authorization remains separately gated per CR-013-DEC-1 regardless of this review's outcome.

---

# Pass 2

## Independent Adversarial Review — G0 Design: Event-Class Taxonomy Checker Contract (v2)

**Document reviewed**: `campaigns/A5-event-class-taxonomy/G0-design-checker-contract.md` (359 lines, current committed state)
**Cross-checked against**: `.campaign/decisions/CR-013-DEC-1.md`, `A5_CONTRACT.md` §7/§9/§10/§11/§14, `campaigns/A5-pipeline-wiring/G0-design.md` §0, `core/audit_log.py` (lines 202, 292, 464, 491), and RFC 8785 (JCS) primary text (fetched directly).

## Verdict: **PASS_WITH_DISCLOSED_GAPS** — but not clean. Two of the six "corrected" findings (H2, H4) have concrete, verifiable residual defects that the revision note's "all six are corrected" claim overstates. None of the new issues rise to content-authoring or authority-boundary violations (the H1/H3/M1/M2 fixes hold up), but H2 and H4 need a third pass before this document should be represented as fully clean.

---

### Per-finding verification

**H1 (catch-all closure pattern) — GENUINELY FIXED.** Lines 234–235 explicitly strike the v1 catch-all-class pattern and correctly note it was ungrounded in §7 (verified: §7, `A5_CONTRACT.md:146-177`, has no such requirement — it only specifies the five required properties and the unconditional `ESCALATE_UNDEFINED` runtime fallback for unmatched conditions). The replacement "what closure means" explanation (lines 222–233) is textually grounded in §7's own fallback language, not invented, and it explicitly hedges that a *stronger* closure notion remains "a substantive policy question for the human principal and Council, not something this design resolves or leans toward" (lines 241–244). The citation to `campaigns/A5-pipeline-wiring/G0-design.md` §0's "agent-authored example calcifying into a de facto taxonomy" warning is an accurate paraphrase of that document's actual text. No smuggled pattern remains. **Adequate.**

**H2 (`author_expected_planner_outcome` non-authoritative) — NOT FULLY FIXED. Two new HIGH findings.**

- **NEW-HIGH-1 (stale field reference):** `G0-design-checker-contract.md:207` still reads `termination_escalation_behavior.maps_to_planner_outcome` — the *pre-rename* field name. The schema (line 117) and the H2 correction prose itself (lines 126–140) renamed this field to `author_expected_planner_outcome`. §4.2 as literally written validates a field that does not exist in the current schema; it's a dangling cross-reference the rename pass missed. Grep confirms `maps_to_planner_outcome` appears exactly once in the whole document — at line 207 — nowhere else, so this is an unambiguous leftover, not a deliberate second name.
- **NEW-HIGH-2 (advisory field has gating teeth):** §4.2's vocabulary check on this field is folded into the same single `closed_vocabulary_references: PASS|FAIL` output bit (§5, line ~289) as the check on `permitted_responses` — an actually-authoritative field. Per M1's own proposed rule (§5, lines 297–304), Council-eligibility requires all of the first three passes to be `PASS`. So an author who fills in `author_expected_planner_outcome` with an invalid value fails the *same* gate, with the *same* consequence, as an author who submits an invalid `permitted_responses` value — even though line 136 says the field is "never treated as authoritative by any checker pass." A pass/fail bit that can block Council review is not a merely-advisory consequence. This is precisely "a remaining path by which a checker pass could be read as treating it as authoritative" (the question the task asked me to hunt for), and it isn't hypothetical — it's how §4.2/§5 are actually specified today.

**H3 (Cartesian-product / `input_vocabulary` structure gap) — GENUINELY FIXED.** Lines 262–278 correctly identify that `input_vocabulary` (§2, line 87: `["<string>", ...]`) is a flat unstructured list with no per-variable domains, and honestly conclude closure/non-overlap remain `UNDECIDABLE` under `bounded: true` "until both are resolved" — no overclaiming. **Adequate.**

**H4 (canonicalization determinism) — PARTIALLY FIXED. One new HIGH finding on the standard citation itself.**

- The `core/audit_log.py:202,292,464,491` citation is **verified accurate**: line 202 (`_hash`) and lines 464/491 (`record_intent`/`record_outcome`) use bare `json.dumps(..., sort_keys=True, default=str)`, while line 292 (checkpoint write) uses `json.dumps(..., sort_keys=True, separators=(",", ":"))` — two genuinely different, mutually inconsistent conventions in the same file, exactly as claimed. Good, precise citation.
- The array-order claim ("JCS itself does not reorder arrays," line 191) is **verified accurate** against RFC 8785's own text: "array element order MUST NOT be changed."
- **NEW-HIGH-3 (Unicode NFC claim is false):** Line 187 asserts "strings in Unicode NFC" as part of what RFC 8785/JCS specifies, and line 193–194 characterizes the whole procedure as "a real, existing, rigorously specified standard (not invented here)." This is factually wrong. RFC 8785 §3.2.3 explicitly rejects normalization: "JCS-compliant string processing does not take this into consideration... all components involved in a scheme depending on JCS MUST preserve Unicode string data 'as is'." JCS does *not* mandate NFC — it mandates the opposite (no normalization at all). The NFC requirement in this document is the document's own invented addition, misattributed to an external standard as if it were already-settled and non-discretionary. This is structurally the same failure mode H1/H2 were about — a self-authored decision dressed as a neutral, already-authorized fact — recurring here in a technical rather than policy register, in the very correction whose stated purpose was "not invented here." (It may well be a defensible engineering choice under §14 case 2, "implementation convenience" — but the document needs to *own* it as its own addition on top of JCS, not misattribute it to JCS itself.)

**M1 (Council-eligibility gate reframed as "proposed, not asserted") — GENUINELY FIXED.** Grep across the full document confirms the "eligible for Council review only if the first three passes PASS" language appears exactly once (§5, lines 297–304), correctly hedged, and nowhere else does the document treat it as settled. **Adequate.**

**M2 (`delegation_record` scope/ratification-authority capture) — GENUINELY FIXED.** Open question 3 (lines 329–341) quotes CR-013-DEC-1's actual requirement — "its scope and whether it includes ratification authority" — matching the decision record's text verbatim (`CR-013-DEC-1.md:28`), and the schema itself (§2, lines 94–97) is left honestly unresolved (bare string) pending that open question rather than prematurely committing to a shape. **Adequate.**

### Re-verification of prior-pass items (should be undisturbed, was checked not assumed)

- §7 five-properties mapping (design doc lines 151–160) matches `A5_CONTRACT.md:152-158` exactly.
- §9 planner-outcome vocabulary `{PROPOSE_ACTION, NO_ACTION_WARRANTED, ESCALATE_UNDEFINED}` and the "carries no independent weight" quote (design doc line 134) are verbatim-accurate against `A5_CONTRACT.md:197-201,214`.
- §10 response vocabulary `{RECOVER, NOTIFY, RECORD, ESCALATE}` matches `A5_CONTRACT.md:251-256`.
- Non-overlap reasoning is unchanged and still correctly co-gated with closure on `operational_domain.bounded`, consistent with CR-013-DEC-1's decidability condition (verbatim match at `CR-013-DEC-1.md:30` and design doc lines 33–37).

### Item 8 — new issue in the framing itself

**MEDIUM (new): the Revision note overclaims.** Lines 14–24's "All six are corrected in the text below" is not accurate given NEW-HIGH-1/2/3 above — two of the six corrections (H2, H4) contain their own defects introduced by the correction itself. This is exactly the kind of self-description that should not be taken at face value, which the task explicitly warned against, and it turned out to matter.

---

## Summary table

| # | Finding | Status |
|---|---|---|
| H1 | Catch-all closure pattern | Fixed, adequate |
| H2 | `author_expected_planner_outcome` authoritativeness | **Not fully fixed** — stale field name (line 207) + gating-bucket leak (§4.2/§5) |
| H3 | `input_vocabulary` structure gap | Fixed, adequate |
| H4 | Canonicalization determinism | **Partially fixed** — audit_log.py citation and array-order claim correct; Unicode-NFC-as-JCS claim (line 187) is false |
| M1 | Council-eligibility gate framing | Fixed, adequate |
| M2 | Delegation-record scope/ratification capture | Fixed, adequate |
| New | Revision note overclaims completeness | Disclosed here (MEDIUM) |

**Recommendation to whoever commissions the next pass**: fix line 207's field name, either decouple `author_expected_planner_outcome`'s vocabulary check from `closed_vocabulary_references`'s PASS/FAIL (or make explicit that it does not gate Council-eligibility) and correct line 187 to either drop the NFC claim or explicitly own it as a non-JCS addition. This review takes no position on whether the document should proceed toward implementation — that remains separately gated by `CR-013-DEC-1` regardless of this review's outcome.

---

# Pass 3

## Independent Review Report — G0 Design Checker Contract, Pass 3

**File reviewed:** `campaigns/A5-event-class-taxonomy/G0-design-checker-contract.md` (407 lines, current working-tree content, untracked/uncommitted)

**Verdict: FAIL**

The three defects the revision note claims to have fixed are *mostly* fixed — two cleanly, one only partially. The partial fix (H4/canonicalization) introduces a **new, previously-uncaught citation-accuracy defect in the exact same clause that was already corrected once for a citation-accuracy failure**, and the revision note asserts unconditional completeness ("All three are fixed here") that is not, in fact, true of that third item. Given this is pass 3 and the explicit instruction not to rubber-stamp, I am not rounding this up to PASS_WITH_DISCLOSED_GAPS: the gap is not disclosed anywhere in the document — I found it independently by reading the actual RFC text, which is precisely the failure mode this document exists to prevent.

---

### Finding 1 (this pass, MEDIUM-HIGH): RFC 8785 §3.2.3 misattributed for the Unicode-normalization quote — actual location is §3.1

Lines 204–208 (and the parallel setup at line 199):

> "Unicode strings are preserved exactly as submitted, with no normalization applied — this is not this design's own addition but JCS's own explicit position (**RFC 8785 §3.2.3**: JCS-compliant processing "does not take [Unicode normalization] into consideration... all components involved in a scheme depending on JCS MUST preserve Unicode string data 'as is'")."

I fetched the actual RFC 8785 text (rfc-editor.org, twice, independently, cross-checking section boundaries) and confirmed:

- The array-ordering quote ("array element order MUST NOT be changed") **is** correctly in §3.2.3 ("Sorting of Object Properties"). That half of the citation is accurate.
- The Unicode-normalization quote — the exact sentence the document reproduces verbatim, word for word, including "does not take this into consideration" and "MUST preserve Unicode string data 'as is'" — is **not** in §3.2.3. It is a Note at the end of **§3.1 ("Creation of Input Data")**. I verified this twice independently, including fetching the section boundary between 3.1 and 3.2 to confirm the Note falls inside 3.1, not 3.2.x.

So the document reuses the §3.2.3 locator for both quotes in one sentence, but only one of the two actually lives there. The *substance* of the Unicode claim is now correct (this genuinely fixes pass 2's finding that an earlier draft claimed JCS requires NFC normalization — it does not, confirmed against the primary source), but the *citation* is wrong. In a document whose stated purpose in this exact passage is to avoid "an invented technical claim dressed as an already-settled external fact," misattributing which section of the external authority actually says the thing is not a cosmetic slip — it's the same failure category (false attribution to a specific external locus) recurring a third time in the same clause, just narrower in blast radius than pass 2's finding (this time the words are right, only the address is wrong). This is a one-line fix (`§3.2.3` → `§3.1` for the Unicode sentence only), but it must actually be made, and the revision note's claim "All three are fixed here" is not accurate as it stands — item 3 is fixed in content, not in citation.

### Item 1 — stale `maps_to_planner_outcome` reference: CONFIRMED FIXED

Grepped the entire file. Two remaining occurrences, both lines 139 and 238, and both are unambiguously historical/narrative ("Renamed from `maps_to_planner_outcome` in v1...", "...found this section still named the pre-rename field, `maps_to_planner_outcome` — both are fixed here"). No remaining place treats `maps_to_planner_outcome` as a live field name. The schema (line 128) and the §5 output contract (line 336) both correctly use `author_expected_planner_outcome` only. Clean.

### Item 2 — `advisory_field_conformance` kept out of the Council-eligibility gate: CONFIRMED FIXED, consistently

Traced every occurrence (lines 234–246, 326–350). §4.2 states the field is checked separately and explicitly excluded from the three gating passes; the §5 output schema lists it as a fourth, independent field distinct from `closed_vocabulary_references`; and the M1 paragraph (lines 341–350) explicitly enumerates only `structural_conformance`, `closed_vocabulary_references`, and `internal_reference_integrity` as the three Council-eligibility gates, then separately reiterates `advisory_field_conformance` is "deliberately NOT one of the three." No place in the document conflates it with `closed_vocabulary_references` or otherwise lets it gate eligibility. Clean and consistent throughout.

### Item 3 — H4 canonicalization misattribution: PARTIALLY FIXED (see Finding 1 above)

Content now correct; citation location wrong. Not a clean fix.

### Cross-checks against primary sources (all independently re-verified this pass)

- **`A5_CONTRACT.md` §7** (lines 146–178): five required properties match the document's §3 mapping 1:1. Accurate.
- **§9** (lines 195–245): closed planner-outcome vocabulary and the "self-report... carries no independent weight" language match exactly.
- **§10** (lines 247–336): closed response vocabulary matches exactly.
- **§11** (lines 337–426): the two-stage ELIGIBILITY/AUTHORITY sequencing matches precisely, including "AUTHORITY is reached only if [ELIGIBILITY] resolves to Eligible."
- **§14** (lines 581–632): PARK/`ESCALATE_UNDEFINED` disposition for missing/undelegated values matches §1's citation.
- **§32** (lines 1229–1248): independent-reviewer model supports the document's repeated "requires independent adversarial review" framing.
- **`CR-013-DEC-1.md`**: confirmed genuinely gates implementation/ratification separately from design; delegation-record language matches Open Question 3 verbatim in substance.
- **`campaigns/A5-pipeline-wiring/G0-design.md` §0** (lines 11–32): the "calcifying into a de facto, never-actually-authorized taxonomy" warning matches the document's H1 rationale.
- **`core/audit_log.py`**: lines 202 and 464/491 use bare `json.dumps(..., sort_keys=True, default=str)`; line 292 uses `json.dumps(..., sort_keys=True, separators=(",", ":"))`. Confirmed, still current.
- **Precedent claims** (`RECOVERY_AUTHORIZER_RESOURCE_KEY`, exit codes 7/8, `CampaignStateStore`): all verified to exist genuinely in the repo.

### Other re-verified items, all still holding up

- H3 disclosure: still correctly reports `UNDECIDABLE` even under `bounded: true`. No regression.
- M1 framing: still correctly described as this document's own proposed rule, not something `CR-013-DEC-1` itself specifies.
- §5 JSON example vs. §4.2 prose: field names now consistent.
- Revision note: mostly accurate and appropriately hedged in tone, but its closing sentence "All three are fixed here" is a flat, unconditional completeness claim not fully true given Finding 1.

### No other new defects found beyond Finding 1

Checked the ECMA-262/number-serialization claim against RFC 8785 §3.2.2.3 for completeness — it's a fair, uncited paraphrase, not a specific section-locator claim, so it carries no comparable risk.

---

### Recommendation

This is a one-line, mechanical fix (change the section locator for the Unicode-normalization sentence from §3.2.3 to §3.1; leave the array-ordering §3.2.3 citation as is, since that one is correct). It does not require another full design rethink. But as instructed, I'm not passing it as-is: the revision note's claim of complete resolution is not accurate, and letting a third round of citation imprecision through unflagged — in the one paragraph that already burned credibility on exactly this axis — would defeat the purpose of this review. Recommend one more, narrowly-scoped pass to fix this single citation, after which I would expect a clean PASS on the substance already re-verified above. As always, this recommendation is about document readiness only — proceeding to implementation (G2) remains separately gated by `CR-013-DEC-1` regardless of this document's disposition.

---

## Disposition after Pass 3

The single citation-locator error (§3.2.3 → §3.1) was corrected immediately, same session, in the design document itself. No fourth review pass was commissioned before this was first routed to Council — three independent passes, each re-verifying the prior pass's fixes against primary sources (including a direct fetch of RFC 8785's actual text) rather than trusting self-reported completeness, was judged sufficient evidence for Council to make its own disposition, given the sole remaining Pass-3 finding was a citation address, not a substantive claim.

Council (`CR-014-DEC-1`) disagreed with that judgment, correctly: the post-Pass-3 correction had never itself been independently examined, and treating it as clean without that step would have been exactly the self-certification `A5_CONTRACT.md` §32 exists to prevent. Council required one fresh, uninvolved review of the exact corrected artifact before implementation authorization could even be considered. That review is Pass 4, below.

---

# Pass 4 (fresh, uninvolved reviewer, per Council `CR-014-DEC-1`)

## Independent Adversarial Review — G0 Design: Event-Class Taxonomy Checker Contract

**Document reviewed**: `campaigns/A5-event-class-taxonomy/G0-design-checker-contract.md` (421 lines, current committed state)
**Reviewer status**: Fresh, uninvolved — no reliance on this file's prior findings; every claim below independently re-derived from primary sources.

## VERDICT: PASS_WITH_DISCLOSED_GAPS

No HIGH or CRITICAL findings. No event-class content authored anywhere. Both load-bearing external citations (RFC 8785, `core/audit_log.py`) verified accurate against primary sources. No regressions found in the previously-corrected boundary/gating issues (advisory-field non-gating, closure UNDECIDABLE reporting). Five LOW/LOW-MEDIUM completeness gaps disclosed below.

---

## 1. Content-authoring check (the single most important item) — CLEAR

Read every field description, example, and prose aside in the document. Also ran a targeted grep for domain-specific vocabulary (disk/cpu/memory/timeout/crash/outage/latency/deadlock/corrupt/network partition/restart loop/oom/http 5xx/database connection/certificate expiry) across the file — zero matches. Every `e.g.` in the document (lines 168, 214, 294, 323, 371, 399) illustrates a *schema/mechanism* choice (naming precedent, array-order-significance, closure semantics, sub-language grammar, delegation-record structuring) — none suggest event-class content. `event_classes` remains genuinely empty/schema-only throughout. **No violation.**

## 2. Schema soundness (§2)

Cross-checked every field referenced in §3, §4.1–§4.4, §5, and §6 against §2's declared schema — names and types match consistently (`operational_domain.bounded`, `operational_domain.input_vocabulary`, `permitted_responses`, `author_expected_planner_outcome`, `content_digest`, `class_id`, `delegation_record`, `ratification.ratified_by`). No dangling references, no renamed-but-not-updated fields (the v1→v2 `maps_to_planner_outcome`→`author_expected_planner_outcome` rename is applied consistently everywhere I checked — §2, §4.2, §5, no stale occurrences of the old name found via search).

Three genuine completeness gaps found (detailed in §6 below), none rising to a correctness or content violation.

## 3. A5_CONTRACT.md citation verification — all accurate

| Doc's claim | Verified against | Result |
|---|---|---|
| §7's five required properties, verbatim list | `A5_CONTRACT.md:152-158` | Exact match |
| §7's `ESCALATE_UNDEFINED` fallback for non-matching conditions | `A5_CONTRACT.md:160-165` | Accurate |
| §9: self-report "carries no independent weight" | `A5_CONTRACT.md:229` — exact phrase | Verbatim match |
| §9 closed outcome vocabulary `{PROPOSE_ACTION, NO_ACTION_WARRANTED, ESCALATE_UNDEFINED}` | `A5_CONTRACT.md:199-201` | Exact |
| §10 closed response vocabulary `{RECOVER, NOTIFY, RECORD, ESCALATE}` | `A5_CONTRACT.md:253-256` | Exact |
| §11 two-stage ELIGIBILITY (`load_objectives()`) → AUTHORITY (`run_planning_cycle()`) | `A5_CONTRACT.md:347-353, 371-377` | Accurate |
| §14 missing/ambiguous value → `PARK`/`ESCALATE_UNDEFINED` | `A5_CONTRACT.md:616-620` | Accurate paraphrase |

No misquotes or misattributions found.

## 4. RFC 8785 citation verification — all accurate (extra scrutiny applied, per the task's explicit flag about the prior twice-wrong citation)

Fetched RFC 8785's primary text directly (both the HTML rendering and the plaintext `.txt` version, to cross-check against summarization artifacts).

- **§3.2.3, array ordering**: RFC 8785 §3.2.3, titled "Sorting of Object Properties," states verbatim: *"JSON array data MUST also be scanned for the presence of JSON objects (if an object is found, then its properties MUST be sorted), but array element order MUST NOT be changed."* The document's quote "array element order MUST NOT be changed," cited to §3.2.3, is **verbatim and correctly located**.
- **§3.1, Unicode preservation**: RFC 8785 §3.1, "Creation of Input Data," states verbatim: *"JCS-compliant string processing does not take this into consideration. That is, all components involved in a scheme depending on JCS MUST preserve Unicode string data 'as is'."* The document's two quoted fragments — "does not take [Unicode normalization] into consideration" and "all components involved in a scheme depending on JCS MUST preserve Unicode string data 'as is'" — are **both verbatim and correctly located in §3.1**, not §3.2.3. This is exactly the citation the task flagged as previously wrong twice; on independent verification it is now correct.
- **UTF-16 code-unit key sorting**: confirmed present in §3.2.3 ("Property name strings to be sorted are formatted as arrays of UTF-16 code units...").
- **Number format**: the document's paraphrase ("shortest-round-trip form") is a fair non-quoted characterization of §3.2.2.3's requirement (ECMA-262 §7.1.12.1 Note 2 enhancement, the standard shortest-round-trippable serialization) — no citation risk since it isn't presented as a direct quote.

**Conclusion: the v3 correction holds up under independent primary-source verification. No misattribution found.**

## 5. `core/audit_log.py` citation verification — accurate

Read the live file. The cited lines:
- `core/audit_log.py:202` — `blob = prev + json.dumps(fields, sort_keys=True, default=str)` (bare `sort_keys=True`, default separators)
- `core/audit_log.py:292` — `encoded = json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n"` (adds explicit `separators`)
- `core/audit_log.py:464` — `json.dumps(payload, sort_keys=True, default=str)` (bare, matches the 202 convention)
- `core/audit_log.py:491` — `json.dumps({"result": result}, sort_keys=True, default=str)` (bare, matches the 202 convention)

The document's claim — "two different, mutually inconsistent `json.dumps` conventions in the same file (one bare `sort_keys=True`, one adding `separators=(",", ":")`)" — is **accurate**: three call sites use the bare/whitespace-including convention, one uses the compact-separator convention, and none of the four addresses array order or Unicode normalization. **Citation verified correct.**

## 6. Closure/non-overlap decidability (§4.4) — sound and appropriately conservative

The reasoning that `operational_domain.input_vocabulary` (a flat, unstructured string list per §2) cannot support "value combination" enumeration without first being restructured into named variables with per-variable domains is correct as a reading of the schema — there is genuinely no Cartesian-product structure in a flat `["<string>", ...]` list. The document reports `UNDECIDABLE` unconditionally today (regardless of `bounded: true/false`) pending two disclosed prerequisites (input_vocabulary restructuring + an eligibility_conditions sub-language), which is the honest position and matches CR-014-DEC-1's explicit condition that "closure and non-overlap must remain UNDECIDABLE wherever the present design supplies no sound algorithm." No overclaiming found.

Minor nitpick (LOW, not a defect): §4.4's own section header, "decidable ONLY under an explicit precondition," slightly overstates what the body then correctly walks back — satisfying `bounded: true` is necessary but not currently sufficient for decidability. The body text is honest and controls; only the heading is loosely worded.

## 7. `author_expected_planner_outcome` advisory-only status — consistent, no regression

Traced through all three touchpoints:
- §2 schema comment: explicitly advisory, "never treated as authoritative by any checker pass or any future runtime consumer."
- §4.2: vocabulary-checked separately, explicitly excluded from the three Council-eligibility-gating passes.
- §5 output contract: `advisory_field_conformance` is a distinct field from the three gating fields (`structural_conformance`, `closed_vocabulary_references`, `internal_reference_integrity`), and the prose directly beneath the JSON block states it is "deliberately NOT one of the three gating passes."

No checker pass or output field lets this advisory field gate anything an authoritative field gates. **No regression found on this specific previously-corrected defect.**

## 8. CR-013-DEC-1 / CR-014-DEC-1 condition compliance

Re-read both decisions' `CONDITIONS` fields in full against the design text:
- **CR-013-DEC-1**: artifact-form elements (version/digest, bounded operational-domain declaration, authorship provenance, delegation record, ratification record) all present in §2's schema; the fail-closed closure rule is honored (§4.4); no substantive policy value is invented anywhere I could find (NOTIFY-triggering, priority ordering, etc. are all correctly left to the governing contract or explicitly flagged as open).
- **CR-014-DEC-1**: this review itself satisfies the "fresh, uninvolved reviewer inspecting the exact current artifact" condition. The post-Pass-3 RFC correction is independently verified above (§4). No regressions found in the previously-corrected boundary/gating issues (§7 above).

One item worth flagging for Council's explicit attention rather than as a defect: §5 proposes that Council-eligibility be gated on three PASS results, and is careful to hedge this as "this document's own proposed procedural rule... subject to Council's own confirmation or revision, not settled by this design." CR-014-DEC-1's forward-looking condition on any *future implementation request* is to "avoid encoding a restriction on Council's ability to inspect submissions" — this §5 proposal is precisely the shape of thing that condition anticipates, and while the design document itself does not assert it as settled (so it is not a violation as written), an implementer must not silently promote this proposal to binding behavior without Council's own sign-off. Recommend this be called out explicitly when any implementation authorization request is made.

## 9. Other findings (all LOW / LOW-MEDIUM, disclosed gaps — not violations of the content-authoring or authority boundaries)

- **Finding A (LOW-MEDIUM)** — `campaigns/A5-event-class-taxonomy/G0-design-checker-contract.md:187-196` (§4.1 "Structural conformance"): as literally enumerated, this pass's checks are scoped to `event_classes` entries, `class_id` uniqueness, and `content_digest` matching. It never explicitly commits to validating presence/type of the top-level fields §2 itself marks "required" (`taxonomy_version`, `operational_domain.description`, `operational_domain.bounded`'s own presence/type — load-bearing for §4.4's branch — `authorship.author`, `authorship.authored_at`). A pass titled "pure schema validation" would naturally cover the whole document; as worded it's ambiguous whether it does. Not a policy or content issue — a specification-completeness gap worth tightening before implementation.
- **Finding B (LOW)** — `G0-design-checker-contract.md:333-349` (§5 output contract, `findings` shape `{"class_id","field","problem"}`): presumes every finding is scoped to one event class, but at least the `content_digest` check (§4.1) is inherently document-level, not class-scoped — and would be joined by any top-level checks from Finding A. The contract doesn't specify how a document-level finding is represented (nullable `class_id`?).
- **Finding C (LOW)** — §5's document-level scalar fields (`structural_conformance`, `closed_vocabulary_references`, `advisory_field_conformance`) are computed over per-class-level checks (each `event_classes` entry has its own conformance), but the aggregation rule (presumably AND-across-all-classes) is never stated. Likely an "implementation convenience" under `A5_CONTRACT.md` §14 case 2 (no consequential effect on substance), but left implicit.
- **Finding D (informational)** — see §8 above, the §5 Council-eligibility-gate proposal.
- **Finding E (LOW, wording nitpick)** — see §6 above, §4.4's section heading.

## Summary

This is a well-constructed, honestly-scoped design document. Every specifically-flagged risk area — content-authoring leakage, the RFC 8785 citation (twice-wrong in a prior draft), the `core/audit_log.py` citation, the closure/non-overlap decidability claim, and the advisory-field gating boundary — checks out clean under independent, from-scratch verification against primary sources. The five disclosed gaps are genuine but minor specification-completeness issues appropriate to flag for the next design iteration or implementation round, not defects that should block this review from closing cleanly.

**I do not recommend proceeding to implementation on the basis of this review alone** — per CR-014-DEC-1, implementation authorization is a separate Council gate regardless of this review's outcome, and this review's role is limited to certifying the design artifact itself.

---

## Disposition after Pass 4

Satisfies `CR-014-DEC-1`'s condition for a fresh, uninvolved review of
the exact current artifact. `PASS_WITH_DISCLOSED_GAPS`, no HIGH or
CRITICAL findings, no regressions, both previously-fragile citations
(RFC 8785, `core/audit_log.py`) independently re-confirmed accurate.
Routed back to Council for the implementation-authorization decision
`CR-014-DEC-1` reserved for after a clean fresh review — see Council
request `JARVIS-A5-CAMPAIGN-CR-015` and its decision.
