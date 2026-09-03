# G0 Design (v1) — Wire `PersistentRecoveryAuthorizer` into `core/route_entrypoint.py`

> **STATUS: FAILED. Superseded. Not authoritative. Do not implement
> against this document.** Independent review (see
> `G1-review-route-entrypoint-wiring.md`) found this design's core
> claim of "no interaction with the existing `PersistentRecoveryGuard`/
> `ClaimReconciled` wiring" false: `core/mission_runner.py`'s
> `_close_recovery()` calls `record_recovery()` from inside a `finally`
> block, and a newly-raiseable `RecordRecoveryRetryExhausted` there can
> silently replace an already-propagating `SystemHalted` (kill-switch
> trip) or `ClaimReconciled`, by ordinary Python exception-replacement
> semantics. Council decision `JARVIS-A5-CAMPAIGN-CR-007-DEC-1`
> (2026-09-03) authorized a v2 design, in scope to modify
> `core/mission_runner.py` to preserve exception priority — this v1
> document, restricted to never touching that file, is retained here
> only as historical record of the rejected approach, per that
> decision's explicit `FAILED_V1_RECORD_DISPOSITION`.

Gap: `G-RECOVERYAUTH-WIRING-1` (new — first design for this specific
question; not a revision of `G0-design.md` through `G0-design-v6.md`,
which scoped themselves explicitly to the module's internal mechanism
and explicitly excluded this file).

Commissioned by direct human-operator instruction, 2026-09-03
("wire RecoveryAuthorizer into route_entrypoint.py"), clarified via
follow-up to mean: design + independent review first, no
implementation until the design review passes. No Council decision
addresses this specific wiring — `CR-004-DEC-1` authorized standalone
implementation of `PersistentRecoveryAuthorizer` but explicitly
excluded "wiring either persistence leg into the live daemon" and
modification of `core/route_entrypoint.py`. This design does not treat
the human instruction as implementation authorization; it treats it as
authorization for design-and-review activity only, the same class of
activity Council itself pre-authorized without a full implementation
decision in `CR-002-DEC-1` and `CR-004-DEC-1`.

## 1. Problem statement — this is a live gap, not just Decision D bookkeeping

`core/route_entrypoint.py` builds a fresh `Runtime()` per step-dispatch
OS process (one step per process, by this script's own design — see
its module docstring). `Runtime.__init__` (`core/bootstrap.py:55`)
constructs `self.recovery = RecoveryAuthorizer(...)` fresh every time,
seeded from `JARVIS_AUTORECOVER_SERVICES`/`JARVIS_BLAST_WIDTH`/
`JARVIS_BLAST_TOTAL`, with `_events: Deque = field(default_factory=deque)`
starting empty. `core/mission_runner.py` reads `self.rt.recovery`
directly at two call sites (`_dispatch`-adjacent code, ~line 899:
`authorization = self.rt.recovery.authorize(service) if service else
None`; ~line 1104, the post-approval recheck; and ~line 1414,
`self.rt.recovery.record_recovery(service)` inside a `finally`).

**Consequence, true today, independent of this design**: blast-radius
accounting (`WIDTH`/`TOTAL` — how many distinct services and how many
total recoveries occurred in the trailing window) is not actually
enforced across steps in production, because every step is a separate
process with a separate, empty in-memory event window. A five-step
mission recovering five different services would see each step's
`authorize()` call find zero prior events, regardless of what the
previous four steps actually did. This is exactly the gap
`PersistentRecoveryAuthorizer`'s own module docstring names as its
reason for existing (`core/persistent_recovery_authorizer.py:13-20`)
— implemented and reviewed, but never connected to the process that
would give it real events to persist.

## 2. What this design must not do

