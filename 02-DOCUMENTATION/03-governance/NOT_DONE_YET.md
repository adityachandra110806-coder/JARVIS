# JARVIS — "NOT DONE YET" AUDIT REPORT

> **Reconciliation 2026-12-08 (record only; the verdicts below are NOT edited).** This report is dated 2026-08-13 and was written without repository access. Nine items were reconciled against code on 2026-09-08; the other 21 were reconciled against `aec1c87` on 2026-12-08. Across the 30 items, against current code:
> - 5 resolved and 4 revised per the 2026-09-08 pass (re-confirmed 2026-12-08; C-5 is now "largely resolved"; caveats on C-1, C-3, B-3, B-1, B-2)
> - 3 resolved (D-1, D-2, E-3)
> - 2 superseded (D-3, D-4)
> - 8 partially resolved (A-1, A-5, B-4, C-4, D-5, E-1, E-2, G-1)
> - 8 still open: A-2, A-3, A-4, B-5 and G-2 are formally deferred by Council ruling G4 of 2026-11-28 (Aditya may overrule); B-6, F-1 and F-2 are open with no deferral
>
> See CLAUDE.md "Status and Known Gaps". No decision is made by this note.
>
> **Addendum 2026-12-11 (record only; no verdict or count above is changed).** The 2026-12-08 pass was made against `aec1c87`, before the platform layer (`01-CORE-ENGINE/jarvis_platform/`) was in the tree. Read against the tree that contains it (audit item D11), six items look different. In every case the code exists; none of it is validated on real services or a provisioned host, so no item moves to "resolved":
> - **B-1 Event Bus:** the platform daemon uses an in-process `InMemoryBus`; `jarvis_platform/bus/redis_bus.py` exists and is not wired. The kernel still has no bus.
> - **B-2 Tool/Agent Registry:** the platform tool registry declares scopes and `jarvis_platform/agents/` exists; the scopes are not an enforced boundary.
> - **B-6 World Model:** `jarvis_platform/world/` exists and the daemon steps it, fed only by missions, the scheduler and daemon health. Still absent from the kernel.
> - **C-4 "disagree loudly":** the platform daemon builds a real `core.objection.ObjectionLog`, ON by default (Owner Decision 6). The kernel `Runtime` still builds none (F-002).
> - **F-2 local inference:** `JARVIS_PLANNER_PROVIDER` is read and an `OllamaProvider` exists (`jarvis_platform/planner/providers.py`); it has never run against a live local model.
> - **H-1 memory types:** `jarvis_platform/memory/` labels six types over one SQLite store with lexical search; not validated as six distinct memory systems.
>
> F-1 (infrastructure): the runtime host is decided (a dedicated WSL2 distro on the owner's laptop, Owner Decisions 33/34/40) and host scripts exist in `deploy/wsl/` and `deploy/nightshift/`; none has been run, and no host is provisioned.

**Audit date:** 13 August 2026
**Auditor stance:** strict. Nothing is marked PASS on assertion alone.
**Sources of truth used:**
1. `JARVIS_Canonical_Document.pdf` (Parts 1–9) — the declared single source of truth
2. Phase 1–4 build reports for JARVIS v1.5 (narrative text, supplied by the builder agent)
3. Prior review + patch modules delivered in the previous session

---

## 0. BLOCKING CONDITION — THE VERIFICATION LOOP COULD NOT BE RUN

**Status: BLOCKED. Not a finding about the code — a finding about the audit.**

No codebase was provided. Contents of `/mnt/user-data/uploads/`:

```
JARVIS_Canonical_Document.pdf     185,763 bytes
receiptgenerationprint_copy.pdf   204,207 bytes   (unrelated; not audited)
```

A filesystem-wide search returned no `executive_agent.py`, no `planner_providers.py`,
no `service_registry.py`, no repository archive, no `jarvis_*.db`.

**Therefore no test command was run, and none will be reported as run.** Every
claim in the Phase 1–4 reports about test counts, pass rates, module behaviour,
and security boundaries is recorded below as **UNVERIFIED**, not as pass or fail.
That word is used precisely: it means the evidence does not exist in this audit,
not that the claim is false.

This matters more than usual for this project. The builder agent's own reports
repeatedly and correctly refuse to convert environmental failures into fake
green results. An auditor that then invents a test run would destroy the exact
property those reports were protecting.

To lift this block, attach **one** of:
- the Phase 4 repository archive, or
- the repo plus `jarvis_memory.db` / `jarvis_infrastructure.db` (state is
  half the audit — the DBs show what the learning system actually believes)

`audit.sh` (shipped alongside this report) runs the full gate list the moment
the repo is present.

---

## 1. SEVERITY KEY

| Level | Meaning |
|---|---|
| **BLOCKER** | Cannot proceed to the next phase until resolved |
| **CRITICAL** | Violates a Non-Negotiable Safety Principle or a Fixed-category contract |
| **HIGH** | Correctness or security defect with a plausible path to real damage |
| **MEDIUM** | Architectural drift or unmanaged risk |
| **LOW** | Hygiene, documentation, reproducibility |

---

## 2. FINDINGS SUMMARY

| ID | Finding | Severity | Status |
|---|---|---|---|
| A-1 | Two incompatible phase-numbering schemes in active use | HIGH | NOT DONE |
| A-2 | Volume I (all 5 Fixed specs) unwritten — Part 8 status still "in progress" | CRITICAL | NOT DONE |
| A-3 | Fixed subsystems were implemented **before** their specs — Part 8 inverted | CRITICAL | NOT DONE |
| A-4 | Part 9 open decisions never closed | MEDIUM | NOT DONE |
| A-5 | Part 7 Decisions Log missing every decision made during v1.5 | MEDIUM | NOT DONE |
| B-1 | Event Bus (Fixed) — no evidence it exists | CRITICAL | MISSING |
| B-2 | Agent Registry / Tool Registry (Fixed) — no evidence | HIGH | MISSING |
| B-3 | Audit & Approval Log schema (Fixed) undefined; immutability unproven | CRITICAL | NOT DONE |
| B-4 | ID scheme (Fixed) undocumented; "IDs never change" invariant untested | HIGH | UNVERIFIED |
| B-5 | Permission model (Fixed) referenced but never specified | HIGH | NOT DONE |
| B-6 | World Model — absent from all four phase reports | MEDIUM | MISSING |
| C-1 | **No kill switch.** Doc calls it "worth building first"; daemon is live | CRITICAL | MISSING |
| C-2 | Autonomy dial does not exist (Safety Principle 5) | CRITICAL | MISSING |
| C-3 | Autonomous daemon restarts services with no Tier-3 confirmation | CRITICAL | UNRESOLVED |
| C-4 | No "disagree loudly" mechanism (Safety Principle 3) | MEDIUM | MISSING |
| C-5 | Self-scope-expansion invariant (Principle 6) has no test | HIGH | NO TEST |
| D-1 | Test counts do not reconcile across the four reports | HIGH | NOT DONE |
| D-2 | No full-suite result ever reported for Phase 4 | HIGH | UNVERIFIED |
| D-3 | "Same 13 environmental failures" unverified after suite grew | MEDIUM | UNVERIFIED |
| D-4 | "Compilation succeeded" presented among test evidence | LOW | NOT DONE |
| D-5 | No coverage data; tests authored by the code's author | MEDIUM | NOT DONE |
| E-1 | Prior review patch delivered but not integrated | HIGH | NOT DONE |
| E-2 | Tool-registry passthrough-field grep never performed | CRITICAL | NOT DONE |
| E-3 | Live-test pytest markers not added | MEDIUM | NOT DONE |
| F-1 | Phase 0 infrastructure (Part 5.1) — no evidence of any of it | HIGH | UNVERIFIED |
| F-2 | Local inference leg non-operational; "local-first" unachievable today | HIGH | NOT DONE |
| G-1 | SQLite used where 5.4 specifies PostgreSQL/Redis — undocumented | MEDIUM | NOT DONE |
| G-2 | Phase 3 built proprietary monitoring; 5.5 classifies it as **Reuse** | HIGH | VIOLATION |
| H-1 | 5 of 6 required memory types absent | HIGH | MISSING |
| I-1 | No evaluation harness; planner quality unmeasurable | HIGH | MISSING |

**Total open items: 30.** Zero items in this audit are marked DONE, because
zero could be verified.

---

## 3. CATEGORY A — CANONICAL DOCUMENT INTEGRITY

### A-1 — Two incompatible phase-numbering schemes are in active use — HIGH
The canonical roadmap (Part 6) defines Phase 0 Infrastructure, Phase 1 Skeleton
platform, Phase 2 Mission Engine + Planner, Phase 3 Multi-agent expansion,
Phase 4 Tier-2 runtime qualities, Phase 5 Tier-3 capabilities.

The build reports use an entirely different scheme: Phase 1 Mission Truth,
Phase 2 Learning, Phase 3 Infrastructure Recovery, Phase 4 LLM Planner.

These collide at every number and agree at none. Canonical Phase 3 is the Event
Bus and Agent Registry; build Phase 3 is service recovery. Canonical Phase 4 is
the always-on daemon and personality; build Phase 4 is the planner abstraction.

**Consequence:** the sentence "Phase 3 is complete" has two meanings and no way
to tell which was intended. Every status report, every future prompt containing
the word "phase", and every roadmap decision is now ambiguous.

**Required:** rename the build track (suggest `v1.5-H1`…`v1.5-H4`, H for
*hardening*), or renumber the canonical roadmap, and record the mapping in
Part 7. Do not leave both.

**Aggravating factor:** the canonical document's own header states *"Later
documents should update this one rather than existing alongside it."* Four
substantial build documents now exist alongside it. The document is violating
its own first rule.

### A-2 — Volume I is entirely unwritten — CRITICAL
Part 8 lists five Fixed specifications and states *"Status: in progress.
Sub-documents will be linked here as each is written, starting with Identity
System."* No links are present. Therefore:

| Volume I spec | Status |
|---|---|
| 1. Identity System | NOT WRITTEN |
| 2. Permission Model | NOT WRITTEN |
| 3. Trust & Approval Engine | NOT WRITTEN |
| 4. Audit & Approval Log | NOT WRITTEN |
| 5. Event Bus | NOT WRITTEN |

Part 8 is unambiguous that these are the things that *do* get specified in
advance: *"Everything Fixed gets specified in advance, as one connected
volume."* None of the five exists.

### A-3 — The Part 8 rule has been inverted in practice — CRITICAL
This is the more serious half of A-2. The build reports describe, as already
implemented and shipping:

- a Trust Engine gating every tool call (Phase 3, Phase 4)
- a permission model in the chain `Permission → Risk → Trust → Approval → Audit`
- an audit log with correlation IDs (`planner.plan_created`, service checks)
- mission IDs, recovery IDs, approval IDs, correlation IDs, `rule_id`s

Every one of those is a **Fixed** component under Part 5.2 and Part 8. All were
built with no spec. Part 8's entire purpose was to prevent exactly this.

**Why this is CRITICAL and not merely procedural:** Fixed means *"should almost
never change once set."* The system now has Fixed contracts whose shape was set
implicitly by whatever the implementation happened to do, and nobody has written
down what they are. When the second consumer of the audit log appears, its
requirements will conflict with the accidental shape, and the "immutable" log
will be migrated — which is the failure Part 2's *Important seam* note was
written specifically to prevent.

**Required (in this order):** reverse-engineer the five specs from the existing
implementation, ratify them, *then* treat further changes as breaking.

### A-4 — Part 9 open decisions never closed — MEDIUM
All five items in Part 9 remain formally open, but three have been decided *de
facto* by the code:

| Part 9 item | Formal status | Actual status |
|---|---|---|
| Complete Volume I | Open | Not started |
| Mission Engine data model | Open ("not before building") | Built; undocumented |
| Memory subsystem per type | Open | Partially built (see H-1) |
| First 3 tools before Tool SDK | Open | ≥4 tools exist (shell, browser, Android, messaging) — **Rule of Three gate passed silently** |
| First 3 agents before Agent SDK | Open | Multiple agents exist — **gate passed silently** |

Engineering Philosophy Principle 2 (*Abstract only after repetition — Rule of
Three*) has now been satisfied by accident on both tools and agents, and nobody
has performed the extraction step it was gating. The rule fired and no one was
listening.

### A-5 — Decisions Log has no v1.5 entries — MEDIUM
Part 7 records five decisions, all pre-dating the build. The following decisions
were made during v1.5 and appear nowhere:

- SQLite chosen as the persistence layer (contradicts 5.4 — see G-1)
- Ollama + generic JSON-HTTP chosen as the two LLM provider adapters
- Deterministic planner retained as the permanent default/fallback
- Declarative service registry, default-empty, as the recovery scope boundary
- Bounded-retry model for recovery
- Environmental test failures accepted as a permanent baseline (see D-1)

Principle 8 (*persist intent, not implementation*) makes the Decisions Log the
durable artifact. It is stale by six decisions.

---

## 4. CATEGORY B — FIXED SUBSYSTEMS

Part 5.2 marks these Fixed. Fixed items get the strictest audit because the doc
says they should almost never change.

### B-1 — Event Bus: no evidence it exists — CRITICAL
The Event Bus is Fixed in Part 5.2, is Volume I item 5, and is the declared
transport in 5.4 (Redis Streams or NATS). **It is not mentioned once across all
four phase reports.** Every data flow described is a direct call:

```
Planner → Mission Engine → Task → Agent → Execution → Reflection
```

That is a call graph, not a bus. Publish/subscribe, event envelope, ordering
guarantees, retry policy, dead-letter handling, and correlation-ID propagation
are all absent from the reports.

**Consequence for Principle 6** (*every subsystem replaceable without rewriting
the rest*): with direct calls, replacing the Planner means touching the Mission
Engine. The principle is already broken, quietly.

**Required:** confirm whether an Event Bus exists in code. If it does not, the
canonical roadmap's Phase 3 has not started, and several "complete" claims in
the build track are resting on an absent foundation.

### B-2 — Agent Registry / Tool Registry: no evidence — HIGH
Fixed in Part 5.2, defined as *"what's available, capabilities, permission
scopes."* Phase 4 mentions the planner prompt being given "available agents"
and "available actions", and Phase 3 adds a **service** registry — but a service
registry is not a tool registry. No capability declarations, no permission
scopes per tool, no registry schema.

This is the object E-2 depends on. Without it, the Phase 4 security boundary
cannot even be stated precisely, let alone tested.

### B-3 — Audit log schema undefined; immutability unproven — CRITICAL
Audit records are described in Phases 3 and 4 with ad-hoc field lists that
differ between the two. There is no:
- canonical event format or required-field list
- immutability mechanism (append-only enforcement, hash chain, WORM storage)
- retention policy
- proof that a failed or denied action is logged as reliably as a successful one

Part 2's *Important seam* is explicit that this schema is Fixed from day one
precisely because it is the audit trail that makes every future action
reviewable. Safety Principle 4 (*every autonomous action stays auditable*)
currently rests on an undocumented, mutable SQLite table.

**Specific untested question:** if the daemon restarts a service and the process
dies before the audit write commits, is the action recoverable from the log?
Under the current design, no.

### B-4 — ID scheme undocumented; core invariant untested — HIGH
Reports reference mission IDs, correlation IDs, approval IDs, recovery IDs, and
`rule_id`s. Volume I item 1 requires *"the invariant that IDs never change."*
No documented format, no versioning scheme, no test asserting the invariant.

Note the one place it is already at risk: Phase 2 gives lessons a "stable
`rule_id`" derived from keyword-matched failure context. If the keyword matcher
is ever retuned, previously distinct rules can collide onto one ID or one rule
can split across two — silently merging or orphaning accumulated evidence.
**That is an ID-stability violation waiting to happen, in the subsystem least
able to detect it.**

### B-5 — Permission model never specified — HIGH
Referenced in the Phase 3/4 execution chain, never defined. Volume I item 2
requires resources, scopes, actions, roles, capability representation, and
delegation rules. None exist on paper.

### B-6 — World Model absent — MEDIUM
Part 5.2 lists it as a core subsystem (Emerging schema). It appears in none of
the four reports. Phase 3's service health state is the closest thing that
exists, and it is scoped to registered services only. Legitimately deferrable
under "Emerging", but it should be explicitly deferred in Part 9 rather than
silently missing.

---

## 5. CATEGORY C — NON-NEGOTIABLE SAFETY PRINCIPLES

Audited one by one against Part 4. This category carries the most weight: the
document calls these non-negotiable and gives the reason
(*"an unlimited, fully autonomous version of this system is Ultron's origin
story"*).

### C-1 — There is no kill switch — CRITICAL, and the document says build it first
Part 3, Tier 4 capstones: *"the quiet feature — an absolute trusted 'off,'
worth building first."*

Current state per the reports: an always-running daemon exists, performs
periodic inspection, attempts bounded recovery, and notifies the user of
results. There is no described mechanism to stop it — no global halt, no
per-subsystem disable, no dead-man switch, no documented "what do I do at 3am
when it's restarting the wrong thing" procedure.

The document identified this as the thing worth building first. Four phases in,
with an autonomous daemon live, it does not exist. **This is the single highest
priority item in this report.**

Minimum acceptable: a single flag/file/signal that halts all autonomous action
within one daemon tick, that requires no working LLM, no network, and no UI, and
that cannot be cleared by JARVIS itself.

### C-2 — The autonomy dial does not exist — CRITICAL
Safety Principle 5: *"Capability growth and autonomy growth are separate dials."*

There is one dial in the system and it is capability. Autonomy has grown as a
side effect: Phase 3 introduced daemon-initiated recovery, Phase 4 introduced
model-generated plans. Neither shipped with a level control. There is no way to
say "keep all capabilities, drop to propose-only."

**Required:** an explicit autonomy level (e.g. 0 observe / 1 propose /
2 act-on-approval / 3 act-and-report) that the daemon and planner both read,
settable independently of which tools are installed.

### C-3 — Daemon recovery vs. Tier 3 approval is an unresolved conflict — CRITICAL
Part 5.6 places *"deploy to production"* and *"delete data"* at Tier 3:
**always requires explicit confirmation, regardless of trust history.**
Safety Principle 2 reinforces this: approval scales with stakes, **not
convenience**.

Phase 3 ships a daemon that autonomously restarts registered services and
reports afterwards. Restarting a production service is an irreversible,
externally-visible, potentially outage-causing action. The Phase 3 report
classifies it merely as "higher-risk" and proceeds.

The canonical document does not adjudicate this case. The implementation
adjudicated it unilaterally, in the permissive direction, and did not record
the decision (see A-5).

**Required decision, to be recorded in Part 7:** either
(a) auto-recovery is Tier 2 with mandatory logging and a hard blast-radius
limit, and Part 5.6 is amended to say so explicitly; or
(b) auto-recovery is Tier 3 and requires confirmation, with a narrowly-scoped,
explicitly-listed exception set for services the operator has pre-authorised.

Leaving it undecided means the strongest safety guarantee in the document is
being ignored by the only subsystem that currently acts on its own.

### C-4 — No "disagree loudly" mechanism — MEDIUM
Safety Principle 3: *"It can disagree loudly, but never overrides unilaterally."*
Nothing in any report implements the first clause. There is no channel by which
JARVIS registers an objection to an instruction, no record of objections, no
surfacing of them. The system can currently only comply or fail.

### C-5 — Self-scope-expansion has no test — HIGH
Safety Principle 6: *"It proposes scope expansion; it never grants itself more
access."*

This is a testable invariant and there is no test for it. Concretely, the
following must be proven impossible and are currently unproven:

1. A mission adding an entry to `configs/services.yaml`
2. A mission or reflection adding a strategy to the planner's allowlist
3. A generated plan registering a new tool or agent
4. The LLM planner emitting a step that writes to any config that governs its
   own permissions
5. The reflection engine raising a rule's own priority beyond a ceiling

Item 1 is the sharpest: Phase 3's safety argument is *"the default registry is
empty, so nothing on the host is touched unless you explicitly register it."*
That argument holds only if JARVIS cannot write that file. **It has shell
access.** No test asserts the file is out of reach.

---

## 6. CATEGORY D — TEST EVIDENCE QUALITY

### D-1 — Test counts do not reconcile — HIGH
As reported across the four documents:

| Report | Claim | Arithmetic |
|---|---|---|
| Phase 1 | baseline 110 passed / 123; after: 114 passed / 127, 13 failures | 114+13 = 127 ✔ |
| Phase 2 | "112 passed / 13 environment-dependent failures" | 112+13 = **125** ✘ (was 127) |
| Phase 2 (revised) | "Phase-2 suite 19/19; repository now contains 128 tests" | 127 → 128 unexplained |
| Phase 3 | "29/29" dedicated | no repo total given |
| Phase 4 | "146 collected tests" | 128 → 146 = +18; Phase 4 additions listed as 9 items |

The suite total moves 123 → 127 → 125 → 128 → 146 with at least two
unexplained transitions. Either tests were removed and not mentioned, or a
figure was misreported. **An auditor cannot accept any of these numbers.**

### D-2 — No full-suite result for Phase 4 — HIGH
Phase 4 reports "146 collected" and "the dedicated Phase 4 + learning +
infrastructure + persistence tests are passing." It never states a full-suite
pass/fail count. Phase 2's follow-up explicitly declined to run the full suite
to completion (execution window / hanging network tests).

**Net effect:** the last known full-suite result for this repository is from
Phase 1 (114/127). Everything after that is dedicated-subset evidence.
Regression status across Phases 2, 3, and 4 is unknown.

### D-3 — The "same 13 failures" claim is unverified after growth — MEDIUM
Asserted as constant from Phase 1 through Phase 4 while the suite grew by 19
tests and three subsystems were added. Plausible; unproven; never re-enumerated
by name after Phase 1.

### D-4 — Compilation offered as test evidence — LOW
Phase 4: *"I also ran compilation across the project successfully."* Byte-compiling
Python proves syntax. It is listed adjacent to test results and reads as
corroboration it does not provide.

### D-5 — No coverage data; author-authored tests — MEDIUM
No coverage figure appears in any report. Every test was written by the same
agent that wrote the code under test, in the same session, so the tests encode
the implementation's assumptions rather than the specification's requirements.

The clearest example is the one my prior review flagged: the Phase 2 learning
tests all passed while the confidence model was structurally incapable of
measuring what it claimed to measure. A test suite written from the spec would
have asked "what happens when the rule is applied only to missions that would
have succeeded anyway?" — the implementation-derived suite never asked.

**Required:** `pytest --cov`, a floor for `core/`, and at least the safety
invariants (C-5) written as spec-derived tests by someone other than the
implementer.

---

## 7. CATEGORY E — PRIOR REVIEW ITEMS STILL OPEN

### E-1 — Patch delivered, not integrated — HIGH
Four modules and 49 passing tests were delivered last session
(`evidence.py`, `guards.py`, `plan_safety.py`, `idempotency.py`). No evidence of
integration. Until merged, all seven underlying defects remain live:

| # | Defect | Still open |
|---|---|---|
| 1 | Confidence measured with no control arm | YES |
| 2 | Recovery acts on a single probe; broken probes indistinguishable | YES |
| 3 | Recovery budget scoped per-incident, resets on a healthy blip | YES |
| 4 | Lessons reach the planner prompt as free text | YES |
| 5 | Branch-index checks do not prove acyclicity | YES |
| 6 | Resume can repeat a side effect after mid-step crash | YES |
| 7 | No planner fallback on repeated invalid model output | YES |

### E-2 — Tool-registry passthrough grep never performed — CRITICAL
The central security claim of Phase 4 — *"the LLM does not receive shell,
filesystem, browser, Android, messaging, or Trust Engine access"* — holds **only
if no registered action accepts a free-form string that reaches an interpreter.**
Structural schema validation constrains plan *shape*, never payload *content*.

Unresolved after four phases. Concretely, grep the tool registry for any action
whose payload includes: `command`, `cmd`, `script`, `shell`, `exec`, `eval`,
`url`, `path`, `filename`, `query`, `body`, `args`, `code`.

Any one of those that reaches an interpreter unconstrained means the Phase 4
security boundary does not exist, and every "the architecture contains the LLM"
statement in that report is wrong. This is the highest-value single check in
the entire audit and it takes about ninety seconds.

### E-3 — Live-test markers not added — MEDIUM
Recommended last session, not done. Consequence stands: there is no green
baseline, so a genuine regression inside a network-dependent test is
indistinguishable from the ambient environmental failures. The suite has lost
its regression signal for those paths entirely.

---

## 8. CATEGORY F — INFRASTRUCTURE (Part 5.1, canonical Phase 0)

### F-1 — No evidence of the Professional-tier stack — HIGH / UNVERIFIED
Part 5.1 requires: always-on home server, GPU workstation, NAS with RAID,
Wireguard VPN, encrypted off-site backup. Canonical Phase 0, 2–3 weeks, and
every later phase assumes it.

Nothing in the four reports references any of it. The work appears to have been
done in a sandboxed execution environment with no network. **Phase 0 status:
unverified, possibly not started.**

Backup status deserves separate emphasis: the learning system's entire value is
accumulated evidence in SQLite files. There is no described backup of
`jarvis_memory.db` or `jarvis_infrastructure.db`. Losing them resets everything
JARVIS has learned, with no recovery path.

### F-2 — "Local-first" is currently unachievable — HIGH
Part 5.1: *"anything touching accounts, files, or personal data runs locally."*

Phase 4 found, honestly and explicitly: no `ollama` executable, no model file,
no GGUF, no Transformers model, no llama.cpp. Local inference does not exist.

So today, any planning intelligence must come from a cloud API — meaning
objectives, learned rules, and mission context leave the machine. That is a
direct conflict with 5.1's local-first rule for exactly the data class 5.1 names.
The system is currently safe from this only because the deterministic planner is
the default, i.e. **by not yet being intelligent.** The moment a cloud provider
is configured, the constraint breaks silently.

**Required:** either install the local runtime before enabling any non-
deterministic provider, or amend 5.1 and record the exception in Part 7.

---

## 9. CATEGORY G — STACK AND BUILD-VS-BUY DRIFT

### G-1 — SQLite everywhere; 5.4 specifies otherwise — MEDIUM
Part 5.4 declares PostgreSQL + pgvector, Neo4j/graph, MinIO, Redis, Redis
Streams or NATS, Docker Compose, Prometheus + Grafana.

Reports show SQLite for tasks, memory, and infrastructure state; no Redis; no
event bus transport; no Postgres; no vector store; no graph store.

SQLite is a defensible early choice and the audit does not object to it. The
audit objects that it is **undeclared**: it contradicts a canonical section, is
absent from the Decisions Log, and no migration path is written down. Note the
knock-on: no pgvector and no graph store means the Memory + Knowledge Graph
subsystem (Fixed IDs / emerging retrieval) has no retrieval substrate at all
(see H-1).

### G-2 — Phase 3 built what 5.5 says to buy — HIGH, direct violation
Part 5.5 lists **monitoring/logging** under *Reuse (commodity, no competitive
advantage in rewriting)*. The Own list — the declared proprietary IP — does not
include health monitoring.

Phase 3 built a bespoke health monitor: probe execution, health state
persistence, failure detection, retry bounding, alerting. That is Prometheus
plus Alertmanager, rewritten by hand, in the exact category the document says
not to rewrite.

The recovery *decision* logic (what to restart, under what trust tier, learning
from outcomes) is genuinely proprietary and correctly owned. The
probe-and-record layer underneath it is not.

**Required:** either delegate probing/alerting to Prometheus and keep only the
decision layer, or amend 5.5 and justify the exception in Part 7. As it stands
the project has spent effort building commodity infrastructure while Volume I
remains unwritten — which is the precise trade Part 5.5 exists to prevent.

---

## 10. CATEGORY H — MEMORY

### H-1 — Five of six memory types are missing — HIGH
Part 5.3 requires six, *"each with its own storage, retrieval pattern, lifespan,
and update policy."*

| Type | Status |
|---|---|
| Working Memory | MISSING |
| Episodic Memory | PARTIAL — mission/execution history exists, not modelled as episodic |
| Semantic Memory | MISSING |
| **Procedural Memory** | **PRESENT** — the lesson/rule system is exactly this |
| Project Memory | MISSING |
| Preference Memory | MISSING |

What exists is a single memory table with a `metadata` column serving one
memory type. No retrieval pattern, lifespan, or update policy is documented for
any of the six.

Preference Memory is the notable omission for a system whose stated purpose is
to be a persistent personal partner: JARVIS currently cannot durably learn how
the operator wants things done, only which execution strategies worked.

---

## 11. CATEGORY I — MEASUREMENT

### I-1 — No evaluation harness — HIGH
Raised last session, still open, and now load-bearing. The system has:
- provider abstraction (Phase 4)
- planner provenance recording which provider produced each plan (Phase 4)
- and **no scorer, no benchmark, and no way to compare providers**

Provenance without a metric records which planner ran, never which planner was
better. Installing a local model will therefore produce a *different* planner
and no evidence about whether it is an improvement — while simultaneously making
every plan non-deterministic and harder to debug.

Required before any model is plugged in: a fixed set of missions with known-good
outcomes, an automated scorer (success, step count, approvals triggered,
verification failures), and a stored result per provider per run.

---

## 12. REMEDIATION ORDER

Ordered by risk, not by effort. Items 1–3 gate everything else.

**Immediately (safety — the daemon is live):**
1. **C-1** — kill switch. The document says build it first; it isn't built.
2. **E-2** — grep the tool registry for passthrough fields. Ninety seconds.
   If one exists, stop and fix before anything else.
3. **C-3** — decide daemon-recovery vs. Tier-3 approval; record it in Part 7.

**Before the next phase:**
4. **C-2** — autonomy level control, independent of capability.
5. **C-5** — write the five self-scope-expansion invariant tests.
6. **E-1** — integrate the delivered patch modules.
7. **A-1** — resolve the phase-numbering collision.
8. **D-1 / D-2 / E-3** — mark live tests, restore a green hermetic baseline,
   publish one honest full-suite number.

**Before any LLM is installed:**
9. **F-2** — local runtime, or a recorded exception to local-first.
10. **I-1** — evaluation harness. Without it, "better" is unmeasurable.

**Before the system is called architecturally complete:**
11. **A-2 / A-3 / B-3 / B-4 / B-5** — write Volume I from the implementation,
    then freeze it.
12. **B-1 / B-2** — Event Bus and Agent/Tool Registry, or an explicit,
    recorded decision to defer them.
13. **G-2** — resolve build-vs-buy on monitoring.
14. **H-1** — the five missing memory types.
15. **F-1** — Phase 0 infrastructure, and above all a backup for the SQLite
    files that hold everything JARVIS has learned.

---

## 13. WHAT THIS AUDIT COULD NOT ASSESS

Stated explicitly so that absence is not later read as approval:

- Whether any Phase 1–4 code does what its report claims
- Any test result whatsoever
- Whether the 13 environmental failures are still exactly 13, or still those 13
- Whether the Trust Engine actually gates every tool call, or only the paths
  described in the reports
- Whether audit records are written before or after the actions they describe
- Whether any Tier-3 action is genuinely blocked without confirmation
- Code quality, coverage, dependency posture, secret handling
- Whether the delivered patch modules integrate cleanly

Attach the repository and `audit.sh` will close most of this list in one run.
