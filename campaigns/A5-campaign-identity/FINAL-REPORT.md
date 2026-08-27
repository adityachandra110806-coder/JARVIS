# A5 Campaign-Identity — Final Campaign Report

**Completion is based on repository evidence — the git-inspectable
artifacts and commits listed below — not on any claim made in
conversation. Every commit hash in this document can be independently
verified with `git show <hash>` and `git log`.**

## Starting Checkpoint

`HEAD` = `4a2dacdcf47cf42e3a232e06bf8430b185da86ec`. `A5_CONTRACT.md`
clean. No campaign-identity implementation, design document, or test
existed anywhere in the repository (verified by search for
`CampaignPrimitive`, `campaign_entrypoint`, `resource_state`,
`class.*Campaign`). No `campaigns/` directory existed. A5
implementation status: NOT AUTHORIZED (`HANDOVER.md` §32.7).

## Final Checkpoint

`HEAD` = `61074ce` at the time this report was drafted (the closeout
commit below advances it once more). `git status --porcelain` shows
only the pre-existing, already-uncommitted `HANDOVER.md` modification
present since before this campaign began — untouched throughout.
`core/decision_ledger.py`, `A5_CONTRACT.md`, `core/objective_selector.py`,
and every other A0-A4 file: unmodified across all 21 campaign commits
(verified repeatedly via `git diff --stat` before every commit in this
campaign, not merely asserted here).

## Every Gate and Commit

| Gate | Result | Commit |
|---|---|---|
| G0 | Design | `c5023ea` |
| G1 | PASS (one disclosed gap) | `36ab10d` |
| G1-v2 | PASS — closes the gap | `8bca699` |
| G2 | Implementation | `6d9a23d` |
| **G3** | **FAIL** — 2 real findings in `register()` | `bc98d98` |
| G0-v2 | Design revision | `79b2526` |
| G1-v3 | PASS — confirms G0-v2 closes both findings | `92385b0` |
| G2-v2 | Fix implemented | `47987ff` |
| **G3-v2** | **FAIL** — new TOCTOU finding | `bc4991e` |
| G0-v3 | Design adjudication | `f4e3288` |
| G1-v4 | PASS — confirms G0-v3's fix | `01d1514` |
| G2-v3 | Fix implemented | `f35494c` |
| **G3-v3** | **FAIL** — 2 non-safety findings | `7833080` |
| G0-v4 | Justification corrected | `a2c5a56` |
| G2-v4 | Closes both G3-v3 findings | `ed3ff96` |
| **G3-v4** | **PASS** | `61074ce` |

Status/bookkeeping-only commits (recording hashes after the fact,
reconciling stale placeholders) are omitted from this table but are
all present in `git log -- campaigns/A5-campaign-identity/` and were
never used to advance a gate's status without the substantive commit
alongside them.

## Every Design Revision

- **G0 → G0-v2** (`79b2526`): closed `G3-review.md`'s findings that
  `register()` didn't enforce payload fidelity or check terminal state.
  Fix: `register()` delegates entirely to `recover()` rather than
  reimplementing `DecisionLedger` interaction in parallel.
- **G0-v2 → G0-v3** (`f4e3288`): adjudicated `G3-review-v2.md`'s new
  TOCTOU finding (a concurrent `abandon_stuck_registration()` racing
  an in-flight `recover()`). Decision: the `DecisionLedger` commit
  itself is accepted as a legitimate historical fact; only the
  misleading return value (`"confirmed_lost_race"` when the campaign
  actually ended up `terminal`) is a defect requiring a fix.
- **G0-v3 → G0-v4** (`a2c5a56`): corrected the *justification* for the
  v3 decision after `G3-review-v3.md` found the originally-cited
  precedent didn't actually apply to this module. The decision itself
  is unchanged; `G0-design-v3.md` was preserved unmodified as the
  historical record, not rewritten.

## Every Implementation Revision

- **G2** (`6d9a23d`): initial implementation — `core/campaign_state.py`
  (generic generation-CAS primitive) and `core/campaign_registration.py`
  (INTENT→DecisionLedger→CONFIRMED protocol).
- **G2-v2** (`47987ff`): `register()` fixed to delegate to `recover()`.
- **G2-v3** (`f35494c`): `recover()`'s final-CAS-failure branch fixed to
  report the true outcome instead of unconditionally
  `"confirmed_lost_race"`.
- **G2-v4** (`ed3ff96`): docstrings corrected (justification, complete
  8-outcome enumeration); 2 tests added exercising the two
  previously-undertested outcomes by exact value through the real
  function.
