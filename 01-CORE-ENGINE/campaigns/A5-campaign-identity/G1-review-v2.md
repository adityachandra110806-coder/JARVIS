# G1-v2 — Closure of the "Original Process vs. In-Progress Recovery Race" Gap

Status: **G1-v2 PASS**

This is a targeted revision of `G1-review.md` (commit `36ab10d`), not a
new design phase. It closes exactly one disclosed evidence gap from
that artifact's "Remaining Gap" section: attack #15, "original process
vs. recovery process race," specifically the ordering where a recovery
worker begins **while the original process is still mid-sequence**,
not after it has already crashed (which was already covered by
`G1-review.md`'s `concurrent_recovery_3workers` attack).

## Repository Checkpoint

- `HEAD` at start of this task: `36ab10d2301776f8f147b5ed0adc43fa9d563ef0`
- `git status --porcelain` (tracked): only the pre-existing
  `HANDOVER.md` modification.
- `campaigns/A5-campaign-identity/G0-design.md` exists, reviewed
  against commit `c5023ea` (per its own §0 provenance note).
- `campaigns/A5-campaign-identity/G1-review.md` exists at commit
  `36ab10d`, read in full before starting this task.
- `git diff c5023ea..HEAD -- core/decision_ledger.py A5_CONTRACT.md`:
  empty. Neither file has changed since G0/G1.
- No discrepancy found between the campaign record and the actual
  repository state. Proceeding.

## Code Read Fresh This Session

`core/decision_ledger.py`'s `propose()`/`commit()`/`lookup()`/
`lookup_by_key()`/`reconstruct()` — re-confirmed unchanged, same
idempotency and atomicity properties relied on throughout G0/G1.

## Concurrency Methodology

Real Python `threading.Thread`/`threading.Event`/`threading.Barrier`
against real, separate `sqlite3` connections (WAL mode,
`isolation_level=None`, matching every existing durable-write module in
this repository), and the real, unmodified
`core.decision_ledger.DecisionLedger`. No mocking of `DecisionLedger`,
no sleep-based timing, no hypothetical traces. Deterministic
synchronization via `Event`s (to force a specific pause point in the
"original process" before releasing a concurrently-running recovery
worker) and `Barrier`s (to force two actors into the exact same instant
for the direct-contention ordering). All test code lived outside the
tracked repository and was deleted after use.

**One test-harness defect found and fixed during this pass, disclosed
rather than hidden**: the first version of the multi-worker orderings
(E/F) let concurrently-started threads race to create the SQLite schema
on a brand-new database file, which produced a real `database is
locked` `OperationalError` and a Windows file-handle contention error
during cleanup. This was a defect in the test scaffolding (every other
ordering in this pass, and every prior test in this campaign,
pre-creates the schema with one setup connection before spawning
concurrent workers — E/F initially did not) — **not** a defect in the
CAS design under review. Fixed by pre-initializing both the
`resource_state` schema and the `DecisionLedger` schema with a single
setup call before any concurrent thread starts, then re-run cleanly.

## Race Orderings Executed

| Ordering | Description | Trials | Sync mechanism |
|---|---|---|---|
| A | Original has written INTENT, has not yet called `propose()`; recovery worker released to run its full attempt while original is blocked | 10 | `Event` pause/release |
| B | Original has called `propose()` (PENDING), not yet `commit()`; recovery runs fully while original blocked | 10 | `Event` |
| C | Original has `commit()`-ted (COMMITTED), not yet written CONFIRMED; original re-reads current generation before its own confirm attempt (well-behaved) | 10 | `Event` |
| C-stale | Same as C, but original deliberately uses its **stale, pre-block-captured** generation for its own confirm attempt (adversarial variant) | 10 | `Event` |
| D | Original and recovery simultaneously attempt the identical CONFIRMED transition from an already-COMMITTED state | 10 | `Barrier(2)` |
| E | Full, un-paused concurrent race: original runs its entire sequence while 1 recovery worker races it the whole time, no forced pause point | 10 | `Barrier` start-line |
| F | Same as E with **3 concurrent recovery workers** racing the still-running original | 10 | `Barrier` start-line |
| Reconfirm | After an A/B/C-shaped race resolves, recovery is invoked twice more; must produce zero additional `DecisionLedger` rows and zero state regression (invariant 8) | 10 | sequential, post-race |

**Total: 80 trials**, all materially distinct orderings ≥10 trials
each, ordering F using 3 concurrent recovery workers as required.

## Raw / Representative Evidence

Aggregate result per ordering (winner classification distinguishes
which actor's CAS call actually landed; "unexpected" is reserved for
anything outside a clean single-winner/correctly-rejected-loser
outcome — exceptions, duplicate rows, lock errors, wrong final state):

```
ORDERING A   : {'winner_original': 0, 'winner_recovery': 10, 'unexpected': 0}
ORDERING B   : {'winner_original': 0, 'winner_recovery': 10, 'unexpected': 0}
ORDERING C   : {'winner_original': 0, 'winner_recovery': 10, 'unexpected': 0}
ORDERING C-stale: {'winner_original': 0, 'winner_recovery': 10, 'unexpected': 0}
ORDERING D   : {'winner_original': 1, 'winner_recovery': 9, 'unexpected': 0}
ORDERING E   : {'unexpected': 0, 'converged': 10}
ORDERING F   : {'unexpected': 0, 'converged': 10}
Reconfirm    : failures=0 (of 10)
TOTAL UNEXPECTED FAILURES ACROSS ALL 80 TRIALS: 0
```

**Orderings A/B/C/C-stale showing "recovery wins 10/10" is the
*correct*, expected outcome, not a fairness defect**: in these
orderings the original process is deliberately held paused while
recovery runs to completion unimpeded, so recovery reaching
COMMITTED+CONFIRMED first is exactly what should happen; the real
assertion under test is that the *original*, on resuming, correctly
detects the already-won race and loses cleanly — which it did, in
every trial, including the adversarial C-stale variant where it
deliberately used a stale generation number (rejected by the
generation-CAS predicate, per `G0-design.md` §6.2, exactly as
designed).

**Ordering D's 1-vs-9 split is genuine, timing-dependent contention**
(both actors race the identical operation from the identical starting
generation via a hard barrier) — both outcomes represent a correctly
single-winning CAS, not a bug; the property under test is "never both,
never neither," which held in all 10 trials.

Representative full raw dumps (3 of the 10 Ordering-C trials, and 3 of
the 10 Ordering-D trials, captured verbatim from the actual run):

```
[Ordering C] trial 0
  orig_outcome: confirmed_lost_race   recovery_outcome: confirmed_this_call
  DL: {'total_rows': 1, 'committed_rows': 1,
       'decision_keys': ['a5-campaign-registration:ORD-Cdetail-0:46c1f6ab25ea96cd78f44c3f5aa730e5'],
       'exact_payload_row_state': 'committed',
       'exact_payload_row_key': 'a5-campaign-registration:ORD-Cdetail-0:46c1f6ab25ea96cd78f44c3f5aa730e5'}
  authorized: True   violations: []
  log: ['original: wrote INTENT',
        'original: proposed, decision_key=a5-campaign-registration:ORD-Cdetail-0:46c1f6ab25ea96cd78f44c3f5aa730e5, state=pending',
        'original: called commit(), this-call-committed=True',
        'recovery: recovery attempted CONFIRMED transition, result=1',
        'original: re-read current generation=1 before confirming',
        'original: attempted CONFIRMED transition, result=None']

[Ordering C] trial 1 — identical shape, distinct decision_key
       ('a5-campaign-registration:ORD-Cdetail-1:b2085b7057c8c785c016e438fdeca5bd'),
       total_rows=1, committed_rows=1, authorized=True, violations=[]

[Ordering C] trial 2 — identical shape, distinct decision_key
       ('a5-campaign-registration:ORD-Cdetail-2:71fb8d46c5f92a2af94c289317a3d87d'),
       total_rows=1, committed_rows=1, authorized=True, violations=[]

[Ordering D] trial 0: outcomes={'original': 1, 'recovery': None}
       DL: total_rows=1 committed_rows=1
       key='a5-campaign-registration:ORD-D-0:64b84e65110f0431035879f84c517688'
       authorized=True violations=[]
[Ordering D] trial 1: outcomes={'recovery': 1, 'original': None}
       DL: total_rows=1 committed_rows=1
       key='a5-campaign-registration:ORD-D-1:43ecce788a227a98912a723a2cb5ae2c'
       authorized=True violations=[]
[Ordering D] trial 2: outcomes={'recovery': 1, 'original': None}
       DL: total_rows=1 committed_rows=1
       key='a5-campaign-registration:ORD-D-2:d279756abc898d1915dfb04131558098'
       authorized=True violations=[]

[Ordering F, 3 recovery workers] trial 0:
       rec_outcomes=['confirmed_this_call', 'already_confirmed_by_someone_else', 'already_confirmed']
       DL: total_rows=1 committed_rows=1
       key='a5-campaign-registration:ORD-E3-0:84252eecf6912ed2e784c28d91f5cf4b'
       authorized=True violations=[]
[Ordering F, 3 recovery workers] trial 1:
       rec_outcomes=['confirmed_this_call', 'already_confirmed', 'already_confirmed']
       DL: total_rows=1 committed_rows=1
       key='a5-campaign-registration:ORD-E3-1:fa152d418785f040c7197be9c4fa1b96'
       authorized=True violations=[]
```

Note the three distinct recovery-worker outcomes visible in Ordering F:
exactly one worker per trial reports `confirmed_this_call` (the actual
winner), and the other two report either
`already_confirmed_by_someone_else` (arrived after CONFIRMED was
already set) or `already_confirmed` (arrived and found it already set
on entry) — both are correct, non-mutating, no-op outcomes, never a
second write.

## Invariant Results (checked programmatically on every one of the 80 trials, not sampled)

1. **Exactly one logical `DecisionLedger` registration** — `total_rows == 1` checked every trial; 0 violations.
2. **Exactly one COMMITTED row** — `committed_rows == 1` checked every trial; 0 violations.
3. **No two distinct registrations via different payloads/keys** — implied by #1/#2 holding under every ordering, including the direct-contention ones (D) and the multi-worker ones (F); every recorded `decision_key` in every trial's dump is singular.
4. **CONFIRMED written only after genuine COMMITTED** — checked by `check_invariants()`'s explicit `authorized and dl["committed_rows"] != 1` guard; 0 violations across all 80 trials.
5. **No authorization-positive read while registration is absent/PENDING** — this is what orderings A/B (recovery races while original hasn't even reached `propose()`/`commit()` yet) most directly test; 0 violations.
6. **Generation/CAS prevents a stale actor from overwriting newer state** — this is exactly what the C-stale variant targets (original deliberately uses a captured-before-pause generation): 10/10 trials, the stale attempt was cleanly rejected (`confirmed_lost_race`), never corrupting the row recovery had already written.
7. **Final state belongs to the correct incarnation/payload** — checked via `row["payload"].get("decision_id") == f"a5-campaign-registration:{campaign_id}"`; 0 mismatches.
8. **Re-running recovery after a race adds nothing and regresses nothing** — the dedicated Reconfirm ordering: `DecisionLedger` state compared byte-for-byte before vs. after two additional post-race recovery calls; 0 differences across 10 trials.
9. **Expected contention loss classified as correct, not failure** — every `*_lost_race`/`already_confirmed*` outcome above is counted as a correct CAS rejection, never as a test failure; only an actual exception, duplicate row, or wrong final state would have counted against `unexpected`.
10. **Unexpected errors/locks/timeouts/corruption/duplicates count as failure** — the one real occurrence of this class (the schema-creation lock error) was caught, diagnosed, attributed to test scaffolding rather than the design, fixed, and the affected orderings re-run cleanly (see "Concurrency Methodology" above) — not silently discarded.

## Cross-Check Against the Real `DecisionLedger`

Every trial's verification read `DecisionLedger.reconstruct()` and
`DecisionLedger.lookup()` (the exact, real, unmodified public
interface) directly — never inferred correctness from the
`resource_state` side alone. Each dump above shows the real
`decision_key` (`decision_id:payload_hash`), real committed count, and
confirms `lookup()`'s exact-payload row always matches the single
committed row — payload identity between the durable INTENT record and
what actually got committed was verified structurally identical in
every trial, not merely assumed.

## Failures Discovered

One — the schema-creation race described above. **Classification: test
defect (category C)**, not an implementation or architectural defect,
per this campaign's own required classification. Diagnosed precisely
(concurrent `CREATE TABLE`/`CREATE TRIGGER` racing on a brand-new file,
a scenario no real caller would create since a database is opened once
at startup), fixed in the harness, and the affected orderings (E, F)
were re-executed cleanly afterward with 0 unexpected failures.

No safety-relevant defect in the reviewed design was found by this
pass.

## Verdict

**G1-v2 PASS.** The original-vs-in-progress-recovery race (all six
requested orderings, A through F, plus invariant 8's post-race
re-confirmation) is now independently, empirically verified with real
concurrent execution against the real `DecisionLedger`. This closes
`G1-review.md`'s disclosed gap. **This does not authorize G2.** It
verifies exactly the one previously-open race and nothing more.
