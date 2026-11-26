# G0 Design — F-020 / F-049: operator-identity authentication and handoff-producer trust

**Status: design only. Implementation NOT authorized by this document.** Council authorized exactly
this (2026-09-16, `HANDOVER.md` SS152): *"Authorize a bounded design submission covering the
operator trust boundary, authenticated authority to raise the dial, autonomy-store write access, and
handoff-producer trust. Require independent design review and Council approval before implementing
the authentication architecture."* This document proposes options against those four named surfaces
for Council's selection. **The Director explicitly declines to select an option** — per this
campaign's standing instruction not to let ease-of-implementation (or any other single dimension)
drive an architecture choice Council should make.

**Correction (2026-09-16, G1 Independent Review round 1, verdict NEEDS-CORRECTION):** the first
draft of this document contained a misidentified bypass path, an incomplete threat-model taxonomy,
per-option threat assessments that conflated three distinct properties, a factually wrong analogy to
`KillSwitch`'s own access-control mechanism, and language that read as steering Council toward
Option C despite the stated intent not to recommend. All are corrected in place below, each
annotated, per this repository's "preserve, don't erase" convention. A second independent review of
this corrected version has not yet been obtained.

## 1. Problem restatement, re-verified against current source

- **`core/autonomy.py:102-131`, `AutonomyDial.set_level(level, by, operator=False)`**: `operator` is
  a plain Python `bool` (line 103: `operator: bool = False`); the only check is `if level > current
  and not operator` (line 116) — no identity verification of any kind. `by` (line 122) is a free-text
  string written directly to the `set_by` column, never authenticated or bound to a real identity.
- **`core/coordinator.py:371-415`, `read_handoff(cs, objective_id)`**: its own docstring states
  (lines 377-378, quoted exactly): *"This function performs NO authorization check and NO
  plan-safety check, and must never be treated as performing either."* Lines 380-382 require the
  caller to separately re-run `core.a5_gate.evaluate_cycle()` and `core.plan_safety.validate_plan_graph()`
  before any dispatch.
