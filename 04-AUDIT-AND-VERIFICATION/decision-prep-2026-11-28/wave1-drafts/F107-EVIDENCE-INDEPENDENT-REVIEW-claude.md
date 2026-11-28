# Independent review by a Claude agent (Codex out of credits) of R-f107-evidence-verify-r1's scope

Reviewer: a fresh Claude agent, read-only, that did not produce the evidence. Date 2026-11-28. Brief: `followups\codex-2026-11\QUEUE\R-f107-evidence-verify-r1.BRIEF.md`. Ruling checked against: `COUNCIL-batchD-javed-review-inputs-r1\RESULT.md` B3-a / B3-b. Material: `D:\jarvis-work\f107-evidence\` (bundle `JAVED-F107-BUNDLE-87aaf21`, scratch trees `patched` / `unpatched`, input tars). Repo `C:\Users\DELL\Downloads\jarvis-h0` at `87aaf21` (HEAD = `87aaf210d8...`), read only. I did not re-run the test suites. I re-read the raw outputs and recomputed every hash myself.

What I did:
- Ran Get-FileHash on all 28 bundle files and all input tars.
- Ran `git hash-object --no-filters` on all 413 files of both scratch trees and compared each with `git ls-tree -r 87aaf21`.
- Regenerated `git -c core.autocrlf=false archive 87aaf21` in my scratchpad, hashed it and deleted it.
- Read the patched `_append`, the race test, the MissionRunner paths and the census.
- Searched the unpatched tree for callers myself: `AuditLog`, `audit_log`, `.audit`, `Runtime(`, `MissionRunner(`, `run_one_step`, `supervise`, and the AuditLog method names.

## 1. Patch identity, applicability, pre-image

- CONFIRMED: the patch is the right one and the scratch trees match the claims.
  - The SHA-256 of `02-patch/F-107-D1-PROPOSED.patch` is `f0942f4c8de7c74488c2675a20bac8aee776fce925163b088eb8316b499a5167`. The archived `2/F-107-D1-PROPOSED.patch` (100810 bundle) and `D:\jarvis-work\f107-evidence\F-107-D1-PROPOSED.patch` have the same hash. `test_f107_writer_order.py` is `1f0a06f9...58d5`, which is identical to the archived `2/` copy.
- CONFIRMED: the unpatched tree equals the committed bytes at `87aaf21`.
  - All 413 tracked files are present, 0 blob mismatches, 0 extra files (`.git` excluded).
  - `src.tar` = `linux-unpatched-input.tar` = `8ec5ad62...9d0b`. My own fresh `git -c core.autocrlf=false archive 87aaf21` produced the same SHA-256, byte for byte.
  - `audit_log.py` is blob `47c1c4d`, sha `ddef2847...a200`, 29,379 bytes.
- CONFIRMED: the patched tree differs from `87aaf21` in exactly two places.
  - The only differences are `01-CORE-ENGINE/core/audit_log.py` (blob `d44ec00`, sha `c75d9a72...520f`) and the added `01-CORE-ENGINE/tests/test_f107_writer_order.py` (blob `d097693`). Both blob ids match the patch's `index` lines (`APPLIED-DIFF-scratch.diff:2,157`).
  - `linux-patched-input.tar` (`5d92bd09...2581`) holds 414 files: the 413 from `src.tar` plus the test file. Its `audit_log.py` and test file have the patched hashes.
  - In the scratch git, `git diff --stat fb36967 1788235` shows 2 files, +353/-7.
- NIT: SUMMARY leaves out a second commit in the patched scratch git. `04-evidence-b3a/SUMMARY.md:18` says the patched tree got `git init` plus a baseline commit. The scratch repo also has a second commit, `1788235 patched` (14:50:58 +0530), and its working tree is clean. This is harmless, but it is not disclosed. The `--cached` diff method stated in MANIFEST.md:15 still matches the bytes.

## 2. Counts and the 32 extra tests

- CONFIRMED: the raw outputs support the stated counts.
  - Windows unpatched: 1666 passed, 14 skipped, 21 deselected, exit 0 (`windows/win-unpatched.txt`, summary line).
  - Windows patched: 1698 / 14 / 21, exit 0.
  - Linux unpatched: 1661 / 19 / 21, exit 0.
  - Linux patched: 1 failed, 1692 passed, 19 / 21, exit 1 (`linux/linux-patched.txt`).
  - Collected totals are 1680 vs 1712 on Windows and 1680 vs 1712 on Linux: +32 on both.
  - The skip lists are identical between the unpatched and patched runs on each platform.
  - Each writer-order run collected 32 items and passed 32/32: 3 runs per platform, exit 0.
  - The interpreter trace is identical apart from the label/cwd header: CRITICAL 0, HIGH 10, total 15, exit 0.
- NIT: the per-test listing is missing. The writer-order commands pass `-q -v` together (`windows/run-win.ps1`, `linux/run-linux.sh`). The two cancel out, so the outputs do not list test names. The claim that "the 32 extra tests are the writer-order tests" therefore rests on matching counts (+32 overall and 32 collected in the file alone), not on a per-test listing. That is adequate, but weaker than a `--collect-only` diff.
- NIT: the bundle has no Windows race-rerun script. Only its command line is echoed in `windows/win-race-rerun-*.txt:2`. Linux has `rerun-race.sh`.
- NIT: the interpreter trace was run only on Windows. SUMMARY does not say this.
- NIT: an unrelated race test reported fail-closed rejections. In the patched Linux run, the unrelated test `test_randomized_temp_name_polling_race...` printed "23/25 wins, 2/25 fail-closed rejections" (`linux/linux-patched.txt`, line 2 of the output). The test passed, and this is the known F-087/F-112 behaviour. SUMMARY does not mention it.

## 3. The Linux-only failure `test_distinct_recoveries_racing_for_global_budget_dispatch_only_one`

- CONFIRMED: this looks like pre-existing flakiness. The patch's code path cannot produce this failure signature.
  - **Signature:** `[BLOCKED, BLOCKED]`, assert 0 == 1 at `tests/test_mission_runner.py:2157`. The same signature reproduces without the patch: `linux/linux-race-rerun-unpatched.txt` run 8 (1 of 20). The patched reruns also fail 1 of 20, and Windows passes 10 of 10 on both trees.
  - **No audit write before the reserve.** The test runs a Tier-2 pre-authorized recovery at ACT_AND_REPORT, so no approval is requested. The steps before `reserve_recovery` (`core/mission_runner.py:974-1307`) write no audit row on the success path.
  - **The winner's audit writes happen too late to give BLOCKED.** They run after `ledger.claim()`, with `state["intent_recorded"]=True` (`mission_runner.py:1378-1387`). A failure in the patched `_append` at that point yields ESCALATED (`:904-921`), not BLOCKED.
  - **Where BLOCKED does come from:** `reserve_recovery` returning a non-AUTO verdict (`:1311-1317`), or a non-audit exception before the intent is recorded, such as `reserve_recovery`/CAS or `ledger.claim()` on the shared idempotency ledger (`:1306-1341` leading to `:922-930`).
  - **Separate stores.** The budget CAS (`persistent_recovery_authorizer.py:216-245`) uses the separate `global-budget.db`, not the audit DB.
  - **The patch could only shift timing.** It holds `BEGIN IMMEDIATE` across the witness fsync (patched `audit_log.py:473-535`), but only on the audit DB.
- SUSPECTED: the failure cause was never captured, and the sample is small.
  - The BLOCKED `reason` was not recorded, so the exact cause is unproven.
  - 1 in 20 in each tree cannot rule out a rate change. SUMMARY says this itself (`SUMMARY.md:48`).
  - Recommend: capture `outcome.reason` and run at least 100 iterations per tree before any reopening.
  - I found no finding registered for this test: FINDINGS.md has none, and F-112 is a different test. Registering it as a known Linux flake would help.

## 4. Caller census completeness and classification

- CONFIRMED: the core of the census is correct.
  - The 7 MissionRunner writer sites are at `mission_runner.py:1379, 1382, 1461, 1482, 1713, 1767, 1794`.
  - The 3 verify sites are at `bootstrap.py:91`, `bootstrap.py:187` and `f108_launcher.py:101`.
  - The production read site is `f108_launcher.py:103`.
  - The 2 direct constructors are `bootstrap.py:75` and `f108_launcher.py:99`.
  - The `Runtime()` builders are at `bootstrap.py:168`, `route_entrypoint.py:479`, `f108_supervision.py:206`, `reconciliation_sweep.py:183` and `demo_harness.py:72`.
  - The error-handling descriptions match the source: `run_step` 898-930, the inner `except BaseException` at 1388, and `verify_chain` converting `OSError`/`sqlite3.Error` at `audit_log.py:575-577`.
- CONFIRMED (observation 1): no caller reads `AuditWriteError.admission_hold`, `.stage` or `.outcome`. `AuditWriteError` appears only in the patched `audit_log.py`. Nothing in production or the harnesses references these attributes.
- CONFIRMED (observation 2): `f108_launcher.reconcile_terminal` leaves `RuntimeError` out of its exception tuple. The tuple at `core/f108_launcher.py:109` is `(OSError, ValueError, KeyError, sqlite3.Error, TypeError)`, with no `RuntimeError`. The census correctly calls this latent: `_verify_chain_locked` converts its own RuntimeError (`audit_log.py:638-639`), and the patch adds none on the verify/read paths.
- CONFIRMED: **the census leaves out two indirect production callers and miscounts module reach.** The brief requires every direct and indirect caller.
  - **`core/continuous_cycle.py`** (the A5 §6 driver) is not listed.
    - It calls `rt.preflight()` at `:280`, which runs `Runtime.audit.verify_chain()`. This is a verify path.
    - It reaches the MissionRunner writers through `supervise(payload, rt)` at `:439`, then `f108_worker` and `run_one_step`.
    - It is the module that consumes the worker's `"uncertain"` result (`:441-449`, `WITHHELD_AT_EXECUTE_RECHECK`). That handling is directly relevant to brief question 4 and B21-4(d): it stops the loop but sets no persistent hold.
  - **`core/f108_worker.py`** (calls `run_one_step` at `:79`) is cited only for its exception mapping. It is not counted among the "9 distinct non-test modules".
  - **The harness writer reach is not classified.** `capabilities/demo_harness.py:122` and `capabilities/memory_documents_integration_harness.py:97, 142` construct `MissionRunner`, so they reach the writer paths. The census summary (`CALLER-CENSUS-87aaf21.md:21`) describes the harnesses only as "verify, raw read, close". The harness verify call at `memory_documents_integration_harness.py:150` is also missing from the verify table.
  - None of these omissions changes the two observations or the writer-site list. They do make the "complete census" claim, and the count of 9 modules, incorrect. The correct figure is 11 modules counting `continuous_cycle.py` and `f108_worker.py`.
- NIT: one exception stage name is wrong. `CALLER-CENSUS-87aaf21.md:42` lists `checkpoint-tail` as an `AuditWriteError` stage. The patch uses `"witness-tail"` (`APPLIED-DIFF-scratch.diff:44`).
- NIT: a new patch behaviour is not noted. The census does not mention that the patched `_validate_append_fields` rejects a `bool`/`IntEnum` `risk_tier` (`type(tier) is not int`, diff:64-67). Current callers are unaffected, because `_risk_tier` returns `int(...)` (`mission_runner.py:1807`). Still, a reviewer should know this is a new, stricter behaviour.

## 5. Bundle integrity and exclusions

- CONFIRMED: the bundle verifies.
  - All 29 `SHA256SUMS` entries (28 files plus MANIFEST.md) verify. The only unlisted file is `SHA256SUMS` itself, as stated.
  - Each MANIFEST row hash and size matches.
  - Every copied target file in `01-target-87aaf21/` has the `87aaf21` blob id.
  - The committed-byte hashes for the referenced `bootstrap.py`, `route_entrypoint.py`, `mission_runner.py` and the 5 changed tests are correct (`MANIFEST.md:48-55`, `COVER-BRIEF.md:74-76`).
- CONFIRMED: the excluded items are absent.
  - There is no `CLAUDE.md`, no `.db`, no witness or checkpoint file, and no credentials.
  - A regex scan for key, token and private-key patterns found nothing.
  - The original 100810 archive still verifies (36 entries, 0 bad; SHA256SUMS `e5dbc588...`, MANIFEST `21e76bc1...`, as stated) and was not copied in.

## 6. Cover-brief corrections

- CONFIRMED: the corrections to the archived brief are correct.
  - **Patch digest.** The archived brief (`8/16-D1-EXTERNAL-SECURITY-REVIEW-BRIEF.md:12`, its §3) gives `f0942f4c8de74488...`. That is the true digest with `7c` dropped.
  - **Bundle reference.** §9 (`:50`) names the "32-file" `...-080817` bundle. That directory does hold 32 files plus SHA256SUMS. The delivered bundle is the 38-file `...-100810`.
  - **Evidence paths.** §2 (`:9`) cites `noncodex-evidence-2026-10-08/` paths, and §9 says the full suite is "in progress".
  - **Blob history.** The archived brief says the blob is "unchanged since `f1a9781`" (`:39`); the cover brief updates this accurately to the `b409d6d` rename.
- CONFIRMED: the target-OS proof plan hash in the cover brief is correct. `3a01ff29...1deb` equals the archived `2/TARGET-OS-PROOF-PLAN.md`.

## Conclusion

Items 1, 2, 3, 5 and 6 are verified. The integrity, applicability and counts are all reproduced, and the Linux failure is plausibly pre-existing and not caused by the patch. Item 4 does not meet the brief's completeness requirement: the census leaves out `core/continuous_cycle.py` and `core/f108_worker.py` as indirect callers, and it misclassifies the harnesses' MissionRunner writer reach.

The fix is narrow:
1. Amend `03-census/CALLER-CENSUS-87aaf21.md`: add the two modules with their handling, including continuous_cycle's `uncertain` stop and its lack of a persistent hold; classify the harness writer reach; and fix the `witness-tail` stage name.
2. Regenerate the MANIFEST/SHA256SUMS rows for the census.
3. Optionally, capture the race test's BLOCKED reason over a larger sample.

None of these items calls for re-running the suites.

VERDICT: FAIL


## Round 2 (2026-11-28): re-check of the builder's census fixes

Scope: only what changed, plus a full recomputation of the hash lists.

### Hash lists
- CONFIRMED: the new `SHA256SUMS` verifies.
  - Its own SHA-256 is `d2baf8453fa2ef464fc8191ca07b1e8b21f0301571fb39ace5951a51d305ce1e`, which matches the coordinator's `d2baf845...ce1e`.
  - It has 30 entries, and every one matches Get-FileHash. The only unlisted file is `SHA256SUMS` itself.
- CONFIRMED: only four files changed since Round 1.
  - `03-census/CALLER-CENSUS-87aaf21.md` changed from `422f43ee...` to `0d3a3a44...`.
  - `04-evidence-b3a/SUMMARY.md` changed from `bfd66ca5...` to `a8e34434...`.
  - `MANIFEST.md` changed from `459308bb...` to `6f74e6dd...`.
  - `04-evidence-b3a/windows/rerun-race-win.ps1` is new (`b997d713...`).
  - The other 26 files have exactly their Round 1 hashes. These include the patch, the applied diff, the patched and unpatched `audit_log.py`, every raw output, both traces, `census-lexical`, `census_scan.py` and `COVER-BRIEF.md`.
  - The MANIFEST rows for the changed files match their hashes and sizes.

### Census r2 (`03-census/CALLER-CENSUS-87aaf21.md`)
- CONFIRMED: `core/continuous_cycle.py` is now covered, and the citations hold against the unpatched tree.
  - It appears as a verify path through `rt.preflight()` at `:280`, and a refusal there gives `PREFLIGHT_REFUSED` (281-285).
  - It appears as a writer driver through `supervise(payload, rt)` at `:439`.
  - An `uncertain` result, or `escalated` with an `attempt_id`, gives `WITHHELD_AT_EXECUTE_RECHECK` (441-449). The census correctly states that this sets no persistent hold or latch (census lines 72 and 82).
- CONFIRMED: `core/f108_worker.py:79` is now listed.
  - `UncertainDispatch` maps to `uncertain` (82-84).
  - Any other non-legacy `BaseException` maps to `uncertain` with "worker exception: <Type>" (85-90).
- CONFIRMED: the other new citations are accurate.
  - `f108_supervision.py`: the not-fresh `escalated` result is at 222-225 and the `uncertain` result at 233-235.
  - `route_entrypoint.py`: `MissionRunner` and `run_step` are at 530-538, the `except BaseException` with cleanup and re-raise at 539-552, and `main` maps `uncertain` to exit 9 at 658-659.
  - `mission_runner.run` starts at 709.
- CONFIRMED: the module count is now right.
  - The count is 11: 2 direct constructors, the writer module, 5 indirect `core/` modules and 3 harnesses (census lines 35-39).
  - This matches my own Round 1 search. I found no further non-test caller.
- CONFIRMED: both harnesses are now classified as writer-reaching. These are `demo_harness.py:122` and `memory_documents_integration_harness.py:97,142`.
- CONFIRMED: the harness verify call is added. It is at `memory_documents_integration_harness.py:150`, with the assertion at `:151`.
- CONFIRMED: the stage name now reads `witness-tail` (census line 58), as the patch has it.
- CONFIRMED: the stricter `risk_tier` type check is now noted (census line 59).
- CONFIRMED: the writer sites and both observations are unchanged and still correct.

### SUMMARY.md and the new script
- CONFIRMED: SUMMARY.md now discloses both scratch commits.
  - `SUMMARY.md:18` names `fb36967` and `1788235`.
  - It states that the applied diff equals `git diff fb36967 1788235`, which I verified in Round 1.
  - It also adds the polling-race observation (`:39`) and the r2 census summary (`:57`).
- NIT (accepted as disclosed): the new script is a reconstruction. `rerun-race-win.ps1` openly says it re-records an inline loop and is not the literal file that was executed (its lines 2-3). Its logic is consistent with the format of `win-race-rerun-*.txt`. The script supports reproducibility but does not prove what was run.

### Still open, not blocking
- SUSPECTED: the race test's BLOCKED reason is still not captured, and the samples are still small (Round 1 §3). This was recommended before any reopening and does not affect this evidence check.

The Round 1 completeness defect is fixed. Every other item still verifies, and nothing outside the four declared files changed.

VERDICT: PASS
