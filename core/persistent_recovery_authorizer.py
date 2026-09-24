"""
Persistent, crash-safe blast-radius tracking for `RecoveryAuthorizer`
(`core/recovery_authorization.py`) -- Decision D, RecoveryAuthorizer/
BlastRadius leg.

Implements `campaigns/A4-recovery-authorizer-persistence/G0-design-v6.md`
exactly, as independently reviewed (`G1-review-v6.md`,
PASS_WITH_DISCLOSED_GAPS) and authorized for implementation by Council
Decision `JARVIS-A5-CAMPAIGN-CR-004-DEC-1`. Does not modify
`core/recovery_authorization.py` or `core/campaign_state.py` -- both are
used exactly as they already exist, unmodified.

Why this exists (restated from the design history, `campaigns/
A4-recovery-authorizer-persistence/G0-design.md` through `G0-design-v6.md`):
the base `RecoveryAuthorizer`'s blast-radius event window (`_events`)
lives only in memory. A crash loses it, and `route_entrypoint.py` builds
a fresh `Runtime()` (and therefore a fresh authorizer) per step-dispatch
process, so without persistence every recovery decision would be made
against an empty window regardless of what actually happened moments
before. Two gaps were found and closed across this leg's history:

- **Gap A** (safety-relevant, fixed not disclosed): a naive override
  that left `authorize()` un-overridden silently defeated
  `mission_runner.py`'s own fresh-authorization recheck during a
  human-approval wait, because blast-radius state persisted across
  processes but the in-memory `authorize()` call didn't re-read it.
- **Gap B** (safety-relevant, fixed after two flawed attempts): any
  design that let a caller-injectable `clock` field influence shared
  windowing state was exploitable via clock skew -- v4's "reject on
  skew relative to a self-reported high-water mark" was defeated by
  decomposition (many small hops, each under tolerance); v5's
  `record_recovery()` fix (never read `self.clock`, always
  `time.time()` directly) held, but its `authorize()` fix delegated to
  `super().authorize()`, whose frozen implementation independently
  recomputes `now = self.clock()` -- silently reintroducing exactly the
  dependency the override claimed to remove. This module's `authorize()`
  closes that: a throwaway, never-shared `RecoveryAuthorizer` snapshot
  constructed with `clock=lambda: trusted_now` is delegated to instead
  of `self` -- reusing the frozen decision logic verbatim, by
  construction, rather than duplicating or mutating shared state.

**Known, Council-accepted residual (Gap E, ACCEPTED_RESIDUAL_RISK per
`CR-004-DEC-1`)**: `authorize()`'s read traffic shares
`record_recovery()`'s CAS-write contention domain, measurably raising
its retry-exhaustion rate under stress (`G1-review-v6.md`: 0-1/360 ->
14/360, ~3.9%, under 12-thread concurrent `authorize()` load). Disclosed
as conservative-direction: retry exhaustion here means a real recovery's
count is uncertain, not that an unauthorized action was permitted or a
persisted event was fabricated -- `authorize()`'s own decisions never
widen past what the base class's frozen logic already allows.

**NOT THREAD-SAFE FOR CONCURRENT USE BY MULTIPLE OS THREADS SHARING ONE
INSTANCE**: `CampaignStateStore`'s underlying SQLite connection is
confined to the thread that constructed it (`core/campaign_state.py`,
unmodified `sqlite3` semantics -- not a limitation this module
introduces). Production's actual wiring (`core/bootstrap.py`,
`core/route_entrypoint.py`) already satisfies this: a fresh `Runtime()`,
and therefore a fresh authorizer instance, is constructed once per
step-dispatch OS process, never shared across threads within one
process -- identical to the sibling `PersistentRecoveryGuard`
(`infrastructure/persistent_guards.py`)'s own documented constraint.
Documented here per Council `CR-004-DEC-1`'s explicit condition.

**`MAX_RETRIES` sizing**: `G1-review-v6.md` found `MAX_RETRIES=8`
(a value the design left unspecified) measurably loses data under real
24-thread contention (9-108/960 lost events); 16 reduced but did not
eliminate loss (4/960); 32 eliminated it in tested trials. This module
uses `MAX_RETRIES = 48` -- real headroom above the tested elimination
point, combined with jittered exponential backoff (not a bare tight
retry loop), per Council's explicit condition ("a generously bounded CAS
retry policy with jitter/backoff sized for authorize()'s read
contention").
"""

