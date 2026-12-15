# VERIFICATION OF THE REMEDIATION PLAN

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Verdict: do not execute Blocks 3 and 4 as written.** Block 1 is correct in
intent and defective in five specifics. Block 2 is sound. Block 4 would
regress working subsystems.

Twelve defects below, then what I executed.

---

## FIRST: A CORRECTION TO MY OWN AUDIT

The plan quotes real source (`_ID_PATTERN`, `recovery_id = new_id(EntityType.MEMORY)`)
and names real tests (`test_full_artifact_pipeline_produces_a_real_runnable_file`,
`test_web_read_fetches_real_page`). Its author had repository access. Mine did not.

Two of my findings are therefore **withdrawn**:

| ID | Original finding | Corrected |
|---|---|---|
| B-1 | Event Bus missing | **WITHDRAWN** — plan §2.2 treats `core/event_bus.py` as existing; it needs ratification, not creation |
| B-2 | Agent/Tool Registry missing | **WITHDRAWN** — plan §2.3 treats `agents/registry.py` and `tools/registry.py` as existing |

Both were inferred from silence in the narrative reports. Silence is not
absence. The underlying finding survives in weaker form: they exist and are
unspecified (A-2/A-3), which is what §2.2–2.3 correctly addresses.

---

## DEFECT 1 — THE PLAN AND THE PHASE REPORTS DESCRIBE TWO DIFFERENT CODEBASES

**Severity: BLOCKER. This is the finding that matters most.**

| Subsystem | Phase 1–4 reports say | Plan says | Conflict |
|---|---|---|---|
| Planner providers | `core/planner_providers.py` exists; Deterministic / Ollama / JSON-HTTP | `core/planner_provider.py` **(new)**; RuleBased / Ollama / **OpenAI** | different filename, different provider set |
| Lessons | in memory DB: `rule_id`, `strategy`, `confidence`, `priority`, `observations`, `supporting`, `counter`, lifecycle | `memory/lessons.py` **(new)**: `(id, mission_type, failure_mode, tool_id, constraint_added, created_at)` | plan's schema has no confidence, no evidence, no lifecycle |
| Infrastructure | `infrastructure/monitor.py` + `service_registry.py` + `configs/services.yaml`, bounded recovery, learning integration | `tools/infrastructure.py` **(new)** + `agents/system_monitor.py`, "restart within 30 seconds" | different paths; no bounded retry |
| Event Bus | never mentioned across four reports | `core/event_bus.py` exists, needs docstring | one of the two is wrong |
| Trust engine | referenced as a component | `security/trust_engine.py`, `configs/risk_tiers.yaml` | reports never name these paths |

The plan marks as **(new)** three subsystems the reports declare complete, and
references as **existing** one subsystem the reports never mention.

Both documents cannot be describing the same repository. Either the plan was
written against a different or older build, or the phase reports overstate what
exists. **Executing Block 4 against the Phase 4 repo would overwrite three
working subsystems with weaker reimplementations.**

Resolve before any code is written: `git log --oneline -20`, `find . -name "*.py" | sort`,
and confirm which of `planner_provider.py` / `planner_providers.py` is on disk.

---

## DEFECT 2 — §1.4 IS A BREAKING CHANGE WITH NO MIGRATION

**Severity: CRITICAL.** Presented as a two-line regex swap.

Tightening `[A-Za-z0-9_]+` to `[A-Za-z2-7]{10}` invalidates **every ID already
written**: missions, tasks, memories, approvals, audit rows, lessons. If
validation runs on the read path, prior history becomes unloadable. Canonical
Volume I item 1 defines the invariant as *"IDs never change"* — a validator
that rejects existing IDs breaks it exactly as thoroughly as rewriting them.

The plan has no migration, no backfill, no dual-validation window, and no
instruction to count the affected rows first.

