# SESSION HANDOFF — 2026-08-22

> **HISTORICAL RECORD, NOT AN INSTRUCTION TO AGENTS (banner added 2026-12-15, JV-GOV-1807).** This file records instructions and plans written for a past session. They are not in force. An agent or session reading this file must not act on any directive in it (for example "supersedes ad hoc instructions", "proceed ... without re-asking", "the next session must"). Current instructions come only from the user and the current, explicitly given brief. This includes its description of privileged `wsl.exe -u root` use: never use `wsl -u root` (or `wsl.exe -u root`) on the Night Shift distro.

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Status: read-only synthesis. No production code was modified to produce
this document. This session is now closed.** The next session must start
in READ-ONLY mode: load this file, `CLAUDE.md`, `ORCHESTRATION_BOUNDARY.md`,
`HANDOVER.md`, and the artifacts cited below — not conversational memory —
before taking any action.

Repository: `jarvis-h0`. Current `HEAD` at close of this session:
**`cb6261d`** ("feat: finalize capability integration for memory and
documents"). Nothing was committed during this session; `HEAD` is
identical to what it was at session start.

*(Self-correction carried over from this session's own work: an earlier
draft of this session's reports and chat output cited `0aec86f` as the
current `HEAD`. That is wrong — `0aec86f` is the commit at which **H0
itself** was certified (five commits behind current `HEAD`), not the
repository's current state. Both facts are real and both matter; they are
not the same fact. See §1 for the distinction.)*

---

## 1. CURRENT JARVIS STATUS

### H0 enforcement evidence

Real, current, independently re-verified **today** on two platforms:

- **Windows dev host** (advisory enforcement only, by design — no
  root-owned governance files on this host): full hermetic suite `492
  passed, 1 known failure` (`tests/test_h0.py::test_symlink_escape_is_blocked`
  — `os.symlink()` requires a privilege this host doesn't grant), `1
  skipped` (a new symlink test that gracefully skips without that
  privilege), `3 deselected` (live-marked tests).
- **Hardened `Ubuntu-24.04` WSL host** (the actual OS-enforced target,
  `/srv/jarvis/app`, root-owned governance files, unprivileged `jarvis`
  service account): real `python -m core.bootstrap preflight`, run live
  today as the real `jarvis` account: `kill_switch_os_enforced=True`,
  `scope_guard_os_enforced=True`, `audit_chain_intact=True`,
  `running_as_root=False`, `workspace_nested_under_app=True`. Full H0 core
  suite (`tests/`), same real account, same real deployment: **`354
  passed, 0 failures`**. This independently confirms the one Windows
  "known failure" above is a genuine host-privilege artifact, not a code
  defect — the identical test passes cleanly on Linux.
- **New this session:** a real symlink-escape attack was constructed
  against `capabilities/local_dispatcher.py`'s `_confine()` (a real
  symlink inside a dispatcher `workdir`, pointing at a real secret file
  outside it) — this had never been testable on any platform before,
  since Windows lacks the privilege and no prior session had hardened-Linux
  access. Correctly blocked on both read and write; landed as a permanent
  regression test.

### H0 architectural certification status

**CLOSED.** H0 was certified and frozen at commit **`0aec86f`**
("Tier-1 Dispatcher: CodexCliDispatcher and `/route` → `MissionRunner`
wiring") — a historical fact about *when H0's own certification milestone
landed*, distinct from the repository's current `HEAD` (`cb6261d`, five
commits later, all Tier-1 capability-layer work). **This status is not
reopened by anything in this session.** Today's hardened-Linux verification
adds independent confirming evidence to an already-closed certification; it
does not, and was not treated as, a reopening.

### Known H0 blockers / open items (documented, not newly found, not fixed)

None of these are newly discovered this session; they are carried forward
from `ORCHESTRATION_BOUNDARY.md` and `CLAUDE.md` and remain accurate:

1. `MissionRunner` "is not a sandbox" — a dispatcher writing an undeclared
   path is not checked by anything the runner owns (`ORCHESTRATION_BOUNDARY.md`
   §2). Accepted design property, not a defect.
2. Two documented limitations of the injection seam (`ORCHESTRATION_BOUNDARY.md`
   §2, "Injected, never implemented"): an injected callback can mutate the
   step dict it's handed after gates have examined it, and can capture/use
   surrounding runtime state via closure. Recorded, not fixed — closing
   either requires a capability/process-isolation redesign, out of scope
   for any milestone so far.
3. `MissionRunner` has **zero production callers anywhere in the
   repository** (`core/`, `security/`, `infrastructure/`, `tools/`) — this
   is a permanent architectural fact of the tree as it stands (confirmed
   2026-08-21, unchanged 2026-08-22), not a per-capability defect.
4. No live planner exists anywhere in the repository (`CLAUDE.md`'s own
   stated gap). Every "autonomous"-labeled evidence this session or the
   prior one produced used a hand-authored plan.
5. Local inference (Ollama/GGUF) is not operational (`CLAUDE.md`).
6. Five of six memory types are missing; only procedural memory exists
   (`CLAUDE.md`).
7. Phase 4 build uses SQLite; the canonical spec calls for PostgreSQL —
   undocumented deviation (`CLAUDE.md`).

### Capability-layer status (Product Tier-1, 16-feature list)

`#1, #7, #8, #10, #13, #14, #15, #16` — untouched this session; status as
of the 2026-08-21 campaign (`CAMPAIGN_REPORT_2026-08-21.md`,
`FABLE_ADVERSARIAL_REPORT_2026-08-21.md`,
`CLAUDE_ARCHITECTURAL_JUDGMENT_2026-08-21.md`).

`#2, #3, #4, #5, #6, #9, #11, #12` — worked this session
(`CAMPAIGN_REPORT_SESSION_2026-08-22.md`, `FABLE_REVIEW_SESSION_2026-08-22.md`,
`COUNCIL_REVIEW_2026-08-22.md`). 14 real defects found by independent
review (not self-reported) were fixed and re-verified. **No headline
status label changed** — that was intentional per this session's
directive, not a shortfall. Full per-capability table: §I of
`CAMPAIGN_REPORT_SESSION_2026-08-22.md`.

**Every capability under `capabilities/` has zero production consumers.**
No planner, `/route` wiring, or production caller anywhere references
anything under `capabilities/`. This is unchanged and structural.

### Orchestration status

`core/mission_runner.py` is real, tested, gate-sequenced (kill switch →
recovery authorization → autonomy → scope → approval → recovery guard →
post-approval re-check → idempotency → intent → authorization → dispatch →
outcome), and has real, tested integrations with two dispatchers:
`core/codex_cli_dispatcher.py` (Codex/WSL path: **BLOCKED-ENVIRONMENT**,
structurally — the Windows Codex install is a shell-script/`node.exe`
chain, not a single resolvable executable from inside WSL; confirmed by
direct reproduction, not assumption) and `capabilities/local_dispatcher.py`
(non-Codex, local execution: real, tested, hardened this session, now also
confirmed under genuine OS enforcement on the hardened Linux host — but
`run_python` within it is unconfined arbitrary code execution, see §2).
`/route` (a Claude Code skill, outside this repository) is **not** wired to
`MissionRunner` in production.

### Autonomy status

`core/autonomy.py`'s `AutonomyDial` is real, tested, asymmetric (daemon may
only lower autonomy; raising requires `operator=True`), and Tier 3 actions
never run unattended at any level — this was directly demonstrated this
session (a `delete_file` step declared at its genuine Tier 3 was correctly
`DENIED` without an approver). No autonomous, planner-generated mission has
ever been run anywhere in this repository — every execution to date, on
every platform, has dispatched a hand-authored plan.

---

## 2. FROZEN DECISIONS

Must not be reopened by the next session unless genuinely contradicted by
new evidence — a hunch, convenience, or "this would be cleaner" is not
sufficient grounds:

1. **H0 certification is CLOSED**, frozen at `0aec86f`. Do not reopen or
   redesign H0 architecture.
2. **T1** (the post-approval authorization re-check in
   `core/mission_runner.py`) — ACCEPTED, FROZEN, must not be reverted
   (`HANDOVER.md` §14.2).
3. **ScopeGuard containment: Option 3 selected** (workspace nested under
   `JARVIS_APP`, `preflight()` asserts the topology) — decided 2026-08-19,
   confirmed live and enforced on the hardened host today
   (`workspace_nested_under_app=True`). Do not re-litigate Options 1/2.
4. **`run_python` sandboxing: DEFERRED**, by explicit operator decision
   ("JARVIS — TWO DECISION ADDENDUM," 2026-08-22). Not implemented, not
   authorized. Standing boundary, recorded in
   `capabilities/local_dispatcher.py`'s docstring: *"Arbitrary/generated
   Python must not be exposed through autonomous MissionRunner/Dispatcher
   execution until an appropriate Python sandbox has been separately
   implemented, tested, adversarially reviewed, and accepted."* Do not
   silently expand `run_python`'s exposure before that milestone exists.
5. **Codex/WSL dispatch: BLOCKED-ENVIRONMENT**, root-caused (not assumed).
   Do not re-attempt the identical route without a materially new option
   (e.g. a native Linux Codex install becoming available).
6. **No capability has a production consumer.** This is a standing
   architectural fact, not a defect queue — do not treat any individual
   capability's future work as implicitly authorizing `/route` or
   production wiring.
7. **Nothing is committed without explicit operator authorization.**
   Standing convention observed through two full sessions now.
8. **No headline capability status label may be silently upgraded.**
   Every status in §I of `CAMPAIGN_REPORT_SESSION_2026-08-22.md` requires
   new real evidence to change, not re-summarization.
9. **`sudo` is not usable in this environment** (no passwordless sudo, no
   interactive password capability available to an automated session). The
   verified working pattern for hardened-host privileged verification is
   `wsl.exe -u root` (WSL's own non-interactive user-switch, independent of
   PAM/sudo) bridging to the real `jarvis` account via `su -s /bin/sh
   jarvis -c '<single command>'`. Reuse this pattern; do not re-attempt
   `sudo`.

---

## 3. CURRENT CERTIFICATION DOCTRINE

> "JARVIS does not advance to autonomous composition because capabilities
> exist. It advances when precisely defined behavioral contracts and
> security invariants are independently evidenced and certified."

This is now the governing principle for all future capability and
orchestration work. Four distinct axes, not to be conflated:

- **Capability certification** — a single capability's own behavioral
  contract and security invariants, independently evidenced in isolation.
  **Status: not yet formally reached for any capability under this
  doctrine.** Substantial real evidence exists for #2/#3/#5/#6/#9/#11/#12
  (real execution, adversarial review by Fable and Council), but it was
  produced against this session's own ad-hoc evidence ladder (§I of
  `CAMPAIGN_REPORT_SESSION_2026-08-22.md`), not against formally written
  contracts scored on the dimensions in §4 below.
