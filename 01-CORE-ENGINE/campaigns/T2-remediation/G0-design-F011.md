# G0 Design/Investigation — F-011: `tools/interpreter_trace.py` taint-analysis gaps

**Status: investigation/design only. Implementation NOT authorized.** Per Council's ruling,
2026-09-10 (recorded verbatim in `HANDOVER.md` SS104): this document must reproduce and
classify the four named gap categories separately, establish operational significance,
explain mechanisms, propose a bounded design only where the evidence supports one, and
define acceptance evidence before any implementation is proposed. Disposition for F-011
remains `OPEN` throughout this document; only the evidence state may move.

## 1. Scope

**Correction (Fablefy review, 2026-09-10):** this section's first draft falsely stated "the
module's only test coverage is the single smoke/regression test at
`capabilities/tests/test_security_assistant.py:25-30`." That is wrong.
`tests/test_steps_2_5.py` contains nine pre-existing, currently-passing unit tests that
directly exercise `tools/interpreter_trace.py`'s `scan_file`/`scan_repo`:
`test_detects_shell_true`, `test_detects_payload_to_os_system`,
`test_traces_through_reassignment`, `test_detects_eval_and_pickle`,
`test_yaml_safe_loader_is_not_flagged`, `test_parameterized_sql_is_not_flagged`,
`test_typed_constrained_executor_is_clean`,
`test_repo_scan_skips_tests_and_sorts_by_severity`, and
`test_unparsable_file_is_reported_not_skipped_silently` (`tests/test_steps_2_5.py:88-186`).
Independently confirmed via `python -m pytest tests/test_steps_2_5.py -q`: 23 passed (the
full file, including these 9). Notably, two of these — `test_yaml_safe_loader_is_not_flagged`
and `test_parameterized_sql_is_not_flagged` — sit directly in the §2d sanitizer-exemption area
this document investigates, and must be treated as existing acceptance evidence for §5, not
overlooked. Council's own authorization text named "its tests" as explicit scope
(`HANDOVER.md` SS104) — this correction closes that gap; §5 below has been updated
accordingly. This is the same class of error (a false "no test coverage exists" claim) this
campaign's F-014 G0 document made and was corrected for by Council (see that document's
Section 6) — recorded here with the same append-don't-rewrite discipline, not silently fixed.

Bounded to `tools/interpreter_trace.py`, its one real production caller
(`capabilities/security_assistant.py::run_interpreter_trace()`), and the tests that exercise
either (`capabilities/tests/test_security_assistant.py` and `tests/test_steps_2_5.py`, per the
correction above). No broader taint-analysis architecture review was performed, per Council's
explicit statement that one is not a prerequisite. There is no dedicated
`tests/test_interpreter_trace.py` file with that exact name, but — per the correction above —
that is not the same as having no test coverage: `tests/test_steps_2_5.py`'s nine tests are
real, substantive, direct coverage of `scan_file`/`scan_repo`, and
`capabilities/tests/test_security_assistant.py:25-30` (see §3) is a separate, additional
regression-guard test of the `run_interpreter_trace()` subprocess wrapper specifically, not
this module's only coverage.

## 2. Reproduction and classification of the four named gaps

All four fixtures below are executed by `campaigns/T2-remediation/repro_interpreter_trace_gaps.py`,
committed and independently re-runnable, against the real, unmodified
`tools.interpreter_trace.scan_repo()` (not a reimplementation or a mock). Each gap fixture is
paired with at least one benign/positive control to isolate exactly what fails versus what
already works — several of the four named categories turned out, on investigation, to behave
differently from what a first-glance reading of F-011's original finding text might suggest.
All 11 fixtures below matched their predicted outcome on first run (`11/11` — see the script's
own output); no correction cycle was needed for this reproduction, unlike this campaign's G0
documents for F-009/F-039/F-014.

### 2a. Write-then-execute — genuine, undisclosed false negative. REPRODUCED.

