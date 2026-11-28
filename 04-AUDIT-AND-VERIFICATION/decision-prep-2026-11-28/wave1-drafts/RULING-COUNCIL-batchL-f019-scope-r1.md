### F-019-scope

RULING: EDIT option (b). Keep the approved runtime change limited to snapshotting `allowed_means` and `high_risk_means` as `frozenset`. Correct both immutability claims in the same PR. The complete file scope is:

- `CLAUDE.md` — Replace “plus `core/planner.py`'s type-level-immutable `AuthorityEnvelope`” at line 137 with “plus construction-time `frozenset` snapshots of `allowed_means` and `high_risk_means` in `core/planner.py`'s `AuthorityEnvelope`”.
- `01-CORE-ENGINE/core/planner.py` — Retain the runtime change at `f86bf22`. Replace the `AuthorityEnvelope` docstring with “Operator-supplied authority in a frozen dataclass. Construction snapshots `allowed_means` and `high_risk_means` as `frozenset`. `allowed_scope` and `resource_limits` retain the supplied objects.” Reflow to the existing line width.
- `01-CORE-ENGINE/tests/test_a2_bounded_planning.py` — Retain the focused tests at `f86bf22`.

Reasons:

- Batch H authorized snapshots for the two named fields and flagged the broader immutability claim. Batch J reaffirmed that scope. [Batch H ruling:13](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/wave1-2026-11-28/RULING-COUNCIL-batchH-medium-r2.md:13), [Batch J ruling:93](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/codex-2026-11/COUNCIL-batchJ-protected-fixes-r1/RESULT.md:93)
- The independent review confirmed both snapshots, preservation of the built-in high-risk cap, and three regression cases that failed at `87aaf21` and passed at `f86bf22`. The Windows and Linux full-suite counts were supplied to the reviewer. [Independent review:2](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/codex-2026-11/R-f019-fix-r1/RESULT.md:2)
- The sole blocker was the whole-envelope claim in `CLAUDE.md`. The class docstring makes the same claim, while construction snapshots only the two named fields. Correcting both addresses the discrepancy at both locations. [Independent review:1](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/codex-2026-11/R-f019-fix-r1/RESULT.md:1), [CLAUDE.md:137](/D:/jarvis-work/f019-fix/CLAUDE.md:137), [planner.py:68](/D:/jarvis-work/f019-fix/01-CORE-ENGINE/core/planner.py:68)
- `resource_limits` uses ordered pairs with first-match lookup, and both remaining fields feed the planning fingerprint. Changing their representations would require separate compatibility evidence. [planner.py:87](/D:/jarvis-work/f019-fix/01-CORE-ENGINE/core/planner.py:87), [planner.py:303](/D:/jarvis-work/f019-fix/01-CORE-ENGINE/core/planner.py:303)

Conditions:

- Claude applies the two wording edits in the same PR and obtains independent re-review of the revised head. The reviewer verifies the three-file scope and confirms that the delta from `f86bf22` is documentation only.
- Javed checks mutation isolation for both fields, existing caller compatibility, and preservation of the built-in high-risk set. Only Javed may merge after his review and approval. Direct pushes to `master` are prohibited.
- Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed). Aditya may overrule.

Dissent / risks:

- Caller-owned mutable inputs can still change `allowed_scope` or `resource_limits` after construction. Reopen runtime scope if a supported caller supplies either field as a mutable input or if an approved requirement depends on snapshots of both. Any extension should preserve lookup and fingerprint behavior. [Independent review:1](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/codex-2026-11/R-f019-fix-r1/RESULT.md:1), [planner.py:87](/D:/jarvis-work/f019-fix/01-CORE-ENGINE/core/planner.py:87), [planner.py:303](/D:/jarvis-work/f019-fix/01-CORE-ENGINE/core/planner.py:303)

| Item | Ruling |
|---|---|
| F-019-scope | EDIT option (b). Keep the two-field runtime fix and correct `CLAUDE.md` and the class docstring in the same PR. |

COUNCIL: DONE