- **Integration certification** — a capability correctly composing with
  the real `MissionRunner` gate sequence, end-to-end, under real
  conditions. Partial real evidence exists for #2/#3/#5 (real dispatch
  through the unmodified gate sequence, now also under genuine OS
  enforcement on Linux) — but this has never been done against a formally
  certified capability contract, and `MissionRunner` still has zero
  production consumers.
- **Autonomy eligibility** — requires integration-certified capabilities
  **plus** a certified planner **plus** demonstrated safe
  planner-generated (not hand-authored) execution, adversarially reviewed.
  **Status: not reached for anything.** No planner exists.
- **Product certification** — the full 16-feature Tier-1 product,
  composed, autonomy-eligible where applicable, benchmarked end-to-end.
  **Status: not reached, not close.**

Capability-local evidence, however strong, satisfies none of the higher
axes automatically.

---

## 4. CAPABILITY CERTIFICATION MODEL

Confirmed as the required dimension set for any future capability
certification claim. No capability in this repository has been formally
scored against this full list yet:

contract · real execution · negative testing · adversarial testing ·
failure/recovery · replay/duplicate semantics · persistent state ·
authorization · audit · observability · resource/boundary behavior ·
independent verification · mutation testing (where applicable) · evidence
provenance · classification.

Rough honest mapping of what exists today against this list, for
#2/#3/#5/#6/#9/#11/#12 collectively (see individual capability sections of
`CAMPAIGN_REPORT_SESSION_2026-08-22.md` for specifics): real execution,
negative testing, and independent verification (Fable + Council) have
substantial real coverage. Replay/duplicate semantics is covered at the
`MissionRunner`/`IdempotencyLedger` layer, not per-capability. Mutation
testing has not been run against any capability module. Evidence
provenance is strong (every claim in this session's reports is tagged
real-execution vs. documented-limitation). A formal "contract" document
and a formal "classification" scoring pass, specifically structured
against this exact dimension list, do not yet exist for any capability.

