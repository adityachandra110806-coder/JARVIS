# G1 Independent Review — T2-F011 Implementation

**Scope:** commit `78ad141` — the F-011 fix implementing Council's exact §2a/§2d
specification (`campaigns/T2-remediation/G0-design-F011.md` Section 9) for
`tools/interpreter_trace.py`'s write-then-execute taint-propagation gap and yaml sanitizer
unsafe-suppression gap. This review covers the *implementation*, distinct from
`G1-review-T2-F011-G0.md`, which reviewed the prior *investigation*.

**Reviewer:** Fablefy (Fable 5.1), via the `Agent` tool, `ROLE_SEPARATION = INDEPENDENT`.

**Implementer:** Codex (Astra, `codex exec`/`codex exec resume`, direct — not via `/route`),
per this campaign's established Worker routing.

**Date:** 2026-09-11.

## Verdict: PASS

Fablefy independently attacked all five of Council's numbered requirements and ran every
check itself rather than trusting the commit message — including, notably, dynamically
loading the *pre-fix* version of the module (`git show 78ad141~1:tools/interpreter_trace.py`)
and re-running its `scan_repo('.')` against the current tree to independently cross-check the
"CRITICAL count unchanged by this fix" claim, rather than trusting the Director's `git stash`
based comparison alone. No defects were found.

## Worker-process note (recorded for the durable record, not a defect in the code itself)

Astra's implementation required two follow-up resumes of the same `codex exec` session before
real file edits landed: the first invocation produced only a restated plan with zero file
changes (confirmed via `git status` before trusting the reported "exit code 0"); a first
resume attempt failed on a CLI flag-ordering error (`--sandbox` not valid in that position for
`codex exec resume`); a second, corrected resume attempt appeared to hit a "thread already has
an active writer" conflict — which, on investigation, revealed the *original* first session had
never actually exited despite its outer shell wrapper returning early; it continued running
detached in the background and was the actual source of the final, complete implementation.
The Director tracked this by monitoring file-hash stability and live process state rather than
trusting the outer shell's own completion signal, and did not commit until real, complete,
independently-verified changes were confirmed on disk. This is a process/tooling observation,
not a defect in the resulting code — recorded here since the finding's provenance is part of
this campaign's durable record.

## CRITICAL-count discrepancy — resolved, not a defect

Astra's own sandboxed verification run reported the required numeric CRITICAL-count check
(Council's item 3) as failing with 24 findings against this repository's real source, claimed
identical on unmodified HEAD (i.e., 0 newly introduced), but did not delete or reconcile the
discrepancy — correctly declining to force a false "0" result rather than silently suppressing
it, consistent with Council's explicit instruction. The Director independently re-verified in
a clean, separate environment before committing: `python -m tools.interpreter_trace .` reports
`CRITICAL: 0` on this repository's own tracked source, both with the fix applied and with it
temporarily reverted via `git stash`, with and without `--include-tests`. Astra's "24" could
not be reproduced independently and is most likely transient scratch/test-artifact
contamination from its own sandboxed verification run (this campaign has repeatedly
observed leftover `.pytest_tmp_*`/`.action01_pytest_tmp*` directories from prior sessions;
Astra's own additional pytest runs during its verification may have added to that transient
set before its own cleanup). Fablefy's independent review reproduced the Director's clean
result exactly, including the pre-fix cross-check described above. The verified, on-record
numeric acceptance evidence for Council's item 3 is: **CRITICAL: 0, unchanged by this fix.**

## What was independently verified, by requirement

**A. Write-then-execute (Council's item 1).** `visit_With` exists and is correctly dispatched;
`file_handles`/`path_values`/`file_content` are genuinely separate from `self.tainted`; an
unrelated `.write()` receiver (a fresh, independently-constructed class) is not flagged; a
locally shadowed `open` disables the mechanism; the G0 motivating fixture's finding lands at
the `subprocess.run` line (not the `.write()` line) at severity `HIGH`; a `CRITICAL`-sink
variant (`os.system`) correctly inherits `CRITICAL` rather than a newly-invented tier; all
required controls (safe content, different path, execution-before-write, handle/path
rebinding resolving to the later binding, cross-function isolation) independently re-run and
confirmed correct.

**B. YAML Loader identity (Council's item 2).** The substring check is fully removed
(confirmed via grep and diff — zero remaining matches). Exemption correctly restricted to
verified `yaml.SafeLoader`/`yaml.CSafeLoader` identity across dotted, `from`-import, and
aliased-import forms. Every constructed shadowing/rebinding/wrong-source case fails closed
(still flagged): module-level rebinding, an unrelated class sharing the name, an unrelated
module aliased to `yaml`, a shadowing function parameter, a wrong-source `from`-import. A
genuine `SafeLoader` subclass is still flagged, confirming Council's explicit supersession of
the G0 document's subclass-recognition suggestion was honored. All three of Council's own
corrected adversarial examples (`NotActuallySafeLoader`, `UnSafeLoader`, `UnsafeLoader`)
independently re-run and confirmed correct. The SQL/`execute` exemption is confirmed untouched
by the diff.

**C. Acceptance evidence (Council's item 3).** Only the two authorized fixtures changed their
expected outcomes; the other nine (including the explicitly deferred §2b/§2c family) are
byte-identical in the diff. The strengthened `_report()` helper genuinely checks exact
sink/location/severity/provenance, not mere presence. `tests/test_steps_2_5.py` (23 passed,
file itself untouched by the commit) and `capabilities/tests/test_security_assistant.py`
(4 passed) both independently re-run. `--json` output and all three exit-status codes (0/1/2)
independently exercised and confirmed unchanged.

**D. Full repro script.** `54/54` fixtures matched their expected outcome on independent
execution — confirmed the exact number, not just a rounded claim, and independently verified
the 11-original + 43-new = 54 arithmetic against the actual case lists in the diff.

## Recommendation

**PASS.** F-011's §2a (write-then-execute) and §2d (yaml sanitizer unsafe suppression) gaps
may be recorded as repaired. §2b (cross-file propagation) and §2c (return-value taint) remain
explicitly deferred per Council's ruling — no code change was made or authorized for those
categories, confirmed untouched in the diff. Per Council's item 5, F-011's eventual closure
record must distinguish these repaired subcases from the deferred residuals rather than
treating the finding as uniformly closed.
