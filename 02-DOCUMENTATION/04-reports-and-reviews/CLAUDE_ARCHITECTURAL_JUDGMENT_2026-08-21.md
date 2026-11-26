# CLAUDE POST-FABLE ARCHITECTURAL JUDGMENT

Reviewed artifacts (read in full for this judgment, not summarized from
memory): `FABLE_ADVERSARIAL_REPORT_2026-08-21.md`, `CAMPAIGN_REPORT_2026-08-21.md`
(re-read verbatim this session to check exact wording against Fable's
findings), the original "JARVIS Product Tier 1 — Overnight 16-Capability
Implementation Campaign" directive, `CLAUDE.md`, and the H0 handover record
this campaign already cited (`HANDOVER.md` §17–21). No capability code, test,
or campaign report file was edited to produce this judgment.

---

## 0. Requirement-authority resolution (required before any verdict)

There are two candidate "Tier-1 requirements" in play, and conflating them is
the single biggest risk in this judgment:

**(A) The 16-capability product specification** (voice conversation, smart-home
control, etc.) — the eventual, full product. Read literally, every one of
these implies L2 ("claimed capability," per Fable's taxonomy) for genuine
Tier-1 completion: real conversation, real device control, real message
delivery, and so on.

**(B) The overnight campaign's own accepted charter** — the directive that
actually commissioned this session's work, which explicitly states: *"Success
is NOT: all 16 being finished; all 16 being real-world verified... Success
is: implementation + execution + evidence + blocker discovery,"* and *"The
purpose is not to pretend that all 16 can be completed overnight."*

Per §1 of this review's own instructions, a lower-level artifact (a campaign
report) must not silently redefine a higher-level requirement (A). It does
not need to here: (B) is not a redefinition of (A) — it is a **different,
narrower, explicitly-scoped milestone that was commissioned as a step toward
(A)** and never claimed to be (A) itself. `CAMPAIGN_REPORT_2026-08-21.md`'s
own first paragraph states this outright: *"it does not claim Product Tier 1
is complete."*

**Resolution:** this judgment evaluates the campaign against **(B)** — did it
honestly deliver what was actually commissioned? — while separately and
explicitly stating that **(A), full Product Tier 1, remains NOT READY**,
which was never in dispute and is not a finding, just a fact everyone
involved (the operator, the campaign, Fable) already stated correctly.

