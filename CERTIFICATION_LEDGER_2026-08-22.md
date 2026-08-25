# Certification Ledger — 2026-08-22

**Purpose:** doctrine §18 requires that "GREEN should be DERIVED from
evidence, not manually typed as truth." This ledger mechanically aggregates
what the 8 Gate 1 contracts (`C2-CODEEXEC-1.0.md` through
`C12A-VIDEO-1.0.md`) actually evidenced this session — it does not assert
any new claim, it summarizes and cross-checks what each contract's own
dimension table already states. Every row is traceable to a contract file
and section. This is not a certification decision — per doctrine §1, the
implementation agent may not self-certify; this ledger exists so a
Campaign Controller/human evaluator has one place to read the derived
status from, rather than 8 separate documents.

**Status of this document:** derived summary, first version. Not itself
authoritative — the 8 contract files remain the source of truth for any
individual dimension's evidence.

**Post-closure update:** the certification-evaluation step this ledger
deferred to a human/Campaign Controller has now been explicitly authorized
and performed — see `CERTIFICATION_EVALUATION_2026-08-22.md` for the actual
GREEN/BLOCKED/YELLOW/RED/DEFERRED determination per contract. This ledger's
own historical accounting (findings, mutation coverage, evidence levels)
is unchanged and remains the source of truth for the evidence; the
evaluation document is the decision made from it.

---

## 1. Per-contract derived status

| Contract | Evidence level (derived) | Open HUMAN_DECISION items | Open findings (non-blocking) | Mutation-tested? | Derived disposition |
|---|---|---|---|---|---|
| C2-CODEEXEC-1.0 | E3 (input guard: E4 after mutation testing) | F-C2-3 | none additional | Yes (input guard) — clean | **Not GREEN — BLOCKED on F-C2-3** |
| C3-PROJECTEXEC-1.0 | E3 | F-C2-3 (inherited via `run_python` step) | none additional | N/A (inherits C2/MissionRunner; MissionRunner itself is frozen, not mutated) | **Not GREEN — BLOCKED on F-C2-3** |
| C5-FS-1.0 | E4 | none | F-C5-2 (parked, non-blocking) | Yes (4 protections: `_confine()`, reserved-name filter, `max_file_bytes`, workdir/app_root separation) — 1 genuine gap found and closed (F-C5-4), 3 clean | **Not GREEN — no blocking decision, but E5 requires evaluator acceptance + dimension 14's other capabilities' analogues, and F-C5-2 remains open** |
| C6-RESEARCH-1.0 | E4 | none | F-C6-1 (frozen-boundary, non-blocking), F-C6-2 (SSRF, explicitly out of scope) | Yes (4 protections: size cap, wall-clock deadline, `TimeoutError` wrap, scheme check) — 1 genuine, security-relevant gap found and closed (F-C6-3), 3 clean | **Not GREEN — SSRF (F-C6-2) is a real, unaddressed, larger-scope gap; zero gate-sequence integration (F-C6-1)** |
| C9-SCHEDULING-1.0 | E4 for create/query/delete; **E0 for firing** | none | F-C9-1 (highest-severity open item — no clear ordinary-engineering fix), F-C9-2 (external dependency) | Yes (3 protections: past-time check, delete-failure distinction, malformed-time parsing) — 1 genuine test-hygiene gap found and closed (F-C9-3, including a real orphaned-OS-task incident, cleaned up), 2 clean | **BLOCKED (firing — external, root-caused, unchanged from prior sessions)** |
| C4-MESSAGING-1.0 | E4 for the pre-auth probe; **E0 for the product contract** (no send/receive exists) | none | F-C4-2 (non-blocking) | Yes (1 protection: login-surface detection) — clean | **BLOCKED (cleanest BLOCKED case — no ordinary defect hiding behind the label)** |
| C11A-IMAGE-1.0 | E4 | none | F-C11-3 (synthetic-only boundary, structural, not fixable as ordinary engineering) | Yes (2 protections: `max_pixels`, corrupt-file guard) — both clean | **Not GREEN — synthetic-only scope limit; C11B correctly unscored, BLOCKED (no backend)** |
| C12A-VIDEO-1.0 | E4 | none | F-C12-3 (single-object boundary, structural, not fixable as ordinary engineering) | Yes (2 protections: `max_frames`, `isOpened()` guard) — both clean | **Not GREEN — single-object scope limit; C12B correctly unscored, BLOCKED (no backend)** |

**Derived totals: 0/8 GREEN. 2/8 predominantly BLOCKED (C9's firing sub-claim dominates its classification; C4 overall). 6/8 "not GREEN, real evidence, real open gaps." 1/8 (C2, plus C3 by inheritance) blocked specifically on a HUMAN_DECISION_REQUIRED item.**

This is unchanged in shape from `SESSION_HANDOFF_2026-08-22.md`'s own honest ceiling assessment — what changed this session is the *evidence depth* underneath each classification, not the classification itself, consistent with the standing "no headline status upgrade without new evidence" rule (which this session's evidence would not justify upgrading anyway).

---