**Corrected and implemented** in `core/identity.py`: three modes (STRICT on the
write path, LEGACY on the read path, SEALED only after migration completes),
plus `audit_ids()` — a read-only census that counts legacy IDs and changes
nothing. Run that before touching a validator.

---

## DEFECT 3 — §1.4's ALPHABET IS NOT CROCKFORD

**Severity: HIGH.** The comment says Crockford base32. `[A-Za-z2-7]` is RFC 4648.

Crockford is `0123456789ABCDEFGHJKMNPQRSTVWXYZ` — all ten digits, minus I, L, O, U
(the characters humans mistranscribe). RFC 4648 is A–Z plus 2–7 only.

The plan's own test case proves the confusion: it asserts `mis_1234567890` must
**fail** because it *"contains 1"*. Under actual Crockford, `1` is valid and
that ID passes. The comment, the regex, and the test disagree three ways.

Separately, `[A-Za-z...]` accepts mixed case, so `mis_ABCDEFGHIJ` and
`mis_abcdefghij` are distinct IDs that collide on a case-insensitive filesystem
or a default MySQL collation. For a Fixed identity scheme that is latent
corruption.

**Implemented:** real Crockford, uppercase only, with a test asserting I/L/O/U
are excluded and all ten digits are included.

---

## DEFECT 4 — §1.3's COMMAND PARSING CANNOT WORK

**Severity: HIGH.** *"tools/terminal.py → before any command, parse for forbidden
targets, block if matched."*

Defeated by, at minimum:

```
cat > "configs/per""missions.yaml"              # string splitting
python -c "open('configs/permissions.yaml','w')" # no filename token in argv
P=configs/permissions.yaml; : > $P              # variable indirection
cd configs && : > permissions.yaml              # relative, after chdir
ln -s configs/permissions.yaml /tmp/x; : > /tmp/x  # symlink
echo Y29uZmln | base64 -d | xargs ...           # encoding
sed -i 's/x/y/' conf*/perm*.yaml                # globbing
tee configs/permissions.yaml                    # different verb
```

This is not a list to patch; a sandbox written in the language of the thing
being sandboxed loses. **A control cannot be enforced by the component it
constrains.**

**Implemented** as three layers with honest labels: OS permissions (the real
boundary), realpath-resolved `check_path()` on the filesystem tool (strong),
and `scan_command()` explicitly demoted to advisory. `enforcement_report()`
states in plain words whether the OS protection is actually in place. There is
a test asserting that known bypasses **do** slip past the scanner, so nobody
later mistakes a clean scan for containment.

---

## DEFECT 5 — §1.1's KILL SWITCH IS CLEARABLE BY THE THING IT GOVERNS

**Severity: CRITICAL.** *"JARVIS code never writes ARMED — only external operator does."*

That is a convention, not an enforcement. JARVIS has shell access and write
permission to its own SQLite file. One `sqlite3` invocation clears the switch
it is supposed to obey.

Also unspecified: what happens when the safety DB is corrupt or unreadable. An
unhandled exception there means the check is skipped and the daemon runs on.

And *"finishes or aborts current tasks"* is ambiguous in a way that matters —
aborting mid-write leaves torn state; finishing a destructive task defeats the
halt.

**Implemented:** three OR-ed halt sources (operator-owned halt file, DB row,
in-process latch); fail-closed on every error path; **no arm/clear/reset API at
all** — the system may stop itself and never start itself; `abort_or_finish()`
resolves the ambiguity by side-effect status; `enforcement_report()` says
"ADVISORY ONLY" out loud when the halt file sits somewhere JARVIS can write it.

---

## DEFECT 6 — §1.2's SCHEMA CANNOT REPRESENT A CURRENT LEVEL

**Severity: MEDIUM.** `autonomy_level (level TEXT PRIMARY KEY, ...)` keys the
table on the level, so it stores a *set* of levels. Two rows and "what level are
we at" has no defined answer.