- One further trivial fix (part of the `G3-v4` commit `61074ce`,
  disclosed rather than hidden): a one-line docstring omission in
  `abandon_stuck_registration()`, found by the fourth review round,
  fixed inline without a new cycle per that round's own explicit
  non-blocking characterization.

## Every Significant Finding and How Each Was Resolved

1. **`register()` didn't enforce payload fidelity or terminal-state
   checking** (`G3-review.md`) — resolved by making it delegate to
   `recover()` (`G0-v2`/`G2-v2`), independently confirmed closed by
   `G1-review-v3.md` and again by `G3-review-v2.md`.
2. **`recover()`'s terminal check wasn't re-validated before its
   `DecisionLedger` commit**, letting a concurrent abandon produce an
   orphaned COMMITTED row with a misleading return value
   (`G3-review-v2.md`) — the underlying race is *accepted*, not
   eliminated (would require an explicitly out-of-scope lease/mutex
   mechanism); the return value is fixed to report it honestly
   (`G0-v3`/`G2-v3`), independently confirmed by `G1-review-v4.md` and
   `G3-review-v3.md`.
3. **The design record's justification for accepting the orphaned
   commit cited a precedent that didn't actually apply**
   (`G3-review-v3.md` item 4) — corrected (`G0-v4`/`G2-v4`) to a
   narrower, directly-checkable justification (empirical, repeated
   verification that `is_authorized()` never leaks; no current
   consumer of `DecisionLedger` exists to be misled).
4. **`recover()`'s 8-outcome return vocabulary was under-documented
   and two outcomes were never tested by exact value through the real
   function** (`G3-review-v3.md` item 6) — closed (`G2-v4`) with
   complete docstrings and 2 new deterministic tests, independently
   confirmed via mutation testing by `G3-review-v4.md` (not merely
   re-read — the reviewer verified the new tests would actually fail
   if the branch logic they guard were broken).
5. **A trivial docstring omission in `abandon_stuck_registration()`**
   (`G3-review-v4.md` item 4) — fixed inline, no new cycle, per that
   round's own explicit judgment that it was non-blocking.

`core/campaign_state.py` — the generic CAS primitive underlying
everything — had **zero defects found across all four independent
review rounds**. Every finding was in `core/campaign_registration.py`'s
recovery-protocol logic layered on top of it.

## Tests and Evidence

- **30 tests** in `tests/test_campaign_state.py` (9) +
  `tests/test_campaign_registration.py` (21), stable across many
  repeated runs throughout the campaign (never flaky).
- **5 real subprocess crash-injection tests** using
  `tests/_campaign_registration_worker.py` (mirrors
  `tests/_a1_cycle_worker.py`'s hard-kill methodology, `os._exit(137)`,
  `returncode` verified) — 3 register-side boundaries, 2 recover-side
  boundaries.
- **Real threaded concurrency tests**: same-generation races (8
  threads), concurrent recovery (3+ threads), original-vs-recovery
  races (multiple orderings), divergent-payload races (sequential and
  true-concurrent, retry-shaped and simultaneous-first-caller-shaped),
  the abandon/recovery TOCTOU (deterministic hook + natural-timing).
- **Full hermetic suite**: 745 passed, 2 skipped, 5 deselected, 0
  failures on the final run (one unrelated, pre-existing A3 test
  flaked once mid-campaign under full-suite load; confirmed
  environmental via 3/3 clean isolated runs and a clean immediate
  full-suite re-run — did not recur on any subsequent run).

## Crash-Injection Results

All 5 real subprocess hard-kill tests (`register`-side:
`crash_after_intent`, `crash_after_propose`, `crash_after_commit`;
`recover`-side: `crash_after_recover_propose`, `crash_after_recover
_commit`) — every trial: process exits with `returncode == 137`
(confirmed real, not simulated), and a fresh recovery attempt converges
to exactly one `DecisionLedger` COMMITTED row and correct
`is_authorized()` state.

## Concurrency Results

Cumulative across all four review rounds (not merely this campaign's
own committed tests, but the independent reviewers' own scratch
verification, all disclosed in their respective artifacts): well over
500 concurrent-race trials across same-generation CAS races, ABA/delete
attempts, terminal-transition attempts, concurrent recovery,
original-vs-recovery races (multiple distinct orderings, including a
strengthened simultaneous-first-caller variant no round originally
required), and the abandon/recovery TOCTOU. Zero unexplained failures
in the final, currently-committed state of the code — every failure
found during the campaign was diagnosed, classified, and either fixed
(if a real defect) or attributed to test-harness/environmental causes
(if not), never silently retried into a passing percentage.

