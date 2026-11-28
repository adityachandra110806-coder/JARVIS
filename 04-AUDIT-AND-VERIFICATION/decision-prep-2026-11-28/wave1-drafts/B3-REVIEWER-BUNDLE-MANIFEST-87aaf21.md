# B3 - F-107 (D1) external reviewer bundle manifest, re-checked at master 87aaf21

Prepared as reviewer input for Javed (owner decision 2026-11-28: Javed does the B3 review). No external sharing.

Prepared 2026-11-28 by Claude (subagent), read-only. Nothing in the repo was edited, committed or pushed. This is a manifest, not a decision: it does not approve sending anything.

## 0. Sources used
- Job post: `followups\hp-help-2026-10-19\D1-REVIEWER-JOB-POST-READY.txt` (it says "about 38 files" but does not list them).
- SOW/sourcing brief: `followups\hp-prep-2026-10-09\11-D1-REVIEWER-SOW-AND-SOURCING-BRIEF-2026-10-10.md`. It names the bundle.
- Commission packet: `followups\hp-prep-2026-10-09\01-D1-REVIEW-COMMISSION-PACKET.md`
- Bundle: `followups\prestaged-2026-10-08\D1-EXTERNAL-REVIEW-BUNDLE-20261009-100810\` (built at HEAD f71582f)
- Earlier hash manifests (inside the bundle): `SHA256SUMS` (expected sha256 `e5dbc588abe877351b75d998a198a415e482a334818092ea699f7fdf96ba2361`) and `MANIFEST.md` (expected sha256 `21e76bc108674fc56f9f433b80ea39e402caceef915fda8372fe395fdffe26f5`). Pinned patch: `2\F-107-D1-PROPOSED.patch` (expected sha256 `f0942f4c8de7c74488c2675a20bac8aee776fce925163b088eb8316b499a5167`).

## 1. Key finding: the 38 bundle files are NOT repository files
All 38 files are audit and governance records that live outside the repo under `C:\Users\DELL\Downloads\jarvis-audit-2026-09-25\followups\`. They are rulings, the D1 r2 package, Codex reviews, Claude-run evidence and the brief. The five-section layout move did not touch them, so no file needs a path mapping. "Current path" below is the original source location named in MANIFEST.md, which is still present.

The bundle touches the repo only through the pinned patch. Checked at 87aaf21:
- The patch targets `core/audit_log.py` (index `47c1c4d..d44ec00`) and adds a new `tests/test_f107_writer_order.py`.
- `core/audit_log.py` is now `01-CORE-ENGINE/core/audit_log.py`. Its git blob is still `47c1c4d5c9788cce8bd64b3402bf50d9a280aef7`, the same as at f71582f. The only commit touching it since f71582f is the layout move `b409d6d`, a pure rename. Committed-bytes SHA-256 at 87aaf21: `ddef284776ec921e92cda21697dff0b66af95777f67dee48072369ed7b00a200` (29379 bytes). AuditLog is still frozen and unchanged.
- `tests/test_f107_writer_order.py` does not exist at 87aaf21. That is expected: the patch is unapplied and the file would be created by it.
- Applicability: `git apply --check --cached --directory=01-CORE-ENGINE F-107-D1-PROPOSED.patch` against 87aaf21 gives rc=0. This was a check only; nothing was applied. **The patch's paths are pre-layout (`core/...`, `tests/...`).** It applies at 87aaf21 only with the `--directory=01-CORE-ENGINE` prefix, and the reviewer must be told this.

## 2. Bundle table (all 38 files), re-hashed 2026-11-28
"Changed?" compares the bytes now against the old SHA256SUMS/MANIFEST hash. Source match: the original source file still exists and has the same SHA-256 in all 36 cases where one is listed.

| # | old path (bundle-relative) | current path (unchanged; outside repo, under `followups\`) | SHA-256 | size (bytes) | changed since old manifest? |
|---|---|---|---|---|---|
| 1 | `MANIFEST.md` | (bundle-only; no source) | `21e76bc108674fc56f9f433b80ea39e402caceef915fda8372fe395fdffe26f5` | 10040 | no |
| 2 | `SHA256SUMS` | (bundle-only; no source) | `e5dbc588abe877351b75d998a198a415e482a334818092ea699f7fdf96ba2361` | 3192 | no |
| 3 | `1\RULING.md` | `sol-wave-2026-10-03\COUNCIL-B16\RULING.md` | `94544ed25264ac61ddf436e9f1ef63887ca05a6731eac965535156b1a0c217a7` | 4026 | no |
| 4 | `1\COUNCIL-B17__RULING.md` | `sol-wave-2026-10-03\COUNCIL-B17\RULING.md` | `361cc030baa1b7ae30461ea9a831f7e14ee445e1f252b87f29afb5a29a188f6d` | 3973 | no |
| 5 | `1\COUNCIL-B18__RULING.md` | `sol-wave-2026-10-03\COUNCIL-B18\RULING.md` | `a1767166768070c94813f4b517c8dfb8b2712b1a9fe7918e864b0626412c7884` | 4965 | no |
| 6 | `1\COUNCIL-B19__RULING.md` | `sol-wave-2026-10-03\COUNCIL-B19\RULING.md` | `0d6bfed16e48c7a90c7db9d42bd05ed662a7822582c1099429f4c15d1e38f96b` | 4254 | no |
| 7 | `1\F-107-OPTION-D-REOPENING-PROPOSAL-v3.md` | `sol-wave-2026-10-03\W-f107-option-d-v3\F-107-OPTION-D-REOPENING-PROPOSAL-v3.md` | `f68b413f139f7921427370aa0607c001c89c16cacf3df7bf86a6140b8c4832cb` | 17624 | no |
| 8 | `1\F-107-PKG-AB-design-v5.md` | `sol-wave-2026-10-03\W-f107-pkg-ab-v5r\F-107-PKG-AB-design-v5.md` | `e8a6a874d5851029352ad0d91a872ceb6e531e4aed4970e68e8557b23e5999c1` | 20103 | no |
| 9 | `1\F-107-PKG-C-recovery-protocol-v3.md` | `sol-wave-2026-10-03\W-f107-pkg-c-v3\F-107-PKG-C-recovery-protocol-v3.md` | `d04bce3ad3c72e7b21ba6b599b9f0a179d3e6687df9d17a11e18408058b33f38` | 13264 | no |
| 10 | `2\F-107-D1-PROPOSED.patch` | `sol-wave-2026-10-03\W-f107-d1-package-r2\F-107-D1-PROPOSED.patch` | `f0942f4c8de7c74488c2675a20bac8aee776fce925163b088eb8316b499a5167` | 17272 | no (content); paths pre-layout, see s1 |
| 11 | `2\test_f107_writer_order.py` | `sol-wave-2026-10-03\W-f107-d1-package-r2\test_f107_writer_order.py` | `1f0a06f94a74d05a9f92291b7651aa2bb73f5b78ce231bda48c8a860aa9b58d5` | 10147 | no |
| 12 | `2\CALLER-CENSUS.md` | `sol-wave-2026-10-03\W-f107-d1-package-r2\CALLER-CENSUS.md` | `e385e3db32470f3757d65a7e92628d38b792bc1a7b73b42fdaaf8ca54995c3e0` | 19292 | no (content); census possibly stale, see s3 |
| 13 | `2\ADMISSION-AND-UNCERTAINTY.md` | `sol-wave-2026-10-03\W-f107-d1-package-r2\ADMISSION-AND-UNCERTAINTY.md` | `6810c97a2987fd2816e582b8826e962b8077d565e7cc7075d96bdf212d8cb3db` | 3855 | no |
| 14 | `2\TARGET-OS-PROOF-PLAN.md` | `sol-wave-2026-10-03\W-f107-d1-package-r2\TARGET-OS-PROOF-PLAN.md` | `3a01ff296c162dac4ea897da012be512305ce7ee86e06acf72683d4d27a71deb` | 8206 | no |
| 15 | `2\TARGET-OS-PROOF-PLAN-r1-to-r2.diff` | `sol-wave-2026-10-03\W-f107-d1-package-r2\TARGET-OS-PROOF-PLAN-r1-to-r2.diff` | `0f1619d64dd6a6ec6a1952b9839c4fed62d335ab8c68e1df93063e43acac49ab` | 9618 | no |
| 16 | `2\WINDOWS-CANDIDATE-RESULTS.txt` | `sol-wave-2026-10-03\W-f107-d1-package-r2\WINDOWS-CANDIDATE-RESULTS.txt` | `21ab80be3a98a2e7f037709a5dd7724096b2732033964b024b4029042f880374` | 3469 | no |
| 17 | `2\REPORT.md` | `sol-wave-2026-10-03\W-f107-d1-package-r2\REPORT.md` | `cfd3f3f7ac380ef3a9e0fa80aa987bedecda640ca25f349122640fcd95da9b43` | 7447 | no |
| 18 | `2\SHA256SUMS` | `sol-wave-2026-10-03\W-f107-d1-package-r2\SHA256SUMS` | `0e3fd7a8372840afd256e2e020abecc38e109724b8e7ccd9db22b51032794f3a` | 1232 | no |
| 19 | `3\RESULT.md` | `sol-wave-2026-10-03\R-f107-d1-package\RESULT.md` | `dff82c36e9dfed28b212e98d145af1b6b3560e95d1d1c602728a9f929d143109` | 4620 | no |
| 20 | `3\R-f107-d1-package-r2__RESULT.md` | `sol-wave-2026-10-03\R-f107-d1-package-r2\RESULT.md` | `450b6089a7216e2e9ffd6478f9ff5f940690d3436ba515620ba58bf25bee91d0` | 5748 | no |
| 21 | `4\optd-baseline-win.txt` | `noncodex-evidence-2026-10-08\raw\optd-baseline-win.txt` | `5c3d775ed4b3aa49397b4999ecd9d91a3c2c1e688de782086918422a47b13700` | 4189 | no |
| 22 | `4\optd-baseline-linux.txt` | `noncodex-evidence-2026-10-08\raw\optd-baseline-linux.txt` | `9e32b94e18f0a4e8e235319ccc1b88fccacb6b00bfeb343ad3a9a8187ecd6c1a` | 4188 | no |
| 23 | `4\OPTION-D-V2-REPORT-RECONSTRUCTED.md` | `noncodex-evidence-2026-10-08\OPTION-D-V2-REPORT-RECONSTRUCTED.md` | `adca57f1f9505f3e9ae35bfc8dc661b320dab5e327708c06693285afe1302e1a` | 5742 | no |
| 24 | `4\orphan_repro.py` | `noncodex-evidence-2026-10-08\scripts\orphan_repro.py` | `29a44e76bab10c76128ed96785e8fce6927ed02f36430b8cbf8fa41e782fe2c1` | 2508 | no |
| 25 | `5\summary.json` | `noncodex-evidence-2026-10-08\runs\d1-package-20261009-000454\summary.json` | `c414c48317161714073af148fcea65e12908b9d58d87c3347fd499e24cb7a091` | 1703 | no |
| 26 | `5\win.txt` | `noncodex-evidence-2026-10-08\runs\d1-package-20261009-000454\win.txt` | `f6b389b394eebe0afc15c81c45fe0a08563184082c6b862708eb52cf1430eba2` | 923 | no |
| 27 | `5\wsl.txt` | `noncodex-evidence-2026-10-08\runs\d1-package-20261009-000454\wsl.txt` | `c3ca4b28e77195a734b891b1c2cc6cd31754ac06067749fbf4d71df9ec0cd04c` | 919 | no |
| 28 | `6\summary.json` | `noncodex-evidence-2026-10-08\runs\d1-package-f71582f-20261009-075935\summary.json` | `46e5a824edb544af1e2944697643b5fcfcd4c988ee62fd3ed5ecef08d2cedd98` | 1711 | no |
| 29 | `6\win.txt` | `noncodex-evidence-2026-10-08\runs\d1-package-f71582f-20261009-075935\win.txt` | `e5e85ba0e12c81d0361d38e987ab540f72516d673a798f7732feddf5a7a24674` | 923 | no |
| 30 | `6\wsl.txt` | `noncodex-evidence-2026-10-08\runs\d1-package-f71582f-20261009-075935\wsl.txt` | `b9007848341bef21ba7babe8dfbf396b8d54160df2cefcd772a57280ee150907` | 929 | no |
| 31 | `7\MUTATION-CHECK-RESULTS-d1-linux.txt` | `noncodex-evidence-2026-10-08\MUTATION-CHECK-RESULTS-d1-linux.txt` | `83f963d93fa465fc17c96757b1c25764b4843c2d572106289ab32f4e0ec02dce` | 1922 | no |
| 32 | `7\mutation_d1.py` | `noncodex-evidence-2026-10-08\scripts\mutation_d1.py` | `98616db5b3b063405ae7474bd72296563f5bcfea168cf540a2a03fd28b3aff43` | 3032 | no |
| 33 | `8\16-D1-EXTERNAL-SECURITY-REVIEW-BRIEF.md` | `prestaged-2026-10-08\16-D1-EXTERNAL-SECURITY-REVIEW-BRIEF.md` | `668a6eb6c46b85c99ab635cec968142c6bd38431753a339cf3cc76da75f8ceb1` | 10383 | no |
| 34 | `8\ITEM-15-APPEND-ONLY-WSL.txt` | `noncodex-evidence-2026-10-08\ITEM-15-APPEND-ONLY-WSL.txt` | `cd68de38935a1086ad97743d875cc630993197562689450f6295f71bb155da02` | 241 | no |
| 35 | `9\summary.json` | `noncodex-evidence-2026-10-08\runs\d1-fullsuite-20261009-095456\summary.json` | `fdc1d72871308ffed79d7f8388238068c2c103cd7c5a5c0f025a83645b4ee28b` | 1485 | no |
| 36 | `9\summary.md` | `noncodex-evidence-2026-10-08\runs\d1-fullsuite-20261009-095456\summary.md` | `07b35c02d407246f172f06d098e8cd5da829798ad464b846a22fdeefc325c02c` | 907 | no |
| 37 | `9\win.txt` | `noncodex-evidence-2026-10-08\runs\d1-fullsuite-20261009-095456\win.txt` | `4d87796b162087a23f8dbabd9976a4ee327e4f6c77447ad474ad636de9407e1f` | 2671 | no |
| 38 | `9\wsl.txt` | `noncodex-evidence-2026-10-08\runs\d1-fullsuite-20261009-095456\wsl.txt` | `08e072cb830ef5fc49b0dc5a575bbbf37ff0b7d489f644a21cdb7eb339b19e03` | 5525 | no |

Totals: 38 files; 38 match the old manifest; 0 changed; 0 missing. All 36 listed sources are present and match.

Files that no longer exist: none. The bundle and all its sources are intact.

## 3. Staleness that byte-identical hashes do NOT cover (owner/Council should know)
- All test evidence (groups 4-6, 9) was run at f71582f or earlier, not at 87aaf21. The AuditLog bytes are identical, but other code moved. Under B21-4 ("if HEAD changes ... run and patch applicability must be refreshed"), a fresh full-suite run at 87aaf21 with the patch applied via `--directory=01-CORE-ENGINE` is needed before the reopening ruling. Whether Javed reviews against the f71582f evidence or waits for a fresh run is the owner's call.
- CALLER-CENSUS.md (group 2) predates these changes to audit_log importers since f71582f:
  - **New importer** `01-CORE-ENGINE/core/f108_launcher.py`. It constructs `AuditLog(db_path=.../jarvis_audit.db)` at line 99. The census cannot list it.
  - Changed files that reference audit_log: `core/bootstrap.py`, `core/codex_cli_dispatcher.py`, `core/mission_runner.py`, `core/recovery_executor.py`, `core/route_entrypoint.py`, `security/protected_state_registry.py` (all now under `01-CORE-ENGINE/`). In each, 0 of the added or removed lines mention `audit`/`AuditLog`, so their AuditLog call sites are probably unchanged. This was a line-filter check, not a full re-census.
- Every repo path quoted inside the bundle documents is pre-layout (`core/...`, `tests/...`). Relative to the repo root they are now `01-CORE-ENGINE/core/...` and so on. Tell the reviewer in a cover note rather than editing hashed files.
- The bundle docs (brief, packet 01, SOW) were written for an external reviewer: offline, no repo access, NDA. With Javed reviewing, the "no repository access" framing no longer applies. The review questions (brief Q1-8 plus the four B21-4 items) and the independence disclosures (Claude/Codex evidence is not independent) still apply.

## 4. SUGGESTED additions (not in the old bundle; owner decides; would change the bundle hash)
These are committed bytes at 87aaf21, hashed from `git cat-file blob 87aaf21:<path>`. Adding any of them means building a new bundle and a new SHA256SUMS. The SOW clause "re-confirm hashes ... refresh if HEAD moved" already anticipates this.

| path at 87aaf21 | SHA-256 (committed bytes) | size | why |
|---|---|---|---|
| `01-CORE-ENGINE/core/audit_log.py` | `ddef284776ec921e92cda21697dff0b66af95777f67dee48072369ed7b00a200` | 29379 | the unpatched target file. The old bundle has only the patch. Javed can read this from the repo, but pinning its hash fixes exactly which pre-image was reviewed. Strongly suggested. |
| `01-CORE-ENGINE/core/f108_launcher.py` | `8114d6f59fd9695375f3c59556fa953546e77ec6c8934b8da84155434e3cf992` | 8605 | NEW AuditLog constructor since f71582f; absent from CALLER-CENSUS |
| `01-CORE-ENGINE/tests/test_f108_proposal.py` | `de2c897fb6f3ac4c6c88c971d81cca0fe4f8529738358c87eff32370b5657369` | 18349 | NEW test referencing audit_log/AuditLog since f71582f |
| `01-CORE-ENGINE/tests/test_h0.py` | `b8900bf740d45422c282c952e7987072cb6abd6e319d4b56a47ab3fff1d347b7` | 48677 | existing AuditLog unit tests (unchanged since f71582f); context for the writer change |
| `01-CORE-ENGINE/core/bootstrap.py` | `0e4c948a2c15831b532f03a054188f288503dac137bb88798997db5c6848c8d1` | 8759 | AuditLog caller; changed since f71582f (non-audit lines) |
| `01-CORE-ENGINE/core/route_entrypoint.py` | `1239b9a06b3b5756ec15a83066e7c8bc678d156e1a417404c21f6ba1b94709dd` | 31939 | production AuditLog caller; changed since f71582f (non-audit lines) |
| `01-CORE-ENGINE/core/mission_runner.py` | `e3c059d127e01cff4374dd0353f6a668c9d7ce93cd92a659b1c00604139b2d7d` | 94572 | main gate chokepoint and AuditLog writer; changed since f71582f (non-audit lines) |
| (optional) a refreshed CALLER-CENSUS at 87aaf21 | n/a | n/a | would have to be produced; not done here |

Other changed tests that reference audit_log, listed for completeness and not necessarily needed: `tests/test_codex_cli_dispatcher.py` (`fd84339685bf...72e1`, 20623 bytes), `tests/test_continuous_cycle.py` (`ea1027269721...64c3`, 51570 bytes), `tests/test_observation_sources.py` (`b0d47efc3e6e...e0a`, 17872 bytes), `tests/test_protected_state_registry.py` (`5f26037beff3...a6`, 7372 bytes), `tests/test_route_entrypoint.py` (`304c9f2f46c9...86f7`, 41415 bytes), all under `01-CORE-ENGINE/`. Full hashes are in the working file this was prepared from. Do NOT include CLAUDE.md, credentials, or any production witness/audit DB (packet 01 s1).

## 5. Method (reproducible)
- Bundle: `Get-FileHash -Algorithm SHA256` on each file, compared with `SHA256SUMS` and `MANIFEST.md`. The SHA256SUMS file itself re-hashes to `e5dbc588...2361`, matching the SOW.
- Sources: each `(source ...)` path in MANIFEST.md was re-hashed. All present and equal.
- Repo: `git rev-parse f71582f:core/audit_log.py` and `87aaf21:01-CORE-ENGINE/core/audit_log.py` both give `47c1c4d...`. Committed bytes come from `cmd /c git cat-file blob 87aaf21:<path> > tmp`, then Get-FileHash, so the bytes are exact with no PowerShell re-encoding. Applicability comes from `git apply --check --cached --directory=01-CORE-ENGINE` (rc=0, nothing written).
