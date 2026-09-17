# G0 Design — F-042: harden the A3 (`core/executor.py`) isolation boundary without activating it

**Status: design only. Implementation NOT authorized by this document.** Council's SS128(c) ruling
(`HANDOVER.md:11601`, 2026-09-14) authorized exactly this: *"harden the boundary without activating
A3... Authorize design of an explicit architectural restriction plus an automated
dependency/reachability regression check. Maintained invariant: A3 remains an isolated bounded
demonstrator; operational A5 execution must use the governed MissionRunner path. A comment alone
doesn't close this — the check must detect direct/transitive wiring and demonstrably fail on a
forbidden dependency. No runtime bypass, blanket-disabling assertion, deletion, or H0 retrofit is
approved here."* This document proposes a concrete design satisfying that ruling; per the
established G0→G1→Council→Worker→G1→Council gate sequence used for F-041, F-009, F-014, and F-040,
it must itself pass independent review and receive a separate Council implementation-authorization
ruling before any code changes are made.

## 1. Re-verified problem statement

Independently re-confirmed by direct `grep`/read (not trusted from the FINDINGS.md row or the SS128
ruling text alone), 2026-09-15:

- `core/coordinator.py` (imports at lines 75-79), `core/continuous_cycle.py` (lines 105-118),
  `core/mission_runner.py` (lines 123-131), and `core/route_entrypoint.py` (lines 181-198) — the
  four modules that together form the real, production dispatch chain from A5 cycle evaluation
  through to a dispatched step — contain **zero** reference to `core.executor` in their import
  statements, direct or otherwise.
- `core/executor.py` itself (`execute_plan()`, full file read, 277 lines) uses only
  `core.idempotency` and `core.planner` — neither of which is itself in the reverse-reachable set
  from the four production entrypoints back to `core.executor` (confirmed: `core.idempotency` and
  `core.planner` are both imported *forward* by production code, but nothing production-side
  imports *back* into `core.executor`).
