# A4 RecoveryAuthorizer/BlastRadius Persistence — G0 Design, v6

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
A narrow revision closing `G1-review-v5.md`'s finding that `G0-design-v5.md`
§2's `authorize()` override does not do what it claims. `record_recovery()`'s
design (§2 of `G0-design-v5.md`), independently confirmed clean against
every attack that broke v4, is unchanged and carried forward verbatim.
`G0-design.md` through `G0-design-v5.md` are preserved unmodified as the
historical record.

## 1. What `G1-review-v5.md` found, restated precisely

`G0-design-v5.md` §2 proposed:

```python
def authorize(self, service: str) -> Authorization:
    self._refresh()
    trusted_now = time.time()
    self._trim(trusted_now)
    return super().authorize(service)
```

with the written claim that the `allowed_hours` TIME-of-day check "inherits
the same trust property... without any additional change" because it
operates on `trusted_now`.

**This is false**, confirmed by direct reading of the real, frozen
`core/recovery_authorization.py:127-128`:

```python
def authorize(self, service: str) -> Authorization:
    now = self.clock()      # computed independently, inside the base method
    self._trim(now)
    ...
    if self.radius.allowed_hours is not None:
        hour = time.localtime(now).tm_hour   # uses THIS now, not the caller's
```

`super().authorize(service)` accepts only `service`. There is no way for
an override to pass `trusted_now` into it — the base method computes its
own `now` via `self.clock()`, entirely independent of whatever the
override already did. `PersistentRecoveryAuthorizer.__init__`'s
`**kwargs` forwarding makes `clock=` a legitimate, unrestricted
constructor argument, exactly as reachable as the original Gap B
attack's own clock injection.

Independently reproduced twice: an instance constructed with
`clock=lambda: time.time()+7200`, calling `authorize()` (a pure read,
not `record_recovery()`) against a genuinely exhausted window, received
`AUTO_APPROVED` where a real-time instance correctly received
`REQUIRES_APPROVAL` — both on the WIDTH/TOTAL blast-radius check and,
separately, on the `allowed_hours` TIME check with a constructed window
that excludes the real hour but includes the skewed one.

**Scope of the flaw, stated precisely, not overstated**: this does not
poison the shared, persisted event store the way the original Gap B did
— `authorize()` never writes. A skewed-clock instance gets a wrong
decision for itself; it does not corrupt what any other reader
subsequently sees. `record_recovery()`, which never delegates to
`super()` and never reads `self.clock` anywhere, is unaffected and
requires no change — every attack `G1-review-v5.md` re-ran against it
(the original scenario, the 109-hop ratchet, routine multi-minute gaps,
backward skew, real threaded contention at 35,829 combined calls,
exception propagation) closed exactly as `G0-design-v5.md` claimed.

## 2. Why simple fixes were rejected, stated before proposing the chosen one

**Duplicate the base class's decision logic inline, substituting
`trusted_now` for `self.clock()`.** Rejected: this would copy
frozen-file logic into a new module, creating a silent-drift risk if
`core/recovery_authorization.py`'s `authorize()` is ever revised — the
override would need to be updated in lockstep with a file this campaign
has no authority to touch, and nothing would catch a divergence except a
future adversarial review noticing it by accident.

**Temporarily mutate `self.clock` for the duration of the `super()`
call**, e.g. `self.clock = lambda: trusted_now; try: return
super().authorize(service); finally: self.clock = original`. Rejected:
this mutates shared instance state, however briefly. Nothing in this
repository's current architecture shares one `RecoveryAuthorizer`
instance across concurrent threads within one process (`route_entrypoint
.py` builds a fresh `Runtime()`, and therefore a fresh authorizer, per
step-dispatch *process*, not per thread) — but this campaign has
recorded a fix on exactly this kind of "true today, given current
wiring" assumption failing before (`G0-design.md`'s original
reasoning for not overriding `authorize()` at all rested on a similar
"one-shot-per-process" assumption that `G1-review.md` found was
empirically wrong). A design that depends on an assumption this
campaign has already been burned by once is not preferred when an
alternative avoids the assumption entirely.

## 3. Chosen design — a throwaway snapshot instance, no mutation, no duplication

```python
def authorize(self, service: str) -> Authorization:
    self._refresh()
    trusted_now = time.time()
    self._trim(trusted_now)
    # A throwaway, plain RecoveryAuthorizer -- NOT self, never mutated,
    # never shared beyond this one call -- constructed to share this
    # instance's already-trimmed _events/radius/pre_authorized but with
    # a clock that can only ever report trusted_now. Delegating to ITS
    # authorize() reuses the frozen decision logic verbatim, by
    # construction, rather than copying it -- no duplication, and no
    # mutation of `self`, so no shared-instance race is introduced
    # regardless of whether a future caller ever does share one
    # PersistentRecoveryAuthorizer across threads, which nothing in this
    # repository does today but which this design does not need to
    # assume.
    snapshot = RecoveryAuthorizer(
        pre_authorized=self.pre_authorized,
        radius=self.radius,
        clock=lambda: trusted_now,
        _events=self._events,
    )
    return snapshot.authorize(service)
```

