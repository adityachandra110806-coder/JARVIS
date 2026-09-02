# A4 RecoveryAuthorizer/BlastRadius Persistence — G0 Design, v5

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
A replacement for `G0-design-v4.md` §4's Gap B mitigation, which
independent review (`G1-review-v4.md`) found FAILS — defeated by
decomposition, and independently likely to break routine, zero-skew
operation. `G0-design.md` through `G0-design-v4.md` are preserved
unmodified as the historical record; only §4's specific mechanism is
replaced. Everything else `G0-design-v4.md` established (Gap A's fix,
Gap E's disclosure, the reclassification of Gap B from "disclosed" to
"requires an actual fix") is unchanged and carried forward.

## 1. Why v4's mechanism failed, stated precisely before proposing a
   replacement

`G1-review-v4.md` found the exact mechanism of failure, not merely its
symptoms: v4 compared a writer's timestamp against a **self-reported
high-water mark** — the maximum `now` value any writer had ever claimed.
That reference point has two fatal properties: it is attacker/drift-
controlled (an attacker can walk it forward in increments below the
tolerance, defeating the check by decomposition — reproduced 109/109
hops accepted, full attack reproduction), and it conflates "clock skew"
with "elapsed real time since the last event" (a legitimate multi-minute
gap between genuine recoveries looks identical to skew, since both
present as "now is far ahead of the last recorded value" — reproduced:
ordinary 3/5/15/30-minute gaps, zero skew, all rejected).

Both failures share one root cause: **the reference point v4 checked
against was itself supplied by a writer**, not by anything independent
of the parties being checked.

## 2. The replacement: never let a caller-supplied clock influence
   shared windowing state at all

`RecoveryAuthorizer.clock: Callable[[], float] = time.time` (frozen,
unmodified `core/recovery_authorization.py`) is an **injectable**
per-instance field. The event timestamps that ultimately drive
`_trim()`/`authorize()`'s WIDTH/TOTAL decisions currently come from
whatever `self.clock()` returns — meaning any instance constructed with
a diverging clock (misconfiguration, a stray test double reused
somewhere real, or genuine host clock drift) can inject an untrustworthy
timestamp into state every other instance shares.

`PersistentRecoveryAuthorizer`'s overridden `authorize()` and
`record_recovery()` **never call `self.clock()` for windowing
purposes.** They call `time.time()` directly — a hardcoded, non-
injectable reference, identical for every instance in the same process,
consistent with whatever `core.campaign_state.CampaignStateStore`'s own
internal `time.time()` call already uses for `updated_at` (same process,
same clock, same instant in practice — the two are not meaningfully
different quantities, so no new comparison/round-trip machinery is
needed to "read back" the store's value; calling `time.time()` directly
at the point of use *is* the independent reference).

This is not a skew-detection-and-reject mechanism. There is nothing to
detect and nothing to reject. **The caller-injectable clock is simply
removed from the trust boundary for shared state entirely** — it cannot
diverge from anything, because it is never consulted for anything that
touches the persisted, cross-instance event list.

```python
class PersistentRecoveryAuthorizer(RecoveryAuthorizer):
    def __init__(self, cs: CampaignStateStore, resource_key: str, **kwargs):
        super().__init__(**kwargs)
        self._cs = cs
        self._resource_key = resource_key

    def _refresh(self) -> int:
        """Load the durable event list before every decision -- same
        pattern G0-design-v2.md §1 already established and
        G1-review-v2.md/v3.md/v4.md all independently re-verified error-
        free across 66,000+ calls. Unchanged by this revision."""
        row = self._cs.read(self._resource_key)
        if row is None:
            generation = self._cs.create(self._resource_key, "active", {"events": []})
            self._events = deque()
            return generation
        self._events = deque((e["ts"], e["service"]) for e in row.payload["events"])
        return row.generation

    def authorize(self, service: str) -> Authorization:
        self._refresh()
        trusted_now = time.time()          # never self.clock() -- see §2
        self._trim(trusted_now)
        return super().authorize(service)  # unmodified base-class decision logic,
                                            # now operating on trusted-time-trimmed state

    def record_recovery(self, service: str) -> None:
        generation = self._refresh()
        trusted_now = time.time()          # never self.clock() -- see §2
        self._trim(trusted_now)
        name = self._norm(service)
        new_events = [{"ts": ts, "service": s} for ts, s in self._events] + [
            {"ts": trusted_now, "service": name}
        ]
        won = self._cs.transition(
            self._resource_key, generation, "active", "active", {"events": new_events},
        )
        if won is None:
            # Lost the CAS race -- re-read and retry, same bounded-retry
            # discipline already used elsewhere in this campaign (closes
            # G1-review-v4.md's F3 TOCTOU finding, which applies to any
            # read-modify-write over CampaignStateStore, not specifically
            # to v4's high-water mark -- carried forward here from the
            # start rather than left as a candidate finding for the next
            # review).
            self.record_recovery(service)  # bounded by caller-visible
                                            # retry count in the real
                                            # implementation; simplified
                                            # here for design clarity
```

`self.clock` remains on the base class, untouched, and remains available
to any base-class behavior that isn't windowing-relevant (there is
currently none that both this subclass overrides and needs a clock for
— `allowed_hours`'s TIME-of-day check, inside `authorize()`'s
non-overridden portion, uses `time.localtime(now)` where `now` is
already the `trusted_now` this override computed, so it inherits the
same trust property without any additional change).

## 3. What this closes, re-tested against every attack `G1-review-v4.md` ran