- **Correction (2026-09-15, G1 review round 1, finding #4):** the only importers of `core.executor`
  anywhere in the tracked tree are its own dedicated tests — this document's first draft named only
  `tests/test_a3_bounded_execution.py:18-19`, missing `tests/_a3_execute_worker.py:11` (the A3
  real-subprocess-kill test's worker script) and `tests/test_review_regressions.py:191`. All three
  are test-only; the substantive claim (zero production importers) is unaffected, but the citation
  needed completing.
- **Currently this boundary is preserved by absence of a caller, not by an explicit guard** — this
  matches the FINDINGS.md F-042 row's own framing and is not disputed here.

## 2. A directly relevant, reusable precedent already exists in this repo

`tests/test_a3_bounded_execution.py:359-384`
(`test_case_l_executor_import_closure_has_no_external_execution_capability`) already implements a
**transitive AST-based import-closure walker**: starting from `core/executor.py`, it recursively
parses every `core.*`-prefixed import it finds (via `ast.parse`/`ast.walk`, no actual module
execution/import needed), and asserts the accumulated closure never touches `subprocess`, `socket`,
`urllib`, or `http`, and never calls `eval`/`exec`. This is exactly the "walk the import graph,
don't just grep one file" technique F-042's ruling requires — it already exists in this repo for
the *outbound* direction (what can `core.executor` reach). F-042 needs the same technique used
*inbound* (can anything reachable from production reach `core.executor`), which the existing test
does not do and was never asked to do.

## 3. Proposed design

### 3.1 Explicit architectural restriction (documentation/declaration, not runtime code)

Add a formally recorded invariant, in the same style as `capabilities/local_dispatcher.py`'s
existing `DECISION_RECORD` constant and `core/tool_registry.py`'s module docstring
("No new risk-tier content is invented here...") — a **module-level, data-only declaration**, not
a runtime check embedded in `core/executor.py`'s own execution path (avoiding exactly the "H0
retrofit"/"runtime bypass" Council ruled out — this file is never imported by production code, so
nothing at import time or call time changes for `core/executor.py` itself):

**Correction (2026-09-15, G1 review round 1, finding #3):** the snippet below was originally
described as inserted "near the top, after the existing module docstring." `core/executor.py:33`
places `from __future__ import annotations` immediately after the docstring — a future-import
statement must be the first statement in the module other than the docstring itself, so a module-level
assignment inserted *before* it would be a `SyntaxError`. The constant must be placed *after* line 33
(and after the existing `import`/`from core...` block, by ordinary style, though that's not a
correctness requirement the way the future-import ordering is):

```python
# core/executor.py, appended after the existing imports (must come after the
# `from __future__ import annotations` statement at line 33, not before it —
# a future-import must be the module's first statement besides the docstring)

#: F-042 (Council ruling, HANDOVER.md SS128(c), 2026-09-14): this module is
#: an isolated A2->A3 boundary demonstrator and MUST remain structurally
#: unreachable -- directly or transitively -- from every production
#: dispatch entrypoint. Enforced by tests/test_a3_isolation_boundary.py,
#: not by any runtime check in this module (a runtime check here would
#: itself be the "H0 retrofit"/"runtime bypass" the ruling declined to
#: authorize). A violation of this invariant is a governance event
#: requiring a fresh Council ruling before it can be relaxed -- it is not
#: an ordinary test failure to be silenced or adjusted away.
FORBIDDEN_PRODUCTION_IMPORTERS = (
    "core.coordinator",
    "core.continuous_cycle",
    "core.mission_runner",
    "core.route_entrypoint",
)
```

This is additive only (a new constant + a comment block), touches no existing function, branch, or
control flow in `core/executor.py`, and is consumed only by the new test below — never imported by
any production module. It gives the regression check (§3.2) a single, explicit, named source of
truth for "the four production entrypoints" rather than hardcoding that list a second time inside
the test, so the two can't silently drift apart.

### 3.2 Automated dependency/reachability regression check

New test file `tests/test_a3_isolation_boundary.py`, reusing
`test_case_l_executor_import_closure_has_no_external_execution_capability`'s exact AST-walk
technique, inverted in direction and generalized in scope:

- For each module named in `core.executor.FORBIDDEN_PRODUCTION_IMPORTERS`, parse its source with
  `ast.parse`, walk `ast.Import`/`ast.ImportFrom` nodes, and recursively follow every **first-party**
  import.
- **Correction (2026-09-15, G1 review round 1, finding #4):** this document's first draft claimed
  "`core/mission_runner.py` and `core/coordinator.py` both import from [`infrastructure`/`security`]
  packages." Re-checked directly: only `core/mission_runner.py:130-131` does
  (`infrastructure.guards`, `security.scope_guard`); `core/coordinator.py:75-79` imports `core.*`
  modules only. The broader point survives via `mission_runner` alone (a reachability check confined
  to `core.*` would miss a path routed through `infrastructure`/`security`), but the specific
  attribution needed correcting — don't claim `coordinator.py` demonstrates this when it doesn't.
- **Correction (2026-09-15, G1 review round 1, finding #1) — walker specification tightened.** The
  first draft's precedent claim (§2) overstated what `test_case_l_executor_import_closure_has_no_external_execution_capability`
  already proves: re-read directly, it records only *top-level* module names for plain `ast.Import`
  nodes (no recursive follow-through for `import core.helper`-style statements), recurses only for
  `ast.ImportFrom` nodes whose `module` starts with `"core."`, resolves only `<module>.py` (never a
  package's `__init__.py`), and has no handling for relative imports (`from . import x`) or the
  `from core import executor` form specifically. Broadening the package-prefix set alone (as the
  first draft proposed) does not by itself make the walker sound against these forms. **The new
  walker (a fresh function, not a copy-paste of the existing one) must explicitly**: (a) recurse
  through both `ast.Import` and `ast.ImportFrom` nodes, resolving each to a candidate first-party
  module path; (b) resolve a first-party package reference to its `__init__.py` when no
  `<name>.py` file exists at that path; (c) resolve relative imports (`ast.ImportFrom` with
  `node.level > 0`) against the importing module's own package location; (d) treat
  `from core import executor` (module `"core"`, name `"executor"`) as reaching `core.executor`, not
  only the `from core.executor import x` / `import core.executor` forms.

  **Correction (2026-09-15, G1 review round 2, finding #1) — parent-package `__init__.py`
  traversal was missing, not just leaf-module resolution.** The first corrected draft's item (b)
  only resolved *the imported name itself* to a package's `__init__.py` when it has no `.py` file
  of its own. It did not account for the fact that importing `infrastructure.bridge` also executes
  **every parent package's `__init__.py` in the dotted chain** as a real Python side effect — so if
  `infrastructure/__init__.py` itself imports `core.executor`, that path exists and must be
  detected even when `infrastructure/bridge.py` itself is completely clean. **(b) is revised: for
  every first-party dotted import resolved (whether via `ast.Import` or `ast.ImportFrom`), the
  walker must queue *every* `__init__.py` along the full parent-package chain** (e.g. resolving
  `infrastructure.bridge` queues both `infrastructure/__init__.py` and `infrastructure/bridge.py`,
  and resolving `infrastructure.sub.bridge` queues `infrastructure/__init__.py`,
  `infrastructure/sub/__init__.py`, and `infrastructure/sub/bridge.py`), not only the leaf target.
  A dedicated negative fixture must prove this specifically: a synthetic package whose leaf module
  is clean but whose `__init__.py` imports `core.executor`, asserted to be caught.

  (e) explicit, deliberate handling of dynamic imports, not a bare disclaimer. **Correction
  (2026-09-15, G1 review round 2, finding #1) — a disclosed scope limit alone does not satisfy the
  ruling's "detect direct/transitive wiring" requirement; Council explicitly declined to approve a
  silently-narrower guarantee.** Resolved with a fail-closed mechanism instead of a disclaimer.

  **Correction (2026-09-15, G1 review round 3, finding #1) — the round-2 fix (matching specific call
  shapes like `importlib.import_module(...)`/`__import__(...)`) has a real aliasing/indirection
  bypass.** A round-3 reviewer constructed a concrete counterexample: `load =
  getattr(importlib, "import_module"); load("core.executor")` — the actual call site's callee is
  `load`, not `importlib.import_module`, so a check matching only the literal call-shape misses it
  entirely, and this generalizes to any comparable indirection. **Matching call shapes is a losing
  game for static AST analysis and is abandoned. Revised to a strictly simpler, genuinely fail-closed
  rule that doesn't depend on recognizing *how* the dynamic-import capability is subsequently used:**
  the walker treats the mere *presence*, anywhere in the traversed closure, of (i) an `ast.Import` or
  `ast.ImportFrom` node naming `importlib` (or any `importlib.*` submodule) in any form, or (ii) an
  `ast.Name` node whose `id` is `"__import__"` in *any* context (not just as a direct call — an
  assignment, an argument, a `getattr` target, etc.) — as itself a detected violation. **This closes
  the aliasing bypass structurally**: `load = getattr(importlib, "import_module")` still requires
  `import importlib` to appear literally in that module's source first, which the presence check
  catches regardless of what happens to the reference afterward; there is no way to reach dynamic
  import machinery in Python without either importing `importlib` (in some form) or referencing the
  `__import__` name, so checking for either's *presence*, not their *call sites*, cannot be evaded by
  aliasing, indirection, or `getattr`-based access. A new negative fixture must cover exactly the
  aliasing counterexample above (`load = getattr(importlib, "import_module"); load(...)`), proving
  the presence-based check catches what the round-2 call-shape check missed.

  **Re-verified, 2026-09-15 (round-3 reviewer's independent traversal, 29 first-party files including
  parent `__init__.py`s): no `importlib`/`__import__` reference of any kind exists anywhere in the
  four entrypoints' current closure.**

  **Correction (2026-09-15, G1/Council review round 4) — the round-3 "presence, not call-shape"
  claim was itself falsified by a further counterexample, and the underlying lesson is now made
  explicit rather than chased further.** Council constructed: `import builtins; load =
  getattr(builtins, "__import__"); load("core.executor")`. Here `"__import__"` appears only as a
  **string literal**, not an `ast.Name`, and the imported module is `builtins`, not `importlib` — so
  round 3's two predicates catch neither. Worse: Python makes `__builtins__` implicitly available in
  *every* module with **no import statement of any kind** (it's injected into every module's
  namespace by the interpreter itself), so `__builtins__.__import__(...)` (or
  `getattr(__builtins__, "__import__")`, or dict-style `__builtins__["__import__"]` in some contexts)
  reaches the same capability without importing `builtins` *or* `importlib` *or* referencing the bare
  name `__import__` anywhere. **This is not a fixable gap in this specific predicate — it is a
  structural limit of static AST analysis against Python's reflection primitives, and no amount of
  additional pattern-matching converges on a genuinely universal guarantee** (the same class of
  indirection generalizes indefinitely: `vars(x)`, `globals()`/`locals()` reconstruction,
  string-concatenation-obfuscated attribute names, `sys.modules` lookups, etc.).

  **The design is revised to state an explicitly bounded guarantee, per Council's own suggested
  path ("if the intended guarantee is a bounded architectural regression check, propose that
  boundary explicitly for Council acceptance") rather than continuing to assert an unachievable
  universal one:**
  - **Detects** (flags as a violation anywhere in the traversed closure): any import of `importlib`
    or `builtins` (any submodule, any alias); any `ast.Name` reference to `__import__` or
    `__builtins__`; any string-literal (`ast.Constant`) node whose value is exactly `"__import__"`
    (closes the specific `getattr(builtins, "__import__")` counterexample directly, since the
    literal string still appears in source even though the *name* `__import__` doesn't).
  - **Does NOT detect, and this document says so plainly rather than implying otherwise:**
    string-concatenation-obfuscated identifiers (e.g. `"__imp" + "ort__"`), `sys.modules`-based
    indirection, `globals()`/`locals()`-reconstructed access, or any comparably indirect reflection
    technique not covered by the enumerated predicates above. **Confirmed concrete example (2026-09-16,
    dedicated Independent Review of this revision):** `import sys; load =
    sys.modules["builtins"].__import__; load("core.executor")` evades all five predicates —
    `__import__` appears only as an `ast.Attribute.attr`, never an `ast.Name`, and the string
    literals present (`"builtins"`, `"core.executor"`) don't match the fifth predicate. Independently
    confirmed to work at runtime (probed with a harmless target module, not `core.executor` itself).
    Disclosed as a concrete instance of the `sys.modules`-indirection limitation already named above,
    not a defect requiring correction — Council's acceptance of this bound does not require covering
    every possible technique.

    **Correction (2026-09-16, Council ruling on the round-4 submission) — two claims narrowed, both
    withdrawn as overclaims rather than restated more cautiously:** (1) **the guarantee this check
    provides is exactly the enumerated detection boundary above — the five specific predicates — not
    a broader claim to catch "every ordinary and moderately-indirect" dynamic-import technique in
    general.** Any future technique not matching one of the five enumerated predicates is
    undetected, full stop, regardless of how "ordinary" or "indirect" it might seem in hindsight; the
    boundary is the literal predicate list, not a fuzzy category. (2) **The claim that defeating this
    check "requires deliberately constructing an obfuscated reflection path" is withdrawn.** Council's
    ruling is direct: *"a static check cannot determine developer intent."* This document cannot and
    does not claim to know whether a hypothetical future bypass would be deliberate or accidental —
    only that the five enumerated predicates do or do not match a given piece of source text.
  - **This bound is the right scope for what F-042 actually asks for.** The original
    `FINDINGS.md` F-042 row frames the risk as "nothing in the module's own code prevents a
    **future wiring mistake**." A regression check that reliably catches the five enumerated forms of
    dynamic-import wiring, while openly disclosing exactly what it does not cover, matches this
    repo's own established practice for static-analysis tools elsewhere (`tools/interpreter_trace.py`'s
    disclosed narrow scope; F-011's disclosed
    false-negative boundary for cross-file/return-value taint propagation) — an honestly-scoped
    limitation, not a broken promise, per the same distinction `project_a5_advancement_campaign`
    memory already draws for F-C11-3/F-C12-3.
  - This check should pass cleanly against the current tree (re-confirmed, round-3 reviewer's
    traversal above) and only ever fire if a future change introduces one of the five enumerated
    detected forms of dynamic-import machinery into the protected closure, at which point it
    correctly forces a fresh human/Council look — it does not, and cannot, guarantee detection of a
    bypass using a technique outside those five predicates, regardless of whether such a bypass
    would be deliberate or accidental, and this document no longer claims otherwise.
- Assert `"core.executor"` never appears in the accumulated transitive closure for any of the four
  starting modules.
- **Demonstrate the check actually catches a violation** (the ruling's "demonstrably fail on a
  forbidden dependency" requirement) with **negative fixtures covering both a direct forbidden edge
  and a transitive one routed through an intermediary package** (e.g. a synthetic fixture package
  shaped like `infrastructure.bridge` that itself imports `core.executor`, reached transitively from
  a synthetic stand-in for `mission_runner`) — a single direct-edge fixture alone would not prove the
  transitive-detection claim this design depends on for its `infrastructure`/`security` generalization.
- **Correction (2026-09-15, G1 review round 1, finding #2) — mutation-testing approach was
  self-contradictory and is now fixed.** The first draft's §3.3 prohibited any live mutation of a
  real production file, then §4's acceptance checks required exactly that ("a real, but immediately
  reverted, temporary import addition to one of the four named modules") — two directly conflicting
  instructions in the same document. **Resolved: mutation testing for this check uses a disposable
  temporary copy of the source tree, never the real tracked files.** Concretely: copy
  `core/executor.py` and the four named entrypoint modules (plus whatever of their own dependency
  closure the walker would traverse) into a `tmp_path`-rooted fixture directory, inject the forbidden
  import into the *copy* of one entrypoint file, run the walker against the copy, assert it fails,
  and discard the temporary directory — the real tracked files are never touched, even transiently
  (avoiding exactly the class of live-mutation risk `project_a5_advancement_campaign` memory's
  F-C9-3 precedent warns about, and consistent with never mutating a real production file per §3.3's
  own, now-consistent, restriction).
- The walker function itself should be extracted into a small, independently testable helper (e.g.
  `_transitive_first_party_imports(entry_path: Path, repo_root: Path) -> set[str]`).

  **Correction (2026-09-15, G1 review round 2, finding #2) — clarifying which test runs against
  what.** This design has **three** distinct tests, and only one of them avoids the real tracked
  tree — the wording above ("never against the real tracked tree") applied that restriction too
  broadly and needed disambiguating: (1) **the actual regression check** (§4 acceptance check 1)
  calls the walker helper against the *real*, current, tracked `core/coordinator.py` etc. — this is
  ordinary regression testing and is *supposed* to run against real tracked files, exactly like
  every other test in this repo; (2) **the synthetic-fixture "detects a forbidden edge" tests**
  (§4 check 2) call the walker helper against invented `tmp_path` fixture files that were never
  part of this repo at all (not a copy of anything real); (3) **the mutation-test proof**
  (§4 check 3) is the one that must use a disposable *temporary copy* of real tracked files rather
  than editing them in place — this is the only one of the three where "never touch the real
  tracked files, even transiently" applies.

### 3.3 What this design deliberately does NOT do (per the ruling's explicit exclusions)

- No change to `core/executor.py`'s `execute_plan()` or any of its existing functions/control flow
  — the new constant is purely additive metadata.
- No new import guard, `sys.modules` check, or `__init__`-time assertion inside `core/executor.py`
  itself that would run in production and could be characterized as a "runtime bypass" or "H0
  retrofit" (piggybacking H0-gate-shaped enforcement onto a module the ruling explicitly wants to
  remain a narrow, isolated demonstrator, not gated like a production dispatcher).
- No deletion of `core/executor.py` or any of its tests.
- No blanket-disabling assertion (e.g. a bare `assert False` or an environment-variable killswitch)
  — the check is a genuine structural walk, not a static "always fail"/"always pass" stand-in.

## 4. Proposed acceptance checks

1. The new test passes against the current, unmodified tree (confirms no false positive today).
2. Both synthetic-fixture "detects a forbidden edge" tests pass — direct and transitive-through-an-
   intermediary — proving the walker is load-bearing for both cases (satisfies "demonstrably fail
   on a forbidden dependency" without touching real production files).
3. **Correction (2026-09-15, G1 review round 1, finding #2):** a genuine mutation-test pass against a
   disposable *temporary copy* of the source tree (never the real tracked files — see §3.2's
   corrected mutation-testing approach), confirmed by the Independent Reviewer or Director, not
   merely asserted.
4. Full hermetic suite unchanged in pass/fail count aside from the new tests added (no regression
   anywhere else).
5. `git diff` confirms only `core/executor.py` (additive constant + comment, placed after the
   `from __future__ import annotations` line per §3.1's corrected snippet) and the new test file are
   touched — no other production file.
6. **Added (2026-09-15, G1/Council review round 4):** negative fixtures for both dynamic-import
   counterexamples found during review — the aliasing case
   (`load = getattr(importlib, "import_module"); load(...)`) and the `builtins`/string-literal case
   (`load = getattr(builtins, "__import__"); load(...)`) — both asserted caught by the presence-based
   check, proving the round-4 detection boundary is at least as strong as explicitly claimed in §3.2.

## 5. Open questions for Council (not self-resolved here)

- Is `FORBIDDEN_PRODUCTION_IMPORTERS` the right name/location, or would Council prefer this
  declared in `security/protected_state_registry.py` alongside `SOURCE_ARTIFACTS`/
  `FORBIDDEN_RELATIVE` (F-038's existing pattern for a similar kind of declared-boundary list),
  rather than inside `core/executor.py` itself? Both are defensible; this document picks
  `core/executor.py` because the invariant is fundamentally about that module's own isolation and
  colocating it there keeps the declaration next to the code it protects, but names the alternative
  explicitly rather than assuming.
- Should the four-module list be exactly these four, or should it also include
  `core/objective_selector.py`/`core/decision_ledger.py`/other A0-A5 modules Council did not name
  in the SS128(c) ruling? This design intentionally matches the ruling's own text exactly (which
  named only "core/executor.py:176,235" against the dispatch chain) rather than broadening scope
  unilaterally.
- **RESOLVED (2026-09-16):** Council ruled the bounded-guarantee framing ACCEPTED, with two prose
  corrections (both applied above): the guarantee is exactly the five enumerated predicates, not a
  broader "ordinary/moderately-indirect" category claim, and no claim is made about whether a future
  bypass would be "deliberate" — a static check cannot establish developer intent. Council held
  implementation authorization pending a dedicated Independent Review pass of this round-4/round-5
  revision specifically (not yet performed as of this text) — see §6.

## 6. Disposition

**`FIXED` / CLOSED (2026-09-16).** Council's closure ruling, verbatim: *"Yes—F-042 is ready to
close. Closure is approved within its accepted bounded scope... Closure covers only the
isolation-boundary regression check and its enumerated detection boundary — not universal
reflection detection or developer intent. Relaxing isolation requires a fresh Council ruling. No
broader A5 activation is authorized."* Full chronology below, preserved for the record.
Full chronology, with every Council ruling quoted verbatim, is now recorded in `HANDOVER.md` SS148
(written 2026-09-16 specifically to correct the gap that earlier rulings existed only in this
document/`FINDINGS.md`, not in `HANDOVER.md` itself — Council's own closure-request review correctly
could not verify prior rulings without it). Summary: bounded-guarantee framing ACCEPTED
(two overclaims narrowed, applied throughout this document); a dedicated Independent Review of that
revision PASSED (found and disclosed one additional non-blocking example outside the accepted
boundary, `sys.modules["builtins"].__import__`); Council then AUTHORIZED Worker implementation of
exactly §3's scope; Worker implemented it (`core/executor.py` +17 additive lines,
`tests/test_a3_isolation_boundary.py` new, 247 lines); an Independent Reviewer confirmed the
implementation by inspection plus three of its own adversarial probes (all caught), blocked only by
its own sandbox's known temp-directory permission limitation from executing pytest itself; the
Director independently ran the tests directly (25 passed for the new file; 1,389 passed/2 skipped/
21 deselected/0 failed for the full suite) — exact match to Worker's own figures. A first closure
request was not accepted unconditionally because it could not be verified against `HANDOVER.md`
(which didn't yet contain the rulings) — `HANDOVER.md` SS148 is the correction; resubmit citing it
directly. No repository file outside `core/executor.py` and the new test file has been modified to
implement this design; no file outside this campaign directory and `HANDOVER.md` has been modified
to document it.