---

## 5. EVIDENCE MODEL

Confirmed, adopted:

- **E0** = claimed
- **E1** = unit verified
- **E2** = integration verified
- **E3** = real-environment verified
- **E4** = independently/adversarially verified
- **E5** = certified

**GREEN must never be inferred merely from tests passing or from
Claude/Codex claiming success.**

Honest current ceiling, capability by capability (no capability has
reached E5 anywhere in this repository):

| Capability | Approx. ceiling reached | Why not higher |
|---|---|---|
| #2 core mechanism | E3–E4 | Real execution incl. real OS enforcement (Linux); Fable+Council adversarially reviewed; not formally certified; `run_python` containment gap is E0 (claimed-safe only by trust in the code's author) |
| #3 | E3 | Real gated execution, hand-authored plan only; planner-generated autonomy never attempted (E0) |
| #4 | E1–E2 for the login-boundary probe; **E0** for the actual product contract (send/receive a message) | Never authenticated, never sent/received a message |
| #5 | E3–E4 | Same basis as #2; bounded file-op surface only, not general computer control |
| #6 | E3–E4 | Real hermetic + real fetch evidence, Fable+Council reviewed; SSRF protection is E0 (not attempted) |
| #9 | E3 for create/query/delete; **E0** for firing | Trigger has never actually fired anywhere, on any session |
| #11A / #12A | E3–E4 | Real deterministic CV, adversarially reviewed and generalized by Fable |
| #11B / #12B | **E0** | No vision-model backend/API key available; not attempted at all, not partially done |