```python
def handler(payload):
    script_path = "/tmp/generated_script.sh"
    with open(script_path, "w") as f:
        f.write(payload["cmd"])
    subprocess.run(["bash", script_path])
```
Produces **zero findings**. The tracer tracks taint only on Python names/subscripts/
containers; it has no notion that a file's on-disk *content* becomes tainted once a tainted
value is written into it, so a later execute-by-path call is invisible even though the
content executed is fully model-controlled. `write_text`/`write_bytes` are themselves listed
as sinks (line 108-109 of the module), but a plain `f.write(...)` inside a `with open(...)`
block is not — and even if it were, the current design has no mechanism to propagate "this
path now carries tainted content" onto the `script_path` variable for a *later, unrelated*
call. Positive control: the same tainted value used directly, without the file indirection
(`subprocess.run(payload["cmd"], shell=True)`), is correctly flagged CRITICAL today —
confirming the gap is specific to the write/execute-by-path indirection, not a general
failure to recognize `payload["cmd"]`.

This is not covered by the module's own disclosed "WHAT IT MISSES" list (dynamic dispatch,
taint through instance attributes, taint through module-level globals, runtime-resolved
values) — it is a fifth, previously undisclosed blind spot.

### 2b. Cross-file propagation — genuine, undisclosed false negative, but not purely
### "cross-file." REPRODUCED, with an important qualification.

```python
# helper_module.py
def run_it(value):
    os.system(value)

# dispatcher_module.py
from helper_module import run_it
def handler(payload):
    run_it(payload["cmd"])
```
Produces **zero findings**, despite `handler()` → `run_it()` → `os.system(value)` being a
directly reachable RCE with model input. Root cause, read directly from
`scan_repo()` (`tools/interpreter_trace.py:373-382`): the one-hop indirect mechanism records
`sink_functions` as `f"{finding.file}::{finding.function}"` only for calls that were
*themselves already flagged* as findings, then matches a caller's tainted call against
`f"{path}::{callee}"` where `path` is the **caller's own file**, not the callee's actual
file. Two independent failures compound here:

1. `run_it(value)`'s own body is never flagged in the first place, because `value` is not a
   taint-classified parameter name (see `TAINT_NAMES`) — `os.system(value)` has `why=None`
   inside `run_it`'s own intraprocedural scan, so it is silently dropped, not even recorded
   for indirect linkage.
2. Even disregarding (1): the `f"{path}::{callee}"` key construction means the one-hop
   mechanism can only ever match when caller and callee share the same file path — a
   genuinely cross-file call can never match by construction, independent of the taint
   analysis itself.

A same-file control with the identical non-taint-named parameter (`claim_2b` in the repro
script) also produces **zero findings** — proving failure (1) alone is already sufficient to
lose this class of defect regardless of file boundary; cross-file is one visible symptom of a
more fundamental absence of real interprocedural taint summarization, not a separately
addressable "just fix the file-path key" bug. A second positive control
(`same_file_works_today.py`, same-file, callee parameter literally named `cmd`) **is**
correctly flagged both directly and via the one-hop indirect mechanism — confirming the
one-hop linkage does function, but only through name-coincidence between the callee's own
parameter name and `TAINT_NAMES`, not through genuine dataflow modeling.

### 2c. Return-value taint — mostly already covered by accident; real risk is an
### undisclosed false positive, not primarily a false negative. Classified, not a clean
### REPRODUCED/NOT REPRODUCED single verdict.

Three sub-fixtures were needed to classify this category honestly rather than assume it is a
false-negative defect (per Council's explicit caution against that assumption for the
sanitizer category, applied here by the same reasoning):

- **Common pattern already works** (`claim_3`): `cmd = _extract(payload); os.system(cmd)`
  where `_extract(payload): return payload["cmd"]` **is correctly flagged CRITICAL today**.
  Not because of genuine return-value modeling — `visit_Return` is never implemented anywhere
  in `FunctionTracer` — but because `_taint_reason()` (`tools/interpreter_trace.py:207-232`)
  calls `ast.walk()` over the **entire right-hand-side expression** of an assignment,
  including everything nested inside a call's own arguments. Since the call site's own
  argument (`payload`) is itself a taint reference, the walk finds it regardless of what the
  callee's body or return statement actually does.
- **That same mechanism is an undisclosed false positive** (`claim_3b`): the identical call
  shape, but `_extract(payload)` now returns `"always-safe-constant"` and ignores its
  argument entirely — **still flagged CRITICAL**, incorrectly. `ast.walk()` cannot distinguish
  "the returned value is derived from this argument" from "this argument merely appears
  somewhere in the call expression's syntax." This is a real, reproducible over-approximation
  bug distinct from the tool's own disclosed noisy-in-the-safe-direction design intent — it
  isn't that the tool reports too much on principle (that's disclosed and deliberate), it's
  that the *reason* attached (`tainted_by`) can misattribute an unrelated argument as the
  cause, which could mislead a human reviewer trying to confirm or dismiss a finding quickly.