## 2. Mutation-testing coverage matrix (derived from all 8 contracts' dimension-14 rows)

| Module | Protection | Result | Contract |
|---|---|---|---|
| `local_dispatcher.py` | `_confine()` containment | **Gap found (F-C5-4), fixed** | C5 |
| `local_dispatcher.py` | Reserved-device-name filter | Clean | C5 |
| `local_dispatcher.py` | `max_file_bytes` (write + read) | Clean | C5 |
| `local_dispatcher.py` | `workdir`/`app_root` separation | Clean | C5 |
| `local_dispatcher.py` | `run_python` input guard | Clean | C2 |
| `research.py` | Response size cap | Clean | C6 |
| `research.py` | Wall-clock deadline | Clean | C6 |
| `research.py` | `TimeoutError` wrapping | Clean | C6 |
| `research.py` | Scheme check (`http`/`https` only) | **Gap found (F-C6-3, security-relevant), fixed** | C6 |
| `scheduling.py` | Past-time check | **Gap found (F-C9-3, real orphaned-OS-state incident), fixed** | C9 |
| `scheduling.py` | Delete-failure distinction | Clean | C9 |
| `scheduling.py` | Malformed-time parsing | Clean | C9 |
| `messaging_whatsapp.py` | Login-surface detection | Clean | C4 |
| `image_understanding.py` | `max_pixels` cap | Clean | C11A |
| `image_understanding.py` | Corrupt-file guard | Clean | C11A |
| `video_understanding.py` | `max_frames` cap | Clean | C12A |
| `video_understanding.py` | `isOpened()` guard | Clean | C12A |

**Original 17 mutations (fifth pass): 3 genuine gaps found, 14 clean.**

**Extended sixth pass, per the operator's explicit "continue autonomously" directive, added 9 more mutation rounds, all following the identical protocol (reproduce for real → fix → test → mutate to confirm the test now catches it → revert → confirm restoration):** `_bounded_string()`'s shared length cap (found F-C5-5's masking defect); `generate_document`'s 3 line-count/length checks (clean); the new `args`-is-Mapping guard across 6 actions (F-C2-4/F-C5-6); `scheduling.py`'s new `_require_str()` guard (F-C9-5); `research.py`'s new url-type guard (F-C6-4); `image_understanding.py`'s new path-type guard (F-C11-4); `messaging_whatsapp.py`'s new `screenshot_path` guard (F-C4-3); `local_dispatcher.py`'s new `list_dir` path-type guard (F-C5-7); `research.py`'s new timeout-positivity guard (F-C6-5).

**Combined: 26 mutation rounds this session. 10 genuine gaps found (38%), all fixed and re-verified against the same mutation (8 via mutation testing directly; F-C9-4 was found incidentally via a full-suite re-run, not a targeted mutation, but is included here since its fix followed the identical reproduce→fix→verify discipline). 16 clean. Every mutation was reverted immediately after observation; the full hermetic suite was re-confirmed clean after every round (final: 524 passed, 1 known pre-existing failure, zero regressions throughout).**

**Not mutation-tested, and why:** `core/mission_runner.py`'s fail-stop logic (frozen file, out of scope — C3's own composition-level behavior was instead verified via a new integration test, F-C3-1, without touching the frozen module itself); `scheduling.py`'s `task_exists()` return-code check (query-only, low stakes); `messaging_whatsapp.py`'s `_detect_login_surface()`'s exact string set (already mutation-tested as a whole — see fifth pass — individual substrings not separately isolated).

---

## 3. Findings ledger (all findings raised this session, derived from the 8 contracts' §Findings sections)