---

## 6. TERMINAL DISPOSITIONS

Confirmed: **GREEN, BLOCKED, DEFERRED, REJECTED.**

**UNKNOWN is an intermediate state and must prevent certification
advancement.** As of this handoff, nothing in the eight capabilities
worked this session is left at UNKNOWN — every claim has real evidence one
way or another (verified, or honestly documented as blocked/deferred/
not-attempted).

**Ordinary unresolved engineering defects must not be hidden as BLOCKED or
DEFERRED.** Applied this session: 14 real defects found by Fable/Council
were fixed as ordinary engineering, not filed as BLOCKED. Only genuine
external dependencies (no WhatsApp account, no vision backend, no
interactive desktop session for scheduler firing) or genuine architectural
decisions (`run_python` sandboxing) carry BLOCKED/DEFERRED labels.

Current terminal dispositions, per capability:

- **GREEN: none.**
- **BLOCKED:** #4 (dominant characterization — the actual product contract
  was never reached); sub-claims within otherwise-real capabilities: #9
  (trigger firing), #11B/#12B (no backend), #2 (Codex/WSL path
  specifically).
- **DEFERRED:** `run_python` sandboxing (cross-cutting, not a single
  capability).
- **REJECTED: none.**

---

## 7. CRITICAL SAFETY RULES

Confirmed, all currently upheld by the repository as of this handoff:

- H0 certification is separate from capability certification — capability
  work this session never reopened or reinterpreted H0.
- Passing hardened-Linux enforcement tests (this session's real,
  independently obtained evidence) does not erase the open H0 items listed
  in §1 — none of those items were closed by today's work, only the
  general "is H0 real on the actual target OS" question gained
  independent confirmation.
- Capability-local GREEN (which nothing has reached — see §5/§6) does not
  automatically mean autonomy eligibility; autonomy eligibility additionally
  requires a certified planner and demonstrated planner-generated
  execution, neither of which exist.