- **The genuine blind case collapses into an already-disclosed limitation** (`claim_3c`): taint
  entering a zero-argument helper via a module-level global (`_QUEUE.pop()`) and returned to
  a caller that then reaches a sink produces zero findings — but this is precisely
  `tools/interpreter_trace.py`'s own docstring's disclosed miss, "taint through module-level
  globals." No new undisclosed gap was found in this sub-case.

**Conclusion for this category:** "return-value taint," read narrowly as its own new
false-negative class, does not hold up as a distinct undisclosed defect for the common
pattern — that case already works (by accident of over-approximation, not by design). What F-011's
original finding text was likely pointing at either overlaps with the already-disclosed
module-global/config-value limitation, or — more usefully — reveals a previously undisclosed
false-positive/misattribution risk from the same over-approximating mechanism. Both are
recorded here since Council asked for honest classification, not confirmation of the
finding's original framing.

### 2d. Sanitizer handling — genuine, undisclosed unsafe suppression. REPRODUCED.

```python
class NotActuallySafeLoader(yaml.Loader):
    pass

def handler(payload):
    return yaml.load(payload["body"], Loader=NotActuallySafeLoader)
```
Produces **zero findings**, despite `yaml.load` with a plain `yaml.Loader`-derived class
being a real, unrestricted deserialization RCE path (`yaml.Loader`, unlike `SafeLoader`, can
construct arbitrary Python objects from tags in the input). Root cause, read directly from
`tools/interpreter_trace.py:273-277`:
```python
if pattern == "yaml.load" and any(
    kw.arg == "Loader" and "Safe" in _dotted(kw.value) for kw in node.keywords
):
    sink = None
```
This is a **substring match on the Loader argument's rendered name**, not a check that the
loader is actually `yaml.SafeLoader` or a verified-restricted subclass. Any custom class whose
name happens to contain "Safe" — including one that does not restrict construction at all —
silently suppresses what would otherwise be a CRITICAL finding. This is exactly the failure
mode Council's ruling named directly: *"Sanitizer exemptions require sink-specific
justification; names alone cannot establish safety."* Two controls confirm the exemption is
narrowly scoped to this specific name-check, not a general weakening: a genuinely safe call
(`Loader=yaml.SafeLoader`) is correctly suppressed, and the classic default-unsafe call (no
`Loader=` kwarg at all) is correctly still flagged CRITICAL.

**Addendum (Fablefy review, 2026-09-10), corrected (Council ruling, 2026-09-10):** the
reviewer's addendum originally claimed a class named `UnsafeLoader` was a second bypass
instance. **This was factually wrong and Council caught it, not the Director or the
reviewer:** `"Safe"` (capital S) is NOT a substring of `"UnsafeLoader"` (`"Unsafe"` has a
lowercase `s`) — confirmed independently by the Director:
`"Safe" in "UnsafeLoader"` → `False`. Council ran the actual tracer against all three names
and reported the ground truth: `NotActuallySafeLoader` → zero findings (bypass, as originally
documented); `UnsafeLoader` → **CRITICAL finding** (correctly flagged, NOT a bypass — the
reviewer's claim here was simply wrong); `UnSafeLoader` (capital S) → zero findings (this is
the real second bypass instance, case-sensitive substring match confirmed). The Director
independently re-ran all three cases and confirms Council's correction exactly. This is
recorded with the same append-don't-rewrite discipline as every other correction in this
document, not silently fixed — the erroneous claim stood in the reviewed and PASSed document
until Council's own independent check caught it during the implementation-authorization
consultation, which is itself a data point: an independent reviewer's own adversarial example
can still be wrong, and deserves the same verification discipline as everything else in this
campaign.