| ID | Contract | Severity | Status | One-line summary |
|---|---|---|---|---|
| F-C2-1 | C2 | Ordinary | FIXED | Missing negative tests for `run_python`'s `code` arg |
| F-C2-2 | C2 | Ordinary | FIXED | `run_python` timeout leaked raw `TimeoutExpired` |
| F-C2-3 | C2, C3 | **Architectural** | **HUMAN_DECISION_REQUIRED** | Should `run_python` be Tier 3? |
| F-C2-4 | C2, C5 (shared w/ F-C5-6) | Ordinary | FIXED | `args` non-Mapping leaked raw `AttributeError` (6 actions) |
| F-C3-1 | C3 | Ordinary (evidence gap) | FIXED | No test proved fail-stop for the actual #3 composition |
| F-C4-1 | C4 | Ordinary | FIXED | No error-wrapping in `messaging_whatsapp.py` at all |
| F-C4-2 | C4 | Ordinary (deferred) | Open, non-blocking | No resource cap on screenshot/browser-launch |
| F-C4-3 | C4 | **Silent-wrong-success (mutation-found)** | FIXED | `screenshot_path=None` silently "succeeded" with no file written |
| F-C5-1 | C5 | Evidence gap | FIXED | `move_file` overwrite behavior unpinned |
| F-C5-2 | C5 | Authorization question | Open, non-blocking, parked | Is `move_file` genuinely Tier 1? |
| F-C5-3 | C5 | Ordinary | FIXED | No size cap on `write_file`/`read_file` I/O |
| F-C5-4 | C5 | **Test-quality (mutation-found)** | FIXED | 2 escape tests passed incidentally, not via real containment |
| F-C5-5 | C5 | **Test-quality (mutation-found)** | FIXED | 6 memory-action test cases masked by unrelated namespace-mismatch |
| F-C5-6 | C5 (shared w/ F-C2-4) | Ordinary | FIXED | Same as F-C2-4, for the 5 filesystem actions |
| F-C5-7 | C5 | Ordinary | FIXED | `list_dir` alone skipped the path-type check the other 5 actions had |
| F-C6-1 | C6 | Structural (frozen boundary) | Open, non-blocking | Never wired into `MissionRunner` |
| F-C6-2 | C6 | Security (explicitly out of scope) | Open, non-blocking | No SSRF protection |
| F-C6-3 | C6 | **Security (mutation-found)** | FIXED | Scheme check's own test didn't prove local-file-disclosure prevention on Windows |
| F-C6-4 | C6 | Ordinary | FIXED | Non-str `url` leaked raw `AttributeError` |
| F-C6-5 | C6 | Ordinary | FIXED | Negative `timeout` leaked raw `ValueError` |
| F-C9-1 | C9 | Architectural/policy | Open, non-blocking | No content validation on scheduled `command`, combined with the ungated-firing fact |
| F-C9-2 | C9 | External dependency | Open, non-blocking | Trigger firing unverified (root-caused) |
| F-C9-3 | C9 | **Test-hygiene (mutation-found)** | FIXED | Past-time test left a real orphaned OS task on failure |
| F-C9-4 | C9 | Test-flakiness (pre-existing, found incidentally) | FIXED | Midnight-crossing `_future_hhmm()` caused real, wall-clock-dependent failures |
| F-C9-5 | C9 | Ordinary | FIXED | Non-str `task_name`/`command` leaked raw `TypeError` |
| F-C11-1 | C11A | Ordinary | FIXED | No dedicated exception type / negative test |
| F-C11-2 | C11A | Ordinary | FIXED | No size cap on `find_regions()` |
| F-C11-3 | C11A | Structural | Open, non-blocking | Synthetic-only, exact-RGB-equality boundary |
| F-C11-4 | C11A | Ordinary | FIXED | Non-str `path` leaked raw `AttributeError` (video's analogue already handled correctly) |
| F-C12-1 | C12A | Ordinary | FIXED | No dedicated exception type / negative test |
| F-C12-2 | C12A | Ordinary | FIXED | No frame-count cap |
| F-C12-3 | C12A | Structural | Open, non-blocking | Single-object-only centroid method |

**31 distinct findings total (32 table rows; F-C2-4/F-C5-6 are the same underlying fix recorded under both affected contracts, so counted once). 22 FIXED this session (real code/test changes, all re-verified, most also mutation-tested). 1 HUMAN_DECISION_REQUIRED (isolated, untouched throughout). 8 open and non-blocking** (F-C4-2, F-C5-2, F-C6-1, F-C6-2, F-C9-1, F-C9-2, F-C11-3, F-C12-3 — each individually assessed and judged not to fit ordinary engineering: architectural, external-dependency, or explicitly-prior-scoped-out). Test count: 492 (session baseline) → **524** (32 new tests this session). Same 1 known pre-existing Windows failure throughout. Zero regressions at any checkpoint.
*(Corrected at closure: an earlier version of this line said "30 findings... 7 open," undercounting by one row — recount performed against the table above, not asserted.)*

---

## 4. What this ledger does NOT claim

- It does not claim any contract has reached E5/GREEN — derived total is
  0/8, matching every dimension table's own "not GREEN" conclusion.
- It does not resolve F-C2-3 or any other open finding — it aggregates,
  it does not adjudicate.
- It is not a substitute for reading the 8 underlying contracts — dimension-
  level detail, citations, and reasoning live there, not here.
- It does not claim mutation-testing coverage is exhaustive — 17 protections
  covered is thorough for this session's scope, not a claim that no other
  mutable protection exists anywhere in the 8 modules.

---

## 5. Evidence provenance

- **Code revision:** `HEAD=cb6261d` + uncommitted working tree (unchanged
  since session start except this session's real fixes, all previously
  itemized in `CAMPAIGN_STATE_2026-08-22.md`)
- **Environment:** Windows dev host, this session
- **Final hermetic suite state:** 524 passed, 1 known pre-existing failure
  (`test_symlink_escape_is_blocked`, Windows-only, unrelated), 1 skipped,
  3 deselected — confirmed after every mutation round, zero regressions
  throughout
- **Real-OS-state check:** `schtasks /query` confirmed zero orphaned tasks
  as of the end of this session (one real orphan was created and cleaned
  up mid-session during F-C9-3's discovery — see C9's contract §4/§5)
- **Note on this ledger's own freshness:** this document was written after
  the fifth pass and updated in place after the sixth — it reflects the
  session's final state as of the sixth pass. Any future session that adds
  more findings should update this ledger again rather than trust these
  exact counts indefinitely.
- **Timestamp:** 2026-08-22