## Known Non-Blocking Limitations (disclosed, not hidden)

1. **No authenticated-identity check anywhere in `transition()`** —
   anyone able to `read()` a resource's current generation can also
   win a `transition()` call. No authenticated-identity primitive
   exists anywhere in this repository today; inventing one was
   explicitly out of scope.
2. **The abandon/recovery TOCTOU is accepted, not eliminated** — a
   concurrent `abandon_stuck_registration()` racing an in-flight
   `recover()` can still produce a `DecisionLedger` COMMITTED row for
   a campaign that ends up `terminal`. `is_authorized()` never leaks
   under this; eliminating the race entirely would require a
   lease/mutex mechanism explicitly deferred as out of scope (the same
   "lease vs. generation semantics" question the original design
   campaign left unresolved).
3. **No bootstrap wiring** — `core/bootstrap.py`'s `Runtime` does not
   construct a `CampaignStateStore`; nothing in production code calls
   `core/campaign_registration.py` yet. This is a standalone, tested
   library, not wired into any entry point — matching this campaign's
   explicit non-goals (no A5 contract-level lifecycle vocabulary, no
   RecoveryGuard wiring).
4. **Canonicalization of `resource_key`/authorization-request identity
   remains unspecified** — out of scope from `G0-design.md` onward.
5. **Concurrency test methodology uses real threads with real,
   separate SQLite connections against a shared file for most races**
   (not separate OS processes, except for the 5 crash-injection tests,
   which do use real separate processes) — the same methodology
   `tests/test_a1_objective_selection.py` already established as
   sufficient for equivalent claims about `DecisionLedger`, resting on
   SQLite's WAL-mode guarantee operating below the process boundary.

## Files Modified

`core/campaign_state.py` (new), `core/campaign_registration.py` (new),
`tests/_campaign_registration_worker.py` (new),
`tests/test_campaign_state.py` (new),
`tests/test_campaign_registration.py` (new), and the
`campaigns/A5-campaign-identity/` directory (this report and all prior
gate artifacts).

## Files Deliberately Not Modified

`core/decision_ledger.py`, `A5_CONTRACT.md`, `core/objective_selector.py`,
every other A0-A4 file, `core/bootstrap.py` (no wiring added).
`HANDOVER.md`'s pre-existing uncommitted modification was left exactly
as found throughout.

## Independence Methodology, and What Was NOT Independently Verified

No "ChatGPT Council" tool exists in this environment (`DECISIONS.md`
D6 disclosed this at campaign start rather than fabricating one).
Design work (G0 rounds) and implementation (G2 rounds) were
self-authored by the executing process (Claude). **Independent
verification came from four separately-invoked Fable model instances**
(G3 through G3-v4), each with no memory of prior rounds, each reading
the repository fresh and required to run real code, not merely reason
about it. This is a real, evidenced substitution — not equivalent to
independent human or organizational review, and not claimed to be. It
specifically addresses the failure mode of self-reinforcing blind spots
in a design-and-review cycle, which is the failure mode
`A5_CONTRACT.md` §32's "no agent may certify its own safety" is most
directly concerned with here — and it demonstrably worked: three of
four rounds found real, previously-undetected issues, two of them
safety-relevant.

**What this campaign does NOT claim**: this is not equivalent to human
security review, formal verification, or organizational sign-off. It
does not claim the module is "safe" in any absolute sense — only that
the specific properties tested (atomicity, ABA prevention, terminal
dead-end enforcement, payload fidelity, consumer-authorization
correctness, crash/concurrency safety of the registration protocol)
were verified, repeatedly, by four independent adversarial passes, with
every finding disclosed and either fixed or explicitly accepted with
recorded justification.

## Final A5 Campaign-Identity Status

**Complete for the scope this campaign defined**: a durable,
atomic-mutable-state primitive and a campaign-registration recovery
protocol built on it, both real, tested, and independently reviewed.
**Not complete, and explicitly out of scope**: A5's contract-level
campaign lifecycle vocabulary (would require a separate,
not-yet-authorized `A5_CONTRACT.md` revision), production wiring, and
authenticated-identity binding. A5 implementation as a whole remains
**NOT AUTHORIZED** — this campaign delivered one, narrowly-scoped
piece of tested infrastructure toward it, nothing more.

**This completion determination rests entirely on the git commits and
artifacts listed above. If any commit hash in this document cannot be
verified with `git show`, or if the current repository state
contradicts any claim here, that discrepancy — not this document —
is authoritative.**
