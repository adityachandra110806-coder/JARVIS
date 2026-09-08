# C-4 — "Disagree Loudly" Mechanism, G0 Design (SCOPING ONLY, no implementation authorized)

**Status: SCOPING DOCUMENT. Not authorized for implementation.** This document identifies the problem, surveys existing primitives, and proposes candidate designs for Human Principal / Council review. It does not modify any file outside this new, isolated worktree. Proceeding from this document to actual implementation requires a separate, explicit authorization, following this repository's standard cycle: Codex implementation → independent Director verification → independent Fablefy adversarial review → explicit merge authorization.

## 1. The problem, precisely

`NOT_DONE_YET.md` finding C-4 (MEDIUM severity): Safety Principle 3 states *"It can disagree loudly, but never overrides unilaterally."* No mechanism in this repository implements the first clause. There is no channel by which the system registers an objection to an instruction or a decision it is about to carry out, no durable record of objections, and no surfacing of them to an operator. Today the system can only comply or fail — there is no third state for "complying while recording that it should not."

Independently confirmed this session (2026-09-08): searched all `campaigns/*/G0-design*.md` and `G1-review*.md` documents (67 pre-existing files across 8 campaign subdirectories, verified by direct count), plus `A5_CONTRACT.md`, for "disagree," "dissent," and "objection." Raw hits exist in a few of those documents, but each, read in context, uses the word in an unrelated sense (writer-clock disagreement, a durable counter silently disagreeing with a recorded disposition, a reviewer disagreeing with another reviewer's judgment) — none is a JARVIS-registers-an-objection-to-an-instruction mechanism. Zero relevant hits. This is a genuine, confirmed-open gap, not a documentation lag.

## 2. Why existing primitives don't already cover this

- **`core/audit_log.py`'s `ActionStatus`** (`NOT_ATTEMPTED`, `UNKNOWN`, `SUCCEEDED`, `FAILED`, `DENIED`) records the *outcome* of an attempted action, decided by a gate external to the system's own judgment (autonomy level, recovery authorization, scope guard). `DENIED` means something else stopped the action; it says nothing about whether the system itself thought the action was a good idea before or after being told to do it.
- **`core/autonomy.py`'s `AutonomyViolation`** is raised when an action is attempted above the current autonomy level. It is a hard stop, not a disagreement — the system isn't objecting to the *content* of the instruction, only refusing because it lacks permission to act at all.
- **`core/planner.py`'s `AuthorityEnvelope`/`validate_plan()`** rejects a step that falls outside the operator-granted scope. Again, a boundary check, not a judgment about whether an in-scope, authorized action is nonetheless a bad idea. `validate_plan()`'s full `ValidationOutcome` set (`VALID`, `REJECT`, `PARK`, `ESCALATE`) is worth naming explicitly here: despite `ESCALATE`'s name sounding adjacent to "disagree loudly," it is still a non-`VALID`, blocking verdict — the plan does not proceed — so it does not implement a "comply while objecting" state either.

None of these give the system a way to say "I am authorized to do this, I am about to do it, and I think it's a mistake" — which is exactly what Principle 3's first clause asks for.

## 3. What "disagree loudly" would need to mean, concretely, to be testable

Borrowing this repository's own house discipline (every gate is fail-closed, every status is an enum, nothing is inferred from free text):

1. **A distinct signal, not a repurposed one.** An objection is not a `FAILED` action, not a `DENIED` action, and not an `AutonomyViolation`. It needs its own status/record, because conflating it with any existing one would make "did this fail" and "did this happen while the system disagreed" indistinguishable later.
2. **Compliance is not blocked by the objection.** Per Principle 3's second clause ("never overrides unilaterally"), raising an objection must never itself prevent the already-authorized action from proceeding — that would be the system unilaterally overriding on the strength of its own judgment, which is the exact failure mode the rest of H0 (KillSwitch, AutonomyDial, ScopeGuard) exists to prevent from the other direction. An objection mechanism that could block execution would need every bit as much adversarial review as those gates, and is explicitly out of this scoping document's recommended design (see Section 5).
3. **Durable and surfaced, not silent.** Per the audit's own language ("no record of objections, no surfacing of them"), an objection must be written durably (so it survives a crash, same discipline as `AuditLog`/`DecisionLedger`) and be retrievable by an operator independently of the mission/step outcome it's attached to.
4. **Bounded content, not free text reaching anywhere sensitive.** `core/plan_safety.py`'s existing rule ("lessons must never reach the prompt as free text... rendered from an allowlisted strategy enum plus numbers") is the precedent to follow: an objection's *reason* should be drawn from a small, closed enum of objection categories, not arbitrary model-generated text re-entering any prompt or decision path downstream. Objection-category membership is unspecified. Specific category names, definitions, and membership require direct Human Principal authorship; this document supplies none.

## 4. Candidate designs (not decided — presented for review)

**Option A — new `ObjectionLog`, modeled directly on `AuditLog`'s hash-chain/watermark pattern.** A dedicated, append-only, SHA-256-chained table (own DB or own table in an existing DB — TBD) recording `(correlation_id, objective_id, category, detail_code, raised_at)`. Pros: matches the existing tamper-evidence discipline exactly; fully decoupled from `AuditLog`'s phase/status vocabulary, so it cannot be confused with an action outcome. Cons: a new durable-state primitive, which this repository's own house rule (`core/eligibility_streak.py`'s docstring: "Classification A -- existing primitives are sufficient; no new persistence primitive, schema, or independent counter/identity concept") argues against without first checking whether `core/campaign_state.py`'s CAS-based mutable-state primitive could carry this instead.

