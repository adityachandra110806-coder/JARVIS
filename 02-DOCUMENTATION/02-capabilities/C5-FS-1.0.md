# Certification Contract C5-FS-1.0

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Capability:** #5 — Terminal / computer control (Tier-1 product list)
**Contract ID:** `C5-FS-1.0` — **FS = filesystem**, not the product name.
Per doctrine §6, "computer control" spans six breadth levels (filesystem,
terminal/process, application, browser, desktop, goal-directed). This
contract certifies **level 1 (filesystem) only.**
**Status:** DRAFT CONTRACT — not yet evaluated, not yet certified.
**Author/session:** Claude, 2026-08-22 (same session as `C2-CODEEXEC-1.0.md`,
`C3-PROJECTEXEC-1.0.md`).

---

## 0. What this contract is actually certifying

Five `LocalDispatcher` actions — `write_file`, `read_file`, `list_dir`,
`delete_file`, `move_file` — all realpath-confined to a fixed `workdir` via
`_confine()` (`capabilities/local_dispatcher.py:319-342`), dispatched
through the real `MissionRunner` gate sequence.

**Explicitly NOT covered, per doctrine §6's #5 breadth ladder:**
- **Terminal/process control** — no shell/process-spawning action exists in
  this allowlist beyond `run_python` (covered separately by
  `C2-CODEEXEC-1.0.md`, not a "terminal" primitive in the ordinary sense —
  it runs one fixed interpreter, not arbitrary commands).
- **Application interaction** — none.
- **Browser interaction** — none (WhatsApp/#4's Playwright automation is a
  wholly separate, unrelated mechanism per `SESSION_HANDOFF_2026-08-22.md`
  §8 — not to be conflated with this contract).
- **Desktop interaction** — none.
- **Goal-directed computer operation** — none; every action here is a
  single bounded primitive, not a goal decomposed into steps by the system
  itself.

**Precise contract name:** *bounded, realpath-confined file operations
within one fixed directory, executed through the real safety-gate
sequence.* Not "computer control."

## 1. Interface, as implemented

```
write_file  {path, content}      -> {written, path, bytes}
read_file   {path}               -> {content, path}      (content excerpted, 4096 chars)
list_dir    {path="."}           -> {entries}             (sorted)
delete_file {path}               -> {deleted, path}
move_file   {src, dst}           -> {moved, src, dst}     (os.replace; overwrites dst)
```

All five raise `LocalDispatchError` on: path resolves outside `workdir`
(`_confine()`, realpath-based, fail-closed), a Windows reserved device name
component (platform-guarded, `os.name == "nt"` only), or any underlying
`OSError` (wrapped uniformly since the F-06 fix,
`CAMPAIGN_REPORT_SESSION_2026-08-22.md` item 2).

## 2. Dimension-by-dimension evaluation