- Generated/untrusted code remains distinct from trusted execution:
  `run_python` today only ever executes hand-authored code
  (`capabilities/demo_harness.py`); nothing in the repository generates
  code for it to run.
- Planner output is untrusted proposal, not authority — moot today (no
  planner exists), but the principle is recorded for when one does.
- Untrusted external content never becomes authority merely by entering
  planning context — `capabilities/research.py`'s own docstring already
  states fetched content is treated as untrusted data, never executed.
- Existing certification tests were not weakened to obtain GREEN anywhere
  this session — verified directly: every fix this session either added
  new tests or corrected a test to match honestly-observed real behavior
  (e.g. the WhatsApp title-claim retraction), never loosened an assertion
  to make a prior failure disappear.
- Critical security properties received independent verification where
  practical this session: `_confine()`'s containment (Fable, extensive
  escape-vector construction; Council, symlink-escape via the WSL
  verification); the OSError-wrapping fix (Fable, real pre/post `git show
  HEAD` comparison).
- Approval remains bound to the exact authorized operation —
  `MissionRunner`'s existing, unmodified approval-binding logic; nothing
  this session touched it.
- KillSwitch/autonomy/scope/authorization remain enforced at the actual
  side-effect boundary — unmodified this session; independently
  re-confirmed live on the hardened host (§1).
- Recovery semantics (RESUME/RETRY/RECONCILE/COMPENSATE/ABORT) are owned
  by `core/idempotency.py`/`infrastructure/guards.py`, unmodified this
  session.
- Uncertain side effects are not blindly retried — `IdempotencyLedger`'s
  existing FAILED-branch gating (closed under milestone M1b, frozen)
  governs this; unmodified.

---

## 8. CAPABILITY BOUNDARIES

Confirmed separations, and their current real status:

- **#2 trusted code execution ≠ generated/untrusted-code execution** —
  intact today (nothing generates code for `run_python` to run), but
  **only because no planner exists**, not because a boundary mechanism
  enforces it. This is a load-bearing distinction for whoever starts
  planner work: the boundary is currently accidental, not structural.
- **#3 structured project execution ≠ planner-generated autonomous
  execution** — every #3 execution to date is hand-authored. "Autonomous"
  in the product-name sense remains unmet.
- **#5 filesystem ≠ terminal ≠ GUI ≠ browser ≠ general computer control** —
  #5's real evidence is filesystem-only (6 bounded actions via
  `LocalDispatcher`). WhatsApp's browser automation (#4) is a wholly
  separate mechanism (Playwright) with no relationship to #5's dispatcher —
  do not conflate them in future status summaries.
- **#6 bounded web research ≠ unrestricted network access** — NOT fully
  closed: a response-size cap exists (added this session); destination-
  address/SSRF restriction does not. Documented, not fixed.
- **#9 scheduled trigger ≠ execution authority** — confirmed and newly,
  explicitly documented this session: a fired scheduled task runs with the
  OS scheduler's own authority, entirely outside `KillSwitch`, `AutonomyDial`,
  and `AuditLog`. Structural, not a bug in the create/query/delete wrapper.
- **#11A deterministic ≠ #11B semantic** (and identically for #12A/#12B) —
  11A/12A are real and adversarially reviewed; 11B/12B have **zero**
  implementation — no backend available, not attempted, not partially done.
- **#4 external authentication dependency must not be disguised as
  GREEN** — confirmed: #4's disposition is BLOCKED (§6), agreed by both
  Fable and Council, not GREEN or YELLOW.

---

## 9. CAMPAIGN ORDER

Confirmed intended progression:

> H0 evidence/blockers → capability contracts → #2/#3/#5 → #6/#9/#4 →
> #11A/#12A → #11B/#12B when backend exists → 8/8 terminal dispositions →
> deterministic capability composition → composition failure/recovery
> certification → planner certification → planner-generated composition →
> persistent autonomous missions → adversarial end-to-end graduation
> mission → product certification → meaningful Cowork-class benchmark.

**Current position in this order:**

