# A4 Recovery-Admission Persistence — G1 Review, v3

**Reviewing: `G0-design-v3.md` — the first independent review this
design received.**
**Status: PASS WITH DISCLOSED GAPS.**

Performed by a fresh, independent model instance with no memory of any
authoring session. Built a faithful implementation of
`PersistentRecoveryGuard` exactly as `G0-design-v3.md` specifies
(`end_attempt()`'s reservation-field carry-forward, `begin_attempt()`'s
two-phase claim/persist split, and the new `may_recover()`
refresh-before-decide addition), subclassing the real, unmodified
`infrastructure.guards.RecoveryGuard`, persisting via the real,
unmodified `core.campaign_state.CampaignStateStore`, wired exactly as
`core/mission_runner.py:1416-1426` (`_guard_for()`) really does. 24
attacks run against real SQLite files, real threads, and one real
process-crash simulation, entirely outside the repository. Repository
confirmed unmodified.

## Claim verification

All three severe defects `G1-review-v2.md` found (24h reservation-lease
leak, lost `last_attempt_at`/`_attempts`, same-process staleness)
confirmed genuinely closed under direct re-attack, including an
intervening `observe()` call between `begin_attempt()`/`end_attempt()`
not part of the original attack set. Regression re-run of `G1-review.md`'s
original two lost-update races: 20/20 and 20/20.

## Gaps found (new, all disclosed, none blocking)

- **G-STRUCT-1**: no atomic boundary exists between the reservation
  claim (`RecoveryReservationStore`, one SQLite table) and the durable
  counter write (`CampaignStateStore`, a separate table). A crash
  between them leaves the lease held with no corresponding persisted
  record, permanently, with no reconciliation path anywhere in the
  campaign. Fails safe (over-denies, never over-permits), but the
  design's own retry-exhaustion release fallback only fires if the same
  process is still alive to run it, which a true crash precludes.
  Confirmed via a real simulated crash (claim executed, then abandoned):
  no record of the crashed attempt exists; a freshly-restarted instance
  correctly denies further recovery.
- **G-LOCKED-RESET**: `may_recover()`'s and `observe()`'s
  `self.__dict__.update(...)` sync silently resets `self._locked` to
  `False` on every call, because (unlike the reservation-lease fields,
  which are `init=False` on the real dataclass and therefore absent
  from a fresh object) `_locked` is an ordinary field, always present,
  always overwriting `self`'s value. Currently non-exploitable:
  `begin_attempt()`'s real defense runs through the DB-backed
  reservation store independently of `_locked`.
- **G-CAS-CAPACITY**: `begin_attempt()`'s Phase 2 CAS retry
  (`MAX_RETRIES=8`) is reachable under realistic concurrent contention.
  Fails safe: `RetryExhausted` is caught by `mission_runner.py`'s
  existing generic handler and converted to a clean `BLOCKED`, confirmed
  by tracing the real handler, not asserted.

## Independent findings beyond the design's own text

The reservation-field survival that makes the fix work is protected by
an accident of the frozen `RecoveryGuard` dataclass's field
configuration (`init=False` fields are absent from a fresh object's
`__dict__`, so `dict.update()` can't clobber them) — not by anything
`G0-design-v3.md` itself argues for. If those fields were ever declared
differently in a future edit to `infrastructure/guards.py`, this
protection would silently disappear with no visible change to this
design's own code. A structural-reviewability concern, not a present
defect.

## Overall verdict

**PASS WITH DISCLOSED GAPS.** The design's stated goal is genuinely
achieved; three new, non-blocking gaps are named with real evidence for
each. None found reason to withhold a PASS at this gate; all three named
gaps require their own disposition before Decision D authorization
(subsequently addressed by Council Decision
`JARVIS-A5-CAMPAIGN-CR-001-DEC-1`, which accepted G-LOCKED-RESET and
G-CAS-CAPACITY as residual risk and left G-STRUCT-1 OPEN, requiring a
reconciliation design — see `G0-design-v4.md` and its own review,
`G1-review-v4.md`).
