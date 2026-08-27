# G0-design-v4 — Correcting the Justification for Accepting the Abandon/Recover TOCTOU

Status: **DESIGN RECORD CORRECTED** (no code change; the decision
itself is unchanged, only its stated justification)

**Supersedes**: nothing is retracted or deleted from `G0-design-v3.md`
— that artifact remains the historical record of what was decided and
when. This corrects the *reasoning* given there for Question 1, per
`G3-review-v3.md`'s item 4 finding.

## What was found

`G0-design-v3.md`'s Question 1 justified accepting the orphaned
`DecisionLedger` commit by citing an "existing precedent" from this
campaign's original architectural investigation (Attack 7): that a
campaign reaching a `terminal` lifecycle state while its registration
remains `DecisionLedger` `COMMITTED` was "correct, expected behavior."

An independent review (`G3-review-v3.md`, relaying its own reviewer's
specific, evidenced judgment) found this citation doesn't actually
apply:
1. `G0-design.md` §1 itself scopes this module as excluding "A5's full
   contract-level campaign lifecycle vocabulary" — the cited Attack-7
   precedent was about that separate, unbuilt system, not this
   module's own `registering`/`registered`/`terminal` machine.
2. Within this module, a `REGISTERED` row can never become `terminal`
   at all — `abandon_stuck_registration()` unconditionally no-ops
   once `state != REGISTERING` (this is directly checkable in
   `core/campaign_registration.py` and was empirically confirmed).
   The literal sequential scenario the cited precedent describes
   (register, stay registered for a while, later become terminal)
   cannot occur in this module for one `resource_key`.
3. The TOCTOU case is structurally different in a way that matters:
   `is_authorized()` is `False` for the *entire lifetime* of the
   affected campaign in the TOCTOU case — it is never briefly `True`
   the way the cited precedent's scenario implies. "A fact that was
   real for a while, then something else happened" is not the same
   claim as "a decision-in-progress was immediately overridden by a
   competing action before it was ever realized."

## Corrected justification

The decision from `G0-design-v3.md` (accept the `DecisionLedger`
commit as retained; fix only the return value; do not build a
lease/mutex to eliminate the race) **stands, on narrower and more
directly-checkable grounds** than originally stated:

1. **`is_authorized()` — the one sanctioned consumer boundary — never
   returns a false positive under this race.** This has now been
   independently verified, empirically, by every review round that
   has touched this code: `G3-review-v2.md` (30/30 natural-timing
   trials), `G1-review-v4.md` (deterministic + natural-timing), and
   `G3-review-v3.md` (roughly 250 cumulative trials across its own
   items 1 and 2). This is direct evidence about *this system*, not an
   analogy to a different one.
2. **Nothing in this repository currently consumes `DecisionLedger`
   directly for this purpose.** `G3-review-v3.md`'s item 3 confirmed,
   by repository-wide search, that no production code outside this
   module's own tests reads `campaign_registration`'s `DecisionLedger`
   rows at all, and the two other real `DecisionLedger` consumers (A1,
   A2) use entirely disjoint `decision_id` namespaces. There is no
   live path today by which the orphaned commit could mislead
   anything.
3. **Eliminating the race outright would require a lease/mutex
   mechanism this primitive does not provide** — the same "lease vs.
   generation semantics" question the original design campaign
   explicitly left unresolved, and building it now would be exactly
   the kind of unauthorized architectural expansion this campaign has
   repeatedly declined to do inside a narrow bugfix revision.

This is a **narrower** claim than `G0-design-v3.md`'s original
wording — it does not claim the orphaned commit is philosophically
"correct" by analogy to a different, unbuilt system; it claims only
that the one property that matters (`is_authorized()` never leaks) has
been directly, repeatedly verified, and that nothing today depends on
`DecisionLedger` being free of it.

## Required correction to `core/campaign_registration.py`'s docstring

The "Disclosed limitation" section currently cites the same overstated
precedent language. It must be corrected to the narrower justification
above as part of `G2-v4` (tracked there, not here — this artifact is
the design record; the code correction is an implementation action).

## No other change

`core/campaign_state.py`, the TOCTOU fix's actual behavior, and every
test are unaffected by this correction.