from __future__ import annotations

# September 11 remediation adds reserve_recovery(): admission now durably
# charges the window before dispatch. The historical design notes above
# describe the former completion-only accounting API, which remains available
# to callers recording previously performed attempts.

import random
import time
from collections import deque
from typing import Optional

from core.campaign_state import CampaignStateStore
from core.recovery_authorization import Authorization, RecoveryAuthorizer, RecoveryVerdict

MAX_RETRIES = 48
_BASE_BACKOFF_SECONDS = 0.01
_MAX_BACKOFF_SECONDS = 0.25

# Production wiring (core/route_entrypoint.py, G-RECOVERYAUTH-WIRING-1,
# Council CR-009-DEC-1): one fixed db filename and one fixed, global
# resource key -- BlastRadius is "one per deployment" (see
# core/recovery_authorization.py's own BlastRadius docstring), not
# per-service, unlike the sibling RecoveryGuard leg's per-claim keys.
RECOVERY_AUTHORIZER_STATE_FILENAME = "jarvis_recovery_authorizer.db"
RECOVERY_AUTHORIZER_RESOURCE_KEY = "recovery_authorizer:blast_radius"


class RecordRecoveryRetryExhausted(RuntimeError):
    """`record_recovery()`'s bounded CAS retry loop exhausted
    `MAX_RETRIES` attempts without winning. Raised, never silently
    swallowed -- the caller's own recovery attempt still legitimately
    happened; only the durable count of it is uncertain, so this must
    surface, not vanish. Matches Gap E's already-disclosed,
    Council-accepted failure mode -- this module introduces no new
    exception type or new propagation path beyond what was reviewed."""


class RecoveryAuthorizerUnavailable(RuntimeError):
    """Raised only by `build_recovery_authorizer()`
    (`core/route_entrypoint.py`) when `CampaignStateStore` cold-open
    retry (`_open_campaign_state_with_retry()`,
    `infrastructure/persistent_guards.py`) is exhausted. Deliberately a
    distinct type from `sqlite3.OperationalError` itself -- so a
    handler for this exception can never be reached by an unrelated
    `OperationalError` raised anywhere else in the same process (the
    idempotency ledger, the audit log, or anything else that also uses
    SQLite), and an unrelated `OperationalError` is never misreported
    as a recovery-authorizer availability problem. Per
    G0-design-route-entrypoint-wiring-v3.md, Finding 3."""