The material question this judgment actually has to answer is narrower and
sharper than "is Tier-1 ready": **does every claim in `CAMPAIGN_REPORT.md`
accurately reflect what was proven, at the level of rigor charter (B) itself
demands** ("distinguish real verification from tests, mocks, and simulations
… no capability falsely declared complete")? Fable's audit is the evidence
for answering that question, and in two places (below) the answer is no.

---

## 1. Executive Decision

**Campaign: ACCEPTABLE WITH SPECIFIC GAPS.**

**Tier-1 (full 16-capability product): NOT READY.** (Never claimed otherwise;
not a new finding.)

**Milestone Freeze: FREEZE JUSTIFIED FOR THE CAMPAIGN'S OWN DELIVERABLE
(the `capabilities/` primitives layer + the empirical capability map),
CONDITIONAL on two label corrections to `CAMPAIGN_REPORT.md` before it is
cited as evidence of anything (§8). NOT JUSTIFIED, and not applicable, for
"Tier-1" as a product milestone — no one is asking for that freeze, and
granting it would be a category error.**

**Reason:** the underlying engineering is real everywhere Fable checked —
zero fabricated evidence was found across sixteen adversarial capability
reviews, H0 is untouched (393/394 tests, identical baseline, no `core/`
`security/`, or `infrastructure/` file touched), and every capability
received either genuine execution or an honestly root-caused blocker exactly
as charter (B) required. The gap is narrower than "the campaign failed" — it
is that two specific rows of `CAMPAIGN_REPORT.md` (#10, #16) used language
("VERIFIED — REAL ENVIRONMENT," "Blocker: none found") that Fable's own
evidence does not support, which is precisely the kind of overclaim charter
(B) exists to prevent. That is a documentation-correction problem with one
small attached engineering item (§8), not a re-do of the campaign.

---

## 2. Capability Acceptance Matrix

| # | Capability | Original Requirement (16-item spec, full product) | Fable Verdict | Demonstrated Scope | Required Scope (charter B) | Tier-1(-product) Blocker | Action |
|---|---|---|---|---|---|---|---|
| 1 | Voice conversation | Live audio conversation | PARTIAL | Real TTS→STT OS-API round trip | L1 primitive + honest blocker | Yes (for A); No (for B — already honest) | No action |
| 2 | Code writing/execution/debugging | LLM-driven coding agent, dispatched safely | PARTIAL | Real local-code execution/diagnosis via new non-Codex dispatcher; Codex path still blocked | L1 primitive + honest blocker | Yes (for A); No (for B) | No action; see §8 for one small robustness item |
| 3 | Autonomous project execution | Planner-driven multi-step autonomy | PARTIAL | Real hand-authored 3-step plan through real gates | L1 primitive + honest blocker | Yes (for A); **label overreach for B** | Scope correction (§6) |
| 4 | Messaging (WhatsApp) | Real message delivery | BLOCKED | Real browser reaches real login page; no send attempted | L1 primitive + honest blocker | Yes (for A); No (for B — already labeled BLOCKED) | No action |
| 5 | Terminal/computer control | General OS control | PARTIAL | Real bounded write/read/list through real gates | L1 primitive + honest blocker | Yes (for A); **label overreach for B** | Scope correction (§6) |
| 6 | Internet research | Genuine retrieval | PASS | Real live fetch + honest DNS-failure handling | L2 (met) | No | No action |
| 7 | Deployment | Real artifact lifecycle | PASS | Real independent-process build/run/verify/teardown | L2 (met, at stated bounded scope) | No | No action |
| 8 | Persistent memory | Cross-boundary memory | PASS | Real cross-process SQLite persistence | L2 (met) | No | No action |
| 9 | Scheduling | Real trigger + record | PARTIAL | Real OS task lifecycle; trigger never fired | L1 primitive + honest blocker | Yes (for A); No (for B — already labeled PARTIAL/BLOCKED) | Should-fix (§9) |
| 10 | Document generation | Usable, valid document | PARTIAL (Fable downgrade from campaign's PASS) | Real, openable PDF; structural-correctness claim not independently verified (F-01) | L2 for content, L1 for the specific "independently validated structure" sub-claim | Yes (for A, trivially); **label overreach for B** | **Label correction required (§7)** |
| 11 | Image understanding | Semantic image understanding | PARTIAL | Real, generalizing (beyond-fixture) deterministic geometric CV | L1 primitive + honest blocker | Yes (for A); No (for B — already labeled "deterministic not learned") | No action |
| 12 | Video understanding | Semantic video understanding | PARTIAL | Real, content/direction-sensitive multi-frame motion analysis | L1 primitive + honest blocker | Yes (for A); No (for B) | No action |
| 13 | Smart-home control | Real device control | BLOCKED | Real SSDP scan, zero devices found, zero control code | L1 primitive + honest blocker | Yes (for A); No (for B — labeled NOT IMPLEMENTED, if anything under-claimed) | No action |
| 14 | Cross-device synchronization | Two independent devices | PARTIAL (Fable downgrade from campaign's VERIFIED) | Real Windows↔WSL2 network round trip, one physical machine | L1 primitive + honest, already-prominent caveat | Yes (for A); minor — caveat already present in the label itself | Minor label tightening, optional (§6) |
| 15 | Security assistant | Meaningful security analysis | PARTIAL | Real tracer + real narrow scanner; 3/3 trivial evasions succeed (F-02) | L1 primitive + honest blocker | Yes (for A); **"Blocker: none found" is wrong for B** | **Label correction required (§14)** |
| 16 | Reflection/self-improvement | Full learn→apply→improve loop | UNPROVEN | Real evidence-ledger integration; zero lesson-consumption path; fake-outcome-indistinguishable tests (F-03) | L1 primitive + honest blocker, **but campaign claimed L2** | Yes (for A, structurally, via environment §11); **material overclaim for B** | **Label correction + one engineering item required (§12)** |

Reading the table: **eleven of sixteen rows require no action** — the
campaign already labeled them at the honesty level charter (B) demands.
**Three rows need a documentation-only correction** (#3, #5, #14 — softening
words like "VERIFIED"/"autonomous" that slightly overreach their own already-
present caveats). **Two rows need an actual correction plus, in one case, a
small piece of engineering** (#10, #16 — see §7, §12, §14).

---

## 3. True Tier-1 Blockers

None found **for charter (B)**, the milestone actually being judged here.

For completeness: the fact that **(A)**, full Product Tier 1, is not ready is
not a "blocker" in the sense this section means — it was never claimed to be
ready, by anyone, at any point. Listing "#1 voice needs a real microphone" as
a Tier-1(A) blocker would be true but non-actionable noise; charter (B)
already correctly defers all sixteen capabilities' full-(A) completion.

---

## 4. Non-Blocking Findings

**Fable finding: F-04 (LocalDispatcher's subprocess-isolation claim untested)
— #2.**
Why it is valid: no test distinguishes real-subprocess execution from an
equally-observable in-process `exec()`. Why it does NOT block Tier-1(B): the
*capability* being claimed for #2 tonight is "genuine code execution and
diagnosis," which is true regardless of process-isolation — the campaign
never claimed a stronger *safety/containment* property for `LocalDispatcher`
than "the same defense-in-depth discipline as `CodexCliDispatcher`," and the
real safety boundary this repo relies on for containment is OS-level
hardening on the production target (per `CLAUDE.md`), not this dispatcher.
Residual risk: real but low — a future session should not assume
`LocalDispatcher` provides subprocess isolation it has not proven. Decision:
SHOULD FIX (§9), not MUST FIX.

**Fable finding: F-05 (no past-start-time defensive check) — #9.**
Why it is valid: `create_one_shot_task` will silently accept a `/st` value
already in the past. Why it does NOT block Tier-1(B): the campaign's own
demo computed a genuinely future time and the actual observed failure was
independently root-caused to session type (`Logon Mode: Interactive only`),
not to this gap — F-05 is a real edge case Fable correctly found, not the
explanation for what actually happened. Residual risk: low. Decision:
SHOULD FIX.

**Fable finding: F-06 (unhandled `FileNotFoundError` under a crafted path,
`LocalDispatcher`) — #2/#3/#5.**
Why it is valid: demonstrated directly by Fable; the module's own documented
contract (always raise `LocalDispatchError`) is violated for one crafted
input. Why it does NOT block Tier-1(B): containment held (no data escaped
`workdir`), and Fable's own code inspection confirms `MissionRunner`'s
existing, frozen, pre-campaign exception boundary (`core/mission_runner.py`
around line 1248, "a failing tool is an outcome") safely catches this in the
real production path — this is a code-quality defect in new capability-layer
code, not a safety regression to H0. Residual risk: low, contained. Decision:
SHOULD FIX.

**Fable finding: F-07 (smart-home test has zero discriminating power against
a do-nothing stub) — #13.**
Why it is valid: the one shipped test only checks the return type, not that
real socket I/O occurred. Why it does NOT block Tier-1(B): #13's actual,
already-disclosed status is BLOCKED/NOT IMPLEMENTED — there is no positive
claim being under-tested here; the weak test does not cause any capability to
be *overclaimed*, only makes a true-negative result slightly less
future-proof against silent regression. Decision: SHOULD FIX, low priority.

**Fable finding: F-08 (PDF generator has no test varying input content) —
#10.**
Folded into §7's required correction — see below; treated as part of the
same finding family as F-01, not separately blocking.

---

## 5. Evidence-Only Gaps

- **#6 (research):** Fable rates PASS at MEDIUM confidence specifically
  because the shipped pytest assertions alone (not the manual verification
  this review's predecessor performed) would not catch a hypothetical
  regression to a canned response for the one famous URL tested. This is a
  real evidence-strength note. It does not change the PASS verdict — the
  *actual, current* implementation was independently confirmed genuine via a
  real DNS-failure test — but a future CI run alone would not re-catch a
  regression here without a hardening test. Recommended, not required.
- **#14 (cross-device):** the working WSL2 gateway IP was found manually and
  is not rediscovered by any code — a real reproducibility gap, not an
  evidence-strength gap about whether tonight's result was genuine (it was).

---

## 6. Scope Corrections

**#3 Autonomous project execution.**
Original claim (`CAMPAIGN_REPORT.md` row 3): *"VERIFIED — REAL ENVIRONMENT
(advisory-enforcement dev host)."*
Demonstrated scope: a real, hand-authored 3-step plan executed through the
real gate sequence.
Actual Tier-1(A) requirement: planner-generated, genuinely autonomous
multi-step execution.
Correction required: reword to make explicit that "VERIFIED" applies to *the
execution mechanism* (dispatch through real gates), not to autonomy in the
sense of planner-driven behavior — e.g. *"VERIFIED — REAL ENVIRONMENT for
gated execution of a fixed plan; planner-driven autonomy not attempted."*
Documentation-only; no engineering required.

**#5 Terminal/computer control.**
Same correction pattern as #3 — "VERIFIED" should be scoped to the specific
bounded action set (`write_file`/`read_file`/`list_dir`/`run_python`), not
read as general computer control.

**#14 Cross-device synchronization.**
Original claim already contains a prominent, accurate caveat ("with an
honest caveat," and the body text explicitly says "not two physical
devices"). Recommended tightening: change the status word itself from
"VERIFIED" to "PARTIAL" so the caveat is reflected in the status field a
reader might skim past the parenthetical on, not just the prose. Optional,
low priority — the existing caveat already prevents material
misunderstanding for a reader who reads past the first six words.

---

## 7. #10 Document Generation — required correction

**Original requirement:** "Generate one genuinely usable structured document
→ save it → validate/open/read the resulting artifact."

**Verified scope:** real, valid PDF bytes; genuinely openable and correctly
readable by an independent tool (`pdftotext`) on the happy path (confirmed
by Fable, re-confirmed via this review's reading of Fable's transcript).

**Oracle weakness (F-01, re-examined):** Fable corrupted a single byte in the
xref table's first real entry and found `pdftotext` returns exit code 0,
silently recovering, rather than rejecting the file. The only thing that
detects that specific corruption is the campaign's own self-written
`validate_pdf()` — the same author, same session, same assumptions as the
generator it's checking (Fable's L0 coupling).

**Does the weakness affect the actual Tier-1(B) claim?** Yes, specifically.
`CAMPAIGN_REPORT.md` states *"self-validated AND independently parsed
successfully"* in a way a reader would reasonably take as "both validations
independently confirm structural correctness." Only one of them actually
does. This is exactly the class of overclaim charter (B)'s "distinguish real
verification from tests, mocks, and simulations" line exists to prevent —
not because self-validation is worthless (it is real, and it is genuinely
useful defense-in-depth), but because the report's phrasing implies a
stronger, independently-confirmed property than what was shown.

**Decision:** Correct the claim. Change `CAMPAIGN_REPORT.md` row 10 and §F
from "Blocker: none found" to something like: *"Structural correctness
(xref/object graph) is verified only by this campaign's own validator;
poppler's `pdftotext` — the independent oracle used — does not detect the
same class of corruption (recovers silently instead). Content-readability is
independently confirmed; structural-correctness is not."* The underlying
capability is still real and still a legitimate, useful MMI — the fix is to
say so accurately, not to rebuild the PDF generator.

**Required work, if any:** documentation correction only. Optionally (SHOULD
FIX, not MUST FIX): a test that varies `generate_pdf`'s input across calls
and confirms the output varies correspondingly (closes F-08, rules out a
fixed-blob fake) — cheap, but not required to make the *current* claim
truthful once corrected.

---

## 8. Environment Blockers

**#4 Messaging (WhatsApp).** Required environment: a real, legitimately
authorized WhatsApp account/phone. Unavailable component: authentication
credentials — correctly never sought, requested, or bypassed. What was
actually verified: real Chromium reaches the real login surface (visually
confirmed by Fable as the genuine WhatsApp UI, not a lookalike).
Tier-1(A) impact: zero messaging capability exists yet; this is expected and
already disclosed. Future evidence required: pairing with a real,
operator-provided account.

**#13 Smart-home control.** Required environment: a real, discoverable
smart-home hub/device on the local network. Unavailable component: the
device itself. What was actually verified: a real SSDP multicast scan
executed and genuinely timed out with zero responses (not a stub — see §4's
disposition of F-07 on why the *evidence* here is trusted despite the weak
test). Tier-1(A) impact: zero control capability exists; expected, already
disclosed as NOT IMPLEMENTED. Future evidence required: any real device on
the network.

**#1 Voice (partial).** Required environment: a real microphone/speaker
attached to the automation host. Unavailable component: audio I/O hardware.
What was actually verified: the non-hardware half (TTS/STT engine round
trip) is real and independently reproducible. Tier-1(A) impact: no live
conversation exists yet. Future evidence required: a host with real audio
I/O.

**#11/#12 Image/Video "understanding."** Required environment: a local
vision-model or hosted vision API with credentials. Unavailable component:
both. What was actually verified: real, adversarially-generalizing
deterministic geometric/motion analysis (Fable found this held up better
than most other capabilities under adversarial testing, specifically the
static/reversed-video experiment). Tier-1(A) impact: zero semantic
understanding exists; already disclosed honestly by the campaign as
"deterministic not learned." Future evidence required: a real vision
backend.

---

## 9. Required Engineering Before Tier-1

**None required to close THIS milestone (charter B).** One item is required
before **any future claim stronger than UNPROVEN is made about #16**
specifically — see ACTION-01 below, listed here because it is the only item
in this whole review with genuine "must happen before the claim can be
trusted again" force, as opposed to "would be nice."

**ACTION-01**
Capability: #16 (Reflection).
Problem: no test in `capabilities/tests/test_reflection.py` can distinguish
"real `MissionRunner` missions drove these outcomes" from "two calibrated
`random.random()` draws were fed directly to `RuleEvidence.record_outcome()`"
— confirmed by direct inspection (Fable's F-03): every assertion reads only
`RuleEvidence`'s own aggregate counters, never `MissionRunner`'s
`StepOutcome`s or the real audit log.
Required implementation: at least one test that asserts against artifacts
`RuleEvidence` cannot itself produce or fake cheaply — e.g., real
`StepOutcome.correlation_id`s appearing in the real `AuditLog`, or a
deliberately-broken `LocalDispatcher` injected mid-run and confirming the
loop's outcomes track that real breakage.
Required verification: the new test must FAIL against a hand-constructed
"fabricated outcomes" stand-in (the same kind of scratch mutation Fable
described but did not execute), to prove it actually discriminates.
Owner: next engineering session (Codex, once explicitly authorized — not
authorized by this document).

This is listed under §9 rather than §3 ("True Tier-1 Blockers") deliberately:
it does not block accepting *tonight's* work as honest, because tonight's
report — once corrected per §12 — will already say "UNPROVEN," which is
truthful without this fix. The fix is required before the *next* session is
allowed to upgrade #16's status past UNPROVEN on the strength of more
sample runs alone (which, per Fable's causal-evidence analysis, cannot repair
a missing discrimination test no matter how large the sample gets).

---

## 10. Deferred Work

- Full lesson-consumption path for #16 (no live planner exists anywhere in
  this repository to consume a rendered lesson — this is a pre-existing,
  structural gap per `CLAUDE.md`'s own "Status and Known Gaps," not something
  this campaign could have closed, and not something to attempt without a
  live planner existing first).
- Entropy/context-aware secret detection for #15 (closes F-02's evasions;
  valuable, not required — see §14).
- Vision-model integration for #11/#12.
- A rediscovery mechanism for the WSL2 gateway IP (#14), and a genuine
  second-physical-device test when one becomes available.
- A remote/cloud deployment target for #7 (explicitly out of the bounded
  scope the campaign itself chose, not a gap in what was chosen).
- Re-testing #9's trigger firing from a genuinely interactive desktop
  session.
- F-04/F-05/F-06/F-07 robustness hardening (§4).

---

## 11. No-Action Findings

Eleven of sixteen capability rows (#1, #2, #4, #6, #7, #8, #9, #11, #12, #13,
and #14 with only an optional word-level tightening) require no correction
and no engineering to stand as currently written. Each already states its
real scope, its real evidence, and its real blocker (where one exists)
without overreach. This is the majority of the campaign's own claims, and
Fable's audit — despite finding sixteen capabilities' worth of adversarial
material — did not find grounds to change any of these eleven rows'
substance.

---

## 12. H0 Contract Impact

**Frozen milestone affected: NO.**

No file under `core/`, `security/`, or `infrastructure/` was modified this
session (confirmed via `git status`/`git diff` at the start of the campaign,
re-confirmed at its end, and unchanged since). The full regression suite
(`pytest -m ""`) reports 393 passed / 1 known pre-existing failure —
identical in kind and cause to the pre-campaign baseline (353 passed / 1
known failure, before this session added 40 new capability tests; the delta
is entirely new tests, zero regressions in old ones). `HEAD` remained
`0aec86f` throughout; nothing was committed.

The one safety-adjacent finding (F-06, `LocalDispatcher`'s unhandled
exception) does not implicate H0 at all: `LocalDispatcher` is new
capability-layer code that is *dispatched by* the real, frozen
`MissionRunner` gate sequence, exactly the same integration shape as the
already-certified `CodexCliDispatcher` — it does not bypass, weaken, or
duplicate any H0 gate, and the one bug found is safely caught by
`MissionRunner`'s own pre-existing, unmodified exception boundary. No H0
contract needs re-verification.

The existing frozen H0 boundary remains valid because nothing this campaign
built asked H0 to do anything it wasn't already designed to do: every new
capability that touches execution (#2/#3/#5/#16) goes *through*
`MissionRunner.run()`/`run_step()` unmodified, using the pre-existing
`Dispatcher` protocol exactly as `CodexCliDispatcher` already established the
pattern for.

---

## 13. #16 Reflection / Self-Improvement

**Original requirement:** "A genuine closed-loop reflection path:
execution/evidence → analysis → lesson → safe lesson consumption →
measurable improvement or confidence update. Do not merely store arbitrary
text and call it self-improvement."

**Required causal chain** (from the requirement, not the implementation):

1. Real execution occurs — **EXISTS / VERIFIED** (real `MissionRunner`
   missions, confirmed by this review reading the actual `reflection.py`
   code and Fable's transcript of its ablation).
2. Real outcome is observed — **EXISTS / VERIFIED** (real `StepOutcome`).
3. Observation becomes evidence — **EXISTS / VERIFIED** (real
   `RuleEvidence.record_outcome()` calls).
4. Evidence becomes a lesson — **EXISTS / VERIFIED** (real
   `sanitize_lessons()` call, pre-existing H0 code exercised in production
   for the first time).
5. Lesson is sanitized — **EXISTS / VERIFIED** (allowlisted strategy id
   only, confirmed by code inspection — not free text).
6. Lesson is persisted/applied — **MISSING.** `render_lessons_block()`
   produces a text fragment; nothing reads or acts on it anywhere in this
   repository.
7. Future planning/execution consumes it — **MISSING**, and **NOT
   CURRENTLY POSSIBLE**: no live planner/LLM-inference path exists anywhere
   in this repository to consume it (per `CLAUDE.md`'s own stated gaps:
   "Local inference … is not operational," "No evaluation harness exists to
   compare planner quality"). This is **NOT REQUIRED of tonight's campaign**
   — it is a pre-existing, structural, environment-level absence, not
   something engineering effort inside this milestone could have closed.
8. Behavior changes — **MISSING** (follows from 7).
9. Change is measured — **MISSING** (follows from 8).
10. Change is attributable to the mechanism — **UNVERIFIED** for the full
    chain; **PARTIALLY VERIFIED** for the narrower sub-claim "the evidence
    ledger's own statistics respond to the presence/absence of the
    verification mechanism" — Fable's ablation (real, executed, not
    reasoned-about) showed `provisional`→stays-`provisional` without the
    mechanism vs. genuinely reaching `active` with it, at one seed.
11. Improvement survives holdout/generalization — **MISSING** (single
    synthetic scenario, single seed family, self-generated ground truth per
    Fable's F-03/§12 coupling analysis — not attempted at the rigor this
    step implies).

**Tier-1 impact:** steps 1–5 and the narrow half of step 10 are real,
non-trivial, and worth keeping — this is genuine first-time production use of
previously-dead H0 code (`core/evidence.py`, zero prior callers). Steps 6–9
and 11 are not merely unverified, they are **structurally absent** — step 7
cannot exist without a live planner this repository does not have anywhere,
a fact independent of tonight's campaign.

**Decision:** `CAMPAIGN_REPORT.md`'s row 16 ("VERIFIED — REAL ENVIRONMENT …
Blocker: none found") is **not supportable** and must be corrected. The
capability is not self-improvement; it is real, working, first-production-use
integration of the evidence-ledger and lesson-sanitization machinery, with a
real (if narrow, single-seed) demonstration that the statistics respond
causally to the mechanism being measured. That is a genuinely useful, real
result — it is just not the result the row's current language claims.

**Required work, if any:** (a) documentation correction to
`CAMPAIGN_REPORT.md` reflecting the above, changing the status from
"VERIFIED — REAL ENVIRONMENT" to something like "PARTIAL — real
evidence-ledger integration and a real, single-seed causal signal for the
underlying statistics; no lesson-consumption path exists (none can, absent a
live planner); not self-improvement in the sense the capability name
implies"; (b) ACTION-01 (§9) before any *future* session cites larger sample
sizes alone as strengthening this claim — sample size cannot repair a test
that cannot tell real execution from a fabricated coin flip.

---

## 14. #15 Security Assistant

**Original requirement:** "Perform a bounded, authorized defensive-security
analysis or assessment task."

**Verified scope:** two real tools genuinely execute against real repository
content: the pre-existing, H0-era AST taint tracer (reused, not
reimplemented — 0 CRITICAL / 3 HIGH findings, all independently explicable),
and a new regex-based hardcoded-secret scanner (genuinely found only its own
two planted fixtures in the whole repository — zero false positives
elsewhere, confirmed by this review reading the actual scan output Fable
also examined).

**Adversarial weaknesses:** Fable's F-02, executed for real (not reasoned
about): string concatenation, base64 encoding, and a non-keyword variable
name each independently achieve zero detections against genuine planted
secrets. This is a real, decisive, already-demonstrated bypass of the *new*
tool specifically (the reused tracer was not subjected to the same evasion
attempts and carries its own, separately pre-existing, documented
limitations from its original H0-era design).

**Does the weakness affect the actual Tier-1(B) claim?** Yes, in one specific
place: `CAMPAIGN_REPORT.md`'s row 15 says *"Blocker: none found"* for a tool
whose real, demonstrated bypass rate against trivial obfuscation is 3-for-3.
The requirement itself ("a bounded … analysis task") is still genuinely met
— the tool is real, bounded, authorized, and defensive, exactly as asked.
The problem is narrower than "the capability is fake": it is that a reader
of "Blocker: none found" would not know this tool's real, narrow limits.

**Decision:** correct the claim, do not rebuild the tool. The requirement did
not ask for evasion-resistant secret detection (entropy analysis, ML-based
detection, etc.) — that is materially more scope than "a bounded … analysis
task" implies, and building it now would be exactly the kind of
scope-expansion charter (B) also explicitly warns against ("do not
manufacture work … do not endlessly polish partially implemented features").

**Required work, if any:** documentation correction only — change
`CAMPAIGN_REPORT.md`'s "Blocker: none found" for row 15 to note the real
evasion result, e.g. *"the new scanner is a literal-pattern check only;
concatenation/encoding/unusual-naming all evade it — real, bounded, narrow
tool, not general secret detection."* No engineering required to satisfy
this milestone; entropy-based detection is legitimately deferred work
(§10), not a blocker.

---

## 15. Minimum Path to Tier-1

This is the minimum path to close **this milestone (charter B)** honestly —
not the minimum path to full Product Tier-1 (A), which remains a
multi-capability, multi-session undertaking correctly out of scope here.

1. Correct five specific fields in `CAMPAIGN_REPORT.md` — rows #3, #5, #10,
   #14 (optional), #15, and #16's status/blocker text — per §6, §7, §13, §14
   above. Documentation-only; no code changes.
2. Before any future session treats #16 as anything better than PARTIAL/
   UNPROVEN on the strength of additional sample runs alone, implement
   ACTION-01 (§9): a test that can tell real `MissionRunner` execution apart
   from fabricated outcomes.
3. No other action is required to accept tonight's `capabilities/` tree as
   real, honestly-evidenced, H0-safe work.

If step 1 is not performed, `CAMPAIGN_REPORT.md` should not be cited or
relied upon as evidence for #10, #15, or #16's status — the underlying code
and test results remain valid and real; only the report's *summary
language* for those three rows is the problem.

---

## 16. Final Authority

**CODE COMMIT: YES.**
Full suite passes at 393/394 (baseline-identical), H0 untouched, no
fabricated behavior found anywhere in sixteen adversarial capability
reviews. The two robustness findings (F-06 contained by an existing H0
boundary; F-05 a real but low-severity edge case) do not block committing
genuinely working, tested code.

**CAPABILITY ACCEPTANCE: WITH SPECIFIC GAPS.**
Eleven of sixteen capability claims stand as written. Three (#3, #5, #14)
need a word-level scope tightening. Two (#10, #16) need a substantive label
correction because their current wording claims more than the evidence
supports — this is the specific, bounded set of gaps; it is not "the
campaign is unreliable."

**TIER-1: NOT READY.**
Correctly, expectedly, and by design — no capability reached full L2 product
completion, and none was claimed to. This is not a new finding; it restates
what `CAMPAIGN_REPORT.md`'s own first paragraph already said.

**MILESTONE FREEZE: JUSTIFIED for the campaign's actual deliverable
(conditional on the §15 corrections). NOT APPLICABLE to Tier-1 as a product
milestone — that milestone does not exist yet to be frozen or not frozen.**

**FINAL ARCHITECTURAL REASON:** the campaign did what it was actually
commissioned to do — investigate all sixteen capabilities honestly, build
real primitives where feasible, execute for real wherever this environment
allowed, and produce root-caused blockers everywhere it didn't. Fable's
adversarial audit found zero instances of fabricated evidence and found the
implementation held up under real ablation, oracle-independence, and
plausible-fake attacks in the large majority of cases — including some of
the strongest evidence designs in the whole campaign (#7, #8's process-
boundary oracles; #12's sign-correct motion detection under adversarial
inputs). Where Fable's audit is most consequential is not in disproving
implementation, but in catching two places where the campaign's own
*summary prose* claimed more certainty than its own evidence — exactly the
failure mode a Director/Architect role exists to catch before a milestone is
allowed to stand as a record other sessions will build on. That is a
narrow, cheap, fully-specified fix, not a reason to distrust or redo the
underlying engineering.
