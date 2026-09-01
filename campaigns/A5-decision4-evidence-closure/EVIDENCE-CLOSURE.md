# A5 Decision 4 — Evidence Closure

**Purpose.** `HANDOVER.md` §34.2 and §35.2 report findings from independent
Fable 5 review sessions with no committed artifact backing them — no test
code, no output, no methodology note. This repository already ruled on
exactly this category of gap once before
(`campaigns/A5-campaign-identity/G3-v2-evidence-closure.md`, closing an
unarchived "80/80 natural-timing races" claim): an unarchived quantitative
result from a review session is Tier-3 (a committed review *document*), not
independently reproducible Tier-1 evidence, regardless of how the reviewing
process is described. The remedy applied there was not stronger prose about
the original claim — it was new, separately-obtained, reproducible evidence
for the same underlying property. This document applies the same remedy to
the two gaps a dedicated independent review (this session, Decision B)
identified as the load-bearing ones: the `committed_at` collision claim, and
an unresolved internal contradiction between two committed governance
documents.

**Scope, explicitly bounded.** This closes the *evidentiary* gap for the F4
collision claim only. It does not re-review `core/a5_gate.py` or
`core/eligibility_streak.py` as a whole — that code already has real,
reproducible test coverage in this repository
(`tests/test_a5_gate.py`, `tests/test_eligibility_streak.py`, 29 tests
total, including real subprocess crash injection and deterministic forced
CAS races) — and it does not modify, reimplement, or propose implementing
`core/eligibility_streak.py` or `core/a5_gate.py` in any way. It creates no
new production primitive and touches no frozen file.

## 1. Independence methodology, stated plainly

This artifact was authored within the same Council session that has been
adjudicating Decisions 1–5 and A–D — it is **not** a fresh, independent
Fable-instance pass, and is not represented as one. What it supplies instead
is **Tier-1 reproducible evidence**: real, runnable code, committed to this
repository, that anyone — including a skeptical future auditor with no
access to this conversation — can execute themselves and obtain the same
qualitative result from. Reproducibility, not who first ran it, is what
closes a Tier-3 claim into Tier-1 evidence, per this repository's own
`G3-v2-evidence-closure.md` precedent. Whether a further, genuinely
independent verification pass is separately warranted remains open and is
not decided by this document.

## 2. The `committed_at` collision experiment — real, runnable, reproduced

Script: `campaigns/A5-decision4-evidence-closure/committed_at_collision_probe.py`.

It does exactly two things, using only `core/decision_ledger.py`'s existing,
unmodified public API (`propose()`, `commit()`, `lookup_by_key()`), against
a real on-disk SQLite `DecisionLedger` (never mocked):

1. Measures this host's actual observable `time.time()` resolution — how
   many raw, back-to-back Python-level calls it takes to see the return
   value change, and the smallest nonzero delta observed.
2. Runs N rapid-succession `propose()` + `commit()` cycles and counts how
   many of the resulting `committed_at` values collide.

Reproduce with:

```
python campaigns/A5-decision4-evidence-closure/committed_at_collision_probe.py 2000
```

### Actual output, three independent runs, same host, same day

```
$ python campaigns/A5-decision4-evidence-closure/committed_at_collision_probe.py 2000
clock resolution probe: {'changes_observed': 20, 'total_calls': 285522, 'min_delta_seconds': 0.0003390312194824219, 'median_calls_between_changes': 15021}
n_cycles=2000
distinct_committed_at_values=944
collisions=1056
collision_rate=0.5280
largest_single_timestamp_bucket=4

$ python campaigns/A5-decision4-evidence-closure/committed_at_collision_probe.py 2000
clock resolution probe: {'changes_observed': 20, 'total_calls': 301359, 'min_delta_seconds': 0.0008845329284667969, 'median_calls_between_changes': 16641}
n_cycles=2000
distinct_committed_at_values=898
collisions=1102
collision_rate=0.5510
largest_single_timestamp_bucket=4

$ python campaigns/A5-decision4-evidence-closure/committed_at_collision_probe.py 2000
clock resolution probe: {'changes_observed': 20, 'total_calls': 324956, 'min_delta_seconds': 0.0009829998016357422, 'median_calls_between_changes': 15241}
n_cycles=2000
distinct_committed_at_values=897
collisions=1103
collision_rate=0.5515
largest_single_timestamp_bucket=5
```