Per every prior gate in this leg's and the sibling leg's history, and
per `G0-design-v6.md` §5's own explicit scope boundary: this design
must not modify `core/bootstrap.py`, `core/mission_runner.py`,
`core/recovery_authorization.py`, `core/campaign_state.py`, or
`infrastructure/guards.py`/`infrastructure/persistent_guards.py`
(the sibling leg's own files, untouched by this work). It also must
not change the existing `PersistentRecoveryGuard` wiring
(`build_guard_provider`) in any way — the two legs are independent;
this design does not need BlastRadius and per-claim admission to
interact at all, and finds no reason to make them.

The only file this design proposes to modify is
`core/route_entrypoint.py` — already the single precedent for
touching a frozen file mid-campaign (`CR-006-DEC-1`, RecoveryGuard
leg), and the only file with an existing "wiring seam" pattern
(`build_dispatcher`, `build_recovery_executor`, `build_guard_provider`,
`build_health_check` — one `build_*` helper per constructed
dependency, called once inside `run_one_step()`). This design adds one
more helper following that exact convention, plus one new exception
handler in `main()`.

## 3. Why there is no existing injection seam, and why that's fine

Unlike `RecoveryGuard` (injected into `MissionRunner.__init__` via an
explicit `guard_provider: Callable[[str], RecoveryGuard]` parameter —
a seam that already existed before this campaign, for testing),
`RecoveryAuthorizer` has no equivalent constructor parameter.
`MissionRunner` reads `self.rt.recovery` directly, wherever `self.rt`
happens to point. This is not a gap in `MissionRunner` that needs
fixing — `self.rt` is a plain, mutable `Runtime` instance
(`core/bootstrap.py:32`, an ordinary class, no `__slots__`, no
`frozen` dataclass, no property override on `.recovery`), and nothing
in `Runtime.preflight()` or anywhere else in `core/bootstrap.py`
reads `self.recovery` before a step is dispatched (verified: the only
two references to `recovery` in `core/bootstrap.py` are the import and
the one assignment at line 55). Replacing the attribute after
construction and before `MissionRunner` is built is therefore
equivalent, for every consumer that matters, to `MissionRunner` having
been given a provider seam in the first place — without editing
`core/mission_runner.py` or `core/bootstrap.py` to add one.

## 4. Design

### 4.1 New constants in `core/persistent_recovery_authorizer.py`

```python
RECOVERY_AUTHORIZER_STATE_FILENAME = "jarvis_recovery_authorizer.db"
RECOVERY_AUTHORIZER_RESOURCE_KEY = "recovery_authorizer:blast_radius"
```

A fixed, single global resource key — not one per service, unlike
`PersistentRecoveryGuard`'s per-claim keys — because `BlastRadius` is
explicitly "one per deployment" (`core/recovery_authorization.py:82`,
its own docstring), tracking distinct-services-across-the-whole-window,
not per-service state. A distinct filename from
`RECOVERY_CLAIM_STATE_FILENAME` (`infrastructure/persistent_guards.py`)
— separate `CampaignStateStore` files for the two legs, matching how
they are two independent mechanisms today, both living under
`rt.data`. This file is campaign-owned (created this leg, not one of
the five originally-frozen files) — adding constants to it requires no
separate authorization beyond this design's own review.

### 4.2 New helper in `core/route_entrypoint.py`

```python
from core.persistent_recovery_authorizer import (
    RECOVERY_AUTHORIZER_RESOURCE_KEY,
    RECOVERY_AUTHORIZER_STATE_FILENAME,
    PersistentRecoveryAuthorizer,
)
from core.recovery_authorization import RecordRecoveryRetryExhausted  # re-exported, see 4.4


def build_recovery_authorizer(rt: Any) -> PersistentRecoveryAuthorizer:
    """The only place a `PersistentRecoveryAuthorizer` is constructed
    for `/route`. Reuses `rt.recovery`'s already-bootstrapped
    `pre_authorized`/`radius` (parsed once, correctly, by
    `core/bootstrap.py` from `JARVIS_AUTORECOVER_SERVICES`/
    `JARVIS_BLAST_WIDTH`/`JARVIS_BLAST_TOTAL`) rather than re-parsing
    the environment here — avoids a second, potentially-drifting copy
    of that parsing logic in a file this campaign has no reason to
    duplicate it into.
    """
    state_path = os.path.join(rt.data, RECOVERY_AUTHORIZER_STATE_FILENAME)
    cs = CampaignStateStore(state_path)
    return PersistentRecoveryAuthorizer(
        cs=cs,
        resource_key=RECOVERY_AUTHORIZER_RESOURCE_KEY,
        pre_authorized=rt.recovery.pre_authorized,
        radius=rt.recovery.radius,
    )
```

### 4.3 One-line change inside `run_one_step()`

Immediately after the existing preflight check and `validate(mission_id, ...)`
call, before `MissionRunner` is constructed:

```python
    rt.recovery = build_recovery_authorizer(rt)
```

Placed after preflight (so a `go=False` preflight refusal, which never
constructs anything past the preflight report, is completely
unaffected — matches `build_guard_provider`'s own placement, which is
likewise only reached past the preflight gate). `self.rt` inside
`MissionRunner` is the same object `route_entrypoint.py` holds a
reference to, so every later `self.rt.recovery.authorize(...)`/
`record_recovery(...)` call inside `core/mission_runner.py` reads the
persistent instance, unmodified in that file.

### 4.4 New exception handling in `main()` — required, not optional

`PersistentRecoveryAuthorizer.record_recovery()` can raise
`RecordRecoveryRetryExhausted` (`core/persistent_recovery_authorizer.py:90-97`)
— a real, already Council-disclosed-and-accepted failure mode (Gap E,
`CR-004-DEC-1`: `ACCEPTED_RESIDUAL_RISK`). It is called from inside a
`finally` block in `core/mission_runner.py` (~line 1408-1414), which
means if it raises, it supersedes whatever `_dispatch_recovery`
(or equivalent) was about to return — propagating, uncaught, all the
way to `main()`. Today, before this wiring, this code path is
unreachable (`rt.recovery` is always the base `RecoveryAuthorizer`,
whose `record_recovery()` never raises). After this wiring, it becomes
reachable, and `main()`'s existing exception handling (`SystemHalted`,
`InvalidId`, `ClaimReconciled`) does not catch it — an unhandled
traceback and **zero JSON output**, a direct violation of this
script's own documented "always prints JSON" contract (module
docstring, "Output" section). This must be closed by this design, not
left as a newly-introduced gap:

```python
    except RecordRecoveryRetryExhausted as exc:
        # Mirrors ClaimReconciled's precedent exactly: the real
        # recovery action may already have dispatched (record_recovery
        # runs in a finally, after the attempt) -- this is an honest
        # report of blast-radius bookkeeping uncertainty for this one
        # attempt, not a SystemHalted (kill switch unaffected, autonomy
        # unaffected) and not a security-relevant denial (authorize()'s
        # own decisions, made before dispatch, are entirely unaffected
        # by this -- see Gap E's disclosure).
        print(json.dumps({
            "error": f"blast-radius accounting retry exhausted: {exc}",
            "blast_radius_uncertain": True,
        }))
        return 7
```

Exit code 7 (6 is `ClaimReconciled`'s). Module docstring's exit-code
table gains one line. `RecordRecoveryRetryExhausted` is currently
defined in `core/persistent_recovery_authorizer.py`, not
`core/recovery_authorization.py` — the import in §4.2 above should
come from `core.persistent_recovery_authorizer`, not
`core.recovery_authorization` (correcting a slip in that sketch).

## 5. Interaction with the existing `PersistentRecoveryGuard` wiring

None, by design. `build_guard_provider(rt)` and `build_recovery_authorizer(rt)`
are constructed independently, read different `rt.data`-rooted files,
and are consulted at different points inside `MissionRunner` for
different purposes (admission/claim identity vs. blast-radius/tier
authorization). A step can raise `ClaimReconciled` (guard leg) and
separately, on a different attempt, raise `RecordRecoveryRetryExhausted`
(authorizer leg) — these are not mutually exclusive, and `main()`
handles them as two independent `except` clauses, in whichever order
Python encounters them (order between two sibling `except` clauses for
unrelated exception types is not semantically significant here).

## 6. Testing plan (for the implementation this design gates, not performed here)

1. A recovery-type step's `run_one_step()` call results in `rt.recovery`
   being a `PersistentRecoveryAuthorizer` instance, not the base class.
2. Two separate `run_one_step()` calls (each building its own `Runtime`-
   equivalent test harness, mirroring how the RecoveryGuard leg's own
   route_entrypoint tests validate cross-"process" persistence) against
   the same `rt.data` directory show blast-radius state genuinely
   carried across calls — e.g. a distinct-services WIDTH limit of 2,
   exhausted by two prior calls for two different services, causes a
   third call for a third service to require approval instead of
   auto-approving, purely because of on-disk state from the earlier
   calls.
3. A forced `RecordRecoveryRetryExhausted` (e.g. via a stubbed
   `CampaignStateStore.transition` that always loses the CAS race)
   produces exit code 7 and the documented JSON shape, with real
   captured stdout — not an unhandled traceback.
4. Confirm `PERMANENT_DENY` and blast-radius `FORBIDDEN`/`REQUIRES_APPROVAL`
   verdicts are unchanged in substance from the base class's existing,
   already-tested decision logic (this wiring changes only *which*
   instance decides, never the decision logic itself — `authorize()`
   delegates to a throwaway base-class snapshot per Gap B's fix,
   unchanged by this design).
5. Non-recovery steps (no `service` field): `rt.recovery` is still
   replaced (cheap — one `CampaignStateStore` construction, no schema
   I/O until first `read`/`create`), but never consulted (`if service`
   guard, unchanged in `core/mission_runner.py`) — confirm zero
   behavioral difference for the non-recovery path versus before this
   change.
6. Confirm `core/bootstrap.py`, `core/mission_runner.py`,
   `core/recovery_authorization.py`, `core/campaign_state.py`,
   `infrastructure/guards.py`, and `infrastructure/persistent_guards.py`
   remain byte-for-byte unmodified across the whole implementation span.
7. Full regression suite green.

## 7. Open questions for independent review

- Does constructing a `CampaignStateStore` (one SQLite connection open)
  on every single-step process invocation, even for non-recovery steps,
  introduce a meaningful cost or a new failure mode (e.g. a locked file
  under concurrent recovery-heavy load) that the RecoveryGuard leg's
  own `build_guard_provider` doesn't already share? (`build_guard_provider`
  only constructs a `PersistentRecoveryGuard` per actual `service`, via
  its returned closure — `_provider(service)` — never unconditionally;
  this design's `build_recovery_authorizer(rt)` is unconditional,
  because `BlastRadius` state is deployment-wide, not per-service, so
  there is no natural per-service laziness to exploit the way
  `_provider` has. Worth the reviewer's explicit attention: is
  unconditional construction actually necessary, or should it be
  deferred until a `service` is known, matching the guard leg's
  laziness even though the *state* itself isn't per-service?)
- Is exit code 7 free (not used elsewhere in this script)? Confirmed
  by direct read of `core/route_entrypoint.py`'s current `main()` —
  only 0, 2, 3, 4, 5, 6 are used today.
- Does reusing `rt.recovery.pre_authorized`/`rt.recovery.radius` (read
  from the base authorizer `Runtime.__init__` already built) before
  overwriting `rt.recovery` correctly avoid any window where the base
  authorizer's config could differ from what the persistent one is
  seeded with? (No time passes between `Runtime()` returning and
  `build_recovery_authorizer(rt)` reading those two fields — both
  execute synchronously within `run_one_step()` before any I/O that
  could change the environment mid-process.)
- Should `RECOVERY_AUTHORIZER_RESOURCE_KEY` ever need to vary (e.g. by
  campaign/deployment id), or is a single fixed constant adequate given
  "one per deployment" is the module's own stated design intent?

## 8. What this design does not claim

Not adversarially tested. Does not resolve Gap E itself (already
Council-accepted residual, unchanged) — only ensures its already-known
failure mode surfaces through `route_entrypoint.py`'s documented
contract instead of crashing it silently, which is a new obligation
this design creates by making the previously-unreachable exception
reachable. Does not authorize implementation. Requires its own
independent adversarial review before any of §4's changes are made to
`core/route_entrypoint.py` or `core/persistent_recovery_authorizer.py`.