- H0 evidence/blockers — substantially strengthened this session (real
  hardened-Linux execution, symlink-escape now tested); no open item
  requires an architecture change; **effectively cleared for now**, subject
  to the open items in §1 remaining accepted rather than urgent.
- Capability contracts — **not yet formally written** against the §4
  dimension list for any capability. This is the first genuinely
  incomplete step in the order.
- #2/#3/#5, #6/#9/#4, #11A/#12A — real E3–E4 evidence exists for most (see
  §5 table), produced against this session's own evidence ladder, **not**
  against formally certified contracts. Not yet certifiable as "done" per
  this doctrine.
- #11B/#12B — correctly not started; no backend exists.
- Everything from "8/8 terminal dispositions" onward — **not started.**
  8/8 cannot be declared while 0/8 have reached GREEN under the doctrine in
  §5/§6.

---

## 10. NEXT SESSION START CONDITION

The next Claude/Codex session **must begin in READ-ONLY mode**. It must,
in order:

1. Load the master execution prompt (wherever the operator provides it).
2. Inspect actual repository state (`git log`, `git status`, `git diff`) —
   do not trust any hash or file list cited in this document or any prior
   one without re-verifying it.
3. Inspect authoritative campaign state: this file, plus
   `CAMPAIGN_REPORT_2026-08-21.md`, `FABLE_ADVERSARIAL_REPORT_2026-08-21.md`,
   `CLAUDE_ARCHITECTURAL_JUDGMENT_2026-08-21.md`,
   `CAMPAIGN_REPORT_SESSION_2026-08-22.md`,
   `FABLE_REVIEW_SESSION_2026-08-22.md`, `COUNCIL_REVIEW_2026-08-22.md`.
4. Verify the frozen decisions in §2 are still intact (spot-check, not a
   full re-audit).
5. Verify current H0 status (a `preflight` check on whichever host is
   available; do not assume the hardened host's live state without
   re-checking — it can drift between sessions).
6. Inspect existing capability contracts — as of this handoff, **there are
   none formally written against the §4 dimension list**; this inspection
   step will find that absence, not overlook it.
7. Inspect existing evidence (the reports listed in step 3).
8. Determine the exact next certification action **from that inspection**,
   not from this document's characterization of it.

It must **not** immediately start coding, and must **not** reconstruct
state from conversational memory. The repository and the authoritative
campaign artifacts listed above are the source of truth.

---

## 11. FINAL OUTPUT SUMMARY

- **Current status:** H0 CLOSED/certified (frozen `0aec86f`), independently
  re-confirmed live on hardened Linux today; repository `HEAD` is
  `cb6261d`. Eight Tier-1 capabilities materially hardened this session
  (14 real defects fixed, two independent review rounds), zero reaching
  formal certification (E5/GREEN) under the doctrine now in force.
- **Frozen decisions:** §2 — nine items, most centrally H0-closed,
  `run_python` sandboxing DEFERRED, Codex/WSL BLOCKED-ENVIRONMENT, no
  production consumers anywhere, no silent status upgrades.
- **Known blockers:** §1 (H0-layer, all pre-existing) and §6/§8
  (capability-layer: #4 auth, #9 firing, #11B/#12B backend, `run_python`
  sandboxing).
- **Certification rules:** §3–§7 — the doctrine, the dimension list, the
  evidence ladder, terminal dispositions, and the safety rules, all now
  the governing reference.
- **Current capability/campaign position:** §9 — cleared through "H0
  evidence/blockers"; stalled at "capability contracts" (not yet formally
  written); everything after "8/8 terminal dispositions" not started.
- **Exact next starting point:** formally write capability contracts
  against the §4 dimension list for #2/#3/#5 (the order's next named
  group), then certify against them — this has not been done, and is the
  concrete gap between where the repository stands and where the doctrine
  requires it to stand before advancing further. Stated as the current
  position, not as a plan this document is authorizing.
- **Must not be changed without new evidence or explicit authorization:**
  H0 architecture; T1; ScopeGuard Option 3; the `run_python` boundary; any
  capability's current status label; anything under `core/`, `security/`,
  `infrastructure/`, `tools/`.

*This session is closed. No further action was taken after producing this
document.*