No equivalent unsafe-suppression bug was found in the other sanitizer-shaped exemption in the
module (the `execute`/`executescript`-with-constant-first-argument exemption starting at line
284, corrected from the first draft's "283-289" — line 283 is the preceding comment, not part
of the conditional block itself)
— constructed adversarial cases (f-strings, `%`-formatting, `.format()`, string
concatenation as the first argument) all correctly fall through to being flagged, since none
of those produce an `ast.Constant` node as `node.args[0]`. One code-quality note, not a
security defect: both branches of that exemption's `if len(node.args) > 1: sink = None else:
sink = None` are identical, making the branching dead/misleading relative to its own comment
("parameterized query with a constant template") — worth a documentation/clarity fix if F-011
implementation is ever authorized, but it does not itself cause an unsafe suppression in any
case constructed during this investigation.

Per Council's explicit caution, the broader "no sanitizer model" property (the tracer cannot
recognize a genuine allowlist/validation gate such as `if cmd not in ALLOWED: raise`) was
also checked and confirmed to be a **false-positive risk, not a false negative** — a properly
allowlisted command is still flagged, consistent with the module's own disclosed design intent
("deliberately noisy in the safe direction"). This is not a new finding; it is the tool
working as documented.

## 3. Operational significance

`tools/interpreter_trace.py` has exactly one real, non-test production caller:
`capabilities/security_assistant.py::run_interpreter_trace()` (line 79-87), which shells out
to `python -m tools.interpreter_trace` and returns **only `proc.stdout`** — `proc.returncode`
is read into a local variable implicitly by `subprocess.run` but never inspected or acted on
by the wrapper; the exit code (0/1/2 per the module's own documented contract) is discarded
entirely at this call site. `run_interpreter_trace()` itself has no further production caller
anywhere in the repository (confirmed by a repo-wide grep for `run_interpreter_trace`,
excluding `.worktrees/`): its only caller is
`capabilities/tests/test_security_assistant.py:25-30`, a single test:
```python
def test_real_interpreter_trace_invocation_against_this_repo():
    output = run_interpreter_trace(repo_root)
    assert "CRITICAL" in output
    assert "0" in output.split("CRITICAL:")[1].split()[0]
