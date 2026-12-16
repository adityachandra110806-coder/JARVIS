# VERIFICATION — REMEDIATION ORDERING DOCUMENT

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Verdict: the ordering is broadly correct and a clear improvement on the
previous plan.** Seven defects, one of them a safety regression. Then what I
executed against it.

---

## WHAT IT GETS RIGHT

Recorded first, because most of it is right and the corrections below are
adjustments, not a rejection.

- Kill switch first, before any other work. Correct.
- E-2 promoted to a full trace rather than a grep, with the forward chain
  written out explicitly. Correct, and it is the reason the tracer below exists.
- Capability and autonomy as independent axes, with the sharpest possible test:
  *"A powerful JARVIS at autonomy 0 should still be incapable of acting."*
- C-3 answered with a recommendation rather than left open.
- E-1 framed as "are these functions actually **called** by production code",
  not "do the files exist". That distinction is the whole finding, and
  `audit.sh` already automates it in the `wired()` check.
- D-1's insistence on `Commit: abc123 / Collected: N` over "around 146".
- The closing instruction not to let an implementation agent fix all 30 findings
  at once. That is the most valuable paragraph in the document.

---

## DEFECT 1 — THE STOP-WORK ORDER WAS DROPPED

**Severity: CRITICAL. This is a regression against the previous plan.**

The earlier remediation plan opened with:

> BLOCK 0: STOP-WORK ORDER — 1. Stop the JARVIS daemon if it is running.

This document's Block 0 is *"get the actual repository into the audit"* and
contains no instruction to stop the daemon. It then spends Block 0 and Priority
1 gathering artifacts, running a baseline, and building a kill switch — while
the thing the kill switch exists to stop keeps running.

Priority 1's own heading says *"Stop autonomous operation until safety controls
exist."* The document names the goal and omits the step that achieves it.

**Required, before Block 0:** stop the daemon. It is one command and it is
free. The kill switch is how you stop it *next* time; it is not how you stop it
now.

---

## DEFECT 2 — C-1's REQUIREMENT IS ONLY SATISFIABLE FAIL-CLOSED, AND THE DOCUMENT NEVER SAYS SO

**Severity: HIGH.**

> "a mechanism that can stop autonomous activity without: LLM, network, UI,
> database, JARVIS cooperation"
> "LLM unavailable / network unavailable / database unavailable → kill switch
> still works"

"Works without a database" has exactly one solution: **absence of readable
state must mean halted.** Any implementation phrased as "read the row; if it
says TRIPPED, stop" fails this requirement precisely when it matters — a
missing or corrupt database yields no TRIPPED row, so the daemon runs on. That
is fail-open, and it is the natural way to write it.

The document states the requirement and never states the property that
satisfies it, so an implementer can meet the letter and invert the meaning.

**Implemented and tested:** unreadable store → `HaltSource.FAIL_CLOSED` →
halted. Test: `test_works_with_no_database_at_all`. Also
`test_works_with_no_network_or_llm` asserts by source inspection that the halt
path imports no network module at all, so "without network" is structural
rather than asserted.

---

## DEFECT 3 — BACKUP IS ORDERED AFTER THE THINGS THAT CREATE THE DATA IT PROTECTS

**Severity: HIGH.**

Sequence position 21 is *"BACKUPS + RESTORE TEST"*. It sits after:

- position 13, audit log — the tamper-evident record of everything JARVIS did
- position 17, evaluation harness — benchmark results
- position 18, six memory types — all accumulated learned state

So the plan builds the valuable state, then protects it eight steps later. Every
step between 13 and 21 is a window in which a disk failure loses the audit trail
the whole remediation exists to establish.

The document's own line is the argument against its own ordering: *"A backup
that has never been restored is only a backup hypothesis."* The same reasoning
applies to timing — a backup scheduled after the data exists is only a backup
intention.

**Move backup to immediately after position 13.** It is a cron job and a
restore test; it does not need to wait for the memory architecture.

---

## DEFECT 4 — E-2 AUDITS ONE DIRECTION OF A TWO-DIRECTION BOUNDARY

**Severity: HIGH.**

The trace given is:

```
LLM output -> plan -> tool registry -> tool arguments -> executor -> interpreter
```

That is the forward path, and auditing it is necessary. The return path is
missing entirely:

```
web page / tool output -> mission result -> reflection -> lesson text -> planner prompt
```

Anything JARVIS reads can become instruction-shaped text inside the next
planning prompt. With Playwright and browser agents in the architecture, this is
a live path, and it is not covered by anything in the forward audit — the
injection lands before the model produces a plan, so plan schema validation
never sees it.

