# A4 Recovery-Admission Persistence — G1 Review, route_entrypoint.py Propagation Design

**Reviewing: `G0-design-route-entrypoint-propagation.md`'s proposed
`guard_provider`/`ClaimReconciled` handling for `core/route_entrypoint.py`.**
**Status: PASS_WITH_DISCLOSED_GAPS.**

Independent, fresh Fable-5 instance, no recommendation supplied. Fact-
checked every specific claim against the real, unmodified source; built
a private, non-committed prototype exercising the exact proposed
change; attacked it for real.

## Fact-check against real source — all claims verified accurate

Every specific claim in the design's §1 confirmed line-for-line against
`core/mission_runner.py` and `core/route_entrypoint.py`: the
`guard_provider` parameter's exact signature (line 613), `_guard_for()`'s
unconditional `use_reservation_store()` call on whatever the provider
returns (lines 1416-1426), `_close_recovery()`'s call site inside the
post-dispatch `finally` (line 1332), `run_step()`'s `state["dispatched"]`-
gated unconditional re-raise (lines 823-828, with `state["dispatched"]
= True` set at line 1301, strictly before line 1332), and `main()`'s
exact current exception handling (lines 344-365).

**The review went further than the design itself**: traced all four
`_close_recovery()`/`guard.end_attempt()` call sites in
`mission_runner.py` (not just the one the design cites). The first
three all fire while `state["dispatched"]` is still `False` -- any
exception there, including `ClaimReconciled`, is already absorbed by
`run_step()`'s existing fail-closed handler into an ordinary
`BLOCKED`/`ESCALATED` outcome, never reaching `route_entrypoint.py` at
all. Only the fourth, strictly-post-dispatch call site can produce an
uncaught `ClaimReconciled`. This rigorously confirms the design's
central claim -- "the real recovery action may have already
dispatched" is not merely usually true when this path fires, it is the
*only* way this path is reachable. Also confirmed:
`ClaimReconciled` raised from `begin_attempt()` (pre-dispatch) is
already silently absorbed by the pre-existing `except RecoveryInFlight`
clause, exactly as `persistent_guards.py`'s own docstring claims.

## Prototype build and real test results

Built a full private copy of `route_entrypoint.py` with exactly the
design's two proposed changes, nothing else -- confirmed via
`git diff`/`git status` that `core/route_entrypoint.py`,
`core/mission_runner.py`, `core/campaign_state.py`,
`infrastructure/guards.py`, `infrastructure/persistent_guards.py`, and
`tests/test_route_entrypoint.py` all remain genuinely unmodified.

**Additive-only, confirmed not asserted**: all 22 tests from
`tests/test_route_entrypoint.py`, adapted to import the prototype
instead of the real module, pass unchanged -- including subprocess-
level exit-code tests.

**`ClaimReconciled` forcing, real crash-shaped race, not a monkeypatch**:
forced this claim's row to `terminal` via a separate `CampaignStateStore`
connection during the health-probe window (using the real fake
`systemctl is-active` subprocess as the injection point -- the only
call `SystemctlHealthCheck` ever makes). Calling the real prototype's
`main()` with real stdin/stdout redirection produced **exit code 6**
and **`{"reconciled": true, "error": "recovery admission reconciled
during dispatch: ..."}`**, no `halted` key present. The ordinary happy
path through the same `main()` still exits 0 with no `reconciled` key
anywhere.

**Crash-and-resume, real durability**: two clean, back-to-back
`run_one_step()`-equivalent calls (fresh `Runtime()` each) against the
same `rt.data` did not wedge each other. A genuine crash simulation (a
directly-constructed `PersistentRecoveryGuard` calls `begin_attempt()`
and never calls `end_attempt()`) durably blocked two subsequent fresh
invocations with `blocked_by_recovery_reservation`, and only cleared
after an explicit, out-of-band `reconcile_service()` call --
confirming fail-closed behavior is correct and durable across real
process boundaries.

## `RECOVERY_CLAIM_STATE_FILENAME` collision check — clean