- **Correction (2026-09-15, G1 round 1, finding #1) — the actual bypass path was misidentified.**
  The first draft claimed a caller "can call the publish function directly, bypassing the A0-A2
  pipeline." This is wrong as stated: `core/coordinator.py:261-294`'s `run_coordinator_cycle()` — the
  actual publish entrypoint — genuinely calls `evaluate_cycle()` (A5) at line 280 and
  `run_planning_cycle()` (A2) at line 294 *before* any publish, and returns early
  (`NOT_PROCEED`/`NO_PLAN`) if either fails. **The real, lower-level bypass is different and sharper**:
  any in-process code holding a `CampaignStateStore` handle pointed at the right database file can
  call `CampaignStateStore.create()`/`.transition()` directly (`core/campaign_state.py:132` and
  neighboring methods) — **skipping `run_coordinator_cycle()` entirely**, not calling it and having
  it skip its own checks. The corrected claim: it is not `run_coordinator_cycle()`'s own logic that's
  unauthenticated (it isn't — it's real and correct); it is the *absence of any restriction on who
  else can write directly to the same durable store* that `run_coordinator_cycle()` also writes to.
  `core/continuous_cycle.py:286` is the real production caller of the coordinator; the earlier draft's
  claim that `core.objective_selector` is "the legitimate producer" of handoffs was also imprecise —
  `objective_selector.run_cycle()` (`core/objective_selector.py:100`) records A1 claim/selection, it
  does not publish handoffs itself; `run_coordinator_cycle()` does, using `objective_selector`'s prior
  claim as one of its own preconditions.
  **Correction (2026-09-16, G1 round 2, finding #1):** `run_coordinator_cycle()`'s pre-publish calls
  are *authorization/planning-validity* checks (is this objective eligible, does a valid plan exist),
  not an *authentication* of the caller — this document should not describe `run_coordinator_cycle()`'s
  own logic as "authenticated," since it never asks "who is calling me," only "is what's being
  proposed valid." Precision correction, not a reversal of the round-1 finding.
- **Compositional risk this creates (F-049)**: an unauthenticated dial-raise (F-020) combined with an
  unauthenticated *direct store write* (the corrected bypass above, not a flaw in
  `run_coordinator_cycle()` itself) could, under specific additional conditions (a service-bearing
  step at declared tier ≤2, an eligible objective, a pre-authorized service), let a step reach
  dispatch without human approval. Multiple other gates (eligibility, permanent-deny, `ScopeGuard`,
  guard/reservation admission, the reconciliation-sweep heartbeat gate, blast-radius budget,
  idempotency claiming) were confirmed to still apply and were not shown to fail — this is a
  conditional, gated risk, not a demonstrated bypass.

## 2. Threat models (revised)

**Correction (2026-09-16, G1 round 1, finding #2):** the first draft named two threat models and
conflated "trusted code" with "authorized requests" inside one of them. Three models, stated more
precisely:

- **(a) External/network attacker without in-process code execution.** No network listener anywhere
  in `core/` calls `set_level()` or writes to the campaign-state store; `core/route_entrypoint.py`'s
  `/route` CLI subprocess boundary is the only externally-reachable surface and does not expose
  either. Under this model alone, F-020/F-049 may already be adequately contained by the absence of
  any reachable caller — **but this model does not cover a subtler variant**: trusted, legitimate
  code (e.g. the real planner, or a real tool whose output the planner consumes) can still be a
  **confused deputy** if fed a malicious plan or malicious tool output it has no way to recognize as
  malicious — a real subprocess boundary already exists at `core/codex_cli_dispatcher.py:234` for
  exactly this class of concern, and it is a genuinely distinct question from "is the caller
  authenticated" (a confused-deputy problem is not solved by better authentication of who the caller
  is, since the caller *is* legitimate — it is solved by better validation of *what* it is asked to
  do. **Correction (2026-09-16, G1 round 2, finding #3):** the first-round-corrected text implied
  `PlanSafety` already "solves" this — overstated. `core/plan_safety.py`'s actual documented controls
  are narrower: graph-shape validation (acyclicity, depth, step-count bounds) and a specific,
  allowlisted lesson-injection channel — not a general defense against every way a confused deputy
  could be fed a malicious plan or tool output. This document does not claim the confused-deputy
  problem is solved anywhere in the current codebase; it is named here as a distinct problem from
  authentication, out of scope for this specific design, not as an already-closed gap.
- **(b) Arbitrary in-process code execution** (a future capability, a compromised dependency, or
  JARVIS's own generated/executed code reaching these functions unexpectedly). Python-level
  "authentication" code living in the same process as a fully-compromised caller has limited teeth —
  such code can, in principle, read or route around any check implemented purely in Python within
  that same process.
- **(c) A separate local process or account with filesystem/API access but no in-process code
  execution inside the `jarvis` daemon itself** (a compromised sibling process, another account on
  the same host with access to the SQLite files, a misconfigured backup/sync job). **Correction
  (2026-09-16, G1 round 1, finding #2) — this model was missing from the first draft entirely.** It
  matters specifically for the direct-store-write bypass identified in §1: such a process could
  mutate `autonomy_state`/the campaign-state database directly via `sqlite3` or any other tool with
  filesystem access, without ever calling `core.autonomy`/`core.coordinator`'s Python APIs at all —
  a distinct attack surface from both (a) and (b), addressed only by filesystem-level controls
  (OS ownership/permissions on the database files themselves), not by anything implemented inside
  either module.

**This document does not choose among (a)/(b)/(c) as "the" intended threat model** — Council's own
scoping decision should say which of these A5's authority boundary is meant to defend against, since
several options below are only meaningful against a subset.

## 3. A more precise way to evaluate each option

**Correction (2026-09-16, G1 round 1, finding #3):** the first draft's comparison table gave a flat
Yes/No per option per threat model, which conflated three genuinely different properties. Restated:
for any option, ask separately —

- **Credential unforgeability**: can a caller without the legitimate secret/authority produce a
  valid-looking authorization anyway?
- **Durable-state integrity**: even with a correct, unforgeable check at the API layer, can the
  underlying durable state (the SQLite file itself) be mutated through some *other* path that never
  goes through the checked API at all (this is exactly threat model (c), and also relevant to
  model (b) if the compromised code can reach the raw file)?
- **Execution-time enforcement**: does the check actually run on every real code path that matters,
  or could it be skipped by calling a lower-level function directly (exactly the class of gap §1's
  correction identifies for the coordinator)?

An option that scores well on unforgeability can still fail on durable-state integrity or
execution-time enforcement — the three are independent, and the options below are now evaluated
against all three rather than a single collapsed "defends threat (b)" label.

## 4. Options for "authenticated authority to raise the dial" (F-020's core)

### Option A — root-owned token file

A root-owned file contains a secret value; `set_level(operator=True, token=...)` requires a matching
token. **Unforgeability**: weak — if the `jarvis` process can read the file to verify a
caller-supplied token, any in-process code (model (b)) can also read it and self-authenticate,
reproducing F-020's current problem in a more complicated form. **Durable-state integrity**: not
addressed by this option at all (it's about the raise-check, not the store). **Execution-time
enforcement**: only as good as ensuring every raise path calls `set_level()` (not separately
verified here). Presented for completeness, not as a recommendation.

### Option B — polkit/PAM-style out-of-process authentication delegation

**Correction (2026-09-16, G1 round 1, finding #4; role terminology corrected again in round 2,
finding #7):** the first draft left the actual mechanism and role assignment unspecified, then
misassigned the roles when corrected. Stated precisely, using polkit's own architecture: the
**subject** is the `jarvis` process, requesting authorization for a new, named polkit **action**
(e.g. `org.jarvis.autonomy.raise-level`); `polkitd` (running as root) is the **authority** that
evaluates the action against installed rules/policy; the **authentication agent** is what handles
the interactive human confirmation (a password prompt, a hardware-key challenge, etc., configured by
the operator, outside this repo's scope); the **mechanism** is the component that actually services
and enforces the authorized request once granted — for this design, that mechanism would need to be
whatever performs the real state change (see the durable-state-integrity gap below: polkit
authorizes *whether* a raise may happen, it does not itself perform the write to `autonomy_state`,
so the mechanism is still `core/autonomy.py`'s own code unless paired with Option G). JARVIS's role
as subject is limited to issuing a `pkcheck`/D-Bus request for the action and blocking on the
(unforgeable, externally verified) authorization result. **Unforgeability**: strong — the actual secret/challenge verification happens
inside `polkitd`, a process `jarvis` cannot write to or impersonate, mirroring exactly the structural
property F-046's own accepted remedy already relies on. **Durable-state integrity**: not addressed by
this option alone (see §5 — it answers "who may request a raise," not "can the store be mutated
directly"). **Execution-time enforcement**: depends on ensuring `set_level()` cannot be reached
without going through the polkit check first — an implementation detail this design does not resolve.
**Operational cost**: requires an interactive human present at raise-time, or a separately-reviewed
non-interactive PAM configuration.

### Option C — root-only write path to the autonomy database

**Correction (2026-09-16, G1 round 1, findings #5-6) — the original description understated real
implementation difficulty and relied on a factually wrong analogy.** The idea: restrict which
identity may write a *raise* to `autonomy_state`, mirroring `KillSwitch`'s file-ownership idiom.

**Finding #6, corrected**: the first draft claimed *"the file is root-owned; `jarvis` can create it
but never remove it"* — **this is factually wrong**. Direct source confirms
(`core/safety.py:210-226`, `enforcement_report()`): the enforced state is
`"ENFORCED: this process cannot create or remove the halt file"` — under real enforcement, `jarvis`
has **no write access to the halt directory at all**, neither creating nor removing. Self-halting
(`trip()`) writes to the *database* (a file `jarvis` does have write access to) and an in-process
latch — it does not create the halt file. The halt-file mechanism and the database-write mechanism
are two *different* access-control shapes in the existing code, and Option C's original analogy
conflated them.

**Finding #5, corrected**: SQLite itself has no OS-enforced per-table or per-row permission model,
no GRANT/REVOKE, and no way to allow an "UPDATE that only decreases a value" while forbidding one
that increases it — access control in SQLite is purely at the filesystem level, on the whole
database file (confirmed against SQLite's own documentation: it implements no user/permission
system; `sqlite3_set_authorizer()` exists but is a per-connection, in-process callback — itself
subject to the same "compromised in-process code can route around it" limitation as any other
Python-level check, not an OS-enforced boundary). **This means a literal "root-only write path" for
raises, while `jarvis` can still write lowers to the same file, requires either**: (i) splitting
"the raise-authorizing state" into a genuinely separate file with different OS ownership than the
rest of `autonomy_state` (so `jarvis` can read it but not write it, and a raise checks that file
in addition to the boolean), plus a mechanism for a human to actually write to that separate file
(e.g. a small root-run CLI, invoked via `sudo`, executed by a human); or (ii) moving the entire
raise-decision out of the `jarvis` process's own database access path entirely (which converges
toward Option B or Option G below, not a pure file-permission fix).

**Correction (2026-09-16, G1 round 2, finding #4) — (i) as first described does not actually
establish a root-only raise path.** Adding a protected, root-owned file that `set_level()` merely
*consults* does not close the gap if `autonomy_state` itself remains directly writable by `jarvis` —
compromised in-process code (or a model-(c) actor with filesystem access) could still write a raise
directly to `autonomy_state` via `CampaignStateStore`-equivalent access or raw SQL, bypassing
`set_level()`'s consultation of the separate file entirely, exactly the same class of bypass §1
identified for the coordinator. For (i) to actually work, `autonomy_state` itself — not just a
separate "authorizing" file — would need write protection against `jarvis` for the specific
raise-shaped writes, which runs into the same "SQLite has no per-value permission" problem this
finding opened with; a workable (i) would likely need the raise itself to be written by a
separately-privileged process (converging toward (ii)/Option G), not merely gated by a file `jarvis`
can still route around by writing the target table directly.

**A further complication not
in the first draft**: `core/bootstrap.py:45-53` shows the autonomy database can be the *same file*
as the safety database (`JARVIS_SAFETY_DB`/`JARVIS_AUTONOMY_DB` may point at the same path) — a
file-level-only permission restriction on that file would also need to not interfere with
`KillSwitch`'s own necessary writes to it. This option is materially harder to implement soundly
than the first draft suggested; **it is not "the strongest match" by default** — that framing is
withdrawn.

### Option D — cryptographic signature over the raise request

An operator holds a private key (managed outside JARVIS); a raise request includes a signature over
`(from_level, to_level, timestamp, nonce)`, verified against a public key in deployment config.
**Correction (2026-09-16, G1 round 1, finding #7):** the first draft's claim that this "defends
threat model (b)... in principle" needs a precision correction — **what this option actually
establishes is credential unforgeability** (a caller without the private key cannot produce a new
valid signature), not full defense against a compromised process: **the verification code itself
still runs inside the same `jarvis` process it is meant to protect**, so a sufficiently compromised
process could, in principle, accept a previously-observed valid signature and replay it (this design
does not yet specify nonce storage/consumption or binding the signature to a specific durable-state
generation, both required to actually prevent replay — real, unresolved implementation gaps, not
solved by the signature scheme alone). **Correction (2026-09-16, G1 round 2, finding #5):** nonce/
generation-binding, even fully designed, only prevents an *honest verifier* from accepting a replayed
signature — it does nothing against a compromised process that skips calling the verifier at all and
writes the raise directly (the same class of bypass named throughout this document). The
unforgeability property and the enforcement-at-execution property remain independent, per §3's own
framework; this option's table row is scoped to unforgeability only. Real new complexity: key
generation, secure storage/rotation outside this repo's scope, a signing workflow for the operator,
and the nonce/generation-binding work just named.

### Option G — isolated trusted controller/enforcement service (new, added per G1 round 1 finding #10)

A separate process (not `jarvis.service` itself, and not merely a library import) owns the
*effective* current autonomy level and handoff-publication authority, exposing a small set of
narrowly-scoped operations to the `jarvis` process over an authenticated IPC channel (a Unix domain
socket with peer-credential checking, or a local D-Bus service with its own polkit-mediated actions).
`jarvis`'s own in-process code — including any future capability or compromised dependency — can
only ever *ask* this separate, more-trusted process to raise autonomy or publish a handoff; it never
holds direct write access to the backing store for either. This is materially different from Option
B (which authenticates a *request*, but still lets `jarvis` write the result into its own
database) and from Option C (a same-process, file-permission-only approach): the controller service
is a genuinely separate trust boundary, mirroring the general shape of `polkitd` itself but scoped
specifically to JARVIS's own authority state rather than systemd units.

**Correction (2026-09-16, G1 round 2, finding #1) — authenticated IPC alone is not the same claim as
authorized operator intent.** Whether the *channel* is authenticated (is this really the `jarvis`
process talking, not an impersonator) is a different question from whether the *request* reflects
genuine operator authority (a raise should still require the same human-in-the-loop confirmation
Option B/C/D are trying to establish). Peer-credential checking on a Unix socket authenticates that
the caller genuinely *is* the `jarvis` process — but compromised code running inside `jarvis`
legitimately holds `jarvis`'s own peer credentials, and could submit a raise request over the
authenticated channel with no operator involved at all, unless the controller *separately* requires
and verifies operator authority for that specific request class (e.g. by itself implementing one of
Option B/C/D's mechanisms for the raise case, rather than treating "the request came from the real
`jarvis` process" as sufficient authorization for a raise). **Unforgeability**: strong for *channel
identity*; not by itself sufficient for *operator-intent authorization* for raises specifically — the
controller needs its own independently-verified operator-authority check on top of channel
authentication. **Durable-state integrity**: strong — the backing store lives entirely inside the
controller's own process/filesystem ownership, unreachable by `jarvis`'s own compromised code, for
whichever operations the controller actually owns. **Correction (2026-09-16, G1 round 2, finding
#2) — the execution-time-enforcement claim exceeded its actual scope.** "No lower-level API left
inside `jarvis`" is true only for the specific mutations this design moves into the controller
(autonomy-state raises, handoff publication) — it says nothing about other execution paths, e.g.
`core/codex_cli_dispatcher.py:234`'s own subprocess dispatch remains entirely inside `jarvis`'s own
process, untouched by Option G. **Execution-time enforcement**: strong, scoped specifically to
controller-owned mutations; does not extend to execution privileges mediated elsewhere. **Real
cost**: this is a genuinely new architectural component (a new daemon, a new IPC surface, its own
deployment/lifecycle story, and — per the correction above — its own operator-authority verification
logic, not just channel authentication) — the heaviest option here in terms of new infrastructure,
though not necessarily in lines of code.

## 5. Options for "handoff-producer trust" (the other half of F-049's chain)

### Option E — explicit, tested "no external caller reaches this" boundary

A regression test (mirroring F-042's own reachability-walker idiom) proving `core.coordinator`'s
`run_coordinator_cycle()` (the actual publish entrypoint, corrected per §1) is reachable only from
`core.continuous_cycle`, never from any externally-reachable entrypoint. **This addresses threat
model (a) only** — it says nothing about model (b) (in-process code calling
`CampaignStateStore.transition()` directly, bypassing `run_coordinator_cycle()` entirely) or model
(c) (a separate process/account writing the database file directly). **Correction (2026-09-16, G1
round 1, finding #8):** the first draft implied this could be "the highest-value fix" without noting
it leaves the corrected §1 bypass (direct store writes) completely unaddressed — withdrawn as a
comparative claim; this option answers a real but narrow question, not the broader one.

### Option F — capability-token-gated publish function

Change `run_coordinator_cycle()`'s (or a lower-level write path's) contract to require a capability
token minted only by a legitimate upstream step, rather than a bare `CampaignStateStore` handle.
**Correction (2026-09-16, G1 round 1, finding #8):** this raises the bar for an *accidental* or
careless in-process caller, and — if applied to the actual write primitive
(`CampaignStateStore.transition()` itself, not just `run_coordinator_cycle()`) — could close the
corrected §1 bypass specifically, unlike Option E. **Correction (2026-09-16, G1 round 2, finding
#6) — a second, distinct bypass this option must also address, found fresh this round:**
`CampaignStateStore.create()` (`core/campaign_state.py:132`) is a *separate* entry point from
`transition()` — for an objective_id with no existing occupancy row, `create(key, "active", payload)`
directly inserts a handoff with an unrestricted `initial_state`, independent of whatever gate is
placed on `transition()`. Gating `transition()` alone leaves `create()` fully open as an equivalent
bypass for the "no prior row" case; a real implementation of this option would need to gate both
primitives, not just the one used for state *transitions*. It does **not** fully defend against
threat model (b) (sufficiently capable compromised code could still import and call the
token-minting function out of context) or model (c) at all (a token check is itself just more Python
code, unreachable by a process writing the file directly) — the table's "Partial" durable-state-
integrity rating reflects an API-level restriction, not a guarantee against raw database writes.

## 6. Comparison (not a recommendation — presented for Council's own weighting)

**Correction (2026-09-16, G1 round 1, finding #9; further neutrality corrections in round 2, finding
#8):** the first draft's table and prose used language ("not recommended," "strongest match,"
"highest-value fix," "plausibly overkill") that read as steering Council toward a preferred option.
Round 1's fix still left subjective framing in a few cells ("genuinely difficult," "harder than it
first appears," an unqualified "Largest" for D with no comparable basis) — removed below in favor of
citing the specific unresolved mechanism each rating depends on, per §3's framework, with no relative
ranking implied between rows.

| Option | Credential unforgeability | Durable-state integrity | Execution-time enforcement | New provisioning surface | Implementation weight (scope named, not ranked) |
|---|---|---|---|---|---|
| A — root-owned token file | Weak against model (b) | Not addressed | Depends on call-site discipline | Small | One file + verification code |
| B — polkit/PAM delegation | Strong for the authorization decision itself | Not addressed alone (see §5 for the store-write half) | Depends on ensuring `set_level()` is unreachable without the check | Real (new polkit action) | New polkit rule/action + `pkcheck`/D-Bus call site |
| C — root-only write path (structural) | Depends on which of (i)/(ii) is chosen; (i) as originally described does not by itself achieve this (§4 finding #4) | Depends on (i)/(ii); complicated by possible DB-file sharing with `KillSwitch` | Depends on (i)/(ii) | Real (new file/DB + CLI tool for (i); converges to B/G for (ii)) | (i) alone insufficient without further design; (ii) converges to B/G's own weight |
| D — cryptographic signature | Strong against forgery specifically; does not by itself prevent replay or verifier-bypass | Not addressed | Depends on nonce/generation-binding work not yet designed, and on the verifier actually being called | Real (key management, signing workflow) | Key generation/rotation + signing workflow + nonce/generation-binding design, all unresolved here |
| E — reachability regression test (handoff) | N/A | Not addressed | Addresses only the externally-reachable-caller question (model (a)) | None | One new test, reusing F-042's existing walker idiom |
| F — capability-token-gated publish/store-write | Partial (raises the bar, doesn't fully close for model (b)) | Partial — must gate both `transition()` and `create()` (§5 finding #6); an API-level restriction, not a guarantee against raw writes | Improves over the status quo for the corrected §1 bypass specifically | None | New token type + gating both write primitives |
| G — isolated trusted controller service | Strong for channel identity; needs its own separate operator-authority check for raises specifically (§4 finding #1) | Strong, for operations the controller actually owns | Strong, scoped to controller-owned mutations only — does not extend to other execution paths (e.g. `core/codex_cli_dispatcher.py`'s own subprocess dispatch) (§4 finding #2) | Real (new daemon + IPC surface + its own operator-authority logic) | New daemon, new IPC protocol, its own deployment/lifecycle, its own authority-verification logic |

## 7. What this document does not do

- Does not select an option among A-D, F, or G — that is explicitly reserved to Council.
- Does not modify any code.
- Does not resolve the threat-model scoping question in §2 — the single most important open question
  for Council to answer, since several options' evaluations depend entirely on which of (a)/(b)/(c)
  is the intended defense target.
- Does not fully resolve Option D's nonce/replay or Option C's file-splitting mechanics — both are
  named as real, unresolved design gaps rather than glossed over, since resolving them fully is
  implementation work this G0 stage does not require.
- Does not propose a timeline or urgency assessment beyond what's already in `FINDINGS.md`'s F-049
  row (Medium, conditional, multiple gates unbroken).

## 8. Disposition

**Superseded by Council's architecture-selection ruling (2026-09-16, `HANDOVER.md` SS157).** This
document's own job (present options, don't select) is complete and accepted: *"The corrected
document is sufficient to distinguish the options' security properties and make the requested policy
choice... This is Council acceptance of the corrected submission, not a retroactive Independent
Reviewer PASS."* Council selected **Option G (isolated trusted controller service) combined with
Option B (polkit-mediated operator authorization, relocated inside the controller) for dial-raises**,
and **Option G alone for handoff-producer trust**, scoped against all three threat models named in
§2 including arbitrary in-process code execution. Full ruling text, including the six-part authorized
G0 *implementation*-design scope, is in `HANDOVER.md` SS157 — not restated here to avoid a second,
potentially-drifting copy. **Next document: a new G0 implementation design for the selected Option
G+B architecture, not yet started.** This document (the options-comparison G0) remains the historical
record of how the selection was reached; it is not itself further edited to describe the chosen
architecture's own implementation details — that belongs in the new document.