class PersistentRecoveryAuthorizer(RecoveryAuthorizer):
    """`RecoveryAuthorizer` plus durable, crash-safe blast-radius event
    persistence via `CampaignStateStore`. See module docstring for the
    full safety argument; this class does not repeat it."""

    def __init__(self, cs: CampaignStateStore, resource_key: str, **kwargs):
        super().__init__(**kwargs)
        self._cs = cs
        self._resource_key = resource_key

    def close(self) -> None:
        """Close the durable `CampaignStateStore` connection this instance
        was constructed with. `core/route_entrypoint.py`'s `run_one_step()`
        replaces `rt.recovery` with a fresh instance on every service-
        bearing step; when the same `rt` is reused across many steps in one
        long-lived process (`core/continuous_cycle.py`'s driver loop), the
        just-replaced instance's connection was previously left open,
        relying on garbage collection to reclaim it. Not idempotent --
        closing an already-closed sqlite3 connection raises, matching this
        leg's documented one-instance-per-process design intent; do not
        call this more than once per instance."""
        self._cs.close()

    def _refresh(self) -> int:
        """Load the durable event list before every decision -- the
        pattern this leg established from its first design and has
        independently re-verified error-free across every round of its
        history (`G1-review.md` through `G1-review-v6.md`)."""
        row = self._cs.read(self._resource_key)
        if row is None:
            generation = self._cs.create(self._resource_key, "active", {"events": []})
            if generation is not None:
                self._events = deque()
                return generation
            # Lost the create() race to a concurrent first-writer --
            # never assume generation 0 in that case; re-read to get the
            # real current state, matching this campaign's own
            # established "read() is never authoritative by itself, only
            # a CAS return value is" discipline applied to create() too.
            row = self._cs.read(self._resource_key)
        self._events = deque((e["ts"], e["service"]) for e in row.payload.get("events", []))
        return row.generation

    def authorize(self, service: str) -> Authorization:
        self._refresh()
        trusted_now = time.time()  # never self.clock() -- see module docstring, Gap B
        self._trim(trusted_now)
        # A throwaway, plain RecoveryAuthorizer -- NOT self, never
        # mutated, never shared beyond this one call -- constructed to
        # share this instance's already-trimmed _events/radius/
        # pre_authorized but with a clock that can only ever report
        # trusted_now. Delegating to ITS authorize() reuses the frozen
        # base-class decision logic verbatim, by construction, rather
        # than copying it -- no duplication, and no mutation of `self`.
        snapshot = RecoveryAuthorizer(
            pre_authorized=self.pre_authorized,
            radius=self.radius,
            clock=lambda: trusted_now,
            _events=self._events,
        )
        return snapshot.authorize(service)

    def record_recovery(self, service: str) -> None:
        """Bounded CAS retry with jittered exponential backoff -- see
        module docstring for the MAX_RETRIES sizing rationale. Every
        attempt re-reads the durable state fresh (via `_refresh()`)
        before recomputing the write, matching this campaign's own
        established CAS-retry discipline (read-generation ->
        apply-mutation -> CAS-write -> retry against freshly-read state,
        never a stale whole-object snapshot overwrite)."""
        name = self._norm(service)
        for attempt in range(MAX_RETRIES):
            generation = self._refresh()
            trusted_now = time.time()  # never self.clock() -- see module docstring, Gap B
            self._trim(trusted_now)
            new_events = [{"ts": ts, "service": s} for ts, s in self._events] + [
                {"ts": trusted_now, "service": name}
            ]
            won = self._cs.transition(
                self._resource_key, generation, "active", "active", {"events": new_events},
            )
            if won is not None:
                self._events.append((trusted_now, name))
                return
            backoff = min(_MAX_BACKOFF_SECONDS, _BASE_BACKOFF_SECONDS * (2 ** attempt))
            time.sleep(backoff * random.uniform(0.5, 1.0))
        raise RecordRecoveryRetryExhausted(
            f"record_recovery: exhausted {MAX_RETRIES} CAS retries for service={service!r}"
        )

    def reserve_recovery(self, service: str, *, require_auto: bool = True) -> Authorization:
        """Compare-and-swap the decision and budget charge as one admission.

        The shared event is durable before dispatch, including across process
        death. A losing caller must recompute authorization from fresh state.
        """
        for attempt in range(MAX_RETRIES):
            generation = self._refresh()
            now = time.time()
            snapshot = RecoveryAuthorizer(
                pre_authorized=self.pre_authorized, radius=self.radius,
                clock=lambda: now, _events=deque(self._events),
            )
            authorization = snapshot.authorize(service)
            if authorization.verdict is RecoveryVerdict.FORBIDDEN:
                return authorization
            if require_auto and authorization.verdict is not RecoveryVerdict.AUTO_APPROVED:
                return authorization
            snapshot.record_recovery(service)
            events = [{"ts": ts, "service": self._norm(s)} for ts, s in snapshot._events]
            if self._cs.transition(
                self._resource_key, generation, "active", "active", {"events": events},
            ) is not None:
                self._events = snapshot._events
                return authorization
            backoff = min(_MAX_BACKOFF_SECONDS, _BASE_BACKOFF_SECONDS * (2 ** attempt))
            time.sleep(backoff * random.uniform(0.5, 1.0))
        raise RecordRecoveryRetryExhausted(
            f"reserve_recovery: exhausted {MAX_RETRIES} CAS retries for service={service!r}"
        )