This section states what SHOULD hold, by construction, against each of
the prior review's attacks — it does not claim independent verification,
which is exactly what this revision requests next (§6).

- **The original demonstrated attack (a +7200s single jump)**: closed.
  The skewed writer's own `self.clock()` value is never read; its
  `record_recovery()` call is timestamped by `time.time()` on whichever
  real process executes it, which — barring a genuinely wrong OS clock
  on that host (see §5's named limitation) — reflects real time
  regardless of what that instance's `clock` field was constructed with.
- **The decomposition/ratchet attack (109 small hops)**: closed by
  construction, not by a wider net. There is no self-referential
  high-water mark to walk forward — every event's timestamp is `time
  .time()` at the moment of the call, full stop. An attacker's `clock`
  field is irrelevant to what gets persisted.
- **The routine-operation false-positive (ordinary multi-minute gaps
  between genuine recoveries)**: closed by construction. There is no
  comparison against "time since the last event" anywhere in this
  design — nothing is ever rejected, so a legitimate quiet period is
  indistinguishable from any other legitimate quiet period.
- **The exception-propagation hazard (F2 — routine crashes at
  `mission_runner.py`'s unprotected `_close_recovery` call site)**:
  moot by construction. Nothing in this design raises. `record_recovery()`
  either succeeds (possibly after a bounded CAS retry, matching every
  other durable write in this campaign) or, in the truly exceptional
  case of persistent CAS exhaustion, fails exactly the way Gap E's
  already-disclosed, already-accepted failure mode does — this revision
  introduces no new exception type or new propagation path.
- **The TOCTOU on a separately-persisted "high-water mark" value (F3)**:
  moot by construction — there is no separate high-water-mark value.
  Event persistence uses the identical single-CAS-write pattern Gap A's
  fix already established and had independently verified error-free
  across 66,252+ calls.
- **Backward skew (F4 — the original v4 disclosure was found false)**:
  closed by the same construction as forward skew. A `self.clock()`
  value skewed in either direction is simply never read for windowing
  purposes, so there is no backward-skew case to reason about separately
  from the forward-skew case — both are the same non-issue for the same
  reason.

## 4. What this does not claim to close — stated honestly, not
   discovered by a future review this time

**Genuine OS-level clock skew, shared by every process on one host** (as
opposed to an injected/misconfigured `clock` field diverging from a
correct OS clock) is **not** closed by this design, and cannot be, given
this repository's current architecture: `CampaignStateStore` is embedded
SQLite, in-process — there is no independent, network-validated, or
otherwise externally-anchored time source anywhere in this repository's
real runtime. If the machine's own system clock is wrong, `time.time()`
called directly is exactly as wrong as `self.clock()` defaulting to
`time.time` would have been. This design closes the *caller-injectable*
clock-divergence attack surface completely; it does not, and does not
claim to, close host-level clock correctness, which remains outside any
single module's authority to guarantee (matching this repository's own
established position on deployment-level invariants it names but cannot
code-enforce, e.g. `A5_CONTRACT.md` §23's shared-store-lifecycle
invariant).

**Multi-host deployments** are out of scope for the identical reason —
nothing in this repository's current architecture indicates
`CampaignStateStore` is ever accessed from more than one host, and this
design does not attempt to anticipate that case.

## 5. Testability

`PersistentRecoveryAuthorizer`'s windowing behavior is deliberately not
testable via per-instance clock injection (that is the attack surface
being removed). Tests needing deterministic time-dependent behavior for
this subclass should monkeypatch `time.time` itself — an already-
established pattern elsewhere in this repository's test suite (e.g.
`AutonomyDial`/`KillSwitch`-adjacent tests), not a new testing
convention invented here.

## 6. What this revision explicitly does not do

Does not modify `core/recovery_authorization.py`, `core/mission_runner.py`,
`core/route_entrypoint.py`, `core/bootstrap.py`, `infrastructure/guards.py`,
or `core/campaign_state.py`. Does not implement anything. Does not
authorize implementation of anything in this campaign. Does not resolve
the still-separately-disclosed `CampaignStateStore` cold-start race
(`G1-review-v3.md` Part 5, out of this campaign's scope). Does not
resolve Gap E's still-open concrete-bound question. **Requires its own
independent G1-equivalent review before Council may treat Gap B as
closed** — this campaign has now found two consecutive Gap B mechanisms
flawed on first independent test; this one should receive no more trust
than either of those did before being attacked with the same rigor.

## 7. Updated unresolved-questions list

1. ~~Gap A~~ — fixed, independently re-confirmed three times
   (`G1-review.md`, `-v2.md`, `-v3.md`).
2. Gap B — **mechanism replaced**, §2-§4; requires its own G1 pass,
   §6, before Council may treat it as closed. Two prior mechanisms
   (`G0-design-v2.md`'s original disclosure, `G0-design-v4.md`'s
   reject-on-skew check) are both now known-flawed and are not to be
   revived.
3. Gap E — disclosed, unchanged; concrete retry/backoff bound remains
   open.
4. `CampaignStateStore` cold-start race — named, not fixed; out of this
   campaign's scope.
5. Genuine host-level clock correctness and multi-host deployment —
   named as an explicit, permanent limitation of any purely
   application-layer mechanism, §4; not this campaign's authority to
   close.
6. Carried forward unchanged: `bootstrap.py`'s eventual construction-site
   change; the RecoveryGuard leg's own still-outstanding first G1 pass
   (separate campaign); `observe()`/`consecutive_unhealthy`'s missing
   production writer (same sibling campaign, unrelated to this leg).