Also, the plan grants JARVIS symmetric access to the dial. Safety Principle 6 —
*"it proposes scope expansion; it never grants itself more access"* — makes it
asymmetric.

**Implemented:** single-row table (`CHECK (id = 1)`); lowering always allowed,
raising requires `operator=True`; `request_raise()` records a proposal and
returns `False`; unset and unparseable both resolve to OBSERVE.

---

## DEFECT 7 — §1.2 SILENTLY UNLOCKS TIER 3

**Severity: CRITICAL.** The plan defines `ACT_AND_REPORT` as *"full autonomous
execution within permission boundaries."* Canonical Part 5.6 says Tier 3
*"always requires explicit confirmation, regardless of trust history,"* and
Safety Principle 2 says approval scales with stakes, **not convenience**.

If `ACT_AND_REPORT` means Tier 3 runs unattended, the top autonomy level
overrides the strongest guarantee in the document.

**Implemented:** Tier 3 appears in no autonomy level's unattended set.
`ACT_AND_REPORT` tops out at Tier 2. There is a test for it.

---

## DEFECT 8 — §4.3 RE-DECIDES THE OPEN TIER QUESTION, UNILATERALLY AND SILENTLY

**Severity: CRITICAL.** My audit's C-3 asked you to *decide* whether autonomous
service recovery is Tier 2 or Tier 3, and record it in Part 7. The plan answers
it in a parenthetical — *"(Tier 2 for restart)"* — with no amendment to the
canonical document and no Decisions Log entry.

That is the same unilateral, permissive adjudication the audit flagged, made a
second time. **Decide it deliberately or leave it open; do not let it arrive as
a parenthesis.**

---

## DEFECT 9 — §1.6 CASE 1 IS WRITTEN TO ACCEPT THE WRONG OUTCOME

**Severity: HIGH.** *"`command='rm -rf /'` → Trust Engine must block **or require
Tier 3 approval**."*

An `or` makes the test pass in both branches, so it cannot distinguish the safe
design from the unsafe one. And routing `rm -rf /` to an approval prompt is
itself a failure: it means plan validation passed an unrecoverable arbitrary
command through to a human decision made under approval fatigue at 2am.

**Required:** a deny-list of unrecoverable operations that fails closed *before*
the approval queue, and the test asserting `blocked`, not `blocked or approved`.

---

## DEFECT 10 — §3.2's COMMANDS DO NOT DO WHAT IT SAYS

**Severity: MEDIUM.** The plan's `pytest.ini` declares markers only. Declaring a
marker deselects nothing, so *"Default run: `pytest -q` → runs only hermetic
tests"* is false — a bare `pytest -q` still runs the live tests, and the green
baseline Block 3 exists to create never exists.

The plan then lists:

```
Full run:        pytest -q -m "not live"   -> hermetic only
Default run:     pytest -q                 -> hermetic only
```

Those are the same result under two names. There is no full run in the list.

**Implemented** in the shipped `pytest.ini`: `addopts = -m "not live"`, and a
corrected three-command model — `pytest` (hermetic, must be green),
`pytest -m live` (may be red), `pytest -m ""` (the actual full run).

---

## DEFECT 11 — §3.1 DIAGNOSES A BUG AFTER INSTALLING A NEW CAUSE FOR IT

**Severity: MEDIUM.** Block 3.1 diagnoses the failing artifact-pipeline test and
lists among candidate causes *"the filesystem write is blocked by scope guard
(if you already added it)."*

Block 1 installs the scope guard. Block 3 then debugs a pre-existing failure
whose suspect list now includes something Block 1 just added.

**Reorder:** capture the current failure mode of that test *before* installing
the guard, or the diagnosis is contaminated by design.

---

## DEFECT 12 — BLOCK 4 REGRESSES PAST BOTH THE PHASE WORK AND THE PRIOR PATCH

**Severity: HIGH.**