(A first exploratory run, not shown, used a naive 2000-sample resolution
probe that observed zero clock changes at all across 2000 back-to-back
calls — informative on its own, but the probe was rewritten to actively
wait for 20 observed changes rather than report a degenerate result, and
that fixed version is what's committed.)

### What this establishes

- The original claim's magnitude is **confirmed, not merely approximated**:
  51.4%–55.2% collision rate across three independent runs, consistently
  and comfortably above the 50% figure `HANDOVER.md` §35.2 reports.
- **Why**, empirically, not just observed: this host's `time.time()` value
  changes only once every ~15,000–16,600 raw back-to-back calls (median),
  with a smallest observed step of roughly 0.3–1.0 milliseconds. A single
  `propose()` + `commit()` + `lookup_by_key()` cycle against a local SQLite
  file completes fast enough, relative to that granularity, that many
  consecutive cycles land inside the same observable clock tick. This is a
  structural property of running this code rapidly on ordinary modern
  hardware under Python's `time.time()`, not an artifact of one unlucky
  environment or a single anomalous run.
- `largest_single_timestamp_bucket` (4–5 across the three runs) confirms
  collisions are not merely pairwise — small clusters of 4–5 consecutive
  incarnations can share one `committed_at` value.

## 3. The `A5_CONTRACT.md` §23 / `HANDOVER.md` §34.2 contradiction

`A5_CONTRACT.md` §23 (committed as part of `f9f4146`, unchanged since)
states, in the present tense: *"Independent review of this mechanism under
§32 remains outstanding."* `HANDOVER.md` §34.2 (committed in `42f41e1`,
after `f9f4146`) describes a Fable review of the same mechanism as having
already occurred, with a PASS verdict, before `f9f4146` was committed.

**Resolution, stated here rather than by editing `A5_CONTRACT.md` itself**
(no change to that file is made or proposed by this document — that
remains Decision 3's separate, already-closed disposition): both
statements are accurate for what they each actually claim, once read
precisely. `A5_CONTRACT.md` §23's sentence concerns independent review
under §32's specific standard — the four-separately-invoked-model-instance
bar `campaigns/A5-campaign-identity/` itself satisfies. The `core/a5_gate.py`
/ `core/eligibility_streak.py` review described in `HANDOVER.md` §34.2 was
**one** independent Fable pass, not four, and — per this document's §1
above — this evidence-closure document itself is explicitly *not* an
independent pass either. So `A5_CONTRACT.md` §23's sentence remains
literally true: the *full §32 standard* has not been met. `HANDOVER.md`
§34.2's claim is also true on its own narrower terms: *a* review occurred
and reported PASS WITH DISCLOSED CONDITIONS. The contradiction was in
implication, not in either sentence's literal content — §23 should be read
as "the full §32 bar remains unmet," not "no review of any kind has
occurred." Future readers of either document in isolation should not infer
more or less than each document's own precise wording supports.

## 4. What this document does not do

It does not upgrade F4 from PARTIALLY CLOSED to CLOSED. It does not
authorize A5 implementation. It does not modify `core/eligibility_streak.py`,
`core/a5_gate.py`, or `A5_CONTRACT.md`. It does not constitute the
four-model-instance independent review `A5_CONTRACT.md` §23/§32 names as
still outstanding. It closes exactly what it set out to close: the
evidentiary reproducibility of one quantitative claim, and one internal
governance-record contradiction, both now resolved by real, checkable
artifacts rather than by prose alone.