`core/campaign_registration.py`'s `resource_key_for()` returns
`campaign:{campaign_id}`; `core/coordinator.py`'s returns
`a5-coordinator-occupancy:{objective_id}`; `infrastructure/
persistent_guards.py`'s returns `recovery_claim:{service}:{claim_id}`.
All three prefixes disjoint -- no collision even under a hypothetical
shared store. Neither `campaign_registration.py` nor `coordinator.py`
binds to any fixed `rt.data`-rooted path in production code today
(both take a caller-supplied store/db_path; zero non-test production
callers establish a concrete path for either) -- `jarvis_recovery_claims.db`
collides with nothing that exists today.

**Minor architectural note, not a bug**: `coordinator.py`'s own
docstring frames `CampaignStateStore` as one shared store distinguished
by resource-key prefix, not a new file per concern. This design instead
allocates a wholly separate db file, diverging from that convention.
Harmless today since nothing else claims a file yet; worth naming for
whoever eventually wires campaign_registration/coordinator into a real
`Runtime`.

## Attacking the design's own reasoning

Exit code 6 collides with nothing else in the repo (grepped). The
`reconciled: true`/`halted: true` distinction is correct in the
overwhelmingly common case; one genuine, narrow, **pre-existing** edge
case was found in `mission_runner.py` itself (not introduced by this
design, orthogonal to route_entrypoint.py): if the post-action health
probe raises `SystemHalted` *and* `guard.end_attempt()` independently
raises `ClaimReconciled` in the same window, `_close_recovery()`'s call
inside the probe's own `except BaseException` handler can mask the
`SystemHalted` with the `ClaimReconciled`, since nothing there
preserves the first exception once the second fires -- a genuinely
tripped kill switch could, in this rare double-fault, report as
`reconciled: true`/exit 6 instead of `halted: true`/exit 4. Flagged for
completeness, not attributable to this design. The new JSON payload's
omission of `step_id`/`index`/`correlation_id` is consistent with the
existing `SystemHalted`/`InvalidId` payloads' own precedent, not a new
deficiency. `~/.claude/skills/route/SKILL.md` (the actual consumer of
this exit code) lives outside the repository and was not available to
review -- the design's own named open item about whether it needs/
handles exit code 6 remains genuinely unverified by anyone with
repo-only access.

## Disclosed gaps for Council's attention

1. **`infrastructure.persistent_guards.reconcile_service()` has zero
   production callers anywhere in this repository** (confirmed by
   grep -- only test files call it). Once this design ships, a genuine
   process crash between `begin_attempt()`/`end_attempt()` durably
   locks a service out of `/route`-driven recovery until *something*
   external runs `reconcile_service()` -- and nothing in this
   repository is that something today. Not this design's stated scope,
   but a real, material consequence of shipping it: the reconciliation
   mechanism the RecoveryGuard leg's whole design history was built
   around would go live with no scheduler ever invoking it.
2. The `CampaignStateStore` file-sharing convention divergence noted
   above.
3. The `SystemHalted`/`ClaimReconciled` masking edge case noted above,
   pre-existing in `mission_runner.py`.

## Overall verdict

**PASS_WITH_DISCLOSED_GAPS.** The design is factually accurate against
the real source, genuinely additive-only (confirmed by all 22 existing
tests passing unchanged against a real prototype), and its proposed
change closes the stated gap correctly under real, forced conditions
(exit code 6, correct JSON, no `halted` confusion in the ordinary
case). The disclosed gaps -- especially gap 1, `reconcile_service()`
having no production caller -- are real and should be weighed before
Council authorizes actual modification of `core/route_entrypoint.py`:
shipping this design alone closes the propagation/output-contract
problem but does not, by itself, make the reconciliation mechanism
operationally live.

## Test harness

All files outside the repository, nothing committed:
`prototype_route_entrypoint.py`,
`test_prototype_route_entrypoint.py`,
`test_prototype_claim_reconciled.py`,
`test_prototype_crash_resume.py`, under the session scratchpad
directory.