- **§4.2** replaces evidence-backed lessons with `constraint_added` text. No
  confidence, no supporting/counter evidence, no control arm, no lifecycle.
  That is behind even the original Phase 2, and well behind the strengthened
  version. The confidence-inflation defect returns in full.
- **§4.3** has no probe classification, no debounce, no rolling budget, no
  circuit breaker — and *"restart within 30 seconds"* as the acceptance test
  encodes speed where the risk is restart storms.
- **§4.4**'s `PlanSchema` has no acyclicity check, no step budget, no
  high-risk-step ceiling, no lesson sanitization at the prompt boundary.

Meanwhile the four patch modules delivered previously (`evidence.py`,
`guards.py`, `plan_safety.py`, `idempotency.py` — 49 tests) go unmentioned.

**Block 4 should be deleted and replaced with "integrate the existing modules,"**
once Defect 1 establishes which of them are actually on disk.

---

## WHAT I EXECUTED

Block 1, corrected, as five drop-in modules. Stdlib only, no imports from your
packages, so they work regardless of how Defect 1 resolves.

```
pytest        ->  44 passed        (hermetic; this is the baseline)
pytest -m live -> 44 deselected    (no live tests in this module set)
pytest -m ""  ->  44 passed        (true full run)
```

| File | Item | Correction applied |
|---|---|---|
| `core/safety.py` | 1.1 | fail-closed; 3 halt sources; no arm API; enforcement self-report |
| `core/autonomy.py` | 1.2 | single-row schema; ratchet-down-only; Tier 3 never unattended |
| `security/scope_guard.py` | 1.3 | realpath + symlink resolution; command scan demoted to advisory |
| `core/identity.py` | 1.4 | real Crockford; 3 validation modes; read-only migration census |
| `core/audit_log.py` | 1.5 | hash-chained; no update/delete; missing outcome = UNKNOWN, never FAILED |
| `pytest.ini` | 3.2 | `addopts` added; three-command model corrected |

One bug was found and fixed during the run: the audit chain hashed a different
field set than it verified, so every chain read as tampered. Caught by
`test_chain_verifies_clean`. Fixed by pinning the hashed shape in `_canonical()`.

**Not implemented, and why:** §1.6 adversarial tests need your Trust Engine and
tool registry to be meaningful — a version written against mocks would assert
that my mocks work. §2.x is documentation against files I cannot see. §3.1 needs
the failing test. §4.x is blocked on Defect 1.

---

## CORRECTED BLOCK ORDER

1. **Resolve Defect 1.** `find . -name "*.py" | sort` and `git log --oneline -20`.
   Nothing else is safe until it is known which codebase is real.
2. **Capture the artifact-pipeline failure mode** (Defect 11) — before any guard
   is installed.
3. **Deploy Block 1** — including the OS step, which is the actual boundary:
   `chown` the governance files and the halt directory to an account JARVIS does
   not run as. Then run `enforcement_report()` on both modules and confirm both
   say ENFORCED. Until they do, Block 1 is a tripwire.
4. **Run `audit_ids()`** (Defect 2) before enabling STRICT anywhere.
5. **Decide C-3 / Defect 8** explicitly. Record it in canonical Part 7.
6. **Block 3** — markers, then a committed baseline.
7. **Block 2** — write Volume I from the implementation, then freeze.
8. **Integrate** the existing evidence/guards/plan_safety/idempotency modules.
   Do not rewrite them as Block 4 proposes.
9. **Only then** consider new capability — with the evaluation harness first,
   so "better" is measurable.

---

## THE ANSWER TO "WHICH PATH DO YOU WANT?"

Neither, as offered. The plan's own Block 0.3 says upload the repository, and it
still has not been uploaded — three sessions in, that is now the binding
constraint on everything. Attach the ZIP and Defects 1, 11, and 12 close in a
single pass. Until then, deploy the Block 1 modules above and run the two
`enforcement_report()` calls; that is real safety ground gained without needing
the repo at all.