| # | Dimension | Requirement | Evidence | Level | Citation | Gap |
|---|---|---|---|---|---|---|
| 1 | Contract | Precise, bounded scope | This document | — | this file | First written this session |
| 2 | Real execution | Real file operations via real `MissionRunner` dispatch | `demo_terminal_control` (write/list/move) + `demo_delete_is_correctly_gated_as_tier_3` (delete, correctly refused unattended, file verified untouched afterward) | E3 (Windows, advisory H0) | `demo_harness.py:191-266` | Same environment caveat as C2/C3: `capabilities/` never deployed to the hardened Linux host for *this specific demo* — but unlike C2/C3, the core containment mechanism (`_confine()`) **has** direct real symlink-escape evidence on Linux (below) |
| 3 | Negative testing | Refuses escapes, malformed input, nonexistent targets | Extensive: `test_path_escape_is_refused`, `test_absolute_path_outside_workdir_is_refused`, `test_delete_file_path_escape_is_refused`, `test_move_file_src_escape_is_refused`, `test_move_file_dst_escape_is_refused`, `test_delete_nonexistent_file_raises_localdispatcherror`, `test_move_file_nonexistent_src_raises`, `test_crafted_nonexistent_path_raises_localdispatcherror_not_raw_oserror`, `test_write_file_to_nonexistent_deep_path_wraps_oserror`, reserved-device-name tests (write/read, substring-false-positive check), extended-length-path tests | E3 | `test_local_dispatcher.py` (per-test citations above) | Strong — one of this campaign's best-covered dimensions for any capability |
| 4 | Adversarial testing | Independent reviewer attempted to break containment | Fable: extensive escape-vector construction, all held (`FABLE_REVIEW_SESSION_2026-08-22.md`). Council: found and got fixed the reserved-device-name platform-guard gap and the `\\?\`-prefix false-positive-refusal bug (both real correctness bugs, safe direction, now fixed). **Real symlink-escape attack constructed on the hardened Linux host** — a symlink inside `workdir` pointing at a real secret file outside it; both read and write attempts correctly refused, secret confirmed untouched (`test_symlink_inside_workdir_pointing_outside_is_not_followed`, first-ever test of this property on any platform, since Windows lacks the privilege) | E4 | `CAMPAIGN_REPORT_SESSION_2026-08-22.md` §E; `test_local_dispatcher.py:100` | This is the strongest adversarial evidence of any capability contract written so far this campaign |
| 5 | Failure handling | Defined behavior for partial/complete failure | Uniform `LocalDispatchError` wrapping for all `OSError`s across all five actions (F-06 fix); `move_file`'s `dst` escape leaves `src` provably intact (`test_move_file_dst_escape_is_refused` asserts the source file is unchanged after a refused move — no partial move) | E3 | `local_dispatcher.py:459-521`; `test_local_dispatcher.py:341-348` | Good — partial-failure atomicity for `move_file` specifically demonstrated, not just assumed |
| 6 | Recovery | Resume/retry/reconcile/compensate/abort | Inherited `IdempotencyLedger` (frozen), not independently exercised against a crash mid-`write_file` (e.g., process dies after `open()` but before `close()` — is the ledger state consistent with a possibly-truncated file?) | E1 | `core/idempotency.py` | Real, untested gap — same class as C3 dimension 6, not yet demonstrated for this capability's specific failure shape |
| 7 | Replay/duplicate semantics | Explicit semantic per operation | **`write_file` re-run with the same path**: silently overwrites (expected, "write" semantics, not separately tested but consistent with the action's own name). **`move_file` to an existing destination**: silently overwrites, cross-platform (`os.replace()`), **newly pinned this session** (`test_move_file_silently_overwrites_existing_destination`, F-C5-1 below — was true before, untested before). **`delete_file` re-run on an already-deleted path**: raises `LocalDispatchError` (`test_delete_nonexistent_file_raises_localdispatcherror`) — correctly "reject duplicate," not silent no-op | E2 | `test_local_dispatcher.py` (cited per-action above) | `write_file`'s own overwrite-of-existing-content path has no dedicated named test (only inferred from `write_then_read_roundtrip`'s general behavior) — minor, lower priority than the `move_file` gap now closed |
| 8 | State | Owner of persisted state | None capability-local; the filesystem itself is the state, owned by the OS, not tracked by this module | E2 | — | Matches doctrine's required ownership clarity |
| 9 | Authorization | Step-level tier matches genuine risk | `write_file`/`read_file`/`list_dir`/`move_file` at Tier 1 (bounded, confined, and — per dimension 5 — `move_file`'s partial-failure case is provably atomic). **`delete_file` correctly declared Tier 3** and demonstrated `DENIED` without an approver, file verified untouched (`demo_delete_is_correctly_gated_as_tier_3`) — this is the corrected case from last session's Council finding, re-confirmed intact this session, not reopened | E4 | `demo_harness.py:230-266`; `test_write_file_silently_overwrites_existing_file_same_as_move_file` | **F-C5-2 RESOLVED: `move_file`'s Tier 1 declaration confirmed correct.** Its silent-overwrite risk is proven identical in kind to `write_file`'s uncontested Tier-1 overwrite risk. The factual, engineering-level distinction from `run_python` (unconfined, escapes `_confine()` entirely) vs. `move_file` (fully confined on both `src` and `dst`) is real and does not apply here — but `run_python`'s own Tier classification is **F-C2-3, HUMAN_DECISION_REQUIRED, not resolved** (see `C2-CODEEXEC-1.0.md`); this row does not depend on and does not assert how F-C2-3 is ultimately decided. |
| 10 | Audit | Complete, tamper-evident record | `AuditLog` (frozen), unmodified, records all five actions' phases including the Tier-3 delete denial | E3 | `core/audit_log.py`; `demo_harness.py:250-256` | Same bound as C2/C3: captures declarations/outcomes, not a filesystem-level access trace |
| 11 | Observability | Can actual behavior be established after the fact | Each action returns enough to verify its own effect (`written`/`bytes`, `deleted`, `moved` + resolved `src`/`dst`, `entries` list) and the demo independently re-lists the directory to confirm the Tier-3 delete never happened | E3 | `demo_harness.py:258-265` | Good — this capability's observability is checked, not merely asserted (the demo re-queries state rather than trusting the denial response alone) |
| 12 | Resource/boundary | Limits on size/count/concurrency | **F-C5-3 CLOSED this session:** `write_file`/`read_file` are now bounded by a real `max_file_bytes` cap (default 50 MB), checked before the write, and via `os.path.getsize()` before the read (not after pulling the file into memory) — real, tested, configurable at construction | E3 | `local_dispatcher.py` (`max_file_bytes` field + both checks); `test_local_dispatcher.py` (2 new boundary tests + 1 within-bound success test) | No concurrency limit still exists (nothing prevents many simultaneous calls) — narrower remaining gap, not previously distinguished from the now-closed size question |
| 13 | Independent verification | External check beyond self-report | Council's own reproduction of the reserved-device-name and extended-path bugs; the hardened-Linux symlink test is itself independent (constructed and run by a different session/environment than the original implementation) | E3–E4 | `COUNCIL_REVIEW_2026-08-22.md`; `CAMPAIGN_REPORT_SESSION_2026-08-22.md` §E | Strong for containment; weaker for the ordinary happy-path claims (no external tool cross-checked file contents beyond the module's own read-back) |
| 14 | Mutation testing | Removing `_confine()` breaks the containment tests | **Also formally tested this session: the `workdir`/`app_root` separation check** (`__post_init__`), mutated to a no-op — both `test_rejects_workdir_equal_to_app_root` and `test_rejects_workdir_containing_app_root` correctly failed. Clean, no gap. **Also formally tested this session: `max_file_bytes` (F-C5-3's protection)**, both enforcement points (`write_file`'s pre-write check, `read_file`'s pre-read `os.path.getsize()` check) mutated to no-ops simultaneously — both size-boundary tests correctly failed, the within-bound success test correctly unaffected. Clean, no gap. Reverted; suite re-run clean. **Also formally tested this session: the reserved-device-name filter** (`_reject_reserved_windows_device_name`), mutated to a no-op — all 8 parametrized `test_write_file_rejects_reserved_windows_device_name` cases plus `test_read_file_rejects_reserved_windows_device_name` correctly failed, `test_reserved_name_check_does_not_false_positive_on_substring` correctly unaffected. Clean, no gap. Reverted; suite re-run clean. **F-C5-4 CLOSED this session: `_confine()` formally performed, for real.** `_confine()`'s containment `if` was mutated to `if False and ...` (a genuine no-op), the full `test_local_dispatcher.py` suite re-run, mutation reverted, suite re-run again to confirm restoration. **First pass: only 4 of 6 nominal "escape" tests correctly failed** — `test_path_escape_is_refused` and `test_delete_file_path_escape_is_refused` kept passing even with containment fully disabled, because both targeted a *nonexistent* path outside `workdir`, so the read/delete failed with an unrelated `FileNotFoundError`-wrapped `LocalDispatchError`, not a containment refusal — a real, previously-undetected test-quality gap, only visible by actually mutating the code, not by reading it. **Fixed**: both tests rewritten to target a real file outside `workdir` (matching the pattern every other escape test already used). **Second pass, after the fix: all 6 correctly failed** against the same mutation. Mutation reverted; full hermetic suite re-run clean (508 passed, same 1 known pre-existing failure, zero regressions) | E4 | `capabilities/local_dispatcher.py` (`_confine()`, unchanged after revert); `test_local_dispatcher.py` (`test_path_escape_is_refused`, `test_delete_file_path_escape_is_refused`, rewritten) | Closed for `_confine()`. Not yet run for any other capability's protections (e.g. `research.py`'s size/timeout caps, `scheduling.py`'s past-time check) — candidate for a future session |
| 15 | Evidence provenance | Contract ID/version, code revision, environment, timestamps | §3 below | E2 | this file | — |
| 16 | Certification freshness | Prior evidence validity after code changes | `local_dispatcher.py` is in this session's uncommitted diff (F-C2-2's `run_python`-only change; the five filesystem actions themselves were not touched this session beyond the new pinning test) | E2 | `git diff` | — |

## 3. Evidence provenance

- **Contract ID/version:** `C5-FS-1.0` (first version)
- **Code revision:** `HEAD=cb6261d` + uncommitted working tree
- **Environment:** Windows dev host, advisory H0, this session, plus the
  hardened-Linux symlink-escape evidence from the prior session (§E,
  independently re-cited here, not re-run this session)
- **Test suite:** hermetic run after this session's additions (F-C2-1 ×3,
  F-C2-2 ×1, F-C5-1 ×1, F-C5-3 ×3, plus F-C3/C4/C11/C12 fixes elsewhere =
  12 new tests total this session): **504 passed**, 1 known pre-existing
  failure, 1 skipped, 3 deselected, zero regressions
- **Timestamp:** 2026-08-22

## 4. Findings

- **F-C5-7 — FIXED this session, found by direct reproduction while
  auditing all six file-based actions for the same class of asymmetry as
  F-C5-6.** `list_dir` was the one action among the six that didn't
  validate `path`'s type before calling `_confine()` — `write_file`,
  `read_file`, `delete_file`, and `move_file` all already did. A non-str
  `path` (e.g. `123`) let a raw `AttributeError`
  (`'int' object has no attribute 'replace'`) leak from
  `_reject_reserved_windows_device_name()`'s string handling inside
  `_confine()`. Fixed: added the same `isinstance` check the other five
  actions already had; added `test_list_dir_rejects_non_str_path`;
  mutation-tested (disabled, confirmed the raw `AttributeError` leaks,
  reverted, confirmed restoration).
- **F-C5-6 — FIXED this session, found while extending mutation-testing
  coverage (shared finding with `C2-CODEEXEC-1.0`'s F-C2-4).**
  `write_file`/`read_file`/`list_dir`/`delete_file`/`move_file` (all five
  of C5's own actions) read `args.get(...)` directly rather than through
  `_action_args()`'s Mapping check — a non-Mapping `args` let a raw
  `AttributeError` leak instead of `LocalDispatchError`. Direct
  reproduction confirmed this via a standalone probe
  (`write_file` with `args=["not","a","dict"]` → real `AttributeError:
  'list' object has no attribute 'get'`). Fixed with a single check
  covering all six actions (`run_python` included, C2's scope) uniformly;
  added `test_non_mapping_args_raises_localdispatcherror_not_raw_attributeerror`
  (parametrized across all six); mutation-tested (disabled, all 6 correctly
  failed, reverted, confirmed restoration). Full hermetic suite: 514
  passed (+6 from this fix), same 1 known pre-existing failure, zero
  regressions.
- **F-C5-5 — FIXED this session, found by real mutation testing.
  Scope note: this finding is about `memory_write`/`memory_read`/
  `generate_document`, which are `LocalDispatcher` actions but are NOT
  part of C5-FS-1.0's declared five-action scope (§0/§1) — they belong to
  capabilities #8 (persistent memory) and #10 (document generation),
  outside Gate 1's original 8-capability target list, and have no contract
  of their own. Recorded here anyway because the fix landed in this same
  shared module during this contract's own mutation-testing pass, and
  leaving a real, verified defect undocumented purely on a scope
  technicality would be worse than a clearly-flagged cross-scope note.**
  Mutation-testing `_bounded_string()`'s length cap (shared by all three
  actions' fields) revealed that 6 of the 12 parametrized cases in
  `test_memory_actions_reject_malformed_or_oversized_input` never actually
  tested what they claimed to: they all used `"namespace": "n"`, which
  never matches the `dispatcher` fixture's bound `memory_namespace=
  "mission-a"` — so every one of them (oversized key, oversized value,
  missing value, non-str value, etc.) was being caught by the unrelated
  "construction-bound scope" mismatch check before ever reaching the
  field actually under test. Confirmed by direct reproduction: disabling
  the length check entirely did not make any of the 6 affected cases fail.
  Fixed: those 6 cases now use `"namespace": "mission-a"` (the real bound
  value), so the field genuinely under test is what gets exercised.
  Re-verified against the same mutation: now 2 of the 6 (the two oversized-
  length cases) correctly fail; the other 4 (missing/non-str field checks,
  never mutated) correctly still pass. Separately, `generate_document`'s
  three line-count/line-length/total-length checks were also mutation-
  tested (simultaneously, one probe) and found clean — no masking issue
  there, all three parametrized cases correctly isolated.
- **F-C5-4 — FIXED this session, the most valuable finding of this
  contract.** Real mutation testing (dimension 14) found that
  `test_path_escape_is_refused` and `test_delete_file_path_escape_is_refused`
  did not actually prove containment — both passed even with `_confine()`'s
  check fully disabled, because they targeted nonexistent paths and were
  incidentally caught by unrelated file-not-found error wrapping. This is
  exactly the class of thing dimension 14 exists to catch and that reading
  the test code alone would not reveal (both tests *look* like real
  escape-attempt tests). Fixed by targeting real files, matching every
  other escape test in the suite; re-verified against the same mutation
  afterward, now correctly failing.
- **F-C5-1 (evidence gap — CLOSED this session):** `move_file` to an
  existing destination silently overwrites it, cross-platform, via
  `os.replace()`. This was always the real behavior; it had never been
  pinned as a named test. Fixed:
  `test_move_file_silently_overwrites_existing_destination` added
  (`capabilities/tests/test_local_dispatcher.py`).
- **F-C5-2 (RESOLVED, 2026-08-23, TRUTH-FIRST CERTIFICATION CAMPAIGN):**
  does `move_file`'s Tier 1 declaration remain correct given F-C5-1's
  demonstrated silent-overwrite behavior? **Resolved: yes, Tier 1 remains
  correct.** Reasoning, not convenience: `write_file` — uncontested at
  `risk_tier: 1`, no finding ever raised against it — has the *identical*
  silent, irreversible-overwrite characteristic (`open(target, "w")`
  unconditionally truncates any existing file at `path`; proven by the new
  `test_write_file_silently_overwrites_existing_file_same_as_move_file`,
  `capabilities/tests/test_local_dispatcher.py`). Applying a different
  standard to `move_file` for the same risk shape `write_file` already
  carries at Tier 1 would be inconsistent, not risk-derived. The
  categorical, factual difference from `run_python` is that `run_python`
  is not bounded by `_confine()` at all and can escape `workdir`/`app_root`
  entirely — `move_file` remains fully `_confine()`-bounded on both `src`
  and `dst` (dimension 2/5 evidence, unchanged), and its overwrite risk is
  content-relocation, not the unconfined-arbitrary-process risk `run_python`
  carries. **This engineering distinction is independent of what Tier
  `run_python` itself is ultimately assigned — F-C2-3 remains
  HUMAN_DECISION_REQUIRED (`C2-CODEEXEC-1.0.md`), not resolved, and this
  finding does not rely on or assert a particular outcome for it.** This is
  a genuine application of a consistent standard, not a decision made to
  ease certification — the
  parity test above is the falsifiable evidence for it, not an assertion.
- **F-C5-3 — FIXED this session.** The 4096-char excerpt cap bounded only
  the *returned response*, not the underlying file operation itself.
  Closed: `LocalDispatcher.max_file_bytes` (default 50 MB) now bounds both
  `write_file` (checked before the write) and `read_file` (checked via
  `os.path.getsize()` before the read, avoiding pulling an oversized file
  into memory at all — same reasoning as `research.py`'s mid-read cap).

## 5. Proposed classification (PROPOSAL ONLY)

- **Filesystem-level bounded operations:** evidence supports approximately
  **E4** — the strongest of the eight Gate 1 contracts by a clear margin
  (real adversarial + independent Linux symlink verification + atomicity
  proof for the one destructive action + a real size boundary [F-C5-3] +
  real, executed mutation testing that found and fixed a genuine
  test-quality gap [F-C5-4] + F-C5-2 now resolved with falsifiable parity
  evidence, 2026-08-23). No open HUMAN_DECISION_REQUIRED or unresolved
  authorization question remains for this contract. Whether this qualifies
  for E5/GREEN is a certification-evaluation determination, deliberately
  not made in this document (doctrine §1).
- **Broader "computer control" (terminal/application/browser/desktop/goal-
  directed):** zero evidence; correctly out of scope entirely, not scored.
- **Recommended terminal disposition today:** candidate for GREEN,
  pending the campaign's final evaluation pass — the strongest-evidenced
  of the eight contracts with its last open authorization question now
  resolved. Not self-certified here (doctrine §1); reserved for the
  evaluation step after all in-scope engineering for this wave completes.
- **Integration/autonomy status:** unchanged — zero production callers,
  autonomy-ineligible.

## 6. Next steps (not authorized by this document)

1. Wave 1 (`C2`, `C3`, `C5`) contracts are now all written. Per campaign
   order, the next step is either (a) resolve F-C2-3 with the operator, or
   (b) proceed to Wave 2 (`C6`, `C9`, `C4`) contract-writing, which does not
   depend on F-C2-3's resolution.
2. If directed: formal mutation testing for `_confine()` (dimension 14);
   an I/O size cap for `write_file`/`read_file` (F-C5-3); `write_file`
   overwrite-of-existing-content pinning test (dimension 7 minor gap).