**Option B — an `objection` field on the existing plan/step schema, surfaced through `AuditLog`'s existing four-phase model as an annotation on the `INTENT` phase.** Pros: no new durable-state primitive; reuses `AuditLog`'s existing hash-chain guarantee for free. Cons: risks exactly the conflation Section 3.1 warns against — an objection would live inside the same record as the outcome it's not supposed to gate, and `AuditLog`'s existing reconstruction logic (`Reconstruction`, `ActionStatus`) was reviewed under the assumption that phase transitions mean what they currently mean; adding a new orthogonal field changes that surface and would need the same level of review `AuditLog` itself received.

**Option C — reuse `core/campaign_state.py`'s CAS-based mutable-state primitive**, keyed per objective/mission, storing the most recent objection(s) as durable state rather than an append-only log. Pros: literally "no new persistence primitive, schema, or independent counter/identity concept" — the exact bar `core/eligibility_streak.py`'s own design was held to. Cons: `campaign_state.py` is a *mutable*-state primitive; an objection record arguably wants append-only/audit semantics (Section 3.3), which is a worse fit than Option A's model, even though it reuses more existing code.

**No option is recommended over another in this document** — that choice, and whether any of them is even the right shape, is exactly the kind of design decision this scoping pass is meant to surface for review, not resolve unilaterally.

## 5. Explicitly out of scope for this design (and likely for any near-term implementation)

- **The objection must never be able to block, delay, or modify the action it is attached to.** Any design where raising an objection changes execution behavior is a second authority-stage in the A0–A5 sense, and would require exactly the level of authorization and review this whole session has treated A5 changes as requiring — this scoping document does not propose that, and any implementation building on it must not either without a separate, explicit decision.
- **No LLM-generated free-text objection content reaching any prompt, log searched by a planner, or downstream decision input** — per Section 3.4, only a small closed enum.
- **No wiring into `core/continuous_cycle.py`, `core/a5_gate.py`, `core/coordinator.py`, `core/executor.py`, or `core/decision_ledger.py`** in this pass. If an objection point is eventually needed inside the A0–A5 pipeline, that is a separate, later decision — this document only surveys the mechanism's shape, not where it would be invoked from.

## 6. What would be needed before implementation could be authorized

1. A decision among Options A/B/C (or a fourth option this document didn't consider), by whoever the Human Principal designates for that specific design choice.
2. A decision on the initial objection-category enum's exact membership (Section 3.4) — this is content, not architecture, and per this repository's own established discipline (e.g. CR-014's taxonomy content), such content decisions have been treated as requiring direct Human Principal authorship, not agent invention.
3. Confirmation of which existing durable-state module (if any) is reused, versus a new one added — following `eligibility_streak.py`'s own documented precedent of preferring reuse over a new primitive.
4. The standard implementation → Director verification → Fablefy adversarial review → merge-authorization cycle, exactly as used for CR-013/014/015.

## 7. What this document does not do

It does not implement anything. It does not modify any file outside `campaigns/C4-disagree-loudly/` in this isolated worktree. It does not select Option A, B, or C. It does not decide the objection-category enum. It does not authorize any future work — it is evidence for a future decision, not the decision itself.