```
This asserts the *text* `"CRITICAL:"` appears and that the token immediately following it
contains the substring `"0"` — a regression guard against a *new* CRITICAL finding appearing
in this repository's own source, not a general correctness check of the tracer, and not a
gate on any runtime decision. Also confirmed: no CI workflow directory (`.github/`), no
pre-commit config, and no `core/mission_runner.py`/`core/route_entrypoint.py`/H0-gate code
path imports or invokes either `tools.interpreter_trace` or
`capabilities.security_assistant` anywhere in the repository.

**Conclusion: the tracer's output and exit status gate nothing at runtime.** It is (a) a
manual operator CLI command documented in `CLAUDE.md`'s Commands section, and (b) wrapped for
programmatic invocation by `capabilities/security_assistant.py`'s defensive-only "Security
assistant" capability, itself exercised only by one self-referential regression test. A clean
scan today is not, and has never been, a safety certificate that any part of this system's
runtime behavior relies on — consistent with `main()`'s own printed caveat ("This is EVIDENCE,
NOT PROOF"). This materially bounds F-011's severity: every false negative found in §2 is a
**missed candidate for human review**, not a bypassed enforcement gate — no H0 safety gate,
`MissionRunner` dispatch decision, or automated CI check currently depends on this tool
reporting cleanly.

## 4. Mechanisms and a bounded design proposal

Given §3's finding that nothing currently depends on this tool's output for an actual safety
decision, and per Council's explicit instruction not to assume a bounded repair is the right
answer without evidence, this section proposes a **bounded design for each reproduced gap
individually**, and states where the evidence instead points toward "not worth fixing given
current non-gating status" rather than a code change:

- **2a (write-then-execute):** A bounded fix is plausible, but **the complexity estimate below
  was corrected after Fablefy's review found it understated** what the motivating fixture in
  §2a actually requires. The fixture binds the file handle via
  `with open(script_path, "w") as f: f.write(...)` — a `with`-statement binding, not an
  `ast.Assign`. `FunctionTracer` has no `visit_With` today (confirmed absent by direct grep of
  the class's `visit_*` methods), so there is currently no mechanism linking `f` back to
  `script_path` at all, and a genuine fix needs two additions, not one: (1) a new
  `visit_With` that records the `as NAME` binding as an alias for the context manager's own
  target expression, and (2) treating bare `.write()` calls (not just the existing
  `write_text`/`write_bytes` sinks) as a taint-relevant shape whose *content* argument, if
  tainted, marks the file-handle alias's originating path expression as tainted for the rest
  of the enclosing function. Estimated complexity: **moderate-to-substantial** (new
  intra-function alias-binding state via `visit_With`, plus a new taint-propagation rule keyed
  on write-sink call sites rather than assignments) — corrected from the first draft's plain
  "moderate," which implied only the second piece was needed.
- **2b (cross-file/interprocedural propagation):** Not bounded — this is a categorically
  different, larger undertaking. A real fix requires either (a) a genuine two-pass whole-repo
  analysis that builds function summaries (does this function's return value, or any sink it
  reaches, depend on which of its parameters?) before resolving call sites, replacing the
  current single-pass, per-file, name-coincidence-based linkage — or (b) accepting the current
  one-hop, same-file, name-match heuristic as a deliberately limited "candidates only" tool and
  documenting that limitation explicitly (the module's own docstring already models this kind
  of honest disclosure for other gaps; this one is currently undisclosed and should at minimum
  be added there regardless of whether (a) is ever built). Given §3's operational-significance
  finding, option (b) — accurate disclosure now, defer the harder rebuild — is the
  Director's recommendation, but this is Council's call, not a default.
- **2c (return-value taint):** No fix is proposed. The common pattern already works (by
  accident of over-approximation); the genuine blind case is already disclosed
  (module-globals); the newly-found false-positive risk (§2c, `claim_3b`) is a precision
  problem, not a safety gap, and fixing it would require real interprocedural return-value
  modeling — the same larger undertaking as 2b, for a lower-severity payoff (a *false*
  positive's cost is unnecessary human review time, not a missed vulnerability).
- **2d (sanitizer/yaml unsafe suppression):** A bounded, low-risk fix is clear and specific:
  replace the substring-on-a-rendered-name check with an explicit allowlist of exact dotted
  names known to be genuinely restricted (`yaml.SafeLoader`, `yaml.CSafeLoader`, and any
  project-specific loader class the repository actually defines and the design doc names
  explicitly) instead of a substring match on `_dotted(kw.value)`. This directly closes the
  reproduced bypass (`NotActuallySafeLoader`) while keeping the genuinely-safe control passing.
  Estimated complexity: small (one exemption's condition, no new taint-tracking machinery).

## 5. Acceptance evidence required before any implementation

Per Council's requirement, defined here in advance of any code change:

- **`tests/test_steps_2_5.py`'s nine `interpreter_trace`-exercising tests must all continue to
  pass unmodified** (`test_detects_shell_true`, `test_detects_payload_to_os_system`,
  `test_traces_through_reassignment`, `test_detects_eval_and_pickle`,
  `test_yaml_safe_loader_is_not_flagged`, `test_parameterized_sql_is_not_flagged`,
  `test_typed_constrained_executor_is_clean`,
  `test_repo_scan_skips_tests_and_sorts_by_severity`,
  `test_unparsable_file_is_reported_not_skipped_silently`) — added per Fablefy's review after
  §1's first draft was corrected for falsely claiming this file didn't exist.
  `test_yaml_safe_loader_is_not_flagged` and `test_parameterized_sql_is_not_flagged` are
  directly load-bearing for any 2d fix: a fix that closes the `NotActuallySafeLoader`/
  `UnsafeLoader` bypass must not also break the genuinely-safe case this existing test already
  covers.
- All 11 fixtures in `campaigns/T2-remediation/repro_interpreter_trace_gaps.py` must continue
  to be run, unmodified in their *expectations*, against any proposed fix — specifically,
  `claim_1_control_direct_execute`, `claim_2_control_same_file_taint_named_param`,
  `claim_3_return_value_taint_common_case_already_works`, and
  `claim_4_control_yaml_genuinely_safe`/`claim_4_control_yaml_default_loader_still_flagged`
  (the existing-behavior controls) must still pass **unchanged** after any fix — a fix that
  breaks an existing control is a regression, not progress.
- For whichever gap(s) Council authorizes a bounded fix for (candidates: 2a, 2d per §4), the
  corresponding `expect_any=False` fixture(s) must flip to producing a real finding, and a new
  negative control proving the fix does not just report *everything* indiscriminately (e.g.,
  for 2d: a second custom Loader class that is a real, narrowly-scoped safe subclass with a
  name that does *not* contain "Safe" must still correctly not be flagged, or must be
  explicitly and separately allowlisted with justification — names must not become the
  mechanism in either direction).
- A negative control against an unrelated, same-named function/module must be included for any
  fix touching name-based matching (this campaign's own convention, established after the
  T1-B-fix inert-fix defect this campaign already caught once).
- Multi-file fixtures must be included in any 2b-adjacent change (not proposed for
  implementation here, but recorded for if Council later authorizes it).
- `capabilities/tests/test_security_assistant.py::test_real_interpreter_trace_invocation_against_this_repo`
  must continue to pass (i.e., this repository's own source must still produce
  `CRITICAL: 0`) after any fix — a fix that produces a new true-positive CRITICAL finding in
  this repository's actual source is itself a separate, urgent finding to report to Council
  immediately, not something to silently suppress to keep this test green.
- Both `--json` and default text reporting output formats, and the `main()` exit-status
  contract (0/1/2), must be verified unchanged in shape for any fix that touches shared code
  paths.

## 6. Explicit exclusions

Per Council's bounding: no broader taint-analysis architecture redesign is proposed or
authorized here. The `dynamic dispatch`, `taint through instance attributes`, and
`taint through module-level globals` limitations already disclosed in the module's own
docstring are unchanged by this investigation and remain out of scope, except where §2
explicitly notes overlap (2c's global-queue sub-case). No implementation of §4's proposed
designs is authorized by this document — that requires a subsequent Council design ruling per
the sequence Council specified: *F-011 G0 → Council design ruling → authorized implementation
and independent review → F-040*.

## 7. Evidence-state update

F-011's evidence state moves from `NOT-YET-VERIFIED` to `REPRODUCED` for the write-then-execute
(2a) and sanitizer/yaml (2d) gap categories, and to a mixed classified state for cross-file
propagation (2b: `REPRODUCED`, with the qualification that it is not purely a file-boundary
issue) and return-value taint (2c: largely `NOT REPRODUCED` as a distinct false-negative class,
with one newly-identified false-positive risk recorded separately). Disposition remains `OPEN`
— this document authorizes no code change.

## 8. Corrections (Fablefy review, 2026-09-10)

The first draft of this document FAILed independent adversarial review. Corrections applied,
in place with visible markers rather than silent rewrites, per this campaign's standing
discipline:

1. §1 falsely claimed `capabilities/tests/test_security_assistant.py`'s single test was this
   module's only test coverage. `tests/test_steps_2_5.py` has nine pre-existing, passing,
   directly-relevant unit tests the first draft missed — corrected, and Council's own scope
   text ("its tests") is noted as having already required finding these.
2. §4's 2a bounded-fix complexity estimate ("moderate," a single addition) understated what
   its own motivating fixture requires — a `with`-statement handle binding needs a new
   `visit_With` the tracer doesn't have today, in addition to the bare-`.write()`-as-sink
   addition the first draft did name. Corrected to "moderate-to-substantial" with both pieces
   named explicitly.
3. §5's required acceptance-evidence list did not include `tests/test_steps_2_5.py`, a direct
   consequence of correction #1 — added, with an explicit note on why
   `test_yaml_safe_loader_is_not_flagged`/`test_parameterized_sql_is_not_flagged` are
   load-bearing for any 2d fix specifically.
4. A minor line-citation off-by-one in §2d (comment line included in the cited range) was
   corrected while the section was already being touched.
5. §2d gained a second concrete adversarial example (`UnsafeLoader`, independently constructed
   by the reviewer) — not a new undisclosed gap, already subsumed by the section's general
   wording, but recorded as it strengthens the eventual fix's own test requirements.

Everything else in the reviewer's report — the four gap reproductions, the operational-
significance conclusion (§3), and the 2b/2c implementation-deferral judgment (§4) — was
independently re-verified by the reviewer and held up without correction.

**Re-review, second pass (Fablefy, 2026-09-10):** corrections 2-5 above were confirmed
accurate and complete (independently re-ran `tests/test_steps_2_5.py`: 23 passed, matching
the claim). Correction 1, however, was incomplete on the first attempt: the correction note
was inserted at the top of §1, but the original false sentence ("the module's only test
coverage is the single smoke/regression test...") was left standing, unedited, in the
section's closing "Bounded to..." paragraph — leaving §1 asserting and denying the same fact
in the same section, which a reader could land on either version of depending on how far they
read. Fixed by rewriting that closing paragraph to state the corrected fact directly, rather
than leaving the retracted sentence in place alongside a correction note above it.

## 9. Council's implementation-authorization ruling, 2026-09-10 (verbatim)

Submitted after Fablefy's final PASS (see §8 and `campaigns/T2-remediation/G1-review-T2-F011-G0.md`).
Full text preserved here and in `HANDOVER.md`:

> **Council ruling: authorize bounded implementation of F-011 §2a and §2d, subject to the
> specifications below. F-040 remains deferred until that implementation and independent
> review conclude.**
>
> I read the G0 document, Fablefy's review, the tracer, fixtures, relevant tests, and SS104's
> sequencing instruction. I ran one targeted source-level check; I did not rerun the full
> acceptance suite. No workspace files were changed.
>
> One further factual correction is required. Against the current tracer:
>
> - `NotActuallySafeLoader`: zero findings.
> - `UnsafeLoader`: **CRITICAL** finding.
> - `UnSafeLoader`: zero findings.
>
> The check is case-sensitive: `"Safe"` is **not** a substring of `"UnsafeLoader"`. Correct
> both the G0 addendum and independent-review record, preserving the correction history. The
> principal bypass remains reproduced, so this correction does not block implementation
> authorization.
>
> 1. **Write-then-execute: authorize a bounded intraprocedural repair.** Track recognized
>    file-handle bindings, including `with open(...) as handle`, and connect tainted written
>    content to the originating path. Keep file-content provenance separate from ordinary
>    path-value taint. A generic method named `.write()` is insufficient evidence of a
>    filesystem write.
>
>    The motivating fixture must produce a finding **at the subsequent `subprocess.run`
>    call**, with provenance connecting the input, write, and executed path. Merely reporting
>    the write does not satisfy acceptance. Preserve the existing severity policy unless a
>    separate change is justified.
>
>    Require controls for safe content, a different executed path, execution before the
>    write, path/handle rebinding, unrelated `.write()` methods, and isolation between
>    functions. Specify supported write modes and alias forms; document residual limitations
>    rather than implying general filesystem dataflow coverage.
>
> 2. **YAML: authorize removal of substring-based suppression, with stricter exemption
>    matching.** Limit exemptions to statically supported references to PyYAML's
>    `SafeLoader` and `CSafeLoader`. Exact dotted spelling alone is insufficient: account for
>    import provenance and visible shadowing/rebinding. Do not grant exemptions to arbitrary
>    subclasses, factories, or unrelated objects bearing those names. Unknown identity
>    retains the finding.
>
>    Require controls for both genuine loaders, misleading names, an unrelated
>    module/object, shadowed bindings, and supported import aliases. The G0 requirement that
>    an arbitrary safe subclass must be recognized is **superseded**: conservative reporting
>    is acceptable without a separately justified exemption. No project-specific loader
>    exemption is authorized by the present record. Leave SQL-exemption behavior unchanged.
>
> 3. **Acceptance must distinguish baseline evidence from repaired behavior.** Preserve the
>    original reproduction record, but add explicit post-fix assertions. Requiring all
>    original expectations to remain unchanged while requiring two outcomes to flip is
>    contradictory.
>
>    Retain all 11 fixture scenarios: change only the two authorized defect expectations;
>    preserve the other nine outcomes, including deferred defects. Assert sink, location,
>    severity, and relevant provenance rather than merely "any finding." Run all nine existing
>    tracer tests, the security-assistant regression guard, and text/JSON and exit-status
>    checks. Verify the actual repository CRITICAL count numerically — the existing substring
>    assertion alone cannot establish zero. Report any newly exposed true-positive CRITICAL
>    immediately; do not suppress it to restore green tests.
>
> 4. **Defer §2b and §2c implementation.** Add accurate disclosure of the
>    same-file/name-dependent indirect heuristic, cross-file misses, and return-value
>    over-approximation/misattribution. Retain their fixtures and record these residuals
>    explicitly as deferred, not fixed or accepted risk. No separate interprocedural-rebuild
>    G0 is required now. Reconsider if operational reliance changes or concrete review costs
>    justify it.
>
> 5. **Completion and sequencing.** Proceed through the established
>    Director/Worker/independent-Reviewer workflow. Independent review must cover these
>    specifications and verify the corrected evidence records. F-011 remains OPEN during
>    implementation; eventual closure must distinguish repaired subcases from deferred
>    residuals.
>
> **This ruling completes the G0 design checkpoint, not F-011 remediation. F-040 waits for
> the authorized fixes, passing independent review, and recorded bounded closure; do not
> start it in parallel.**

**Implementation is now authorized for §2a (write-then-execute) and §2d (yaml sanitizer
bypass), exactly as specified above.** §2b and §2c remain deferred (disclosure-only). F-011
disposition stays `OPEN` through implementation; closure must distinguish repaired subcases
from deferred residuals per Council's item 5.