`RecoveryAuthorizer` is a plain `@dataclass` (`core/recovery_authorization
.py:89-96`) with no `init=False` on any field, including `_events` — all
four constructor arguments above are ordinary, already-public dataclass
parameters; nothing about this construction requires reaching past the
class's own public shape.

`snapshot._events` is bound to the *same* deque object as `self._events`
(Python binds by reference), not a copy. This is intentional, not an
oversight: `snapshot.authorize()`'s own internal `self._trim(now)` call
runs against `trusted_now` again (via the snapshot's `clock=lambda:
trusted_now`) — the identical value this override already trimmed
against one line above — so it is a redundant no-op against an
already-consistent cutoff, not a second, divergent mutation. No
additional event is added or removed beyond what the override's own
`self._trim(trusted_now)` already did.

`record_recovery()` is unchanged from `G0-design-v5.md` §2, reproduced
here only for completeness of this document, not as a new claim:

```python
def record_recovery(self, service: str) -> None:
    generation = self._refresh()
    trusted_now = time.time()          # never self.clock()
    self._trim(trusted_now)
    name = self._norm(service)
    new_events = [{"ts": ts, "service": s} for ts, s in self._events] + [
        {"ts": trusted_now, "service": name}
    ]
    won = self._cs.transition(
        self._resource_key, generation, "active", "active", {"events": new_events},
    )
    if won is None:
        self._retry_record_recovery(service)  # bounded retry, not the
                                                # unbounded self-recursion
                                                # G1-review-v5.md flagged
                                                # as a latent engineering
                                                # gap in v5's own sketch --
                                                # closed here explicitly:
                                                # a real implementation
                                                # must use a bounded loop
                                                # with a maximum attempt
                                                # count, matching the CAS-
                                                # retry discipline already
                                                # used throughout this
                                                # campaign, not literal
                                                # unbounded recursion.
```

## 4. What this revision explicitly does not claim

This mechanism has not been adversarially tested. Per this campaign's
now-three-times-repeated lesson on this exact sub-problem (v4's reject-
on-skew check, v5's `authorize()` delegation both failed on first
independent test), this document extends itself no more trust than
either predecessor got. Candidate attacks named for the next review,
not resolved here: does the snapshot construction introduce any new
per-call overhead/contention effect analogous to Gap E (repeated
`RecoveryAuthorizer(...)` construction on every `authorize()` call,
where the base class's `__post_init__`-equivalent — it has none — and
constructor cost were not previously part of this campaign's contention
model)? Does sharing the live `_events` deque by reference (rather than
a defensive copy) create any exploitable interaction if a future,
different override ever mutates `snapshot._events` in a way this one
does not? Does the bounded-retry replacement for `record_recovery()`'s
literal self-recursion (§3, closing `G1-review-v5.md`'s minor finding)
introduce any new failure mode at its own bound?

## 5. What this revision does not do

Does not modify `core/recovery_authorization.py`, `core/mission_runner.py`,
`core/route_entrypoint.py`, `core/bootstrap.py`, `infrastructure/guards.py`,
or `core/campaign_state.py`. Does not implement anything. Does not
authorize implementation of anything in this campaign. Does not resolve
the still-separately-disclosed `CampaignStateStore` cold-start race
(`G1-review-v3.md` Part 5) or Gap E's still-open concrete-bound question
(`G0-design-v3.md`, unresolved since). Does not reopen or restate the
already-confirmed-accurate limitation that genuine host-level OS clock
skew and multi-host deployment remain out of scope for any purely
application-layer mechanism (`G0-design-v5.md` §4, independently
re-confirmed at full severity by `G1-review-v5.md`'s real-subprocess
test). **Requires its own independent G1-equivalent review before
Council may treat Gap B as closed.**

## 6. Updated unresolved-questions list

1. ~~Gap A~~ — fixed, independently re-confirmed three times.
2. Gap B — **`record_recovery()` leg closed** (three independent
   confirmations across v4's review and v5's review); **`authorize()`
   leg re-designed here**, §3, requires its own G1 pass, §4, before
   Council may treat it as closed. Two prior `authorize()` mechanisms
   (v4's reject-on-skew, v5's naive `super()` delegation) are both
   known-flawed and are not to be revived.
3. Gap E — disclosed, unchanged; concrete retry/backoff bound remains
   open; this document's snapshot-construction overhead is a new,
   named-but-untested candidate contributor to the same contention
   question, §4.
4. `CampaignStateStore` cold-start race — named, not fixed; out of this
   campaign's scope.
5. Genuine host-level clock correctness and multi-host deployment —
   confirmed, unchanged, permanent limitation.
6. Carried forward unchanged: `bootstrap.py`'s eventual construction-site
   change; the RecoveryGuard leg's own still-outstanding first G1 pass
   (separate campaign); `observe()`/`consecutive_unhealthy`'s missing
   production writer (same sibling campaign, unrelated to this leg).