**Both directions, or the boundary is half-audited.** The mitigation already
exists in `plan_safety.sanitize_lessons()` from the earlier patch: lessons
render from an allowlisted strategy enum plus numbers, and unknown ids are
dropped rather than escaped. It needs integrating, which is position 7.

---

## DEFECT 5 — POSITIONS 11-15 LIST THE SAME WORK TWICE

**Severity: MEDIUM (clarity, but this plan will be executed by an agent).**

```
11. WRITE VOLUME I
12. IDENTITY + PERMISSION + TRUST/APPROVAL     <- Volume I chapters 1-3
13. AUDIT LOG                                  <- Volume I chapter 4
14. EVENT BUS                                  <- Volume I chapter 5
15. TOOL + AGENT REGISTRIES
```

Position 11 is the container for 12-14. Read literally, an implementation agent
writes the specs at 11 and writes them again at 12-14. The prose sections are
consistent (Priority 7 = write the five specs, Priority 8 = implement them); the
condensed sequence collapses the distinction.

**Rewrite as:** `11. WRITE VOLUME I (all five chapters)` then
`12. IMPLEMENT/RATIFY: identity, permissions, trust, audit log, event bus,
registries` — spec and implementation as two phases, not five ambiguous entries.

---

## DEFECT 6 — POSITIONS 18-20 MAY BE BUILDING THINGS THAT ALREADY EXIST

**Severity: MEDIUM.**

Priority 8 schedules *"B-1 — Event Bus implementation"*, *"B-2 — Agent
Registry"*, and *"Tool Registry"* as construction work, hedged with *"if the
repository genuinely has none"*.

I withdrew B-1 and B-2 last session: the previous remediation plan referenced
`core/event_bus.py`, `agents/registry.py`, and `tools/registry.py` as existing
files needing docstring headers, not creation. That document's author had repo
access; mine did not.

More importantly, this sits on top of an unresolved contradiction I raised and
this document does not address: **the previous plan and the Phase 1-4 reports
describe two different codebases** — `planner_provider.py` vs
`planner_providers.py`, `memory/lessons.py` marked *(new)* against lessons the
reports say already exist, `tools/infrastructure.py` *(new)* against
`infrastructure/monitor.py`.

**Positions 18-20 are verification tasks, not build tasks, and they are blocked
on resolving which codebase is real.** `find . -name "*.py" | sort` and
`git log --oneline -20` settle it in thirty seconds.

---

## DEFECT 7 — NO FAILURE PATH BETWEEN GATES

**Severity: MEDIUM.**

The document specifies the right loop:

> "Audit → inspect → plan → implement one gate → test → audit again → commit."

It never says what happens when a gate fails. No rollback procedure, no
"revert and stop" rule, no definition of which gates are hard stops versus
advisory. For a 25-step sequence executed by an implementation agent against a
system with a live daemon, "what do we do when step 9 goes red" is not
optional.

**Add:** each gate declares a pass condition and a rollback command; a failed
hard gate reverts the commit and stops the sequence rather than proceeding to
the next number.

---

## A NOTE ON THE PROPOSED WORKING ARRANGEMENT

> "once you have Codex operating against the actual repository, it can be used
> as the repository-side implementation agent while I act as the
> architecture/audit/review layer here."

Worth naming plainly, given the history in this thread. The original problem was
AI-generated claims about a codebase that could not be verified. Four documents
of build reports produced test counts that do not reconcile. The proposed
remedy is one AI implementing and another AI reviewing.

That can work, but only if the human stays the verifier on the safety gates
specifically. In this chain the things that have actually caught errors are
running code and reading output — my own audit had two findings withdrawn once
better evidence arrived, and this session's audit-log hash chain was broken
until a test failed. Review-by-description caught neither.

**Concretely:** for the kill switch, the scope guard, and E-2, run the commands
yourself and read the output yourself. Everything else can be delegated.

---

## WHAT I EXECUTED

Repository still not attached — fourth session, and it remains the binding
constraint. I executed the sequence positions that do not require it.

```
pytest          ->  67 passed        (hermetic baseline)
pytest -m live  ->  67 deselected
pytest -m ""    ->  67 passed        (true full run)
```

### Position 3 — interpreter trace (the security gate)

`tools/interpreter_trace.py` — an AST taint tracer, not a grep, per the
document's *"don't stop at grep"*.

It traces model-controlled values (parameters and payload subscripts named in
the document's list, plus `sql`, `statement`, `objective`, `prompt`, `template`
which the list omits) through assignment, reassignment, and f-string
interpolation, into 38 interpreter sinks across seven classes: shell, python
eval/exec, deserialization, filesystem, SQL, network, and browser.

Verified against a synthetic repo:

```
[CRITICAL] tools/terminal.py:5 in execute()
    sink:     subprocess.run  (subprocess with shell=True)
    tainted:  input_payload['command']
```

It correctly did **not** flag an adjacent `safe_restart()` using an allowlist
and `shell=False` — which is the architecture the document asks for. It also
does not flag `yaml.load` with `SafeLoader` or parameterized SQL. Exit 1 on any
CRITICAL, so it drops straight into CI.

Run: `python -m tools.interpreter_trace /path/to/jarvis-repo` (any non-zero exit is a stop; exit codes in `HARDWARE_RUNBOOK.md` Stage 7)

The output states its own limits rather than implying a clean run is proof: it
cannot follow dynamic dispatch, taint through `self` attributes, or values
resolved from config at runtime. Self-scanned, it reports its own `open(path)`
as MEDIUM.

### Position 5 — recovery authorization

`core/recovery_authorization.py` makes the document's C-3 recommendation
enforceable. *"Tightly scoped"* and *"hard blast-radius limit"* had no numbers,
and unnumbered policy is how the Tier-2 assumption got made the first time.

Blast radius on four axes, because a restart storm can be wide, deep, untimed,
or fatal:

| Axis | Bound | Default |
|---|---|---|
| WIDTH | distinct services auto-recovered per window | 2 |
| DEPTH | attempts per service | delegated to `guards.py` |
| TIME | permitted hours | any (configurable) |
| CLASS | permanent deny list | audit, auth, database, vault, jarvis itself |

CLASS is the axis most easily forgotten and the most damaging: auto-restarting
the audit log or the database destroys the evidence needed to understand the
incident. That list is code, not config, so it cannot be edited by anything that
can edit config. Failed attempts consume blast radius too — a failed restart
still perturbed the system.

Includes a drafted Part 7 Decisions Log entry, so C-3 stops being an
implementation assumption.

### Position 2 — kill switch, retested against the new requirements

The document added acceptance criteria the previous plan did not state. Four
tests added: works with the database deleted, no network/LLM imports anywhere in
the halt path (asserted by source inspection), a ten-tick daemon loop performing
zero actions while halted, and dispatch gating that raises rather than returns
(a boolean gate is ignorable by a caller who forgets to check).

### Cross-subsystem consistency

`test_tier_3_denial_is_unattended_nowhere` asserts the two independent
subsystems agree: the authorizer returns Tier 3 for an unlisted service, and the
autonomy dial refuses Tier 3 at every level including `ACT_AND_REPORT`. Each
alone is a policy; together they are an invariant.

---

## CORRECTED SEQUENCE

```
 0. STOP THE DAEMON                        <- restored (Defect 1)
 1. Resolve which codebase is real         <- blocks 6, 18-20 (Defect 6)
 2. Get repo in; run audit.sh; save baseline
 3. KILL SWITCH                            <- done, fail-closed (Defect 2)
 4. INTERPRETER TRACE, BOTH DIRECTIONS     <- tracer done; return path (Defect 4)
 5. AUTONOMY DIAL                          <- done
 6. RECOVERY AUTHORIZATION                 <- done; decision entry drafted
 7. SELF-SCOPE-EXPANSION TESTS             <- partial; needs repo objects
 8. INTEGRATE THE FOUR PATCH MODULES
 9. HERMETIC BASELINE + COVERAGE
10. PHASE NUMBERING
11. WRITE VOLUME I (five chapters)         <- de-duplicated (Defect 5)
12. AUDIT LOG                              <- done as a module; ratify as Ch.4
13. BACKUP + RESTORE TEST                  <- moved up from 21 (Defect 3)
14. IMPLEMENT/RATIFY event bus, registries <- verify first, build only if absent
15. LOCAL INFERENCE DECISION
16. EVALUATION HARNESS
17. SIX MEMORY TYPES
18. DATABASE / MONITORING BUILD-vs-BUY
19. WORLD MODEL / DISAGREEMENT
20. PART 7 + PART 9 + CANONICAL UPDATE
21. FINAL AUDIT
```

Every gate needs a declared pass condition and a rollback command (Defect 7). A
failed hard gate reverts and stops; it does not advance to the next number.

---

## THE TWO COMMANDS THAT MATTER MOST RIGHT NOW

Neither needs me, and both can run before the repo is attached anywhere:

```bash
# 1. Stop the daemon. Free, immediate, and the plan forgot it.
systemctl stop jarvis    # or however it is started

# 2. Then, against the repo:
python -m tools.interpreter_trace /path/to/jarvis-repo
```

If step 2 exits non-zero, the ordering document's own rule applies: halt the
remainder of the remediation and fix that first.
